"""hq web: a localhost page to start, watch, cancel and answer conductor runs across the connected repos, and to
chat live with a local factory's conductor, its `spec` seat over ACP (chat.py).

Standard library only. The server binds 127.0.0.1 and nothing else. Each issue is one AG-UI thread, `owner/repo#N`:
a conductor invocation is one AG-UI run in it. Live runs stream from `conductor.py --events json`; past runs come back
from conductor's own log, `<git-dir>/jflow/<N>/conductor.jsonl` in the issue's jflow/N worktree, so a reload or a
restart of the server keeps every timeline. Git, conductor.jsonl, scores/decisions.jsonl and GitHub stay the record.

The local factories are the active --root, the factories the host HQ's org.yml lists and each --factory. An issue's
thread belongs to the first factory that connects its repo, unless a request names the factory. The factories of any
other HQ registered on this host are listed in Settings and reached by nothing else here (serving.py, #357).

HTTP endpoints, all JSON but the page and the streams. While anything serving.check reads is broken, each of them
answers 503 with {code: "hq_web_stopped", error: why}:
  GET  /api/state                            in-memory snapshot with ETag/304: factories, repos, active/waiting/open sessions + 20 newest past
  GET  /api/activity?q&factory&status&offset&limit   paged sessions across all factories newest first, with bucket counts
  GET  /api/issues                           `hq feed` items of the active factory's repos, and per-repo errors
  GET  /api/inbox?everyone=1&refresh=1       waiting runs and every factory's `hq queue` items, and per-repo errors
  GET  /api/settings                         the factories and their sources, every HQ on this host, bind URL and flags
  POST /api/settings/permissions {mode}      set the default chat permissions: saved to factories.yml, used at once
  GET  /api/factories/<id>/<view>?backlog=1&refresh=1   one factory's read-only view, from views.VIEWS
  POST /api/factories/<id>/config {edits: {"hq.yml"|"roster.yml": {key: value}}, mode: commit|pr}   edit its config
       after `hq check all` passes on it, as a local commit or a pull request (config.py)
  POST /api/threads {target, factory?}       start conductor for owner/repo#N, repo#N or an issue URL
  GET  /api/threads/<owner>/<repo>/<N>       one issue thread's summary metadata (including runs outside /api/state's cap)
  GET  /api/threads/<owner>/<repo>/<N>/events     the thread's AG-UI events as SSE: history, then live
  POST /api/threads/<owner>/<repo>/<N>/answer {answer, reason}   rerun conductor with --answer
  POST /api/threads/<owner>/<repo>/<N>/cancel     SIGTERM the running conductor
  POST /api/threads/<owner>/<repo>/<N>/t3 {factory?}   T3 Code's thread for the issue run, launched once (t3.py)
       every /api/threads/<owner>/<repo>/<N> request takes ?factory=<id>, and needs it for a repo that a factory hq web
       does not serve connects too
  POST /api/t3/login                         start a T3 Code OAuth sign-in: {authorize_url} for the browser (t3_auth.py)
  GET  /api/t3/callback?code&state&iss       where T3 Code's authorization server sends the browser back; an HTML page
  POST /api/t3/logout                        revoke and forget the stored T3 Code sign-in
  POST /api/chats {factory?, text?, issue?, permissions?}  start a live chat, with its first message or an issue to spec
  GET  /api/chats/<id>                       one chat's summary metadata (including closed chats outside /api/state's cap)
  GET  /api/chats/<id>/events                the chat's AG-UI events as SSE: history, then live
  POST /api/chats/<id>/messages {text}       send the next message
  POST /api/chats/<id>/cancel                ACP session/cancel, then stop the chat's ACP server
  POST /api/chats/<id>/close                 close an idle chat: stop its ACP server, or settle its T3 Code thread
  POST /api/chats/<id>/permission {card, option}   answer a permission card
  POST /api/chats/<id>/start {card}          Start run: settle the card, send `conductor <issue URL>` as the next turn
  POST /api/chats/<id>/permissions {mode}    set the chat's permission mode: ask, auto-read or auto

T3 Code conversations are off until #397 (t3.CONVERSATIONS). With T3 Code configured (t3.py), a new live chat, every
/api/t3 and /t3 request and an old T3 Code link are refused with t3.OFF, and hq web makes no request to T3 Code.
"""
from __future__ import annotations

import collections
import concurrent.futures
import contextlib
import fcntl
import functools
import hashlib
import html
import json
import mimetypes
import os
import re
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import cards, chat, config, serving, t3, views
from .chat import Busy

HOST = "127.0.0.1"
DIST = Path(__file__).resolve().parent / "dist"
# The built page's types, fixed here: mimetypes reads the system's table, which may lack .woff2 or map .js oddly.
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".svg": "image/svg+xml"}
WAIT_MARK = "To approve, rerun with --answer yes"  # conductor's stop text at a wait point
GRACE = 10  # seconds a cancelled conductor gets to stop its step before its process group is killed
GONE = 0.5  # seconds an idle SSE stream waits before it checks the page is still there
POLL = 0.5  # seconds between background polls of connected repos' conductor logs and locks
KEEP_ALIVE = 15  # seconds between keep-alive comments on an idle SSE stream
FEED_TTL = 60  # seconds the sidebar's issue list is cached; each refresh calls GitHub once per repo
CLOSED_TTL = 600  # seconds closed/historical GitHub issue and PR metadata stays cached in memory
CLOSED_MAX_PAGES = 50  # safety guard for paginated closed issue/PR scans (5,000 items per repo)
STATE_TITLE_CHARS = 120  # max characters per sidebar title in /api/state issue_titles
STATE_TITLE_BUDGET = 4096  # max UTF-8 JSON bytes for /api/state issue_titles so /api/state stays bounded
DEAD_RUN = "conductor's log has no stop line for this run, and no conductor process is running."
RECENT_CAP = 20  # max finished/stopped threads and max closed/stopped chats included in /api/state
ACTIVITY_LIMIT = 50
ACTIVITY_MAX_LIMIT = 200
STAGE_LABELS = {
    "spec": "Spec",
    "building": "Building",
    "checking": "Checking",
    "waiting": "Waiting on you",
    "review": "In review",
    "merged": "Merged",
    "closed": "Closed",
    "stopped": "Stopped",
}
ACTIVITY_STAGES = tuple(STAGE_LABELS)
LEGACY_STAGE_BUCKETS = {
    "waiting": frozenset({"waiting"}),
    "running": frozenset({"building", "checking"}),
    "open": frozenset({"spec"}),
    "done": frozenset({"review", "merged", "closed"}),
    "stopped": frozenset({"stopped"}),
}
JFLOW_HEAD_RE = re.compile(r"^jflow/(\d+)$")
JFLOW_REF_PREFIX = "ref: refs/heads/jflow/"
ISSUE_QUERY_RE = re.compile(r"^(?:[\w.-]+/[\w.-]+)?#\d+$")
ACTIVITY_DOING = {
    "new": "Starting",
    "running": "Running",
    "waiting": "Waiting for your answer",
    "idle": "Open: your turn",
    "closed": "Closed: a new message opens it again",
    "finished": "Finished",
    "cancelled": "Cancelled",
    "failed": "Failed",
    "stale": "Stopped without recording a stop",
}
ACTIVITY_STATUSES = frozenset(ACTIVITY_DOING)
THREAD_ITEM_PATH = re.compile(r"^/api/threads/([\w.-]+/[\w.-]+)/(\d+)$")
THREAD_PATH = re.compile(r"^/api/threads/([\w.-]+/[\w.-]+)/(\d+)/(events|answer|cancel|t3)$")
VIEW_PATH = re.compile(r"^/api/factories/([\w-]+)/(\w+)$")
REVIEW_STATE_PATH = re.compile(r"^/api/factories/([\w-]+)/review-state$")
CONFIG_PATH = re.compile(r"^/api/factories/([\w-]+)/config$")
FACTORY_ACTION_PATH = re.compile(r"^/api/factories/([\w-]+)/(proposals|dreaming|workflows)$")
CHAT_ITEM_PATH = re.compile(r"^/api/chats/(chat_[0-9a-f]+)$")
CHAT_PATH = re.compile(r"^/api/chats/(chat_[0-9a-f]+)/(events|messages|cancel|close|permission|permissions|start)$")
ALLOWED_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::\d{1,5})?$")
STATUS = {0: "finished", 2: "waiting", 130: "cancelled", 143: "cancelled"}


def parse_allowed_hosts(raw: list[str], h) -> set[str]:
    """Validate --allow-host entries as bare host or host:port values, rejecting wildcards, schemes or paths."""
    hosts: set[str] = set()
    for item in raw:
        host = item.strip().lower()
        if not ALLOWED_HOST_RE.match(host):
            raise h.HqError(f"invalid --allow-host {item!r}: pass a hostname or host:port with no scheme or path")
        if ":" in host and not (1 <= int(host.rsplit(":", 1)[1]) <= 65535):
            raise h.HqError(f"invalid --allow-host {item!r}: port must be between 1 and 65535")
        hosts.add(host)
    return hosts


def iso_utc(ts: float) -> str:
    """A cache timestamp as a UTC ISO 8601 string with microsecond precision."""
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="microseconds")


def _parse_ts(raw: str | None) -> float:
    """Parse a UTC/ISO 8601 timestamp to epoch seconds for descending sort; missing/invalid sorts oldest."""
    if not raw or not isinstance(raw, str):
        return -1.0
    try:
        dt = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return -1.0


def _stat_sig(path: Path | str) -> tuple | None:
    try:
        st = os.stat(path)
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)  # ctime: a chmod counts too
    except OSError:
        return None


def etag_matches(header: str | None, etag: str) -> bool:
    """True when an HTTP If-None-Match header matches etag (supporting weak prefixes, comma lists and *)."""
    if not header:
        return False
    for raw in header.split(","):
        token = raw.strip()
        if token == "*":
            return True
        if token.startswith("W/"):
            token = token[2:].strip()
        if token == etag:
            return True
    return False


class BadRequest(Exception):
    """Invalid query parameters: 400."""


class _Stamped:
    """A cached read result carrying its underlying GitHub fetch timestamp and repo open_items versions."""

    def __init__(self, at: float, value, deps: dict[str, int] | None = None):
        self.at, self.value, self.deps = at, value, deps


def event(kind: str, **fields) -> dict:
    return {"type": kind, "timestamp": int(time.time() * 1000), **fields}


def read_lock(path: Path) -> dict | None:
    """The live holder dict from conductor.lock when an exclusive flock is held on it, else None."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            try:
                data = json.loads(os.read(fd, 65536).decode("utf-8", errors="replace"))
                if not isinstance(data, dict):
                    data = {}
            except (OSError, ValueError):
                data = {}
            pid, started = data.get("pid"), data.get("started_at")
            try:
                mtime_ns = os.fstat(fd).st_mtime_ns
            except OSError:
                mtime_ns = 0
            return {"pid": pid if isinstance(pid, int) and pid > 0 else None,
                    "started_at": started if isinstance(started, str) else None, "path": path, "mtime_ns": mtime_ns}
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
            return None
    finally:
        os.close(fd)


def holder_key(holder: dict | None) -> tuple | None:
    if holder is None:
        return None
    return (holder.get("pid"), holder.get("started_at"), str(holder.get("path") or ""))


class NotFound(Exception):
    """No such chat: 404."""


def session_priority_key(session: dict) -> tuple:
    """Sort key for sessions on one issue: waiting first (run over chat), then running (run over chat),
    else whichever session moved last (updated_at descending)."""
    status = str(session.get("status") or "")
    active = bool(session.get("active"))
    is_run = session.get("kind") == "run"
    ts = _parse_ts(session.get("updated_at"))
    sid = str(session.get("id") or "")
    if status == "waiting":
        return (0, 0 if is_run else 1, -ts, sid)
    if status in ("running", "new") or active:
        return (1, 0 if is_run else 1, -ts, sid)
    return (2, -ts, 0 if status == "idle" else 1, 0 if is_run else 1, sid)


def _pr_linked_numbers(h, pr: dict) -> list[int]:
    """Every issue number a pull request references via Closes/Fixes/Resolves/Refs #N or head branch jflow/<N>."""
    branch = JFLOW_HEAD_RE.fullmatch((pr.get("head") or {}).get("ref") or "")
    nums = h.parse_linked_issues(pr.get("body") or "") + ([int(branch[1])] if branch else [])
    return list(dict.fromkeys(nums))


def _pr_summary(repo: str, pr: dict) -> dict:
    num = int(pr["number"])
    merged = bool(pr.get("merged_at") or pr.get("merged"))
    state = "merged" if merged else str(pr.get("state") or "open")
    return {
        "number": num,
        "url": str(pr.get("html_url") or f"https://github.com/{repo}/pull/{num}"),
        "state": state,
        "draft": bool(pr.get("draft")),
        "merged": merged,
    }


def _pick_primary_pr(prs: list[dict]) -> dict | None:
    """Primary pull request for an issue: open ready > open draft > merged > closed, newest number first."""
    if not prs:
        return None

    def rank(p: dict) -> tuple:
        if p["state"] == "open" and not p["draft"]:
            tier = 0
        elif p["state"] == "open" and p["draft"]:
            tier = 1
        elif p["merged"]:
            tier = 2
        else:
            tier = 3
        return (tier, -int(p["number"]))

    return min(prs, key=rank)


def resolve_chat_stage(chat_summary: dict) -> str:
    """Unified stage key for an unlinked live or T3 chat."""
    status = str(chat_summary.get("status") or "")
    if status == "waiting":
        return "waiting"
    if status == "closed":
        return "closed"
    if status in ("cancelled", "failed"):
        return "stopped"
    return "spec"


def resolve_issue_stage(
    *,
    run: dict | None,
    chats: list[dict],
    gh_issue: dict | None = None,
    prs: list[dict] | None = None,
    gate_label: str = "needs-human",
    column: str | None = None,
    gate_column: str | None = None,
    checkout_run: dict | None = None,
) -> str:
    """Unified stage key for an issue across Activity and Queue:
    spec, building, checking, waiting, review, merged, closed, or stopped."""
    prs = prs or []
    all_sessions = ([run] if run else []) + list(chats)
    if any(s.get("status") == "waiting" for s in all_sessions):
        return "waiting"
    if run and (run.get("active") or run.get("status") in ("new", "running")):
        step = str(run.get("step") or "").lower()
        if step == "check":
            return "checking"
        if step == "spec":
            return "spec"
        return "building"
    if any(c.get("active") or c.get("status") in ("new", "running") for c in chats):
        return "spec"
    if any(p.get("merged") for p in prs):
        return "merged"
    if gh_issue and gh_issue.get("state") == "closed":
        return "closed"
    labels = set(gh_issue.get("labels") or []) if gh_issue else set()
    has_open_ready_pr = any(p.get("state") == "open" and not p.get("draft") for p in prs)
    has_open_draft_pr = any(p.get("state") == "open" and p.get("draft") for p in prs)
    if has_open_ready_pr or column == "Review" or "status:review" in labels:
        return "review"
    if (gate_column and column == gate_column) or gate_label in labels or "status:blocked" in labels:
        return "waiting"
    if has_open_draft_pr:
        if checkout_run and str(checkout_run.get("stage") or "").lower() == "check":
            return "checking"
        return "building"
    if run and run.get("status") in ("failed", "cancelled", "stale") and not any(
        p.get("state") == "open" or p.get("merged") for p in prs
    ):
        return "stopped"
    if checkout_run and checkout_run.get("stage"):
        cstage = str(checkout_run["stage"]).lower()
        if cstage == "check":
            return "checking"
        if cstage in ("build", "fix", "done"):
            return "building"
    if column == "In Progress" or bool({"in-progress", "status:doing"} & labels):
        return "building"
    if all_sessions:
        primary = min(all_sessions, key=session_priority_key)
        if primary.get("kind") == "chat" and primary.get("status") == "idle":
            return "spec"
        if run and run.get("status") == "finished":
            return "review"
        if primary.get("kind") == "chat":
            st = primary.get("status")
            if st == "closed":
                return "spec" if (gh_issue and gh_issue.get("state") == "open") else "closed"
            if st in ("cancelled", "failed"):
                return "stopped"
    return "spec"


