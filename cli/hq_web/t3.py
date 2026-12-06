"""hq web's optional bridge to T3 Code over its HTTP MCP endpoint (#176).

With a T3 URL set, by --t3-url, $HQ_T3_URL or the `t3:` block of ~/.config/hq/factories.yml, each new live chat is a
real T3 Code thread: hq web launches it with t3_thread_launch, sends each message with t3_thread_send, interrupts it
on Cancel with t3_thread_interrupt, and streams the turn by polling t3_thread_read; between turns it keeps reading the
thread, so a turn started in T3 Code itself streams into the chat too (#192). One t3_thread_list call every LIST_POLL
seconds covers every chat's thread, watched or not: a thread with a new or running turn gets read, and one settled in
T3 Code closes its chat (#231). Close settles the thread with t3_thread_organize. An issue run gets an Open in T3
Code action that launches one thread on its jflow/N worktree, or the repo root, and reuses it for the server's life.
Without a URL nothing here runs and chats stay direct ACP (chat.py).

The bearer token comes from the environment variable `token_env` names, $HQ_T3_TOKEN by default, when it is set;
else from the OAuth sign-in `hq t3 login` or Settings stored outside git (t3_auth.py). hq web serves while signed out.
An inline token stops hq web before it serves, and every error drops the characters of every token it has used.
Thread mappings live in memory.
"""
from __future__ import annotations

import contextlib
import itertools
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from . import chat, t3_auth

URL_ENV, TOKEN_ENV = "HQ_T3_URL", "HQ_T3_TOKEN"
KEYS = ("url", "web_url", "open_mode", "thread_url_template", "environment_id", "token_env")
OPEN_MODES = ("web", "desktop")
TEMPLATE = "/threads/{environmentId}/{threadId}"
RUNTIME = {"ask": "approval-required", "auto-read": "auto-accept-edits", "auto": "full-access"}
# T3 Code's provider instance and effort option id per roster harness, matching orchestrator_capabilities.
PROVIDER = {"claude-code": "claudeAgent", "codex": "codex", "antigravity": "antigravity", "copilot-cli": "copilot"}
EFFORT_OPTION = {"claudeAgent": "effort", "codex": "reasoningEffort", "antigravity": "thought_level"}
MAX_CHARS_PER_ITEM = 20000  # T3 Code's t3_thread_read defaults to 500 chars unless maxCharsPerItem is set
TIMEOUT = 60  # seconds for each MCP request
POLL = 0.4  # seconds between t3_thread_read calls while a turn runs
IDLE_POLL = 2  # seconds between them while the chat is idle and a page watches it (#192)
LIST_POLL = 3  # seconds between t3_thread_list calls, one for every tracked thread, watched or not (#231)
LIST_LIMIT = 100  # threads one t3_thread_list call returns, newest first: T3 Code's maximum
BUSY = ("preparing", "queued", "starting", "running", "waiting")  # a T3 thread status with a turn under way
DETAIL_READ = 65536  # bytes of an HTTP error body read, so a long token echoed in it is redacted whole
STARTUP = 30  # seconds a sent message gets to start a T3 run before the turn ends with an error
DONE = ("completed", "failed", "cancelled", "interrupted")
HOLD = 80  # characters of an open message held back past the token's length, so a secret split across two reads
# is redacted whole: the configured token at any length, and hq.redact's patterns up to HOLD characters
PENDING = ("approval_request", "user_input_request")  # items T3 Code waits on the human for; never tool calls
SILENT = ("user_message", "reasoning", "checkpoint", "notification")  # items the chat already shows or never shows


class T3Error(Exception):
    pass


# ---------------------------------------------------------------- configuration

def _http_url(h, raw, where: str) -> str:
    url = str(raw).strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise h.HqError(f"{where}: {url!r} is not an http or https URL")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise h.HqError(f"{where}: put no credentials, query or fragment in the URL; the token goes in "
                        f"${TOKEN_ENV} or the variable t3.token_env names")
    return url


