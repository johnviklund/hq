"""Visibility, audience verification, and owner-only local ledgers for hq (#326).

Source and destination visibility and audience are verified before logging, staging, or writing.
Unknown visibility or audience always fails closed with generic diagnostics that never echo restricted
names, paths, text, commit SHAs, or URLs. Private decisions and sweep state for restricted sources
stay outside git under XDG_STATE_HOME with owner-only 0700/0600 permissions.
"""
from __future__ import annotations

import contextlib
import json
import os
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

DIR_MODE = 0o700
FILE_MODE = 0o600
LEDGER_DIR = "ledgers"
VALID_VISIBILITIES = ("public", "internal", "private")
READ_PERMISSIONS = ("admin", "maintain", "write", "triage", "read")
FAIL_CLOSED_MSG = "refused: source or destination visibility or audience could not be verified; nothing logged, staged, or written"


@dataclass(frozen=True)
class Scope:
    visibility: str  # "public", "internal", "private", "local-owner", "unknown"
    repo: str | None = None
    owner: str | None = None
    audience: frozenset[str] | None = None
    unknown_audience: bool = False
    path: Path | None = None


def _is_inside_git(path: Path) -> bool:
    """True when `path` or any of its parents holds a .git entry."""
    cur = path.expanduser().resolve()
    return any((p / ".git").exists() for p in (cur, *cur.parents))


def _enclosing_git_root(path: Path) -> Path | None:
    """The nearest parent directory (or path itself) holding a .git entry, else None."""
    cur = path.expanduser().resolve()
    for p in (cur, *cur.parents):
        if (p / ".git").exists():
            return p
    return None


def _check_owner_only(h: ModuleType, path: Path, *, is_dir: bool) -> None:
    """Fail closed when `path` is a symlink, owned by another user, or accessible to group/others."""
    try:
        st = os.lstat(path)
    except OSError as e:
        raise h.HqError("refused: local private ledger path is unreadable") from e
    if stat.S_ISLNK(st.st_mode):
        raise h.HqError("refused: local private ledger path must not be a symlink")
    if is_dir and not stat.S_ISDIR(st.st_mode):
        raise h.HqError("refused: local private ledger directory is not a directory")
    if not is_dir and not stat.S_ISREG(st.st_mode):
        raise h.HqError("refused: local private ledger file is not a regular file")
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        raise h.HqError("refused: local private ledger is not owned by the current user")
    if stat.S_IMODE(st.st_mode) & 0o077:
        want = "0700" if is_dir else "0600"
        raise h.HqError(f"refused: local private ledger permissions are wider than {want}")


def _parse_repo_visibility(data) -> tuple[str, frozenset[str] | None, bool]:
    """Extract (visibility, optional verified audience set, unknown_audience flag) from a GitHub repo JSON object."""
    if not isinstance(data, dict):
        return "unknown", None, False
    raw_vis = data.get("visibility")
    vis = raw_vis.strip().lower() if isinstance(raw_vis, str) else None
    priv = data.get("private")
    if vis is not None:
        if vis not in VALID_VISIBILITIES:
            return "unknown", None, False
        if vis == "public" and priv is True:
            return "unknown", None, False
        if vis in ("private", "internal") and priv is False:
            return "unknown", None, False
    elif isinstance(priv, bool):
        vis = "private" if priv else "public"
    else:
        return "unknown", None, False

    audience: frozenset[str] | None = None
    unknown_audience = False
    if "audience" in data:
        raw_aud = data["audience"]
        if isinstance(raw_aud, list) and raw_aud and all(isinstance(x, str) and x.strip() for x in raw_aud):
            audience = frozenset(x.strip().casefold() for x in raw_aud)
        else:
            unknown_audience = True
    return vis, audience, unknown_audience


