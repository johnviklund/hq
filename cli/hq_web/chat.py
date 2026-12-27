"""hq web's live conductor chats: the local factories, each one's spec seat, and one ACP session per chat.

A chat runs the chosen factory's `spec` seat over ACP, the Agent Client Protocol, in the factory's root, straight from
hq web: no conductor process. Each message is one turn and one AG-UI run in the chat's thread; the ACP server stays up
between turns so the session keeps its context, and stops on Cancel, on an error and when hq web stops. A chat lives
in server memory only: nothing about it is written to disk, so a server restart starts with no chats.

ACP `session/request_permission` becomes an A2UI permission card that waits for the human's pick. A turn that names a
connected repo's issue of the chat's factory as `owner/repo#N`, a GitHub issue URL, or `#N` when the factory connects
one repo, ends with an A2UI "Start run" card for it once GitHub says it is an open issue labelled `ready-for-agent`; so
does a chat opened from a "No spec yet" card. An issue that is not ready yet, or that GitHub cannot be asked about, gets
no card and is asked about again after each later turn, until it gets its one card. Start run continues conductor in
the same chat: the card settles and `conductor <issue URL>` is the chat's next turn, on the same session or T3 thread.
"""
from __future__ import annotations

import collections
import concurrent.futures
import contextlib
import itertools
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import cards, serving

ACP_TIMEOUT = 120  # seconds for each request before the prompt: initialize, session/new or load, model and effort
CANCEL_WAIT = 5  # seconds the agent gets to end its turn after session/cancel, before its process group is killed
PERMISSION_MODES = ("ask", "auto-read", "auto")
READ_KINDS = ("read", "search", "think", "fetch")
# The ACP server for a seat, by roster harness first, then by vendor for a .jflow/config.json seat, which names none.
ACP_BY_HARNESS = {"claude-code": ["claude-agent-acp"], "codex": ["codex-acp"], "antigravity": ["agy", "acp", "--stdio"],
                  "copilot-cli": ["copilot", "--acp", "--stdio"]}
ACP_BY_VENDOR = {"anthropic": ["claude-agent-acp"], "openai": ["codex-acp"], "google": ["agy", "acp", "--stdio"]}
HARNESS_BY_BIN = {"claude-agent-acp": "claude-code", "codex-acp": "codex", "agy": "antigravity",
                  "copilot": "copilot-cli"}
# Inherited SSH/Antigravity vars that divert `agy acp` from the user's keyring login (#249), matching conductor#30.
AGY_STRIP_ENV = ("SSH_CONNECTION", "GEMINI_HOME", "ANTIGRAVITY_APP_DATA_DIR",
                 "AGY_ACP_FORCE_FILE_STORAGE", "SECURE_KEY_CONTAINER_BACKEND")
READY_LABEL = "ready-for-agent"
ISSUE_REF = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)\b|(?<![\w/])([\w.-]+/[\w.-]+)#(\d+)\b"
                       r"|(?<![\w/#])#(\d+)\b")


# ---------------------------------------------------------------- factories

def factories_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "hq" / "factories.yml"


def read_factories_config(h) -> dict:
    """Read ~/.config/hq/factories.yml when present: `hq`, `paths`, `chat_permissions` and `t3`. The retired
    `factories:` and `brains:` stop hq web with their migration errors (#283)."""
    return h.org.read_host(h)


def validate_permissions(h, mode: str, where: str = "permissions") -> str:
    if mode not in PERMISSION_MODES:
        raise h.HqError(f"{where}: invalid mode {mode!r}; use {', '.join(PERMISSION_MODES)}")
    return mode


def default_permissions(h, explicit: str | None = None) -> str:
    """Default live-chat permission mode: --chat-permissions, else factories.yml chat_permissions, else auto (#191)."""
    if explicit:
        return validate_permissions(h, explicit, "--chat-permissions")
    data = read_factories_config(h)
    raw = data.get("chat_permissions")
    if raw is None:
        return "auto"
    return validate_permissions(h, str(raw), f"{factories_file()} chat_permissions")


