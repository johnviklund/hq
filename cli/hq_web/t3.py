"""hq web's optional bridge to T3 Code over its HTTP MCP endpoint (#176).

With a T3 URL set, by --t3-url, $HQ_T3_URL or the `t3:` block of ~/.config/hq/factories.yml, each new live chat is a
real T3 Code thread: hq web launches it with t3_thread_launch, sends each message with t3_thread_send, interrupts it
on Cancel with t3_thread_interrupt, and streams the turn by polling t3_thread_read; between turns it keeps reading the
thread, so a turn started in T3 Code itself streams into the chat too (#192). One t3_thread_list call every LIST_POLL
seconds covers every chat's thread, watched or not: a thread with a new or running turn gets read, and one settled in
T3 Code closes its chat (#231). Close settles the thread with t3_thread_organize. An issue run gets an Open in T3
Code action that launches one thread on its jflow/N worktree, or the repo root, and reuses it across restarts by
looking up its title in the repo checkout's T3 project via t3_thread_list.
Without a URL nothing here runs and chats stay direct ACP (chat.py).

The bearer token comes from the environment variable `token_env` names, $HQ_T3_TOKEN by default, when it is set;
else from the OAuth sign-in `hq t3 login` or Settings stored outside git (t3_auth.py). hq web serves while signed out.
An inline token stops hq web before it serves, and every error drops the characters of every token it has used.
No local mapping file is kept in hq or .git.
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
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from hq_engine import identity
from hq_engine.settings import T3_TOKEN_ENV as TOKEN_ENV
from hq_engine.settings import check_t3, factories_file, http_url

from . import chat, t3_auth

URL_ENV = "HQ_T3_URL"
TEMPLATE = "/threads/{environmentId}/{threadId}"
RUNTIME = {"ask": "approval-required", "auto-read": "auto-accept-edits", "auto": "full-access"}
RUNTIME_INV = {v: k for k, v in RUNTIME.items()}
# T3 Code's provider instance and effort option id per roster harness, matching orchestrator_capabilities.
PROVIDER = {"claude-code": "claudeAgent", "codex": "codex", "antigravity": "antigravity", "copilot-cli": "copilot"}
PROVIDER_INV = {v: k for k, v in PROVIDER.items()}
VENDOR_BY_HARNESS = {"claude-code": "anthropic", "codex": "openai", "antigravity": "google", "copilot-cli": "github"}
EFFORT_OPTION = {"claudeAgent": "effort", "codex": "reasoningEffort", "antigravity": "thought_level"}
MAX_CHARS_PER_ITEM = 20000  # T3 Code's t3_thread_read defaults to 500 chars unless maxCharsPerItem is set
TIMEOUT = 60  # seconds for each MCP request
POLL = 0.4  # seconds between t3_thread_read calls while a turn runs
IDLE_POLL = 2  # seconds between them while the chat is idle and a page watches it (#192)
LIST_POLL = 3  # seconds between t3_thread_list calls per matched project (#231, #232)
PROJECT_REFRESH = 30  # seconds between t3_project_list refreshes
LIST_LIMIT = 100  # threads one t3_thread_list call returns, newest first: T3 Code's maximum
BUSY = ("preparing", "queued", "starting", "running", "waiting")  # a T3 thread status with a turn under way
DETAIL_READ = 65536  # bytes of an HTTP error body read, so a long token echoed in it is redacted whole
STARTUP = 30  # seconds a sent message gets to start a T3 run before the turn ends with an error
DONE = ("completed", "failed", "cancelled", "interrupted")
HOLD = 80  # characters of an open message held back past the token's length, so a secret split across two reads
# is redacted whole: the configured token at any length, and hq.redact's patterns up to HOLD characters
PENDING = ("approval_request", "user_input_request")  # items T3 Code waits on the human for; never tool calls
SILENT = ("user_message", "reasoning", "checkpoint", "notification")  # items the chat already shows or never shows
CHAT_ID_TAG = b"t3:"
ISSUE_URL_RE = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)\b")
ISSUE_SHORT_RE = re.compile(r"(?<![\w/])([\w.-]+/[\w.-]+)#(\d+)\b")
PR_URL_RE = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/\d+\b")
JFLOW_BRANCH_RE = re.compile(r"^(?:refs/heads/)?jflow/(\d+)$")
TITLE_ISSUE_RE = re.compile(
    r"https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)\b"
    r"|(?<![\w/])([\w.-]+/[\w.-]+)#(\d+)\b"
    r"|(?<![\w/#])#(\d+)\b"
    r"|\bissue\s+#?(\d+)\b",
    re.IGNORECASE,
)


def chat_id(thread_id: str) -> str:
    """Deterministic hq web chat id for a T3 Code threadId, matching chat_[0-9a-f]+."""
    return "chat_" + (CHAT_ID_TAG + str(thread_id).encode("utf-8")).hex()


def thread_id_from_chat(cid: str) -> str | None:
    """Decode the T3 Code threadId from a chat_<hex> id, or None when cid is not a T3 chat id."""
    if not cid.startswith("chat_"):
        return None
    raw_hex = cid[5:]
    if not raw_hex or len(raw_hex) % 2:
        return None
    try:
        raw = bytes.fromhex(raw_hex).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None
    if not raw.startswith("t3:"):
        return None
    tid = raw[3:]
    if not tid or any(ord(ch) < 32 or ord(ch) == 127 for ch in tid):
        return None
    return tid


def _iso_time(raw) -> str | None:
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    if isinstance(raw, (int, float)) and raw > 0:
        secs = raw / 1000.0 if raw > 1e11 else float(raw)
        return datetime.fromtimestamp(secs, timezone.utc).isoformat(timespec="seconds")
    return None


def _repo_name(raw) -> str | None:
    if isinstance(raw, str) and "/" in raw:
        return raw.strip()
    if isinstance(raw, dict):
        name = _first(raw, "full_name", "nameWithOwner", "slug")
        if isinstance(name, str) and "/" in name:
            return name.strip()
    return None


def _issue_from_entry(entry, by_name: dict[str, str]) -> tuple[str, int] | None:
    if isinstance(entry, str):
        for pat in (ISSUE_URL_RE, ISSUE_SHORT_RE):
            m = pat.search(entry)
            if m and m[1].casefold() in by_name:
                return by_name[m[1].casefold()], int(m[2])
        return None
    if not isinstance(entry, dict):
        return None
    for key in ("url", "html_url", "issueUrl", "ref", "key", "issue"):
        val = entry.get(key)
        if isinstance(val, str):
            found = _issue_from_entry(val, by_name)
            if found:
                return found
    num = _first(entry, "number", "issueNumber")
    if isinstance(num, int) or (isinstance(num, str) and num.isdigit()):
        repo = _repo_name(entry.get("repo") or entry.get("repository"))
        if not repo and entry.get("owner") and (entry.get("repo") or entry.get("name")):
            repo = f"{entry['owner']}/{entry.get('repo') or entry.get('name')}"
        if repo and repo.casefold() in by_name:
            return by_name[repo.casefold()], int(num)
    return None


def parse_linked_issues(found: dict, factory_repos: list[str]) -> tuple[str, int] | None:
    """First factory-repo issue returned by list_thread_issues, so later Backlog spillovers do not hijack the thread."""
    entries = found.get("issues") or found.get("links") or found.get("items") or []
    if not isinstance(entries, list):
        return None
    by_name = {r.casefold(): r for r in factory_repos}
    for entry in entries:
        hit = _issue_from_entry(entry, by_name)
        if hit:
            return hit
    return None


def pr_branch_issue(item: dict, factory_repos: list[str], project_repos: list[str]) -> tuple[str, int] | None:
    """Issue inferred from a linked pull request's jflow/<N> branch."""
    prs: list[dict] = []
    for key in ("pullRequest", "pr"):
        val = item.get(key)
        if isinstance(val, dict):
            prs.append(val)
    for key in ("pullRequests", "linkedPullRequests", "prs"):
        val = item.get(key)
        if isinstance(val, list):
            prs += [x for x in val if isinstance(x, dict)]
    if not prs:
        return None
    by_name = {r.casefold(): r for r in factory_repos}
    for pr in prs:
        head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
        branch = _first(pr, "headRefName", "headRef", "branch", "headBranch", "sourceBranch") or head.get("ref")
        if not isinstance(branch, str):
            continue
        m = JFLOW_BRANCH_RE.match(branch.strip())
        if not m:
            continue
        repo = None
        url = _first(pr, "url", "html_url", "htmlUrl")
        if isinstance(url, str):
            um = PR_URL_RE.search(url)
            if um:
                repo = um[1]
        if not repo:
            repo = _repo_name(pr.get("repo") or pr.get("repository"))
        if not repo and pr.get("owner") and (pr.get("repo") or pr.get("name")):
            repo = f"{pr['owner']}/{pr.get('repo') or pr.get('name')}"
        if not repo and len(project_repos) == 1:
            repo = project_repos[0]
        if repo and repo.casefold() in by_name:
            return by_name[repo.casefold()], int(m[1])
    return None