def resolve_repo_scope(h: ModuleType, nwo: str, cache: dict) -> Scope:
    """Verify a GitHub owner/name repo's visibility via gh. Fails closed as 'unknown' on any error or missing field."""
    key = ("repo", nwo.casefold())
    if key in cache:
        return cache[key]
    owner = nwo.split("/", 1)[0].casefold() if "/" in nwo else None
    try:
        data = h.gh("api", f"repos/{nwo}", parse_json=True)
    except (h.HqError, OSError, ValueError, TypeError):
        scope = Scope(visibility="unknown", repo=nwo.casefold(), owner=owner)
        cache[key] = scope
        return scope
    vis, audience, unknown_audience = _parse_repo_visibility(data)
    scope = Scope(visibility=vis, repo=nwo.casefold(), owner=owner, audience=audience, unknown_audience=unknown_audience)
    cache[key] = scope
    return scope


def resolve_repo_audience(h: ModuleType, scope: Scope, cache: dict) -> frozenset[str] | None:
    """Verified collaborator login set for a non-public GitHub repo; None means unknown audience (fail closed)."""
    if scope.unknown_audience or not scope.repo:
        return None
    if scope.audience is not None:
        return scope.audience
    key = ("audience", scope.repo.casefold())
    if key in cache:
        return cache[key]
    try:
        users = h.gh_paged(f"repos/{scope.repo}/collaborators", "affiliation=all", "per_page=100")
    except (h.HqError, OSError, ValueError, TypeError):
        cache[key] = None
        return None
    if not isinstance(users, list) or not users:
        cache[key] = None
        return None
    logins = [u.get("login") for u in users if isinstance(u, dict)]
    if len(logins) != len(users) or not all(isinstance(x, str) and x.strip() for x in logins):
        cache[key] = None
        return None
    verified = frozenset(x.strip().casefold() for x in logins)
    cache[key] = verified
    return verified


def verify_checkout_origin(h: ModuleType, path: Path, expected_repo: str | None = None) -> tuple[str | None, bool]:
    """Return (origin_nwo, ok) for a checkout path without inheriting a parent directory's .git."""
    resolved = path.expanduser().resolve()
    if not (resolved / ".git").exists():
        return None, False
    origin = h.sibling_origin(resolved)
    if expected_repo is not None and (not origin or origin.casefold() != expected_repo.casefold()):
        return origin, False
    return origin, True


def resolve_checkout_scope(h: ModuleType, path: Path, cache: dict, *, expected_repo: str | None = None) -> Scope:
    """Resolve a local checkout's visibility and audience; mismatched or unmapped origins fail closed as unknown."""
    resolved = path.expanduser().resolve()
    origin, ok = verify_checkout_origin(h, resolved, expected_repo=expected_repo)
    if not ok or not origin:
        return Scope(visibility="unknown", repo=None, path=resolved)
    repo_scope = resolve_repo_scope(h, origin, cache)
    return Scope(
        visibility=repo_scope.visibility,
        repo=repo_scope.repo,
        owner=repo_scope.owner,
        audience=repo_scope.audience,
        unknown_audience=repo_scope.unknown_audience,
        path=resolved,
    )


def resolve_destination_scope(h: ModuleType, root: Path | None, cache: dict, *, log_path: Path | None = None) -> Scope:
    """Verify the destination's visibility and audience from git origin, GITHUB_REPOSITORY, or owner-only local path."""
    if root is not None:
        resolved = root.expanduser().resolve()
        origin = h.git_origin(resolved)
        gh_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
        if origin and gh_repo and origin.casefold() != gh_repo.casefold():
            return Scope(visibility="unknown", path=resolved)
        nwo = origin or (gh_repo if h.REPO_RE.fullmatch(gh_repo) else None)
        if not nwo:
            return Scope(visibility="unknown", path=resolved)
        repo_scope = resolve_repo_scope(h, nwo, cache)
        return Scope(
            visibility=repo_scope.visibility,
            repo=repo_scope.repo,
            owner=repo_scope.owner,
            audience=repo_scope.audience,
            unknown_audience=repo_scope.unknown_audience,
            path=resolved,
        )
    if log_path is not None:
        resolved = log_path.expanduser().resolve()
        git_root = _enclosing_git_root(resolved)
        if git_root is not None:
            return resolve_destination_scope(h, git_root, cache)
        parent = resolved.parent
        if parent.exists():
            try:
                _check_owner_only(h, parent, is_dir=True)
                if resolved.exists() or resolved.is_symlink():
                    _check_owner_only(h, resolved, is_dir=False)
                return Scope(visibility="local-owner", path=resolved)
            except h.HqError:
                return Scope(visibility="unknown", path=resolved)
        return Scope(visibility="unknown", path=resolved)
    return Scope(visibility="unknown")