def save_default_permissions(h, mode: str) -> str:
    """Write chat_permissions to factories.yml, keeping its other keys; a file that is not a YAML mapping stays as it
    is and raises HqError. The write is atomic, and waits for any `hq org` command that is writing."""
    validate_permissions(h, mode, "mode")
    with h.hosts.host_lock(h):
        data = read_factories_config(h)
        data["chat_permissions"] = mode
        h.hosts.write_host(h, data)
    return mode


def factory_error(h, path: Path) -> str | None:
    """Why path is not a factory, or None: a factory is a folder with a valid hq.yml."""
    if not (path / "hq.yml").is_file():
        return f"{path} has no hq.yml"
    try:
        h.connected_repos(path)
    except h.HqError as e:
        return f"{path}/hq.yml: {str(e).splitlines()[0]}"
    return None


def discover(h, root: Path, flags: list[str], skipped: list[dict] | None = None, hq: str | None = None) -> list[dict]:
    """The local factories: the active root first, then each factory the host HQ's org.yml lists, found through
    factories.yml `paths:` or beside the HQ checkout, then each --factory, each once. Without an HQ only --root and
    --factory count. A bad --factory stops hq web; an HQ factory with no usable checkout is skipped with a warning,
    so one missing clone does not keep the page from opening. Each factory names its source; a skipped entry goes
    to `skipped` with why. A checkout and its linked worktree are one factory. A factory that another registered HQ
    owns, or whose owner is not clear, is not served: as the active root it stops hq web (serving.py).

    A factory's id is its name's slug while no other served factory has it, else its canonical id, which always works."""
    found: list[tuple[Path, str]] = [(root, "--root")]
    if h.org.host_hq(h, hq, read_factories_config(h))[0]:
        _, listed = h.org.org_factories(h, hq)
        for repo, path in listed:
            why = factory_error(h, path) if path else "no local checkout: map it under `paths:` in factories.yml " \
                                                     "or clone it beside the HQ checkout"
            if why:
                print(f"hq web: skipping org.yml factory {repo}: {why}", file=sys.stderr, flush=True)
                if skipped is not None:
                    skipped.append({"entry": repo, "warning": why})
            else:
                found.append((path, "org.yml"))
    for raw in flags:
        path = Path(os.path.expanduser(raw)).resolve()
        why = factory_error(h, path)
        if why:
            raise h.HqError(f"--factory {raw}: not a factory: {why}")
        found.append((path, "--factory"))
    sources: dict[Path, tuple[Path, str]] = {}
    for path, source in found:  # each checkout once, in order, with the first folder and source that named it
        sources.setdefault(h.main_checkout(path), (path, source))
    verdict = serving.judge(h, [path for path, _ in sources.values()], hq)
    out = []
    for path, source in sources.values():
        why = verdict["refused"].get(path)
        if why and path == root:
            raise h.HqError(f"hq web cannot serve {root}: {why}")
        if why:
            print(f"hq web: not serving {path}: {why}", file=sys.stderr, flush=True)
            if skipped is not None:
                skipped.append({"entry": verdict["repos"][path] or str(path), "warning": why})
            continue
        name = str((h.load_instance(path) or {}).get("name") or path.name)
        out.append({"id": re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "factory", "name": name, "root": path,
                    "active": path == root, "source": source, "canonical_id": verdict["ids"][path]})
    for key in ("canonical_id", "id"):  # two clones of one repo add their path; two equal slugs use the canonical id
        seen = collections.Counter(f[key] for f in out)
        for f in out:
            if seen[f[key]] > 1:
                f[key] = h.hosts.factory_id(f[key], None, f["root"]) if key == "canonical_id" else f["canonical_id"]
    return out