def settings(h, flag_url: str | None, data: dict) -> dict | None:
    """The T3 bridge's settings, or None when no URL is set and chats stay direct ACP. HqError on an inline token,
    an unknown key, a bad URL or a missing token, before hq web serves."""
    file = chat.factories_file()
    block = data.get("t3") if data.get("t3") is not None else {}
    if not isinstance(block, dict):
        raise h.HqError(f"{file}: t3 must be a mapping with keys {', '.join(KEYS)}")
    extra = sorted(set(block) - set(KEYS))
    if extra:
        if any(re.search(r"token|secret|key|password|auth", str(k), re.I) for k in extra):
            raise h.HqError(f"{file}: t3.{extra[0]}: hq web reads no inline token; put it in ${TOKEN_ENV}, or in the "
                            f"variable t3.token_env names")
        raise h.HqError(f"{file}: unknown t3 key {extra[0]}; use {', '.join(KEYS)}")
    raw = flag_url or os.environ.get(URL_ENV) or block.get("url")
    if not raw:
        return None
    where = "--t3-url" if flag_url else f"${URL_ENV}" if os.environ.get(URL_ENV) else f"{file} t3.url"
    url = _http_url(h, raw, where)
    token_env = str(block.get("token_env") or TOKEN_ENV)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token_env):
        raise h.HqError(f"{file}: t3.token_env must name an environment variable, not hold a value")
    mode = str(block.get("open_mode") or "web")
    if mode not in OPEN_MODES:
        raise h.HqError(f"{file}: t3.open_mode {mode!r}: use {' or '.join(OPEN_MODES)}")
    origin = urlsplit(url)
    web = _http_url(h, block["web_url"], f"{file} t3.web_url") if block.get("web_url") else \
        f"{origin.scheme}://{origin.netloc}"
    template = str(block.get("thread_url_template") or TEMPLATE)
    if "{threadId}" not in template:
        raise h.HqError(f"{file}: t3.thread_url_template must contain {{threadId}}")
    env = str(block.get("environment_id") or "") or None
    return {"url": url, "web_url": web, "open_mode": mode, "thread_url_template": template, "environment_id": env,
            "token_env": token_env}


# ---------------------------------------------------------------- the MCP client

class Mcp:
    """A JSON-RPC 2.0 client for one Streamable HTTP MCP endpoint: Bearer auth, JSON or SSE replies, and the
    Mcp-Session-Id the server hands out at initialize. Safe to call from many threads. A 401 renews an OAuth
    sign-in once and retries; when it cannot, the error says how to sign in again."""

    def __init__(self, url: str, creds: t3_auth.Credentials, redact):
        self.url, self.creds, self._redact = url, creds, redact
        self.session: str | None = None
        self.ready, self.ids, self.lock = False, itertools.count(1), threading.Lock()

    def redact(self, text: str) -> str:
        for secret in self.creds.secrets():
            text = text.replace(secret, "[redacted]")
        return self._redact(text)

    def hold(self) -> int:
        """Characters of an open message to hold back, so a secret split across two reads is redacted whole."""
        return HOLD + max((len(s) for s in self.creds.secrets()), default=0)

    def post(self, message: dict, timeout: float = TIMEOUT):
        host = urlsplit(self.url).netloc
        try:
            token = self.creds.token()
        except t3_auth.AuthError as e:
            raise T3Error(self.redact(f"T3 Code MCP at {host}: {e}")) from None
        if not token:
            raise T3Error(f"T3 Code MCP at {host}: hq is not signed in; sign in with `hq t3 login` or Sign in under "
                          f"Settings, or set ${self.creds.token_env}")
        try:
            return self.send(message, token, timeout)
        except urllib.error.HTTPError as e:
            detail = self.detail(e)
            why = f"T3 Code MCP at {host}: HTTP {e.code}" + (f": {detail}" if detail else "")
            if e.code != 401:
                raise T3Error(self.redact(why)) from None
        try:  # 401: renew an OAuth sign-in once, then retry
            renewed = self.creds.refresh(token)
        except t3_auth.AuthError as e:
            raise T3Error(self.redact(f"{why}; {e}")) from None
        if not renewed:
            raise T3Error(self.redact(why))
        try:
            return self.send(message, self.creds.token() or "", timeout)
        except urllib.error.HTTPError as e:
            detail = self.detail(e)
            raise T3Error(self.redact(f"T3 Code MCP at {host}: HTTP {e.code}" + (f": {detail}" if detail else "") +
                                      (f"; {t3_auth.RELOGIN}" if e.code == 401 else ""))) from None

    def detail(self, e: urllib.error.HTTPError) -> str:
        """The start of an error body, redacted whole before it is cut: a token cut in half would pass redaction."""
        return self.redact(e.read(DETAIL_READ).decode("utf-8", "replace")).strip()[:300]

    def send(self, message: dict, token: str, timeout: float):
        """One POST; HTTPError passes up to post(), other failures become T3Error."""
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "Authorization": f"Bearer {token}"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        req = urllib.request.Request(self.url, data=json.dumps(message).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                self.session = r.headers.get("Mcp-Session-Id") or self.session
                if "id" not in message:
                    return None
                if r.headers.get_content_type() == "text/event-stream":
                    return self.sse(r, message["id"])
                body = r.read()
                return json.loads(body) if body.strip() else None
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise T3Error(self.redact(f"T3 Code MCP at {urlsplit(self.url).netloc}: "
                                      f"{getattr(e, 'reason', None) or e}")) from e

    @staticmethod
    def sse(r, rid: int):
        """The JSON-RPC reply to rid from an SSE response; server requests and notifications in it are skipped."""
        data: list[str] = []
        for raw in itertools.chain(r, [b"\n"]):
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                message = json.loads("\n".join(data))
                data = []
                if isinstance(message, dict) and message.get("id") == rid and "method" not in message:
                    return message
        return None

    def rpc(self, method: str, params: dict) -> dict:
        reply = self.post({"jsonrpc": "2.0", "id": next(self.ids), "method": method, "params": params})
        if not isinstance(reply, dict):
            raise T3Error(f"T3 Code MCP: no reply to {method}")
        if reply.get("error"):
            raise T3Error(self.redact(f"T3 Code MCP: {(reply['error'] or {}).get('message') or reply['error']}"))
        return reply.get("result") or {}

    def connect(self):
        self.session = None
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                "clientInfo": {"name": "hq-web", "version": "1"}})
        self.post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.ready = True

    def call(self, name: str, arguments: dict) -> dict:
        """One tools/call: its structuredContent, else its text content parsed as JSON. T3Error on a tool error."""
        with self.lock:
            if not self.ready:
                self.connect()
        try:
            result = self.rpc("tools/call", {"name": name, "arguments": arguments})
        except T3Error as e:
            if "HTTP 404" not in str(e) or not self.session:
                raise
            with self.lock:  # the server forgot the session: initialize again, once
                self.connect()
            result = self.rpc("tools/call", {"name": name, "arguments": arguments})
        text = "".join(str(c.get("text") or "") for c in result.get("content") or [] if isinstance(c, dict))
        if result.get("isError"):
            raise T3Error(self.redact(f"{name}: {text or 'failed'}"))
        if isinstance(result.get("structuredContent"), dict):
            return result["structuredContent"]
        try:
            found = json.loads(text)
        except ValueError:
            found = None
        return found if isinstance(found, dict) else {"text": text}