def is_same_local_only(source: Scope, dest: Scope) -> bool:
    """True when source and destination are the exact same remote-less local dir, or both are non-git scratch dirs outside CI."""
    if os.environ.get("GITHUB_REPOSITORY") or os.environ.get("GITHUB_ACTIONS"):
        return False
    if source.path is None or dest.path is None or source.repo is not None or dest.repo is not None:
        return False
    src_p, dst_p = source.path.resolve(), dest.path.resolve()
    if src_p == dst_p:
        return True
    return not _is_inside_git(src_p) and not _is_inside_git(dst_p)


def classify_flow(h: ModuleType, source: Scope, dest: Scope, cache: dict) -> str:
    """Return 'permitted', 'restricted', or 'unknown' for flowing records from `source` to `dest`."""
    if is_same_local_only(source, dest):
        return "permitted"
    if source.visibility == "unknown" or dest.visibility == "unknown":
        return "unknown"
    if source.unknown_audience or dest.unknown_audience:
        return "unknown"
    if dest.visibility == "local-owner":
        return "permitted"
    if source.visibility == "public":
        return "permitted"
    if source.repo and dest.repo and source.repo.casefold() == dest.repo.casefold():
        return "permitted"
    if source.visibility in ("private", "internal"):
        src_aud = resolve_repo_audience(h, source, cache)
        if src_aud is None:
            return "unknown"
        if dest.visibility == "public":
            return "restricted"
        if dest.visibility == "internal":
            if source.visibility == "private":
                return "restricted"
            if source.owner and dest.owner:
                return "permitted" if source.owner == dest.owner else "restricted"
            return "unknown"
        if dest.visibility == "private":
            dst_aud = resolve_repo_audience(h, dest, cache)
            if dst_aud is None:
                return "unknown"
            return "permitted" if dst_aud <= src_aud else "restricted"
        return "unknown"
    return "unknown"


def is_member_repo(h: ModuleType, root: Path | None, nwo: str | None) -> bool:
    """True when `nwo` belongs to `root`'s current hq.yml repos or `root`'s own origin."""
    if root is None or not h.present(root / "hq.yml") or not nwo:
        return True
    members = {r.casefold() for r in h.connected_repos(root)}
    for own in (h.own_repo(root), h.git_origin(root)):
        if own:
            members.add(own.casefold())
    return nwo.casefold() in members


def private_ledger_dir(h: ModuleType, root: Path, *, create: bool = False) -> Path:
    """Owner-only (0700) directory outside git for this factory's private ledgers."""
    base = h.state_dir(LEDGER_DIR, create=False)
    folder = base / h.dream_state_stem(root)
    root_res = root.expanduser().resolve()
    folder_res = folder.expanduser().resolve()
    if folder_res == root_res or root_res in folder_res.parents or _is_inside_git(folder_res):
        raise h.HqError("refused: local private ledger path must sit outside git")
    if create:
        base.parent.mkdir(parents=True, exist_ok=True)
        if not base.exists() and not base.is_symlink():
            base.mkdir(mode=DIR_MODE)
            os.chmod(base, DIR_MODE)
        _check_owner_only(h, base, is_dir=True)
        if not folder.exists() and not folder.is_symlink():
            folder.mkdir(mode=DIR_MODE)
            os.chmod(folder, DIR_MODE)
        _check_owner_only(h, folder, is_dir=True)
    else:
        if base.exists() or base.is_symlink():
            _check_owner_only(h, base, is_dir=True)
        if folder.exists() or folder.is_symlink():
            _check_owner_only(h, folder, is_dir=True)
    return folder