def title_issue(title: str, factory_repos: list[str], project_repos: list[str]) -> tuple[str, int] | None:
    """Issue inferred from a thread title: explicit URL or owner/repo#N, or #N / Issue N when one repo is in scope."""
    by_name = {r.casefold(): r for r in factory_repos}
    for m in TITLE_ISSUE_RE.finditer(title or ""):
        if m[1]:
            repo, num = by_name.get(m[1].casefold()), int(m[2])
        elif m[3]:
            repo, num = by_name.get(m[3].casefold()), int(m[4])
        else:
            repo, num = (project_repos[0] if len(project_repos) == 1 else None), int(m[5] or m[6])
        if repo:
            return repo, num
    return None


def _seat_from_thread(item: dict, fallback: dict) -> dict:
    sel = item.get("modelSelection")
    if not isinstance(sel, dict) or not sel.get("model"):
        return dict(fallback)
    inst = str(sel.get("instanceId") or "")
    harness = PROVIDER_INV.get(inst, inst)
    effort_id = EFFORT_OPTION.get(inst)
    effort = ""
    for opt in sel.get("options") or []:
        if isinstance(opt, dict) and (opt.get("id") == effort_id or opt.get("id") in EFFORT_OPTION.values()):
            effort = str(opt.get("value") or "")
            break
    vendor = VENDOR_BY_HARNESS.get(harness) or str(fallback.get("vendor") or "")
    return {"harness": harness, "model": str(sel["model"]), "vendor": vendor, "effort": effort}


def _thread_sig(item: dict) -> tuple:
    return (item.get("status"), item.get("latestRunId"), item.get("activeRunId"), item.get("updatedAt"),
            *map(item.get, ("worktreePath", "pullRequest", "pr", "pullRequests", "linkedPullRequests", "prs")),
            item.get("settled"), item.get("settledAt"), item.get("title"), item.get("pendingRequestCount"))


def _on_run(own: Path) -> list[int]:
    """The issue whose jflow/<N> branch a worktree is on, if any, from the worktree's own git folder."""
    return [int(n) for n in JFLOW_BRANCH_RE.findall((own / "HEAD").read_text().strip().removeprefix("ref: "))]


def _in_background(thread: dict) -> bool:
    """T3 Code says status waiting while the agent waits on its own background commands or a child thread, with no
    run active and nothing asked of the human: work goes on, so hq web neither pauses nor ends the turn."""
    tasks = thread.get("pendingBackgroundTasks")
    background = (isinstance(tasks, list) and bool(tasks)) or thread.get("blockedOnThreadWait") is True
    return thread.get("status") == "waiting" and background


def _is_busy(item: dict) -> bool:
    count = item.get("pendingRequestCount")
    return (str(item.get("status") or "") in BUSY or bool(item.get("activeRunId"))
            or (isinstance(count, int) and count > 0))


class T3Error(Exception):
    pass


class T3NotFound(T3Error):
    """T3 Code reported that the requested thread does not exist or is forbidden."""


NOT_FOUND_RE = re.compile(r"not found|does not exist|no such|unknown thread|forbidden", re.I)