def spec_seat(h, root: Path, repo: str | None) -> dict:
    """The factory's `spec` seat: roster.yml's, with a per-repo override for an issue's chat, else
    .jflow/config.json's."""
    seat = None
    if (root / "roster.yml").is_file():
        roster = h.load_roster(root)
        seat = ((h.roster_repo(roster, repo).get("seats") or {}).get("spec") if repo else None) or \
            (roster.get("seats") or {}).get("spec")
        where = "roster.yml seats.spec"
    else:
        config = root / ".jflow" / "config.json"
        where = ".jflow/config.json seats.spec"
        if config.is_file():
            try:
                seat = (json.loads(config.read_text(encoding="utf-8")).get("seats") or {}).get("spec")
            except (OSError, ValueError, AttributeError) as e:
                raise h.HqError(f"{config}: cannot read: {type(e).__name__}") from e
    if not isinstance(seat, dict) or not seat.get("model") or not seat.get("vendor"):
        raise h.HqError(f"{root.name}: no spec seat with a model and vendor; set {where}")
    raw_harness = seat.get("harness")
    if raw_harness is not None:
        command = ACP_BY_HARNESS.get(str(raw_harness))
        if not command:
            raise h.policy.PolicyDenied("adapter", "unrecognized harness adapter")
    else:
        command = ACP_BY_VENDOR.get(str(seat["vendor"]))
        if not command:
            raise h.policy.PolicyDenied("adapter", "unrecognized vendor adapter")
    harness = str(raw_harness or HARNESS_BY_BIN.get(command[0]) or command[0])
    return {"harness": harness, "model": str(seat["model"]), "vendor": str(seat["vendor"]),
            "effort": str(seat.get("effort") or ""), "command": command}


def seat_info(h, root: Path, repo: str | None = None) -> dict | None:
    """Public seat fields for /api/state and Chat.summary(), or None if the factory has no readable spec seat."""
    try:
        seat = spec_seat(h, root, repo)
    except (h.HqError, h.policy.PolicyDenied):
        return None
    return {k: seat[k] for k in ("harness", "model", "vendor", "effort")}


def launch(seat: dict, *, route_env: dict[str, str] | None = None,
           local_endpoint: str | None = None) -> tuple[list[str], dict | None, dict[str, str]]:
    """The ACP server's command line, its session/new _meta and its child environment, as conductor sets them."""
    model, effort = seat["model"], seat["effort"]
    env = dict(os.environ)
    if route_env:
        env.update(route_env)
    if seat["command"][0] == "claude-agent-acp":
        return seat["command"], {"claudeCode": {"options": {"model": model, **({"effort": effort} if effort else {})}}}, env
    if seat["command"][0] == "codex-acp":
        cfg = {"model": model, **({"model_reasoning_effort": effort} if effort else {})}
        if local_endpoint:
            cfg["model_provider"] = "conductor_local"
            cfg["openai_base_url"] = local_endpoint
            cfg["model_providers"] = {
                "conductor_local": {"name": "conductor_local", "base_url": local_endpoint, "wire_api": "responses"},
            }
        env["CODEX_CONFIG"] = json.dumps(cfg)
        return seat["command"], None, env
    if seat["command"][0] == "agy":
        for name in AGY_STRIP_ENV:
            env.pop(name, None)
    return seat["command"], None, env


# ---------------------------------------------------------------- the ACP client

class AcpError(Exception):
    pass