def private_decisions_path(h: ModuleType, root: Path, *, create: bool = False) -> Path:
    return private_ledger_dir(h, root, create=create) / "decisions.jsonl"


def private_sweeps_path(h: ModuleType, root: Path, *, create: bool = False) -> Path:
    return private_ledger_dir(h, root, create=create) / "sweeps.jsonl"


def read_owner_only_jsonl(h: ModuleType, path: Path) -> list[dict]:
    """Read a 0600 owner-only JSONL ledger after verifying directory and file ownership and mode."""
    if not path.exists() and not path.is_symlink():
        if path.parent.exists() or path.parent.is_symlink():
            _check_owner_only(h, path.parent, is_dir=True)
        return []
    _check_owner_only(h, path.parent, is_dir=True)
    _check_owner_only(h, path, is_dir=False)
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        with contextlib.suppress(ValueError):
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
    return out


def append_owner_only_jsonl(h: ModuleType, path: Path, records: list[dict], *, id_fn) -> list[dict]:
    """Append redacted records with dedup into an owner-only 0600 file inside a 0700 directory outside git."""
    if not records:
        return []
    if _is_inside_git(path):
        raise h.HqError("refused: local private ledger path must sit outside git")
    _check_owner_only(h, path.parent, is_dir=True)
    existing = read_owner_only_jsonl(h, path) if (path.exists() or path.is_symlink()) else []
    seen = {id_fn(r) for r in existing}
    new = []
    for r in records:
        key = id_fn(r)
        if key not in seen:
            seen.add(key)
            new.append(h.redact_data(r))
    if not new:
        return []
    need_nl = False
    if path.exists():
        raw = path.read_bytes()
        need_nl = bool(raw) and not raw.endswith(b"\n")
    flags = os.O_CREAT | os.O_APPEND | os.O_WRONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(path), flags, FILE_MODE)
    try:
        os.fchmod(fd, FILE_MODE)
        payload = ("\n" if need_nl else "") + "".join(json.dumps(r) + "\n" for r in new)
        os.write(fd, payload.encode("utf-8"))
    finally:
        os.close(fd)
    return new


def read_private_sweep_state(h: ModuleType, root: Path | None) -> dict:
    """Owner-only local sweep state for restricted sources as {(repo, slug): entry}."""
    if root is None:
        return {}
    path = private_sweeps_path(h, root, create=False)
    state = {}
    for e in read_owner_only_jsonl(h, path):
        if isinstance(e.get("repo"), str) and isinstance(e.get("slug"), str):
            state[(e["repo"], e["slug"])] = e
    return state


def append_private_sweep_entry(h: ModuleType, root: Path, entry: dict) -> list[dict]:
    path = private_sweeps_path(h, root, create=True)
    return append_owner_only_jsonl(h, path, [entry], id_fn=lambda r: (r.get("repo"), r.get("slug")))


def viewer_login(h: ModuleType, cache: dict) -> str | None:
    """The verified GitHub login of the current local gh user, else None."""
    key = ("viewer",)
    if key in cache:
        return cache[key]
    try:
        data = h.gh("api", "user", parse_json=True)
    except (h.HqError, OSError, ValueError, TypeError):
        cache[key] = None
        return None
    login = data.get("login") if isinstance(data, dict) else None
    result = login.strip() if isinstance(login, str) and login.strip() else None
    cache[key] = result
    return result


def reader_has_repo_access(h: ModuleType, repo: str, login: str, cache: dict) -> bool:
    """True only when `login` is verified to have read or higher permission on `repo`."""
    key = ("access", repo.casefold(), login.casefold())
    if key in cache:
        return cache[key]
    scope = resolve_repo_scope(h, repo, cache)
    if scope.visibility == "unknown" or scope.unknown_audience:
        cache[key] = False
        return False
    if scope.visibility == "public":
        cache[key] = True
        return True
    if scope.audience is not None:
        ok = login.casefold() in scope.audience
        cache[key] = ok
        return ok
    try:
        perm = h.gh("api", f"repos/{repo}/collaborators/{login}/permission", parse_json=True)
    except (h.HqError, OSError, ValueError, TypeError):
        cache[key] = False
        return False
    ok = isinstance(perm, dict) and perm.get("permission") in READ_PERMISSIONS
    cache[key] = ok
    return ok


