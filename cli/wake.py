"""`hq wake`: unattended factory wakes, lease management, follow-ups, and heartbeat health."""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

try:
    import fcntl
except ImportError:  # non-POSIX fallback
    fcntl = None

if TYPE_CHECKING:
    from types import ModuleType

WAKE_DEFAULTS: dict[str, object] = {
    "enabled": False,
    "lease_minutes": 30,
    "max_active": 1,
    "max_reclaims": 3,
    "missed_after_minutes": 60,
    "max_consecutive_failures": 5,
}
HEARTBEAT_TITLE = "hq-wake-heartbeat"
STATE_REL = Path(".hq") / "wake-state.json"
WAKE_LOCK_REL = Path(".hq") / "wake.lock"
READY_LABELS = frozenset(("ready-for-agent",))
PR_TARGET_LABELS = frozenset(("ready-for-agent", "status:todo"))
ACTIVE_LABELS = frozenset(("in-progress", "status:doing"))
INSPECT_LABELS = frozenset((
    "ready-for-agent",
    "status:todo",
    "todo",
    "next",
    "status:next",
    "status:blocked",
    "gate:fail",
    "gate:pass",
    "stage:idea",
))
NON_INTENT_LABELS = frozenset(("status:todo", "todo", "next", "status:next", "gate:pass"))
DURATION_RE = re.compile(r"^\+(\d+)([smhd])$", re.IGNORECASE)
SPEC_MARK_RE = re.compile(r"^<!-- jflow:spec v1(?: [a-z]+=[\w.#-]+)* -->\n")
RECORD_MARK_RE = re.compile(r"^<!-- jflow:record v1(?: [a-z]+=[\w.#-]+)* -->\n")
JSON_FENCE_RE = re.compile(r"```json\n(.*?)\n```", re.S)
FENCED_CODE_RE = re.compile(r"```.*?```|~~~.*?~~~", re.S)
AFTER_LINE_RE = re.compile(r"(?im)^[\s#>*-]*\**After\**\s*:\**\s*(.+?)\s*$")
PR_ISSUE_REF_RE = re.compile(
    r"\b(?P<kw>close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs?)\s*:?\s*<?"
    r"(?:"
    r"https?://github\.com/(?P<url_repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/(?P<url_num>\d+)(?:/|\b)"
    r"|\[[^\]]+\]\(https?://github\.com/(?P<md_repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/(?P<md_num>\d+)(?:[/?#][^)]*)?\)"
    r"|(?P<qual_repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(?P<qual_num>\d+)\b"
    r"|#(?P<local_num>\d+)\b"
    r")",
    re.I,
)
ISSUE_URL_REF_RE = re.compile(
    r"^https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/(\d+)(?:[/?#].*)?$",
    re.I,
)
FULL_REPO_REF_RE = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)$")
SHORT_REPO_REF_RE = re.compile(r"^([A-Za-z0-9_.-]+)#(\d+)$")
LOCAL_ISSUE_REF_RE = re.compile(r"^#(\d+)$")
SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
PLACEHOLDER_CELL_RE = re.compile(r"^(?:[-—.]+|<[^>]+>|tbd|todo)$", re.I)


# ---------------------------------------------------------------- config


def load_wake_config(h: ModuleType, root: Path) -> dict[str, object]:
    """Effective wake config from hq.yml merged with engine defaults."""
    if h.present(root / "hq.yml"):
        errors = h.check_instance(root)
        if errors:
            raise h.HqError("\n".join(errors))
    data = h.load_instance(root)
    raw = data.get("wake")
    cfg = dict(WAKE_DEFAULTS)
    if isinstance(raw, dict):
        cfg.update(raw)
    return cfg


def iso_utc(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat()


def parse_now(h: ModuleType, raw: str | None) -> dt.datetime:
    if not raw:
        return h.utc_now()
    try:
        return h.parse_time(raw)
    except ValueError as e:
        raise h.HqError(f"invalid --now timestamp {raw!r}: {e}") from None


def parse_due_time(h: ModuleType, raw: str, now: dt.datetime) -> dt.datetime:
    text = (raw or "").strip()
    m = DURATION_RE.match(text)
    if m:
        amount, unit = int(m.group(1)), m.group(2).lower()
        mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
        return now + dt.timedelta(seconds=amount * mult)
    try:
        return h.parse_time(text)
    except ValueError as e:
        raise h.HqError(f"invalid --at timestamp {raw!r}: use ISO 8601 or +<N>m/+<N>h/+<N>d ({e})") from None


# ---------------------------------------------------------------- marker comments

def format_marker_comment(kind: str, payload: dict, summary: str) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(", ", ": ")).replace("-->", "--\\u003e")
    return f"<!-- hq:{kind} v1 {raw} -->\n{summary}"


def format_lease_comment(data: dict) -> str:
    summary = (
        f"hq wake lease: state: {data.get('state', 'unknown')}, "
        f"reclaims: {data.get('reclaims', 0)}, "
        f"expires: {data.get('expires_at') or 'none'}"
    )
    return format_marker_comment("lease", data, summary)


def format_followup_comment(data: dict) -> str:
    parts = [
        f"state: {data.get('state', 'unknown')}",
        f"due: {data.get('due_at') or 'none'}",
    ]
    if data.get("reason"):
        parts.append(f"reason: {data['reason']}")
    return format_marker_comment("followup", data, "hq wake followup: " + ", ".join(parts))


def format_heartbeat_comment(data: dict) -> str:
    summary = (
        f"hq wake heartbeat: status: {data.get('status', 'unknown')}, "
        f"failures: {data.get('consecutive_failures', 0)}, "
        f"last_wake: {data.get('last_wake_at') or 'none'}"
    )
    return format_marker_comment("heartbeat", data, summary)


def _coerce_scalar(val: str) -> object:
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low == "null":
        return None
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    return val


def parse_marker_comment(body: str, kind: str) -> dict | None:
    """Parse an `<!-- hq:<kind> ... -->` comment into a dict, or None when absent/invalid."""
    text = (body or "").replace("\r\n", "\n")
    m = re.search(rf"<!--\s*hq:{re.escape(kind)}\b(.*?)-->", text, re.DOTALL)
    if not m:
        return None
    inside = m.group(1).strip()
    brace = inside.find("{")
    if brace >= 0:
        try:
            parsed = json.loads(inside[brace:])
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    tail = text[m.end():].lstrip()
    block = re.match(r"```json\n(.*?)\n```", tail, re.DOTALL)
    if block:
        try:
            parsed = json.loads(block.group(1))
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    # Fallback: key=value attributes inside the HTML comment.
    tokens = re.findall(r"([A-Za-z_][\w-]*)=([^\s]+)", inside)
    if tokens:
        return {k: _coerce_scalar(v) for k, v in tokens}
    return None


# ---------------------------------------------------------------- GitHub helpers & trust

class TrustCache:
    """Trusts comments written by the authenticated `gh` user or users with repo write/maintain/admin access."""

    def __init__(self, h: ModuleType):
        self.h = h
        self._user_checked = False
        self._user: str | None = None
        self._cache: dict[tuple[str, str], bool] = {}

    def current_user(self) -> str | None:
        if not self._user_checked:
            self._user_checked = True
            try:
                data = self.h.gh("api", "user", parse_json=True)
                self._user = data.get("login") if isinstance(data, dict) else None
            except self.h.HqError:
                self._user = None
        return self._user

    def is_trusted(self, nwo: str, login: str) -> bool:
        if not login:
            return False
        me = self.current_user()
        if me and login.casefold() == me.casefold():
            return True
        key = (nwo.casefold(), login.casefold())
        if key not in self._cache:
            try:
                perm = self.h.gh("api", f"repos/{nwo}/collaborators/{login}/permission", parse_json=True)
                self._cache[key] = isinstance(perm, dict) and perm.get("permission") in ("admin", "maintain", "write")
            except self.h.HqError as e:
                if "404" in str(e):
                    self._cache[key] = False
                else:
                    raise
        return self._cache[key]


def comment_issue_number(comment: dict) -> int | None:
    url = comment.get("issue_url") or ""
    tail = url.rsplit("/", 1)[-1]
    return int(tail) if tail.isdigit() else None


def latest_trusted_marker(comments: list[dict], nwo: str, kind: str, trust: TrustCache) -> tuple[dict, dict] | None:
    """Return (comment_dict, parsed_payload) for the newest trusted marker comment of `kind`."""
    ordered = sorted(comments, key=lambda c: (str(c.get("created_at") or ""), int(c.get("id") or 0)))
    found: tuple[dict, dict] | None = None
    for c in ordered:
        parsed = parse_marker_comment(c.get("body") or "", kind)
        if parsed is None:
            continue
        login = (c.get("user") or {}).get("login") or ""
        if not trust.is_trusted(nwo, login):
            continue
        found = (c, parsed)
    return found


def upsert_comment(h: ModuleType, nwo: str, number: int, comment_id: int | None, body: str) -> int:
    if comment_id is not None:
        resp = h.gh("api", "-X", "PATCH", f"repos/{nwo}/issues/comments/{comment_id}", "-f", f"body={body}",
                    parse_json=True)
        return int((resp or {}).get("id") or comment_id)
    resp = h.gh("api", f"repos/{nwo}/issues/{number}/comments", "-f", f"body={body}", parse_json=True)
    return int((resp or {}).get("id") or 0)


def add_label(h: ModuleType, nwo: str, number: int, label: str) -> None:
    h.gh("api", f"repos/{nwo}/issues/{number}/labels", "-f", f"labels[]={label}")


def remove_label(h: ModuleType, nwo: str, number: int, label: str) -> None:
    try:
        h.gh("api", "-X", "DELETE", f"repos/{nwo}/issues/{number}/labels/{quote(label, safe='')}")
    except h.HqError as e:
        if "404" not in str(e):
            raise


def is_fork_pr(nwo: str, pr: dict) -> bool:
    head = pr.get("head") or {}
    if "repo" not in head:
        return False
    head_repo = head.get("repo")
    if not isinstance(head_repo, dict):
        return True
    full = (head_repo.get("full_name") or "").strip()
    return bool(full) and full.casefold() != nwo.casefold()


def _pr_linked_issue_numbers(nwo: str, pr: dict, *, closing_only: bool = False) -> list[int]:
    """Issue numbers in `nwo` linked by `pr` via `#N`, `owner/repo#N`, GitHub issue URL, or branch `jflow/N`."""
    seen: list[int] = []
    for m in PR_ISSUE_REF_RE.finditer(pr.get("body") or ""):
        if closing_only and m.group("kw").lower().startswith("ref"):
            continue
        ref_repo = m.group("url_repo") or m.group("md_repo") or m.group("qual_repo")
        num_str = m.group("url_num") or m.group("md_num") or m.group("qual_num") or m.group("local_num")
        if ref_repo is not None and ref_repo.casefold() != nwo.casefold():
            continue
        n = int(num_str)
        if n not in seen:
            seen.append(n)
    branch = re.fullmatch(r"jflow/(\d+)", (pr.get("head") or {}).get("ref") or "")
    if branch and (not closing_only or not is_fork_pr(nwo, pr)):
        n = int(branch.group(1))
        if n not in seen:
            seen.append(n)
    return seen


def linked_pr_refusal(h: ModuleType, nwo: str, num: int, issue: dict, pulls: list[dict]) -> str | None:
    """Return refusal reason if `issue` has a linked open fork or draft pull request."""
    linked = [p for p in pulls if num in _pr_linked_issue_numbers(nwo, p)]
    if any(is_fork_pr(nwo, p) for p in linked):
        return "fork_pr"
    if any(p.get("draft") for p in linked):
        return "draft_pr"
    return None


# ---------------------------------------------------------------- approved dispatch & prerequisites