class Timeline:
    """One issue's AG-UI timeline and, while conductor runs, its process. Every change notifies `cond`."""

    def __init__(self, repo: str, number: int, lines: list[dict] | None = None, holder: dict | None = None):
        self.repo, self.number, self.id = repo, number, f"{repo}#{number}"
        self.cond = threading.Condition()
        self.sync_lock = threading.Lock()
        self.events: list[dict] = []
        self.proc: subprocess.Popen | None = None
        self.ext_holder: dict | None = None  # live external conductor.lock holder when not started by hq web
        self.stopped_holder: tuple | None = None  # lock holder that already wrote its stop line before exiting
        self.log_count = 0  # conductor lines from conductor.jsonl already reflected in `events`
        self._file_seen: dict[tuple[str, int, int], int] = {}  # conductor lines applied per (dir, dev, ino)
        self._seen_line_keys: set[str] = set()  # canonical JSON of applied lines, so archived logs do not replay
        self.run_id, self.steps, self.tools = None, [], []
        self.status, self.question, self.wait_point = "new", None, False
        self.card: dict | None = None  # the newest stop's card; past cards are settled and never change again
        self.withheld = lambda: False  # whether the run's files may not be read now, as the console says
        self.still_ours = lambda: None  # raises once the run is no longer the factory's, as the console says
        self.details_for = None  # a callable that returns the Proof rows and newest verdicts for a card, or None
        self.factory: dict | None = None  # the local factory whose root runs and logs this issue
        self.starting = False  # a start request holds the thread from binding its factory until conductor runs
        # When the session started and last moved: from the log lines' `at` while replaying, then the clock.
        self.started_at: str | None = None
        self.updated_at: str | None = None
        self.replaying = False
        self.viewers = 0  # pages streaming the thread's events now
        self.places: set[Path] = set()  # the git folders its runs are in, also once the repo is mapped to another clone
        self.hidden = False  # what Console.shows said last: the poller asks every POLL seconds, load_threads now
        self.on_change = None  # optional callback notified when summary-visible state changes
        self.redact_data = None  # optional redactor applied to live conductor events
        self._last_probe_sigs: tuple | None = None  # last (dir, jsonl_sig, lock_sig) applied cleanly with no live lock
        self._ext_events_fd: int | None = None  # open read-only fd on conductor-events.jsonl to survive unlink on exit
        self._ext_events_key: tuple[str, int, int] | None = None  # (path, dev, ino) of _ext_events_fd
        self._ext_events_pid: int | None = None  # conductor pid matching _ext_events_fd
        self._ext_events_buf = b""  # incomplete trailing line buffered between reads of _ext_events_fd
        self._ext_events_count = 0  # live events applied for the current external run
        self._ext_t3_thread_id: str | None = None  # T3CODE_THREAD_ID reported by the active external run
        self._ext_step_from_log: str | None = None  # step opened from conductor.jsonl before live events arrived
        if lines or holder is not None:
            self._apply_log([line for line in (lines or []) if line.get("step") == "conductor"], holder, initial=True)

    def __del__(self):
        self._close_ext_fd()

    def _changed(self):
        cb = self.on_change
        if cb is not None:
            cb()

    # ---------------------------------------------------------------- the AG-UI event sequence

    def push(self, *events: dict):
        with self.cond:
            self.events += events
            if not self.replaying:
                self.updated_at = chat.now()
                self.started_at = self.started_at or self.updated_at
            self.cond.notify_all()
            if not self.replaying:
                self._changed()

    def message(self, role: str, text: str):
        mid = f"msg-{uuid.uuid4().hex[:12]}"
        self.push(event("TEXT_MESSAGE_START", messageId=mid, role=role),
                  event("TEXT_MESSAGE_CONTENT", messageId=mid, delta=text), event("TEXT_MESSAGE_END", messageId=mid))
        if role == "user" and self.card and self.card["state"] == "answered" and not self.card["answer"]:
            self.card["answer"] = text
            self.show_card()

    # ---------------------------------------------------------------- A2UI cards, as AG-UI activity snapshots

    def snapshot(self) -> dict:
        """The card as an AG-UI ACTIVITY_SNAPSHOT of A2UI v1.0 messages; a later one with the same id replaces it."""
        c = self.card
        return event("ACTIVITY_SNAPSHOT", messageId=c["id"], activityType="a2ui-surface", replace=True, content={
            "state": c["state"], "kind": c["kind"], "messages": cards.messages(c["id"], c)})

    def show_card(self):
        self.card["at"] = len(self.events)  # where enrich() may replace it: always inside its run
        self.push(self.snapshot())

    def enrich(self):
        """Add the Proof rows and newest verdicts to a card replayed from conductor's log, once. AG-UI allows no
        event between RUN_FINISHED and the next RUN_STARTED, so the snapshot is replaced where it stands in the
        history; a stream opened before then keeps the card as the stop text built it."""
        with self.cond:
            c = self.card
            if c is None or c.get("enriched") or c["kind"] == "spec" or self.details_for is None:
                return
            c["enriched"] = True
            fetch = self.details_for
        found = fetch()
        if found:
            with self.cond:
                c.update(found)
                if self.card is c:
                    self.events[c["at"]] = self.snapshot()

    def start_run(self, run_id: str):
        self.run_id, self.steps, self.tools, self.status, self.question = run_id, [], [], "running", None
        self.push(event("RUN_STARTED", threadId=self.id, runId=run_id))
        if self.card and self.card["state"] == "waiting":  # a new run answers or supersedes the waiting card
            self.card["state"] = "answered"
            self.show_card()

    def start_step(self, name: str, details: dict | None = None):
        self.end_step()  # conductor runs one step at a time
        self.steps.append(name)
        self.push(event("STEP_STARTED", stepName=name), *([event("CUSTOM", name="hq.step", value=details)] if details else []))

    def end_step(self):
        for tid in self.tools:
            self.push(event("TOOL_CALL_END", toolCallId=tid))
        self.tools = []
        if self.steps:
            self.push(event("STEP_FINISHED", stepName=self.steps.pop()))

    def finish(self, code: int, reason: str, details: dict | None = None, status: str | None = None):
        self.end_step()
        self.status = status or STATUS.get(code, "failed")
        self.wait_point = self.status == "waiting" and WAIT_MARK in reason
        self.question = reason if self.status == "waiting" else None
        if reason:
            self.message("assistant", reason)
        found = cards.card(code, reason)
        if found:
            self.card = {"id": f"card_{self.run_id}".replace("-", "_"), **found, **(details or {}),
                         "enriched": details is not None, "target": self.id}
            self.show_card()
        result = {"status": self.status, "exit": code, "question": self.question, "wait_point": self.wait_point}
        if self.status in ("failed", "stale"):
            self.push(event("RUN_ERROR", message=reason or f"conductor exited {code}", code=str(code), metadata=result))
        else:
            # A stop for the human is AG-UI's interrupt outcome: the page answers it with a new run in the thread.
            outcome = {"type": "cancelled"} if self.status == "cancelled" else {"type": "success"} \
                if self.status == "finished" else {"type": "interrupt", "interrupts": [
                    {"id": f"{self.run_id}-stop", "reason": "wait_point" if self.wait_point else "human",
                     "message": reason}]}
            self.push(event("RUN_FINISHED", threadId=self.id, runId=self.run_id, outcome=outcome, result=result))
        self.run_id = None
        if not self.replaying:
            self._changed()

    def conductor_event(self, line: dict):
        """One `--events json` line from a live conductor as AG-UI events."""
        if self.redact_data is not None:
            line = self.redact_data(line)
        kind, step = line.get("event"), str(line.get("step") or "step")
        tid = f"{step}-{line.get('n')}-{line.get('tool_id')}"
        if kind == "step_start":
            self.start_step(step, {k: line.get(k) for k in ("step", "n", "cli", "model", "effort")})
        elif kind == "step_end":
            self.end_step()
        elif kind == "tool_start" and self.steps and tid not in self.tools:
            self.tools.append(tid)
            self.push(event("TOOL_CALL_START", toolCallId=tid,
                            toolCallName=str(line.get("title") or line.get("kind") or "tool")))
        elif kind == "tool_end" and tid in self.tools:
            self.tools.remove(tid)
            self.push(event("TOOL_CALL_END", toolCallId=tid),
                      event("TOOL_CALL_RESULT", messageId=f"result-{tid}", toolCallId=tid,
                            content=str(line.get("status") or "done")))
        else:  # tool_update, permission, cancel and anything newer: the page shows what it knows
            self.push(event("CUSTOM", name=f"conductor.{kind}", value=line))

    def _close_ext_fd(self):
        fd = getattr(self, "_ext_events_fd", None)
        self._ext_events_fd = None
        self._ext_events_key = None
        self._ext_events_pid = None
        self._ext_events_buf = b""
        if fd is not None:
            with contextlib.suppress(OSError):
                os.close(fd)

    def _clear_ext_state(self):
        self._ext_events_count = 0
        self._ext_t3_thread_id = None
        self._ext_step_from_log = None

    def _clear_ext_events(self):
        self._close_ext_fd()
        self._clear_ext_state()

    def _read_ext_fd(self, *, eof: bool) -> list[dict]:
        """Drain newly written complete JSON event lines from the open live-events fd."""
        fd = self._ext_events_fd
        if fd is None:
            return []
        chunks: list[bytes] = []
        while True:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        if not chunks and not (eof and self._ext_events_buf):
            return []
        raw_bytes = self._ext_events_buf + b"".join(chunks)
        lines = raw_bytes.splitlines(keepends=True)
        if lines and not lines[-1].endswith(b"\n") and not eof:
            self._ext_events_buf = lines.pop()
        else:
            self._ext_events_buf = b""
        out: list[dict] = []
        expected_pid = self._ext_events_pid
        for raw in lines:
            stripped = raw.decode("utf-8", errors="replace").strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except ValueError:
                continue
            if not isinstance(obj, dict) or not isinstance(obj.get("event"), str):
                continue
            if expected_pid is not None and isinstance(obj.get("pid"), int) and obj["pid"] != expected_pid:
                continue
            out.append(self.redact_data(obj) if self.redact_data is not None else obj)
        return out

    def _wait_for_unlink(self):
        """Wait briefly when conductor just wrote a stop line so `hq conduct` finishes flushing before EOF drain."""
        if self._ext_events_key is None:
            return
        old_path, old_dev, old_ino = self._ext_events_key
        deadline = time.monotonic() + 0.1
        while time.monotonic() < deadline:
            try:
                st = os.stat(old_path)
            except OSError:
                break
            if (st.st_dev, st.st_ino) != (old_dev, old_ino):
                break
            time.sleep(0.01)

    def _drain_ext_events(
        self, live_path: Path | None, live_pid: int | None, *, has_stop: bool = False, stop_is_last: bool = False,
    ) -> tuple[list[dict], list[dict]]:
        """Return (prev_events, curr_events) drained from conductor-events.jsonl via a persistent read fd.
        Keeping the fd open across polls lets hq web drain final tool_end/step_end lines even after `hq conduct`
        unlinks the file on exit."""
        prev_events: list[dict] = []
        if live_path is None:
            if self._ext_events_fd is not None:
                if has_stop:
                    self._wait_for_unlink()
                prev_events = self._read_ext_fd(eof=True)
                self._close_ext_fd()
            return prev_events, []

        try:
            st = os.stat(live_path)
        except OSError:
            if self._ext_events_fd is not None:
                prev_events = self._read_ext_fd(eof=True)
                self._close_ext_fd()
            return prev_events, []

        ekey = (str(live_path), st.st_dev, st.st_ino)
        if self._ext_events_fd is None or self._ext_events_key != ekey:
            if self._ext_events_fd is not None:
                prev_events = self._read_ext_fd(eof=True)
                self._close_ext_fd()
            try:
                fd = os.open(live_path, os.O_RDONLY | os.O_CLOEXEC)
                fst = os.fstat(fd)
            except OSError:
                return prev_events, []
            self._ext_events_fd = fd
            self._ext_events_key = (str(live_path), fst.st_dev, fst.st_ino)
            self._ext_events_pid = live_pid
            self._ext_events_buf = b""
        elif live_pid is not None and self._ext_events_pid is None:
            self._ext_events_pid = live_pid
        if stop_is_last and self._ext_events_key == ekey:
            self._wait_for_unlink()
            return prev_events, self._read_ext_fd(eof=True)
        return prev_events, self._read_ext_fd(eof=False)

    def _apply_live_events(self, events: list[dict]):
        """Apply newly drained redacted lines from an external run's ephemeral conductor-events.jsonl; caller holds `cond`."""
        if not events:
            return
        for ev in events:
            tid = ev.get("t3_thread_id")
            if isinstance(tid, str) and tid.strip():
                self._ext_t3_thread_id = tid.strip()
            step_name = str(ev.get("step") or "step")
            if (
                ev.get("event") == "step_start"
                and self._ext_step_from_log == step_name
                and self.steps == [step_name]
                and not self.tools
            ):
                details = {k: ev.get(k) for k in ("step", "n", "cli", "model", "effort")}
                self.push(event("CUSTOM", name="hq.step", value=details))
                self._ext_step_from_log = None
            else:
                self._ext_step_from_log = None
                self.conductor_event(ev)
        self._ext_events_count += len(events)

    def viewer(self, delta: int):
        """A page starts (1) or stops (-1) streaming this thread."""
        with self.cond:
            self.viewers = max(0, self.viewers + delta)

    def sync(self, read_fn, *, initial: bool = False, wait: bool = True, probe_sigs: tuple | None = None):
        """Bring the timeline up to date from conductor.jsonl, conductor.lock and ephemeral live events."""
        if not self.sync_lock.acquire(blocking=wait):
            return
        try:
            with self.cond:
                if self.proc is not None or self.starting:
                    return
                seen = self.log_count
                seen_files = dict(self._file_seen)
                seen_keys = set(self._seen_line_keys)
                watched = self.viewers > 0
            chunks, holder, log_mtime_ns, live_path, live_pid = read_fn()
            if (live_path or self._ext_events_fd is not None) and self.withheld():
                self._close_ext_fd()  # what it wrote since the last look stays unread
                live_path = None
            new: list[dict] = []
            next_seen = dict(seen_files)
            for fkey, file_lines in chunks:
                prev = seen_files.get(fkey)
                if prev is not None:
                    if len(file_lines) > prev:
                        for line in file_lines[prev:]:
                            seen_keys.add(json.dumps(line, sort_keys=True, separators=(",", ":")))
                            new.append(line)
                    next_seen[fkey] = max(prev, len(file_lines))
                else:
                    for line in file_lines:
                        lkey = json.dumps(line, sort_keys=True, separators=(",", ":"))
                        if lkey not in seen_keys:
                            seen_keys.add(lkey)
                            new.append(line)
                    next_seen[fkey] = len(file_lines)
            has_stop = any(line.get("event") == "stop" for line in new)
            stop_is_last = bool(new) and new[-1].get("event") == "stop"
            prev_events, curr_events = self._drain_ext_events(
                live_path, live_pid, has_stop=has_stop, stop_is_last=stop_is_last,
            )
            details, stop_at = None, None
            # Only enrich eagerly when a page is actively streaming this thread (AG-UI forbids events after RUN_FINISHED);
            # unwatched threads enrich lazily in Handler.stream() when opened, avoiding git/gh subprocesses during polling.
            if not initial and watched and self.details_for is not None:
                for idx, line in enumerate(new, start=seen):
                    if line.get("event") == "stop":
                        found = cards.card(int(line.get("exit") or 0), str(line.get("reason") or ""))
                        if found and found["kind"] != "spec":
                            stop_at = idx
                if stop_at is not None:
                    details = self.details_for()
            with self.cond:
                if self.proc is not None or self.starting or self.log_count != seen:
                    return
                self._file_seen = next_seen
                self._seen_line_keys = seen_keys
                self._apply_log(new, holder, seen=seen, initial=initial, details=details, stop_at=stop_at,
                                log_mtime_ns=log_mtime_ns, probe_sigs=probe_sigs,
                                prev_events=prev_events, curr_events=curr_events)
        finally:
            self.sync_lock.release()

    def _apply_log(self, new: list[dict], holder: dict | None, *, seen: int = 0, initial: bool = False,
                   details: dict | None = None, stop_at: int | None = None, log_mtime_ns: int = 0,
                   probe_sigs: tuple | None = None,
                   prev_events: list[dict] | None = None, curr_events: list[dict] | None = None):
        """Apply new conductor.jsonl lines and reconcile the live conductor.lock holder; caller holds `cond`."""
        before = (self.status, self.question, self.wait_point, holder_key(self.ext_holder), self._ext_t3_thread_id,
                  self.started_at, self.updated_at, self.run_id, self.log_count, tuple(self.steps))
        prev_list = list(prev_events or ())
        curr_list = list(curr_events or ())
        prev_hkey = holder_key(self.ext_holder)
        hkey = holder_key(holder)
        exiting = (
            not initial
            and bool(new)
            and new[-1].get("event") == "stop"
            and holder is not None
            and (hkey == prev_hkey if prev_hkey is not None
                 else (holder.get("mtime_ns") or 0) < log_mtime_ns)
        )
        stop_indices = [idx for idx, line in enumerate(new) if line.get("event") == "stop"]
        first_stop_idx = stop_indices[0] if stop_indices else -1
        last_stop_idx = stop_indices[-1] if stop_indices else -1
        prev_stop_idx = stop_indices[-2] if len(stop_indices) >= 2 else -1
        will_be_live = holder is not None and not exiting and (
            hkey != self.stopped_holder or (bool(new) and last_stop_idx < len(new) - 1)
        )
        was_live_stream = self.run_id is not None and (self._ext_events_count > 0 or bool(prev_list))
        closing_first_run = was_live_stream and first_stop_idx >= 0
        has_live_stream = will_be_live and (
            bool(curr_list) or (self._ext_events_count > 0 and not stop_indices)
        )
        self.replaying = True
        try:
            for offset, line in enumerate(new):
                i = seen + offset
                self._seen_line_keys.add(json.dumps(line, sort_keys=True, separators=(",", ":")))
                kind = line.get("event")
                if isinstance(line.get("at"), str):
                    self.started_at = self.started_at or line["at"]
                    self.updated_at = line["at"]
                elif not initial:
                    now = chat.now()
                    self.started_at = self.started_at or now
                    self.updated_at = now
                if self.run_id is None:
                    self.start_run(f"log-{i}")
                defer_to_live = (
                    (offset > last_stop_idx and has_live_stream)
                    or (closing_first_run and offset < first_stop_idx)
                    or (exiting and bool(curr_list) and prev_stop_idx < offset < last_stop_idx)
                )
                if closing_first_run and offset == first_stop_idx and prev_list:
                    self._apply_live_events(prev_list)
                    prev_list = []
                if exiting and offset == last_stop_idx and curr_list:
                    self._apply_live_events(curr_list)
                    curr_list = []
                if kind == "start":
                    if not defer_to_live:
                        step_name = str(line.get("for") or "step")
                        self.start_step(step_name, {k: line.get(k) for k in ("model", "effort", "cli")})
                        self._ext_step_from_log = step_name
                elif kind in ("end", "interrupted"):
                    if not defer_to_live:
                        self.end_step()
                        self._ext_step_from_log = None
                elif kind == "answer":
                    self.message("user", str(line.get("words") or "yes"))
                elif kind == "stop":
                    self.finish(int(line.get("exit") or 0), str(line.get("reason") or ""),
                                details if i == stop_at else None)
                    self._clear_ext_state()
                else:
                    self.push(event("CUSTOM", name=f"conductor.{kind}", value=line))
            self.log_count = seen + len(new)
            if exiting:
                self.stopped_holder = hkey
            elif hkey is None or hkey != self.stopped_holder or (new and self.run_id is not None):
                self.stopped_holder = None
            live = holder if (holder is not None and hkey != self.stopped_holder) else None
            if live is not None:
                self.ext_holder = live
                if self.run_id is None:
                    at = live.get("started_at") or chat.now()
                    self.started_at = self.started_at or at
                    self.updated_at = at
                    self.start_run(f"ext-{self.log_count}-{uuid.uuid4().hex[:8]}")
                if curr_list:
                    self._apply_live_events(curr_list)
            else:
                self.ext_holder = None
                if prev_list and self.run_id is not None:
                    self._apply_live_events(prev_list)
                self._clear_ext_events()
                if self.run_id is not None:
                    if not initial:
                        now = chat.now()
                        self.started_at = self.started_at or now
                        self.updated_at = now
                    self.finish(-1, DEAD_RUN, status="stale")
            if probe_sigs is not None and self.ext_holder is None and self.run_id is None:
                self._last_probe_sigs = probe_sigs
            elif self.ext_holder is not None or self.run_id is not None:
                self._last_probe_sigs = None
        finally:
            self.replaying = False
        after = (self.status, self.question, self.wait_point, holder_key(self.ext_holder), self._ext_t3_thread_id,
                 self.started_at, self.updated_at, self.run_id, self.log_count, tuple(self.steps))
        if after != before:
            self._changed()

    # ---------------------------------------------------------------- the process

    def has_run(self) -> bool:
        """True once the issue has a conductor run in memory, on disk or live in conductor.lock."""
        with self.cond:
            return bool(self.events) or self.proc is not None or self.ext_holder is not None or self.status != "new"

    def summary(self) -> dict:
        with self.cond:
            out = {"id": self.id, "repo": self.repo, "number": self.number, "status": self.status,
                   "step": self.steps[-1] if self.steps else None,
                   "question": self.question, "wait_point": self.wait_point,
                   "active": self.proc is not None or self.ext_holder is not None,
                   "factory": self.factory["id"] if self.factory else None, "started_at": self.started_at,
                   "updated_at": self.updated_at}
            if self.ext_holder is not None and self._ext_t3_thread_id:
                out["t3_thread_id"] = self._ext_t3_thread_id
            return out

    def launch(self, start, log, done, answer: str | None, env: dict, lock_fd: int, log_path: Path | None = None):
        """Run conductor and stream it into the thread. `start(**popen)` starts it or raises, and only then does the thread
        show a run. `log()` reads conductor's log lines; `done(lines it added, exit code)` runs once it exits. `env` adds to
        the server's environment, as a trial's or roster's JFLOW_CONFIG does. The launch lock stays held until `done` ends."""
        with self.cond:
            if self.proc is not None:
                raise Busy(f"{self.id} is already running", extra={"id": self.id})
            seen = len(log())
            self.proc = start(stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True,
                              env={k: v for k, v in {**os.environ, **env}.items() if v is not None})
            self.start_run(f"run-{uuid.uuid4().hex[:12]}")
            if answer is not None:
                self.message("user", answer)
            self._last_probe_sigs = None
            self._changed()
        threading.Thread(target=self.pump, args=(self.proc, log, seen, done, os.dup(lock_fd), log_path), daemon=True).start()

    def pump(self, proc: subprocess.Popen, log, seen: int, done, lock_fd: int, log_path: Path | None = None):
        tail = collections.deque(maxlen=40)
        drain = threading.Thread(target=lambda: tail.extend(proc.stderr), daemon=True)
        drain.start()
        for raw in proc.stdout:
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            if isinstance(line, dict):
                with self.cond:
                    self.conductor_event(line)
        code = proc.wait()
        drain.join(5)
        kill_group(proc)
        all_lines = log()
        new = all_lines[seen:]
        stop = next((line for line in reversed(new) if line.get("event") == "stop"), None)
        reason = str(stop.get("reason") or "") if stop else "".join(tail).strip()
        try:
            done(new, code)
        except Exception as e:  # noqa: BLE001 - a failed decision log must still end the run on the page
            reason += f"\nhq web could not log the answer: {e}"
        os.close(lock_fd)
        # The Proof rows are read before the card goes out: once RUN_FINISHED is sent, AG-UI allows no more events.
        details = self.details_for() if self.details_for and code in (0, 2) else None
        fkey = None
        if log_path is not None:
            sig = _stat_sig(log_path)
            if sig is not None:
                fkey = (str(log_path.parent), sig[0], sig[1])
        with self.cond:
            self.proc = None
            self.ext_holder = None
            self.stopped_holder = None
            self._clear_ext_events()
            self._last_probe_sigs = None
            self.log_count += sum(1 for line in new if line.get("step") == "conductor")
            if fkey is not None:
                self._file_seen[fkey] = sum(1 for line in all_lines if line.get("step") == "conductor")
            self.finish(code, reason, details)

    def cancel(self):
        with self.cond:
            proc = self.proc
            if proc is None:
                raise Busy(f"{self.id} is not running")
            self.still_ours()  # again after the wait for the lock, right before the signal
            proc.send_signal(signal.SIGTERM)
        threading.Thread(target=reap, args=(proc,), daemon=True).start()


