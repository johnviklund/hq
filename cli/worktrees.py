"""`hq worktrees prune`: archive conductor logs and remove clean merged `jflow/<N>` linked worktrees (#257)."""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import wake

try:
    import fcntl
except ImportError:  # non-POSIX fallback
    fcntl = None

if TYPE_CHECKING:
    from types import ModuleType

JFLOW_BRANCH_RE = re.compile(r"^refs/heads/jflow/(\d+)$")
CONDUCT_LOCKS_DIR = "jflow-locks"
DEFAULT_START_REFS = frozenset({
    "HEAD",
    "main",
    "master",
    "refs/heads/main",
    "refs/heads/master",
    "origin/HEAD",
    "origin/main",
    "origin/master",
    "refs/remotes/origin/HEAD",
    "refs/remotes/origin/main",
    "refs/remotes/origin/master",
})


# ---------------------------------------------------------------- git helpers

def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)


def _has_ref(checkout: Path, ref: str) -> bool:
    return _git(checkout, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode == 0


def _is_ancestor(checkout: Path, commit: str, ref: str) -> bool:
    return _git(checkout, "merge-base", "--is-ancestor", commit, ref).returncode == 0


def _default_branch_refs(checkout: Path) -> tuple[str | None, str | None]:
    """(remote_default_ref, local_default_ref) for checkout."""
    remote_ref: str | None = None
    sym = _git(checkout, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    cand = sym.stdout.strip() if sym.returncode == 0 else ""
    if cand and _has_ref(checkout, cand):
        remote_ref = cand
    else:
        for ref in ("refs/remotes/origin/main", "refs/remotes/origin/master"):
            if _has_ref(checkout, ref):
                remote_ref = ref
                break

    local_ref: str | None = None
    local_candidates: list[str] = []
    if remote_ref and remote_ref.startswith("refs/remotes/origin/"):
        local_candidates.append(f"refs/heads/{remote_ref[len('refs/remotes/origin/'):]}")
    local_candidates.extend(["refs/heads/main", "refs/heads/master"])
    for ref in dict.fromkeys(local_candidates):
        if _has_ref(checkout, ref):
            local_ref = ref
            break
    return remote_ref, local_ref


def _list_linked_jflow_worktrees(checkout: Path) -> list[dict]:
    """Linked worktrees (never entry 0, the main checkout) whose branch matches `refs/heads/jflow/<N>`."""
    proc = _git(checkout, "worktree", "list", "--porcelain")
    if proc.returncode != 0:
        return []
    blocks = [b for b in proc.stdout.strip().split("\n\n") if b.strip()]
    out: list[dict] = []
    for block in blocks[1:]:
        entry: dict[str, str] = {}
        for line in block.splitlines():
            if " " in line:
                k, v = line.split(" ", 1)
                entry[k] = v
        branch_ref = entry.get("branch", "")
        m = JFLOW_BRANCH_RE.match(branch_ref)
        wt_str = entry.get("worktree", "")
        if not m or not wt_str:
            continue
        number = int(m[1])
        out.append({
            "number": number,
            "branch": f"jflow/{number}",
            "worktree": Path(wt_str),
            "head": entry.get("HEAD", "").strip(),
        })
    out.sort(key=lambda item: (item["number"], str(item["worktree"])))
    return out


def _worktree_status(wt: Path) -> tuple[bool, bool] | None:
    """(has_dirty_tracked, has_untracked), or None if `git status` fails."""
    proc = _git(wt, "status", "--porcelain=v1", "-z", "--untracked-files=normal")
    if proc.returncode != 0:
        return None
    dirty = False
    untracked = False
    parts = proc.stdout.split("\0")
    i = 0
    while i < len(parts):
        item = parts[i]
        i += 1
        if not item:
            continue
        xy = item[:2]
        if xy == "??":
            untracked = True
        else:
            dirty = True
            if "R" in xy or "C" in xy:
                i += 1  # rename/copy carries a second NUL-delimited path
    return dirty, untracked


def _git_path(cwd: Path, flag: str) -> Path | None:
    proc = _git(cwd, "rev-parse", "--path-format=absolute", flag)
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return Path(proc.stdout.strip())


# ---------------------------------------------------------------- safety guards

def _conduct_lock_path(common_dir: Path, number: int) -> Path:
    return common_dir / CONDUCT_LOCKS_DIR / f"{number}.lock"


def acquire_conduct_lock(checkout: Path, number: int) -> int | None:
    """Take a shared flock on `<common-git-dir>/jflow-locks/<number>.lock` to protect an active target from pruning."""
    if fcntl is None:
        return None
    common_dir = _git_path(checkout, "--git-common-dir")
    if common_dir is None:
        return None
    path = _conduct_lock_path(common_dir, number)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
    except BaseException:
        os.close(fd)
        raise
    return fd


def release_conduct_lock(fd: int | None) -> None:
    if fd is None:
        return
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


@contextlib.contextmanager
def hold_conduct_lock(checkout: Path, number: int):
    """Hold a shared conduct lock for `number` across worktree creation, pruning, and conductor execution."""
    fd = acquire_conduct_lock(checkout, number)
    try:
        yield
    finally:
        release_conduct_lock(fd)


def _is_conduct_lock_held(common_dir: Path, number: int) -> bool:
    if fcntl is None:
        return False
    path = _conduct_lock_path(common_dir, number)
    if not path.is_file():
        return False
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


@contextlib.contextmanager
def _try_prune_lock(common_dir: Path, number: int):
    """Acquire a non-blocking exclusive lock on `<common-git-dir>/jflow-locks/<number>.lock` before mutating."""
    if fcntl is None:
        yield True
        return
    path = _conduct_lock_path(common_dir, number)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    acquired = False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except BlockingIOError:
            acquired = False
        yield acquired
    finally:
        if acquired:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _has_live_conductor_lock(wt_git_dir: Path | None, common_dir: Path, number: int) -> bool:
    candidates = [common_dir / "jflow" / str(number) / "conductor.lock"]
    if wt_git_dir is not None:
        candidates.insert(0, wt_git_dir / "jflow" / str(number) / "conductor.lock")
    seen: set[Path] = set()
    for path in candidates:
        resolved = path.resolve() if path.exists() else path
        if resolved in seen:
            continue
        seen.add(resolved)
        if wake._is_flock_held(path):
            return True
    return False


def _has_live_lock(wt_git_dir: Path | None, common_dir: Path, number: int) -> bool:
    return _has_live_conductor_lock(wt_git_dir, common_dir, number) or _is_conduct_lock_held(common_dir, number)


def _has_unsynced_outbox(wt_git_dir: Path | None, common_dir: Path, number: int) -> bool:
    candidates = [common_dir / "jflow" / str(number) / "outbox.jsonl"]
    if wt_git_dir is not None:
        candidates.insert(0, wt_git_dir / "jflow" / str(number) / "outbox.jsonl")
    for path in candidates:
        if not path.is_file():
            continue
        try:
            if path.read_bytes().strip():
                return True
        except OSError:
            return True  # fail closed if outbox exists but cannot be read
    return False


def _pr_branch_info(pr: dict) -> tuple[str | None, str | None, bool, int | None]:
    head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
    ref = pr.get("headRefName") or head.get("ref")
    oid = pr.get("headRefOid") or head.get("sha")
    merged = bool(
        pr.get("merged_at")
        or pr.get("mergedAt")
        or pr.get("merged") is True
        or str(pr.get("state") or "").upper() == "MERGED"
    )
    num = pr.get("number")
    return (
        str(ref).strip() if isinstance(ref, str) and ref.strip() else None,
        str(oid).strip() if isinstance(oid, str) and oid.strip() else None,
        merged,
        int(num) if isinstance(num, int) else None,
    )


def _check_github_merged(
    h: ModuleType,
    nwo: str,
    branch: str,
    head_oid: str,
    gh_failed_repos: dict[str, str],
    warnings: list[str],
) -> tuple[str | None, tuple[str, str] | None]:
    """Check GitHub closed PRs for `branch`. Returns `(merged_via, skip)` where `skip` is `(reason, detail)`."""
    if nwo in gh_failed_repos:
        return None, ("github_unavailable", gh_failed_repos[nwo])
    owner = nwo.split("/", 1)[0]
    try:
        pulls = h.gh_paged(f"repos/{nwo}/pulls", "state=closed", f"head={owner}:{branch}", "per_page=100")
    except (h.HqError, OSError, ValueError) as exc:
        msg = h.redact(f"{nwo}: could not check GitHub pull requests: {exc}")
        gh_failed_repos[nwo] = msg
        warnings.append(msg)
        return None, ("github_unavailable", msg)

    merged_prs: list[tuple[str | None, int | None]] = []
    for pr in pulls:
        if not isinstance(pr, dict):
            continue
        ref, oid, merged, pr_num = _pr_branch_info(pr)
        if ref == branch and merged:
            if oid and oid == head_oid:
                return "github_pr", None
            merged_prs.append((oid, pr_num))

    if merged_prs:
        oid, pr_num = merged_prs[0]
        pr_label = f"PR #{pr_num}" if pr_num is not None else "merged pull request"
        oid_short = (oid or "unknown")[:12]
        return None, (
            "unpushed_commits",
            f"local HEAD {head_oid[:12]} does not match {pr_label} headRefOid {oid_short}",
        )
    return None, ("unmerged", f"branch {branch} is not merged into the default branch or a merged pull request")


# ---------------------------------------------------------------- log archiving

def _parse_ts(raw: object) -> float | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc).timestamp()


def _log_entry(raw_line: str) -> tuple[object, float | None, str]:
    text = raw_line.strip()
    try:
        obj = json.loads(text)
    except ValueError:
        return ("raw", text), None, text
    key = ("json", json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    ts = _parse_ts(obj.get("at")) if isinstance(obj, dict) else None
    return key, ts, text


def archive_conductor_log(src: Path, dst: Path) -> int:
    """Merge `src` into `dst` chronologically without losing or duplicating lines, writing atomically."""
    combined: list[tuple[float | None, int, str]] = []
    seen: set[object] = set()
    seq = 0
    for path in (dst, src):
        if not path.is_file():
            continue
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw.strip():
                continue
            key, ts, text = _log_entry(raw)
            if key in seen:
                continue
            seen.add(key)
            combined.append((ts, seq, text))
            seq += 1

    combined.sort(key=lambda item: (item[0] is None, item[0] if item[0] is not None else 0.0, item[1]))
    payload = "\n".join(text for _, _, text in combined) + ("\n" if combined else "")

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=dst.parent,
            prefix=".conductor.jsonl.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, dst)
        tmp_path = None
    finally:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink()
    return len(combined)


# ---------------------------------------------------------------- T3 Code protection

def _thread_worktree_path(item: dict) -> str | None:
    for key in ("worktreePath", "worktree_path"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    for nested_key in ("workspaceStrategy", "workspace"):
        nested = item.get(nested_key)
        if isinstance(nested, dict):
            for key in ("worktreePath", "worktree_path"):
                val = nested.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
    return None


def _open_t3_worktrees(
    h: ModuleType,
    root: Path,
    checkouts: list[Path],
    candidate_worktrees: list[Path],
    warnings: list[str],
) -> tuple[bool, set[str] | None, str | None]:
    """Return `(checked, protected_paths, error_msg)`.

    `checked=False, protected_paths=set()` when T3 Code is not configured.
    `checked=True, protected_paths=None` when T3 Code is configured but unreachable/signed out (fail closed).
    """
    from hq_web import chat, t3

    try:
        cfg = t3.settings(h, None, chat.read_factories_config(h))
    except (h.HqError, t3.T3Error) as exc:
        msg = h.redact(f"T3 Code configuration error (pruning skipped; pass --skip-t3 to override): {exc}")
        warnings.append(msg)
        return True, None, msg
    if cfg is None:
        return False, set(), None

    repo_roots = {str(root.resolve()), *(str(c.resolve()) for c in checkouts)}
    wt_roots = {str(w.resolve()) for w in candidate_worktrees}
    target_roots = repo_roots | wt_roots

    bridge = t3.Bridge(cfg, h.redact)
    protected: set[str] = set()
    try:
        projects = bridge._list_projects()
        matched: list[tuple[str, str]] = []
        for proj in projects:
            raw_root = t3._first(proj, "workspaceRoot", "cwd", "path")
            pid = t3._first(proj, "projectId", "id")
            if not raw_root or not pid:
                continue
            resolved_root = str(Path(str(raw_root)).resolve())
            if resolved_root in target_roots:
                matched.append((str(pid), resolved_root))

        for pid, proj_root in matched:
            cursor, seen_cursors = None, set()
            for _ in range(50):
                args: dict[str, object] = {
                    "environmentId": bridge.environment(),
                    "projectId": pid,
                    "limit": t3.LIST_LIMIT,
                }
                if cursor is not None:
                    args["cursor"] = cursor
                found = bridge.call("t3_thread_list", args)
                for item in found.get("threads") or []:
                    if not isinstance(item, dict) or not item.get("threadId"):
                        continue
                    if item.get("projectId") and str(item["projectId"]) != pid:
                        continue
                    if bool(item.get("settled")) and not t3._is_busy(item):
                        continue
                    wt_raw = _thread_worktree_path(item)
                    if wt_raw:
                        protected.add(str(Path(wt_raw).resolve()))
                    elif proj_root in wt_roots:
                        protected.add(proj_root)
                nxt = found.get("nextCursor")
                if nxt is None or nxt == "" or nxt in seen_cursors:
                    break
                seen_cursors.add(nxt)
                cursor = nxt
    except (t3.T3Error, h.HqError, OSError, ValueError) as exc:
        msg = h.redact(f"T3 Code check failed (pruning skipped; pass --skip-t3 to override): {exc}")
        warnings.append(msg)
        return True, None, msg

    return True, protected, None


def _is_unstarted_branch(checkout: Path, branch: str, default_ref: str | None) -> bool:
    """True when `branch` was created from a default branch ref and has never had a commit made on it."""
    proc = _git(checkout, "log", "-g", "--format=%gs", f"refs/heads/{branch}")
    if proc.returncode != 0:
        return False
    entries = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if len(entries) != 1:
        return False
    prefix = "branch: Created from "
    if not entries[0].startswith(prefix):
        return False
    start = entries[0][len(prefix):].strip()
    valid_starts = set(DEFAULT_START_REFS)
    if default_ref:
        valid_starts.add(default_ref)
        if default_ref.startswith("refs/remotes/"):
            valid_starts.add(default_ref[len("refs/remotes/"):])
        elif default_ref.startswith("refs/heads/"):
            valid_starts.add(default_ref[len("refs/heads/"):])
    return start in valid_starts


def _check_merged(
    h: ModuleType,
    nwo: str,
    checkout: Path,
    branch: str,
    head_oid: str,
    remote_default: str | None,
    local_default: str | None,
    gh_failed_repos: dict[str, str],
    warnings: list[str],
) -> tuple[str | None, tuple[str, str] | None]:
    default_ref = remote_default if remote_default is not None else local_default
    unstarted = _is_unstarted_branch(checkout, branch, default_ref)
    if default_ref and not unstarted and _is_ancestor(checkout, head_oid, default_ref):
        return "git_ancestor", None
    if unstarted:
        return None, ("unmerged", f"branch {branch} has no commits past its base branch")
    merged_via, skip = _check_github_merged(h, nwo, branch, head_oid, gh_failed_repos, warnings)
    if merged_via is not None:
        return merged_via, None
    reason, detail = skip or ("unmerged", "branch is not merged")
    if (
        reason == "unmerged"
        and remote_default is not None
        and local_default is not None
        and _is_ancestor(checkout, head_oid, local_default)
    ):
        reason = "unpushed_commits"
        detail = f"HEAD {head_oid[:12]} is in local {local_default} but not pushed to {remote_default}"
    return None, (reason, detail)


def _check_worktree_clean(
    wt: Path,
    common_dir: Path,
    number: int,
    branch: str,
    *,
    check_conduct_lock: bool,
) -> tuple[Path | None, str | None, tuple[str, str] | None]:
    """Verify worktree exists, is unlocked, clean, and still on `branch`.

    Returns `(wt_git_dir, head_oid, skip)` where `skip` is `(reason, detail)` when unsafe.
    """
    if not wt.is_dir():
        return None, None, ("missing_worktree", "worktree directory does not exist on disk")

    wt_git_dir = _git_path(wt, "--git-dir")
    if wt_git_dir is None:
        return None, None, ("git_status_failed", "could not resolve worktree git dir")

    locked = _has_live_lock(wt_git_dir, common_dir, number) if check_conduct_lock else \
        _has_live_conductor_lock(wt_git_dir, common_dir, number)
    if locked:
        return wt_git_dir, None, ("conductor_lock_active", "conductor.lock holds a live flock")

    if _has_unsynced_outbox(wt_git_dir, common_dir, number):
        return wt_git_dir, None, ("unsynced_outbox", "outbox.jsonl has unsynced writes")

    status = _worktree_status(wt)
    if status is None:
        return wt_git_dir, None, ("git_status_failed", "git status failed in worktree")
    has_dirty, has_untracked = status
    if has_dirty:
        return wt_git_dir, None, ("dirty", "worktree has modified tracked files")
    if has_untracked:
        return wt_git_dir, None, ("untracked_files", "worktree has untracked files")

    sym = _git(wt, "symbolic-ref", "--quiet", "HEAD")
    if sym.returncode != 0 or sym.stdout.strip() != f"refs/heads/{branch}":
        return wt_git_dir, None, ("unmerged", f"worktree is no longer checked out on {branch}")

    head_proc = _git(wt, "rev-parse", "HEAD")
    head_oid = head_proc.stdout.strip() if head_proc.returncode == 0 else ""
    if not head_oid:
        return wt_git_dir, None, ("unmerged", "could not resolve worktree HEAD commit")
    return wt_git_dir, head_oid, None

# ---------------------------------------------------------------- pruning engine

def _skip_record(repo: str, item: dict, reason: str, detail: str) -> dict:
    return {
        "repo": repo,
        "number": item["number"],
        "branch": item["branch"],
        "worktree": str(item["worktree"]),
        "head": item.get("head") or None,
        "reason": reason,
        "detail": detail,
    }


def _error_record(repo: str, item: dict, reason: str, error: str) -> dict:
    return {
        "repo": repo,
        "number": item["number"],
        "branch": item["branch"],
        "worktree": str(item["worktree"]),
        "head": item.get("head") or None,
        "reason": reason,
        "error": error,
    }


def prune_worktrees(
    h: ModuleType,
    root: Path,
    repos: list[str],
    *,
    dry_run: bool = False,
    skip_t3: bool = False,
    exclude: set[tuple[str, int]] | None = None,
) -> dict:
    """Scan linked `jflow/<N>` worktrees in `repos`, archive logs, and remove clean merged ones."""
    excluded = exclude or set()
    pruned: list[dict] = []
    planned: list[dict] = []
    skipped: list[dict] = []
    errors: list[dict] = []
    warnings: list[str] = []
    candidates: list[dict] = []
    checkouts: list[Path] = []
    gh_failed_repos: dict[str, str] = {}

    for nwo in repos:
        try:
            checkout = h.find_checkout(root, nwo)
        except h.HqError as exc:
            warnings.append(h.redact(f"{nwo}: {exc}"))
            continue
        checkouts.append(checkout)
        common_dir = _git_path(checkout, "--git-common-dir")
        if common_dir is None:
            warnings.append(f"{nwo}: could not resolve git common dir for {checkout}")
            continue

        worktrees = _list_linked_jflow_worktrees(checkout)
        if not worktrees:
            continue
        remote_default, local_default = _default_branch_refs(checkout)

        for item in worktrees:
            number = item["number"]
            if (nwo, number) in excluded:
                continue
            wt: Path = item["worktree"]
            wt_git_dir, head_oid, skip = _check_worktree_clean(
                wt, common_dir, number, item["branch"], check_conduct_lock=True,
            )
            if skip is not None or head_oid is None:
                reason, detail = skip or ("unmerged", "worktree check failed")
                skipped.append(_skip_record(nwo, item, reason, detail))
                continue
            item = {**item, "head": head_oid}

            merged_via, skip = _check_merged(
                h, nwo, checkout, item["branch"], head_oid, remote_default, local_default, gh_failed_repos, warnings,
            )
            if merged_via is None:
                reason, detail = skip or ("unmerged", "branch is not merged")
                skipped.append(_skip_record(nwo, item, reason, detail))
                continue

            candidates.append({
                "repo": nwo,
                "checkout": checkout,
                "common_dir": common_dir,
                "wt_git_dir": wt_git_dir,
                "item": item,
                "merged_via": merged_via,
            })

    t3_checked = False
    if candidates and not skip_t3:
        t3_checked, protected_t3, t3_err = _open_t3_worktrees(
            h,
            root,
            checkouts,
            [c["item"]["worktree"] for c in candidates],
            warnings,
        )
        if protected_t3 is None:
            t3_detail = t3_err or "T3 Code is configured but unreachable or signed out"
            skipped.extend(
                _skip_record(cand["repo"], cand["item"], "t3_unavailable", t3_detail)
                for cand in candidates
            )
            candidates = []
        elif protected_t3:
            remaining: list[dict] = []
            for cand in candidates:
                wt_resolved = str(cand["item"]["worktree"].resolve())
                if wt_resolved in protected_t3:
                    skipped.append(_skip_record(
                        cand["repo"],
                        cand["item"],
                        "open_t3_thread",
                        "worktree is referenced by an unsettled T3 Code thread",
                    ))
                else:
                    remaining.append(cand)
            candidates = remaining

    for cand in candidates:
        nwo = cand["repo"]
        checkout: Path = cand["checkout"]
        common_dir: Path = cand["common_dir"]
        wt_git_dir: Path | None = cand["wt_git_dir"]
        item = cand["item"]
        number: int = item["number"]
        branch: str = item["branch"]
        wt: Path = item["worktree"]
        dst_log = common_dir / "jflow" / str(number) / "conductor.jsonl"

        if dry_run:
            src_log = (wt_git_dir / "jflow" / str(number) / "conductor.jsonl") if wt_git_dir is not None else None
            planned.append({
                "repo": nwo,
                "number": number,
                "branch": branch,
                "worktree": str(wt),
                "head": item["head"],
                "merged_via": cand["merged_via"],
                "archive": str(dst_log) if (src_log is not None and src_log.is_file()) else None,
                "planned": True,
            })
            continue

        # Serialize against concurrent `hq conduct` / `hq web` / prune and revalidate everything under the lock.
        with _try_prune_lock(common_dir, number) as locked:
            if not locked:
                skipped.append(_skip_record(nwo, item, "conductor_lock_active", "conductor.lock holds a live flock"))
                continue

            fresh_git_dir, current_head, skip = _check_worktree_clean(
                wt, common_dir, number, branch, check_conduct_lock=False,
            )
            if skip is not None or current_head is None or fresh_git_dir is None:
                reason, detail = skip or ("unmerged", "worktree changed before removal")
                skipped.append(_skip_record(nwo, item, reason, detail))
                continue

            merged_via = cand["merged_via"]
            if current_head != item["head"] or merged_via == "git_ancestor":
                fresh_remote, fresh_local = _default_branch_refs(checkout)
                item = {**item, "head": current_head}
                merged_via, skip = _check_merged(
                    h, nwo, checkout, branch, current_head, fresh_remote, fresh_local, gh_failed_repos, warnings,
                )
                if merged_via is None:
                    reason, detail = skip or ("unmerged", "branch changed before removal")
                    skipped.append(_skip_record(nwo, item, reason, detail))
                    continue

            # Recompute conductor.jsonl presence under the lock so newly written logs are always archived.
            fresh_src_log = fresh_git_dir / "jflow" / str(number) / "conductor.jsonl"
            archived_lines = 0
            archive_path: str | None = None
            if fresh_src_log.is_file():
                try:
                    if fresh_src_log.resolve() != dst_log.resolve():
                        h.org.archive_record(h, fresh_src_log.parent, dst_log.parent)
                        archived_lines = archive_conductor_log(fresh_src_log, dst_log)
                    archive_path = str(dst_log)
                except OSError as exc:
                    errors.append(_error_record(
                        nwo, item, "archive_failed", h.redact(f"failed to archive conductor.jsonl to {dst_log}: {exc}"),
                    ))
                    continue

            rm_proc = _git(checkout, "worktree", "remove", str(wt))
            if rm_proc.returncode != 0:
                errors.append(_error_record(
                    nwo, item, "remove_worktree_failed",
                    h.redact((rm_proc.stderr or rm_proc.stdout).strip() or "git worktree remove failed"),
                ))
                continue

            ref_proc = _git(checkout, "rev-parse", "--verify", f"refs/heads/{branch}")
            if ref_proc.returncode != 0 or ref_proc.stdout.strip() != current_head:
                errors.append(_error_record(
                    nwo, item, "delete_branch_failed",
                    f"branch {branch} changed from {current_head[:12]} before deletion; kept ref intact",
                ))
                continue

            br_proc = _git(checkout, "branch", "-D", branch)
            if br_proc.returncode != 0:
                errors.append(_error_record(
                    nwo, item, "delete_branch_failed",
                    h.redact((br_proc.stderr or br_proc.stdout).strip() or f"git branch -D {branch} failed"),
                ))
                continue

            h.policy.clear_run_ceiling(h, checkout, nwo, number, worktree=wt)

            pruned.append({
                "repo": nwo,
                "number": number,
                "branch": branch,
                "worktree": str(wt),
                "head": item["head"],
                "merged_via": merged_via,
                "archive": archive_path,
                "archived_lines": archived_lines,
            })

    return h.redact_data({
        "dry_run": dry_run,
        "skip_t3": skip_t3,
        "t3_checked": t3_checked,
        "repos": list(repos),
        "pruned": pruned,
        "planned": planned,
        "skipped": skipped,
        "errors": errors,
        "warnings": warnings,
    })


def prune_best_effort(
    h: ModuleType,
    root: Path,
    repos: list[str],
    *,
    exclude: set[tuple[str, int]] | None = None,
    prefix: str = "hq",
) -> dict | None:
    """Automatic best-effort worktree prune for `hq conduct` and `hq wake`: warn on stderr, never fail."""
    try:
        result = prune_worktrees(h, root, repos, dry_run=False, skip_t3=False, exclude=exclude)
    except (h.HqError, OSError, subprocess.SubprocessError, ValueError) as exc:
        print(h.redact(f"{prefix}: worktree prune warning: {exc}"), file=sys.stderr)
        return None
    for warn in result.get("warnings") or []:
        print(h.redact(f"{prefix}: worktree prune warning: {warn}"), file=sys.stderr)
    for err in result.get("errors") or []:
        print(
            h.redact(f"{prefix}: worktree prune warning: {err['repo']}#{err['number']} ({err['reason']}): {err['error']}"),
            file=sys.stderr,
        )
    if result.get("pruned"):
        refs = ", ".join(f"{item['repo']}#{item['number']}" for item in result["pruned"])
        print(f"{prefix}: pruned merged worktrees: {refs}", file=sys.stderr)
    return result


# ---------------------------------------------------------------- CLI

def cmd_worktrees(h: ModuleType, a) -> None:
    if getattr(a, "worktrees_cmd", None) != "prune":
        raise h.HqError(f"unknown worktrees subcommand: {getattr(a, 'worktrees_cmd', None)}")
    root, _, chosen = h.scoped_repos(a)
    result = prune_worktrees(
        h,
        root,
        chosen,
        dry_run=bool(getattr(a, "dry_run", False)),
        skip_t3=bool(getattr(a, "skip_t3", False)),
    )
    for warn in result["warnings"]:
        print(h.redact(f"hq worktrees prune: warning: {warn}"), file=sys.stderr)
    if getattr(a, "json", False):
        print(json.dumps(result, indent=2))
        return
    lines = [
        *(
            f"would prune {item['repo']}#{item['number']} ({item['branch']}, {item['merged_via']}): {item['worktree']}"
            for item in result["planned"]
        ),
        *(
            f"pruned {item['repo']}#{item['number']} ({item['branch']}, {item['merged_via']}): {item['worktree']}"
            for item in result["pruned"]
        ),
        *(
            f"skipped {item['repo']}#{item['number']} ({item['reason']}): {item['detail']}"
            for item in result["skipped"]
        ),
        *(
            f"error {item['repo']}#{item['number']} ({item['reason']}): {item['error']}"
            for item in result["errors"]
        ),
    ]
    if not lines:
        lines.append("No linked jflow/<N> worktrees found.")
    print(h.redact("\n".join(lines)))