def _add_refusal(refused: list[dict], seen: set[tuple[str, int, str]],
                 repo: str, number: int, kind: str, reason: str, detail: str | None = None) -> None:
    key = (repo.casefold(), int(number), kind)
    if key in seen:
        return
    seen.add(key)
    entry: dict[str, object] = {"repo": repo, "number": int(number), "kind": kind, "reason": reason}
    if detail:
        entry["detail"] = detail
    refused.append(entry)


def parse_spec_comment(body: str) -> tuple[str, str] | None:
    """Parse a `<!-- jflow:spec v1 ... -->` comment into (normalized_full_body, spec_markdown) or None."""
    norm = (body or "").replace("\r\n", "\n")
    m = SPEC_MARK_RE.match(norm)
    if not m:
        return None
    return norm, norm[m.end():]


def parse_record_comment(body: str) -> dict | None:
    """Parse a `<!-- jflow:record v1 ... -->` JSON fence comment into a dict or None."""
    norm = (body or "").replace("\r\n", "\n")
    m = RECORD_MARK_RE.match(norm)
    if not m:
        return None
    block = JSON_FENCE_RE.match(norm[m.end():])
    if not block:
        return None
    try:
        parsed = json.loads(block.group(1))
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def parse_proof_rows(spec_text: str) -> list[list[str]]:
    """Return non-empty numbered Proof table rows from `spec_text`."""
    m = re.search(r"^## Proof\s*$(.*?)(?=^## |\Z)", spec_text or "", re.M | re.S)
    if not m:
        return []
    rows: list[list[str]] = []
    for raw in m.group(1).splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 5 or not cells[0].isdigit() or int(cells[0]) < 1:
            continue
        if any(not cell or PLACEHOLDER_CELL_RE.match(cell) for cell in cells[1:5]):
            continue
        rows.append(cells)
    return rows


def _resolve_after_token(current_nwo: str, raw: str, repos: list[str]) -> tuple[tuple[str, int] | None, tuple[str, str] | None]:
    """Resolve one `After:` token to (nwo, number) or return (None, (reason, detail))."""
    token = raw.strip().strip("`*").rstrip(".,;")
    if not token:
        return None, None
    m = LOCAL_ISSUE_REF_RE.fullmatch(token)
    if m:
        return (current_nwo, int(m.group(1))), None
    m = ISSUE_URL_REF_RE.fullmatch(token) or FULL_REPO_REF_RE.fullmatch(token)
    if m:
        target_repo, num = m.group(1), int(m.group(2))
        matched = next((r for r in repos if r.casefold() == target_repo.casefold()), None)
        if matched is None:
            return None, ("prerequisite_missing", f"prerequisite repo {target_repo!r} is not a connected repo")
        return (matched, num), None
    m = SHORT_REPO_REF_RE.fullmatch(token)
    if m:
        short, num = m.group(1), int(m.group(2))
        hits = [r for r in repos if r.split("/", 1)[1].casefold() == short.casefold()]
        if len(hits) == 1:
            return (hits[0], num), None
        if len(hits) > 1:
            return None, ("prerequisite_ambiguous", f"ambiguous After: repo {short!r} matches {', '.join(hits)}")
        return None, ("prerequisite_missing", f"unknown prerequisite repo {short!r} in After:")
    return None, ("prerequisite_ambiguous", f"ambiguous After: reference {token!r}")


def parse_after_refs(current_nwo: str, texts: list[str],
                     repos: list[str]) -> tuple[list[tuple[str, int]], tuple[str, str] | None]:
    """Extract deduplicated `After:` issue references from `texts`, or return a refusal error."""
    refs: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    for text in texts:
        cleaned = FENCED_CODE_RE.sub("", (text or "").replace("\r\n", "\n"))
        for match in AFTER_LINE_RE.finditer(cleaned):
            val = match.group(1).strip().strip("`*")
            if not val or val.lower() in ("none", "none.", "n/a", "-", "—"):
                continue
            for chunk in re.split(r"[,;]+", val):
                part = chunk.strip()
                if not part or part.lower() in ("none", "none.", "n/a", "-", "—"):
                    continue
                resolved, err = _resolve_after_token(current_nwo, part, repos)
                if err is None and resolved is not None:
                    key = (resolved[0].casefold(), resolved[1])
                    if key not in seen:
                        seen.add(key)
                        refs.append(resolved)
                    continue
                # Allow whitespace/`and`-separated exact refs only when every piece is an exact ref.
                pieces = [p for p in re.split(r"(?i)\s+and\s+|\s+", part) if p]
                if len(pieces) >= 2:
                    piece_refs: list[tuple[str, int]] = []
                    piece_err: tuple[str, str] | None = None
                    for piece in pieces:
                        p_res, p_err = _resolve_after_token(current_nwo, piece, repos)
                        if p_err is not None or p_res is None:
                            piece_err = p_err or ("prerequisite_ambiguous", f"ambiguous After: reference {part!r}")
                            break
                        piece_refs.append(p_res)
                    if piece_err is None:
                        for p_res in piece_refs:
                            key = (p_res[0].casefold(), p_res[1])
                            if key not in seen:
                                seen.add(key)
                                refs.append(p_res)
                        continue
                return [], err or ("prerequisite_ambiguous", f"ambiguous After: reference {part!r}")
    return refs, None


def _pr_closes_issue(nwo: str, pr: dict, num: int) -> bool:
    """True when `pr` closes `nwo#num` via Closes/Fixes/Resolves (`#N`, `owner/repo#N`, URL) or non-fork `jflow/<num>`."""
    return num in _pr_linked_issue_numbers(nwo, pr, closing_only=True)


def _is_pr_merged_to_default(pr: dict, default_branch: str) -> bool:
    merged = bool(pr.get("merged_at")) or pr.get("merged") is True
    base_ref = (pr.get("base") or {}).get("ref") or ""
    return pr.get("state") == "closed" and merged and base_ref == default_branch


class DispatchContext:
    """Caches per-tick repo metadata, default-branch tips, issues, and PRs, with live refresh support."""

    def __init__(self, h: ModuleType, repos: list[str],
                 open_issues_by_repo: dict[str, dict[int, dict]] | None = None,
                 comments_by_repo: dict[str, dict[int, list[dict]]] | None = None):
        self.h = h
        self.repos = list(repos)
        self._default_branch: dict[str, str] = {}
        self._tip_sha: dict[str, tuple[str, str]] = {}
        self._issues: dict[tuple[str, int], dict | None] = {}
        self._comments: dict[tuple[str, int], list[dict]] = {}
        self._all_pulls: dict[str, list[dict]] = {}
        for nwo, by_num in (open_issues_by_repo or {}).items():
            for num, issue in by_num.items():
                self._issues[(nwo.casefold(), int(num))] = issue
        for nwo, by_num in (comments_by_repo or {}).items():
            for num, cs in by_num.items():
                self._comments[(nwo.casefold(), int(num))] = list(cs)

    def default_branch(self, nwo: str, *, refresh: bool = False) -> str | None:
        key = nwo.casefold()
        if refresh or key not in self._default_branch:
            info = self.h.gh("api", f"repos/{nwo}", parse_json=True)
            branch = (info.get("default_branch") or "").strip() if isinstance(info, dict) else ""
            if not branch:
                return None
            self._default_branch[key] = branch
        return self._default_branch[key]

    def default_branch_tip(self, nwo: str, *, refresh: bool = False) -> tuple[str | None, str | None]:
        key = nwo.casefold()
        if not refresh and key in self._tip_sha:
            return self._tip_sha[key]
        branch = self.default_branch(nwo, refresh=refresh)
        if not branch:
            return None, None
        commit = self.h.gh("api", f"repos/{nwo}/commits/{quote(branch, safe='')}", parse_json=True)
        sha = (commit.get("sha") or "").strip() if isinstance(commit, dict) else ""
        if not sha:
            return branch, None
        self._tip_sha[key] = (branch, sha)
        return branch, sha

    def get_issue(self, nwo: str, num: int, *, refresh: bool = False) -> dict | None:
        key = (nwo.casefold(), int(num))
        if refresh or key not in self._issues:
            try:
                issue = self.h.gh("api", f"repos/{nwo}/issues/{num}", parse_json=True)
                self._issues[key] = issue if isinstance(issue, dict) else None
            except self.h.HqError as exc:
                if "404" in str(exc):
                    self._issues[key] = None
                else:
                    raise
        return self._issues[key]

    def get_issue_comments(self, nwo: str, num: int, *, refresh: bool = False) -> list[dict]:
        key = (nwo.casefold(), int(num))
        if refresh or key not in self._comments:
            self._comments[key] = self.h.gh_paged(f"repos/{nwo}/issues/{num}/comments", "per_page=100")
        return self._comments[key]

    def get_all_pulls(self, nwo: str, *, refresh: bool = False) -> list[dict]:
        key = nwo.casefold()
        if refresh or key not in self._all_pulls:
            self._all_pulls[key] = self.h.gh_paged(f"repos/{nwo}/pulls", "state=all", "per_page=100")
        return self._all_pulls[key]

    def _issue_after_texts(self, nwo: str, issue: dict, trust: TrustCache, *, refresh: bool = False) -> list[str]:
        texts = [issue.get("body") or ""]
        num = int(issue["number"])
        key = (nwo.casefold(), num)
        comments = None if refresh else self._comments.get(key)
        if comments is None and issue.get("state") == "open":
            comments = self.get_issue_comments(nwo, num, refresh=refresh)
        if comments:
            ordered = sorted(comments, key=lambda c: (str(c.get("created_at") or ""), int(c.get("id") or 0)))
            latest_spec_text: str | None = None
            for c in ordered:
                parsed = parse_spec_comment(c.get("body") or "")
                if parsed is None:
                    continue
                login = (c.get("user") or {}).get("login") or ""
                if trust.is_trusted(nwo, login):
                    latest_spec_text = parsed[1]
            if latest_spec_text:
                texts.append(latest_spec_text)
        return texts

    def _is_issue_merged(self, nwo: str, issue: dict, *, refresh: bool = False) -> tuple[bool, str, str]:
        """Return (is_merged, reason_if_not, detail_if_not) for prerequisite issue `nwo#num`."""
        num = int(issue["number"])
        branch = self.default_branch(nwo, refresh=refresh)
        if not branch:
            return False, "prerequisite_unreadable", f"could not read default branch for {nwo}"
        pulls = self.get_all_pulls(nwo, refresh=refresh)
        if "pull_request" in issue:
            pr = next((p for p in pulls if int(p["number"]) == num), None)
            if pr is None:
                try:
                    pr = self.h.gh("api", f"repos/{nwo}/pulls/{num}", parse_json=True)
                except self.h.HqError:
                    pr = None
            if pr is not None and _is_pr_merged_to_default(pr, branch):
                return True, "", ""
            if pr is not None and pr.get("state") == "open":
                return False, "prerequisite_review_pr", f"prerequisite PR {nwo}#{num} is open for review, not merged into {branch}"
            return False, "prerequisite_closed_unmerged", f"prerequisite PR {nwo}#{num} is closed without merging into {branch}"

        merged_prs = [p for p in pulls if _pr_closes_issue(nwo, p, num) and _is_pr_merged_to_default(p, branch)]
        if issue.get("state") == "closed":
            if merged_prs:
                return True, "", ""
            return False, "prerequisite_closed_unmerged", f"prerequisite {nwo}#{num} is closed without a PR merged into {branch}"
        open_linked = [p for p in pulls if p.get("state") == "open" and num in _pr_linked_issue_numbers(nwo, p)]
        if open_linked or "status:review" in set(self.h.label_names(issue)):
            return False, "prerequisite_review_pr", f"prerequisite {nwo}#{num} is in review, not merged into {branch}"
        return False, "prerequisite_not_merged", f"prerequisite {nwo}#{num} is open and not merged into {branch}"

    def _find_cycle(self, nwo: str, issue: dict, trust: TrustCache, visiting: set[tuple[str, int]],
                    checked: set[tuple[str, int]], *, refresh: bool = False) -> tuple[str, str] | None:
        node_key = (nwo.casefold(), int(issue["number"]))
        if node_key in checked:
            return None
        texts = self._issue_after_texts(nwo, issue, trust, refresh=refresh)
        refs, _ = parse_after_refs(nwo, texts, self.repos)
        for dep_nwo, dep_num in refs:
            dep_key = (dep_nwo.casefold(), dep_num)
            if dep_key in visiting:
                return "prerequisite_cycle", f"cyclic After: prerequisite {dep_nwo}#{dep_num}"
        for dep_nwo, dep_num in refs:
            dep_key = (dep_nwo.casefold(), dep_num)
            if dep_key in checked:
                continue
            try:
                dep_issue = self.get_issue(dep_nwo, dep_num, refresh=refresh)
            except self.h.HqError:
                continue
            if dep_issue is None or "pull_request" in dep_issue:
                continue
            try:
                merged, _, _ = self._is_issue_merged(dep_nwo, dep_issue, refresh=refresh)
            except self.h.HqError:
                merged = False
            if merged:
                continue
            found = self._find_cycle(dep_nwo, dep_issue, trust, visiting | {dep_key}, checked, refresh=refresh)
            if found is not None:
                return found
        checked.add(node_key)
        return None

    def check_prerequisites(self, nwo: str, num: int, texts: list[str], trust: TrustCache,
                            *, refresh: bool = False) -> tuple[str | None, str | None]:
        refs, parse_err = parse_after_refs(nwo, texts, self.repos)
        if parse_err is not None:
            return parse_err
        if not refs:
            return None, None
        visiting = {(nwo.casefold(), int(num))}
        checked: set[tuple[str, int]] = set()
        for dep_nwo, dep_num in refs:
            dep_key = (dep_nwo.casefold(), dep_num)
            if dep_key in visiting:
                return "prerequisite_cycle", f"cyclic After: prerequisite {dep_nwo}#{dep_num}"
            dep_issue = self.get_issue(dep_nwo, dep_num, refresh=refresh)
            if dep_issue is None:
                return "prerequisite_missing", f"prerequisite {dep_nwo}#{dep_num} does not exist"
            if "pull_request" not in dep_issue:
                cycle = self._find_cycle(dep_nwo, dep_issue, trust, visiting | {dep_key}, checked, refresh=refresh)
                if cycle is not None:
                    return cycle
            merged, reason, detail = self._is_issue_merged(dep_nwo, dep_issue, refresh=refresh)
            if not merged:
                return reason, detail
        return None, None