# ---------------------------------------------------------------- the bridge

def _first(d: dict, *keys):
    for k in keys:
        if d.get(k):
            return d[k]
    return None


class Bridge:
    """T3 Code for one hq web server: its environment, a project per folder, links, and the issue runs' threads."""

    def __init__(self, cfg: dict, redact):
        self.creds = t3_auth.Credentials(cfg["url"], cfg["token_env"])
        self.cfg, self.mcp = cfg, Mcp(cfg["url"], self.creds, redact)
        self.logins: dict[str, t3_auth.Login] = {}  # Settings sign-ins waiting for the browser, by state
        self.env: str | None = cfg["environment_id"]
        self.projects: dict[str, str] = {}
        self.issue_threads: dict[str, str] = {}  # owner/repo#N to threadId, for this server's life
        self.lock = threading.Lock()
        self.opening = threading.Lock()  # one issue launch at a time, so a double click launches one thread
        self.tracked: dict[str, T3Chat] = {}  # every chat's thread, by threadId, for the list poller
        self.lister: threading.Thread | None = None
        self.halt = threading.Event()
        self.cursor: int | None = None  # the list page the next cycle asks for: None is the first
        self.swept: set[str] = set()  # tracked threads found since the sweep went back to the first page

    def summary(self) -> dict:
        """What the page shows: never a token, nor the variable's value."""
        return {"backend": "t3", "endpoint": urlsplit(self.cfg["url"]).netloc, "open_mode": self.cfg["open_mode"],
                "web_url": self.cfg["web_url"], "token_env": self.cfg["token_env"], "auth": self.creds.status()}

    def login(self, redirect_uri: str) -> str:
        """Start a Settings sign-in: the authorization URL for the browser to open."""
        try:
            login = t3_auth.Login(self.cfg["url"], redirect_uri)
        except t3_auth.AuthError as e:
            raise T3Error(self.mcp.redact(str(e))) from None
        with self.lock:
            while len(self.logins) >= 8:  # a few abandoned sign-ins at most
                self.logins.pop(next(iter(self.logins)))
            self.logins[login.state] = login
        return login.authorize_url

    def callback(self, query: dict):
        """The browser is back from T3 Code's authorization server; T3Error and nothing stored on a mismatch."""
        state = (query.get("state") or [""])[0]
        with self.lock:
            login = self.logins.get(state)
        if login is None:
            raise T3Error("no sign-in from this hq web is waiting for that state, so hq ignored it")
        try:
            login.finish(query)
        except t3_auth.AuthError as e:
            raise T3Error(self.mcp.redact(str(e))) from None
        with self.lock:
            self.logins.pop(state, None)
        self.mcp.ready = False  # the next call initializes a session with the new token

    def logout(self) -> dict:
        try:
            done = t3_auth.logout(self.cfg["url"])
        except t3_auth.AuthError as e:
            raise T3Error(self.mcp.redact(str(e))) from None
        self.mcp.ready = False
        return dict(done, warning=self.mcp.redact(done["warning"]) if done["warning"] else None)

    def call(self, name: str, arguments: dict) -> dict:
        return self.mcp.call(name, arguments)

    def track(self, c: T3Chat):
        """List the chat's thread from now on; the first one starts the poller."""
        with self.lock:
            self.tracked[str(c.thread_id)] = c
            if self.lister is None:
                self.lister = threading.Thread(target=self.list_threads, daemon=True, name="hq-web-t3-list")
                self.lister.start()

    def untrack(self, c: T3Chat):
        with self.lock:
            self.tracked.pop(str(c.thread_id), None)

    def stop(self):
        self.halt.set()

    def list_threads(self):
        """Every LIST_POLL seconds, one t3_thread_list call across projects, and each tracked thread's entry to its
        chat. While a tracked thread is missing from the pages read so far, the next cycle asks for the next page, so
        a thread older than T3 Code's newest LIST_LIMIT is still listed, a few cycles later. A failed call, a 401 or
        T3 Code being down included, shows nothing: the next cycle asks again."""
        while not self.halt.wait(LIST_POLL):
            with self.lock:
                chats = dict(self.tracked)
            if not chats:
                continue
            args = {"environmentId": self.environment(), "allProjects": True, "limit": LIST_LIMIT}
            if self.cursor is not None:
                args["cursor"] = self.cursor
            try:
                found = self.call("t3_thread_list", args)
            except T3Error:
                continue
            for item in found.get("threads") or []:
                c = chats.get(str(item.get("threadId"))) if isinstance(item, dict) else None
                if c:
                    self.swept.add(c.thread_id)
                    c.listed(item)
            nxt = found.get("nextCursor")
            if set(chats) - self.swept and isinstance(nxt, int) and nxt != self.cursor:
                self.cursor = nxt
            else:
                self.cursor, self.swept = None, set()

    def environment(self) -> str:
        if not self.env:
            found = self.call("t3_environment_read", {})
            env = _first(found, "environmentId") or _first(found.get("environment") or {}, "environmentId", "id")
            if not env:
                raise T3Error("t3_environment_read named no environmentId; set t3.environment_id")
            self.env = str(env)
        return self.env

    def project(self, folder: Path) -> str:
        """The T3 project whose workspace root is folder, registered when T3 Code has none."""
        key = str(folder.resolve())
        with self.lock:
            if key in self.projects:
                return self.projects[key]
        pid, cursor, seen_cursors = None, None, set()
        for _ in range(50):
            params = {"environmentId": self.environment()}
            if cursor is not None:
                params["cursor"] = cursor
            found = self.call("t3_project_list", params)
            for p in found.get("projects") or []:
                root = isinstance(p, dict) and _first(p, "workspaceRoot", "cwd", "path")
                if root and str(Path(str(root)).resolve()) == key:
                    pid = _first(p, "projectId", "id")
                    break
            nxt = found.get("nextCursor")
            if pid or nxt is None or nxt in seen_cursors:
                break
            seen_cursors.add(nxt)
            cursor = nxt
        if not pid:
            made = self.call("t3_project_create", {"environmentId": self.environment(), "workspaceRoot": key,
                                                   "title": folder.name})
            pid = _first(made, "projectId", "id") or _first(made.get("project") or {}, "projectId", "id")
        if not pid:
            raise T3Error(f"T3 Code gave no project id for {key}")
        with self.lock:
            self.projects[key] = str(pid)
        return str(pid)

    def link(self, thread_id: str) -> str:
        env = self.env or ""
        if self.cfg["open_mode"] == "desktop":
            return f"t3-thread://v2/{env}/{thread_id}"
        path = self.cfg["thread_url_template"].replace("{environmentId}", env).replace("{threadId}", thread_id)
        return self.cfg["web_url"].rstrip("/") + "/" + path.lstrip("/")

    def launch(self, folder: Path, title: str, seat: dict, runtime: str, worktree: Path | None = None) -> str:
        """A new T3 thread on folder's project, in worktree when given, else its root; no turn starts."""
        provider = PROVIDER.get(seat["harness"], seat["harness"])
        selection = {"instanceId": provider, "model": seat["model"]}
        effort_key = EFFORT_OPTION.get(provider)
        if seat.get("effort") and effort_key:
            selection["options"] = [{"id": effort_key, "value": seat["effort"]}]
        args = {"environmentId": self.environment(), "projectId": self.project(folder), "title": title,
                "modelSelection": selection, "runtimeMode": runtime,
                "workspaceStrategy": {"type": "existing_worktree", "worktreePath": str(worktree)} if worktree
                else {"type": "root"}}
        found = self.call("t3_thread_launch", args)
        tid = _first(found, "threadId") or _first(found.get("thread") or {}, "threadId", "id")
        if not tid:
            raise T3Error("t3_thread_launch gave no threadId")
        return str(tid)

    def open_issue(self, key: str, folder: Path, seat: dict, worktree: Path | None, issue_url: str = "") -> dict:
        """The issue run's T3 thread and its link: launched on the first call, the same thread after."""
        with self.opening:
            tid = self.issue_threads.get(key)
            reused = tid is not None
            if not tid:
                number = key.rsplit("#", 1)[1]
                tid = self.issue_threads[key] = self.launch(folder, f"jflow/{number} {key}", seat, RUNTIME["ask"],
                                                            worktree)
                if issue_url:
                    with contextlib.suppress(T3Error):  # linking is best-effort; the thread is already open
                        self.call("link_issue", {"threadId": tid, "url": issue_url})
        return {"threadId": tid, "url": self.link(tid), "reused": reused,
                "workspace": str(worktree) if worktree else "root"}