# ---------------------------------------------------------------- configuration

def settings(h, flag_url: str | None, data: dict) -> dict | None:
    """The T3 bridge's settings, or None when no URL is set and chats stay direct ACP. HqError on an inline token,
    an unknown key, a bad URL or a missing token, before hq web serves."""
    file = factories_file()
    block = data.get("t3") or {}
    errors = check_t3(data["t3"]) if data.get("t3") is not None else []
    if errors:
        raise h.HqError(f"{file}: {errors[0]}")
    raw = flag_url or os.environ.get(URL_ENV) or block.get("url")
    if not raw:
        return None
    where = "--t3-url" if flag_url else f"${URL_ENV}" if os.environ.get(URL_ENV) else f"{file} t3.url"
    url = http_url(raw, where)
    origin = urlsplit(url)
    web = block.get("web_url") or f"{origin.scheme}://{origin.netloc}"
    env = block.get("environment_id")
    env = None if env in (None, "") else str(env)
    mode, template = block.get("open_mode") or "web", block.get("thread_url_template") or TEMPLATE
    token_env = block.get("token_env") or TOKEN_ENV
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
            raw_msg = str((reply["error"] or {}).get("message") or reply["error"])
            msg = self.redact(f"T3 Code MCP: {raw_msg}")
            if NOT_FOUND_RE.search(raw_msg):
                raise T3NotFound(msg)
            raise T3Error(msg)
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
            msg = self.redact(f"{name}: {text or 'failed'}")
            if NOT_FOUND_RE.search(text):
                raise T3NotFound(msg)
            raise T3Error(msg)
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
        self.issue_threads: dict[tuple, str] = {}  # owner/repo#N, factory and workspace to threadId cache; falls back to t3_thread_list
        self.lock = threading.Lock()
        self.opening = threading.Lock()  # one issue launch at a time, so a double click launches one thread
        self.opening_threads = threading.Lock()  # dedup concurrent on-demand thread opens
        self.tracked: dict[str, T3Chat] = {}  # every chat's thread, by threadId, for the list poller
        self.archived: dict[str, tuple] = {}  # page 2+ settled threads: cid to (pid, entry, summary, root, places)
        self.console = None
        self.lister: threading.Thread | None = None
        self.halt = threading.Event()
        self.wake = threading.Event()
        self.matched_projects: dict[str, tuple[dict, list[str], str]] = {}  # projectId -> (factory, project_repos, root)
        self.projects_refreshed = 0.0
        self.registered: dict[str, float] = {}  # when hq web last launched a chat in a project, by projectId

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
        self.wake.set()  # discover factory threads right away without a restart

    def logout(self) -> dict:
        try:
            done = t3_auth.logout(self.cfg["url"])
        except t3_auth.AuthError as e:
            raise T3Error(self.mcp.redact(str(e))) from None
        self.mcp.ready = False
        return dict(done, warning=self.mcp.redact(done["warning"]) if done["warning"] else None)

    def call(self, name: str, arguments: dict) -> dict:
        return self.mcp.call(name, arguments)

    def start_poller(self, console):
        """Start background project and thread discovery for console; safe to call while signed out."""
        with self.lock:
            self.console = console
            if self.lister is None:
                self.lister = threading.Thread(target=self.list_threads, daemon=True, name="hq-web-t3-list")
                self.lister.start()

    def register_project(self, factory: dict, project_repos: list[str], folder: Path, project_id: str | None):
        if not project_id:
            return
        with self.lock:
            self.registered[str(project_id)] = time.monotonic()
            self.matched_projects.setdefault(str(project_id), (factory, list(project_repos), str(folder.resolve())))

    def follows(self, console, pid: str, factory: dict) -> bool:
        """Whether hq web may still read this project: it is matched, and its factory is served."""
        return pid in self.matched_projects and console.serving.serves(factory)

    def withdraw(self, console) -> set[str]:
        """Forget the projects of factories hq web stopped serving, and of repos now shared with one (#357)."""
        with self.lock:
            gone = {pid for pid, (f, repos, root) in self.matched_projects.items() if not console.serving.serves(f)
                    or (root != str(f["root"].resolve()) and any(map(console.serving.is_shared, repos)))}
            self.matched_projects = {k: v for k, v in self.matched_projects.items() if k not in gone}
            self.archived = {k: v for k, v in self.archived.items() if v[0] not in gone}
            self.projects_refreshed = 0.0
        return gone

    def track(self, c: T3Chat):
        """List the chat's thread from now on; starts the poller if not running."""
        with self.lock:
            self.tracked[str(c.thread_id)] = c
            if self.lister is None:
                self.lister = threading.Thread(target=self.list_threads, daemon=True, name="hq-web-t3-list")
                self.lister.start()

    def untrack(self, c: T3Chat):
        with self.lock:
            if self.tracked.get(str(c.thread_id)) is c:
                self.tracked.pop(str(c.thread_id), None)

    def stop(self):
        self.halt.set()
        self.wake.set()

    def workspace_map(self, console) -> dict[str, tuple[dict, list[str]]]:
        """Map each factory root and connected repo checkout to (factory, project_repos); first factory wins. A repo
        that a factory hq web does not serve connects too matches nothing: its threads may be that factory's."""
        workspaces: dict[str, tuple[dict, list[str]]] = {}
        for f in console.factories:
            try:
                repos = console.h.connected_repos(f["root"])
            except console.h.HqError:
                repos = []
            workspaces.setdefault(str(f["root"].resolve()), (f, list(repos)))
            for repo in repos:
                if console.hidden(f["root"], repo) is True:
                    continue
                try:
                    checkout = console.h.find_checkout(f["root"], repo)
                except console.h.HqError:
                    continue
                workspaces.setdefault(str(checkout.resolve()), (f, [repo]))
        return workspaces

    def _list_projects(self) -> list[dict]:
        """Every T3 project across all cursor pages."""
        out, cursor, seen = [], None, set()
        for _ in range(50):
            params = {"environmentId": self.environment()}
            if cursor is not None:
                params["cursor"] = cursor
            found = self.call("t3_project_list", params)
            out += [p for p in found.get("projects") or [] if isinstance(p, dict)]
            nxt = found.get("nextCursor")
            if nxt is None or nxt in seen:
                break
            seen.add(nxt)
            cursor = nxt
        return out

    def refresh_projects(self, console) -> dict[str, tuple[dict, list[str], str]]:
        """List T3 projects and match them against factories' roots and connected repo checkouts."""
        began = time.monotonic()
        projects = self._list_projects()
        workspaces = self.workspace_map(console)  # after the slow call, so it holds today's owners
        matched: dict[str, tuple[dict, list[str], str]] = {}
        by_root: dict[str, str] = {}
        for p in projects:
            root = _first(p, "workspaceRoot", "cwd", "path")
            pid = _first(p, "projectId", "id")
            if not root or not pid:
                continue
            key = str(Path(str(root)).resolve())
            by_root[key] = str(pid)
            hit = workspaces.get(key)
            if hit is not None:
                matched[str(pid)] = (hit[0], list(hit[1]), key)
        with self.lock:
            self.projects.update(by_root)
            self.matched_projects = {**{pid: at for pid, at in self.matched_projects.items() if self.registered.get(pid, 0) >= began}, **matched}
            self.projects_refreshed = time.monotonic()
        return matched

    def resolve_issue(self, tid: str, item: dict, factory_repos: list[str],
                      project_repos: list[str], linked: dict | None = None) -> tuple[tuple[str, int] | None, str | None]:
        """Resolve a thread's primary issue: linked issues first, or `linked` while T3 Code gives none, then PR jflow/<N>, the run's worktree, then title."""
        with contextlib.suppress(T3Error):
            linked = self.call("list_thread_issues", {"threadId": tid})
        if isinstance(linked, dict):
            found = parse_linked_issues(linked, factory_repos)
            if found is not None:
                return found, "linked"
        found = pr_branch_issue(item, factory_repos, project_repos)
        if found is not None:
            return found, "pr"
        with contextlib.suppress(identity.Broken, OSError, LookupError, TypeError, ValueError, StopIteration):  # no worktree any more
            folder = Path(item["worktreePath"])
            [number] = _on_run(identity.layout(folder)[0])
            return next((r, number) for r in factory_repos if r.casefold() == identity.inspect(folder).repo), "worktree"
        found = title_issue(str(item.get("title") or ""), factory_repos, project_repos)
        if found is not None:
            return found, "title"
        return None, None

    def _build_chat(self, console, item: dict, factory: dict, project_repos: list[str], project_id: str) -> T3Chat:
        tid = str(item["threadId"])
        try:
            factory_repos = console.h.connected_repos(factory["root"])
        except console.h.HqError:
            factory_repos = []
        issue, source = self.resolve_issue(tid, item, factory_repos, project_repos)
        title = self.mcp.redact(str(item.get("title") or "").strip()) or tid
        fallback_seat = chat.seat_info(console.h, factory["root"], issue[0] if issue else None) or \
            {"harness": "", "model": "", "vendor": "", "effort": ""}
        seat = _seat_from_thread(item, fallback_seat)
        perms = RUNTIME_INV.get(str(item.get("runtimeMode") or ""), console.default_permissions)
        created = _iso_time(item.get("createdAt")) or _iso_time(item.get("updatedAt")) or chat.now()
        updated = _iso_time(item.get("updatedAt")) or _iso_time(item.get("settledAt")) or created
        busy = _is_busy(item)
        settled = bool(item.get("settled")) and not busy
        c = T3Chat(self, factory, factory_repos, seat, issue, title, perms, thread_id=tid, project_id=project_id,
                   loaded=False, started_at=created, updated_at=updated)
        c.closed = settled
        c.settled_seen = item.get("settledAt") if settled else None
        c.status = "running" if busy else ("failed" if str(item.get("status") or "") == "failed" else "idle")
        c.last_run = str(item.get("latestRunId") or item.get("activeRunId") or "") or None
        c.issue_sig = _thread_sig(item)
        c.issue_source = source
        c.worktree = item.get("worktreePath")
        c.console, c.places = console, {(r, console.common_dir(factory["root"], r)) for r in factory_repos} | self.archived.get(c.id, (set(),))[-1]
        console.shows(c)
        return c

    def workspace_runs(self, console, worktree, project, places: frozenset[tuple], look) -> tuple[set[tuple], set[str] | None]:
        """A thread's repo and git folder now, and its worktree's runs: on its branch, in its git folder, or named by hq's own path once it is gone. None: hq cannot tell."""
        try:
            folder = Path(os.path.realpath(worktree or self.matched_projects[project][2]))
            dirs = look(identity.layout, folder)
            if dirs is None and not (worktree and os.path.lexists(worktree)):
                return set(), {f"{r}#{int(folder.name)}" for r, _ in places if folder.name.isdecimal() and str(folder) == os.path.realpath(console.h.worktree_home() / r / folder.name)}
            own, common = (os.path.isdir(folder / ".git") or look(identity.check_files, folder)) and dirs
            repos = {r for r, at in places if at == common}  # a known checkout needs no remote
            if not repos and (name := console.cached(("worktree", own), False, lambda: identity.inspect(folder).repo)):
                repos = {next((r for r, _ in places if r.casefold() == name), name)}
            numbers = () if own == common else (*_on_run(own), *(n for n, (at, _) in look(console.scan, common).items() if own in [run.parents[1] for run in at]))  # a main checkout's archive is not the thread's
            return {(r, common) for r in repos}, {f"{r}#{n}" for r in repos for n in numbers} if repos or own == common else None
        except (identity.Broken, OSError, LookupError, ValueError, TypeError, AttributeError):  # also a worktree without `.git`, a lost project, or no scan
            return set(), None

    def discover_thread(self, console, item: dict, factory: dict, project_repos: list[str], project_id: str) -> T3Chat:
        """Create and track a read-free T3Chat for a discovered non-subagent factory thread."""
        cid = chat_id(str(item["threadId"]))
        with console.lock:
            existing = console.chats.get(cid)
        if existing is not None:
            if isinstance(existing, T3Chat):
                existing.listed(item)
                self.update_thread_meta(existing, item, project_repos)
            return existing
        c = self._build_chat(console, item, factory, project_repos, project_id)
        c.on_change = console.bump_state
        with console.lock:
            if cid in console.chats:
                return console.chats[cid]
            console.chats[cid] = c
        with self.lock:
            self.archived.pop(cid, None)
        console.bump_state()
        self.track(c)
        if _is_busy(item):
            with c.cond:
                c.nudged, c.due = True, 0.0
                c.ensure_watcher()
                c.cond.notify_all()
        return c

    def update_thread_meta(self, c: T3Chat, item: dict, project_repos: list[str]):
        """Refresh title and issue resolution when a thread's list signature changes; zero calls while unchanged."""
        raw_title = str(item.get("title") or "").strip()
        if raw_title:
            redacted = self.mcp.redact(raw_title)
            if redacted != c.title:
                with c.cond:
                    c.title = redacted
                    c._changed()
        sig = _thread_sig(item)
        if c.issue_sig == sig:
            return
        c.issue_sig = sig
        c.worktree = item.get("worktreePath")
        known = {"issues": ["{}#{}".format(*c.issue)]} if c.issue_source == "linked" else None
        issue, source = self.resolve_issue(str(c.thread_id), item, c.repos, project_repos, known)
        if issue is not None:
            with c.cond:
                changed = c.issue != issue
                c.issue = issue
                c.issue_source = source
                if changed:
                    c._changed()

    def poll_projects(self, console):
        """Discover and follow non-subagent factory threads across all pages of each matched project."""
        if not self.matched_projects or time.monotonic() - self.projects_refreshed >= PROJECT_REFRESH:
            self.refresh_projects(console)
        with self.lock:
            projects = dict(self.matched_projects)
        for pid, (factory, project_repos, _) in projects.items():
            if self.halt.is_set():
                return
            self._poll_project(console, pid, factory, project_repos)

    def _record_archived(self, console, item: dict, pid: str, factory: dict, project_repos: list[str]) -> str:
        tid = str(item["threadId"])
        cid = chat_id(tid)
        sig = _thread_sig(item)
        with self.lock:
            hit = self.archived.get(cid)
        if hit is not None and hit[0] == pid and _thread_sig(hit[1]) == sig:
            return cid
        meta = console._factory_meta(factory)[1]
        factory_repos = meta["repos"]
        title = self.mcp.redact(str(item.get("title") or "").strip()) or tid
        issue, _ = self.resolve_issue(tid, item, factory_repos, project_repos, {"issues": [hit[2]["issue"]]} if hit else None)
        fallback_seat = meta.get("seat") or {"harness": "", "model": "", "vendor": "", "effort": ""}
        seat = _seat_from_thread(item, fallback_seat)
        perms = RUNTIME_INV.get(str(item.get("runtimeMode") or ""), console.default_permissions)
        created = _iso_time(item.get("createdAt")) or _iso_time(item.get("updatedAt")) or chat.now()
        updated = _iso_time(item.get("updatedAt")) or _iso_time(item.get("settledAt")) or created
        summary = {
            "id": cid, "factory": factory["id"], "title": title, "status": "closed", "question": None,
            "issue": f"{issue[0]}#{issue[1]}" if issue else None, "active": False, "seat": seat,
            "permissions": perms, "started_at": created, "updated_at": updated, "backend": "t3",
            "t3": {"threadId": tid, "url": self.link(tid)},
        }
        places = {(r, console.common_dir(factory["root"], r)) for r in factory_repos} | (hit[-1] if hit else set())
        with self.lock:
            self.archived[cid] = (pid, item, summary, factory["root"], places)
        return cid

    def _ingest_page(self, console, found: dict, pid: str, factory: dict, project_repos: list[str],
                     allow_settled: bool, seen_archived: set[str] | None = None):
        for item in found.get("threads") or []:
            if not isinstance(item, dict) or not item.get("threadId") or item.get("parentThreadId"):
                continue
            if item.get("projectId") and str(item["projectId"]) != pid:
                continue
            if not self.follows(console, pid, factory):
                return  # withdrawn while this page was read
            tid = str(item["threadId"])
            with self.lock:
                c = self.tracked.get(tid)
            if c is not None:
                self.update_thread_meta(c, item, project_repos)  # first, since `listed` may wake a read
                c.listed(item)
                with self.lock:
                    self.archived.pop(c.id, None)
            elif allow_settled or not item.get("settled") or _is_busy(item):
                self.discover_thread(console, item, factory, project_repos, pid)
            else:
                cid = self._record_archived(console, item, pid, factory, project_repos)
                if seen_archived is not None:
                    seen_archived.add(cid)

    def _poll_project(self, console, pid: str, factory: dict, project_repos: list[str]):
        cursor, seen_cursors, seen_archived = None, set(), set()
        for _ in range(50):
            if self.halt.is_set() or not self.follows(console, pid, factory):
                return
            args = {"environmentId": self.environment(), "projectId": pid, "limit": LIST_LIMIT}
            if cursor is not None:
                args["cursor"] = cursor
            found = self.call("t3_thread_list", args)
            self._ingest_page(console, found, pid, factory, project_repos, allow_settled=(cursor is None),
                              seen_archived=seen_archived)
            nxt = found.get("nextCursor")
            if not isinstance(nxt, int) or nxt in seen_cursors:
                break
            seen_cursors.add(nxt)
            cursor = nxt
        with self.lock:
            for cid in [k for k, v in self.archived.items() if v[0] == pid and k not in seen_archived]:
                self.archived.pop(cid, None)

    def list_threads(self):
        """Every LIST_POLL seconds, discover and poll matched factory projects. Runs immediately on startup and after
        OAuth sign-in; silent while signed out or when T3 Code is unreachable."""
        while not self.halt.is_set():
            self.wake.clear()
            if self.console is not None and self.creds.source():
                with contextlib.suppress(T3Error, OSError, self.console.h.HqError):  # a fault that comes meanwhile waits too
                    self.console.recheck()
                    if not self.console.serving.fault:
                        self.poll_projects(self.console)
            self.wake.wait(LIST_POLL)

    def read_thread(self, thread_id: str, after: int = -1, cancelling=None) -> tuple[list[dict], dict, int]:
        """Every page of items after `after`, each truncated message read whole, the thread state, and next position."""
        open_at, items, found, nxt = [], [], {}, None
        while True:  # every page before the turn's state counts: the last page may hold its end
            found = self.call("t3_thread_read", {"environmentId": self.environment(), "threadId": thread_id,
                                                 "view": "activity", "afterPosition": after,
                                                 "maxCharsPerItem": MAX_CHARS_PER_ITEM})
            page = [i for i in found.get("items") or [] if isinstance(i, dict)]
            items += [dict(i, text=self.full_text(thread_id, i, cancelling))
                      if i.get("type") in ("assistant_message", "user_message") and i.get("textTruncated") else i
                      for i in page]
            open_at += [int(i["position"]) for i in page if isinstance(i.get("position"), int)
                        and i.get("status") not in DONE]
            nxt = found.get("nextPosition")
            if not found.get("hasMore") or not isinstance(nxt, int) or nxt <= after:
                break
            after = nxt
        next_pos = (min(open_at) - 1) if open_at else (nxt if isinstance(nxt, int) else after)
        return items, found.get("thread") or {}, next_pos

    def full_text(self, thread_id: str, item: dict, cancelling=None) -> str:
        """Read the rest of a truncated message via itemId + textOffset: a token cut in half would pass redaction."""
        text = str(item.get("text") or "")
        iid, offset = str(item.get("itemId") or ""), item.get("nextTextOffset")
        while iid and isinstance(offset, int) and offset >= len(text) and not (cancelling and cancelling()):
            more = self.call("t3_thread_read", {"environmentId": self.environment(), "threadId": thread_id,
                                                "view": "activity", "itemId": iid, "textOffset": offset,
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

    def open_thread(self, console, tid: str) -> T3Chat | None:
        """Load an older factory thread on demand by threadId, refusing subagents and unrelated projects (None -> 404).
        Only a thread that a served factory's project lists is read, so no other HQ's transcript is (#357)."""
        cid = chat_id(tid)
        with self.opening_threads:
            with console.lock:
                existing = console.chats.get(cid)
            if existing is not None:
                return existing
            if cid not in self.archived:
                self.poll_projects(console)
                with console.lock:
                    existing = console.chats.get(cid)
                if existing is not None or cid not in self.archived:
                    return existing
            hit = self.archived.get(cid)
            if hit is None or console.refuses(hit[3], hit[2]["issue"], hit[4], None, (hit[1].get("worktreePath"), hit[0])):
                return None
            try:
                items, thread, next_pos = self.read_thread(tid, -1)
            except T3NotFound:
                return None
            if not isinstance(thread, dict) or not thread.get("threadId") or thread.get("parentThreadId"):
                return None
            pid = _first(thread, "projectId")
            if not pid:
                return None
            pid = str(pid)
            with self.lock:
                match = self.matched_projects.get(pid)
            if match is None or not console.serving.serves(match[0]):
                return None
            factory, project_repos, _ = match
            c = self._build_chat(console, {**hit[1], **thread}, factory, project_repos, pid)
            c.on_change = console.bump_state
            c.hydrate(preloaded=(items, thread, next_pos))
            with console.lock:
                if cid in console.chats:
                    return console.chats[cid]
                console.chats[cid] = c
            with self.lock:
                self.archived.pop(cid, None)
            console.bump_state()
            self.track(c)
            return c

    def environment(self) -> str:
        if not self.env:
            found = self.call("t3_environment_read", {})
            env = _first(found, "environmentId") or _first(found.get("environment") or {}, "environmentId", "id")
            if not env:
                raise T3Error("t3_environment_read named no environmentId; set t3.environment_id")
            self.env = str(env)
        return self.env

    def _find_project(self, folder: Path) -> str | None:
        """The existing T3 project id whose workspace root is folder, or None."""
        key = str(folder.resolve())
        with self.lock:
            if key in self.projects:
                return self.projects[key]
        for p in self._list_projects():
            root = _first(p, "workspaceRoot", "cwd", "path")
            pid = _first(p, "projectId", "id")
            if root and pid and str(Path(str(root)).resolve()) == key:
                with self.lock:
                    self.projects[key] = str(pid)
                return str(pid)
        return None

    def project(self, folder: Path, still=lambda: None) -> str:
        """The T3 project whose workspace root is folder, registered when T3 Code has none."""
        pid = self._find_project(folder)
        if not pid:
            key = str(folder.resolve())
            still()
            made = self.call("t3_project_create", {"environmentId": self.environment(), "workspaceRoot": key,
                                                   "title": folder.name})
            pid = _first(made, "projectId", "id") or _first(made.get("project") or {}, "projectId", "id")
            if not pid:
                raise T3Error(f"T3 Code gave no project id for {key}")
            with self.lock:
                self.projects[key] = str(pid)
        return str(pid)

    def _find_issue_thread(self, folder: Path, title: str, worktree: Path | None) -> str | None:
        """Newest non-subagent thread with exact title in folder's T3 project, open or settled."""
        pid = self._find_project(folder)
        if not pid:
            return None
        cursor, seen = None, set()
        for _ in range(50):
            args = {"environmentId": self.environment(), "projectId": pid, "limit": LIST_LIMIT}
            if cursor is not None:
                args["cursor"] = cursor
            found = self.call("t3_thread_list", args)
            for item in found.get("threads") or []:
                if not isinstance(item, dict) or not item.get("threadId") or item.get("parentThreadId"):
                    continue
                if item.get("projectId") and str(item["projectId"]) != pid:
                    continue
                if str(item.get("title") or "").strip() == title and (item.get("worktreePath") or None) == (worktree and str(worktree)):
                    return str(item["threadId"])
            nxt = found.get("nextCursor")
            if nxt is None or nxt == "" or nxt in seen:
                break
            seen.add(nxt)
            cursor = nxt
        return None

    def link(self, thread_id: str) -> str:
        env = self.env or ""
        if self.cfg["open_mode"] == "desktop":
            return f"t3-thread://v2/{env}/{thread_id}"
        path = self.cfg["thread_url_template"].replace("{environmentId}", env).replace("{threadId}", thread_id)
        return self.cfg["web_url"].rstrip("/") + "/" + path.lstrip("/")

    def launch(self, folder: Path, title: str, seat: dict, runtime: str, worktree: Path | None = None,
               still=lambda: None) -> str:
        """A new T3 thread on folder's project, in worktree when given, else its root; no turn starts.
        `still` raises when the run is no longer the factory's: asked right before each call that makes something."""
        provider = PROVIDER.get(seat["harness"], seat["harness"])
        selection = {"instanceId": provider, "model": seat["model"]}
        effort_key = EFFORT_OPTION.get(provider)
        if seat.get("effort") and effort_key:
            selection["options"] = [{"id": effort_key, "value": seat["effort"]}]
        args = {"environmentId": self.environment(), "projectId": self.project(folder, still), "title": title,
                "modelSelection": selection, "runtimeMode": runtime,
                "workspaceStrategy": {"type": "existing_worktree", "worktreePath": str(worktree)} if worktree
                else {"type": "root"}}
        still()
        found = self.call("t3_thread_launch", args)
        tid = _first(found, "threadId") or _first(found.get("thread") or {}, "threadId", "id")
        if not tid:
            raise T3Error("t3_thread_launch gave no threadId")
        return str(tid)

    def open_issue(self, key: str, folder: Path, seat: dict, worktree: Path | None, issue_url: str = "",
                   find: bool = True, *, root: Path, still) -> dict:
        """The issue run's T3 thread and its link: launched once, then reused before and after restarts. Without `find`,
        an older thread of the same title is not reused, since in a shared repo it may be another factory's."""
        with self.opening:
            still()  # raises when the run is no longer the factory's, now that the wait is over
            tid = self.issue_threads.get((key, root, folder, worktree))
            reused = tid is not None
            if not tid:
                number = key.rsplit("#", 1)[1]
                title = f"jflow/{number} {key}"
                tid = self._find_issue_thread(folder, title, worktree) if find else None
                if tid:
                    reused = True
                    self.issue_threads[key, root, folder, worktree] = tid
                else:
                    tid = self.launch(folder, title, seat, RUNTIME["ask"], worktree, still)
                    self.issue_threads[key, root, folder, worktree] = tid
                    if issue_url:
                        still()
                        with contextlib.suppress(T3Error):  # linking is best-effort; the thread is already open
                            self.call("link_issue", {"threadId": tid, "url": issue_url})
            still()  # and before the page learns of it
        return {"threadId": tid, "url": self.link(tid), "reused": reused,
                "workspace": str(worktree) if worktree else "root"}


# ---------------------------------------------------------------- a T3-backed chat

class T3Chat(chat.Chat):
    """A live chat whose turns run in one T3 Code thread: the same session in hq web and in T3 Code. Once the thread
    exists a watcher keeps reading it between hq web's turns (#192): every IDLE_POLL seconds while a page watches the
    chat, and every POLL seconds through a turn started in T3 Code itself, which it streams as a run of its own. With
    no page watching, the bridge's list poller wakes it once the thread's entry shows a new or running turn."""

    def __init__(self, bridge: Bridge, *args, thread_id: str | None = None, project_id: str | None = None,
                 loaded: bool = True, started_at: str | None = None, updated_at: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.bridge = bridge
        self.thread_id: str | None = str(thread_id) if thread_id else None
        self.project_id: str | None = str(project_id) if project_id else None
        if self.thread_id:
            self.id = chat_id(self.thread_id)
        if started_at:
            self.started_at = started_at
        if updated_at:
            self.updated_at = updated_at
        self.loaded = loaded  # False on idle discovered threads until opened or moved
        self.last_read_at = 0.0
        self.issue_sig: tuple | None = None
        self.issue_source: str | None = None
        self.worktree: str | None = None  # its thread's own; without one it works in its project's root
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

    def ensure_watcher(self):
        """Start the background watcher thread once, under cond."""
        if self.thread_id and self.watcher is None and not self.stopped:
            self.watcher = threading.Thread(target=self.watch, daemon=True)
            self.watcher.start()

    def act(self, name: str, **args) -> dict:
        """A T3 Code call that changes the thread, if it may still show. A stop always ends hq web's own turns."""
        args = {"environmentId": self.bridge.environment(), "threadId": self.thread_id, **args}
        if self.held() and not self.stopped:
            raise T3Error("this chat's run belongs to another factory or cannot be read, so hq web left it as it is")
        return self.bridge.call(name, args)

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
        """A page starts or stops watching: the first one in reads T3 Code unless just hydrated."""
        with self.cond:
            super().viewer(delta)
            if delta > 0:
                self.due = time.monotonic() + IDLE_POLL if time.monotonic() - self.last_read_at < 0.5 else 0.0
                self.ensure_watcher()

    def hydrate(self, preloaded: tuple[list[dict], dict, int] | None = None):
        """Load a discovered thread's history from t3_thread_read once, keeping updated_at and settled state intact."""
        with self.reading:
            if self.loaded or self.stopped or not self.thread_id or self.held():
                return
            if preloaded is not None:
                items, thread, self.position = preloaded
            else:
                try:
                    items, thread = self.read()
                except T3Error:
                    return
            self.last_read_at = time.monotonic()
            self.last_run = str(thread.get("latestRunId") or thread.get("activeRunId") or "") or self.last_run
            if thread.get("settled"):
                self.settled_seen = thread.get("settledAt") or self.settled_seen
            busy = _is_busy(thread)
            finish_replay = False
            with self.cond:
                self.loaded = True
                if self.run_id is not None or self.stopped:
                    return
                if not items and not busy:
                    self.closed = bool(thread.get("settled"))
                    self.status = "failed" if thread.get("status") == "failed" else "idle"
                    self.due = time.monotonic() + IDLE_POLL
                    self._changed()
                    return
                self.live = False
                self.begin(reopen=busy or not thread.get("settled"))
                for i in items:
                    self.known.add(str(i.get("itemId") or ""))
                    self.item(i)
                if busy:
                    self.active(thread)
                    self.live = True
                    self.due = time.monotonic() + POLL
                    self.ensure_watcher()
                else:
                    finish_replay = True
            if finish_replay:
                replay_error = "the T3 Code turn failed; Open in T3 Code shows why" \
                    if thread.get("status") == "failed" else None
                try:
                    self.end(False, replay_error, check_ready=not self.closed)
                finally:
                    with self.cond:
                        self.live = True
                        self.due = time.monotonic() + IDLE_POLL

    def send(self, text: str):
        if self.thread_id and not self.loaded:
            self.hydrate()
        super().send(text)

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
                    self.id = chat_id(tid)
                    self.project_id = self.bridge.projects.get(str(self.factory["root"].resolve()))
                    self.cond.notify_all()
                    self._changed()
                self.bridge.track(self)
            if not self.cancelling:
                sent = self.act("t3_thread_send", message=text)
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
            self.ensure_watcher()
        self.finish(self.cancelling, error)

    def waiting(self, thread: dict) -> bool:
        """T3 Code waits on the human: live T3 Code keeps status running and counts pendingRequestCount, or shows an
        open approval_request or user_input_request item; status waiting means the same, unless the agent waits on
        its own background work."""
        count = thread.get("pendingRequestCount")
        if (isinstance(count, int) and count > 0) or self.pending:
            return True
        return thread.get("status") == "waiting" and not _in_background(thread)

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
        """The turn still runs, waits on the human, or waits on the agent's background work; a new pause posts its
        one notice."""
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
        return waiting or bool(thread.get("activeRunId")) or _in_background(thread)

    def read(self) -> tuple[list[dict], dict]:
        """Every page of items after self.position, each truncated message read whole, and the thread's state.
        An open item comes back on the next read with more text; a settled one never again."""
        items, thread, self.position = self.bridge.read_thread(str(self.thread_id), self.position,
                                                               cancelling=lambda: self.cancelling)
        self.last_read_at = time.monotonic()
        return items, thread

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
                self.loaded = True
                if self.run_id is None:
                    fresh = any(str(i.get("itemId") or "") not in self.known for i in items if i.get("itemId"))
                    busy = _is_busy(thread)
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
        t3.waiting notice and goes on reading, so the reply streams on once the human answers in T3 Code. While `held`
        it reads nothing; the turn goes on in T3 Code and the next read catches up. T3Error when no run starts within
        STARTUP seconds, or the thread has failed before one did."""
        started, deadline = False, time.monotonic() + STARTUP
        while not self.cancelling:
            if self.held():
                deadline = time.monotonic() + STARTUP
                with self.cond:
                    self.cond.wait(POLL)
                continue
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
                    if self.held():
                        self.cond.wait(POLL)
                        continue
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
                    if self.cancelling:
                        self.interrupt()
                        self.end(True, None)
                    else:
                        self.end(False, str(e))
                found = None
            if self.synced and found:
                thread = found[0]
                if not self.active(thread):
                    if self.cancelling:
                        self.interrupt()
                        self.end(True, None)
                    else:
                        self.end(False, "the T3 Code turn failed; Open in T3 Code shows why"
                                 if thread.get("status") == "failed" else None)
            with self.cond:
                self.due = time.monotonic() + (POLL if self.synced else IDLE_POLL)

    def listed(self, item: dict):
        """The thread's t3_thread_list entry, every LIST_POLL seconds. A new settle in T3 Code closes the chat; a turn
        under way or a run hq web has not seen opens it again and wakes the watcher, which reads the thread. Nothing
        while hq web follows a turn: its reads see everything."""
        run = str(item.get("latestRunId") or item.get("activeRunId") or "") or None
        busy = _is_busy(item)
        updated = _iso_time(item.get("updatedAt")) or _iso_time(item.get("settledAt"))
        with self.cond:
            if self.run_id is not None or self.stopped:
                return
            if item.get("settled") and item.get("settledAt") != self.settled_seen and not busy:
                self.settled_seen = item.get("settledAt")
                self.last_run = run or self.last_run  # the settle covers every run so far, seen or not
                if not self.closed:
                    self.closed, self.updated_at = True, updated or chat.now()
                    self.cond.notify_all()
                    self._changed()
            elif busy or (run and run != self.last_run):
                self.last_run = run or self.last_run
                self.closed, self.nudged, self.due = False, True, 0.0
                self.ensure_watcher()
                self.cond.notify_all()
                self._changed()
            elif self.closed and not item.get("settled") and self.settled_seen is not None:
                self.closed, self.settled_seen = False, None
                if updated:
                    self.updated_at = updated
                self.cond.notify_all()
                self._changed()

    def end(self, cancelled: bool, error: str | None, check_ready: bool = True):
        with self.cond:
            self.paused = False
            self.pending.clear()
        self.finish(cancelled, error, check_ready=check_ready)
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
                if self.pending.pop(iid, None) is not None:
                    self._changed()
            else:
                val = self.bridge.mcp.redact(" ".join(str(x) for x in (i.get("title"), i.get("text")) if x))
                if self.pending.get(iid) != val:
                    self.pending[iid] = val
                    self._changed()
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

    def set_permissions(self, mode: str):
        """T3 Code fixes runtimeMode when the thread launches; reject changes once launched."""
        if self.thread_id and mode != self.permissions:
            raise chat.Busy("T3 Code locks permissions when a thread starts; change them in T3 Code")
        super().set_permissions(mode)

    def interrupt(self):
        with contextlib.suppress(T3Error):  # the turn ends as cancelled on the page either way
            self.act("t3_thread_interrupt")

    def close(self):
        """Settle the thread in T3 Code with t3_thread_organize, then close the chat. Busy while a turn runs; a T3Error
        leaves the chat open. The thread stays listed, so a later turn in T3 Code opens the chat again."""
        with self.cond:
            if self.run_id is not None:
                raise chat.Busy(f"{self.id} is answering: cancel the turn or wait for it to end, then close it")
            tid = self.thread_id
        if tid:
            self.act("t3_thread_organize", action="settle")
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