def route_decisions(
    h: ModuleType,
    root: Path | None,
    records: list[dict],
    *,
    log_path: Path | None = None,
    cache: dict | None = None,
    dry_run: bool = False,
) -> tuple[list[dict], list[dict]]:
    """Verify source and destination visibility/audience for every decision before writing.

    Returns (wider_written, private_written). Fails closed with HqError BEFORE any write if any
    source or destination has unknown visibility or audience.
    """
    if not records:
        return [], []
    cache = {} if cache is None else cache
    dest = resolve_destination_scope(h, root, cache, log_path=log_path)
    wider: list[dict] = []
    private_recs: list[dict] = []
    for rec in records:
        repo = str(rec.get("repo") or "")
        if h.REPO_RE.fullmatch(repo):
            src = resolve_repo_scope(h, repo, cache)
        elif root is not None and not h.git_origin(root) and repo == root.resolve().name:
            src = Scope(visibility="unknown", path=root.resolve())
        else:
            src = Scope(visibility="unknown")
        verdict = classify_flow(h, src, dest, cache)
        if verdict == "unknown":
            raise h.HqError(FAIL_CLOSED_MSG)
        if verdict == "permitted":
            wider.append(rec)
        else:
            if root is None:
                raise h.HqError("refused: cannot store restricted decision without a factory root for the local ledger")
            private_recs.append(rec)

    if dry_run:
        return wider, private_recs

    wider_added: list[dict] = []
    private_added: list[dict] = []
    if wider:
        dest_file = log_path if log_path is not None else (root / h.DECISIONS_LOG)
        if dest.visibility == "local-owner":
            wider_added = append_owner_only_jsonl(h, dest_file, wider, id_fn=lambda r: r["id"])
        else:
            wider_added = h.log_decisions(dest_file, wider)
    if private_recs:
        p_path = private_decisions_path(h, root, create=True)
        private_added = append_owner_only_jsonl(h, p_path, private_recs, id_fn=lambda r: r["id"])
    return wider_added, private_added