# ---------------------------------------------------------------- a T3-backed chat

class T3Chat(chat.Chat):
    """A live chat whose turns run in one T3 Code thread: the same session in hq web and in T3 Code. Once the thread
    exists a watcher keeps reading it between hq web's turns (#192): every IDLE_POLL seconds while a page watches the
    chat, and every POLL seconds through a turn started in T3 Code itself, which it streams as a run of its own. With
    no page watching, the bridge's list poller wakes it once the thread's entry shows a new or running turn."""

    def __init__(self, bridge: Bridge, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.bridge = bridge
        self.thread_id: str | None = None
        self.position = -1  # the afterPosition of the next read
        self.seen: dict[str, int] = {}  # assistant text already streamed, by T3 itemId
        self.messages: dict[str, str] = {}  # AG-UI message id by T3 itemId
        self.pending: dict[str, str] = {}  # open approval or question text by T3 itemId
        self.paused = False  # a t3.waiting notice is out for the current pause
        self.known: set[str] = set()  # every T3 itemId read so far: a new one while idle is T3 Code's own turn
        self.echo: str | None = None  # hq web's message in its running turn, shown already: its user_message is not
        self.synced: str | None = None  # the run id of a turn started in T3 Code, which the watcher streams
        self.reading = threading.Lock()  # one read pass at a time, so each item streams once
        self.due = 0.0  # when the watcher's next idle read is due
        self.nudged = False  # the list poller saw the thread move: the watcher reads once, watched or not
        self.last_run: str | None = None  # the newest T3 run id hq web knows of
        self.settled_seen = None  # the settledAt of the last settle that closed the chat
        self.stopped = False
        self.watcher: threading.Thread | None = None

    def waiting_for(self) -> str | None:
        if self.paused and self.run_id is not None and not self.closed:
            asked = " ".join(dict.fromkeys(t for t in self.pending.values() if t))
            return asked or "Waiting in T3 Code"
        return super().waiting_for()

    def summary(self) -> dict:
        return dict(super().summary(), backend="t3",
                    t3={"threadId": self.thread_id, "url": self.bridge.link(self.thread_id) if self.thread_id
                        else None})

    def viewer(self, delta: int):
        """A page starts or stops watching: the first one in makes an idle chat read T3 Code at once."""
        with self.cond:
            super().viewer(delta)
            if delta > 0:
                self.due = 0.0

    def turn(self, text: str):
        error = None
        with self.cond:
            self.paused, self.echo = False, text
            self.pending.clear()
        try:
            if self.thread_id is None:
                mode = self.permissions
                tid = self.bridge.launch(self.factory["root"], self.title, self.seat, RUNTIME[mode])
                with self.cond:
                    self.thread_id = tid
                    self.cond.notify_all()
                self.bridge.track(self)
            if not self.cancelling:
                sent = self.bridge.call("t3_thread_send", {"environmentId": self.bridge.environment(),
                                                           "threadId": self.thread_id, "message": text})
                self.last_run = str(sent.get("runId") or "") or self.last_run
                self.follow()
        except T3Error as e:
            error = None if self.cancelling else str(e)
        if self.cancelling and self.thread_id:
            self.interrupt()
        self.echo = None
        with self.cond:
            self.paused = False
            self.pending.clear()
            self.due = time.monotonic() + IDLE_POLL
            if self.thread_id and self.watcher is None and not self.stopped:
                self.watcher = threading.Thread(target=self.watch, daemon=True)
                self.watcher.start()
        self.finish(self.cancelling, error)

    def waiting(self, thread: dict) -> bool:
        """T3 Code waits on the human: live T3 Code keeps status running and counts pendingRequestCount, or shows an
        open approval_request or user_input_request item; status waiting means the same."""
        count = thread.get("pendingRequestCount")
        return thread.get("status") == "waiting" or (isinstance(count, int) and count > 0) or bool(self.pending)

    def notice(self):
        """One t3.waiting notice per pause: Open in T3 Code, and what T3 Code asks when it says."""
        asked = " ".join(dict.fromkeys(t for t in self.pending.values() if t))
        with self.cond:
            self.end_text()
            self.push(chat.event("CUSTOM", name="t3.waiting", value={
                "url": self.bridge.link(self.thread_id),
                "text": "T3 Code is waiting for an approval or an answer that hq web cannot give" +
                        (f": {asked}" if asked else "") + ". Open in T3 Code to answer it; the reply goes on here."}))

    def active(self, thread: dict) -> bool:
        """The turn still runs or waits on the human; a new pause posts its one notice."""
        with self.cond:
            if self.cancelling:
                self.paused = False
                return False
            waiting = self.waiting(thread)
            if waiting and not self.paused:
                self.paused = True
                self.notice()
            elif not waiting and self.paused:
                self.paused = False
                self.push(chat.event("CUSTOM", name="t3.resumed", value={}))
        return waiting or bool(thread.get("activeRunId"))

    def read(self) -> tuple[list[dict], dict]:
        """Every page of items after self.position, each truncated message read whole, and the thread's state.
        An open item comes back on the next read with more text; a settled one never again."""
        after, open_at, items, found = self.position, [], [], {}
        while True:  # every page before the turn's state counts: the last page may hold its end
            found = self.bridge.call("t3_thread_read", {"environmentId": self.bridge.environment(),
                                                        "threadId": self.thread_id, "view": "activity",
                                                        "afterPosition": after,
                                                        "maxCharsPerItem": MAX_CHARS_PER_ITEM})
            page = [i for i in found.get("items") or [] if isinstance(i, dict)]
            items += [dict(i, text=self.full_text(i)) if i.get("type") in ("assistant_message", "user_message") and
                      i.get("textTruncated") else i for i in page]
            open_at += [int(i["position"]) for i in page if isinstance(i.get("position"), int)
                        and i.get("status") not in DONE]
            nxt = found.get("nextPosition")
            if not found.get("hasMore") or not isinstance(nxt, int) or nxt <= after:
                break
            after = nxt
        if open_at:
            self.position = min(open_at) - 1
        elif isinstance(nxt, int):
            self.position = nxt
        return items, found.get("thread") or {}

    def poll(self, watcher: bool = False) -> tuple[dict, bool] | None:
        """One read pass, streamed into the running turn: the thread and whether an item belongs to it. Read by the
        watcher on an idle chat, a new item, a run or a pause opens a run for T3 Code's own turn first. None when the
        watcher shows nothing: the idle thread has nothing new, or hq web started a turn meanwhile and its own reads
        show these items, from the same position."""
        with self.reading:
            position = self.position
            items, thread = self.read()
            self.last_run = str(thread.get("latestRunId") or thread.get("activeRunId") or "") or self.last_run
            with self.cond:
                if watcher and self.run_id is not None and self.run_id != self.synced:
                    self.position = position
                    return None
                if self.run_id is None:
                    count = thread.get("pendingRequestCount")
                    fresh = any(str(i.get("itemId") or "") not in self.known for i in items if i.get("itemId"))
                    busy = bool(thread.get("activeRunId") or thread.get("status") == "waiting"
                                or (isinstance(count, int) and count > 0))
                    if self.stopped or not (fresh or busy):
                        return None
                    # A turn under way, or a thread T3 Code no longer lists as settled, opens a closed chat; a
                    # settled turn's history only catches up.
                    self.begin(reopen=busy or not thread.get("settled"))
                started = False
                for i in items:
                    self.known.add(str(i.get("itemId") or ""))
                    started = self.item(i) or started
            return thread, started

    def begin(self, reopen: bool):
        """Open a run for a turn started in T3 Code itself, as send() does for one started here; reopen opens a
        closed chat again, watched or not. Under cond."""
        self.run_id = self.synced = f"run_{uuid.uuid4().hex[:12]}"
        self.status, self.cancelling, self.text, self.paused = "running", False, "", False
        self.closed = self.closed and not reopen
        self.pending.clear()
        self.push(chat.event("RUN_STARTED", threadId=self.id, runId=self.run_id))

    def follow(self):
        """Stream hq web's turn from t3_thread_read until it ends. While T3 Code waits on the human it posts one
        t3.waiting notice and goes on reading, so the reply streams on once the human answers in T3 Code. T3Error
        when no run starts within STARTUP seconds, or the thread has failed before one did."""
        started, deadline = False, time.monotonic() + STARTUP
        while not self.cancelling:
            thread, got = self.poll()
            started = got or started
            status = str(thread.get("status") or "")
            if self.active(thread):
                started = True
            elif started:
                if status == "failed":
                    raise T3Error("the T3 Code turn failed; Open in T3 Code shows why")
                return
            elif status == "failed":
                raise T3Error("T3 Code failed the thread before the turn started; Open in T3 Code shows why")
            elif time.monotonic() > deadline:
                raise T3Error(f"T3 Code did not start the turn within {STARTUP} seconds; Open in T3 Code shows why")
            with self.cond:
                self.cond.wait(POLL)

    def watch(self):
        """Between hq web's turns: read the thread while a page watches, and stream a turn started in T3 Code until it
        ends, paused or not, watched or not. An idle read that fails shows nothing; a failed T3 turn ends in
        RUN_ERROR."""
        while True:
            with self.cond:
                while not self.stopped:
                    mine = self.synced is not None and self.run_id == self.synced
                    if mine and self.cancelling:
                        break
                    if mine or (self.run_id is None and (self.viewers or self.nudged)):
                        left = self.due - time.monotonic()
                        if left <= 0:
                            break
                        self.cond.wait(left)
                    else:
                        self.cond.wait()
                if self.stopped:
                    return
                cancelled = self.synced is not None and self.cancelling
                self.nudged = False
            if cancelled:
                self.interrupt()
                self.end(True, None)
                continue
            try:
                found = self.poll(watcher=True)
            except T3Error as e:
                if self.synced:
                    self.end(False, str(e))
                found = None
            if self.synced and found:
                thread = found[0]
                if not self.active(thread):
                    self.end(False, "the T3 Code turn failed; Open in T3 Code shows why"
                             if thread.get("status") == "failed" else None)
            with self.cond:
                self.due = time.monotonic() + (POLL if self.synced else IDLE_POLL)

    def listed(self, item: dict):
        """The thread's t3_thread_list entry, every LIST_POLL seconds. A new settle in T3 Code closes the chat; a turn
        under way or a run hq web has not seen opens it again and wakes the watcher, which reads the thread. Nothing
        while hq web follows a turn: its reads see everything."""
        status, run = str(item.get("status") or ""), str(item.get("latestRunId") or "") or None
        with self.cond:
            if self.run_id is not None or self.stopped:
                return
            if item.get("settled") and item.get("settledAt") != self.settled_seen:
                self.settled_seen = item.get("settledAt")
                self.last_run = run or self.last_run  # the settle covers every run so far, seen or not
                if not self.closed:
                    self.closed, self.updated_at = True, chat.now()
                    self.cond.notify_all()
            elif status in BUSY or (run and run != self.last_run):
                self.last_run = run or self.last_run
                self.closed, self.nudged, self.due = False, True, 0.0
                self.cond.notify_all()

    def end(self, cancelled: bool, error: str | None):
        with self.cond:
            self.paused = False
            self.pending.clear()
        self.finish(cancelled, error)
        self.synced = None

    def item(self, i: dict) -> bool:
        """One t3_thread_read item as AG-UI events; True when it belongs to the running turn."""
        kind, iid, status = str(i.get("type") or ""), str(i.get("itemId") or ""), str(i.get("status") or "")
        if kind == "user_message" and iid and iid not in self.seen:
            self.seen[iid] = 0
            text = self.bridge.mcp.redact(str(i.get("text") or ""))
            if self.echo is not None and text.strip() == self.echo.strip():
                self.echo = None  # hq web's own message, shown when it was sent
            elif text:
                self.end_text()
                mid = f"msg_{uuid.uuid4().hex[:12]}"
                self.push(chat.event("TEXT_MESSAGE_START", messageId=mid, role="user"),
                          chat.event("TEXT_MESSAGE_CONTENT", messageId=mid, delta=text),
                          chat.event("TEXT_MESSAGE_END", messageId=mid))
        if not iid or kind in SILENT:
            return kind == "user_message"
        if kind in PENDING:
            if status in DONE:
                self.pending.pop(iid, None)
            else:
                self.pending[iid] = self.bridge.mcp.redact(" ".join(
                    str(x) for x in (i.get("title"), i.get("text")) if x))
            return True
        if kind == "assistant_message":
            text = self.bridge.mcp.redact(str(i.get("text") or ""))
            if status and status not in DONE:
                text = text[:max(0, len(text) - self.bridge.mcp.hold())]
            delta = text[self.seen.get(iid, 0):]
            if delta:
                if self.message_id is None or self.messages.get(iid) != self.message_id:
                    self.end_text()  # a tool call between two parts of one T3 message splits it on the page
                    self.message_id = self.messages[iid] = f"msg_{uuid.uuid4().hex[:12]}"
                    self.push(chat.event("TEXT_MESSAGE_START", messageId=self.message_id, role="assistant"))
                self.seen[iid] = self.seen.get(iid, 0) + len(delta)
                self.text += delta
                self.push(chat.event("TEXT_MESSAGE_CONTENT", messageId=self.message_id, delta=delta))
            if status in DONE and self.message_id and self.messages.get(iid) == self.message_id:
                self.end_text()
            return True
        if iid not in self.tools and iid not in self.seen:
            self.end_text()
            self.seen[iid] = 0
            self.tools[iid] = self.bridge.mcp.redact(str(i.get("title") or kind or "tool"))
            self.push(chat.event("TOOL_CALL_START", toolCallId=f"{self.run_id}_{iid}", toolCallName=self.tools[iid]))
        if iid in self.tools and status in DONE:
            del self.tools[iid]
            aid = f"{self.run_id}_{iid}"
            self.push(chat.event("TOOL_CALL_END", toolCallId=aid),
                      chat.event("TOOL_CALL_RESULT", messageId=f"result_{aid}", toolCallId=aid, content=status))
        return True

    def full_text(self, item: dict) -> str:
        """Read the rest of a truncated message via itemId + textOffset: a token cut in half would pass redaction."""
        text = str(item.get("text") or "")
        iid, offset = str(item.get("itemId") or ""), item.get("nextTextOffset")
        while iid and isinstance(offset, int) and offset >= len(text) and not self.cancelling:
            more = self.bridge.call("t3_thread_read", {"environmentId": self.bridge.environment(),
                                                       "threadId": self.thread_id, "view": "activity",
                                                       "itemId": iid, "textOffset": offset,
                                                       "maxCharsPerItem": MAX_CHARS_PER_ITEM})
            chunk = next((x for x in more.get("items") or [] if isinstance(x, dict) and x.get("itemId") == iid), None)
            if not chunk or not chunk.get("text"):
                break
            text += str(chunk["text"])
            if not chunk.get("textTruncated"):
                break
            nxt = chunk.get("nextTextOffset")
            if not isinstance(nxt, int) or nxt <= offset:
                break
            offset = nxt
        return text

    def set_permissions(self, mode: str):
        """T3 Code fixes runtimeMode when the thread launches; reject changes once launched."""
        if self.thread_id and mode != self.permissions:
            raise chat.Busy("T3 Code locks permissions when a thread starts; change them in T3 Code")
        super().set_permissions(mode)

    def interrupt(self):
        with contextlib.suppress(T3Error):  # the turn ends as cancelled on the page either way
            self.bridge.call("t3_thread_interrupt", {"environmentId": self.bridge.environment(),
                                                     "threadId": self.thread_id})

    def close(self):
        """Settle the thread in T3 Code with t3_thread_organize, then close the chat. Busy while a turn runs; a T3Error
        leaves the chat open. The thread stays listed, so a later turn in T3 Code opens the chat again."""
        with self.cond:
            if self.run_id is not None:
                raise chat.Busy(f"{self.id} is answering: cancel the turn or wait for it to end, then close it")
            tid = self.thread_id
        if tid:
            self.bridge.call("t3_thread_organize", {"environmentId": self.bridge.environment(), "threadId": tid,
                                                    "action": "settle"})
        super().close()

    def stop(self):
        """hq web is stopping: interrupt a running turn hq web started, so no agent goes on unwatched. A turn started
        in T3 Code goes on there; the watcher just stops."""
        if self.thread_id:
            self.bridge.untrack(self)
        with self.cond:
            self.stopped = True
            running = self.run_id is not None and self.run_id != self.synced
            self.cancelling = self.cancelling or running
            self.cond.notify_all()
        self.settle_permissions("cancelled")
        if running and self.thread_id:
            self.interrupt()

    def cancel(self):
        """Stop following the turn; the thread that follows it, hq web's turn or the watcher for one started in T3
        Code, then sends t3_thread_interrupt and ends it as cancelled."""
        with self.cond:
            if self.run_id is None:
                raise chat.Busy(f"{self.id} is not answering")
            self.cancelling = True
            self.paused = False
            self.pending.clear()
            self.cond.notify_all()
        self.settle_permissions("cancelled")