def check_dispatch_eligibility(
    h: ModuleType,
    root: Path,
    nwo: str,
    issue: dict,
    *,
    repos: list[str],
    gate_label: str,
    comments: list[dict],
    open_pulls: list[dict],
    trust: TrustCache,
    now: dt.datetime,
    ctx: DispatchContext,
    live: bool = False,
) -> tuple[str | None, str | None]:
    """Single dispatch gate for selection and live pre-claim re-check of scheduled and due work."""
    if not any(r.casefold() == nwo.casefold() for r in repos):
        return "unconnected_repo", f"{nwo} is not in connected repos"
    num = int(issue["number"])
    if issue.get("title") == HEARTBEAT_TITLE:
        return "heartbeat_issue", "internal heartbeat issue"
    if "pull_request" in issue:
        try:
            pr = next((p for p in open_pulls if int(p["number"]) == num), None)
            if pr is None:
                pr = h.gh("api", f"repos/{nwo}/pulls/{num}", parse_json=True)
            reason = "fork_pr" if is_fork_pr(nwo, pr) else ("draft_pr" if pr.get("draft") else "pull_request_target")
        except h.HqError:
            reason = "pull_request_target"
        return reason, "pull requests are not dispatchable targets"
    if issue.get("state") != "open":
        return "closed", f"issue state is {issue.get('state') or 'unknown'}"

    labels = set(h.label_names(issue))
    if gate_label in labels:
        return "needs_human", f"issue has {gate_label} label"
    if "status:blocked" in labels:
        return "status_blocked", "issue has status:blocked label"
    if "gate:fail" in labels:
        return "gate_failed", "issue has gate:fail label"
    if "stage:idea" in labels:
        return "stage_idea", "stage:idea issues are never dispatched"

    linked = [p for p in open_pulls if num in _pr_linked_issue_numbers(nwo, p)]
    if any(is_fork_pr(nwo, p) for p in linked):
        return "fork_pr", "linked open fork pull request"
    if any(p.get("draft") for p in linked):
        return "draft_pr", "linked open draft pull request"
    if linked:
        return "open_pr", f"open pull request #{linked[0]['number']} already exists"
    if "status:review" in labels:
        return "in_review", "issue has status:review label"

    if has_active_conductor_lock(h, root, nwo, num):
        return "conductor_lock_active", "active local conductor.lock"
    lease_marker = latest_trusted_marker(comments, nwo, "lease", trust)
    if lease_marker is not None and lease_marker[1].get("state") == "active":
        expires_raw = lease_marker[1].get("expires_at")
        if expires_raw:
            try:
                if now < h.parse_time(str(expires_raw)):
                    return "already_leased", "issue already has an active lease"
            except ValueError:
                pass
    if ACTIVE_LABELS & labels:
        return "active_run", f"issue has active label ({', '.join(sorted(ACTIVE_LABELS & labels))})"

    if "ready-for-agent" not in labels:
        found = sorted(labels & NON_INTENT_LABELS)
        detail = f"requires ready-for-agent label (found: {', '.join(found)})" if found else "requires ready-for-agent label"
        return "missing_intent", detail

    # Verify trusted GitHub-mode JFlow spec + matching trusted spec record + exact default-branch Base:.
    ordered = sorted(comments, key=lambda c: (str(c.get("created_at") or ""), int(c.get("id") or 0)))
    any_spec = False
    latest_spec: tuple[dict, str, str] | None = None
    any_spec_record = False
    latest_record: tuple[dict, dict] | None = None
    for c in ordered:
        body = c.get("body") or ""
        login = (c.get("user") or {}).get("login") or ""
        parsed_spec = parse_spec_comment(body)
        if parsed_spec is not None:
            any_spec = True
            if trust.is_trusted(nwo, login):
                latest_spec = (c, parsed_spec[0], parsed_spec[1])
            continue
        parsed_rec = parse_record_comment(body)
        if parsed_rec is not None and parsed_rec.get("step") == "spec":
            any_spec_record = True
            if trust.is_trusted(nwo, login):
                latest_record = (c, parsed_rec)

    if latest_spec is None:
        if any_spec:
            return "spec_untrusted", "no jflow:spec comment from a trusted repo writer"
        return "spec_missing", "no jflow:spec comment found"

    if latest_record is None:
        if any_spec_record:
            return "spec_record_untrusted", "no jflow:record spec comment from a trusted repo writer"
        return "spec_record_missing", "no trusted jflow:record spec comment found"

    _, spec_body_norm, spec_text = latest_spec
    expected_sha256 = str(latest_record[1].get("spec_sha256") or "").strip()
    if not expected_sha256:
        return "spec_sha256_missing", "trusted jflow:record spec comment is missing spec_sha256"
    actual_sha256 = hashlib.sha256(spec_body_norm.encode("utf-8")).hexdigest()
    if actual_sha256.casefold() != expected_sha256.casefold():
        return "spec_edited", "jflow:spec body does not match trusted jflow:record spec_sha256"

    header = re.split(r"^##\s+", spec_text, maxsplit=1, flags=re.M)[0]
    status_m = re.search(r"^Status:\s*(.+?)\s*$", header, re.M)
    if not status_m or status_m.group(1).strip().lower() != "ready":
        got = status_m.group(1).strip() if status_m else "missing"
        return "spec_not_ready", f"spec Status is {got!r}, expected 'ready'"

    base_m = re.search(r"^Base:\s*(\S+)\s*$", header, re.M)
    if not base_m or not SHA_RE.fullmatch(base_m.group(1).strip()):
        return "spec_missing_base", "spec is missing a valid Base: commit SHA"
    base_sha = base_m.group(1).strip()

    if not parse_proof_rows(spec_text):
        return "spec_missing_proof", "spec ## Proof table has no valid proof rows"

    branch, tip_sha = ctx.default_branch_tip(nwo, refresh=live)
    if not tip_sha:
        return "base_tip_unknown", f"could not determine current default-branch commit for {nwo}"
    if base_sha.casefold() != tip_sha.casefold():
        return "spec_stale_base", f"spec Base {base_sha} does not match {nwo} {branch} tip {tip_sha}"

    prereq_reason, prereq_detail = ctx.check_prerequisites(
        nwo, num, [issue.get("body") or "", spec_text], trust, refresh=live,
    )
    if prereq_reason is not None:
        return prereq_reason, prereq_detail

    return None, None


@contextlib.contextmanager
def wake_admission_lock(root: Path):
    """Serialize host-wake admission and lease claim across concurrent processes on the same instance."""
    if fcntl is None:
        yield
        return
    path = root / WAKE_LOCK_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


# ---------------------------------------------------------------- local lock & state