def _authorize_local_reader(
    h: ModuleType,
    root: Path,
    repos: list[str],
    cache: dict,
    *,
    reader: str | None = None,
) -> str:
    """Verify the actual local gh login, optional --actor match, instance ownership, and repo read access."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise h.HqError("unauthorized: private ledger reads are not permitted in wider CI environments")
    actual = viewer_login(h, cache)
    if not actual:
        raise h.HqError("unauthorized: could not verify local reader identity")
    if reader is not None and reader.strip() and reader.strip().casefold() != actual.casefold():
        raise h.HqError("unauthorized: requested actor does not match verified GitHub login")
    owners = h.instance_owners(root)
    if owners and actual.casefold() not in {o.casefold() for o in owners}:
        raise h.HqError("unauthorized: local reader is not an instance owner")
    checked: set[str] = set()
    for repo in repos:
        if not h.REPO_RE.fullmatch(repo):
            raise h.HqError("unauthorized: private decision has unverified repository identity")
        key = repo.casefold()
        if key not in checked:
            if not reader_has_repo_access(h, repo, actual, cache):
                raise h.HqError("unauthorized: local reader lacks access to private ledger")
            checked.add(key)
    return actual


def filter_tracked_decisions(
    h: ModuleType,
    root: Path,
    records: list[dict],
    cache: dict,
    *,
    check_membership: bool = True,
) -> list[dict]:
    """Filter tracked `scores/decisions.jsonl` records against current membership and verified scope."""
    if not records:
        return []
    dest = resolve_destination_scope(h, root, cache)
    local_only_root = (dest.repo is None and not h.git_origin(root)
                       and not os.environ.get("GITHUB_ACTIONS")
                       and not os.environ.get("GITHUB_REPOSITORY"))
    if not local_only_root and (dest.visibility == "unknown" or dest.unknown_audience):
        raise h.HqError(FAIL_CLOSED_MSG)
    effective_dest = Scope(visibility="public") if local_only_root else dest
    out: list[dict] = []
    seen: set[str] = set()
    for r in records:
        repo = str(r.get("repo") or "")
        if h.REPO_RE.fullmatch(repo):
            if check_membership and not is_member_repo(h, root, repo):
                continue
            src = resolve_repo_scope(h, repo, cache)
            verdict = classify_flow(h, src, effective_dest, cache)
        elif local_only_root and repo == root.resolve().name:
            verdict = "permitted"
        else:
            verdict = "unknown"
        if verdict == "unknown":
            raise h.HqError(FAIL_CLOSED_MSG)
        if verdict == "permitted":
            rid = r.get("id")
            if isinstance(rid, str):
                if rid in seen:
                    continue
                seen.add(rid)
            out.append(r)
    return out


def read_authorized_decisions(
    h: ModuleType,
    root: Path,
    *,
    include_private: bool = False,
    reader: str | None = None,
    audience_repo: str | None = None,
    cache: dict | None = None,
    check_membership: bool = True,
) -> list[dict]:
    """Read decisions permitted for the verified destination audience or authorized local reader, deduplicated by id.

    Fails closed (raises HqError) when visibility/audience is unknown, permissions are wider than 0700/0600,
    or the local reader is unauthorized.
    """
    cache = {} if cache is None else cache
    pub_path = root / h.DECISIONS_LOG
    pub_records = []
    for line in pub_path.read_text(encoding="utf-8", errors="replace").splitlines() if pub_path.is_file() else []:
        with contextlib.suppress(ValueError):
            r = json.loads(line)
            if isinstance(r, dict) and not h.decision_errors(r):
                pub_records.append(r)

    if audience_repo is not None:
        dest = resolve_repo_scope(h, audience_repo, cache)
        if dest.visibility == "unknown" or dest.unknown_audience:
            raise h.HqError(FAIL_CLOSED_MSG)
        if include_private or dest.visibility in ("private", "internal"):
            _authorize_local_reader(
                h, root, [audience_repo] if dest.visibility in ("private", "internal") else [],
                cache, reader=reader,
            )
        raw = list(pub_records)
        if include_private:
            p_path = private_decisions_path(h, root, create=False)
            raw += [r for r in read_owner_only_jsonl(h, p_path) if not h.decision_errors(r)]
        out, seen = [], set()
        for r in raw:
            repo = str(r.get("repo") or "")
            if check_membership and h.REPO_RE.fullmatch(repo) and not is_member_repo(h, root, repo):
                continue
            src = resolve_repo_scope(h, repo, cache) if h.REPO_RE.fullmatch(repo) else Scope(visibility="unknown")
            verdict = classify_flow(h, src, dest, cache)
            if verdict == "unknown":
                raise h.HqError(FAIL_CLOSED_MSG)
            if verdict == "permitted" and r["id"] not in seen:
                if src.visibility in ("private", "internal"):
                    _authorize_local_reader(h, root, [repo], cache, reader=reader)
                seen.add(r["id"])
                out.append(r)
        return out

    if include_private:
        filtered_pub = filter_tracked_decisions(h, root, pub_records, cache, check_membership=check_membership)
        p_path = private_decisions_path(h, root, create=False)
        priv_records = [r for r in read_owner_only_jsonl(h, p_path) if not h.decision_errors(r)]
        _authorize_local_reader(h, root, [str(r.get("repo") or "") for r in priv_records], cache, reader=reader)
        out, seen = [], set()
        for r in [*filtered_pub, *priv_records]:
            if r["id"] not in seen:
                seen.add(r["id"])
                out.append(r)
        return out

    # Wider / default read for `root`: filter to records permitted in `root`'s verified audience & membership.
    return filter_tracked_decisions(h, root, pub_records, cache, check_membership=check_membership)


def repo_key_to_scope(h: ModuleType, key: str, cache: dict, root: Path | None = None) -> Scope:
    """Resolve a scores.db `grp` or `repos.key` value (owner/name or local path) into a Scope."""
    text = str(key or "").strip()
    if h.REPO_RE.fullmatch(text) and not Path(text).expanduser().exists():
        return resolve_repo_scope(h, text, cache)
    p = Path(text).expanduser()
    if p.exists():
        return resolve_checkout_scope(h, p, cache)
    if root is not None and not h.git_origin(root) and text == str(root.resolve()):
        return Scope(visibility="unknown", path=root.resolve())
    return Scope(visibility="unknown")


def is_member_key(h: ModuleType, root: Path | None, key: str) -> bool:
    """is_member_repo for a scores.db `grp` or `repos.key`. A folder is a member by its origin, `root` by being itself."""
    if root is None or not h.present(root / "hq.yml") or h.REPO_RE.fullmatch(str(key)):
        return is_member_repo(h, root, str(key))
    path = Path(str(key))
    if path.resolve() == root.resolve():
        return True
    origin, _ = verify_checkout_origin(h, path)
    return origin is not None and is_member_repo(h, root, origin)


def filter_scores_for_destination(
    h: ModuleType,
    root: Path | None,
    rows: list[dict],
    repo_rows: list[dict],
    cache: dict,
    *,
    dest: Scope | None = None,
    offline: bool = False,
) -> tuple[list[dict], list[dict], int, int]:
    """Filter scores runs and repo rows against membership and verified destination visibility/audience, `offline`
    against membership alone.

    Returns (allowed_rows, allowed_repo_rows, restricted_sources_count, restricted_runs_count).
    Fails closed with HqError when visibility or audience is unknown.
    """
    if not rows and not repo_rows:
        return [], [], 0, 0
    keys = dict.fromkeys([*(r["key"] for r in repo_rows), *(r["grp"] for r in rows)])
    members = {key for key in keys if is_member_key(h, root, key)}
    rows, repo_rows = [r for r in rows if r["grp"] in members], [r for r in repo_rows if r["key"] in members]
    if offline:
        return rows, repo_rows, 0, 0
    dest_scope = dest if dest is not None else resolve_destination_scope(h, root, cache)
    local_only_root = (dest is None and root is not None and dest_scope.repo is None
                       and not h.git_origin(root)
                       and not os.environ.get("GITHUB_ACTIONS")
                       and not os.environ.get("GITHUB_REPOSITORY"))
    if not local_only_root and (dest_scope.visibility == "unknown" or dest_scope.unknown_audience):
        raise h.HqError(FAIL_CLOSED_MSG)
    verdicts: dict[str, str] = {}
    for key in (k for k in keys if k in members):
        src = repo_key_to_scope(h, key, cache, root=root)
        effective_dest = Scope(visibility="public") if (local_only_root and src.repo is not None) else dest_scope
        verdict = classify_flow(h, src, effective_dest, cache)
        if verdict == "unknown":
            raise h.HqError(FAIL_CLOSED_MSG)
        verdicts[key] = verdict
    allowed_repos = [r for r in repo_rows if verdicts[r["key"]] == "permitted"]
    allowed_rows = [r for r in rows if verdicts[r["grp"]] == "permitted"]
    restricted_keys = {k for k, v in verdicts.items() if v == "restricted"}
    restricted_runs = sum(1 for r in rows if r["grp"] in restricted_keys)
    return allowed_rows, allowed_repos, len(restricted_keys), restricted_runs


def verify_target_path_not_inherited(h: ModuleType, path: Path) -> bool:
    """True when `path` is a real git root of its own (or standalone non-git dir not nested inside a git repo)."""
    resolved = path.expanduser().resolve()
    if (resolved / ".git").exists():
        return True
    # A subdirectory inside a parent git checkout inherits that parent's repo and is rejected.
    r = subprocess.run(["git", "-C", str(resolved), "rev-parse", "--is-inside-work-tree"],
                       capture_output=True, text=True)
    return r.returncode != 0