class Acp:
    """A JSON-RPC 2.0 client for one ACP server on its stdin and stdout, in its own process group. handle(method,
    params) answers the server's notifications and requests on the thread that waits; None to a request is a
    method-not-found error. send() may run on any thread."""

    def __init__(self, args: list[str], cwd: Path, env: dict, handle):
        self.proc = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
        self.handle, self.ids, self.inbox, self.lock = handle, itertools.count(1), queue.Queue(), threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for raw in self.proc.stdout:
            try:
                message = json.loads(raw)
            except ValueError:
                continue  # a server's stray stdout line is not protocol
            if isinstance(message, dict):
                self.inbox.put(message)
        self.inbox.put(None)

    def send(self, message: dict):
        try:
            with self.lock:
                self.proc.stdin.write((json.dumps(dict(message, jsonrpc="2.0")) + "\n").encode())
                self.proc.stdin.flush()
        except (BrokenPipeError, ValueError, OSError) as e:
            raise AcpError("the ACP server exited") from e

    def start(self, method: str, params: dict) -> int:
        rid = next(self.ids)
        self.send({"id": rid, "method": method, "params": params})
        return rid

    def wait(self, rid: int, timeout: float | None = None) -> dict:
        """The result of request rid, answering the server meanwhile; AcpError on its error, its exit or a timeout."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            left = 0.2 if deadline is None else min(0.2, deadline - time.monotonic())
            if left <= 0:
                raise AcpError(f"no reply in {timeout} s")
            try:
                message = self.inbox.get(timeout=left)
            except queue.Empty:
                continue
            if message is None:
                self.inbox.put(None)  # every later wait sees the exit too
                raise AcpError(f"the ACP server exited, code {self.proc.wait()}")
            if "method" in message:
                reply = self.handle(message["method"], message.get("params") or {})
                if "id" in message:
                    with contextlib.suppress(AcpError):
                        self.send({"id": message["id"], **({"result": reply} if reply is not None else
                                                           {"error": {"code": -32601, "message": "Method not found"}})})
            elif message.get("id") == rid:
                if "error" in message:
                    raise AcpError(str((message["error"] or {}).get("message") or message["error"]))
                return message.get("result") or {}

    def request(self, method: str, params: dict, timeout: float = ACP_TIMEOUT) -> dict:
        return self.wait(self.start(method, params), timeout)

    def close(self):
        """Close stdin, give the server a moment to exit, then kill its process group, children included."""
        with contextlib.suppress(OSError):
            self.proc.stdin.close()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.proc.wait(timeout=2)
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc.wait()


# ---------------------------------------------------------------- one chat

def event(kind: str, **fields) -> dict:
    return {"type": kind, "timestamp": int(time.time() * 1000), **fields}


class Busy(Exception):
    """The request does not fit the chat's or thread's state: 409."""

    def __init__(self, message: str, *, extra: dict | None = None):
        super().__init__(message)
        self.extra = extra or {}


def issue_refs(text: str, repos: list[str]) -> list[tuple[str, int]]:
    """The connected repos' issues a text names, line by line, in order and each once."""
    by_name = {r.casefold(): r for r in repos}
    found = []
    for line in text.splitlines():
        for m in ISSUE_REF.finditer(line):
            name, number = (m[1] or m[3]), (m[2] or m[4] or m[5])
            repo = by_name.get(name.casefold()) if name else (repos[0] if len(repos) == 1 else None)
            if repo and (repo, int(number)) not in found:
                found.append((repo, int(number)))
    return found


def ready(target: tuple[str, int]) -> bool:
    """True when GitHub says repo#N is an open issue, not a pull request, labelled ready-for-agent. False on anything
    else, a failed or slow gh included, so a card never waits longer than cards.GH_TIMEOUT."""
    repo, number = target
    try:
        issue = cards.gh("api", f"repos/{repo}/issues/{number}")
    except (subprocess.SubprocessError, OSError, ValueError):
        return False
    if not isinstance(issue, dict) or issue.get("state") != "open" or issue.get("pull_request"):
        return False
    return any((label.get("name") if isinstance(label, dict) else label) == READY_LABEL
               for label in issue.get("labels") or [])