def kill_group(proc: subprocess.Popen):
    """SIGKILL what is left of conductor's own process group; its ACP servers have their own and it stops those."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)


def reap(proc: subprocess.Popen):
    """Give a conductor sent SIGTERM GRACE seconds to stop its step, then kill its process group."""
    try:
        proc.wait(GRACE)
    except subprocess.TimeoutExpired:
        kill_group(proc)


class Console:
    """The server's state: the local factories, the issue threads and live chats by id, and the cached feed."""

    def __init__(self, h, a, factories: list[dict], default_permissions: str = "auto", t3_settings: dict | None = None):
        self.h, self.a, self.found = h, a, factories
        self.t3 = t3.Bridge(t3_settings, h.redact) if t3_settings and t3.CONVERSATIONS else None
        self.t3_off = bool(t3_settings) and self.t3 is None  # configured, but switched off (#397)
        self.serving = serving.Serving(h, factories, getattr(a, "hq", None))
        self.serving.refresh(force=True)
        self.default_permissions = default_permissions
        self.skipped: list[dict] = []  # org.yml factories discover() skipped, with why
        self.url, self.allowed_hosts = "", set()
        self.cache_lock = threading.Lock()
        self.cache: dict = {}  # GitHub reads by key, as (time, value), kept FEED_TTL seconds
        self.open_ver: dict[str, int] = {}
        self.built_from: dict[object, dict[str, int]] = {}
        self.cache_gen = 0
        self.issue_titles: dict[str, str] = {}  # cached GitHub issue titles populated on demand (never by /api/state)
        self.common_dirs: dict[tuple, Path] = {}
        self.log_cache: dict[Path, tuple[tuple, list[dict]]] = {}
        self.inflight: dict[object, threading.Event] = {}
        self.active = next(f for f in factories if f["active"])
        self.root = self.active["root"]
        self.threads: dict[str, Timeline] = {}
        self.chats: dict[str, chat.Chat] = {}
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self._state_lock = threading.Lock()
        self._state_ver = 0
        self._snapshot_key = None
        self._snapshot_etag = ""
        self._snapshot_bytes = b""
        self._snapshot_data: dict | None = None
        self._factory_cache: dict[Path, tuple[tuple, dict]] = {}
        self._issue_dir_cache: dict[tuple, tuple] = {}  # scans by common dir; run_dirs' answers by issue and common dir

    def bump_state(self):
        with self._state_lock:
            self._state_ver += 1

    def _factory_meta(self, f: dict) -> tuple[tuple, dict]:
        """Cached per-factory repos, spec seat and name, refreshed whenever hq.yml, roster.yml or config.json changes."""
        root = f["root"]
        sig = (_stat_sig(root / "hq.yml"), _stat_sig(root / "roster.yml"),
               _stat_sig(root / ".jflow" / "config.json"), f["name"])
        with self._state_lock:
            hit = self._factory_cache.get(root)
        if hit is not None and hit[0] == sig:
            return hit
        try:
            connected = self.h.connected_repos(root)
        except self.h.HqError:
            connected = []
        name = f["name"]
        with contextlib.suppress(self.h.HqError):
            name = str((self.h.load_instance(root) or {}).get("name") or name)
            f["name"] = name
        meta = {"id": f["id"], "name": name, "root": str(root), "active": f["active"],
                "source": f.get("source"), "repos": connected, "seat": chat.seat_info(self.h, root)}
        sig = (_stat_sig(root / "hq.yml"), _stat_sig(root / "roster.yml"),
               _stat_sig(root / ".jflow" / "config.json"), name)
        with self._state_lock:
            self._factory_cache[root] = (sig, meta)
        return sig, meta

    def connects(self, root: Path, repo: str) -> bool:
        """Whether the factory at `root` connects the repo now. Its run or chat on an issue shows as one only while it does."""
        return any(repo.casefold() in map(str.casefold, self._factory_meta(f)[1]["repos"]) for f in self.found if f["root"] == root)

    def must_connect(self, root: Path, repo: str):
        """Refuse once hq web has stopped, does not serve the factory, or the factory does not connect the repo."""
        if not (self.serving.serves_now(root) and self.connects(root, repo)):
            raise self.h.org.NotOurs(f"hq web does not serve {repo} for the factory at {root} now, so it left the issue as it is")

    @property
    def factories(self) -> list[dict]:
        """The factories served right now."""
        return [f for f in self.found if self.serving.serves(f)]

    def recheck(self, force: bool = False):
        """The one check (serving.check) that every API route, event stream and background loop passes first. It also
        drops the chats, threads and T3 Code projects that hq web stopped serving. A conductor it started keeps running
        and stays hidden, and still stops with hq web. During a fault everything is hidden, and chats and threads are
        kept for after the repair."""
        if not self.serving.refresh(force):
            return
        gone = self.t3.withdraw(self) if self.t3 else set()
        self.clear_cache()
        self.bump_state()
        if self.serving.fault:
            return
        with self.lock:
            chats = [c for c in self.chats.values()
                     if not self.serving.serves(c.factory) or getattr(c, "project_id", None) in gone]
            for c in chats:
                self.chats.pop(c.id, None)
            for key, t in list(self.threads.items()):
                if t.proc is None and (self.serving.is_shared(t.repo) or not self.serving.serves(t.factory)):
                    self.threads.pop(key)  # load_threads reads back the runs that are the factory's own
                    t._close_ext_fd()
        for c in chats:
            c.stop()

    def shows(self, t: Timeline | chat.Chat, scan=None) -> bool:
        """Whether a page or an event stream may have it now. A chat needs only its factory; a run its owner too."""
        if not self.serving.serves(t.factory) or not isinstance(t, Timeline):
            return self.serving.serves(t.factory)
        hidden = self.refuses(t.factory["root"], t.id, t.places, scan)
        if hidden != t.hidden:
            t.hidden = hidden
            self.bump_state()
        return not hidden and self.threads.get(t.id) is t

    def shown_threads(self) -> list[Timeline]:
        with self.lock:
            return [t for t in self.threads.values() if not t.hidden and self.serving.serves(t.factory)]

    def shown_chats(self) -> list[chat.Chat]:
        with self.lock:
            return [c for c in self.chats.values() if self.serving.serves(c.factory)]

    def repos(self) -> list[str]:
        return self.h.connected_repos(self.factory(None)["root"])

    def known(self, fid: str) -> dict:
        """A served factory by its id or canonical id; NotFound for any other, an inventory-only one included."""
        for f in self.factories:
            if fid in (f["id"], f.get("canonical_id")):
                return f
        raise NotFound(f"no local factory {fid}")

    def factory(self, fid: str | None) -> dict:
        try:
            return self.known(fid or self.active["id"])
        except NotFound as e:
            raise self.h.HqError(str(e)) from None

    def locate(self, target: str, fid: str | None = None) -> tuple[dict, str, int]:
        """The factory, owner/name and number of an issue target: in the named factory, else the factory of its
        known thread, else the first factory that connects the repo, the active one first."""
        if fid:
            f = self.factory(fid)
            return (f, *self.h.resolve_target(f["root"], target))
        error = None
        for f in self.factories:
            try:
                repo, number = self.h.resolve_target(f["root"], target)
            except self.h.HqError as e:
                error = error or e
                continue
            if self.serving.is_shared(repo):
                raise self.h.HqError(f"another organization's factory connects {repo}, or may, so name the factory "
                                     "to use")
            with self.lock:
                known = self.threads.get(f"{repo}#{number}")
            mine = known and known.factory and known.has_run() and self.connects(known.factory["root"], repo)
            return (known.factory if mine else f), repo, number
        raise error or self.h.HqError("hq web serves no factory")

    def common_dir(self, root: Path, repo: str) -> Path | None:
        """The repo checkout's common git dir, cached once found so polling runs no git subprocesses."""
        key = (root, repo, *(_stat_sig(base / ".hq" / "repos.yml") for base in (root, self.h.main_checkout(root))))
        with self.cache_lock:
            hit = self.common_dirs.get(key)
        if hit is not None and hit.is_dir():
            return hit
        try:
            checkout = self.h.find_checkout(root, repo)
        except self.h.HqError:
            return None
        out = self.h.hosts.git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if not out:
            return None
        common = Path(out)
        with self.cache_lock:
            self.common_dirs[key] = common
        return common

    def refuse_other_run(self, root: Path, repo: str, number: int, folder: Path | None = None):
        """The guard before hq web touches a run, and again after each wait, in the checkout `folder` that the action began in."""
        self.must_connect(root, repo)
        began = tuple(t.places) if (t := self.threads.get(f"{repo}#{number}")) else ()
        return self.h.org.current_run(self.h, root, repo, number, getattr(self.a, "hq", None), folder, began=began)

    def refuses(self, root: Path, issue: str, places: set[Path], scan=None) -> bool:
        """The one answer to whether the issue's run keeps hq web from showing, reading or using a thread.
        It looks now, in the checkout the repo is mapped to and in `places`, the git folders it came from.
        One answer about many shares a `scan`. A launch writes its record last, so it may have none."""
        (repo, number), t = issue.split("#"), self.threads.get(issue)
        if not self.connects(root, repo):
            return True
        ran, mapped = bool(t and t.has_run()), self.common_dir(root, repo)
        for common in {*places, *(t.places if ran else ()), mapped} - {None}:
            runs = (scan or self.scan)(common)
            dirs, withheld = ([], True) if runs is None else self.run_dirs(root, repo, int(number), common, runs)
            if withheld or (ran and not (dirs or t.starting) and (self.serving.is_shared(repo) or int(number) in runs)):
                return True
            if dirs:
                places.add(common)
        return False

    def scan(self, common: Path | None) -> dict[int, tuple[list[Path], list[Path]]] | None:
        """org.run_folders, None when hq cannot list them all: then no run shows."""
        if common is None:
            return {}
        try:
            at = [f"{common}/jflow", *(f"{common}/worktrees/{name}/{x}" for name in self.h.org.folder_names(f"{common}/worktrees") for x in ("jflow", "HEAD"))]
            sig, hit = (at, [*map(_stat_sig, at)]), self._issue_dir_cache.get((common,))
            if hit is None or hit[0] != sig:  # the signature is from before the read, so a change during it is read next time
                hit = self._issue_dir_cache[common,] = sig, self.h.org.run_folders(common)
            return hit[1]
        except (OSError, ValueError):
            return None

    def run_dirs(self, root: Path, repo: str, number: int, common: Path, runs: dict) -> tuple[list[Path], bool]:
        """The issue's jflow/<N> folders in `common` that the factory may see, and whether its run is withheld.
        In a shared repo only folders with an owner record of their own show."""
        me, shared = self.serving.viewers.get(root), self.serving.is_shared(repo)
        dirs, beside = runs.get(number, ([], []))
        if me is None or number not in runs:
            return [], me is None
        sig = me, shared, (at := [*map(str, (*dirs, *beside))]), [_stat_sig(f"{d}/{name}") for d in at for name in (
            "", self.h.org.CONTEXT_FILE, self.h.org.STANDALONE_FILE, "conductor.jsonl", "conductor.lock")]
        hit = self._issue_dir_cache.get((root, repo, number, common))
        if hit is None or hit[0] != sig:
            run = self.h.org.read_run(self.h, root, number, me, runs)
            own = [d for d in dirs if not shared or d in {file.parent for file in run.records}]
            visible, withheld = self.h.org.run_shown(self.h, run, me)
            hit = self._issue_dir_cache[root, repo, number, common] = sig, own if visible else [], withheld
        return hit[1:]

    def issue_dirs(self, root: Path, repo: str) -> dict[int, list[Path]]:
        """Each issue's jflow/<N> folders that the factory may see in the checkout the repo is mapped to."""
        runs = self.scan(common := self.common_dir(root, repo)) or {}
        return {number: dirs for number in runs if (dirs := self.run_dirs(root, repo, number, common, runs)[0])}

    def hidden(self, root: Path, repo: str) -> bool | frozenset[int]:
        """The issues whose local run this factory may not see, or True when that may be any of them."""
        runs = self.scan(self.common_dir(root, repo))
        return runs is None or self.serving.is_shared(repo) or frozenset(runs.keys() - self.issue_dirs(root, repo).keys())

    def repo_worktrees(self, root: Path, repo: str) -> dict[int, str]:
        """Live map of issue number -> worktree path on disk for real jflow/<N> linked worktrees of repo."""
        common, hidden, dirs = self.common_dir(root, repo), self.hidden(root, repo), self.issue_dirs(root, repo)
        if common is None:
            return {}
        wt_base = common / "worktrees"
        out: dict[int, str] = {}
        try:
            with os.scandir(wt_base) as it:
                for entry in it:
                    if not entry.is_dir():
                        continue
                    try:
                        head = (Path(entry.path) / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
                    except OSError:
                        continue
                    if not head.startswith(JFLOW_REF_PREFIX):
                        continue
                    num_str = head[len(JFLOW_REF_PREFIX):]
                    if not num_str.isdigit():
                        continue
                    try:
                        raw_gd = (Path(entry.path) / "gitdir").read_text(encoding="utf-8", errors="replace").strip()
                    except OSError:
                        continue
                    if not raw_gd:
                        continue
                    gd = Path(raw_gd)
                    if not gd.is_absolute():
                        gd = (Path(entry.path) / gd).resolve()
                    wt_dir = gd.parent
                    if wt_dir.is_dir() and gd.exists() and \
                            (int(num_str) in dirs if hidden is True else int(num_str) not in hidden):
                        out[int(num_str)] = str(wt_dir)
        except OSError:
            pass
        return out

    def _read_conductor_log(self, path: Path) -> tuple[list[dict], int, tuple[str, int, int] | None]:
        """Conductor lines, mtime_ns and (dir, dev, ino) from one conductor.jsonl, cached by stat sig."""
        try:
            st = path.stat()
        except OSError:
            return [], 0, None
        sig = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
        fkey = (str(path.parent), st.st_dev, st.st_ino)
        with self.cache_lock:
            hit = self.log_cache.get(path)
        if hit is not None and hit[0] == sig:
            return hit[1], st.st_mtime_ns, fkey
        lines = [line for line in self.h.read_jsonl(path) if line.get("step") == "conductor"]
        with self.cache_lock:
            self.log_cache[path] = (sig, lines)
        return lines, st.st_mtime_ns, fkey

    def read_issue_state(
        self, root: Path, repo: str, number: int, dirs: list[Path] | None = None,
    ) -> tuple[list[tuple[tuple[str, int, int], list[dict]]], dict | None, int, Path | None, int | None]:
        """Chronological (file_key, lines) chunks, live conductor.lock holder, latest log mtime_ns, and live events path."""
        paths = dirs if dirs is not None else self.issue_dirs(root, repo).get(number, [])
        chunks: list[tuple[float, int, str, tuple[str, int, int], list[dict]]] = []
        holder: dict | None = None
        log_mtime_ns = 0
        for d in paths:
            log_path = d / "conductor.jsonl"
            if os.path.isfile(log_path):  # Path.is_file raises on a locked folder on Python 3.9
                more, mtime_ns, fkey = self._read_conductor_log(log_path)
                if fkey is not None:
                    first_ts = _parse_ts(more[0].get("at")) if more else -1.0
                    chunks.append((first_ts, mtime_ns, str(d), fkey, more))
                    log_mtime_ns = max(log_mtime_ns, mtime_ns)
            if holder is None:
                holder = read_lock(d / "conductor.lock")
        if len(chunks) > 1:
            chunks.sort(key=lambda c: (c[0], c[1], c[2]))
        live_path, live_pid = None, None
        if holder is not None and isinstance(holder.get("path"), Path):
            live_path = holder["path"].parent / self.h.CONDUCTOR_EVENTS
            live_pid = holder.get("pid")
        return [(fkey, more) for _, _, _, fkey, more in chunks], holder, log_mtime_ns, live_path, live_pid

    def issue_holder(self, root: Path, repo: str, number: int) -> dict | None:
        """The live conductor.lock holder for an issue, checked right now, or None."""
        for d in self.issue_dirs(root, repo).get(number, []):
            holder = read_lock(d / "conductor.lock")
            if holder is not None:
                return holder
        return None

    def thread(self, factory: dict, repo: str, number: int, lines: list[dict] | None = None) -> Timeline:
        key = f"{repo}#{number}"
        with self.lock:
            if key not in self.threads:
                root = factory["root"]
                t = Timeline(repo, number, lines)
                t.factory = factory
                t.on_change = self.bump_state
                t.redact_data = self.h.redact_data
                t.withheld = lambda: self.refuses(t.factory["root"], key, t.places)
                t.still_ours = lambda: self.refuse_other_run(t.factory["root"], repo, number)
                t.details_for = lambda: cards.details(repo, number, self.worktree(root, repo, number))
                self.threads[key] = t
            return self.threads[key]

    def sync_issue(self, factory: dict, repo: str, number: int) -> Timeline:
        t = self.thread(factory, repo, number)
        if self.refuses(t.factory["root"], t.id, t.places):
            # a page gets an empty thread, and an action its refusal; a run that goes on stays in `threads`
            t, t.factory = Timeline(repo, number), factory
        t.sync(lambda: self.read_issue_state(t.factory["root"], repo, number), wait=True)
        return t

    def worktree(self, root: Path, repo: str, number: int) -> Path | None:
        """The issue's jflow/N worktree in the repo's checkout, when it may show, for its local `.jflow/` files."""
        return (found := self.repo_worktrees(root, repo).get(number)) and Path(found)

    def load_threads(self, *, initial: bool = False, wait: bool = False) -> list[Timeline]:
        """Every factory's conductor runs from its repos' logs and locks, synced live. An issue logged in two
        factories' checkouts shows under the first factory, as `locate` picks it."""
        seen: dict[str, Path] = {}  # the root of the factory that an issue's run showed for
        with self.lock:
            known_threads = dict(self.threads)
        for f in self.factories:
            f_root = f["root"]
            repos = self._factory_meta(f)[1]["repos"]
            for repo in repos:
                common = self.common_dir(f_root, repo)
                for number, dirs in self.issue_dirs(f_root, repo).items():
                    probe_sigs = self._issue_dir_cache.get((f_root, repo, number, common), (None,))[0]
                    key = f"{repo}#{number}"
                    if key in seen:
                        continue
                    seen[key] = f_root
                    existing = known_threads.get(key)
                    if existing is not None:
                        if existing.factory["root"] == f_root:
                            existing.places.add(common)
                            # Fast lock-free check for already-idle threads whose jsonl and lock stats did not move.
                            if (
                                existing.proc is None
                                and not existing.starting
                                and existing.ext_holder is None
                                and existing.run_id is None
                                and existing._last_probe_sigs == probe_sigs
                            ):
                                continue
                            existing.sync(
                                lambda r=f_root, rp=repo, n=number, ds=dirs: self.read_issue_state(r, rp, n, ds),
                                initial=initial, wait=wait, probe_sigs=probe_sigs,
                            )
                        else:
                            existing.sync(
                                lambda r=existing.factory["root"], rp=repo, n=number: self.read_issue_state(r, rp, n),
                                initial=initial, wait=wait,
                            )
                        continue
                    chunks, holder, log_mtime_ns, live_path, live_pid = self.read_issue_state(f_root, repo, number, dirs)
                    if not any(more for _, more in chunks) and holder is None:
                        continue
                    t = self.thread(f, repo, number)
                    t.places.add(common)
                    known_threads[key] = t
                    t.sync(lambda ch=chunks, hd=holder, mt=log_mtime_ns, lp=live_path, pid=live_pid: (ch, hd, mt, lp, pid),
                           initial=initial, wait=wait, probe_sigs=probe_sigs)
        scan = functools.cache(self.scan)
        for t in [t for t in known_threads.values() if self.serving.serves(t.factory)]:
            if seen.get(t.id) == t.factory["root"] and len(t.places) == 1 and not t.hidden:
                continue  # its only folders were just found to show
            if t.id not in seen and t.ext_holder is not None:
                t.sync(lambda: ([], None, 0, None, None), initial=initial, wait=wait)
            if not self.shows(t, scan) and t.proc is None and not t.starting:  # read anew when a run shows again
                with self.lock:
                    self.threads.pop(t.id, None)
                t._close_ext_fd()
        return [t for t in self.shown_threads() if t.has_run()]

    def start_poller(self):
        """Poll connected repos' conductor logs and locks, and T3 Code projects when configured."""
        def poll():
            while not self.stopping.wait(POLL):
                with contextlib.suppress(Exception):
                    self.recheck()
                    self.load_threads(wait=False)
        threading.Thread(target=poll, daemon=True, name="hq-web-poll").start()
        if self.t3:
            self.t3.start_poller(self)

    def state_snapshot(self) -> tuple[str, bytes, dict]:
        """Bounded in-memory /api/state snapshot: ETag, serialized JSON bytes and dict.
        Includes all active, waiting and open sessions, plus at most RECENT_CAP newest finished/stopped threads
        and RECENT_CAP newest closed/stopped chats."""
        factory_sigs = []
        factories = []
        active_repos: list[str] = []
        for f in self.factories:
            sig, meta = self._factory_meta(f)
            factory_sigs.append(sig)
            factories.append(meta)
            if f["active"]:
                active_repos = meta["repos"]
        backend = self.backend()
        perms = self.default_permissions
        with self._state_lock:
            ver = self._state_ver
            key = (ver, tuple(factory_sigs), perms, json.dumps(backend, sort_keys=True))
            if self._snapshot_key == key and self._snapshot_data is not None:
                return self._snapshot_etag, self._snapshot_bytes, self._snapshot_data
        all_threads = [t for t in self.shown_threads() if t.has_run()]
        all_chats = self.shown_chats()
        live_threads, past_threads = [], []
        for t in all_threads:
            s = t.summary()
            if s["active"] or s["status"] in ("new", "running", "waiting"):
                live_threads.append(s)
            else:
                past_threads.append(s)
        past_threads.sort(key=lambda s: (_parse_ts(s["updated_at"]), s["id"]), reverse=True)
        open_chats, past_chats = [], []
        for c in all_chats:
            s = c.summary()
            if s["active"] or s["status"] in ("new", "running", "waiting", "idle"):
                open_chats.append(s)
            else:
                past_chats.append(s)
        past_chats.sort(key=lambda s: (_parse_ts(s["updated_at"]), s["id"]), reverse=True)
        shown_threads = live_threads + past_threads[:RECENT_CAP]
        shown_chats = open_chats + past_chats[:RECENT_CAP]
        # Only active/waiting runs and open chats appear in Active sessions, so only their titles go into
        # /api/state (never finished runs), bounded by STATE_TITLE_BUDGET bytes.
        active_issues = {t["id"] for t in live_threads} | {c["issue"] for c in open_chats if c.get("issue")}
        issue_titles: dict[str, str] = {}
        used_bytes = 2  # "{}"
        with self.cache_lock:
            for k in sorted(active_issues):
                raw_title = self.issue_titles.get(k)
                if not raw_title:
                    continue
                clipped = raw_title if len(raw_title) <= STATE_TITLE_CHARS else raw_title[:STATE_TITLE_CHARS - 1] + "…"
                entry_bytes = len(json.dumps(k, ensure_ascii=False).encode("utf-8")) + 1 + len(
                    json.dumps(clipped, ensure_ascii=False).encode("utf-8")
                ) + (1 if issue_titles else 0)
                if used_bytes + entry_bytes > STATE_TITLE_BUDGET:
                    break
                issue_titles[k] = clipped
                used_bytes += entry_bytes
        data = self.h.redact_data({
            "factories": factories,
            "repos": active_repos,
            "threads": shown_threads,
            "chats": shown_chats,
            "issue_titles": issue_titles,
            "default_permissions": perms,
            "chat_backend": backend,
        })
        raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        etag = f'"{hashlib.sha256(raw).hexdigest()[:24]}"'
        with self._state_lock:
            if self._state_ver == ver:
                self._snapshot_key = key
                self._snapshot_etag = etag
                self._snapshot_bytes = raw
                self._snapshot_data = data
        return etag, raw, data

    def state(self) -> dict:
        return self.state_snapshot()[2]

    def _remember_titles(self, repo: str, issues: list[dict]):
        """Record GitHub issue titles into in-memory cache; bumps /api/state only if an active session's title changed."""
        if not issues:
            return
        with self.lock:
            active_issues = {
                t.id for t in self.threads.values()
                if t.has_run() and (t.proc is not None or t.ext_holder is not None or t.status in ("new", "running", "waiting"))
            } | {
                f"{c.issue[0]}#{c.issue[1]}" for c in self.chats.values()
                if c.issue and not c.closed and c.status in ("new", "running", "waiting", "idle")
            }
        changed_active = False
        with self.cache_lock:
            for item in issues:
                num = item.get("number")
                title = item.get("title")
                if isinstance(num, int) and isinstance(title, str) and title.strip():
                    key = f"{repo}#{num}"
                    clean = self.h.redact(title.strip())
                    if self.issue_titles.get(key) != clean:
                        self.issue_titles[key] = clean
                        if key in active_issues:
                            changed_active = True
        if changed_active:
            self.bump_state()

    def _collect_sessions(self) -> tuple[list[dict], list[dict]]:
        """Redacted summaries of every conductor run and T3, live or archived chat that may show now: ask after any GitHub wait."""
        all_threads, all_chats = self.load_threads(), self.shown_chats()
        chat_ids = {c.id for c in all_chats}
        runs = [self.h.redact_data(t.summary()) for t in all_threads]
        chats = [self.h.redact_data(c.summary()) for c in all_chats]
        if self.t3 is not None:
            chats.extend(
                self.h.redact_data(archived)
                for archived in self.t3.archived_summaries()
                if archived["id"] not in chat_ids
            )
        return runs, chats

    def _issue_session_entry(self, kind: str, summary: dict) -> dict:
        if kind == "run":
            return {
                "id": summary["id"],
                "kind": "run",
                "title": "Conductor run",
                "status": summary["status"],
                "step": summary.get("step"),
                "active": bool(summary.get("active")),
                "question": summary.get("question"),
                "started_at": summary.get("started_at"),
                "updated_at": summary.get("updated_at"),
            }
        return {
            "id": summary["id"],
            "kind": "chat",
            "title": summary.get("title") or summary["id"],
            "status": summary["status"],
            "active": bool(summary.get("active")),
            "question": summary.get("question"),
            "backend": summary.get("backend"),
            "t3": summary.get("t3"),
            "started_at": summary.get("started_at"),
            "updated_at": summary.get("updated_at"),
        }

    def chat_live_run(self, chat_summary: dict) -> dict | None:
        """Active conductor run for a T3-backed chat: match T3CODE_THREAD_ID first, else linked owner/repo#N."""
        if chat_summary.get("backend") != "t3":
            return None
        t3_tid = (chat_summary.get("t3") or {}).get("threadId")
        issue = chat_summary.get("issue")
        by_issue = None
        for t in self.shown_threads():
            s = t.summary()
            if not s["active"]:
                continue
            if t3_tid and s.get("t3_thread_id") == t3_tid:
                return self.h.redact_data(s)
            if issue and s["id"] == issue and by_issue is None:
                by_issue = s
        return self.h.redact_data(by_issue) if by_issue is not None else None

    def issue_linked_sessions(self, issue_key: str) -> list[dict]:
        """All conductor runs and live/T3/archived chats linked to `owner/repo#N`, sorted by click priority."""
        runs, chats = self._collect_sessions()
        sessions = [self._issue_session_entry("run", r) for r in runs if r["id"] == issue_key]
        sessions.extend(self._issue_session_entry("chat", c) for c in chats if c.get("issue") == issue_key)
        sessions.sort(key=session_priority_key)
        return sessions

    def _fetch_closed_repo(self, repo: str, needed: set[int]) -> dict:
        """Batched GitHub read for closed issues and closed/merged PRs of one repo, paginating until all needed
        issues are resolved or the endpoint ends (bounded by CLOSED_MAX_PAGES with truncation warnings)."""
        h = self.h

        def read_issues() -> tuple[dict[int, dict], bool, list[str]]:
            by_num: dict[int, dict] = {}
            seen_ids: set[int] = set()
            exhausted = False
            warns: list[str] = []
            for page in range(1, CLOSED_MAX_PAGES + 1):
                raw = h.gh("api", "-X", "GET", f"repos/{repo}/issues",
                           "-f", "state=closed", "-f", "sort=updated", "-f", "direction=desc",
                           "-f", "per_page=100", "-f", f"page={page}", parse_json=True)
                rows = raw if isinstance(raw, list) else []
                added_any = False
                for item in rows:
                    if not isinstance(item, dict) or not isinstance(item.get("number"), int):
                        continue
                    num = item["number"]
                    if num not in seen_ids:
                        seen_ids.add(num)
                        added_any = True
                    if "pull_request" not in item:
                        by_num[num] = item
                if len(rows) < 100 or (page > 1 and not added_any):
                    exhausted = True
                    break
                if needed and needed <= set(by_num):
                    break
            still_missing = sorted(needed - set(by_num)) if not exhausted else []
            for num in still_missing:
                try:
                    one = h.gh("api", f"repos/{repo}/issues/{num}", parse_json=True)
                except h.HqError as e:
                    if "404" not in str(e) and "Not Found" not in str(e):
                        warns.append(h.redact(f"{repo}#{num}: {e}"))
                    continue
                if isinstance(one, dict) and "pull_request" not in one and isinstance(one.get("number"), int):
                    by_num[one["number"]] = one
            return by_num, exhausted, warns

        def read_pulls() -> tuple[dict[int, list[dict]], bool, list[str]]:
            by_issue: dict[int, list[dict]] = collections.defaultdict(list)
            seen_prs: set[int] = set()
            merged_issues: set[int] = set()
            exhausted = False
            warns: list[str] = []
            for page in range(1, CLOSED_MAX_PAGES + 1):
                raw = h.gh("api", "-X", "GET", f"repos/{repo}/pulls",
                           "-f", "state=closed", "-f", "sort=updated", "-f", "direction=desc",
                           "-f", "per_page=100", "-f", f"page={page}", parse_json=True)
                rows = raw if isinstance(raw, list) else []
                added_any = False
                for pr in rows:
                    if not isinstance(pr, dict) or not isinstance(pr.get("number"), int):
                        continue
                    pnum = pr["number"]
                    if pnum not in seen_prs:
                        seen_prs.add(pnum)
                        added_any = True
                    summary = _pr_summary(repo, pr)
                    for n in _pr_linked_numbers(h, pr):
                        by_issue[n].append(summary)
                        if summary["merged"]:
                            merged_issues.add(n)
                if len(rows) < 100 or (page > 1 and not added_any):
                    exhausted = True
                    break
                if needed and needed <= merged_issues:
                    break
            if not exhausted and (needed - merged_issues):
                warns.append(f"{repo}: closed pull request history truncated after {CLOSED_MAX_PAGES * 100} PRs")
            return dict(by_issue), exhausted, warns

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            issues_f = pool.submit(read_issues)
            pulls_f = pool.submit(read_pulls)
            issues_by_num, issues_exhausted, issue_warns = issues_f.result()
            pulls_by_issue, pulls_exhausted, pull_warns = pulls_f.result()
        self._remember_titles(repo, list(issues_by_num.values()))
        return {
            "issues": issues_by_num,
            "pulls_by_issue": pulls_by_issue,
            "issues_exhausted": issues_exhausted,
            "pulls_exhausted": pulls_exhausted,
            "fetched_issue_nums": set(issues_by_num) | set(needed),
            "fetched_pull_nums": set(needed),
            "warnings": issue_warns + pull_warns,
        }

    def closed_items(self, repo: str, needed: set[int], refresh: bool = False) -> tuple[float, dict]:
        """In-memory cached closed issues and PRs for a repo; kept CLOSED_TTL seconds until Refresh or expiry."""
        key = ("closed_items", repo)
        while True:
            ev = None
            with self.cache_lock:
                hit = self.cache.get(key)
                gen = self.cache_gen
                if (
                    not refresh
                    and hit is not None
                    and time.time() - hit[0] <= CLOSED_TTL
                    and (hit[1]["issues_exhausted"] or needed <= hit[1]["fetched_issue_nums"])
                    and (hit[1]["pulls_exhausted"] or needed <= hit[1]["fetched_pull_nums"])
                ):
                    return hit
                if not refresh:
                    wait = self.inflight.get(key)
                    if wait is None:
                        ev = self.inflight[key] = threading.Event()
                else:
                    wait = None
            if wait is not None:
                wait.wait()
                continue
            try:
                data = self._fetch_closed_repo(repo, needed)
            except BaseException:
                if ev is not None:
                    with self.cache_lock:
                        self.inflight.pop(key, None)
                    ev.set()
                raise
            stored_at = time.time()
            with self.cache_lock:
                if self.cache_gen == gen:
                    self.cache[key] = (stored_at, data)
                if ev is not None:
                    self.inflight.pop(key, None)
            if ev is not None:
                ev.set()
            return stored_at, data

    def activity_github(self, repos_needed: dict[str, set[int]], refresh: bool) -> tuple[dict[str, dict], list[str], float]:
        """Load GitHub titles, issue states and PR states for Activity's issue repos, sharing the 60s open_items
        cache and batching closed issues in memory. Failing repos fall back with redacted warnings."""
        if not repos_needed:
            return {}, [], time.time()

        def one_repo(repo: str, needed: set[int]) -> tuple[dict[str, dict], str | None, float | None]:
            times: list[float] = []
            try:
                open_issues, open_pulls = self.open_items(repo, refresh=refresh, times=times)
            except Exception as e:  # noqa: BLE001 - GitHub failures fall back to owner/repo#N with a warning
                return {}, self.h.redact(f"{repo}: {getattr(e, 'stderr', '') or e}".strip()), None
            meta: dict[str, dict] = {}
            open_by_num = {i["number"]: i for i in open_issues if isinstance(i.get("number"), int)}
            open_prs_by_issue: dict[int, list[dict]] = collections.defaultdict(list)
            for pr in open_pulls:
                if not isinstance(pr, dict) or not isinstance(pr.get("number"), int):
                    continue
                summary = _pr_summary(repo, pr)
                for n in _pr_linked_numbers(self.h, pr):
                    open_prs_by_issue[n].append(summary)
            for num in needed:
                if num in open_by_num:
                    iss = open_by_num[num]
                    meta[f"{repo}#{num}"] = {
                        "title": str(iss.get("title") or "").strip() or None,
                        "state": "open",
                        "labels": self.h.label_names(iss),
                        "url": str(iss.get("html_url") or f"https://github.com/{repo}/issues/{num}"),
                        "pull_requests": list(open_prs_by_issue.get(num, [])),
                    }
            missing = needed - set(open_by_num)
            warning = None
            if missing:
                try:
                    cts, closed = self.closed_items(repo, missing, refresh=refresh)
                    times.append(cts)
                except Exception as e:  # noqa: BLE001 - closed fetch failure keeps open items and warns
                    warning = self.h.redact(f"{repo}: {getattr(e, 'stderr', '') or e}".strip())
                else:
                    closed_issues = closed["issues"]
                    closed_prs = closed["pulls_by_issue"]
                    if closed.get("warnings"):
                        warning = "; ".join(closed["warnings"])
                    for num in missing:
                        iss = closed_issues.get(num)
                        prs = list(open_prs_by_issue.get(num, [])) + list(closed_prs.get(num, []))
                        # Deduplicate PRs by number in case one moved between fetches.
                        dedup_prs = list({p["number"]: p for p in prs}.values())
                        if iss is not None or dedup_prs:
                            meta[f"{repo}#{num}"] = {
                                "title": str(iss.get("title") or "").strip() or None if iss else None,
                                "state": str(iss.get("state") or "closed") if iss else ("closed" if any(p["merged"] for p in dedup_prs) else None),
                                "labels": self.h.label_names(iss) if iss else [],
                                "url": str((iss or {}).get("html_url") or f"https://github.com/{repo}/issues/{num}"),
                                "pull_requests": dedup_prs,
                            }
            return meta, warning, min(times) if times else None

        items = list(repos_needed.items())
        if len(items) <= 1:
            results = [one_repo(r, nums) for r, nums in items]
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(items))) as pool:
                results = list(pool.map(lambda pair: one_repo(pair[0], pair[1]), items))
        merged: dict[str, dict] = {}
        warnings: list[str] = []
        times: list[float] = []
        for m, warn, ts in results:
            merged.update(m)
            if warn:
                warnings.append(warn)
            if ts is not None:
                times.append(ts)
        return merged, warnings, min(times) if times else time.time()

    def _factory_for_repo(self, fid: str | None, repo: str) -> dict | None:
        if fid:
            with contextlib.suppress(NotFound):
                return self.known(fid)
        for f in self.factories:
            if repo in self._factory_meta(f)[1]["repos"]:
                return f
        return self.active

    def activity(self, *, q: str = "", factory: str = "", stage: str = "", status: str = "",
                 offset: int = 0, limit: int = ACTIVITY_LIMIT, refresh: bool = False) -> dict:
        """Paged unified activity across all factories: one row per issue (collapsing conductor runs and linked
        live/T3 sessions) plus unlinked chats, ordered newest movement first, with cached GitHub titles and PR
        states, live worktree links, server-side search, factory/stage filters, stage counts, and redaction."""
        if offset < 0:
            raise BadRequest("offset must be 0 or greater")
        if limit < 1:
            raise BadRequest("limit must be 1 or greater")
        limit = min(limit, ACTIVITY_MAX_LIMIT)
        stage_norm = stage.strip().lower()
        status_norm = status.strip().lower()
        if stage_norm and stage_norm != "all" and stage_norm not in STAGE_LABELS:
            raise BadRequest(f"unknown stage filter {stage!r}")
        if (
            status_norm
            and status_norm != "all"
            and status_norm not in STAGE_LABELS
            and status_norm not in LEGACY_STAGE_BUCKETS
            and status_norm not in ACTIVITY_STATUSES
        ):
            raise BadRequest(f"unknown status filter {status!r}")
        factory_norm = factory.strip()
        if factory_norm and factory_norm != "all":
            factory_norm = self.known(factory_norm)["id"]
        words = q.strip().lower()

        runs, chats = self._collect_sessions()
        grouped_runs: dict[str, dict] = {}
        grouped_chats: dict[str, list[dict]] = collections.defaultdict(list)
        unlinked_chats: list[dict] = []
        for r in runs:
            grouped_runs[r["id"]] = r
        for c in chats:
            issue = c.get("issue")
            if isinstance(issue, str) and "#" in issue:
                grouped_chats[issue].append(c)
            else:
                unlinked_chats.append(c)

        issue_keys = set(grouped_runs) | set(grouped_chats)
        repos_needed: dict[str, set[int]] = collections.defaultdict(set)
        issue_parts: dict[str, tuple[str, int]] = {}
        for key in issue_keys:
            repo, num_s = key.rsplit("#", 1)
            if num_s.isdigit():
                num = int(num_s)
                issue_parts[key] = (repo, num)
                repos_needed[repo].add(num)

        gh_meta, warnings, read_at = self.activity_github(repos_needed, refresh=refresh)
        now = {(s["id"], s["started_at"], s.get("issue")) for part in self._collect_sessions() for s in part}
        if not now.issuperset((s["id"], s["started_at"], s.get("issue")) for s in (*runs, *chats)):  # one of them may not show any more, or not here
            return self.activity(q=q, factory=factory, stage=stage, status=status, offset=offset, limit=limit)

        worktrees_by_repo: dict[tuple[Path, str], dict[int, str]] = {}
        gate_by_factory: dict[str, tuple[str, str]] = {}

        def worktree_for(f: dict | None, repo: str, num: int) -> dict | None:
            if f is None:
                return None
            wkey = (f["root"], repo)
            if wkey not in worktrees_by_repo:
                worktrees_by_repo[wkey] = self.repo_worktrees(f["root"], repo)
            wt_path = worktrees_by_repo[wkey].get(num)
            return {"path": wt_path} if wt_path else None

        def gate_for(f: dict | None) -> tuple[str, str]:
            if f is None:
                return self.h.DEFAULT_GATE_LABEL, self.h.DEFAULT_GATE_COLUMN
            fid = f["id"]
            if fid not in gate_by_factory:
                try:
                    gate_by_factory[fid] = views.gate(self.h, f["root"])
                except self.h.HqError:
                    gate_by_factory[fid] = (self.h.DEFAULT_GATE_LABEL, self.h.DEFAULT_GATE_COLUMN)
            return gate_by_factory[fid]

        items: list[dict] = []
        for key, (repo, num) in issue_parts.items():
            run = grouped_runs.get(key)
            ichats = grouped_chats.get(key, [])
            run_entry = self._issue_session_entry("run", run) if run else None
            chat_entries = [self._issue_session_entry("chat", c) for c in ichats]
            sessions = ([run_entry] if run_entry else []) + chat_entries
            sessions.sort(key=session_priority_key)
            primary = sessions[0]
            # Factory: prefer conductor run's factory, else newest chat's factory, else repo owner.
            fid = (run.get("factory") if run else None) or next(
                (c.get("factory") for c in sorted(ichats, key=lambda x: _parse_ts(x.get("updated_at")), reverse=True)
                 if c.get("factory")),
                None,
            )
            fobj = self._factory_for_repo(fid, repo)
            fid = fid or (fobj["id"] if fobj else None)
            gate_label, gate_column = gate_for(fobj)
            gh_info = gh_meta.get(key)
            prs = list(gh_info["pull_requests"]) if gh_info else []
            open_prs = [p for p in prs if p.get("state") == "open"]
            primary_pr = _pick_primary_pr(prs)
            board_column = (
                self.h.board_fields(
                    gh_info.get("labels") or [],
                    gh_info.get("state") == "closed",
                    bool(open_prs),
                    bool(open_prs) and all(p.get("draft") for p in open_prs),
                    gate_label,
                    gate_column,
                )["Status"]
                if gh_info
                else None
            )
            stage_key = resolve_issue_stage(
                run=run_entry,
                chats=chat_entries,
                gh_issue=gh_info,
                prs=prs,
                gate_label=gate_label,
                column=board_column,
                gate_column=gate_column,
            )
            gh_title = self.h.redact(gh_info["title"]) if gh_info and gh_info.get("title") else None
            started_vals = [s["started_at"] for s in sessions if s.get("started_at")]
            updated_vals = [s["updated_at"] for s in sessions if s.get("updated_at")]
            started_at = min(started_vals, key=_parse_ts) if started_vals else None
            updated_at = max(updated_vals, key=_parse_ts) if updated_vals else None
            items.append(self.h.redact_data({
                "kind": "issue",
                "id": key,
                "repo": repo,
                "number": num,
                "issue": key,
                "issue_url": (gh_info or {}).get("url") or f"https://github.com/{repo}/issues/{num}",
                "factory": fid,
                "title": gh_title or key,
                "github_title": gh_title,
                "stage": stage_key,
                "stage_label": STAGE_LABELS[stage_key],
                "status": primary["status"],
                "question": primary.get("question"),
                "active": any(s["active"] for s in sessions),
                "primary_session": primary,
                "sessions": sessions,
                "pull_request": primary_pr,
                "pull_requests": prs,
                "worktree": worktree_for(fobj, repo, num),
                "started_at": started_at,
                "updated_at": updated_at,
            }))

        for c in unlinked_chats:
            stage_key = resolve_chat_stage(c)
            items.append({
                "kind": "chat",
                "stage": stage_key,
                "stage_label": STAGE_LABELS[stage_key],
                **c,
            })

        items.sort(key=lambda item: (_parse_ts(item.get("updated_at")), item["id"]), reverse=True)
        total = len(items)
        issue_pat = (
            re.compile(rf"(?<![\w/]){re.escape(words)}(?!\d)")
            if words and ISSUE_QUERY_RE.match(words)
            else None
        )
        near = []
        for item in items:
            if factory_norm and factory_norm != "all" and item.get("factory") != factory_norm:
                continue
            if words:
                session_bits = []
                for s in item.get("sessions") or []:
                    session_bits.append(str(s.get("title") or ""))
                    session_bits.append(str(s.get("question") or ""))
                haystack = " ".join((
                    str(item.get("id") or ""),
                    str(item.get("title") or ""),
                    str(item.get("question") or ""),
                    str(item.get("issue") or ""),
                    str(item.get("stage_label") or ""),
                    str(item.get("stage") or ""),
                    ACTIVITY_DOING.get(str(item.get("status") or ""), str(item.get("status") or "")),
                    *session_bits,
                )).lower()
                if issue_pat is not None:
                    if not issue_pat.search(haystack):
                        continue
                elif words not in haystack:
                    continue
            near.append(item)

        counts = {"all": len(near)}
        for stage_id in ACTIVITY_STAGES:
            counts[stage_id] = sum(1 for item in near if item["stage"] == stage_id)

        filt = stage_norm or status_norm
        if not filt or filt == "all":
            matched = near
        elif filt in STAGE_LABELS:
            matched = [item for item in near if item["stage"] == filt]
        elif filt in LEGACY_STAGE_BUCKETS:
            allowed = LEGACY_STAGE_BUCKETS[filt]
            matched = [item for item in near if item["stage"] in allowed]
        else:
            matched = [item for item in near if item["status"] == filt]

        page = matched[offset:offset + limit]
        has_more = offset + len(page) < len(matched)
        return {
            "items": page,
            "total": total,
            "filtered_total": len(matched),
            "offset": offset,
            "limit": limit,
            "has_more": has_more,
            "next_offset": offset + len(page) if has_more else None,
            "counts": counts,
            "warnings": warnings,
            "read_at": iso_utc(read_at),
        }

    def backend(self) -> dict:
        if self.t3_off:
            return {"backend": "off", "notice": t3.OFF}
        return self.t3.summary() if self.t3 else {"backend": "acp"}

    # ---------------------------------------------------------------- read-only views

    def clear_cache(self):
        with self.cache_lock:
            self.cache.clear()
            self.issue_titles.clear()
            self.built_from.clear()
            self.common_dirs.clear()
            self._issue_dir_cache.clear()
            self.cache_gen += 1
        with self._state_lock:
            self._factory_cache.clear()
            self._state_ver += 1

    def cached_entry(self, key, refresh: bool, read, read_refresh=None, *, stale_ver: int | None = None):
        """(cached_at, value) for read(), kept FEED_TTL seconds: expired and cold reads wait for fresh data,
        concurrent non-refresh callers share one fetch, and refresh=True forces a fresh read."""
        fetch = read_refresh or read
        while True:
            ev = None
            stale_deps = None
            with self.cache_lock:
                hit = self.cache.get(key)
                gen = self.cache_gen
                repo_ver = self.open_ver.get(key[1]) if isinstance(key, tuple) and key[0] == "open_items" else None
                same_stale = stale_ver is not None and repo_ver == stale_ver
                if not refresh and hit is not None and not same_stale and time.time() - hit[0] <= FEED_TTL:
                    return hit
                if not refresh and hit is not None:
                    stale_deps = self.built_from.get(key)
                if not refresh:
                    wait = self.inflight.get(key)
                    if wait is None:
                        ev = self.inflight[key] = threading.Event()
                else:
                    wait = None
            if wait is not None:
                wait.wait()
                continue
            try:
                result = fetch() if refresh else (read(stale_deps) if stale_deps is not None else read())
            except BaseException:
                if ev is not None:
                    with self.cache_lock:
                        self.inflight.pop(key, None)
                    ev.set()
                raise
            if isinstance(result, _Stamped):
                stored_at, value, deps = result.at, result.value, result.deps
            else:
                stored_at, value, deps = time.time(), result, None
            with self.cache_lock:
                if self.cache_gen == gen:
                    self.cache[key] = (stored_at, value)
                    if isinstance(key, tuple) and key[0] == "open_items":
                        self.open_ver[key[1]] = self.open_ver.get(key[1], 0) + 1
                    if deps is not None:
                        self.built_from[key] = deps
                if ev is not None:
                    self.inflight.pop(key, None)
            if ev is not None:
                ev.set()
            return stored_at, value

    def cached_runs(self, f: dict, key: tuple, refresh: bool, read, read_refresh=None):
        """cached_entry for an answer with facts of the factory's local runs. It is good only while the same checkouts
        are mapped and the same runs may show, also once it has waited for GitHub."""
        root, looked = f["root"], None
        while looked != (now := tuple(
                (r, self.common_dir(root, r), hid := self.hidden(root, r), hid is True and (*self.issue_dirs(root, r),))
                for r in self._factory_meta(f)[1]["repos"])):
            looked, hit = now, self.cached_entry((*key, now), refresh, read, read_refresh)
        if not self.serving.serves_now(root):
            raise NotFound(f"hq web does not serve factory {f['id']} now")
        return hit

    def cached(self, key, refresh: bool, read, read_refresh=None):
        return self.cached_entry(key, refresh, read, read_refresh)[1]

    def open_items(self, repo: str, refresh: bool = False, times: list[float] | None = None,
                   deps: dict[str, int] | None = None, stale_deps: dict[str, int] | None = None):
        stale_ver = stale_deps.get(repo) if stale_deps else None
        ts, value = self.cached_entry(("open_items", repo), refresh, lambda: self.h.open_items(repo),
                                      stale_ver=stale_ver)
        if isinstance(value, tuple) and value:
            self._remember_titles(repo, value[0])
        if times is not None:
            times.append(ts)
        if deps is not None:
            with self.cache_lock:
                deps[repo] = self.open_ver.get(repo, 0)
        return value

    def is_writer(self, repo: str, login: str, lost, refresh: bool = False) -> bool | None:
        key = ("writer", repo, login)
        with self.cache_lock:
            hit = self.cache.get(key)
            gen = self.cache_gen
        if not refresh and hit is not None and time.time() - hit[0] <= FEED_TTL:
            return hit[1]
        result = self.h._writer_permission(repo, login, lost)
        if result is not None:
            with self.cache_lock:
                if self.cache_gen == gen:
                    self.cache[key] = (time.time(), result)
        return result

    def login(self) -> str:
        return self.h.gh("api", "user", parse_json=True)["login"]

    def factory_queue(self, f: dict, force: bool = False, times: list[float] | None = None,
                      deps: dict[str, int] | None = None,
                      stale_deps: dict[str, int] | None = None) -> tuple[list[dict], list[str]]:
        """A factory's `hq queue` items for everyone, each with its factory, and per-repo errors."""
        label, column = views.gate(self.h, f["root"])
        repos = self.h.connected_repos(f["root"])
        if len(repos) <= 1:
            found = [self.repo_queue(f, repo, label, column, force=force, times=times, deps=deps,
                                     stale_deps=stale_deps) for repo in repos]
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(repos))) as pool:
                found = list(pool.map(lambda r: self.repo_queue(f, r, label, column, force=force, times=times,
                                                                deps=deps, stale_deps=stale_deps), repos))
        return self.h.ranked([i for items, _ in found for i in items], repos, [column, "Review"]), \
            [e for _, e in found if e]

    def repo_queue(self, f: dict, repo: str, label: str, column: str, force: bool = False,
                   times: list[float] | None = None, deps: dict[str, int] | None = None,
                   stale_deps: dict[str, int] | None = None) -> tuple[list[dict], str | None]:
        try:
            items = self.h.queue_items(repo, label, column,
                                       open_fn=lambda r: self.open_items(r, refresh=force, times=times, deps=deps,
                                                                         stale_deps=stale_deps))
            return [dict(i, factory=f["id"]) for i in items], None
        except Exception as e:  # noqa: BLE001 - one repo's GitHub failure leaves the others listed
            return [], self.h.redact(f"{f['name']}: {repo}: {getattr(e, 'stderr', '') or e}".strip())

    def _stamped_factory_queue(self, f: dict, force: bool, stale_deps: dict[str, int] | None = None) -> _Stamped:
        times: list[float] = []
        deps: dict[str, int] = {}
        value = self.factory_queue(f, force=force, times=times, deps=deps, stale_deps=stale_deps)
        return _Stamped(min(times) if times else time.time(), value, deps)

    def inbox(self, everyone: bool, refresh: bool) -> dict:
        """What waits on the human: every factory's waiting conductor runs, and each factory's `hq queue` items for
        the logged-in GitHub user, or for everyone. A repo GitHub fails on is an error beside the rest."""
        h = self.h
        workers = min(8, len(self.factories) + (2 if not everyone else 1))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            queue_fs = [pool.submit(self.cached_entry, ("queue", f["id"]), refresh,
                                    lambda sd=None, f=f: self._stamped_factory_queue(f, force=False, stale_deps=sd),
                                    lambda f=f: self._stamped_factory_queue(f, force=True))
                        for f in self.factories]
            login_f = pool.submit(self.cached, "login", refresh, self.login) if not everyone else None
            items, errors, person, times = [], [], None, []
            for qf in queue_fs:
                ts, (more, why) = qf.result()
                times.append(ts)
                items += more
                errors += why
            if login_f is not None:
                try:
                    person = login_f.result()
                except Exception as e:  # noqa: BLE001 - without a login the inbox still lists the waiting runs
                    errors.append(h.redact(f"GitHub login: {getattr(e, 'stderr', '') or e}".strip()))
                    items = []
                else:
                    items = [i for i in items if h.waits_on(i, person.casefold())]
        waiting = [t.summary() for t in self.load_threads() if t.status == "waiting"]  # read after the GitHub wait
        waiting_chats = [s for c in self.shown_chats() if (s := c.summary())["status"] == "waiting"]
        read_at = iso_utc(min(times)) if times else iso_utc(time.time())
        return h.redact_data({"person": person, "everyone": everyone, "runs": waiting, "chats": waiting_chats,
                              "items": items, "errors": errors, "read_at": read_at})

    def settings(self) -> dict:
        a = self.a
        return self.h.redact_data({
            "url": self.url, "allowed_hosts": sorted(self.allowed_hosts),
            "factories_file": str(self.h.factories_file()),
            "factories": [{"id": f["id"], "name": f["name"], "root": str(f["root"]), "source": f.get("source"),
                           "active": f["active"], "canonical_id": f.get("canonical_id")} for f in self.factories],
            "skipped": self.skipped, "hqs": views.host_inventory(self.h, getattr(a, "hq", None)), "hq": views.host_hq(self.h, getattr(a, "hq", None)), "default_permissions": self.default_permissions, "chat_backend": self.backend(),
            "overrides": {flag: getattr(a, attr, None) or None for flag, attr in (
                ("--conductor", "conductor"), ("--jflow", "jflow"), ("--config", "config"),
                ("--chat-permissions", "chat_permissions"), ("--t3-url", "t3_url"))}})

    def set_default_permissions(self, mode: str) -> dict:
        """Settings' Default chat permissions: saved to factories.yml, then the default for every new chat."""
        self.default_permissions = chat.save_default_permissions(self.h, mode)
        self.bump_state()
        return self.settings()

    def review_state(
        self,
        fid: str,
        *,
        target: str | None = None,
        repo: str | None = None,
        pr: str | None = None,
        issue: str | None = None,
        board: str | None = None,
        refresh: bool = False,
    ) -> dict:
        """Read-only review-state assessment for one target or all open PRs in a factory."""
        f = self.known(fid)
        fid = f["id"]
        h, root = self.h, f["root"]
        pr_num: int | None = None
        issue_num: int | None = None
        if pr is not None:
            try:
                pr_num = int(pr)
                if pr_num < 1:
                    raise ValueError
            except ValueError:
                raise BadRequest("pr must be a positive integer") from None
        if issue is not None:
            try:
                issue_num = int(issue)
                if issue_num < 1:
                    raise ValueError
            except ValueError:
                raise BadRequest("issue must be a positive integer") from None
        if board is not None:
            try:
                h.review_state.parse_board(h, board, "board")
            except h.HqError as exc:
                raise BadRequest(str(exc)) from None

        explicit_hq = getattr(self.a, "hq", None)
        if target or pr_num is not None or issue_num is not None:
            def read_one():
                try:
                    return h.review_state.assess_target(
                        h, root, target=target, repo=repo, pr=pr_num, issue=issue_num,
                        board=board, explicit_hq=explicit_hq,
                    )
                except h.HqError as exc:
                    raise BadRequest(str(exc)) from None

            _, data = self.cached_runs(
                f, ("review_state_item", fid, target or "", repo or "", pr_num, issue_num, board or ""),
                refresh,
                read_one,
            )
            return data

        meta = {"id": f["id"], "name": f["name"], "root": str(root.resolve())}

        def read_all():
            try:
                return h.review_state.assess_factory(
                    h, root, repo=repo, board=board, explicit_hq=explicit_hq, factory_meta=meta,
                )
            except h.HqError as exc:
                raise BadRequest(str(exc)) from None

        ts, data = self.cached_runs(f, ("review_state_factory", fid, repo or "", board or ""), refresh, read_all)
        return {**data, "read_at": iso_utc(ts)}

    def view(self, fid: str, name: str, backlog: bool, refresh: bool) -> dict:
        """One factory's read-only view; NotFound for an unknown factory or view."""
        f = self.known(fid)
        fid = f["id"]
        if name not in views.VIEWS:
            raise NotFound(f"no view {name} for factory {fid}")
        h, root = self.h, f["root"]
        if name == "overview":
            runs = [t.summary() for t in self.load_threads() if t.factory is f]
            data = views.overview(h, root, runs)
        elif name == "queue":
            def read_queue(force: bool, stale_deps: dict[str, int] | None = None) -> _Stamped:
                times: list[float] = []
                deps: dict[str, int] = {}
                full = views.queue(h, root, True,
                                   open_fn=lambda r: self.open_items(r, refresh=force, times=times, deps=deps,
                                                                     stale_deps=stale_deps),
                                   writer_fn=lambda r, who, lost: self.is_writer(r, who, lost, refresh=force),
                                   shared=lambda repo: self.hidden(root, repo))
                return _Stamped(min(times) if times else time.time(), full, deps)

            ts, full = self.cached_runs(f, ("feed", fid), refresh,
                                        lambda sd=None: read_queue(False, sd), lambda: read_queue(True))
            filtered = views.filter_queue(h, root, full, backlog)
            # Enrich open issue items outside the 60s GitHub cache with live worktrees, linked PR details (from
            # cached open_items, zero extra gh calls) and linked sessions across conductor runs and T3/live chats.
            gate_label, gate_column = views.gate(h, root)
            runs, chats = self._collect_sessions()
            runs_by_issue = {r["id"]: r for r in runs if (r.get("factory") or fid) == fid}
            chats_by_issue: dict[str, list[dict]] = collections.defaultdict(list)
            for c in chats:
                if c.get("factory") == fid and isinstance(c.get("issue"), str):
                    chats_by_issue[c["issue"]].append(c)
            worktrees_by_repo: dict[str, dict[int, str]] = {}
            prs_by_repo: dict[str, dict[int, dict]] = {}
            enriched_items = []
            for item in filtered["items"]:
                if item.get("kind") != "issue":
                    enriched_items.append(item)
                    continue
                repo, num = item["repo"], item["number"]
                key = f"{repo}#{num}"
                if repo not in worktrees_by_repo:
                    worktrees_by_repo[repo] = self.repo_worktrees(root, repo)
                if repo not in prs_by_repo:
                    with self.cache_lock:
                        cached_open = self.cache.get(("open_items", repo))
                    open_pulls = cached_open[1][1] if cached_open and isinstance(cached_open[1], tuple) else []
                    prs_by_repo[repo] = {p["number"]: _pr_summary(repo, p) for p in open_pulls
                                         if isinstance(p, dict) and isinstance(p.get("number"), int)}
                pull_requests = [
                    prs_by_repo[repo].get(n) or {
                        "number": n, "url": f"https://github.com/{repo}/pull/{n}",
                        "state": "open", "draft": item.get("column") != "Review", "merged": False,
                    }
                    for n in (item.get("pulls") or [])
                ]
                run = runs_by_issue.get(key)
                ichats = chats_by_issue.get(key, [])
                run_entry = self._issue_session_entry("run", run) if run else None
                chat_entries = [self._issue_session_entry("chat", c) for c in ichats]
                sessions = ([run_entry] if run_entry else []) + chat_entries
                sessions.sort(key=session_priority_key)
                stage_key = resolve_issue_stage(
                    run=run_entry,
                    chats=chat_entries,
                    prs=pull_requests,
                    gate_label=gate_label,
                    column=item.get("column"),
                    gate_column=gate_column,
                    checkout_run=item.get("run"),
                )
                wt_path = worktrees_by_repo[repo].get(num)
                enriched_items.append({
                    **item,
                    "stage": stage_key,
                    "stage_label": STAGE_LABELS[stage_key],
                    "pull_requests": pull_requests,
                    "sessions": sessions,
                    "worktree": {"path": wt_path} if wt_path else None,
                })
            data = {**filtered, "items": enriched_items, "read_at": iso_utc(ts)}
        elif name == "improvement":
            sig = _stat_sig(root / h.IMPROVE_LOG)
            ts, gh_data = self.cached_entry(
                ("improvement_gh", fid, sig),
                refresh,
                lambda: {"proposals": views.proposals(h, root), "dreaming": views.dreaming(h, root)},
            )
            data = {
                **views.improvement(
                    h, root, proposals_data=gh_data["proposals"], dreaming_data=gh_data["dreaming"],
                    viewer=self._actor(),
                ),
                "read_at": iso_utc(ts),
            }
        elif name == "settings":
            wake_ts, wake_live = self.cached_entry(("wake_status", fid), refresh, lambda: views.wake_status(h, root))
            wf_ts, wf_live = self.cached_entry(("workflows_gh", fid), refresh, lambda: views.workflows_github(h, root))
            data = {
                **views.settings(
                    h, root, wake_live=wake_live, workflows_live=wf_live,
                    hq=getattr(self.a, "hq", None),
                    conductor=getattr(self.a, "conductor", None),
                    config=getattr(self.a, "config", None),
                ),
                "read_at": iso_utc(min(wake_ts, wf_ts)),
                "wake_read_at": iso_utc(wake_ts),
                "workflows_read_at": iso_utc(wf_ts),
            }
        else:
            data = getattr(views, name)(h, root)
        return h.redact_data({"factory": {"id": f["id"], "name": f["name"], "root": str(root)}, **data})

    def _drop_cache_prefix(self, prefix: tuple):
        with self.cache_lock:
            for key in [k for k in self.cache if isinstance(k, tuple) and k[:len(prefix)] == prefix]:
                self.cache.pop(key, None)
                self.built_from.pop(key, None)

    def _actor(self) -> str:
        with self.cache_lock:
            hit = self.cache.get("login")
        if hit and isinstance(hit[1], str) and hit[1]:
            return hit[1]
        return os.environ.get("USER") or os.environ.get("USERNAME") or ""

    def _factory_allowed_repos(self, root: Path) -> set[str]:
        allowed = {r.casefold() for r in self.h.connected_repos(root)}
        for extra in (views.factory_github_repo(self.h, root), views.brain_github_repo(self.h, root)):
            if extra:
                allowed.add(extra.casefold())
        return allowed

    def proposal_action(self, fid: str, body: dict) -> dict:
        """Act on an `improve-agent` proposal PR or issue in this factory's ledger without modifying improvements.jsonl."""
        f = self.known(fid)
        fid = f["id"]
        h, root = self.h, f["root"]
        action = str(body.get("action") or "").strip().lower()
        repo = str(body.get("repo") or "").strip()
        kind = str(body.get("kind") or "").strip().lower()
        pid = str(body.get("id") or "").strip()
        raw_num = body.get("number")
        number = raw_num if isinstance(raw_num, int) and not isinstance(raw_num, bool) and raw_num > 0 else None
        reason = str(body.get("reason") or "").strip()
        if raw_num is not None and number is None:
            raise BadRequest("number must be a positive integer")
        if action in ("reject", "close") and not reason:
            raise BadRequest("write a reason first")

        ledger = h.improvement_states(h.read_improvements(root))
        match = None
        match_num = None
        for r in ledger:
            parsed = views.parse_github_url(r.get("url", ""))
            if not parsed:
                continue
            url_repo, url_kind, url_num = parsed
            if url_repo.casefold() != r["repo"].casefold() or url_kind != r["kind"]:
                continue
            if pid:
                if r["id"] != pid:
                    continue
                if repo and repo.casefold() != r["repo"].casefold():
                    continue
                if number is not None and number != url_num:
                    continue
                if kind and kind != r["kind"]:
                    continue
                match, match_num = r, url_num
                break
            if repo and number is not None and repo.casefold() == r["repo"].casefold() and number == url_num \
                    and (not kind or kind == r["kind"]):
                match, match_num = r, url_num
                break
        if match is None or match_num is None:
            raise NotFound("no matching proposal in this factory")
        if match["repo"].casefold() not in self._factory_allowed_repos(root):
            raise NotFound(f"{match['repo']} is outside this factory")
        if match["kind"] == "pr":
            if action not in ("ready", "merge", "reject"):
                raise BadRequest("PR proposal action must be ready, merge, or reject")
        elif action != "close":
            raise BadRequest("issue proposal action must be close")

        try:
            if action == "ready":
                h.gh("pr", "ready", str(match_num), "--repo", match["repo"])
            elif action == "merge":
                h.gh("pr", "merge", str(match_num), "--repo", match["repo"], "--merge")
            elif action == "reject":
                h.gh("pr", "close", str(match_num), "--repo", match["repo"], "--comment", reason)
            else:
                h.gh("issue", "close", str(match_num), "--repo", match["repo"], "--comment", reason)
        except h.HqError as exc:
            raise h.HqError(views.redact_gh_error(h, str(exc))) from None

        if action in ("reject", "close"):
            rec = h.decision_record(
                match["repo"], f"#{match_num}", "proposal", action, reason, self._actor(),
                {"url": match["url"], "kind": match["kind"], "category": match["category"], "title": match["title"]},
                "hq web",
            )
            h.record_decisions(root, [rec])
        self._drop_cache_prefix(("improvement_gh", fid))
        return h.redact_data({"ok": True, "action": action, "repo": match["repo"], "number": match_num,
                              "kind": match["kind"]})

    def dreaming_action(self, fid: str, body: dict) -> dict:
        """Act on a `dream/*` pull request in this factory's configured hq-brain repo."""
        f = self.known(fid)
        fid = f["id"]
        h, root = self.h, f["root"]
        action = str(body.get("action") or "").strip().lower()
        repo = str(body.get("repo") or "").strip()
        raw_num = body.get("number")
        reason = str(body.get("reason") or "").strip()
        if action not in ("ready", "merge", "reject"):
            raise BadRequest("dreaming PR action must be ready, merge, or reject")
        if not isinstance(raw_num, int) or isinstance(raw_num, bool) or raw_num < 1:
            raise BadRequest("number must be a positive integer")
        if action == "reject" and not reason:
            raise BadRequest("write a reason first")
        brain_repo = views.brain_github_repo(h, root)
        if not brain_repo:
            raise NotFound("this factory has no configured brain repo")
        if repo and repo.casefold() != brain_repo.casefold():
            raise NotFound(f"{repo} is not this factory's brain repo")

        # Verify the PR belongs to brain_repo and is a dream/* PR before any write call.
        pr_info = None
        with self.cache_lock:
            for key, (_, val) in self.cache.items():
                if isinstance(key, tuple) and key[:2] == ("improvement_gh", fid) and isinstance(val, dict):
                    for item in (val.get("dreaming") or {}).get("items") or []:
                        if item.get("number") == raw_num and str(item.get("repo") or "").casefold() == brain_repo.casefold():
                            pr_info = item
                            break
        if pr_info is None:
            try:
                live = h.gh("api", f"repos/{brain_repo}/pulls/{raw_num}", parse_json=True)
            except h.HqError as exc:
                msg = views.redact_gh_error(h, str(exc))
                if "404" in msg or "Not Found" in msg or "no offline answer" in msg:
                    raise NotFound(f"no dream/* pull request #{raw_num} in {brain_repo}") from None
                raise h.HqError(msg) from None
            if not isinstance(live, dict):
                raise NotFound(f"no dream/* pull request #{raw_num} in {brain_repo}")
            branch = str((live.get("head") or {}).get("ref") or "")
            if not branch.startswith("dream/"):
                raise NotFound(f"{brain_repo}#{raw_num} is not a dream/* pull request")
            pr_info = {
                "branch": branch,
                "url": str(live.get("html_url") or f"https://github.com/{brain_repo}/pull/{raw_num}"),
                "title": str(live.get("title") or f"PR #{raw_num}"),
            }
        elif not str(pr_info.get("branch") or "").startswith("dream/"):
            raise NotFound(f"{brain_repo}#{raw_num} is not a dream/* pull request")

        try:
            if action == "ready":
                h.gh("pr", "ready", str(raw_num), "--repo", brain_repo)
            elif action == "merge":
                h.gh("pr", "merge", str(raw_num), "--repo", brain_repo, "--merge")
            else:
                h.gh("pr", "close", str(raw_num), "--repo", brain_repo, "--comment", reason)
        except h.HqError as exc:
            raise h.HqError(views.redact_gh_error(h, str(exc))) from None

        if action == "reject":
            rec = h.decision_record(
                brain_repo, f"#{raw_num}", "dreaming", "reject", reason, self._actor(),
                {"url": pr_info["url"], "kind": "pr", "branch": pr_info["branch"], "title": pr_info["title"]},
                "hq web",
            )
            h.record_decisions(root, [rec])
        self._drop_cache_prefix(("improvement_gh", fid))
        return h.redact_data({"ok": True, "action": action, "repo": brain_repo, "number": raw_num})

    def workflow_action(self, fid: str, body: dict) -> dict:
        """Enable, disable, or dispatch a workflow file inside this factory's .github/workflows/ folder."""
        f = self.known(fid)
        fid = f["id"]
        h, root = self.h, f["root"]
        action = str(body.get("action") or "").strip().lower()
        file = body.get("file")
        if action not in ("enable", "disable", "run"):
            raise BadRequest("workflow action must be enable, disable, or run")
        if not isinstance(file, str) or not file or "/" in file or "\\" in file or file in (".", ".."):
            raise BadRequest("workflow file must name a file inside .github/workflows/")
        wf_dir = (root / ".github" / "workflows").resolve()
        candidate = (wf_dir / file).resolve()
        if candidate.parent != wf_dir or not candidate.is_file() or candidate.suffix not in (".yml", ".yaml"):
            raise NotFound(f"no workflow file {file} in .github/workflows/")
        if action == "run":
            text = candidate.read_text(encoding="utf-8", errors="replace")
            try:
                parsed = h.yaml.safe_load(text)
            except h.yaml.YAMLError:
                parsed = None
            parsed = parsed if isinstance(parsed, dict) else {}
            trig = views.triggers(parsed.get("on", parsed.get(True)))
            if "workflow_dispatch" not in trig:
                raise BadRequest(f"{file} does not declare workflow_dispatch")
        repo = views.factory_github_repo(h, root)
        if not repo:
            raise BadRequest("this factory has no GitHub origin remote")
        try:
            h.gh("workflow", action, file, "--repo", repo)
        except h.HqError as exc:
            self._drop_cache_prefix(("workflows_gh", fid))
            err = h.HqError(views.redact_gh_error(h, str(exc)))
            err.extra = {"read_only": True}
            raise err from None
        self._drop_cache_prefix(("workflows_gh", fid))
        return h.redact_data({"ok": True, "action": action, "file": file, "repo": repo})

    def save_config(self, fid: str, edits, mode: str) -> dict:
        """Edit a factory's hq.yml or roster.yml through `hq check all` and git (config.py)."""
        f = self.known(fid)
        if not isinstance(edits, dict):
            raise self.h.HqError("edits must map hq.yml or roster.yml to the keys to change")
        result = config.save(self.h, f["root"], edits, mode, getattr(self.a, "hq", None))
        self.clear_cache()  # gate settings and connected repos may have changed
        if self.t3:
            self.t3.projects_refreshed = 0.0
        f["name"] = str(self.h.load_instance(f["root"]).get("name") or f["name"])  # the id stays, so links hold
        self.bump_state()
        return self.h.redact_data(result)

    # ---------------------------------------------------------------- live chats

    def enforce_chat_policy(self, root: Path, repo: str | None, *, backend: str, seat: dict | None) -> tuple[dict[str, str], str | None]:
        """Enforce effective data policy before creating a chat, sending a chat turn, or opening T3 Code."""
        _, route_env, local_endpoint = self.h.policy.enforce_chat(
            self.h, root, repo=repo,
            explicit_hq=getattr(self.a, "hq", None),
            explicit_config=getattr(self.a, "config", None),
            explicit_conductor=getattr(self.a, "conductor", None),
            backend=backend, seat=seat,
        )
        return route_env, local_endpoint

    def new_chat(self, fid: str | None, text: str, issue: str, permissions: str | None = None) -> chat.Chat:
        """A chat in the factory with its first message; one opened for an issue asks for its spec unless the human
        wrote something else. With T3 Code configured, launches synchronously so errors return HTTP 502 with no orphan."""
        h = self.h
        if self.t3_off:
            raise h.HqError(t3.OFF)  # a direct chat never starts in its place
        mode = chat.validate_permissions(h, permissions, "permissions") if permissions else self.default_permissions
        if issue.strip():
            factory, repo, number = self.locate(issue, fid or None)
            bound = (repo, number)
            text = text.strip() or f"jflow spec https://github.com/{repo}/issues/{number}"
        else:
            factory, bound = self.factory(fid), None
        if not text.strip():
            raise h.HqError("write a message first")
        seat = chat.spec_seat(h, factory["root"], bound[0] if bound else None)
        route_env, local_endpoint = self.enforce_chat_policy(
            factory["root"], bound[0] if bound else None,
            backend="t3" if self.t3 else "acp", seat=seat,
        )
        title = f"Spec {bound[0]}#{bound[1]}" if bound else " ".join(text.split())[:60]
        if bound:
            self.refuse_other_run(factory["root"], *bound)
        repos = h.connected_repos(factory["root"])
        args = (factory, repos, seat, bound, title, mode)
        if self.t3:
            tid = self.t3.launch(factory["root"], title, seat, t3.RUNTIME[mode])
            if bound:
                with contextlib.suppress(t3.T3Error):
                    self.t3.call("link_issue", {"threadId": tid, "url": f"https://github.com/{bound[0]}/issues/{bound[1]}"})
            pid = self.t3.projects.get(str(factory["root"].resolve()))
            self.t3.register_project(factory, repos, factory["root"], pid)
            c = t3.T3Chat(self.t3, *args, thread_id=tid, project_id=pid, loaded=True)
            c.on_change, c.console = self.bump_state, self
            if bound:
                c.issue_source = "linked"
            with self.lock:
                old = self.chats.get(c.id)
                self.chats[c.id] = c
            self.bump_state()
            if isinstance(old, t3.T3Chat) and old is not c:
                with old.cond:
                    old.stopped = True
                    old.cond.notify_all()
            self.t3.track(c)
            c.send(text.strip())
            return c
        c = chat.Chat(*args)
        c.route_env = route_env
        c.local_endpoint = local_endpoint
        c.on_change, c.console = self.bump_state, self
        with self.lock:
            self.chats[c.id] = c
        self.bump_state()
        c.send(text.strip())
        return c

    def chat_send(self, live: chat.Chat, text: str):
        """Re-evaluate effective data policy before sending another turn on an existing ACP or T3 chat."""
        repo = live.issue[0] if live.issue else None
        backend = "t3" if isinstance(live, t3.T3Chat) else "acp"
        try:
            seat = chat.spec_seat(self.h, live.factory["root"], repo)
            route_env, local_endpoint = self.enforce_chat_policy(
                live.factory["root"], repo, backend=backend, seat=seat,
            )
        except (self.h.HqError, self.h.policy.PolicyDenied):
            if backend == "acp":
                live.close_client()
            raise
        if backend == "acp" and (
            live.route_env != route_env or live.local_endpoint != local_endpoint or live.seat != seat
        ):
            live.close_client()
            live.seat = seat
            live.route_env = route_env
            live.local_endpoint = local_endpoint
        live.send(text)

    def chat_start_run(self, live: chat.Chat, card_id: str):
        """Re-evaluate both chat backend policy and target run policy before Start run sends a turn."""
        backend = "t3" if isinstance(live, t3.T3Chat) else "acp"

        def check_start(root: Path, repo: str, number: int):
            checkout = self.refuse_other_run(root, repo, number).checkout
            hq = self.enforce_launch(root, repo, number)
            self.h.vault.plan(self.h, root, hq, repo, getattr(self.a, "hq", None))
            try:
                seat = chat.spec_seat(self.h, live.factory["root"], repo)
                route_env, local_endpoint = self.enforce_chat_policy(
                    live.factory["root"], repo, backend=backend, seat=seat,
                )
            except (self.h.HqError, self.h.policy.PolicyDenied):
                if backend == "acp":
                    live.close_client()
                raise
            if backend == "acp" and (
                live.route_env != route_env or live.local_endpoint != local_endpoint or live.seat != seat
            ):
                live.close_client()
                live.seat = seat
                live.route_env = route_env
                live.local_endpoint = local_endpoint
            self.refuse_other_run(root, repo, number, checkout)  # after GitHub, and before its pins and log are read
            existing_wt = self.h.compat._existing_worktree(self.h, checkout, number) if checkout else None
            self.h.compat.active_run(self.h, existing_wt, number)  # the tools may be missing below, a changed pin may not
            pinned_cfg = self.h.policy.pinned_jflow_config_for_worktree(self.h, existing_wt, number)
            roster = self.h.load_roster(root) if self.h.present(root / "roster.yml") else None
            ev = self.h.policy.evaluate_launch(
                self.h, root, repo=repo, number=number, checkout=checkout, worktree=existing_wt,
                explicit_hq=getattr(self.a, "hq", None),
                explicit_conductor=getattr(self.a, "conductor", None),
                explicit_config=getattr(self.a, "config", None),
                explicit_jflow=getattr(self.a, "jflow", None),
                jflow_config_override=pinned_cfg,
                roster=roster,
                need_hq_checkout=True, apply_saved_ceiling=existing_wt is not None, require_tools=False,
            )
            self.h.policy.raise_if_denied(ev)
            if hq and hq["org"]["different_vendors"]:  # the turn hands the run no settings, so nothing holds it to the rule (#377)
                name = self._factory_meta(live.factory)[1]["name"]
                raise self.h.policy.PolicyDenied("policy", "this HQ requires a checker from another vendor, and a chat cannot "
                                                 "pass that check yet. Use the ordinary Start run button of "
                                                 f"{repo}#{number} in Queue, under the factory {name}")
            return checkout

        live.start_run(card_id, check_start, self.refuse_other_run)

    def chat(self, cid: str) -> chat.Chat:
        if self.t3_off and t3.thread_id_from_chat(cid):
            raise NotFound(t3.OFF)
        with self.lock:
            existing = self.chats.get(cid)
        if existing is not None and self.serving.serves(existing.factory):
            return existing
        if self.t3 is not None and existing is None:
            tid = t3.thread_id_from_chat(cid)
            if tid:
                found = self.t3.open_thread(self, tid)
                if found is not None:
                    return found
            raise NotFound(f"no chat {cid}")
        raise NotFound(f"no chat {cid}; chats live until hq web stops")

    def bridge(self) -> t3.Bridge:
        if self.t3_off:
            raise self.h.HqError(t3.OFF)
        if self.t3 is None:
            raise self.h.HqError("T3 Code is not configured: set --t3-url, $HQ_T3_URL or t3.url in factories.yml")
        return self.t3

    def t3_login(self) -> dict:
        return {"authorize_url": self.bridge().login(self.url + "api/t3/callback")}

    def t3_logout(self) -> dict:
        out = dict(self.bridge().logout(), chat_backend=self.backend())
        self.bump_state()
        return out

    def open_in_t3(self, target: str, fid: str | None) -> dict:
        """The issue run's T3 Code thread, bound to its jflow/N worktree or the repo root, with no turn; reused
        before and after an hq web restart via t3_thread_list."""
        self.bridge()
        factory, repo, number = self.locate(target, fid)
        key = f"{repo}#{number}"
        with self.lock:
            existing = self.threads.get(key)
        root = (existing.factory if existing and existing.factory and existing.has_run() else factory)["root"]
        folder = self.refuse_other_run(root, repo, number).checkout or self.h.find_checkout(root, repo)  # which says to clone it
        worktree = self.worktree(root, repo, number)
        seat = chat.spec_seat(self.h, root, repo)
        self.enforce_chat_policy(root, repo, backend="t3", seat=seat)
        return self.t3.open_issue(key, folder, seat, worktree,
                                  f"https://github.com/{repo}/issues/{number}",
                                  find=not self.serving.is_shared(repo))

    def issues(self) -> dict:
        def read(force: bool, stale_deps: dict[str, int] | None = None) -> _Stamped:
            times: list[float] = []
            deps: dict[str, int] = {}
            gate_label, gate_column = self.h.gate_settings(self.a)
            repos = self.repos()
            if len(repos) <= 1:
                found = [self.repo_issues(repo, gate_label, gate_column, force=force, times=times, deps=deps,
                                          stale_deps=stale_deps) for repo in repos]
            else:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(repos))) as pool:
                    found = list(pool.map(lambda r: self.repo_issues(r, gate_label, gate_column, force=force,
                                                                     times=times, deps=deps, stale_deps=stale_deps),
                                          repos))
            return _Stamped(min(times) if times else time.time(),
                            self.h.redact_data({"items": [i for items, _ in found for i in items],
                                                "errors": [e for _, e in found if e]}), deps)

        ts, data = self.cached_entry(("issues", self.factory(None)["id"]), False,
                                     lambda sd=None: read(False, sd), lambda: read(True))
        return {**data, "read_at": iso_utc(ts)}

    def repo_issues(self, repo: str, gate_label: str, gate_column: str, force: bool = False,
                    times: list[float] | None = None, deps: dict[str, int] | None = None,
                    stale_deps: dict[str, int] | None = None) -> tuple[list[dict], str | None]:
        """A repo's open issues from `hq feed`, or why they could not be read."""
        try:
            items = self.h.feed_repo(self.root, repo, gate_label, gate_column,
                                     open_fn=lambda r: self.open_items(r, refresh=force, times=times, deps=deps,
                                                                       stale_deps=stale_deps),
                                     with_runs=False)[0]
        except Exception as e:  # noqa: BLE001 - one repo's GitHub or checkout failure leaves the others listed
            return [], self.h.redact(f"{repo}: {getattr(e, 'stderr', '') or e}".strip())
        return [{k: i.get(k) for k in ("repo", "kind", "number", "title", "url", "column")}
                for i in items if i["kind"] == "issue"], None

    def run(self, target: str, answer: str | None = None, reason: str = "", fid: str | None = None) -> Timeline:
        h = self.h
        factory, repo, number = self.locate(target, fid)
        if answer is not None:
            if not answer.strip():
                raise h.HqError("the answer is blank")
            if answer.strip().lower() not in h.YES_ANSWERS and not reason.strip():
                raise h.HqError(f"'{answer.strip()}' needs a reason: any answer but yes is recorded with why")
        t = self.sync_issue(factory, repo, number)
        with t.cond:
            # The thread stays held from here until conductor runs, so two requests in two factories can neither
            # both bind it nor both set up its worktree: the second gets Busy, HTTP 409 (#170).
            busy = t.proc is not None or t.starting or t.ext_holder is not None
            if t.factory is not factory:
                # One issue has one jflow/N worktree, so it runs in one factory; a thread with no history may move.
                if t.events or busy:
                    raise Busy(f"{t.id} runs in the {t.factory['name']} factory, not {factory['name']}")
                t.factory = factory
                t.details_for = lambda: cards.details(repo, number, self.worktree(factory["root"], repo, number))
                self.bump_state()
            self.refuse_other_run(factory["root"], repo, number)  # a hidden run stops for that, whatever its state
            if busy:
                raise Busy(f"{t.id} is already running", extra={"id": t.id})
            if answer is not None and t.status != "waiting":
                raise Busy(f"{t.id} is not stopped for an answer")
            t.starting = True
        try:
            if self.issue_holder(t.factory["root"], repo, number) is not None:
                raise Busy(f"{t.id} is already running", extra={"id": t.id})
            self.launch(t, t.factory["root"], repo, number, answer, reason)
        except self.h.worktrees.LaunchHeld as e:
            raise Busy(str(e), extra={"id": t.id}) from None
        finally:
            with t.cond:
                t.starting = False
        return t

    def cancel(self, target: str, fid: str | None = None) -> Timeline:
        """Stop a running conductor: hq web's own child, or an external holder's PID alone (never its group)."""
        factory, repo, number = self.locate(target, fid)
        t = self.sync_issue(factory, repo, number)
        run = self.refuse_other_run(factory["root"], repo, number)
        if t.proc is not None:
            t.cancel()
            return t
        holder = self.issue_holder(t.factory["root"], repo, number)
        if holder is None:
            raise Busy(f"{t.id} is not running")
        pid = holder.get("pid")
        if not isinstance(pid, int) or pid <= 0 or pid == os.getpid():
            raise Busy(f"{t.id} has no live conductor pid in its lock")
        if [holder_key(x) for x in (read_lock(d / "conductor.lock") for d in run.folders) if x] != [holder_key(holder)]:
            raise Busy(f"the conductor of {t.id} changed meanwhile, so nothing was stopped; try again")
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            raise Busy(f"{t.id} is not running") from None
        except PermissionError as e:
            raise self.h.HqError(f"cannot signal {t.id} (pid {pid}): {e}") from None
        return t

    def enforce_launch(self, root: Path, repo: str, number: int) -> dict | None:
        """Check the factory and current issue before a Queue launch or a chat's Start run turn."""
        h = self.h
        hq = h.org.enforce(h, root, getattr(self.a, "hq", None))
        h.org.enforce_labels(h, hq, repo, number)
        return hq

    def launch(self, t: Timeline, root: Path, repo: str, number: int, answer: str | None, reason: str):
        h = self.h
        checkout = h.find_checkout(root, repo)
        hq, explicit = self.enforce_launch(root, repo, number), getattr(self.a, "hq", None)
        planned = h.vault.plan(h, root, hq, repo, explicit)
        roster = h.load_valid_roster(root)
        with h.worktrees.hold_conduct_lock(h, repo, number) as lock_fd, h.hosts.undoing(f"start {t.id}") as undo:
            run = self.refuse_other_run(root, repo, number, checkout)  # again after GitHub and the lock
            t.places.add(h.identity.layout(checkout)[-1])
            launch = h.compat.prepare_launch(
                h, root, repo, number, checkout, undo,
                explicit_conductor=self.a.conductor, explicit_jflow=self.a.jflow, explicit_config=self.a.config,
                explicit_hq=getattr(self.a, "hq", None),
                roster=roster, hq=hq, answer=answer,
            )
            worktree = launch["worktree"]
            conductor, jflow_script = launch["conductor"], launch["jflow"]
            extra, env = launch["extra"], dict(launch["env"])
            for warn in launch.get("policy_warnings") or []:
                print(f"hq web: warning: {warn}", file=sys.stderr, flush=True)
            args = [sys.executable, str(conductor), f"https://github.com/{repo}/issues/{number}", "--repo", str(worktree),
                    "--events", "json"]
            if self.a.config:
                args += ["--config", self.a.config]
            args += ["--jflow", str(jflow_script)]
            if launch.get("policy_file"):
                args += ["--policy", launch["policy_file"]]
            if answer is not None:
                args += ["--answer", answer.strip()]
            args += extra

            clog = h.conductor_log(worktree, number)

            def done(new, code):
                try:
                    h.compat.mark_exit(clog.parent, code)
                    if answer is not None:
                        h.log_answer(root, repo, number, answer.strip(), reason.strip(), new, code, "hq web")
                finally:
                    h.vault.end_run(h, env)
            # The run's vault names, as hq conduct records them; conductor gets only the record's id (#284).
            granted = h.vault.grant(h, root, repo, worktree, planned, explicit)
            env = {**env, **h.vault.start_run(h, worktree, granted, undo)}
            t.launch(lambda **popen: h.compat.spawn(h, undo, granted["checkouts"], lock_fd, (root, repo, clog.parent, granted["hq"], explicit, run), args,
                                                    look=lambda: self.must_connect(root, repo), **popen),
                     lambda: h.read_jsonl(clog) if clog.is_file() else [], done, answer and answer.strip(), env, lock_fd,
                     log_path=clog)

    def stop_all(self):
        self.stopping.set()
        with self.lock:
            threads = list(self.threads.values())
            procs = [t.proc for t in threads if t.proc is not None]
            chats = list(self.chats.values())
        for t in threads:
            t._close_ext_fd()
        for proc in procs:
            proc.send_signal(signal.SIGTERM)
        if self.t3:
            self.t3.stop()
        for c in chats:
            c.stop()
        for proc in procs:
            reap(proc)