def _is_flock_held(path: Path) -> bool:
    if fcntl is None or not path.is_file():
        return False
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def has_active_conductor_lock(h: ModuleType, root: Path, nwo: str, number: int) -> bool:
    """True if any local conductor.lock for `nwo#number` currently has an active exclusive flock."""
    candidates: list[Path] = []
    try:
        checkout = h.find_checkout(root, nwo)
    except h.NoCheckout:
        checkout = None
    if checkout is not None:
        common = subprocess.run(
            ["git", "-C", str(checkout), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True,
        ).stdout.strip()
        if common:
            cdir = Path(common)
            candidates.append(cdir / "jflow" / str(number) / "conductor.lock")
            candidates.extend(sorted(cdir.glob(f"worktrees/*/jflow/{number}/conductor.lock")))
    wt = h.worktree_home() / nwo / str(number)
    if wt.exists():
        gdir = subprocess.run(
            ["git", "-C", str(wt), "rev-parse", "--path-format=absolute", "--git-dir"],
            capture_output=True, text=True,
        ).stdout.strip()
        if gdir:
            candidates.append(Path(gdir) / "jflow" / str(number) / "conductor.lock")
        candidates.append(wt / ".git" / "jflow" / str(number) / "conductor.lock")
    seen: set[Path] = set()
    for path in candidates:
        resolved = path.resolve() if path.exists() else path
        if resolved in seen:
            continue
        seen.add(resolved)
        if _is_flock_held(path):
            return True
    return False


def read_local_state(root: Path) -> dict:
    path = root / STATE_REL
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_local_state(root: Path, state: dict) -> None:
    path = root / STATE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".wake-state-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(state, indent=2, sort_keys=True) + "\n")
        os.replace(tmp_name, path)
    except OSError:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def instance_repo(h: ModuleType, root: Path, repos: list[str]) -> str | None:
    """Resolve the owner/repo for the factory instance itself (where `hq-wake-heartbeat` lives)."""
    found = h.identity.inspect(root).name
    if found:
        return next((r for r in repos if r.casefold() == found.casefold()), found)
    name = (h.load_instance(root).get("name") or "").strip().casefold()
    if name:
        for r in repos:
            if r.split("/", 1)[1].casefold() == name:
                return r
    if repos:
        return repos[0]
    env_repo = (os.environ.get("GITHUB_REPOSITORY") or "").strip()
    if env_repo and h.REPO_RE.fullmatch(env_repo):
        return env_repo
    return None


# ---------------------------------------------------------------- heartbeat

def find_heartbeat_issue(h: ModuleType, nwo: str, open_issues: list[dict] | None = None) -> dict | None:
    """Find the single `hq-wake-heartbeat` issue in `nwo`, open or closed."""
    if open_issues is not None:
        for issue in open_issues:
            if issue.get("title") == HEARTBEAT_TITLE and "pull_request" not in issue:
                return issue
    else:
        for issue in h.gh_paged(f"repos/{nwo}/issues", "state=open", "per_page=100"):
            if issue.get("title") == HEARTBEAT_TITLE and "pull_request" not in issue:
                return issue
    for issue in h.gh_paged(f"repos/{nwo}/issues", "state=closed", "per_page=100"):
        if issue.get("title") == HEARTBEAT_TITLE and "pull_request" not in issue:
            return issue
    return None


def read_heartbeat(h: ModuleType, hb_repo: str | None, open_issues: list[dict] | None,
                   trust: TrustCache, local_state: dict, cfg: dict, now: dt.datetime,
                   gate_label: str) -> dict:
    """Read heartbeat issue + comment + local state and evaluate health (read-only)."""
    missed_after = int(cfg["missed_after_minutes"])
    max_failures = int(cfg["max_consecutive_failures"])
    info: dict[str, object] = {
        "repo": hb_repo,
        "issue_number": None,
        "issue_state": None,
        "has_gate_label": False,
        "comment_id": None,
        "comment_payload": None,
        "last_wake_at": None,
        "age_minutes": None,
        "missed_after_minutes": missed_after,
        "consecutive_failures": int(local_state.get("consecutive_failures") or 0),
        "paused": bool(local_state.get("paused")),
        "overdue": False,
        "status": "uninitialized",
    }
    if not hb_repo:
        return info
    issue = find_heartbeat_issue(h, hb_repo, open_issues=open_issues)
    if issue is not None:
        info["issue_number"] = int(issue["number"])
        info["issue_state"] = issue.get("state")
        info["has_gate_label"] = gate_label in h.label_names(issue)
        comments = h.gh_paged(f"repos/{hb_repo}/issues/{issue['number']}/comments", "per_page=100")
        marker = latest_trusted_marker(comments, hb_repo, "heartbeat", trust)
        if marker is not None:
            comment, payload = marker
            info["comment_id"] = int(comment["id"])
            info["comment_payload"] = payload
            if payload.get("last_wake_at"):
                info["last_wake_at"] = str(payload["last_wake_at"])
            hb_failures = int(payload.get("consecutive_failures") or 0)
            info["consecutive_failures"] = max(int(info["consecutive_failures"]), hb_failures)
            if payload.get("paused"):
                info["paused"] = True
    if not info["last_wake_at"] and local_state.get("last_wake_at"):
        info["last_wake_at"] = str(local_state["last_wake_at"])
    if int(info["consecutive_failures"]) >= max_failures:
        info["paused"] = True
    if info["last_wake_at"]:
        try:
            last_dt = h.parse_time(str(info["last_wake_at"]))
            age_min = (now - last_dt).total_seconds() / 60.0
            info["age_minutes"] = round(age_min, 2)
            if age_min > missed_after:
                info["overdue"] = True
        except ValueError:
            pass
    if info["paused"]:
        info["status"] = "paused"
    elif info["overdue"]:
        info["status"] = "overdue"
    elif info["issue_number"] is not None or info["last_wake_at"]:
        info["status"] = "healthy"
    else:
        info["status"] = "uninitialized"
    return info


def _ensure_heartbeat_issue(h: ModuleType, hb_repo: str, hb: dict, body: str) -> int:
    issue_num = hb.get("issue_number")
    if issue_num is None:
        created = h.gh("api", f"repos/{hb_repo}/issues", "-f", f"title={HEARTBEAT_TITLE}", "-f", f"body={body}",
                       parse_json=True)
        issue_num = int(created["number"])
        hb["issue_number"] = issue_num
        hb["issue_state"] = created.get("state") or "open"
        hb["has_gate_label"] = False
    return int(issue_num)


def update_heartbeat_on_host_wake(h: ModuleType, hb_repo: str | None, hb: dict, state: dict,
                                  gate_label: str, clean: bool) -> dict:
    """Create or update the single `hq-wake-heartbeat` issue and its in-place comment."""
    if not hb_repo:
        return hb
    issue_num = _ensure_heartbeat_issue(
        h, hb_repo, hb, "Automated heartbeat issue managed by `hq wake`. Kept closed while healthy.",
    )
    comment_id = hb.get("comment_id")
    payload = {
        "v": 1,
        "status": "paused" if state["paused"] else ("healthy" if clean else "degraded"),
        "last_wake_at": state["last_wake_at"],
        "last_success_at": state.get("last_success_at"),
        "last_result": state["last_result"],
        "last_error": state.get("last_error"),
        "consecutive_failures": state["consecutive_failures"],
        "paused": state["paused"],
    }
    comment_id = upsert_comment(h, hb_repo, issue_num, comment_id, format_heartbeat_comment(payload))
    hb["comment_id"] = comment_id
    hb["comment_payload"] = payload
    hb["status"] = payload["status"]
    hb["consecutive_failures"] = state["consecutive_failures"]
    hb["paused"] = state["paused"]
    hb["overdue"] = False
    if clean:
        if hb.get("has_gate_label"):
            remove_label(h, hb_repo, issue_num, gate_label)
            hb["has_gate_label"] = False
        if hb.get("issue_state") != "closed":
            h.gh("api", "-X", "PATCH", f"repos/{hb_repo}/issues/{issue_num}", "-f", "state=closed", parse_json=True)
            hb["issue_state"] = "closed"
    elif hb.get("issue_state") != "closed" and not state["paused"]:
        # Newly created issue starts open; keep closed when not alerting.
        h.gh("api", "-X", "PATCH", f"repos/{hb_repo}/issues/{issue_num}", "-f", "state=closed", parse_json=True)
        hb["issue_state"] = "closed"
    return hb


def alert_heartbeat(h: ModuleType, hb_repo: str | None, hb: dict, gate_label: str,
                    now: dt.datetime, dry_run: bool) -> dict:
    """Reopen `hq-wake-heartbeat` with `gate_label` when overdue or paused."""
    hb["alerted"] = True
    if dry_run or not hb_repo:
        return hb
    issue_num = _ensure_heartbeat_issue(
        h, hb_repo, hb, "Automated heartbeat issue managed by `hq wake`. Reopened when overdue or paused.",
    )
    comment_id = hb.get("comment_id")
    reason = "paused" if hb.get("paused") else "overdue"
    payload = dict(hb.get("comment_payload") or {})
    payload.update({
        "v": 1,
        "status": reason,
        "last_wake_at": hb.get("last_wake_at"),
        "consecutive_failures": int(hb.get("consecutive_failures") or 0),
        "paused": bool(hb.get("paused")),
        "alert_at": iso_utc(now),
        "alert_reason": reason,
    })
    comment_id = upsert_comment(h, hb_repo, issue_num, comment_id, format_heartbeat_comment(payload))
    hb["comment_id"] = comment_id
    hb["comment_payload"] = payload
    if not hb.get("has_gate_label"):
        add_label(h, hb_repo, issue_num, gate_label)
        hb["has_gate_label"] = True
    if hb.get("issue_state") != "open":
        h.gh("api", "-X", "PATCH", f"repos/{hb_repo}/issues/{issue_num}", "-f", "state=open", parse_json=True)
        hb["issue_state"] = "open"
    return hb


# ---------------------------------------------------------------- repo scanning

def scan_repo(h: ModuleType, root: Path, nwo: str, gate_label: str, gate_column: str,
              trust: TrustCache, now: dt.datetime) -> dict:
    """Read open issues, open pulls, leases, follow-ups, and candidates for one repo."""
    issues, pulls = h.open_items(nwo)
    comments = h.gh_paged(f"repos/{nwo}/issues/comments", "per_page=100")
    by_issue_comments: dict[int, list[dict]] = defaultdict(list)
    for c in comments:
        num = comment_issue_number(c)
        if num is not None:
            by_issue_comments[num].append(c)

    open_issues = {int(i["number"]): i for i in issues}
    open_pulls = {int(p["number"]): p for p in pulls}
    linked_prs: dict[int, list[dict]] = defaultdict(list)
    for pr in pulls:
        for num in _pr_linked_issue_numbers(nwo, pr):
            if num in open_issues:
                linked_prs[num].append(pr)

    leases: list[dict] = []
    followups: list[dict] = []
    ready_candidates: list[dict] = []
    refused: list[dict] = []

    # Collect leases and follow-ups from trusted comments across all issues in the repo.
    for num, issue_comments in sorted(by_issue_comments.items()):
        issue = open_issues.get(num)
        pr = open_pulls.get(num)

        lease_marker = latest_trusted_marker(issue_comments, nwo, "lease", trust)
        if lease_marker is not None and issue is not None:
            comment, payload = lease_marker
            labels = set(h.label_names(issue))
            if payload.get("state") == "active" and (ACTIVE_LABELS & labels):
                expires_raw = payload.get("expires_at")
                expired = False
                if expires_raw:
                    try:
                        expired = now >= h.parse_time(str(expires_raw))
                    except ValueError:
                        expired = True
                else:
                    expired = True
                locked = has_active_conductor_lock(h, root, nwo, num)
                leases.append({
                    "repo": nwo,
                    "number": num,
                    "title": issue.get("title") or "",
                    "comment_id": int(comment["id"]),
                    "payload": payload,
                    "state": payload.get("state"),
                    "holder": payload.get("holder"),
                    "expires_at": expires_raw,
                    "reclaims": int(payload.get("reclaims") or 0),
                    "expired": expired,
                    "locked": locked,
                    "labels": sorted(labels),
                })

        fu_marker = latest_trusted_marker(issue_comments, nwo, "followup", trust)
        if fu_marker is not None:
            comment, payload = fu_marker
            fu_state = str(payload.get("state") or "")
            if fu_state == "pending":
                target_issue = issue
                if target_issue is None and pr is None:
                    try:
                        target_issue = h.gh("api", f"repos/{nwo}/issues/{num}", parse_json=True)
                    except h.HqError:
                        target_issue = None
                due_raw = payload.get("due_at")
                due = False
                if due_raw:
                    try:
                        due = now >= h.parse_time(str(due_raw))
                    except ValueError:
                        due = False
                target_state = (target_issue or {}).get("state") if target_issue else ("pr" if pr else "unknown")
                target_labels = h.label_names(target_issue) if target_issue else (h.label_names(pr) if pr else [])
                followups.append({
                    "repo": nwo,
                    "number": num,
                    "title": (target_issue or pr or {}).get("title") or "",
                    "comment_id": int(comment["id"]),
                    "payload": payload,
                    "state": fu_state,
                    "due_at": due_raw,
                    "due": due,
                    "reason": payload.get("reason") or "",
                    "issue_state": target_state,
                    "issue": target_issue,
                    "is_pr": pr is not None or (target_issue is not None and "pull_request" in target_issue),
                    "pr": pr,
                    "labels": target_labels,
                    "linked_prs": linked_prs.get(num, []),
                    "comments": list(issue_comments),
                })

    # Inspect open PRs that were labelled ready-for-agent or status:todo so fork/draft PR targets are explicitly refused.
    for pr in pulls:
        labels = set(h.label_names(pr))
        if PR_TARGET_LABELS & labels:
            reason = "fork_pr" if is_fork_pr(nwo, pr) else ("draft_pr" if pr.get("draft") else "pull_request_target")
            refused.append({
                "repo": nwo,
                "number": int(pr["number"]),
                "kind": "pr",
                "reason": reason,
                "detail": "pull requests are not dispatchable targets",
            })

    # Collect ordinary Ready issue candidates (lightweight view; host wake runs full check_dispatch_eligibility).
    top_order = max(5, len(issues))
    for issue in issues:
        num = int(issue["number"])
        if issue.get("title") == HEARTBEAT_TITLE:
            continue
        labels = h.label_names(issue)
        label_set = set(labels)
        if not (READY_LABELS & label_set):
            continue
        if gate_label in label_set or "status:blocked" in label_set or "gate:fail" in label_set or "stage:idea" in label_set:
            continue
        if ACTIVE_LABELS & label_set or "status:review" in label_set:
            continue
        if linked_prs.get(num, []):
            continue
        col = h.board_fields(labels, False, False, False, gate_label, gate_column)["Status"]
        if col != "Ready":
            continue
        ready_candidates.append({
            "repo": nwo,
            "number": num,
            "title": issue.get("title") or "",
            "source": "ready",
            "order": h.issue_order(issue.get("body") or "", top_order),
        })

    return {
        "repo": nwo,
        "issues": issues,
        "open_issues": open_issues,
        "pulls": pulls,
        "by_issue_comments": dict(by_issue_comments),
        "leases": leases,
        "followups": followups,
        "ready": ready_candidates,
        "refused": refused,
    }


# ---------------------------------------------------------------- reclaim & followup cleanup

def reclaim_expired_leases(h: ModuleType, root: Path, leases: list[dict], cfg: dict,
                           gate_label: str, trust: TrustCache, now: dt.datetime,
                           dry_run: bool, explicit_hq: str | None = None) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Reclaim or escalate expired leases. Returns (active, reclaimed, escalated, skipped)."""
    max_reclaims = int(cfg["max_reclaims"])
    active: list[dict] = []
    reclaimed: list[dict] = []
    escalated: list[dict] = []
    skipped: list[dict] = []

    for lease in leases:
        nwo, num = lease["repo"], lease["number"]
        if not lease["expired"]:
            active.append(lease)
            continue
        if lease["locked"]:
            skipped.append({"repo": nwo, "number": num, "action": "reclaim", "reason": "conductor_lock_active"})
            active.append(lease)
            continue

        def ours(lease: dict = lease) -> bool:
            """Whether the lease's run is this factory's to touch. Without a checkout here there is no run here."""
            try:
                h.org.enforce_run_owner(h, h.find_checkout(root, lease["repo"]), lease["number"], root, h.org.resolve(h, root, explicit_hq, False))
            except h.HqError as exc:
                if not isinstance(exc, h.NoCheckout) or isinstance(exc, h.BrokenCheckout):
                    skipped.append({"repo": lease["repo"], "number": lease["number"], "action": "reclaim", "reason": "run_owner", "detail": str(exc)})
                    return False
            return True
        if not ours():
            continue
        if dry_run:
            new_reclaims = lease["reclaims"] + 1
            if new_reclaims >= max_reclaims:
                escalated.append({
                    "repo": nwo, "number": num, "reclaims": new_reclaims,
                    "state": "escalated", "label": gate_label, "planned": True,
                })
            else:
                reclaimed.append({
                    "repo": nwo, "number": num, "reclaims": new_reclaims,
                    "state": "reclaimed", "label": "ready-for-agent", "planned": True,
                })
            continue

        # Live re-check right before mutating.
        if has_active_conductor_lock(h, root, nwo, num):
            skipped.append({"repo": nwo, "number": num, "action": "reclaim", "reason": "conductor_lock_active"})
            active.append(lease)
            continue
        live_issue = h.gh("api", f"repos/{nwo}/issues/{num}", parse_json=True)
        live_labels = set(h.label_names(live_issue))
        if live_issue.get("state") != "open" or not (ACTIVE_LABELS & live_labels):
            skipped.append({"repo": nwo, "number": num, "action": "reclaim", "reason": "state_changed"})
            continue
        if gate_label in live_labels:
            skipped.append({"repo": nwo, "number": num, "action": "reclaim", "reason": "needs_human"})
            continue
        live_comments = h.gh_paged(f"repos/{nwo}/issues/{num}/comments", "per_page=100")
        marker = latest_trusted_marker(live_comments, nwo, "lease", trust)
        if marker is None:
            skipped.append({"repo": nwo, "number": num, "action": "reclaim", "reason": "lease_missing"})
            continue
        live_comment, live_payload = marker
        if live_payload.get("state") != "active":
            skipped.append({"repo": nwo, "number": num, "action": "reclaim", "reason": "lease_not_active"})
            continue
        if live_payload.get("expires_at"):
            try:
                if now < h.parse_time(str(live_payload["expires_at"])):
                    active.append({**lease, "expired": False, "payload": live_payload})
                    continue
            except ValueError:
                pass

        if not ours():  # again after GitHub
            continue
        new_reclaims = int(live_payload.get("reclaims") or 0) + 1
        updated = dict(live_payload)
        updated["v"] = 1
        updated["reclaims"] = new_reclaims
        updated["released_at"] = iso_utc(now)
        if new_reclaims >= max_reclaims:
            updated["state"] = "escalated"
            updated["escalated_at"] = iso_utc(now)
            cid = upsert_comment(h, nwo, num, int(live_comment["id"]), format_lease_comment(updated))
            for lbl in ("in-progress", "status:doing", "ready-for-agent"):
                if lbl in live_labels:
                    remove_label(h, nwo, num, lbl)
            add_label(h, nwo, num, gate_label)
            escalated.append({
                "repo": nwo, "number": num, "reclaims": new_reclaims,
                "state": "escalated", "label": gate_label, "comment_id": cid,
            })
        else:
            updated["state"] = "reclaimed"
            updated["reclaimed_at"] = iso_utc(now)
            cid = upsert_comment(h, nwo, num, int(live_comment["id"]), format_lease_comment(updated))
            for lbl in ("in-progress", "status:doing"):
                if lbl in live_labels:
                    remove_label(h, nwo, num, lbl)
            if "ready-for-agent" not in live_labels:
                add_label(h, nwo, num, "ready-for-agent")
            reclaimed.append({
                "repo": nwo, "number": num, "reclaims": new_reclaims,
                "state": "reclaimed", "label": "ready-for-agent", "comment_id": cid,
            })

    return active, reclaimed, escalated, skipped


def process_followups(h: ModuleType, followups: list[dict], gate_label: str,
                      now: dt.datetime, dry_run: bool) -> tuple[list[dict], list[dict], list[dict]]:
    """Cancel follow-ups on closed/gated issues and separate due vs future pending ones.

    Returns (due_candidates, cancelled, refused).
    """
    due_candidates: list[dict] = []
    cancelled: list[dict] = []
    refused: list[dict] = []

    for fu in followups:
        nwo, num = fu["repo"], fu["number"]
        labels = set(fu["labels"])
        cancel_reason: str | None = None
        if fu["is_pr"]:
            pr = fu.get("pr") or {}
            reason = "fork_pr" if is_fork_pr(nwo, pr) else ("draft_pr" if pr.get("draft") else "pull_request_target")
            refused.append({
                "repo": nwo, "number": num, "kind": "pr", "reason": reason,
                "detail": "pull requests are not dispatchable targets",
            })
            continue
        if fu["issue_state"] != "open":
            cancel_reason = "closed"
        elif gate_label in labels or "status:blocked" in labels:
            cancel_reason = gate_label
        if cancel_reason is not None:
            entry = {
                "repo": nwo, "number": num, "state": "cancelled",
                "reason": cancel_reason, "comment_id": fu["comment_id"],
            }
            if dry_run:
                entry["planned"] = True
            else:
                updated = dict(fu["payload"])
                updated.update({
                    "v": 1,
                    "state": "cancelled",
                    "cancelled_at": iso_utc(now),
                    "cancel_reason": cancel_reason,
                })
                upsert_comment(h, nwo, num, fu["comment_id"], format_followup_comment(updated))
            cancelled.append(entry)
            continue
        if not fu["due"]:
            continue
        due_candidates.append({
            "repo": nwo,
            "number": num,
            "title": fu["title"],
            "source": "followup",
            "due_at": fu["due_at"],
            "issue": fu.get("issue"),
            "comments": fu.get("comments") or [],
            "followup_comment_id": fu["comment_id"],
            "followup_payload": fu["payload"],
        })

    return due_candidates, cancelled, refused


# ---------------------------------------------------------------- claim, renew, conduct, release

def _live_recheck_candidate(
    h: ModuleType,
    root: Path,
    cand: dict,
    repos: list[str],
    gate_label: str,
    trust: TrustCache,
    now: dt.datetime,
    ctx: DispatchContext,
) -> tuple[str | None, str | None, dict | None, tuple[dict, dict] | None, tuple[dict, dict] | None]:
    """Re-verify a candidate right before claiming using the unified dispatch check.

    Returns (refusal_reason, refusal_detail, live_issue, lease_marker, followup_marker).
    """
    nwo, num = cand["repo"], cand["number"]
    if has_active_conductor_lock(h, root, nwo, num):
        return "conductor_lock_active", "active local conductor.lock", None, None, None
    live_issue = h.gh("api", f"repos/{nwo}/issues/{num}", parse_json=True)
    if live_issue.get("state") != "open":
        return "closed", f"issue state is {live_issue.get('state') or 'unknown'}", live_issue, None, None
    if "pull_request" in live_issue:
        try:
            pr = h.gh("api", f"repos/{nwo}/pulls/{num}", parse_json=True)
            reason = "fork_pr" if is_fork_pr(nwo, pr) else ("draft_pr" if pr.get("draft") else "pull_request_target")
        except h.HqError:
            reason = "pull_request_target"
        return reason, "pull requests are not dispatchable targets", live_issue, None, None

    live_pulls = h.gh_paged(f"repos/{nwo}/pulls", "state=open", "per_page=100")
    comments = h.gh_paged(f"repos/{nwo}/issues/{num}/comments", "per_page=100")
    lease_marker = latest_trusted_marker(comments, nwo, "lease", trust)
    fu_marker = latest_trusted_marker(comments, nwo, "followup", trust)

    if cand["source"] == "followup":
        if fu_marker is None or fu_marker[1].get("state") != "pending":
            return "followup_changed", "follow-up is no longer pending", live_issue, lease_marker, fu_marker
        due_raw = fu_marker[1].get("due_at")
        try:
            if not due_raw or now < h.parse_time(str(due_raw)):
                return "followup_not_due", "follow-up is not due yet", live_issue, lease_marker, fu_marker
        except ValueError:
            return "followup_changed", "follow-up due_at is invalid", live_issue, lease_marker, fu_marker

    reason, detail = check_dispatch_eligibility(
        h,
        root,
        nwo,
        live_issue,
        repos=repos,
        gate_label=gate_label,
        comments=comments,
        open_pulls=live_pulls,
        trust=trust,
        now=now,
        ctx=ctx,
        live=True,
    )
    if reason is not None:
        return reason, detail, live_issue, lease_marker, fu_marker

    return None, None, live_issue, lease_marker, fu_marker


def _claim_lease(h: ModuleType, cand: dict, live_issue: dict,
                 lease_marker: tuple[dict, dict] | None,
                 fu_marker: tuple[dict, dict] | None,
                 lease_minutes: int, now: dt.datetime) -> dict:
    """Create or update the in-place lease comment and labels before launching `hq conduct`."""
    nwo, num = cand["repo"], cand["number"]
    prev_comment_id = int(lease_marker[0]["id"]) if lease_marker is not None else None
    prev_reclaims = int(lease_marker[1].get("reclaims") or 0) if lease_marker is not None else 0
    claimed_at = now
    expires_at = claimed_at + dt.timedelta(minutes=lease_minutes)
    holder = f"{socket.gethostname()}:{os.getpid()}"
    lease_data: dict[str, object] = {
        "v": 1,
        "state": "active",
        "holder": holder,
        "claimed_at": iso_utc(claimed_at),
        "renewed_at": iso_utc(claimed_at),
        "expires_at": iso_utc(expires_at),
        "reclaims": prev_reclaims,
        "renewals": 0,
    }
    lease_comment_id = upsert_comment(h, nwo, num, prev_comment_id, format_lease_comment(lease_data))

    live_labels = set(h.label_names(live_issue))
    if "in-progress" not in live_labels:
        add_label(h, nwo, num, "in-progress")
    if "ready-for-agent" in live_labels:
        remove_label(h, nwo, num, "ready-for-agent")

    followup_comment_id = None
    if cand["source"] == "followup" and fu_marker is not None:
        fu_comment, fu_payload = fu_marker
        fu_updated = dict(fu_payload)
        fu_updated.update({
            "v": 1,
            "state": "done",
            "woken_at": iso_utc(claimed_at),
        })
        followup_comment_id = upsert_comment(h, nwo, num, int(fu_comment["id"]), format_followup_comment(fu_updated))

    return {
        "repo": nwo,
        "number": num,
        "source": cand["source"],
        "lease_comment_id": lease_comment_id,
        "followup_comment_id": followup_comment_id,
        "lease_data": lease_data,
    }


def _run_conduct_with_lease(h: ModuleType, root: Path, claim: dict,
                            lease_minutes: int, renew_seconds: float, a) -> dict:
    """Renew an already-claimed lease while `hq conduct` runs, and release it on exit."""
    nwo, num = claim["repo"], claim["number"]
    lease_comment_id = int(claim["lease_comment_id"])
    lease_data = claim["lease_data"]

    lease_lock = threading.Lock()
    stop_event = threading.Event()
    renewal_errors: list[str] = []

    def renew_loop() -> None:
        while not stop_event.wait(renew_seconds):
            with lease_lock:
                if stop_event.is_set():
                    break
                tick = h.utc_now()
                lease_data["renewed_at"] = iso_utc(tick)
                lease_data["expires_at"] = iso_utc(tick + dt.timedelta(minutes=lease_minutes))
                lease_data["renewals"] = int(lease_data.get("renewals") or 0) + 1
                try:
                    upsert_comment(h, nwo, num, lease_comment_id, format_lease_comment(lease_data))
                except (h.HqError, OSError) as exc:
                    renewal_errors.append(str(exc))

    renewer = threading.Thread(target=renew_loop, daemon=True)
    renewer.start()

    conduct_code = 1
    conduct_error: str | None = None
    try:
        cmd = [sys.executable, str(Path(h.__file__).resolve()), "--root", str(root)]
        if getattr(a, "hq", None) is not None:
            cmd += ["--hq", a.hq]
        cmd += ["conduct", f"{nwo}#{num}"]
        for flag in ("conductor", "config", "jflow"):
            val = getattr(a, flag, None)
            if val is not None:
                cmd += [f"--{flag}", val]
        # Keep stdout clean JSON when --json is requested.
        out_stream = sys.stderr if getattr(a, "json", False) else None
        conduct_code = subprocess.run(cmd, stdout=out_stream).returncode
    except OSError as exc:
        conduct_error = str(exc)
        conduct_code = 1
    finally:
        stop_event.set()
        renewer.join(timeout=5)
        with lease_lock:
            released_at = h.utc_now()
            lease_data["state"] = "released"
            lease_data["released_at"] = iso_utc(released_at)
            lease_data["exit_code"] = conduct_code
            if conduct_code in (0, 2):
                lease_data["reclaims"] = 0
            try:
                upsert_comment(h, nwo, num, lease_comment_id, format_lease_comment(lease_data))
            except h.HqError as exc:
                renewal_errors.append(f"release comment failed: {exc}")
            try:
                remove_label(h, nwo, num, "in-progress")
            except h.HqError as exc:
                renewal_errors.append(f"release label failed: {exc}")

    return {
        "repo": nwo,
        "number": num,
        "source": claim["source"],
        "lease_comment_id": lease_comment_id,
        "followup_comment_id": claim["followup_comment_id"],
        "renewals": int(lease_data.get("renewals") or 0),
        "exit_code": conduct_code,
        "error": conduct_error,
        "renewal_errors": renewal_errors,
    }


# ---------------------------------------------------------------- subcommands

def cmd_followup(h: ModuleType, a) -> None:
    root, repos, chosen = h.scoped_repos(a)
    now = parse_now(h, getattr(a, "now", None))
    dry_run = bool(getattr(a, "dry_run", False))
    trust = TrustCache(h)
    action = a.followup_cmd

    if action == "set":
        nwo, num = h.resolve_target(root, a.target, repos)
        due_dt = parse_due_time(h, a.at, now)
        # Verify issue exists.
        h.gh("api", f"repos/{nwo}/issues/{num}", parse_json=True)
        comments = h.gh_paged(f"repos/{nwo}/issues/{num}/comments", "per_page=100")
        existing = latest_trusted_marker(comments, nwo, "followup", trust)
        existing_id = int(existing[0]["id"]) if existing is not None else None
        payload = {
            "v": 1,
            "state": "pending",
            "due_at": iso_utc(due_dt),
            "updated_at": iso_utc(now),
            "reason": h.redact((a.reason or "").strip()),
            "set_by": trust.current_user() or "",
        }
        if dry_run:
            result = {"repo": nwo, "number": num, "comment_id": existing_id, "dry_run": True, "planned": True, **payload}
        else:
            cid = upsert_comment(h, nwo, num, existing_id, format_followup_comment(payload))
            result = {"repo": nwo, "number": num, "comment_id": cid, **payload}
        if getattr(a, "json", False):
            print(json.dumps(h.redact_data(result), indent=2))
        else:
            verb = "would set follow-up" if dry_run else "follow-up set"
            suffix = " (dry-run)" if dry_run else ""
            print(h.redact(f"{nwo}#{num}: {verb} for {payload['due_at']}"
                           + (f" ({payload['reason']})" if payload["reason"] else "") + suffix))
        return

    if action == "cancel":
        nwo, num = h.resolve_target(root, a.target, repos)
        comments = h.gh_paged(f"repos/{nwo}/issues/{num}/comments", "per_page=100")
        existing = latest_trusted_marker(comments, nwo, "followup", trust)
        if existing is None:
            raise h.HqError(f"no follow-up comment found on {nwo}#{num}")
        comment, payload = existing
        updated = dict(payload)
        updated.update({
            "v": 1,
            "state": "cancelled",
            "cancelled_at": iso_utc(now),
            "cancel_reason": h.redact((a.reason or "cancelled by command").strip()),
        })
        if dry_run:
            result = {"repo": nwo, "number": num, "comment_id": int(comment["id"]), "dry_run": True,
                      "planned": True, **updated}
        else:
            cid = upsert_comment(h, nwo, num, int(comment["id"]), format_followup_comment(updated))
            result = {"repo": nwo, "number": num, "comment_id": cid, **updated}
        if getattr(a, "json", False):
            print(json.dumps(h.redact_data(result), indent=2))
        else:
            print(h.redact(f"{nwo}#{num}: {'would cancel follow-up (dry-run)' if dry_run else 'follow-up cancelled'}"))
        return

    if action == "list":
        items: list[dict] = []
        errors: list[str] = []
        for nwo in chosen:
            try:
                comments = h.gh_paged(f"repos/{nwo}/issues/comments", "per_page=100")
            except h.HqError as exc:
                msg = h.redact(f"{nwo}: {exc}")
                errors.append(msg)
                print(f"hq wake followup: {msg}", file=sys.stderr)
                continue
            by_num: dict[int, list[dict]] = defaultdict(list)
            for c in comments:
                num = comment_issue_number(c)
                if num is not None:
                    by_num[num].append(c)
            for num, cs in sorted(by_num.items()):
                marker = latest_trusted_marker(cs, nwo, "followup", trust)
                if marker is None:
                    continue
                comment, payload = marker
                due_raw = payload.get("due_at")
                due = False
                if payload.get("state") == "pending" and due_raw:
                    try:
                        due = now >= h.parse_time(str(due_raw))
                    except ValueError:
                        due = False
                items.append({
                    "repo": nwo,
                    "number": num,
                    "comment_id": int(comment["id"]),
                    "state": payload.get("state"),
                    "due_at": due_raw,
                    "due": due,
                    "reason": payload.get("reason") or "",
                })
        if getattr(a, "json", False):
            print(json.dumps(h.redact_data({"followups": items, "errors": errors}), indent=2))
        else:
            if not items:
                print("No follow-ups found.")
            else:
                for item in items:
                    tag = "due" if item["due"] else str(item["state"])
                    line = f"  {item['repo']}#{item['number']}  {tag:<9}  {item['due_at'] or '-'}"
                    if item["reason"]:
                        line += f"  {item['reason']}"
                    print(h.redact(line))
        if errors:
            raise SystemExit(1)


def cmd_status(h: ModuleType, a) -> None:
    root, repos, chosen = h.scoped_repos(a)
    cfg = load_wake_config(h, root)
    gate_label, gate_column = h.gate_settings(a)
    now = parse_now(h, getattr(a, "now", None))
    trust = TrustCache(h)
    local_state = read_local_state(root)

    leases: list[dict] = []
    followups: list[dict] = []
    errors: list[str] = []
    open_by_repo: dict[str, list[dict]] = {}

    for nwo in chosen:
        try:
            scanned = scan_repo(h, root, nwo, gate_label, gate_column, trust, now)
        except h.HqError as exc:
            msg = h.redact(f"{nwo}: {exc}")
            errors.append(msg)
            print(f"hq wake status: {msg}", file=sys.stderr)
            continue
        open_by_repo[nwo] = scanned["issues"]
        leases.extend(
            {k: v for k, v in lease.items() if k != "payload"}
            for lease in scanned["leases"]
        )
        followups.extend(
            {
                "repo": fu["repo"],
                "number": fu["number"],
                "state": fu["state"],
                "due_at": fu["due_at"],
                "due": fu["due"],
                "reason": fu["reason"],
                "issue_state": fu["issue_state"],
            }
            for fu in scanned["followups"]
        )

    hb_repo = instance_repo(h, root, repos)
    try:
        hb = read_heartbeat(h, hb_repo, open_by_repo.get(hb_repo) if hb_repo else None,
                            trust, local_state, cfg, now, gate_label)
    except h.HqError as exc:
        msg = h.redact(f"{hb_repo}: {exc}")
        errors.append(msg)
        print(f"hq wake status: {msg}", file=sys.stderr)
        hb = {"repo": hb_repo, "status": "unreadable", "error": msg}

    hb_out = {k: v for k, v in hb.items() if k != "comment_payload"}
    out = {
        "enabled": bool(cfg["enabled"]),
        "config": cfg,
        "local_state": local_state,
        "heartbeat": hb_out,
        "leases": leases,
        "followups": followups,
        "errors": errors,
    }
    if getattr(a, "json", False):
        print(json.dumps(h.redact_data(out), indent=2))
    else:
        lines = [
            f"hq wake: {'enabled' if cfg['enabled'] else 'disabled'}",
            f"heartbeat: {hb_out.get('status')}"
            + (f" (last wake: {hb_out.get('last_wake_at')}, failures: {hb_out.get('consecutive_failures', 0)})"
               if hb_out.get("last_wake_at") or hb_out.get("consecutive_failures") else ""),
            f"leases: {len(leases)} ({sum(1 for x in leases if x['expired'])} expired)",
        ]
        for lease in leases:
            tag = "expired" if lease["expired"] else "active"
            lock_note = " [locked]" if lease["locked"] else ""
            lines.append(f"  {lease['repo']}#{lease['number']}  {tag}  reclaims={lease['reclaims']}  expires={lease['expires_at']}{lock_note}")
        lines.append(f"followups: {len(followups)} ({sum(1 for x in followups if x['due'])} due)")
        for fu in followups:
            tag = "due" if fu["due"] else "pending"
            lines.append(f"  {fu['repo']}#{fu['number']}  {tag}  due={fu['due_at']}"
                         + (f"  {fu['reason']}" if fu["reason"] else ""))
        if errors:
            lines.append("errors:")
            lines.extend(f"  {e}" for e in errors)
        print(h.redact("\n".join(lines)))
    if errors:
        raise SystemExit(1)


def cmd_wake(h: ModuleType, a) -> None:
    if getattr(a, "wake_cmd", None) == "followup":
        cmd_followup(h, a)
        return
    if getattr(a, "wake_cmd", None) == "status":
        cmd_status(h, a)
        return

    root, repos, chosen = h.scoped_repos(a)
    cfg = load_wake_config(h, root)
    gate_label, gate_column = h.gate_settings(a)
    now = parse_now(h, getattr(a, "now", None))
    dry_run = bool(getattr(a, "dry_run", False))
    reclaim_only = bool(getattr(a, "reclaim_only", False))
    force = bool(getattr(a, "force", False))

    if not cfg["enabled"] and not force:
        out = {
            "status": "disabled",
            "enabled": False,
            "dry_run": dry_run,
            "reclaim_only": reclaim_only,
            "reclaimed": [],
            "escalated": [],
            "followups_cancelled": [],
            "claimed": None,
            "skipped": [],
            "refused": [],
            "errors": [],
        }
        if getattr(a, "json", False):
            print(json.dumps(out, indent=2))
        else:
            print("hq wake: disabled (set wake.enabled: true in hq.yml or pass --force)")
        return

    lease_minutes = int(cfg["lease_minutes"]) if getattr(a, "lease_minutes", None) is None else int(a.lease_minutes)
    if lease_minutes < 1:
        raise h.HqError("--lease-minutes must be a positive integer")
    env_renew = os.environ.get("HQ_WAKE_RENEW_SECONDS")
    if getattr(a, "renew_seconds", None) is not None:
        renew_seconds = float(a.renew_seconds)
    elif env_renew:
        renew_seconds = float(env_renew)
    else:
        renew_seconds = max(1.0, lease_minutes * 60.0 / 3.0)
    if renew_seconds <= 0:
        raise h.HqError("--renew-seconds must be positive")

    trust = TrustCache(h)
    hb_repo = instance_repo(h, root, repos)

    all_leases: list[dict] = []
    other_active_leases: list[dict] = []
    all_followups: list[dict] = []
    refused: list[dict] = []
    refused_seen: set[tuple[str, int, str]] = set()
    errors: list[str] = []
    failed_repos: set[str] = set()
    open_by_repo: dict[str, list[dict]] = {}
    scanned_by_repo: dict[str, dict] = {}

    # Serialize admission, factory capacity check, live recheck, and lease claim on host wakes
    # so concurrent `hq wake` invocations cannot claim the same issue or exceed max_active.
    lock_cm = contextlib.nullcontext() if (reclaim_only or dry_run) else wake_admission_lock(root)
    pending_claim: dict | None = None
    claimed: dict | None = None
    dry_policy: dict | None = None
    wake_status = "idle"
    conduct_failed = False
    hb_alert = False
    hb: dict[str, object] = {"repo": hb_repo, "status": "uninitialized"}
    paused_before = False
    prev_failures = 0
    max_failures = int(cfg["max_consecutive_failures"])

    with lock_cm:
        local_state = read_local_state(root)

        for nwo in chosen:
            try:
                scanned = scan_repo(h, root, nwo, gate_label, gate_column, trust, now)
            except h.HqError as exc:
                failed_repos.add(nwo)
                msg = h.redact(f"{nwo}: {exc}")
                errors.append(msg)
                print(f"hq wake: {msg}", file=sys.stderr)
                continue
            scanned_by_repo[nwo] = scanned
            open_by_repo[nwo] = scanned["issues"]
            all_leases.extend(scanned["leases"])
            all_followups.extend(scanned["followups"])
            for item in scanned["refused"]:
                _add_refusal(
                    refused, refused_seen,
                    item["repo"], item["number"], item["kind"], item["reason"], item.get("detail"),
                )

        # For host wakes filtered by --repo, still count active leases across the rest of the factory.
        if not reclaim_only:
            chosen_set = set(chosen)
            for nwo in repos:
                if nwo in chosen_set:
                    continue
                try:
                    scanned = scan_repo(h, root, nwo, gate_label, gate_column, trust, now)
                except h.HqError as exc:
                    failed_repos.add(nwo)
                    msg = h.redact(f"{nwo}: {exc}")
                    errors.append(msg)
                    print(f"hq wake: {msg}", file=sys.stderr)
                    continue
                scanned_by_repo[nwo] = scanned
                open_by_repo[nwo] = scanned["issues"]
                other_active_leases.extend(
                    lease for lease in scanned["leases"] if not lease["expired"] or lease["locked"]
                )

        # Step 1: Reclaim / escalate expired leases.
        active_leases, reclaimed, escalated, skipped = reclaim_expired_leases(
            h, root, all_leases, cfg, gate_label, trust, now, dry_run, getattr(a, "hq", None),
        )

        # Step 2: Cancel invalid follow-ups (closed / needs-human) and find due follow-ups.
        due_followups, followups_cancelled, fu_refused = process_followups(
            h, all_followups, gate_label, now, dry_run,
        )
        for item in fu_refused:
            _add_refusal(
                refused, refused_seen,
                item["repo"], item["number"], item["kind"], item["reason"], item.get("detail"),
            )

        # Step 3: Read heartbeat state (skip if the instance repo already failed to read).
        if hb_repo and hb_repo not in failed_repos:
            try:
                hb = read_heartbeat(h, hb_repo, open_by_repo.get(hb_repo), trust, local_state, cfg, now, gate_label)
            except h.HqError as exc:
                msg = h.redact(f"{hb_repo} heartbeat: {exc}")
                errors.append(msg)
                print(f"hq wake: {msg}", file=sys.stderr)

        # Step 4: Reclaim-only mode checks heartbeat health and exits without claiming/launching.
        if reclaim_only:
            if hb.get("overdue") or hb.get("paused"):
                hb_alert = True
                try:
                    hb = alert_heartbeat(h, hb_repo, hb, gate_label, now, dry_run)
                except h.HqError as exc:
                    msg = h.redact(f"{hb_repo} heartbeat alert: {exc}")
                    errors.append(msg)
                    print(f"hq wake: {msg}", file=sys.stderr)
                reason = "paused" if hb.get("paused") else "overdue"
                print(f"hq wake: heartbeat {reason} on {hb_repo}#{hb.get('issue_number')}", file=sys.stderr)
            status = "heartbeat_alert" if hb_alert else ("error" if errors else "ok")
            out = {
                "status": status,
                "enabled": bool(cfg["enabled"]),
                "dry_run": dry_run,
                "reclaim_only": True,
                "reclaimed": reclaimed,
                "escalated": escalated,
                "followups_cancelled": followups_cancelled,
                "claimed": None,
                "skipped": skipped,
                "refused": refused,
                "heartbeat": {k: v for k, v in hb.items() if k != "comment_payload"},
                "errors": errors,
            }
            _emit_wake_result(h, out, getattr(a, "json", False))
            if errors or hb_alert:
                raise SystemExit(1)
            return

        # Step 5: Host wake — check consecutive-failure pause, factory capacity, and candidate ranking.
        prev_failures = max(int(local_state.get("consecutive_failures") or 0), int(hb.get("consecutive_failures") or 0))
        paused_before = (prev_failures >= max_failures or bool(local_state.get("paused")) or bool(hb.get("paused"))) and not force
        factory_active = len(active_leases) + len(other_active_leases)

        if paused_before:
            wake_status = "paused"
            skipped.append({"action": "claim", "reason": "paused", "consecutive_failures": prev_failures})
        elif failed_repos:
            wake_status = "error"
            skipped.append({"action": "claim", "reason": "capacity_unknown", "failed_repos": sorted(failed_repos)})
        elif factory_active >= int(cfg["max_active"]):
            wake_status = "at_capacity"
            skipped.append({"action": "claim", "reason": "at_capacity", "active": factory_active,
                            "max_active": int(cfg["max_active"])})
        else:
            ctx = DispatchContext(
                h,
                repos,
                open_issues_by_repo={r: sc["open_issues"] for r, sc in scanned_by_repo.items()},
                comments_by_repo={r: sc["by_issue_comments"] for r, sc in scanned_by_repo.items()},
            )
            eligible_followups: list[dict] = []
            eligible_ready: list[dict] = []
            due_followup_keys: set[tuple[str, int]] = set()
            cancelled_keys = {(c["repo"].casefold(), int(c["number"])) for c in followups_cancelled}

            for cand in due_followups:
                nwo, num = cand["repo"], int(cand["number"])
                due_followup_keys.add((nwo.casefold(), num))
                sc = scanned_by_repo.get(nwo)
                issue = cand.get("issue") or (sc["open_issues"].get(num) if sc else None)
                if issue is None:
                    _add_refusal(refused, refused_seen, nwo, num, "issue", "issue_missing", "follow-up issue not found")
                    continue
                try:
                    reason, detail = check_dispatch_eligibility(
                        h,
                        root,
                        nwo,
                        issue,
                        repos=repos,
                        gate_label=gate_label,
                        comments=cand.get("comments") or (sc["by_issue_comments"].get(num, []) if sc else []),
                        open_pulls=sc["pulls"] if sc else [],
                        trust=trust,
                        now=now,
                        ctx=ctx,
                        live=False,
                    )
                except h.HqError as exc:
                    msg = h.redact(f"{nwo}#{num} dispatch check: {exc}")
                    errors.append(msg)
                    print(f"hq wake: {msg}", file=sys.stderr)
                    continue
                if reason is not None:
                    _add_refusal(refused, refused_seen, nwo, num, "issue", reason, detail)
                    continue
                eligible_followups.append(cand)

            for nwo in chosen:
                sc = scanned_by_repo.get(nwo)
                if not sc:
                    continue
                issues = sc["issues"]
                pulls = sc["pulls"]
                by_comments = sc["by_issue_comments"]
                top_order = max(5, len(issues))
                for issue in issues:
                    num = int(issue["number"])
                    if issue.get("title") == HEARTBEAT_TITLE:
                        continue
                    key = (nwo.casefold(), num)
                    if key in due_followup_keys or key in cancelled_keys:
                        continue
                    labels = set(h.label_names(issue))
                    issue_comments = by_comments.get(num, [])
                    # Pure active-lease issues without ready-for-agent are already tracked in `leases`.
                    if (ACTIVE_LABELS & labels) and "ready-for-agent" not in labels:
                        continue
                    has_spec = any(parse_spec_comment(c.get("body") or "") is not None for c in issue_comments)
                    inspectable = bool(
                        (labels & INSPECT_LABELS)
                        or gate_label in labels
                        or any(lbl.startswith("gate:") for lbl in labels)
                        or has_spec
                    )
                    if not inspectable:
                        continue
                    try:
                        reason, detail = check_dispatch_eligibility(
                            h,
                            root,
                            nwo,
                            issue,
                            repos=repos,
                            gate_label=gate_label,
                            comments=issue_comments,
                            open_pulls=pulls,
                            trust=trust,
                            now=now,
                            ctx=ctx,
                            live=False,
                        )
                    except h.HqError as exc:
                        msg = h.redact(f"{nwo}#{num} dispatch check: {exc}")
                        errors.append(msg)
                        print(f"hq wake: {msg}", file=sys.stderr)
                        continue
                    if reason is not None:
                        _add_refusal(refused, refused_seen, nwo, num, "issue", reason, detail)
                        continue
                    eligible_ready.append({
                        "repo": nwo,
                        "number": num,
                        "title": issue.get("title") or "",
                        "source": "ready",
                        "order": h.issue_order(issue.get("body") or "", top_order),
                    })

            repo_rank = {r: i for i, r in enumerate(repos)}
            eligible_followups.sort(
                key=lambda c: (str(c.get("due_at") or ""), repo_rank.get(c["repo"], 999), c["number"]),
            )
            eligible_ready.sort(
                key=lambda c: (c.get("order") is None, c.get("order") or 0,
                               repo_rank.get(c["repo"], 999), c["number"]),
            )
            ordered_candidates = [*eligible_followups, *eligible_ready]

            if dry_run:
                if ordered_candidates:
                    cand = ordered_candidates[0]
                    policy_ev = None
                    try:
                        checkout = h.find_checkout(root, cand["repo"])
                        h.org.enforce_run_owner(h, checkout, cand["number"], root, h.org.resolve(h, root, getattr(a, "hq", None)))
                        existing_wt = h.compat._existing_worktree(h, checkout, cand["number"])
                        pinned_cfg = h.policy.pinned_jflow_config_for_worktree(h, existing_wt, cand["number"])
                        policy_ev = h.policy.evaluate_launch(
                            h, root, repo=cand["repo"], number=cand["number"],
                            checkout=checkout, worktree=existing_wt,
                            explicit_hq=getattr(a, "hq", None),
                            explicit_conductor=getattr(a, "conductor", None),
                            explicit_config=getattr(a, "config", None),
                            explicit_jflow=getattr(a, "jflow", None),
                            jflow_config_override=pinned_cfg,
                            roster=h.load_valid_roster(root),
                            need_hq_checkout=True, apply_saved_ceiling=existing_wt is not None,
                        )
                    except (h.HqError, h.policy.PolicyDenied) as exc:
                        msg = h.compat.redact_text(h, f"{cand['repo']}#{cand['number']} policy: {exc}")
                        errors.append(msg)
                        _add_refusal(
                            refused, refused_seen,
                            cand["repo"], cand["number"], "issue", "policy_denied", str(exc),
                        )
                        wake_status = "error"
                    else:
                        dry_policy = policy_ev
                        if not policy_ev["allowed"]:
                            first = (policy_ev.get("denials") or [{}])[0]
                            detail = str(first.get("reason") or "disallowed by effective data rules")
                            _add_refusal(
                                refused, refused_seen,
                                cand["repo"], cand["number"], "issue", "policy_denied", detail,
                            )
                            errors.append(h.compat.redact_text(
                                h, f"{cand['repo']}#{cand['number']} policy: policy denied ({first.get('capability', 'policy')}): {detail}",
                            ))
                            wake_status = "error"
                        else:
                            claimed = {
                                "repo": cand["repo"],
                                "number": cand["number"],
                                "source": cand["source"],
                                "planned": True,
                            }
                            wake_status = "dry_run"
            else:
                for cand in ordered_candidates:
                    try:
                        refusal, detail, live_issue, lease_marker, fu_marker = _live_recheck_candidate(
                            h, root, cand, repos, gate_label, trust, now, ctx,
                        )
                    except h.HqError as exc:
                        msg = h.redact(f"{cand['repo']}#{cand['number']} recheck: {exc}")
                        errors.append(msg)
                        print(f"hq wake: {msg}", file=sys.stderr)
                        continue
                    if refusal is not None or live_issue is None:
                        _add_refusal(
                            refused, refused_seen,
                            cand["repo"], cand["number"], "issue", refusal or "recheck_failed", detail,
                        )
                        continue
                    try:
                        checkout = h.find_checkout(root, cand["repo"])
                        hq = h.org.resolve(h, root, getattr(a, "hq", None))
                        h.org.enforce_run_owner(h, checkout, cand["number"], root, hq)
                        h.compat.preflight_wake(
                            h, checkout, cand["repo"], cand["number"],
                            explicit_conductor=getattr(a, "conductor", None),
                            explicit_jflow=getattr(a, "jflow", None),
                            root=root,
                            explicit_config=getattr(a, "config", None),
                            explicit_hq=getattr(a, "hq", None),
                            roster=h.load_valid_roster(root),
                        )
                        # hq conduct would refuse an unconfirmed checkout after the claim
                        h.vault.plan(h, root, h.org.enforce(h, root, getattr(a, "hq", None)), cand["repo"], getattr(a, "hq", None))
                        h.org.enforce_run_owner(h, checkout, cand["number"], root, hq)  # again after the probes
                    except h.org.NotOurs as exc:
                        _add_refusal(refused, refused_seen, cand["repo"], cand["number"], "issue", "run_owner", str(exc))
                        continue
                    except h.policy.PolicyDenied as exc:
                        conduct_failed = True
                        _add_refusal(
                            refused, refused_seen,
                            cand["repo"], cand["number"], "issue", "policy_denied", str(exc),
                        )
                        msg = h.compat.redact_text(h, f"{cand['repo']}#{cand['number']} policy: {exc}")
                        errors.append(msg)
                        print(f"hq wake: {msg}", file=sys.stderr)
                        wake_status = "error"
                        break
                    except h.HqError as exc:
                        conduct_failed = True
                        msg = h.compat.redact_text(h, f"{cand['repo']}#{cand['number']} compatibility: {exc}")
                        errors.append(msg)
                        print(f"hq wake: {msg}", file=sys.stderr)
                        wake_status = "error"
                        break
                    try:
                        pending_claim = _claim_lease(
                            h, cand, live_issue, lease_marker, fu_marker, lease_minutes, now,
                        )
                    except h.HqError as exc:
                        conduct_failed = True
                        msg = h.redact(f"{cand['repo']}#{cand['number']} claim: {exc}")
                        errors.append(msg)
                        print(f"hq wake: {msg}", file=sys.stderr)
                        wake_status = "error"
                    break

    # Run `hq conduct` outside the admission lock so later wakes can observe the lease and skip cleanly.
    if pending_claim is not None:
        claimed = _run_conduct_with_lease(h, root, pending_claim, lease_minutes, renew_seconds, a)
        if claimed["exit_code"] not in (0, 2):
            conduct_failed = True
            msg = f"{claimed['repo']}#{claimed['number']}: hq conduct exited {claimed['exit_code']}"
            errors.append(msg)
            print(f"hq wake: {msg}", file=sys.stderr)
        wake_status = "error" if conduct_failed else "ran"

    # Best-effort cleanup of clean merged jflow/<N> worktrees across connected repos.
    if not dry_run:
        import worktrees

        exclude = {(claimed["repo"], claimed["number"])} if claimed else None
        worktrees.prune_best_effort(h, root, chosen, exclude=exclude, prefix="hq wake", explicit_hq=getattr(a, "hq", None))

    # Step 6: Update local .hq/wake-state.json and GitHub heartbeat issue (unless --dry-run).
    clean = not errors and not conduct_failed and not paused_before
    if not dry_run:
        with wake_admission_lock(root):
            latest_local = read_local_state(root)
            base_failures = prev_failures if paused_before else max(
                prev_failures, int(latest_local.get("consecutive_failures") or 0),
            )
            if paused_before:
                new_failures = prev_failures
                new_paused = True
            elif clean:
                new_failures = 0
                new_paused = False
            else:
                new_failures = base_failures + 1
                new_paused = new_failures >= max_failures
            new_state = {
                "v": 1,
                "last_wake_at": latest_local.get("last_wake_at") if paused_before else iso_utc(now),
                "last_success_at": iso_utc(now) if clean else latest_local.get("last_success_at"),
                "last_result": wake_status if not errors else "error",
                "last_error": h.redact("; ".join(errors)) if errors else None,
                "consecutive_failures": new_failures,
                "paused": new_paused,
                "last_target": f"{claimed['repo']}#{claimed['number']}" if claimed else latest_local.get("last_target"),
                "heartbeat_repo": hb_repo,
                "heartbeat_issue": hb.get("issue_number") or latest_local.get("heartbeat_issue"),
            }
            if hb_repo and hb_repo not in failed_repos and not paused_before:
                try:
                    # Always re-read heartbeat inside the lock so concurrent wakes share one heartbeat issue.
                    hb = read_heartbeat(h, hb_repo, None, trust, latest_local, cfg, now, gate_label)
                    hb = update_heartbeat_on_host_wake(h, hb_repo, hb, new_state, gate_label, clean)
                    new_state["heartbeat_issue"] = hb.get("issue_number")
                except h.HqError as exc:
                    msg = h.redact(f"{hb_repo} heartbeat update: {exc}")
                    errors.append(msg)
                    print(f"hq wake: {msg}", file=sys.stderr)
                    new_state["last_error"] = h.redact("; ".join(errors))
                    new_state["last_result"] = "error"
                    new_state["consecutive_failures"] = base_failures + 1
                    new_state["paused"] = new_state["consecutive_failures"] >= max_failures
            write_local_state(root, new_state)
            local_state = new_state

    if errors and wake_status not in ("paused", "error"):
        wake_status = "error"

    out = {
        "status": wake_status,
        "enabled": bool(cfg["enabled"]),
        "dry_run": dry_run,
        "reclaim_only": False,
        "reclaimed": reclaimed,
        "escalated": escalated,
        "followups_cancelled": followups_cancelled,
        "claimed": claimed,
        "skipped": skipped,
        "refused": refused,
        "heartbeat": {k: v for k, v in hb.items() if k != "comment_payload"},
        "local_state": local_state,
        "errors": errors,
        **({"policy": dry_policy} if dry_policy is not None else {}),
    }
    _emit_wake_result(h, out, getattr(a, "json", False))
    if errors or paused_before:
        raise SystemExit(1)


def _emit_wake_result(h: ModuleType, out: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(h.compat.redact_obj(h, out), indent=2))
        return
    lines = [f"hq wake: {out['status']}" + (" (dry-run)" if out.get("dry_run") else "")]
    lines.extend(
        f"  reclaimed {item['repo']}#{item['number']} -> {item['label']} (reclaims: {item['reclaims']})"
        for item in out.get("reclaimed") or []
    )
    lines.extend(
        f"  escalated {item['repo']}#{item['number']} -> {item['label']} (reclaims: {item['reclaims']})"
        for item in out.get("escalated") or []
    )
    lines.extend(
        f"  cancelled followup {item['repo']}#{item['number']} ({item['reason']})"
        for item in out.get("followups_cancelled") or []
    )
    claimed = out.get("claimed")
    if claimed:
        verb = "would claim" if claimed.get("planned") else "claimed"
        lines.append(f"  {verb} {claimed['repo']}#{claimed['number']} ({claimed['source']})")
    if isinstance(out.get("policy"), dict):
        lines.extend(f"  warning: {warn}" for warn in out["policy"].get("warnings") or [])
        lines.extend(
            f"  unsupported: {item['capability']}: {item['reason']}"
            for item in out["policy"].get("unsupported_restrictions") or []
        )
        lines.extend(h.policy.left_open(out["policy"]))
    for item in out.get("skipped") or []:
        ref = f"{item['repo']}#{item['number']} " if item.get("repo") else ""
        lines.append(f"  skipped {ref}({item['reason']})")
    for item in out.get("refused") or []:
        extra = f": {item['detail']}" if item.get("detail") else ""
        lines.append(f"  refused {item['repo']}#{item['number']} ({item['reason']}{extra})")
    lines.extend(f"  error: {err}" for err in out.get("errors") or [])
    print(h.compat.redact_text(h, "\n".join(lines)))