def ready_issues(targets: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """The targets that are ready to run, asked about all at once, in order."""
    if not targets:
        return []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
        return [t for t, ok in zip(targets, pool.map(ready, targets)) if ok]


def now() -> str:
    """The time a session moved, as the page shows it: UTC ISO 8601 to the second."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Chat:
    """One live chat: its AG-UI events, its ACP server and session while it runs, and its open permission cards.
    Every change notifies `cond`."""

    def __init__(self, factory: dict, repos: list[str], seat: dict, issue: tuple[str, int] | None, title: str,
                 permissions: str = "ask"):
        self.id = f"chat_{uuid.uuid4().hex[:12]}"
        self.factory, self.repos, self.seat, self.issue, self.title = factory, repos, seat, issue, title
        self.permissions = permissions if permissions in PERMISSION_MODES else "ask"
        self.cond = threading.Condition()
        self.events: list[dict] = []
        self.client: Acp | None = None
        self.session: str | None = None
        self.load_session = False  # the agent can reload a session, so a restart after Cancel keeps the context
        self.run_id: str | None = None
        self.status, self.cancelling = "new", False
        self.message_id: str | None = None  # the agent's open text message
        self.tools: dict[str, str] = {}  # open tool calls: id to title
        self.tool_kinds: dict[str, str] = {}  # known tool call kinds by ACP toolCallId
        self.text = ""  # the turn's agent text, for its issue references
        self.cards: dict[str, dict] = {}  # A2UI cards by id; a permission card's "wait" is set when it is settled
        self.offered: set[tuple[str, int]] = set()
        self.unready: list[tuple[str, int]] = [issue] if issue else []  # named, not offered yet: asked about again
        self.live = True  # False while session/load replays the history, which the page already shows
        self.viewers = 0  # pages streaming the chat's events now
        self.closed = False  # closed in hq web, or settled in T3 Code: off Active sessions until its next turn
        self.started_at = self.updated_at = now()  # when the chat opened and when it last moved
        self.on_change = None  # optional callback notified when summary-visible state changes
        self.console = None  # the Console that shows the chat, for `held`
        self.route_env: dict[str, str] = {}
        self.local_endpoint: str | None = None

    def close_client(self):
        """Close any live ACP server immediately (for example, when policy tightens between turns)."""
        with self.cond:
            client, self.client = self.client, None
        if client:
            client.close()

    def _changed(self):
        cb = self.on_change
        if cb is not None:
            cb()

    def waiting_for(self) -> str | None:
        """What this chat waits on the human for, or None when it is not waiting."""
        titles = list(dict.fromkeys(
            str(c.get("title") or "")
            for c in self.cards.values()
            if c["kind"] == "permission" and c["state"] == "waiting"
        ))
        if not titles:
            return None
        named = [t for t in titles if t]
        return f"Permission: {', '.join(named)}" if named else "Permission requested"

    def summary(self) -> dict:
        with self.cond:
            question = self.waiting_for() if self.run_id is not None and not self.closed else None
            status = "closed" if self.closed else ("waiting" if question is not None else self.status)
            return {"id": self.id, "factory": self.factory["id"], "title": self.title,
                    "status": status, "question": question,
                    "issue": f"{self.issue[0]}#{self.issue[1]}" if self.issue else None, "active": self.run_id is not None,
                    "seat": {k: self.seat.get(k, "") for k in ("harness", "model", "vendor", "effort")},
                    "permissions": self.permissions, "started_at": self.started_at, "updated_at": self.updated_at}

    def viewer(self, delta: int):
        """A page starts (1) or stops (-1) streaming the chat."""
        with self.cond:
            self.viewers += delta
            self.cond.notify_all()

    def push(self, *events: dict):
        with self.cond:
            self.events += events
            if self.live:  # a session/load replay repeats the past; it is not new activity
                self.updated_at = now()
            self.cond.notify_all()
            if self.live:
                self._changed()

    def show(self, c: dict):
        self.push(event("ACTIVITY_SNAPSHOT", messageId=c["id"], activityType="a2ui-surface", replace=True,
                        content={"state": c["state"], "kind": c["kind"], "messages": cards.messages(c["id"], c)}))

    # ---------------------------------------------------------------- a turn

    def send(self, text: str):
        """Start a turn with the human's message; Busy while one runs."""
        with self.cond:
            if self.run_id is not None:
                raise Busy(f"{self.id} is already answering")
            self.closed = False  # a message to a closed session opens it again
            self.run_id, self.status, self.cancelling, self.text = f"run_{uuid.uuid4().hex[:12]}", "running", False, ""
            mid = f"msg_{uuid.uuid4().hex[:12]}"
            self.push(event("RUN_STARTED", threadId=self.id, runId=self.run_id),
                      event("TEXT_MESSAGE_START", messageId=mid, role="user"),
                      event("TEXT_MESSAGE_CONTENT", messageId=mid, delta=text),
                      event("TEXT_MESSAGE_END", messageId=mid))
            self._changed()
        threading.Thread(target=self.turn, args=(text,), daemon=True).start()

    def start_run(self, card_id: str, enforce_launch):
        """The human's Start run on a waiting Start run card: settle the card and continue conductor in this chat,
        as its next turn. Busy, the card still waiting, while a turn runs; Busy for a card already started."""
        def waiting():
            c = self.cards.get(card_id)
            if not c or c["kind"] != "start" or c["state"] != "waiting":
                raise Busy(f"{card_id} is not a waiting Start run card")
            if self.run_id is not None:
                raise Busy(f"{self.id} is already answering: start the run once it is done")
            return c

        with self.cond:
            repo, number = waiting()["target"].rsplit("#", 1)
        # Leave the chat responsive during GitHub I/O. A concurrent click may settle the card meanwhile.
        enforce_launch(self.factory["root"], repo, int(number))
        with self.cond:
            c = waiting()
            self.send(f"conductor https://github.com/{repo}/issues/{number}")
            c["state"] = "started"
            self.show(c)  # after RUN_STARTED: the page's AG-UI client refuses events between runs

    def connect(self) -> Acp:
        args, meta, env = launch(self.seat, route_env=self.route_env, local_endpoint=self.local_endpoint)
        root = self.factory["root"]
        try:
            client = Acp(args, root, env, self.handle)
        except OSError as e:
            raise AcpError(f"cannot start {args[0]}: {e.strerror or e}") from e
        with self.cond:
            self.client = client
            if self.cancelling:
                raise AcpError("cancelled")
        init = client.request("initialize", {"protocolVersion": 1, "clientCapabilities": {
            "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}})
        params = {"cwd": str(root), "mcpServers": [], **({"_meta": meta} if meta else {})}
        if self.session and self.load_session:
            self.live = False
            result = client.request("session/load", dict(params, sessionId=self.session))
        else:
            result = client.request("session/new", params)
            self.session = result["sessionId"]
        self.load_session = bool((init.get("agentCapabilities") or {}).get("loadSession"))
        self.choose(client, result)
        return client

    def choose(self, client: Acp, result: dict):
        """Set the seat's model and effort through the session's config options, where the agent offers them, or
        the model through the older session/set_model, as conductor does."""
        options = {o.get("category"): o for o in result.get("configOptions") or [] if isinstance(o, dict)}
        models = result.get("models") if isinstance(result.get("models"), dict) else None
        if "model" not in options and models and models.get("currentModelId") != self.seat["model"]:
            reply = client.request("session/set_model", {"sessionId": self.session, "modelId": self.seat["model"]})
            options = {o.get("category"): o for o in reply.get("configOptions") or [] if isinstance(o, dict)} \
                or options
        for category, want in (("model", self.seat["model"]), ("thought_level", self.seat["effort"])):
            found = options.get(category)
            if want and found and found.get("currentValue") != want:
                reply = client.request("session/set_config_option",
                                       {"sessionId": self.session, "configId": found.get("id"), "value": want})
                options = {o.get("category"): o for o in reply.get("configOptions") or [] if isinstance(o, dict)} \
                    or options

    def turn(self, text: str):
        error = None
        try:
            client = self.client or self.connect()
            self.live = True
            prompt = client.start("session/prompt", {"sessionId": self.session,
                                                     "prompt": [{"type": "text", "text": text}]})
            stop = client.wait(prompt).get("stopReason")
            if stop not in ("end_turn", "cancelled") and not self.cancelling:
                error = f"the agent stopped: {stop}"
        except (AcpError, KeyError, TypeError) as e:
            error = None if self.cancelling else f"ACP: {e}"
        with self.cond:
            cancelled, client = self.cancelling, self.client
            if cancelled or error:
                self.client = None
        if client and (cancelled or error):
            client.close()  # a cancelled or failed turn leaves no ACP process; the next one starts a new one
        self.finish(cancelled, error)

    def held(self) -> bool:
        """Whether reads for the chat wait: hq web does not serve its factory now, such as while ownership cannot be
        read (#357)."""
        return self.console is not None and not self.console.serving.serves(self.factory)

    def finish(self, cancelled: bool, error: str | None, check_ready: bool = True):
        found: list[tuple[str, int]] = []
        if not cancelled and not error and check_ready:  # GitHub is asked outside the lock, so the chat stays readable meanwhile
            with self.cond:
                named = self.unready + [t for t in issue_refs(self.text, self.repos) if t not in self.unready]
                named = [t for t in named if t not in self.offered]
            found = [] if self.held() else ready_issues(named)  # what is not found is asked again on a later turn
            with self.cond:
                cancelled, client = self.cancelling, None  # a Cancel during the lookup still cancels the turn
                if cancelled:
                    client, self.client = self.client, None
                # An issue leaves the list only with its card, which a cancelled turn does not show.
                self.unready = named if cancelled else [t for t in named if t not in found]
            if client:
                client.close()  # as a cancelled turn does: the next message starts a new ACP server
        with self.cond:
            self.end_text()
            for tid in list(self.tools):
                self.push(event("TOOL_CALL_END", toolCallId=f"{self.run_id}_{tid}"))
            self.tools = {}
            self.settle_permissions("cancelled" if cancelled else "closed")
            if not cancelled and not error:
                for repo, number in found:
                    if (repo, number) not in self.offered:
                        self.offered.add((repo, number))
                        c = {"id": cards.surface_id("start", self.id, repo, number), "kind": "start",
                             "state": "waiting", "target": f"{repo}#{number}",
                             "factory_name": self.factory["name"]}
                        self.cards[c["id"]] = c
                        self.show(c)
            self.status = "cancelled" if cancelled else "failed" if error else "idle"
            result = {"status": self.status}
            if error:  # said as a message too, as a conductor run's failure is, so the page shows why
                mid = f"msg_{uuid.uuid4().hex[:12]}"
                self.push(event("TEXT_MESSAGE_START", messageId=mid, role="assistant"),
                          event("TEXT_MESSAGE_CONTENT", messageId=mid, delta=error),
                          event("TEXT_MESSAGE_END", messageId=mid),
                          event("RUN_ERROR", message=error, metadata=result))
            else:
                self.push(event("RUN_FINISHED", threadId=self.id, runId=self.run_id,
                                outcome={"type": "cancelled" if cancelled else "success"}, result=result))
            self.run_id = None
            self._changed()

    # ---------------------------------------------------------------- the agent's side of the session

    def end_text(self):
        if self.message_id:
            self.push(event("TEXT_MESSAGE_END", messageId=self.message_id))
            self.message_id = None

    def handle(self, method: str, params: dict):
        if method == "session/update":
            with self.cond:
                if self.live and self.run_id is not None:
                    self.update(params.get("update") or {})
            return None
        if method == "session/request_permission":
            return self.permission(params)
        return None

    def update(self, u: dict):
        """One session/update as AG-UI events. Tool call ids are the ACP server's own, and a restarted server
        reuses them, so each AG-UI id adds the run's."""
        kind, tid = u.get("sessionUpdate"), u.get("toolCallId")
        if kind == "agent_message_chunk":
            delta = str((u.get("content") or {}).get("text") or "")
            if delta:
                if not self.message_id:
                    self.message_id = f"msg_{uuid.uuid4().hex[:12]}"
                    self.push(event("TEXT_MESSAGE_START", messageId=self.message_id, role="assistant"))
                self.text += delta
                self.push(event("TEXT_MESSAGE_CONTENT", messageId=self.message_id, delta=delta))
        elif kind == "tool_call" and tid and tid not in self.tools:
            self.end_text()
            self.tools[tid] = str(u.get("title") or u.get("kind") or "tool")
            self.tool_kinds[tid] = str(u.get("kind") or "")
            self.push(event("TOOL_CALL_START", toolCallId=f"{self.run_id}_{tid}", toolCallName=self.tools[tid]))
        if kind in ("tool_call", "tool_call_update") and tid in self.tools and u.get("status") in ("completed", "failed"):
            del self.tools[tid]
            aid = f"{self.run_id}_{tid}"
            self.push(event("TOOL_CALL_END", toolCallId=aid),
                      event("TOOL_CALL_RESULT", messageId=f"result_{aid}", toolCallId=aid, content=u["status"]))

    @staticmethod
    def allow_option(options: list[dict]) -> dict | None:
        """The best allow option from an ACP permission request, matching conductor.py's priority."""
        for kind in ("allow_once", "allow_always"):
            found = next((o for o in options if o.get("kind") == kind), None)
            if found:
                return found
        return next((o for o in options if str(o.get("kind") or "").startswith("allow")), None)

    def should_auto_allow(self, call_kind: str) -> bool:
        if self.permissions == "auto":
            return True
        return self.permissions == "auto-read" and call_kind.lower() in READ_KINDS

    def permission(self, params: dict) -> dict:
        """Auto-approve when the chat's permission mode allows it; else show a card and wait for the human's pick."""
        call, options = params.get("toolCall") or {}, [o for o in params.get("options") or [] if isinstance(o, dict)]
        with self.cond:
            if self.cancelling or not options:
                return {"outcome": {"outcome": "cancelled"}}
            tid = call.get("toolCallId")
            title = str(call.get("title") or self.tools.get(tid) or tid or "a tool call")
            call_kind = str(call.get("kind") or self.tool_kinds.get(tid) or "")
            normalized = [{"id": str(o.get("optionId")), "name": str(o.get("name") or o.get("optionId")),
                           "kind": str(o.get("kind") or "")} for o in options]
            if self.should_auto_allow(call_kind):
                pick = self.allow_option(normalized)
                if pick:
                    self.push(event("CUSTOM", name="chat.permission",
                                    value={"title": title, "option": pick["name"], "mode": self.permissions}))
                    return {"outcome": {"outcome": "selected", "optionId": pick["id"]}}
            self.end_text()
            c = {"id": cards.surface_id("perm", self.id, str(len(self.cards))), "kind": "permission",
                 "state": "waiting", "title": title, "call_kind": call_kind, "options": normalized,
                 "picked": None, "wait": threading.Event()}
            self.cards[c["id"]] = c
            self.show(c)
            self._changed()
        c["wait"].wait()
        return {"outcome": {"outcome": "selected", "optionId": c["picked"]}} if c["picked"] else \
            {"outcome": {"outcome": "cancelled"}}

    def set_permissions(self, mode: str):
        """Change the chat's permission mode; auto-allow any waiting card that the new mode permits."""
        with self.cond:
            self.permissions = mode
            for c in self.cards.values():
                if c["kind"] == "permission" and c["state"] == "waiting" and self.should_auto_allow(c.get("call_kind", "")):
                    pick = self.allow_option(c["options"])
                    if pick:
                        c["picked"], c["state"] = pick["id"], "answered"
                        self.show(c)
                        c["wait"].set()
            self._changed()

    def pick(self, card_id: str, option: str):
        """The human's choice on a waiting permission card."""
        with self.cond:
            c = self.cards.get(card_id)
            if not c or c["kind"] != "permission" or c["state"] != "waiting":
                raise Busy(f"{card_id} is not waiting for a choice")
            if option not in [o["id"] for o in c["options"]]:
                raise Busy(f"{option} is not an option of {card_id}")
            c["picked"], c["state"] = option, "answered"
            self.show(c)
            c["wait"].set()
            self._changed()

    def settle_permissions(self, state: str):
        with self.cond:
            changed = False
            for c in self.cards.values():
                if c["kind"] == "permission" and c["state"] == "waiting":
                    c["state"] = state
                    self.show(c)
                    c["wait"].set()
                    changed = True
            if changed:
                self._changed()

    # ---------------------------------------------------------------- stopping

    def cancel(self):
        """ACP session/cancel: settle every open permission request as cancelled, then give the agent CANCEL_WAIT
        seconds to end its turn before its process group is killed."""
        with self.cond:
            if self.run_id is None:
                raise Busy(f"{self.id} is not answering")
            self.cancelling = True
            client, run = self.client, self.run_id
        self.settle_permissions("cancelled")
        if client and self.session:
            with contextlib.suppress(AcpError):
                client.send({"method": "session/cancel", "params": {"sessionId": self.session}})

        def watchdog():
            deadline = time.monotonic() + CANCEL_WAIT
            with self.cond:
                while self.run_id == run and time.monotonic() < deadline:
                    self.cond.wait(0.2)
                late = self.run_id == run
                stuck = self.client
            if late and stuck:
                stuck.close()  # the turn's wait then sees the exit and ends the run as cancelled
        threading.Thread(target=watchdog, daemon=True).start()

    def close(self):
        """The human closes the session between turns: it leaves Active sessions and its ACP server stops at once.
        Busy while a turn runs, which goes on. The next message opens it again on a new ACP server."""
        with self.cond:
            if self.run_id is not None:
                raise Busy(f"{self.id} is answering: cancel the turn or wait for it to end, then close it")
            self.closed, self.updated_at = True, now()
            client, self.client = self.client, None
            self.cond.notify_all()
            self._changed()
        if client:
            client.close()

    def stop(self):
        """hq web is stopping: release any waiting permission request and stop the ACP server."""
        with self.cond:
            self.cancelling = self.cancelling or self.run_id is not None
            client, self.client = self.client, None
        self.settle_permissions("cancelled")
        if client:
            client.close()