class Handler(BaseHTTPRequestHandler):
    server_version = "hq-web"

    def log_message(self, format, *args):  # the terminal shows the URL and errors, not each request
        pass

    def reply(self, code: int, body, kind: str = "application/json", *, etag: str | None = None):
        data = body if isinstance(body, (bytes, bytearray)) else (
            json.dumps(body).encode() if kind == "application/json" else body)
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if etag is not None:
            self.send_header("ETag", etag)
        self.end_headers()
        self.wfile.write(data)

    def local(self) -> bool:
        """The Host is this server or an explicitly allowed proxy host, so a DNS-rebound name cannot reach it;
        a cross-site Origin is refused too."""
        port = self.server.server_address[1]
        ok = {f"127.0.0.1:{port}", f"localhost:{port}", *getattr(self.server, "allowed_hosts", ())}
        host = (self.headers.get("Host") or "").lower()
        origin = self.headers.get("Origin")
        return host in ok and (origin is None or urlsplit(origin).netloc.lower() in ok)

    def stopped(self, force: bool = False) -> bool:
        """Answer 503 while serving.check finds a fault, before a route reads or does anything. The body holds the fault's
        fixed words only; the terminal has the rest."""
        c = self.server.console
        c.recheck(force)
        fault = c.serving.fault
        if fault:
            self.reply(503, {"error": fault.reason, "code": serving.STOPPED})
        return fault is not None

    def unreadable(self, e: OSError):
        """A settings file broke after the check passed: the same answer when the check now finds it too."""
        if not self.stopped(force=True):
            self.server.console.serving.say(self.server.console.h.denied(e))
            self.reply(500, {"error": "a settings file cannot be read; the terminal that runs hq web says which"})

    def do_GET(self):
        if not self.local():
            return self.reply(403, {"error": "hq web answers only http://127.0.0.1 and http://localhost"})
        path = urlsplit(self.path).path
        c = self.server.console
        try:
            if path.startswith("/api/") and self.stopped():
                return
            if path == "/api/state":
                etag, raw, _ = c.state_snapshot()
                if etag_matches(self.headers.get("If-None-Match"), etag):
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                return self.reply(200, raw, "application/json", etag=etag)
            query = parse_qs(urlsplit(self.path).query)
            fid = (query.get("factory") or [""])[0] or None
            if path == "/api/activity":
                try:
                    offset = int((query.get("offset") or ["0"])[0])
                    limit = int((query.get("limit") or [str(ACTIVITY_LIMIT)])[0])
                except ValueError:
                    raise BadRequest("offset and limit must be integers") from None
                return self.reply(200, c.activity(
                    q=(query.get("q") or [""])[0],
                    factory=(query.get("factory") or [""])[0],
                    stage=(query.get("stage") or [""])[0],
                    status=(query.get("status") or [""])[0],
                    offset=offset,
                    limit=limit,
                    refresh=query.get("refresh") == ["1"],
                ))
            if path == "/api/issues":
                return self.reply(200, c.issues())
            refresh = query.get("refresh") == ["1"]
            if path == "/api/inbox":
                return self.reply(200, c.inbox(query.get("everyone") == ["1"], refresh))
            if path == "/api/settings":
                return self.reply(200, c.settings())
            if path == "/api/t3/callback":
                return self.t3_callback(c, query)
            m = REVIEW_STATE_PATH.match(path)
            if m:
                return self.reply(200, c.review_state(
                    m[1],
                    target=(query.get("target") or [""])[0] or None,
                    repo=(query.get("repo") or [""])[0] or None,
                    pr=(query.get("pr") or [""])[0] or None,
                    issue=(query.get("issue") or [""])[0] or None,
                    board=(query.get("board") or [""])[0] or None,
                    refresh=refresh,
                ))
            m = VIEW_PATH.match(path)
            if m:
                return self.reply(200, c.view(m[1], m[2], query.get("backlog") == ["1"], refresh))
            m = THREAD_ITEM_PATH.match(path)
            if m:
                key = f"{m[1]}#{m[2]}"
                summary = c.sync_issue(*c.locate(key, fid)).summary()
                linked = [s for s in c.issue_linked_sessions(key) if s["id"] != key]
                return self.reply(200, c.h.redact_data({**summary, "linked_sessions": linked}))
            m = THREAD_PATH.match(path)
            if m and m[3] == "events":
                return self.stream(c.sync_issue(*c.locate(f"{m[1]}#{m[2]}", fid)))
            m = CHAT_ITEM_PATH.match(path)
            if m:
                summary = c.chat(m[1]).summary()
                issue = summary.get("issue")
                linked = [s for s in c.issue_linked_sessions(issue) if s["id"] != summary["id"]] if issue else []
                live_run = c.chat_live_run(summary)
                return self.reply(200, c.h.redact_data({**summary, "linked_sessions": linked, "conductor_run": live_run}))
            m = CHAT_PATH.match(path)
            if m and m[2] == "events":
                return self.stream(c.chat(m[1]))
        except c.h.Unreadable as e:
            return self.unreadable(e)
        except BadRequest as e:
            return self.reply(400, {"error": c.h.redact(str(e))})
        except (c.h.HqError, NotFound) as e:
            return None if self.stopped() else self.reply(404, {"error": c.h.redact(str(e))})
        except t3.T3Error as e:
            return self.reply(502, {"error": c.h.redact(str(e))})
        if path.startswith("/api/"):
            return self.reply(404, {"error": f"no such endpoint {path}"})
        self.static(path)

    def do_POST(self):
        c = self.server.console
        if not self.local():
            return self.reply(403, {"error": "hq web answers only http://127.0.0.1 and http://localhost"})
        # A cross-site form cannot send JSON without a CORS preflight, which this server never answers.
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, {"error": "send application/json"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.reply(400, {"error": "the body is not a JSON object"})
        path = urlsplit(self.path).path
        m = THREAD_PATH.match(path)
        chat_m = CHAT_PATH.match(path)
        named = str(body.get("factory") or "") or (parse_qs(urlsplit(self.path).query).get("factory") or [""])[0] or None
        try:
            if self.stopped(force=True):
                return
            m_config = CONFIG_PATH.match(path)
            if m_config:
                return self.reply(200, c.save_config(m_config[1], body.get("edits"), str(body.get("mode") or "commit")))
            m_action = FACTORY_ACTION_PATH.match(path)
            if m_action:
                fid, kind = m_action[1], m_action[2]
                if kind == "proposals":
                    return self.reply(200, c.proposal_action(fid, body))
                if kind == "dreaming":
                    return self.reply(200, c.dreaming_action(fid, body))
                return self.reply(200, c.workflow_action(fid, body))
            if path == "/api/settings/permissions":
                return self.reply(200, c.set_default_permissions(str(body.get("mode") or "")))
            if path == "/api/t3/login":
                return self.reply(200, c.t3_login())
            if path == "/api/t3/logout":
                return self.reply(200, c.t3_logout())
            if path == "/api/threads":
                return self.reply(202, c.run(str(body.get("target") or ""), fid=named).summary())
            if path == "/api/chats":
                return self.reply(201, c.new_chat(named, str(body.get("text") or ""),
                                                  str(body.get("issue") or ""),
                                                  str(body.get("permissions") or "") or None).summary())
            if chat_m and chat_m[2] != "events":
                live = c.chat(chat_m[1])
                if chat_m[2] == "messages":
                    if not str(body.get("text") or "").strip():
                        raise c.h.HqError("write a message first")
                    c.chat_send(live, str(body["text"]).strip())
                elif chat_m[2] == "cancel":
                    live.cancel()
                elif chat_m[2] == "close":
                    live.close()
                elif chat_m[2] == "start":
                    c.chat_start_run(live, str(body.get("card") or ""))
                elif chat_m[2] == "permissions":
                    live.set_permissions(chat.validate_permissions(c.h, str(body.get("mode") or ""), "mode"))
                else:
                    live.pick(str(body.get("card") or ""), str(body.get("option") or ""))
                return self.reply(202, live.summary())
            if m and m[3] == "answer":
                t = c.run(f"{m[1]}#{m[2]}", str(body.get("answer") or ""), str(body.get("reason") or ""),
                          fid=named)
                return self.reply(202, t.summary())
            if m and m[3] == "t3":
                return self.reply(200, c.open_in_t3(f"{m[1]}#{m[2]}", named))
            if m and m[3] == "cancel":
                return self.reply(202, c.cancel(f"{m[1]}#{m[2]}", named).summary())
        except c.h.Unreadable as e:
            return self.unreadable(e)
        except config.Invalid as e:
            errors = [c.h.redact(x) for x in e.errors]
            return self.reply(400, {"error": "hq check all fails on this change, so nothing was written",
                                    "errors": errors})
        except (Busy, config.Conflict) as e:
            extra = getattr(e, "extra", None) or {}
            return self.reply(409, {"error": c.h.redact(str(e)), **extra})
        except NotFound as e:
            return self.reply(404, {"error": c.h.redact(str(e))})
        except c.h.policy.PolicyDenied as e:
            return self.reply(403, {"error": c.h.compat.redact_text(c.h, str(e)), "capability": e.capability})
        except c.h.org.NotOurs as e:  # the page learns nothing about the owner; the terminal does
            if self.stopped(force=True):
                return None
            c.serving.say(str(e))
            return self.reply(409, {"error": "this issue's run belongs to another factory, cannot be read, or has moved, so hq web left it as it is"})
        except (BadRequest, c.h.HqError) as e:
            extra = getattr(e, "extra", None) or {}
            return self.reply(400, {"error": c.h.compat.redact_text(c.h, str(e)), **extra})
        except t3.T3Error as e:
            return self.reply(502, {"error": c.h.redact(str(e))})
        self.reply(404, {"error": f"no such endpoint {path}"})

    def t3_callback(self, c: Console, query: dict):
        """The browser's return from T3 Code's sign-in: a short page to close, never a token."""
        try:
            c.bridge().callback(query)
            c.bump_state()
            code, text = 200, "hq web is signed in to T3 Code. Close this tab and go back to Settings."
        except (c.h.HqError, t3.T3Error) as e:
            code, text = 400, f"hq web did not sign in: {c.h.redact(str(e))}"
        self.reply(code, f"<!doctype html><title>hq web: T3 Code sign-in</title><p>{html.escape(text)}</p>".encode(),
                   "text/html; charset=utf-8")

    def stream(self, t: Timeline | chat.Chat):
        """Server-sent events: every AG-UI event of the thread or chat so far, then each new one as it comes. A chat
        counts its watching pages, and a page that closes stops counting within GONE seconds (#192)."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if isinstance(t, Timeline):
            t.enrich()
            t.viewer(1)
        else:
            if isinstance(t, t3.T3Chat):
                t.hydrate()
            t.viewer(1)
        sent, last = 0, time.monotonic()
        redact_data = self.server.console.h.redact_data
        try:
            while True:
                with t.cond:
                    if sent >= len(t.events):
                        t.cond.wait(GONE)
                    batch = t.events[sent:]
                sent += len(batch)
                self.server.console.recheck()
                if not self.server.console.shows(t):
                    return
                if batch or time.monotonic() - last >= KEEP_ALIVE:
                    self.wfile.write("".join(f"data: {json.dumps(redact_data(e))}\n\n" for e in batch).encode() if batch
                                     else b": keep-alive\n\n")
                    self.wfile.flush()
                    last = time.monotonic()
                elif self.gone():
                    return
        except (BrokenPipeError, ConnectionResetError):
            return
        finally:
            t.viewer(-1)

    def gone(self) -> bool:
        """The page closed its end: the socket reads as ended. A page sends nothing on an SSE stream."""
        try:
            readable = select.select([self.connection], [], [], 0)[0]
            return bool(readable) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def static(self, path: str):
        if not (DIST / "index.html").is_file():
            return self.reply(503, b"hq web: this hq has no built page (cli/hq_web/dist); build it with npm run "
                                   b"build in web/\n", "text/plain; charset=utf-8")
        file = (DIST / path.lstrip("/")).resolve()
        if DIST not in file.parents or not file.is_file():
            file = DIST / "index.html"  # the page routes in the browser
        kind = TYPES.get(file.suffix) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        self.reply(200, file.read_bytes(), kind + ("; charset=utf-8" if kind.startswith("text/") or
                                                   kind.endswith("javascript") else ""))


def interrupt(signum, frame):
    raise KeyboardInterrupt


def serve(h, a):
    """`hq web`: serve the console on 127.0.0.1 until Ctrl-C, SIGTERM or SIGHUP, then SIGTERM any conductor still
    running and stop every chat's ACP server, so nothing goes on unwatched."""
    root = h.resolved(h.find_root(a.root))
    allowed = parse_allowed_hosts(getattr(a, "allow_host", None) or [], h)
    perms = chat.default_permissions(h, getattr(a, "chat_permissions", None))
    found = t3.settings(h, getattr(a, "t3_url", None), chat.read_factories_config(h))  # before serving: no inline token
    skipped: list[dict] = []
    console = Console(h, a, chat.discover(h, root, getattr(a, "factory", None) or [], skipped, getattr(a, "hq", None)),
                      perms, found)
    if console.serving.fault:
        raise h.HqError(f"hq web cannot start: {console.serving.fault}")
    console.load_threads(initial=True, wait=True)
    console.start_poller()
    server = ThreadingHTTPServer((HOST, a.port), Handler)
    server.daemon_threads = True
    server.console = console
    server.allowed_hosts = allowed
    url = f"http://{HOST}:{server.server_address[1]}/"
    console.skipped, console.url, console.allowed_hosts = skipped, url, allowed
    print(f"hq web: serving {url} (Ctrl-C stops it)", flush=True)
    if console.t3_off:
        print(f"hq web: {t3.OFF}", flush=True)
    if console.t3:
        auth = console.t3.creds.status()
        print(f"hq web: live chats run in T3 Code at {console.t3.summary()['endpoint']}" +
              ("" if auth["signed_in"] else "; not signed in yet: Sign in under Settings or run `hq t3 login`"),
              flush=True)
    if not a.no_open:
        webbrowser.open(url)
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupt)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        console.stop_all()
