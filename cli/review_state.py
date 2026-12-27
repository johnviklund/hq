"""Read-only review-state assessment shared by `hq review-state` and `hq web` (#320).

Classifies a pull request or issue as `merged`, `ready_for_review`, `in_progress`, `blocked` or
`unknown` from live GitHub evidence, trusted default-branch JFlow `done_policy`, optional `hq.yml`
`repo_review` rules, local `<git-dir>/jflow/<id>/suites.json`, and read-only ProjectV2 board state.
Performs zero GitHub writes, zero git writes, and redacts all outputs. Standard library + PyYAML via
`hq`, Python 3.9+.
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

SCHEMA_VERSION = 1
DEFAULT_BOOKKEEPING = ("WORKLOG.md",)
REPO_REVIEW_KEYS = frozenset({
    "exact_head",
    "bookkeeping_paths",
    "required_suites",
    "required_checks",
    "after_draft_checks",
    "board",
})
BOARD_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]{0,38})/(\d+)$")
URL_TARGET_RE = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+)/(pull|issues)/(\d+)/?$")
SHORT_TARGET_RE = re.compile(r"^([\w.-]+(?:/[\w.-]+)?)#(\d+)$")
JFLOW_MARK_RE = re.compile(r"^<!-- jflow:(spec|accepted|notes|receipt|record) v1((?: [a-z]+=[\w.#-]+)*) -->\n?")
RECEIPT_HEAD_RE = re.compile(r"^# check-(\d+) @ ([0-9a-fA-F]{7,40})(?:[ \t]*\u00b7[ \t]*(\S+))?\b", re.M)
WRONG_VENDOR_RE = re.compile(r"\b(?:wrong[- ]vendor|same[- ]vendor)\b", re.I)

VENDOR_PREFIXES = (
    ("claude", "anthropic"),
    ("anthropic/", "anthropic"),
    ("gpt-", "openai"),
    ("o1", "openai"),
    ("o3", "openai"),
    ("o4", "openai"),
    ("codex", "openai"),
    ("openai/", "openai"),
    ("gemini", "google"),
    ("google/", "google"),
    ("grok", "xai"),
    ("xai/", "xai"),
)


# ---------------------------------------------------------------- hq.yml `repo_review` validation

def parse_board(h: ModuleType, value: object, where: str = "--board") -> tuple[str, int]:
    """Validate and parse OWNER/NUMBER into (owner, project_number)."""
    if not isinstance(value, str):
        raise h.HqError(f"{where} must be OWNER/NUMBER, got {type(value).__name__}")
    raw = value.strip()
    m = BOARD_RE.fullmatch(raw)
    if not m or int(m.group(2)) < 1 or h.SECRET_RE.search(raw):
        raise h.HqError(f"{where} must be OWNER/NUMBER with a positive project number, got {h.redact(raw)!r}")
    return m.group(1), int(m.group(2))


def _valid_relative_path(path_str: str) -> bool:
    if not path_str or not path_str.strip() or "\n" in path_str or "\r" in path_str:
        return False
    if path_str.startswith(("/", "~", "\\")):
        return False
    return ".." not in Path(path_str).parts


def _check_string_list(h: ModuleType, value: object, where: str) -> list[str]:
    if not isinstance(value, list):
        return [f"{where} must be a list of non-empty strings"]
    errors: list[str] = []
    seen: set[str] = set()
    for i, item in enumerate(value):
        if not isinstance(item, str) or not item.strip() or item.splitlines() != [item]:
            errors.append(f"{where}[{i}] must be a single non-empty line")
            continue
        if h.SECRET_RE.search(item):
            errors.append(f"{where}[{i}] looks like a secret")
            continue
        norm = item.strip()
        if norm in seen:
            errors.append(f"{where} lists {h.redact(norm)!r} twice")
        else:
            seen.add(norm)
    return errors


def check_repo_review(h: ModuleType, data: dict) -> list[str]:
    """Validate optional `hq.yml` `repo_review` map keyed by connected `owner/name` repo."""
    raw = data.get("repo_review")
    if raw is None:
        return []
    if not isinstance(raw, dict):
        return ["hq.yml: repo_review must be a map keyed by connected owner/name repo"]
    repos = data.get("repos") if isinstance(data.get("repos"), list) else []
    connected = {r.casefold(): r for r in repos if isinstance(r, str)}
    errors: list[str] = []
    seen_repos: set[str] = set()
    for repo_key, entry in raw.items():
        if not isinstance(repo_key, str) or not h.REPO_RE.fullmatch(repo_key):
            errors.append(f"hq.yml: repo_review key {h.redact(str(repo_key))!r} must be owner/name")
            continue
        low = repo_key.casefold()
        if low in seen_repos:
            errors.append(f"hq.yml: repo_review lists {repo_key!r} twice")
            continue
        seen_repos.add(low)
        if low not in connected:
            errors.append(f"hq.yml: repo_review repo {repo_key!r} is not listed in hq.yml repos")
        where = f"hq.yml: repo_review.{repo_key}"
        if not isinstance(entry, dict) or not entry:
            errors.append(f"{where} must be a non-empty map")
            continue
        unknown = sorted(str(k) for k in entry if k not in REPO_REVIEW_KEYS)
        if unknown:
            errors.append(f"{where}: unknown key(s): {', '.join(unknown)}")
        if "exact_head" in entry and type(entry["exact_head"]) is not bool:
            errors.append(f"{where}.exact_head must be true or false")
        if "bookkeeping_paths" in entry:
            bp = entry["bookkeeping_paths"]
            if not isinstance(bp, list):
                errors.append(f"{where}.bookkeeping_paths must be a list of relative paths")
            else:
                seen_bp: set[str] = set()
                for i, p in enumerate(bp):
                    if not isinstance(p, str) or not _valid_relative_path(p) or h.SECRET_RE.search(p):
                        errors.append(f"{where}.bookkeeping_paths[{i}] must be a valid relative path")
                    elif p in seen_bp:
                        errors.append(f"{where}.bookkeeping_paths lists {p!r} twice")
                    else:
                        seen_bp.add(p)
        if entry.get("exact_head") is True and entry.get("bookkeeping_paths"):
            errors.append(f"{where}: cannot set both exact_head: true and non-empty bookkeeping_paths")
        if "required_suites" in entry:
            suites = entry["required_suites"]
            if not isinstance(suites, list):
                errors.append(f"{where}.required_suites must be a list of {{name, command?}} objects")
            else:
                seen_suites: set[str] = set()
                for i, s in enumerate(suites):
                    swhere = f"{where}.required_suites[{i}]"
                    if not isinstance(s, dict):
                        errors.append(f"{swhere} must be an object with name and optional command")
                        continue
                    extra = sorted(str(k) for k in s if k not in ("name", "command"))
                    if extra or "name" not in s:
                        errors.append(f"{swhere} must have name and optional command only")
                        continue
                    name = s.get("name")
                    if not isinstance(name, str) or not name.strip() or name.splitlines() != [name] or h.SECRET_RE.search(name):
                        errors.append(f"{swhere}.name must be a single non-empty line")
                    elif name in seen_suites:
                        errors.append(f"{where}.required_suites lists {name!r} twice")
                    else:
                        seen_suites.add(name)
                    if "command" in s and s["command"] is not None:
                        cmd = s["command"]
                        ok_str = isinstance(cmd, str) and bool(cmd.strip()) and cmd.splitlines() == [cmd] and not h.SECRET_RE.search(cmd)
                        ok_list = (
                            isinstance(cmd, list)
                            and bool(cmd)
                            and all(isinstance(x, str) and bool(x) and not h.SECRET_RE.search(x) for x in cmd)
                        )
                        if not (ok_str or ok_list):
                            errors.append(f"{swhere}.command must be a non-empty string or list of strings")
        for list_key in ("required_checks", "after_draft_checks"):
            if list_key in entry:
                errors.extend(_check_string_list(h, entry[list_key], f"{where}.{list_key}"))
        if "board" in entry:
            try:
                parse_board(h, entry["board"], f"{where}.board")
            except h.HqError as exc:
                errors.append(str(exc))
    return errors


def repo_review_map(h: ModuleType, root: Path | None) -> dict[str, dict]:
    """Return raw `repo_review` map from `hq.yml`, or `{}` when absent."""
    if root is None:
        return {}
    raw = h.load_instance(root).get("repo_review")
    return dict(raw) if isinstance(raw, dict) else {}


def _repo_review_entry(h: ModuleType, root: Path | None, repo: str) -> dict:
    for key, val in repo_review_map(h, root).items():
        if isinstance(key, str) and key.casefold() == repo.casefold() and isinstance(val, dict):
            return dict(val)
    return {}


# ---------------------------------------------------------------- read-only GitHub & git helpers

def _gh_paged(h: ModuleType, path: str, *fields: str, key: str | None = None) -> list:
    """Read all pages from a GitHub REST endpoint via `gh api -X GET --paginate --slurp`."""
    args = ["api", "-X", "GET", "--paginate", "--slurp", path]
    for f in fields:
        args += ["-f", f]
    raw = h.gh(*args, parse_json=True)
    pages = raw if isinstance(raw, list) else [raw]
    out: list = []
    for page in pages:
        if key and isinstance(page, dict):
            items = page.get(key)
            if isinstance(items, list):
                out.extend(items)
        elif isinstance(page, dict) and isinstance(page.get("items"), list):
            out.extend(page["items"])
        elif isinstance(page, list):
            out.extend(page)
        elif isinstance(page, dict) and not key:
            out.append(page)
    return out


def _gh_gql(h: ModuleType, query: str, **variables) -> dict:
    args = ["api", "graphql", "-f", f"query={query}"]
    for k, v in variables.items():
        if v is None:
            continue
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    resp = h.gh(*args, parse_json=True)
    if not isinstance(resp, dict):
        raise h.HqError("unexpected GraphQL response")
    if resp.get("errors"):
        msgs = "; ".join(str(e.get("message") or e) for e in resp["errors"] if e)
        raise h.HqError(f"GraphQL error: {msgs}")
    return resp.get("data") or {}


def _git_out(repo_dir: Path, *args: str) -> tuple[int, str]:
    p = subprocess.run(["git", "-C", str(repo_dir), *args], capture_output=True, text=True, errors="replace")
    return p.returncode, p.stdout


def _local_checkout(h: ModuleType, root: Path | None, repo: str) -> Path | None:
    if root is None:
        return None
    try:
        return h.find_checkout(root, repo)
    except h.HqError:
        return None


def _resolve_local_sha(checkout: Path | None, rev: str | None) -> str | None:
    if checkout is None or not rev:
        return None
    rc, out = _git_out(checkout, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
    return out.strip() if rc == 0 and out.strip() else None


def _sha_matches(full_head: str | None, candidate: str | None, checkout: Path | None = None) -> bool:
    if not full_head or not candidate:
        return False
    h_low = full_head.strip().lower()
    c_low = candidate.strip().lower()
    if h_low == c_low:
        return True
    if len(c_low) >= 7 and h_low.startswith(c_low):
        return True
    if len(h_low) >= 7 and c_low.startswith(h_low):
        return True
    if checkout is not None:
        rh = _resolve_local_sha(checkout, full_head)
        rc = _resolve_local_sha(checkout, candidate)
        if rh and rc and rh.lower() == rc.lower():
            return True
    return False


# ---------------------------------------------------------------- trusted policy resolution

def _trusted_default_branch(h: ModuleType, repo: str, pr: dict | None, checkout: Path | None) -> str:
    """Resolve the repository's trusted default branch, independent of a PR's target `base.ref`."""
    if isinstance(pr, dict):
        pr_def = ((pr.get("base") or {}).get("repo") or {}).get("default_branch")
        if isinstance(pr_def, str) and pr_def.strip():
            return pr_def.strip()
    try:
        repo_meta = h.gh("api", f"repos/{repo}", parse_json=True)
        if isinstance(repo_meta, dict):
            api_def = repo_meta.get("default_branch")
            if isinstance(api_def, str) and api_def.strip():
                return api_def.strip()
    except h.HqError:
        pass
    if checkout is not None:
        rc, out = _git_out(checkout, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
        if rc == 0 and out.strip():
            branch = out.strip()
            return branch.split("/", 1)[1] if "/" in branch else branch
        for candidate in ("main", "master"):
            for ref in (f"refs/remotes/origin/{candidate}", f"refs/heads/{candidate}"):
                rc_ref, _ = _git_out(checkout, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
                if rc_ref == 0:
                    return candidate
    return "main"


def _read_default_branch_jflow_config(
    h: ModuleType, repo: str, default_branch: str, checkout: Path | None,
) -> tuple[dict | None, str]:
    """Read `.jflow/config.json` from the repo's trusted default branch, NEVER from an unmerged PR or non-default target branch."""
    if checkout is not None:
        for ref in (f"refs/remotes/origin/{default_branch}", f"refs/heads/{default_branch}"):
            rc_ref, _ = _git_out(checkout, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
            if rc_ref != 0:
                continue
            rc_show, out = _git_out(checkout, "show", f"{ref}:.jflow/config.json")
            if rc_show == 0 and out.strip():
                try:
                    data = json.loads(out)
                except ValueError:
                    return None, "invalid_local"
                return (data if isinstance(data, dict) else None), f"git:{ref}"
            # The default branch ref exists locally and has no `.jflow/config.json`.
            return None, "absent"
    try:
        resp = h.gh("api", f"repos/{repo}/contents/.jflow/config.json?ref={default_branch}", parse_json=True)
    except h.HqError:
        return None, "unavailable"
    if isinstance(resp, dict) and isinstance(resp.get("content"), str):
        try:
            decoded = base64.b64decode(resp["content"]).decode("utf-8")
            data = json.loads(decoded)
        except (ValueError, UnicodeError):
            return None, "invalid_remote"
        return (data if isinstance(data, dict) else None), f"github:{default_branch}"
    return None, "absent"


def _read_branch_protection_checks(h: ModuleType, repo: str, base_ref: str) -> tuple[list[str], str]:
    """Read required status check names from branch protection if readable (never errors on 403/404)."""
    try:
        data = h.gh("api", f"repos/{repo}/branches/{base_ref}/protection/required_status_checks", parse_json=True)
    except h.HqError:
        return [], "unavailable"
    if not isinstance(data, dict):
        return [], "unavailable"
    names: list[str] = []
    seen: set[str] = set()
    for ctx in data.get("contexts") or []:
        if isinstance(ctx, str) and ctx.strip() and ctx.strip() not in seen:
            seen.add(ctx.strip())
            names.append(ctx.strip())
    for chk in data.get("checks") or []:
        if isinstance(chk, dict):
            ctx = chk.get("context")
            if isinstance(ctx, str) and ctx.strip() and ctx.strip() not in seen:
                seen.add(ctx.strip())
                names.append(ctx.strip())
    return names, "branch_protection"


def _effective_different_vendors(
    h: ModuleType, root: Path | None, jflow_cfg: dict | None, explicit_hq: str | None = None,
) -> bool:
    """Resolve `different_vendors` across HQ org.yml, factory roster.yml, and repo .jflow/config.json (stricter wins)."""
    if root is not None:
        try:
            hq_info = h.org.resolve(h, root, explicit_hq, need_checkout=False)
            if hq_info and hq_info["org"].get("different_vendors") is True:
                return True
        except h.HqError:
            pass
    values: list[bool] = []
    if root is not None and (root / "roster.yml").is_file():
        try:
            roster = h.load_roster(root)
            dv = roster.get("different_vendors")
            values.append(True if dv is None else bool(dv))
        except h.HqError:
            values.append(True)
    if isinstance(jflow_cfg, dict) and "different_vendors" in jflow_cfg and type(jflow_cfg["different_vendors"]) is bool:
        values.append(jflow_cfg["different_vendors"])
    if not values:
        return True
    return any(values)


def resolve_policy(
    h: ModuleType,
    root: Path | None,
    repo: str,
    base_ref: str,
    checkout: Path | None,
    *,
    default_branch: str | None = None,
    board_override: str | None = None,
    explicit_hq: str | None = None,
) -> tuple[dict, dict | None]:
    """Merge default-branch JFlow `done_policy`, `hq.yml` `repo_review`, and readable branch protection.

    Stricter rule wins:
    - `done_policy` is always read from the trusted default branch, never from an unmerged PR or non-default target branch.
    - `exact_head`: True beats False.
    - `bookkeeping_paths`: empty under `exact_head: true`; intersection when both set; else whichever sets it; default `["WORKLOG.md"]`.
    - `required_suites`: union by suite name.
    - `required_checks`: union of `repo_review.required_checks` and readable branch protection checks.
    - `after_draft_checks`: from `repo_review.after_draft_checks`.
    - `board`: `--board` / `?board=` override else `repo_review.<repo>.board`.
    """
    trusted_branch = default_branch or _trusted_default_branch(h, repo, None, checkout)
    jflow_cfg, dp_source = _read_default_branch_jflow_config(h, repo, trusted_branch, checkout)
    raw_dp = jflow_cfg.get("done_policy") if isinstance(jflow_cfg, dict) and isinstance(jflow_cfg.get("done_policy"), dict) else {}
    rr = _repo_review_entry(h, root, repo)
    bp_checks, bp_source = _read_branch_protection_checks(h, repo, base_ref)
    if trusted_branch != base_ref:
        def_bp_checks, def_bp_source = _read_branch_protection_checks(h, repo, trusted_branch)
        if def_bp_checks:
            bp_checks = list(dict.fromkeys([*bp_checks, *def_bp_checks]))
            bp_source = "branch_protection" if bp_source == "unavailable" else bp_source
        elif def_bp_source != "unavailable" and bp_source == "unavailable":
            bp_source = def_bp_source

    dp_exact = bool(raw_dp.get("exact_head", False))
    rr_exact = bool(rr.get("exact_head", False))
    exact_head = dp_exact or rr_exact

    if exact_head:
        bookkeeping_paths: list[str] = []
    else:
        dp_has_bp = isinstance(raw_dp.get("bookkeeping_paths"), list)
        rr_has_bp = isinstance(rr.get("bookkeeping_paths"), list)
        if dp_has_bp and rr_has_bp:
            rr_set = set(rr["bookkeeping_paths"])
            bookkeeping_paths = [p for p in raw_dp["bookkeeping_paths"] if isinstance(p, str) and p in rr_set]
        elif rr_has_bp:
            bookkeeping_paths = [p for p in rr["bookkeeping_paths"] if isinstance(p, str)]
        elif dp_has_bp:
            bookkeeping_paths = [p for p in raw_dp["bookkeeping_paths"] if isinstance(p, str)]
        else:
            bookkeeping_paths = list(DEFAULT_BOOKKEEPING)

    suites_by_name: dict[str, dict] = {}
    for entry in raw_dp.get("required_suites") or []:
        if isinstance(entry, dict) and isinstance(entry.get("name"), str):
            cmd = entry.get("command")
            suites_by_name[entry["name"]] = {
                "name": entry["name"],
                "command": list(cmd) if isinstance(cmd, list) else cmd,
                "source": "done_policy",
            }
    for entry in rr.get("required_suites") or []:
        if isinstance(entry, dict) and isinstance(entry.get("name"), str):
            name = entry["name"]
            cmd = entry.get("command")
            norm_cmd = list(cmd) if isinstance(cmd, list) else cmd
            if name in suites_by_name:
                if norm_cmd is not None and suites_by_name[name].get("command") is None:
                    suites_by_name[name]["command"] = norm_cmd
                suites_by_name[name]["source"] = "both"
            else:
                suites_by_name[name] = {
                    "name": name,
                    "command": norm_cmd,
                    "source": "repo_review",
                }
    required_suites = list(suites_by_name.values())

    req_checks: list[str] = []
    seen_checks: set[str] = set()
    for name in [*(rr.get("required_checks") or []), *bp_checks]:
        if isinstance(name, str) and name.strip() and name.strip() not in seen_checks:
            seen_checks.add(name.strip())
            req_checks.append(name.strip())

    after_draft: list[str] = []
    seen_ad: set[str] = set()
    for name in rr.get("after_draft_checks") or []:
        if isinstance(name, str) and name.strip() and name.strip() not in seen_ad:
            seen_ad.add(name.strip())
            after_draft.append(name.strip())

    board = board_override.strip() if isinstance(board_override, str) and board_override.strip() else rr.get("board")
    if board:
        parse_board(h, board, "board")

    policy_out = {
        "exact_head": exact_head,
        "bookkeeping_paths": bookkeeping_paths,
        "required_suites": required_suites,
        "required_checks": req_checks,
        "after_draft_checks": after_draft,
        "branch_protection_checks": bp_checks,
        "different_vendors": _effective_different_vendors(h, root, jflow_cfg, explicit_hq=explicit_hq),
        "board": board,
        "sources": {
            "default_branch": trusted_branch,
            "done_policy": dp_source,
            "repo_review": bool(rr),
            "branch_protection": bp_source,
        },
    }
    return policy_out, jflow_cfg


# ---------------------------------------------------------------- model -> vendor resolution

def _model_vendor_map(h: ModuleType, root: Path | None, jflow_cfg: dict | None) -> dict[str, str]:
    """Map known model ids (lowercased) to vendor names from harnesses, roster and repo config."""
    mapping: dict[str, str] = {}

    def register_seat(seat: object) -> None:
        seen_ids: set[int] = set()
        cur = seat
        while isinstance(cur, dict) and id(cur) not in seen_ids:
            seen_ids.add(id(cur))
            model, vendor = cur.get("model"), cur.get("vendor")
            if isinstance(model, str) and isinstance(vendor, str) and model.strip() and vendor.strip():
                mapping[model.strip().casefold()] = vendor.strip().casefold()
            for entry in cur.get("pool") or []:
                if isinstance(entry, dict):
                    em, ev = entry.get("model"), entry.get("vendor")
                    if isinstance(em, str) and isinstance(ev, str) and em.strip() and ev.strip():
                        mapping[em.strip().casefold()] = ev.strip().casefold()
            cur = cur.get("fallback")

    if root is not None:
        try:
            harnesses, _ = h.load_harnesses(root)
            for harness in harnesses.values():
                models = harness.get("models") if isinstance(harness, dict) else None
                if isinstance(models, dict):
                    for vendor, model_list in models.items():
                        for model in model_list or []:
                            if isinstance(model, str) and isinstance(vendor, str):
                                mapping[model.strip().casefold()] = vendor.strip().casefold()
        except h.HqError:
            pass
        if (root / "roster.yml").is_file():
            try:
                roster = h.load_roster(root)
                for seat in (roster.get("seats") or {}).values():
                    register_seat(seat)
                register_seat(roster.get("other_vendor"))
                for repo_entry in (roster.get("repos") or {}).values():
                    if isinstance(repo_entry, dict):
                        for seat in (repo_entry.get("seats") or {}).values():
                            register_seat(seat)
            except h.HqError:
                pass
    if isinstance(jflow_cfg, dict):
        for seat in (jflow_cfg.get("seats") or {}).values():
            register_seat(seat)
        register_seat(jflow_cfg.get("other_vendor"))
    return mapping


def _infer_vendor(model: str | None, explicit_vendor: str | None, model_map: dict[str, str]) -> str | None:
    if isinstance(explicit_vendor, str) and explicit_vendor.strip():
        return explicit_vendor.strip().casefold()
    if not isinstance(model, str) or not model.strip():
        return None
    low = model.strip().casefold()
    if low in model_map:
        return model_map[low]
    for prefix, vendor in VENDOR_PREFIXES:
        if low.startswith(prefix):
            return vendor
    return None


# ---------------------------------------------------------------- comment & receipt parsing

def _parse_attrs(attr_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in re.finditer(r"([a-z]+)=([\w.#-]+)", attr_str or ""):
        out[m.group(1)] = m.group(2)
    return out


def _section_bullets(text: str, heading: str) -> list[str]:
    m = re.search(rf"^## {re.escape(heading)}\s*$(.*?)(?=^## |\Z)", text or "", re.M | re.S)
    if not m:
        return []
    return [
        line.strip()
        for line in m.group(1).splitlines()
        if line.strip().startswith("- ") and not re.match(r"^- (?:none\.?|<none\b[^>]*>)\s*$", line.strip(), re.I)
    ]


def _parse_receipt_body(body: str) -> dict | None:
    m = RECEIPT_HEAD_RE.search(body or "")
    if not m:
        return None
    n = int(m.group(1))
    sha = m.group(2)
    verdicts: dict[int, str] = {}
    rows_count: dict[str, int] = {}
    for row_s, verdict in re.findall(r"^\|\s*(\d+)\s*\|\s*([A-Z]+)\s*\|", body, re.M):
        verdicts[int(row_s)] = verdict
        rows_count[verdict] = rows_count.get(verdict, 0) + 1
    defects_raw = _section_bullets(body, "Defects")
    edge_ids: set[str] = set()
    blocking_defects: list[str] = []
    all_defect_ids: list[str] = []
    for line in defects_raw:
        dm = re.match(r"^- (\d+)\.\s*(?:\[([^]]*)\]\s*)?", line)
        if dm:
            did, tag = dm.group(1), (dm.group(2) or "").strip().lower()
            all_defect_ids.append(did)
            if tag == "edge":
                edge_ids.add(did)
            else:
                blocking_defects.append(did)
        elif "carried from" not in line.lower():
            blocking_defects.append(line)
    maybes = _section_bullets(body, "Maybes")
    vendor_m = re.search(r"^(?:Checker\s+)?Vendor:\s*(\S+)", body, re.M | re.I)
    model_m = re.search(r"^(?:Checker\s+)?Model:\s*(\S+)", body, re.M | re.I)
    header_model = m.group(3).strip() if m.group(3) else None
    first_lines = "\n".join(body.strip().splitlines()[:4])
    return {
        "n": n,
        "sha": sha,
        "verdicts": verdicts,
        "rows": rows_count,
        "defects": len([d for d in defects_raw if "carried from" not in d.lower()]),
        "blocking_defect_ids": blocking_defects,
        "edge_ids": edge_ids,
        "maybes": len(maybes),
        "vendor": vendor_m.group(1).strip() if vendor_m else None,
        "model": (model_m.group(1).strip() if model_m else None) or header_model,
        "wrong_vendor_notice": bool(WRONG_VENDOR_RE.search(first_lines)),
        "text": body,
    }


def _parse_record_body(body: str) -> dict | None:
    block = re.search(r"```json\n(.*?)\n```", body or "", re.S)
    if not block:
        return None
    try:
        rec = json.loads(block.group(1))
    except ValueError:
        return None
    return rec if isinstance(rec, dict) else None


def _path_matches_bookkeeping(file_path: str, patterns: list[str]) -> bool:
    norm = file_path.strip().lstrip("./")
    for pat in patterns:
        p = pat.strip().lstrip("./")
        if not p:
            continue
        if p.endswith("/"):
            if norm.startswith(p):
                return True
        elif norm == p:
            return True
    return False


def _changed_files_between(
    h: ModuleType, repo: str, old_sha: str, new_sha: str, checkout: Path | None,
) -> tuple[list[str] | None, bool]:
    """Return (changed_files, is_ancestor) from old_sha to new_sha, using local git then GitHub compare."""
    if checkout is not None:
        full_old = _resolve_local_sha(checkout, old_sha)
        full_new = _resolve_local_sha(checkout, new_sha)
        if full_old and full_new:
            rc_anc, _ = _git_out(checkout, "merge-base", "--is-ancestor", full_old, full_new)
            if rc_anc != 0:
                return None, False
            rc_diff, out = _git_out(checkout, "diff", "--name-only", "--no-renames", f"{full_old}..{full_new}")
            if rc_diff == 0:
                files = [line.strip() for line in out.splitlines() if line.strip()]
                return files, True
    try:
        comp = h.gh("api", f"repos/{repo}/compare/{old_sha}...{new_sha}", parse_json=True)
    except h.HqError:
        return None, False
    if not isinstance(comp, dict):
        return None, False
    status = str(comp.get("status") or "").lower()
    if status not in ("ahead", "identical"):
        return None, False
    files = [
        str(f["filename"])
        for f in (comp.get("files") or [])
        if isinstance(f, dict) and isinstance(f.get("filename"), str)
    ]
    return files, True


def _check_writer_permission(
    h: ModuleType, repo: str, login: str, cache: dict[tuple[str, str], tuple[bool | None, str | None]],
) -> tuple[bool | None, str | None]:
    """Return (is_writer_or_None, permission_str_or_None) for login on repo."""
    key = (repo.casefold(), login.casefold())
    if key in cache:
        return cache[key]
    try:
        perm = h.gh("api", f"repos/{repo}/collaborators/{login}/permission", parse_json=True)
        level = str(perm.get("permission") or "") if isinstance(perm, dict) else ""
        res = (level in ("admin", "maintain", "write"), level or None)
    except h.HqError as exc:
        if "404" in str(exc) or "Not Found" in str(exc):
            res = (False, "none")
        else:
            res = (None, None)
    cache[key] = res
    return res


def _evaluate_receipt(
    h: ModuleType,
    repo: str,
    head_sha: str,
    is_draft: bool,
    pr_commits_count: int,
    comments: list[dict],
    policy: dict,
    model_map: dict[str, str],
    checkout: Path | None,
    perm_cache: dict[tuple[str, str], tuple[bool | None, str | None]],
) -> tuple[dict, list[dict]]:
    """Evaluate trusted & untrusted jflow receipts, records, vendor independence, and head freshness."""
    unverified: list[dict] = []
    ordered = sorted(comments, key=lambda c: (str(c.get("created_at") or ""), int(c.get("id") or 0)))

    all_receipts: list[dict] = []
    trusted_records: list[dict] = []
    trusted_accepted: list[str] = []
    spec_rows: list[int] = []
    live_done = False

    for c in ordered:
        body = (c.get("body") or "").replace("\r\n", "\n")
        mark = JFLOW_MARK_RE.match(body)
        if not mark:
            continue
        kind = mark.group(1)
        attrs = _parse_attrs(mark.group(2))
        rest = body[mark.end():]
        login = str((c.get("user") or {}).get("login") or "")
        trusted, perm = _check_writer_permission(h, repo, login, perm_cache) if login else (False, "none")

        if kind == "receipt":
            parsed = _parse_receipt_body(rest)
            if parsed is not None:
                all_receipts.append({
                    **parsed,
                    "attrs": attrs,
                    "author": login,
                    "trusted": trusted,
                    "permission": perm,
                    "comment_id": c.get("id"),
                    "created_at": c.get("created_at"),
                })
        elif kind == "record" and trusted is True:
            rec = _parse_record_body(rest)
            if rec is not None:
                trusted_records.append(rec)
        elif kind == "spec" and trusted is True:
            proof_m = re.search(r"^## Proof\s*$(.*?)(?=^## |\Z)", rest, re.M | re.S)
            if proof_m:
                spec_rows = [int(x) for x in re.findall(r"^\|\s*(\d+)\s*\|", proof_m.group(1), re.M)]
        elif kind == "accepted" and trusted is True:
            trusted_accepted.extend(line.strip() for line in rest.splitlines() if line.strip().startswith("- "))
        elif kind == "notes" and trusted is True and re.search(r"^[ \t]*Live done:", rest, re.M | re.I):
            live_done = True

    builder_recs = [r for r in trusted_records if r.get("step") in ("build", "fix")]
    check_recs = [r for r in trusted_records if r.get("step") == "check"]
    latest_builder = builder_recs[-1] if builder_recs else None
    builder_vendor = (
        _infer_vendor(latest_builder.get("model"), latest_builder.get("vendor"), model_map)
        if latest_builder else None
    )

    if not all_receipts:
        reason = "no independent check receipt found"
        out = {
            "status": "missing",
            "n": None,
            "sha": None,
            "matches_head": False,
            "bookkeeping_only": False,
            "changed_files_after_receipt": [],
            "trusted": None,
            "independent": False if not is_draft else None,
            "clean": False,
            "author": None,
            "permission": None,
            "builder_vendor": builder_vendor,
            "checker_vendor": None,
            "checker_model": None,
            "comment_id": None,
            "rows": {},
            "defects": 0,
            "blocking_defects": 0,
            "maybes": 0,
            "reason": reason,
        }
        if not is_draft:
            unverified.append({
                "code": "missing_receipt",
                "area": "receipt",
                "message": "No trusted independent check receipt found for pull request commits.",
            })
        return out, unverified

    trusted_receipts = [r for r in all_receipts if r["trusted"] is True]
    untrusted_receipts = [r for r in all_receipts if r["trusted"] is False]
    unknown_trust_receipts = [r for r in all_receipts if r["trusted"] is None]

    # Prefer trusted receipts; fail closed if only untrusted or unverifiable-trust receipts exist,
    # or if the only receipt matching the current head was posted by a non-writer.
    newest_trusted = trusted_receipts[-1] if trusted_receipts else None
    untrusted_on_head = next((r for r in reversed(untrusted_receipts) if _sha_matches(head_sha, r["sha"], checkout)), None)

    if newest_trusted is None and untrusted_receipts:
        newest = untrusted_receipts[-1]
    elif newest_trusted is not None and not _sha_matches(head_sha, newest_trusted["sha"], checkout) and untrusted_on_head is not None:
        newest = untrusted_on_head
    elif newest_trusted is None and unknown_trust_receipts:
        newest = unknown_trust_receipts[-1]
    else:
        newest = newest_trusted

    if newest["trusted"] is False:
        reason = f"check-{newest['n']} receipt was posted by non-writer account {newest['author']!r} (permission: {newest['permission'] or 'none'})"
        unverified.append({
            "code": "untrusted_receipt",
            "area": "receipt",
            "message": reason,
        })
        return {
            "status": "untrusted",
            "n": newest["n"],
            "sha": newest["sha"],
            "matches_head": _sha_matches(head_sha, newest["sha"], checkout),
            "bookkeeping_only": False,
            "changed_files_after_receipt": [],
            "trusted": False,
            "independent": False,
            "clean": False,
            "author": newest["author"],
            "permission": newest["permission"],
            "builder_vendor": builder_vendor,
            "checker_vendor": None,
            "checker_model": newest.get("model"),
            "comment_id": newest["comment_id"],
            "rows": newest["rows"],
            "defects": newest["defects"],
            "blocking_defects": len(newest["blocking_defect_ids"]),
            "maybes": newest["maybes"],
            "reason": reason,
        }, unverified

    if newest["trusted"] is None:
        reason = f"could not verify writer permission for receipt author {newest['author']!r}"
        unverified.append({
            "code": "receipt_trust_unavailable",
            "area": "receipt",
            "message": reason,
        })
        return {
            "status": "trust_unavailable",
            "n": newest["n"],
            "sha": newest["sha"],
            "matches_head": _sha_matches(head_sha, newest["sha"], checkout),
            "bookkeeping_only": False,
            "changed_files_after_receipt": [],
            "trusted": None,
            "independent": None,
            "clean": False,
            "author": newest["author"],
            "permission": None,
            "builder_vendor": builder_vendor,
            "checker_vendor": None,
            "checker_model": newest.get("model"),
            "comment_id": newest["comment_id"],
            "rows": newest["rows"],
            "defects": newest["defects"],
            "blocking_defects": len(newest["blocking_defect_ids"]),
            "maybes": newest["maybes"],
            "reason": reason,
        }, unverified

    # Match check record strictly to newest receipt's check number (never reuse an older check's record).
    matched_rec = None
    for rec in reversed(check_recs):
        rec_n = rec.get("n")
        rec_sha = rec.get("sha")
        if rec_n is not None:
            if rec_n == newest["n"] and (not rec_sha or _sha_matches(newest["sha"], rec_sha, checkout)):
                matched_rec = rec
                break
        elif rec_sha and _sha_matches(newest["sha"], rec_sha, checkout):
            matched_rec = rec
            break

    rec_model = matched_rec.get("model") if matched_rec else None
    rec_vendor = _infer_vendor(rec_model, matched_rec.get("vendor") if matched_rec else None, model_map)
    receipt_model = newest.get("model") or newest["attrs"].get("model")
    receipt_vendor = _infer_vendor(receipt_model, newest.get("vendor") or newest["attrs"].get("vendor"), model_map)
    checker_model = rec_model or receipt_model
    checker_vendor = rec_vendor or receipt_vendor

    # Independence check: under different_vendors: true, both builder and checker vendors must be known,
    # non-conflicting, and distinct.
    independent = True
    independence_reason: str | None = None
    if policy.get("different_vendors", True):
        if newest.get("wrong_vendor_notice"):
            independent = False
            independence_reason = f"check-{newest['n']} receipt reported a wrong-vendor / same-vendor check"
        elif rec_vendor and receipt_vendor and rec_vendor != receipt_vendor:
            independent = False
            independence_reason = (
                f"check-{newest['n']} receipt vendor ({receipt_vendor}) conflicts with check record vendor ({rec_vendor})"
            )
        elif not builder_vendor:
            independent = False
            independence_reason = (
                "builder vendor is unknown (no trusted build/fix record with a known model or vendor) "
                "under different_vendors: true"
            )
        elif not checker_vendor:
            independent = False
            independence_reason = f"check-{newest['n']} reviewer vendor is unknown under different_vendors: true"
        elif builder_vendor == checker_vendor:
            independent = False
            independence_reason = (
                f"check-{newest['n']} reviewer vendor ({checker_vendor}) matches builder vendor ({builder_vendor}) "
                "under different_vendors: true"
            )

    # Cleanliness check (proof rows & non-edge defects, honoring accepted lines for this receipt SHA).
    accepted_rows: set[int] = set()
    accepted_defs: set[str] = set()
    for line in trusted_accepted:
        am = re.match(r"^- (Row|Defect) (\d+) ·.*· ([0-9a-fA-F]{7,40})\s*$", line)
        if am and _sha_matches(newest["sha"], am.group(3), checkout):
            if am.group(1) == "Row":
                accepted_rows.add(int(am.group(2)))
            else:
                accepted_defs.add(am.group(2))

    open_blocking = [d for d in newest["blocking_defect_ids"] if d not in accepted_defs]
    verdicts = newest["verdicts"]
    unproved_rows = [f"row {r} missing" for r in spec_rows if r not in verdicts and r not in accepted_rows]
    for r, v in verdicts.items():
        if v in ("PROVED", "PASS", "ACCEPTED") or r in accepted_rows:
            continue
        if v == "WAITING" and live_done:
            continue
        if v == "BROKEN":
            row_m = re.search(rf"^\|\s*{r}\s*\|[^|]*\|([^|]*)\|", newest["text"], re.M)
            ev = row_m.group(1).strip() if row_m else ""
            refs = set(re.findall(r"defect (\d+)", ev, re.I))
            if refs and refs <= newest["edge_ids"]:
                continue
        unproved_rows.append(f"row {r} ({v})")
    clean = not open_blocking and not unproved_rows
    clean_reason = None
    if open_blocking:
        clean_reason = f"check-{newest['n']} has open blocking defect(s): {', '.join(open_blocking)}"
    elif unproved_rows:
        clean_reason = f"check-{newest['n']} has unproved proof row(s): {', '.join(unproved_rows)}"

    # Head freshness check.
    matches_head = _sha_matches(head_sha, newest["sha"], checkout)
    bookkeeping_only = False
    changed_after: list[str] = []
    stale_reason: str | None = None
    if not matches_head:
        files, is_anc = _changed_files_between(h, repo, newest["sha"], head_sha, checkout)
        if files is not None:
            changed_after = files
        if policy.get("exact_head"):
            stale_reason = (
                f"check-{newest['n']} receipt is on {newest['sha'][:12]}, "
                f"behind published head {head_sha[:12]} under exact_head: true"
            )
            if changed_after:
                stale_reason += f" (changed: {', '.join(changed_after)})"
        elif is_anc and files is not None and policy.get("bookkeeping_paths") and all(
            _path_matches_bookkeeping(f, policy["bookkeeping_paths"]) for f in files
        ):
            bookkeeping_only = True
        else:
            stale_reason = (
                f"check-{newest['n']} receipt is on {newest['sha'][:12]}, "
                f"behind published head {head_sha[:12]}"
            )
            if changed_after:
                stale_reason += f" (non-bookkeeping changes: {', '.join(changed_after)})"

    if not independent:
        status = "non_independent"
        reason = independence_reason
        unverified.append({"code": "non_independent_reviewer", "area": "receipt", "message": reason})
    elif not clean:
        status = "unclean"
        reason = clean_reason
        unverified.append({"code": "unclean_receipt", "area": "receipt", "message": reason})
    elif not matches_head and not bookkeeping_only:
        status = "stale"
        reason = stale_reason
        unverified.append({"code": "stale_receipt", "area": "receipt", "message": reason})
    elif bookkeeping_only:
        status = "valid_bookkeeping"
        reason = None
    else:
        status = "valid"
        reason = None

    return {
        "status": status,
        "n": newest["n"],
        "sha": newest["sha"],
        "matches_head": matches_head,
        "bookkeeping_only": bookkeeping_only,
        "changed_files_after_receipt": changed_after,
        "trusted": True,
        "independent": independent,
        "clean": clean,
        "author": newest["author"],
        "permission": newest["permission"],
        "builder_vendor": builder_vendor,
        "checker_vendor": checker_vendor,
        "checker_model": checker_model,
        "comment_id": newest["comment_id"],
        "rows": newest["rows"],
        "defects": newest["defects"],
        "blocking_defects": len(open_blocking),
        "maybes": newest["maybes"],
        "reason": reason,
    }, unverified


# ---------------------------------------------------------------- required suites (`suites.json`)

def _find_suites_file(checkout: Path | None, idents: list[str], head_sha: str, owns=None) -> Path | None:
    """Locate `<git-dir>/jflow/<id>/suites.json` across the checkout and its linked worktrees, in the run folders that
    `owns` accepts: hq web leaves out another factory's (#365)."""
    if checkout is None:
        return None
    rc_dir, git_dir_s = _git_out(checkout, "rev-parse", "--path-format=absolute", "--git-dir")
    rc_com, common_s = _git_out(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")
    roots: list[Path] = []
    for rc, val in ((rc_dir, git_dir_s.strip()), (rc_com, common_s.strip())):
        if rc == 0 and val:
            p = Path(val)
            if p not in roots:
                roots.append(p)
    if rc_com == 0 and common_s.strip():
        wt_base = Path(common_s.strip()) / "worktrees"
        if wt_base.is_dir():
            for child in sorted(wt_base.iterdir()):
                if child.is_dir() and child not in roots:
                    roots.append(child)

    candidates: list[Path] = []
    for base in roots:
        for ident in idents:
            p = base / "jflow" / str(ident) / "suites.json"
            if p.is_file() and (owns is None or owns(p.parent)):
                candidates.append(p)
    if not candidates:
        return None
    # Prefer a suites.json recorded on exact published head SHA; otherwise newest mtime.
    for p in candidates:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and _sha_matches(head_sha, data.get("sha"), checkout):
            return p
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _evaluate_suites(
    checkout: Path | None,
    idents: list[str],
    head_sha: str,
    policy: dict,
    is_draft: bool,
    owns=None,
) -> tuple[dict, list[dict]]:
    required = policy.get("required_suites") or []
    if not required:
        return {
            "status": "not_configured",
            "path": None,
            "recorded_sha": None,
            "matches_head": None,
            "required": [],
        }, []

    unverified: list[dict] = []
    path = _find_suites_file(checkout, idents, head_sha, owns)
    data = None
    if path is not None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("v") == 1 and isinstance(raw.get("suites"), dict):
                data = raw
        except (OSError, ValueError):
            data = None

    if data is None:
        items = [{"name": s["name"], "command": s.get("command"), "status": "missing", "returncode": None, "at": None} for s in required]
        if not is_draft:
            unverified.extend({
                "code": "suite_missing",
                "area": "suites",
                "name": s["name"],
                "message": f"Required suite {s['name']!r} has no suites.json record on {head_sha[:12]}.",
            } for s in required)
        return {
            "status": "missing",
            "path": str(path) if path else None,
            "recorded_sha": None,
            "matches_head": False,
            "required": items,
        }, unverified

    rec_sha = str(data.get("sha") or "") or None
    matches_head = _sha_matches(head_sha, rec_sha, checkout)
    recorded = data["suites"]
    items = []
    statuses: list[str] = []
    for s in required:
        name = s["name"]
        expected_cmd = s.get("command")
        entry = recorded.get(name) if isinstance(recorded.get(name), dict) else None
        if not matches_head:
            st = "stale"
            rc = entry.get("returncode") if entry else None
            at = entry.get("at") if entry else None
            if not is_draft:
                unverified.append({
                    "code": "suite_stale",
                    "area": "suites",
                    "name": name,
                    "message": f"Required suite {name!r} was recorded on {(rec_sha or '<none>')[:12]}, not published head {head_sha[:12]}.",
                })
        elif entry is None:
            st, rc, at = "missing", None, None
            if not is_draft:
                unverified.append({
                    "code": "suite_missing",
                    "area": "suites",
                    "name": name,
                    "message": f"Required suite {name!r} is missing from suites.json at {head_sha[:12]}.",
                })
        elif expected_cmd is not None and entry.get("command") != expected_cmd:
            st, rc, at = "stale_command", entry.get("returncode"), entry.get("at")
            if not is_draft:
                unverified.append({
                    "code": "suite_stale_command",
                    "area": "suites",
                    "name": name,
                    "message": f"Required suite {name!r} ran a different command than policy requires.",
                })
        elif entry.get("status") == "failed" or (entry.get("returncode") not in (None, 0)):
            st, rc, at = "failed", entry.get("returncode"), entry.get("at")
            unverified.append({
                "code": "suite_failed",
                "area": "suites",
                "name": name,
                "message": f"Required suite {name!r} failed on {head_sha[:12]} (exit {rc}).",
            })
        elif entry.get("status") == "passed" and entry.get("returncode") == 0:
            st, rc, at = "passed", 0, entry.get("at")
        else:
            st = str(entry.get("status") or "incomplete")
            rc, at = entry.get("returncode"), entry.get("at")
            if not is_draft:
                unverified.append({
                    "code": "suite_incomplete",
                    "area": "suites",
                    "name": name,
                    "message": f"Required suite {name!r} is {st} on {head_sha[:12]}.",
                })
        statuses.append(st)
        items.append({"name": name, "command": expected_cmd, "status": st, "returncode": rc, "at": at})

    if "failed" in statuses:
        overall = "failed"
    elif "stale" in statuses or "stale_command" in statuses:
        overall = "stale"
    elif "missing" in statuses:
        overall = "missing"
    elif any(st != "passed" for st in statuses):
        overall = "incomplete"
    else:
        overall = "passed"
    return {
        "status": overall,
        "path": str(path),
        "recorded_sha": rec_sha,
        "matches_head": matches_head,
        "required": items,
    }, unverified


# ---------------------------------------------------------------- GitHub CI checks

def _normalize_check_run(run: dict) -> dict:
    status = str(run.get("status") or "").lower()
    conclusion = str(run.get("conclusion") or "").lower() or None
    if status != "completed":
        norm = "pending"
    elif conclusion in ("success", "neutral", "skipped"):
        norm = "passed"
    else:
        norm = "failed"
    return {
        "name": str(run.get("name") or ""),
        "source": "check_run",
        "status": norm,
        "raw_status": status or None,
        "conclusion": conclusion,
        "url": run.get("html_url") or run.get("details_url"),
        "at": str(run.get("completed_at") or run.get("started_at") or ""),
        "id": int(run.get("id") or 0),
    }


def _normalize_commit_status(st: dict) -> dict:
    state = str(st.get("state") or "").lower()
    if state == "success":
        norm = "passed"
    elif state == "pending":
        norm = "pending"
    else:
        norm = "failed"
    return {
        "name": str(st.get("context") or ""),
        "source": "status",
        "status": norm,
        "raw_status": state or None,
        "conclusion": state or None,
        "url": st.get("target_url"),
        "at": str(st.get("updated_at") or st.get("created_at") or ""),
        "id": int(st.get("id") or 0),
    }


def _read_ci_checks(h: ModuleType, repo: str, head_sha: str) -> tuple[list[dict], str | None]:
    """Read paginated check-runs and commit statuses for head_sha."""
    observed_by_name: dict[str, dict] = {}
    errors: list[str] = []
    check_runs_ok = False
    statuses_ok = False

    try:
        runs = _gh_paged(h, f"repos/{repo}/commits/{head_sha}/check-runs", "per_page=100", key="check_runs")
        check_runs_ok = True
        for r in runs:
            if not isinstance(r, dict) or not r.get("name"):
                continue
            item = _normalize_check_run(r)
            prev = observed_by_name.get(item["name"])
            if prev is None or (item["at"], item["id"]) >= (prev["at"], prev["id"]):
                observed_by_name[item["name"]] = item
    except h.HqError as exc:
        errors.append(f"check-runs: {exc}")

    # Paginated /statuses first, fallback to combined /status for stubs that only serve /status.
    statuses: list = []
    try:
        statuses = _gh_paged(h, f"repos/{repo}/commits/{head_sha}/statuses", "per_page=100")
        statuses_ok = True
    except h.HqError as exc_list:
        try:
            combined = h.gh("api", f"repos/{repo}/commits/{head_sha}/status", parse_json=True)
            if isinstance(combined, dict) and isinstance(combined.get("statuses"), list):
                statuses = combined["statuses"]
                statuses_ok = True
        except h.HqError:
            if "404" not in str(exc_list) and "no offline answer" not in str(exc_list):
                errors.append(f"statuses: {exc_list}")

    status_by_ctx: dict[str, dict] = {}
    for s in statuses:
        if not isinstance(s, dict) or not s.get("context"):
            continue
        item = _normalize_commit_status(s)
        prev = status_by_ctx.get(item["name"])
        if prev is None or (item["at"], item["id"]) > (prev["at"], prev["id"]):
            status_by_ctx[item["name"]] = item

    rank = {"failed": 3, "pending": 2, "passed": 1}
    for name, item in status_by_ctx.items():
        prev = observed_by_name.get(name)
        if prev is None or rank.get(item["status"], 0) > rank.get(prev["status"], 0):
            observed_by_name[name] = item

    if not check_runs_ok and not statuses_ok:
        return [], "; ".join(errors) if errors else "could not read check-runs or commit statuses"
    if errors and not observed_by_name and not (check_runs_ok and statuses_ok):
        return [], "; ".join(errors)
    cleaned = [
        {k: v for k, v in item.items() if k not in ("at", "id")}
        for item in sorted(observed_by_name.values(), key=lambda x: x["name"])
    ]
    return cleaned, None


def _evaluate_checks(
    observed: list[dict],
    read_error: str | None,
    policy: dict,
    is_draft: bool,
) -> tuple[dict, list[dict]]:
    unverified: list[dict] = []
    if read_error is not None:
        unverified.append({"code": "checks_unavailable", "area": "checks", "message": f"Could not read GitHub checks: {read_error}"})
        return {
            "status": "unavailable",
            "required": [],
            "observed": [],
            "failing": [],
            "pending": [],
            "missing": [],
            "deferred": [],
        }, unverified

    by_name = {c["name"]: c for c in observed}
    after_draft_set = set(policy.get("after_draft_checks") or [])
    all_required_names = list(dict.fromkeys([*(policy.get("required_checks") or []), *(policy.get("after_draft_checks") or [])]))

    required_out: list[dict] = []
    failing: list[str] = []
    pending: list[str] = []
    missing: list[str] = []
    deferred: list[str] = []

    for name in all_required_names:
        is_ad = name in after_draft_set
        kind = "after_draft" if is_ad else "required"
        obs = by_name.get(name)
        if obs is not None:
            st = obs["status"]
            required_out.append({
                "name": name,
                "kind": kind,
                "status": st,
                "conclusion": obs.get("conclusion"),
                "url": obs.get("url"),
            })
            if st == "failed":
                failing.append(name)
                unverified.append({
                    "code": "check_failed",
                    "area": "checks",
                    "name": name,
                    "message": f"Required CI check {name!r} failed.",
                })
            elif st == "pending":
                pending.append(name)
                if not is_draft:
                    unverified.append({
                        "code": "check_pending",
                        "area": "checks",
                        "name": name,
                        "message": f"Required CI check {name!r} is still pending.",
                    })
        elif is_draft and is_ad:
            deferred.append(name)
            required_out.append({
                "name": name,
                "kind": kind,
                "status": "deferred_until_ready",
                "conclusion": None,
                "url": None,
            })
        else:
            missing.append(name)
            required_out.append({
                "name": name,
                "kind": kind,
                "status": "missing",
                "conclusion": None,
                "url": None,
            })
            if not is_draft:
                unverified.append({
                    "code": "check_missing",
                    "area": "checks",
                    "name": name,
                    "message": f"Required CI check {name!r} has not reported on the published head.",
                })

    # Also catch any failing or pending observed check not already named in required_checks.
    req_set = set(all_required_names)
    for obs in observed:
        if obs["name"] in req_set:
            continue
        if obs["status"] == "failed":
            failing.append(obs["name"])
            unverified.append({
                "code": "check_failed",
                "area": "checks",
                "name": obs["name"],
                "message": f"CI check {obs['name']!r} failed on the published head.",
            })
        elif obs["status"] == "pending":
            pending.append(obs["name"])
            if not is_draft:
                unverified.append({
                    "code": "check_pending",
                    "area": "checks",
                    "name": obs["name"],
                    "message": f"CI check {obs['name']!r} is still pending on the published head.",
                })

    if failing:
        overall = "failed"
    elif pending:
        overall = "pending"
    elif missing and not is_draft:
        overall = "missing"
    elif deferred and is_draft:
        overall = "deferred"
    else:
        overall = "passed"

    return {
        "status": overall,
        "required": required_out,
        "observed": observed,
        "failing": failing,
        "pending": pending,
        "missing": missing,
        "deferred": deferred,
    }, unverified


# ---------------------------------------------------------------- approvals & holds

def _evaluate_reviews_and_holds(
    h: ModuleType,
    repo: str,
    pr_num: int,
    head_sha: str,
    pr_labels: list[str],
    linked_issue_objs: list[dict],
    reviews: list[dict],
    gate_label: str,
    checkout: Path | None,
    perm_cache: dict[tuple[str, str], tuple[bool | None, str | None]],
) -> tuple[dict, list[dict]]:
    holds: list[dict] = []

    def check_labels(target_ref: str, labels: list[str]) -> None:
        holds.extend({
            "kind": "label",
            "label": lbl,
            "target": target_ref,
            "reason": f"{target_ref} carries hold label {lbl!r}",
        } for lbl in labels if lbl in (gate_label, "status:blocked"))

    check_labels(f"{repo}#{pr_num}", pr_labels)
    for issue_obj in linked_issue_objs:
        inum = issue_obj.get("number")
        ilabels = [lbl["name"] for lbl in (issue_obj.get("labels") or []) if isinstance(lbl, dict) and lbl.get("name")]
        if isinstance(inum, int):
            check_labels(f"{repo}#{inum}", ilabels)

    ordered = sorted(reviews, key=lambda r: (str(r.get("submitted_at") or ""), int(r.get("id") or 0)))
    latest_by_user: dict[str, dict] = {}
    for rev in ordered:
        state = str(rev.get("state") or "").upper()
        login = str((rev.get("user") or {}).get("login") or "")
        if not login or state not in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            continue
        latest_by_user[login] = rev

    current_approvals: list[dict] = []
    stale_approvals: list[dict] = []
    for login, rev in sorted(latest_by_user.items()):
        state = str(rev.get("state") or "").upper()
        commit_id = str(rev.get("commit_id") or "") or None
        is_writer, _ = _check_writer_permission(h, repo, login, perm_cache)
        if state == "APPROVED":
            if _sha_matches(head_sha, commit_id, checkout):
                current_approvals.append({
                    "user": login,
                    "commit_id": commit_id,
                    "submitted_at": rev.get("submitted_at"),
                    "writer": is_writer,
                })
            else:
                stale_approvals.append({
                    "user": login,
                    "approved_sha": commit_id,
                    "current_head": head_sha,
                    "submitted_at": rev.get("submitted_at"),
                    "writer": is_writer,
                })
        elif state == "CHANGES_REQUESTED" and is_writer is True:
            holds.append({
                "kind": "changes_requested",
                "user": login,
                "commit_id": commit_id,
                "target": f"{repo}#{pr_num}",
                "reason": f"writer {login!r} requested changes on {(commit_id or head_sha)[:12]}",
            })

    if current_approvals:
        app_status = "current"
    elif stale_approvals:
        app_status = "stale"
    else:
        app_status = "none"

    return {
        "status": app_status,
        "current": current_approvals,
        "stale": stale_approvals,
    }, holds


# ---------------------------------------------------------------- read-only ProjectV2 board inspection

BOARD_QUERY = """query($o:String!,$n:Int!,$cursor:String){
  repositoryOwner(login:$o){
    ... on ProjectV2Owner{
      projectV2(number:$n){
        id
        title
        items(first:100,after:$cursor){
          pageInfo{hasNextPage endCursor}
          nodes{
            id
            fieldValueByName(name:"Status"){
              ... on ProjectV2ItemFieldSingleSelectValue{name}
            }
            content{
              __typename
              ... on PullRequest{number repository{nameWithOwner}}
              ... on Issue{number repository{nameWithOwner}}
            }
          }
        }
      }
    }
  }
}"""


def _read_board_cards(
    h: ModuleType, project: str, repo: str, pr_num: int | None, linked_issues: list[int],
) -> tuple[list[dict] | None, str | None]:
    """Read matching ProjectV2 cards via read-only GraphQL queries (zero mutations)."""
    owner, number = parse_board(h, project, "board")
    wanted_pr = pr_num
    wanted_issues = set(linked_issues)
    cards: list[dict] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()

    for _ in range(50):
        try:
            data = _gh_gql(h, BOARD_QUERY, o=owner, n=number, cursor=cursor)
        except h.HqError as exc:
            return None, str(exc)
        proj = ((data.get("repositoryOwner") or {}).get("projectV2")) if isinstance(data, dict) else None
        if not isinstance(proj, dict):
            return None, f"ProjectV2 {project} not found or unreadable"
        items_block = proj.get("items") or {}
        for node in items_block.get("nodes") or []:
            if not isinstance(node, dict):
                continue
            content = node.get("content") or {}
            c_repo = str(((content.get("repository") or {}).get("nameWithOwner")) or "")
            c_num = content.get("number")
            c_type = str(content.get("__typename") or "")
            if c_repo.casefold() != repo.casefold() or not isinstance(c_num, int):
                continue
            matched = (c_type == "PullRequest" and wanted_pr is not None and c_num == wanted_pr) or (
                c_type == "Issue" and c_num in wanted_issues
            )
            if matched:
                status_val = node.get("fieldValueByName") or {}
                col = status_val.get("name") if isinstance(status_val, dict) else None
                cards.append({
                    "item_id": node.get("id"),
                    "kind": "pr" if c_type == "PullRequest" else "issue",
                    "repo": c_repo,
                    "number": c_num,
                    "column": col,
                })
        page_info = items_block.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            break
        next_cursor = page_info.get("endCursor")
        if not next_cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = str(next_cursor)
    return cards, None


def _expected_board_column(state: str, holds: list[dict], gate_column: str) -> str:
    if state == "merged":
        return "Done"
    if state == "ready_for_review":
        return "Review"
    if holds:
        return gate_column
    return "In Progress"


def _evaluate_board(
    h: ModuleType,
    policy: dict,
    repo: str,
    pr_num: int | None,
    linked_issues: list[int],
    provisional_state: str,
    holds: list[dict],
    receipt: dict,
    gate_column: str,
) -> tuple[dict, list[dict]]:
    project = policy.get("board")
    if not project:
        return {
            "configured": False,
            "project": None,
            "status": "not_configured",
            "expected": _expected_board_column(provisional_state, holds, gate_column),
            "cards": [],
            "discrepancies": [],
            "error": None,
        }, []

    expected = _expected_board_column(provisional_state, holds, gate_column)
    cards, err = _read_board_cards(h, project, repo, pr_num, linked_issues)
    if err is not None or cards is None:
        msg = f"Configured board {project} could not be read: {err or 'unavailable'}"
        return {
            "configured": True,
            "project": project,
            "status": "unavailable",
            "expected": expected,
            "cards": [],
            "discrepancies": [],
            "error": err or "unavailable",
        }, [{"code": "board_unavailable", "area": "board", "message": msg}]

    discrepancies: list[dict] = []
    if not cards:
        discrepancies.append({
            "kind": "missing_card",
            "target": f"{repo}#{pr_num}" if pr_num else repo,
            "actual": None,
            "expected": expected,
            "message": f"No card found on board {project} for this target (expected {expected!r}).",
        })
    else:
        for card in cards:
            actual = card.get("column")
            card_ref = f"{card['repo']}#{card['number']} ({card['kind']})"
            if actual != expected:
                extra = ""
                if actual == "Review" and receipt.get("status") == "stale":
                    extra = " (proof receipt is stale on an older commit)"
                elif actual == "Ready" and provisional_state == "ready_for_review":
                    extra = " (PR is ready for review)"
                discrepancies.append({
                    "kind": "column_mismatch",
                    "target": card_ref,
                    "actual": actual,
                    "expected": expected,
                    "message": f"Board card {card_ref} is in {actual!r}, expected {expected!r}{extra}.",
                })

    return {
        "configured": True,
        "project": project,
        "status": "mismatch" if discrepancies else "aligned",
        "expected": expected,
        "cards": cards,
        "discrepancies": discrepancies,
        "error": None,
    }, []


# ---------------------------------------------------------------- target assessment

def _parse_cli_target(
    h: ModuleType, root: Path | None, target: str | None, repo: str | None, pr: int | None, issue: int | None,
) -> tuple[str, str | None, int]:
    """Return (owner/repo, kind_hint ('pr'|'issue'|None), number)."""
    if target and (pr is not None or issue is not None):
        raise h.HqError("pass either a positional target or --pr/--issue, not both")
    if pr is not None and issue is not None:
        raise h.HqError("pass only one of --pr or --issue")
    if target:
        raw = target.strip()
        m_url = URL_TARGET_RE.fullmatch(raw)
        if m_url:
            nwo = m_url.group(1)
            if root is not None:
                repos = h.connected_repos(root)
                matched = next((r for r in repos if r.casefold() == nwo.casefold()), None)
                if matched:
                    nwo = matched
            return nwo, ("pr" if m_url.group(2) == "pull" else "issue"), int(m_url.group(3))
        m_short = SHORT_TARGET_RE.fullmatch(raw)
        if m_short:
            name, num = m_short.group(1), int(m_short.group(2))
            if "/" in name:
                if root is not None:
                    repos = h.connected_repos(root)
                    matched = next((r for r in repos if r.casefold() == name.casefold()), None)
                    if matched:
                        name = matched
                return name, None, num
            if root is None:
                raise h.HqError(f"short repo target {raw!r} requires an hq instance (--root)")
            return h.pick_repo(h.connected_repos(root), name, f"#{num}"), None, num
        raise h.HqError(f"can't parse target {target!r}; use owner/repo#N, repo#N or a GitHub issue/PR URL")

    if pr is None and issue is None:
        raise h.HqError("pass a target, or --repo with --pr or --issue")
    if not repo:
        raise h.HqError("--pr and --issue require --repo")
    nwo = repo.strip()
    if "/" not in nwo:
        if root is None:
            raise h.HqError(f"short repo {nwo!r} requires an hq instance (--root)")
        nwo = h.pick_repo(h.connected_repos(root), nwo)
    elif root is not None:
        matched = next((r for r in h.connected_repos(root) if r.casefold() == nwo.casefold()), None)
        if matched:
            nwo = matched
    return nwo, ("pr" if pr is not None else "issue"), int(pr if pr is not None else issue)


def _find_pr_for_issue(h: ModuleType, repo: str, issue_num: int) -> dict | None:
    """Find the active or newest PR associated with issue_num (`jflow/<N>` or `Closes #<N>`)."""
    pulls = _gh_paged(h, f"repos/{repo}/pulls", "state=all", "per_page=100")
    candidates: list[tuple[tuple, dict]] = []
    for pr in pulls:
        if not isinstance(pr, dict):
            continue
        head_ref = str((pr.get("head") or {}).get("ref") or "")
        body = str(pr.get("body") or "")
        is_jflow_branch = head_ref == f"jflow/{issue_num}"
        closes_issue = issue_num in h.parse_linked_issues(body)
        if not (is_jflow_branch or closes_issue):
            continue
        is_open = str(pr.get("state") or "").lower() == "open"
        is_merged = bool(pr.get("merged") or pr.get("merged_at"))
        rank = (is_open, is_merged, is_jflow_branch, int(pr.get("number") or 0))
        candidates.append((rank, pr))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    chosen = candidates[-1][1]
    # Fetch full PR object so `merged` and `merge_commit_sha` are populated.
    return h.gh("api", f"repos/{repo}/pulls/{chosen['number']}", parse_json=True)


def _unknown_assessment(
    repo: str,
    kind: str,
    number: int,
    reason: str,
    *,
    pr_num: int | None = None,
    issue_num: int | None = None,
    board_project: str | None = None,
) -> dict:
    url_kind = "pull" if kind == "pr" else "issues"
    return {
        "schema_version": SCHEMA_VERSION,
        "target": {
            "repo": repo,
            "kind": kind,
            "number": number,
            "pr": pr_num,
            "issue": issue_num,
            "linked_issues": [issue_num] if issue_num is not None else [],
            "title": None,
            "url": f"https://github.com/{repo}/{url_kind}/{number}",
        },
        "state": "unknown",
        "releases_dependents": False,
        "pr_state": "unknown",
        "policy": {
            "exact_head": False,
            "bookkeeping_paths": list(DEFAULT_BOOKKEEPING),
            "required_suites": [],
            "required_checks": [],
            "after_draft_checks": [],
            "branch_protection_checks": [],
            "different_vendors": True,
            "board": board_project,
            "sources": {"done_policy": "unavailable", "repo_review": False, "branch_protection": "unavailable"},
        },
        "head": {
            "sha": None,
            "initial_sha": None,
            "ref": None,
            "base_ref": None,
            "verified": False,
            "changed_during_read": False,
            "rechecks": 0,
            "merged": False,
            "merged_at": None,
            "merge_commit_sha": None,
        },
        "receipt": {
            "status": "unavailable",
            "n": None,
            "sha": None,
            "matches_head": False,
            "bookkeeping_only": False,
            "changed_files_after_receipt": [],
            "trusted": None,
            "independent": None,
            "clean": False,
            "author": None,
            "permission": None,
            "builder_vendor": None,
            "checker_vendor": None,
            "checker_model": None,
            "comment_id": None,
            "rows": {},
            "defects": 0,
            "blocking_defects": 0,
            "maybes": 0,
            "reason": reason,
        },
        "suites": {
            "status": "unavailable",
            "path": None,
            "recorded_sha": None,
            "matches_head": None,
            "required": [],
        },
        "checks": {
            "status": "unavailable",
            "required": [],
            "observed": [],
            "failing": [],
            "pending": [],
            "missing": [],
            "deferred": [],
        },
        "approvals": {"status": "none", "current": [], "stale": []},
        "holds": [],
        "board": {
            "configured": bool(board_project),
            "project": board_project,
            "status": "unavailable" if board_project else "not_configured",
            "expected": None,
            "cards": [],
            "discrepancies": [],
            "error": reason if board_project else None,
        },
        "unverified": [{"code": "github_unavailable", "area": "github", "message": reason}],
        "summary": f"Unknown: {reason}",
    }


def _classify_state(
    *,
    is_merged: bool,
    pr_raw_state: str,
    is_draft: bool,
    head_verified: bool,
    receipt: dict,
    suites: dict,
    checks: dict,
    holds: list[dict],
    unverified: list[dict],
) -> str:
    """Classify the PR state before board unavailability check."""
    if is_merged:
        return "merged"
    if pr_raw_state != "open":
        return "blocked"
    if holds:
        return "blocked"
    if checks["status"] == "failed" or suites["status"] == "failed":
        return "blocked"
    if receipt["status"] in ("untrusted", "non_independent", "unclean"):
        return "blocked"
    if not head_verified:
        return "unknown"
    if checks["status"] == "unavailable" or receipt["status"] == "trust_unavailable":
        return "unknown"
    if any(str(u.get("code") or "").endswith("_unavailable") for u in unverified):
        return "unknown"
    if is_draft:
        return "in_progress"
    if receipt["status"] in ("missing", "stale"):
        return "blocked"
    if suites["status"] in ("missing", "stale", "incomplete"):
        return "blocked"
    if checks["status"] in ("pending", "missing"):
        return "in_progress"
    if unverified:
        return "blocked"
    return "ready_for_review"


def _build_summary(
    state: str, head_sha: str | None, receipt: dict, checks: dict, holds: list[dict], board: dict, unverified: list[dict],
) -> str:
    short = (head_sha or "")[:7] or "unknown"
    if state == "merged":
        return f"Merged on {short}; releases dependents."
    if state == "ready_for_review":
        base = f"Ready for review on {short}"
        if board.get("discrepancies"):
            base += f" (board mismatch: {len(board['discrepancies'])})"
        return base + "."
    reasons: list[str] = []
    if holds:
        reasons.extend(h["reason"] for h in holds[:2])
    if unverified:
        reasons.extend(u["message"] for u in unverified[:2])
    if not reasons and state == "in_progress":
        if checks.get("deferred"):
            reasons.append(f"draft PR; deferred checks: {', '.join(checks['deferred'])}")
        else:
            reasons.append("work in progress")
    detail = "; ".join(reasons) if reasons else state
    label = state.replace("_", " ").capitalize()
    return f"{label} on {short}: {detail}"


def _assess_pr_object(
    h: ModuleType,
    root: Path | None,
    repo: str,
    pr: dict,
    *,
    board_override: str | None = None,
    explicit_hq: str | None = None,
    explicit_issue: int | None = None,
    owns=None,
) -> dict:
    pr_num = int(pr["number"])
    gate_label, gate_column = (
        (h.load_instance(root).get("gate_label") or h.DEFAULT_GATE_LABEL,
         h.load_instance(root).get("gate_column") or h.DEFAULT_GATE_COLUMN)
        if root is not None
        else (h.DEFAULT_GATE_LABEL, h.DEFAULT_GATE_COLUMN)
    )
    checkout = _local_checkout(h, root, repo)
    head_initial = str((pr.get("head") or {}).get("sha") or "") or None
    perm_cache: dict[tuple[str, str], tuple[bool | None, str | None]] = {}

    rechecks = 0
    changed_during_read = False
    head_verified = True
    cur_pr = pr

    for attempt in range(2):
        perm_cache = {}
        head_before = str((cur_pr.get("head") or {}).get("sha") or "")
        base_ref = str((cur_pr.get("base") or {}).get("ref") or "main")
        head_ref = str((cur_pr.get("head") or {}).get("ref") or "")
        pr_raw_state = str(cur_pr.get("state") or "open").lower()
        is_draft = bool(cur_pr.get("draft"))
        is_merged = bool(cur_pr.get("merged") is True or cur_pr.get("merged_at"))

        default_branch = _trusted_default_branch(h, repo, cur_pr, checkout)
        policy, jflow_cfg = resolve_policy(
            h, root, repo, base_ref, checkout,
            default_branch=default_branch, board_override=board_override, explicit_hq=explicit_hq,
        )
        model_map = _model_vendor_map(h, root, jflow_cfg)

        linked_issues = list(h.parse_linked_issues(cur_pr.get("body") or ""))
        m_jf = re.fullmatch(r"jflow/(\d+)", head_ref)
        if m_jf and int(m_jf.group(1)) not in linked_issues:
            linked_issues.insert(0, int(m_jf.group(1)))
        if explicit_issue is not None and explicit_issue not in linked_issues:
            linked_issues.insert(0, explicit_issue)

        # Paginate complete comment history on PR and linked issue(s).
        comments: list[dict] = []
        evidence_errors: list[dict] = []
        try:
            comments.extend(_gh_paged(h, f"repos/{repo}/issues/{pr_num}/comments", "per_page=100"))
        except h.HqError as exc:
            evidence_errors.append({"code": "comments_unavailable", "area": "receipt", "message": f"Could not read PR comments: {exc}"})

        linked_issue_objs: list[dict] = []
        for inum in linked_issues:
            if inum == pr_num:
                continue
            try:
                iobj = h.gh("api", f"repos/{repo}/issues/{inum}", parse_json=True)
                if isinstance(iobj, dict):
                    linked_issue_objs.append(iobj)
            except h.HqError as exc:
                evidence_errors.append({
                    "code": "linked_issue_unavailable",
                    "area": "holds",
                    "message": f"Could not read linked issue {repo}#{inum}: {exc}",
                })
            try:
                comments.extend(_gh_paged(h, f"repos/{repo}/issues/{inum}/comments", "per_page=100"))
            except h.HqError as exc:
                evidence_errors.append({
                    "code": "linked_issue_comments_unavailable",
                    "area": "receipt",
                    "message": f"Could not read comments for linked issue {repo}#{inum}: {exc}",
                })

        reviews: list[dict] = []
        try:
            reviews = _gh_paged(h, f"repos/{repo}/pulls/{pr_num}/reviews", "per_page=100")
        except h.HqError as exc:
            evidence_errors.append({"code": "reviews_unavailable", "area": "approvals", "message": f"Could not read PR reviews: {exc}"})

        pr_commits_count = int(cur_pr.get("commits") or 0)
        if pr_commits_count == 0 and head_before:
            try:
                commits_list = _gh_paged(h, f"repos/{repo}/pulls/{pr_num}/commits", "per_page=100")
                pr_commits_count = len(commits_list)
            except h.HqError:
                pr_commits_count = 1  # assume commits exist when commits endpoint isn't stubbed

        observed_checks, checks_err = _read_ci_checks(h, repo, head_before)

        # Evaluate all evidence against head_before BEFORE final head re-verification so late pushes
        # during writer-permission, compare, suites, or board reads are caught.
        receipt, receipt_unv = _evaluate_receipt(
            h, repo, head_before, is_draft, pr_commits_count, comments, policy, model_map, checkout, perm_cache,
        )
        idents = [str(n) for n in linked_issues] + [str(pr_num)]
        suites, suites_unv = _evaluate_suites(
            checkout, idents, head_before, policy, is_draft, owns and (lambda d: owns(repo, d)))
        checks, checks_unv = _evaluate_checks(observed_checks, checks_err, policy, is_draft)
        pr_labels = [lbl["name"] for lbl in (cur_pr.get("labels") or []) if isinstance(lbl, dict) and lbl.get("name")]
        approvals, holds = _evaluate_reviews_and_holds(
            h, repo, pr_num, head_before, pr_labels, linked_issue_objs, reviews, gate_label, checkout, perm_cache,
        )

        unverified = [*evidence_errors, *receipt_unv, *suites_unv, *checks_unv]
        provisional_state = _classify_state(
            is_merged=is_merged,
            pr_raw_state=pr_raw_state,
            is_draft=is_draft,
            head_verified=head_verified,
            receipt=receipt,
            suites=suites,
            checks=checks,
            holds=holds,
            unverified=unverified,
        )

        board, board_unv = _evaluate_board(
            h, policy, repo, pr_num, linked_issues, provisional_state, holds, receipt, gate_column,
        )
        unverified.extend(board_unv)

        # Re-verify published head SHA AFTER all evidence reads have completed (for open PRs).
        if not is_merged and pr_raw_state == "open":
            try:
                pr_after = h.gh("api", f"repos/{repo}/pulls/{pr_num}", parse_json=True)
            except h.HqError as exc:
                return _unknown_assessment(
                    repo, "pr", pr_num, f"Could not re-verify PR head SHA: {exc}",
                    pr_num=pr_num, issue_num=linked_issues[0] if linked_issues else None,
                    board_project=policy.get("board"),
                )
            head_after = str((pr_after.get("head") or {}).get("sha") or "")
            changed = (
                head_after != head_before
                or str(pr_after.get("state") or "").lower() != pr_raw_state
                or bool(pr_after.get("draft")) != is_draft
                or bool(pr_after.get("merged") is True or pr_after.get("merged_at")) != is_merged
            )
            if changed:
                changed_during_read = True
                if attempt == 0:
                    rechecks = 1
                    cur_pr = pr_after
                    continue
                # Head moved again during the single recheck: hold and expose new head vs older receipt.
                head_verified = False
                cur_pr = pr_after
                head_before = head_after
                if receipt.get("sha"):
                    receipt["matches_head"] = _sha_matches(head_after, receipt["sha"], checkout)
                    if not receipt["matches_head"] and receipt.get("status") in ("valid", "valid_bookkeeping"):
                        receipt["status"] = "stale"
                unverified.append({
                    "code": "head_changed_during_read",
                    "area": "head",
                    "message": f"Pull request head moved again during re-verification to {head_after[:12]}.",
                })
                provisional_state = _classify_state(
                    is_merged=is_merged,
                    pr_raw_state=pr_raw_state,
                    is_draft=is_draft,
                    head_verified=head_verified,
                    receipt=receipt,
                    suites=suites,
                    checks=checks,
                    holds=holds,
                    unverified=unverified,
                )

        final_state = provisional_state
        if not is_merged and board["status"] == "unavailable":
            # Fail closed when a configured board cannot be read: never report ready_for_review.
            final_state = "unknown"

        pr_state_str = "merged" if is_merged else ("draft" if pr_raw_state == "open" and is_draft else ("open" if pr_raw_state == "open" else "closed_unmerged"))
        releases_dependents = bool(is_merged)

        return h.redact_data({
            "schema_version": SCHEMA_VERSION,
            "target": {
                "repo": repo,
                "kind": "pr",
                "number": pr_num,
                "pr": pr_num,
                "issue": linked_issues[0] if linked_issues else None,
                "linked_issues": linked_issues,
                "title": cur_pr.get("title"),
                "url": cur_pr.get("html_url") or f"https://github.com/{repo}/pull/{pr_num}",
            },
            "state": final_state,
            "releases_dependents": releases_dependents,
            "pr_state": pr_state_str,
            "policy": policy,
            "head": {
                "sha": head_before,
                "initial_sha": head_initial,
                "ref": head_ref,
                "base_ref": base_ref,
                "verified": head_verified,
                "changed_during_read": changed_during_read,
                "rechecks": rechecks,
                "merged": is_merged,
                "merged_at": cur_pr.get("merged_at"),
                "merge_commit_sha": cur_pr.get("merge_commit_sha"),
            },
            "receipt": receipt,
            "suites": suites,
            "checks": checks,
            "approvals": approvals,
            "holds": holds,
            "board": board,
            "unverified": unverified,
            "summary": _build_summary(final_state, head_before, receipt, checks, holds, board, unverified),
        })

    # Unreachable defensively.
    return h.redact_data(_unknown_assessment(repo, "pr", pr_num, "assessment did not converge", pr_num=pr_num))


def assess_target(
    h: ModuleType,
    root: Path | None,
    *,
    target: str | None = None,
    repo: str | None = None,
    pr: int | None = None,
    issue: int | None = None,
    board: str | None = None,
    explicit_hq: str | None = None,
    owns=None,
) -> dict:
    """Assess one PR or issue read-only. Never raises on GitHub API failures (returns `state: unknown`)."""
    if board:
        parse_board(h, board, "--board")
    nwo, kind_hint, number = _parse_cli_target(h, root, target, repo, pr, issue)
    rr_board = board or _repo_review_entry(h, root, nwo).get("board")

    if kind_hint == "pr":
        try:
            pr_obj = h.gh("api", f"repos/{nwo}/pulls/{number}", parse_json=True)
        except h.HqError as exc:
            return h.redact_data(_unknown_assessment(nwo, "pr", number, str(exc), pr_num=number, board_project=rr_board))
        if not isinstance(pr_obj, dict):
            return h.redact_data(_unknown_assessment(nwo, "pr", number, "unexpected pull request response", pr_num=number, board_project=rr_board))
        return _assess_pr_object(h, root, nwo, pr_obj, board_override=board, explicit_hq=explicit_hq, owns=owns)

    if kind_hint is None:
        # Try PR first; if 404, fall back to issue.
        try:
            pr_obj = h.gh("api", f"repos/{nwo}/pulls/{number}", parse_json=True)
            if isinstance(pr_obj, dict) and pr_obj.get("number") is not None:
                return _assess_pr_object(h, root, nwo, pr_obj, board_override=board, explicit_hq=explicit_hq, owns=owns)
        except h.HqError as exc:
            if "404" not in str(exc) and "Not Found" not in str(exc) and "no offline answer" not in str(exc):
                return h.redact_data(_unknown_assessment(nwo, "pr", number, str(exc), pr_num=number, board_project=rr_board))

    # Issue target: find linked PR, else assess the issue directly.
    try:
        issue_obj = h.gh("api", f"repos/{nwo}/issues/{number}", parse_json=True)
    except h.HqError as exc:
        return h.redact_data(_unknown_assessment(nwo, "issue", number, str(exc), issue_num=number, board_project=rr_board))
    if isinstance(issue_obj, dict) and "pull_request" in issue_obj:
        try:
            pr_obj = h.gh("api", f"repos/{nwo}/pulls/{number}", parse_json=True)
        except h.HqError as exc:
            return h.redact_data(_unknown_assessment(nwo, "pr", number, str(exc), pr_num=number, board_project=rr_board))
        return _assess_pr_object(h, root, nwo, pr_obj, board_override=board, explicit_hq=explicit_hq, owns=owns)

    try:
        linked_pr = _find_pr_for_issue(h, nwo, number)
    except h.HqError as exc:
        return h.redact_data(_unknown_assessment(nwo, "issue", number, str(exc), issue_num=number, board_project=rr_board))
    if linked_pr is not None:
        return _assess_pr_object(h, root, nwo, linked_pr, board_override=board, explicit_hq=explicit_hq, owns=owns, explicit_issue=number)

    # Issue with no pull request yet.
    gate_label, gate_column = (
        (h.load_instance(root).get("gate_label") or h.DEFAULT_GATE_LABEL,
         h.load_instance(root).get("gate_column") or h.DEFAULT_GATE_COLUMN)
        if root is not None
        else (h.DEFAULT_GATE_LABEL, h.DEFAULT_GATE_COLUMN)
    )
    checkout = _local_checkout(h, root, nwo)
    policy, _ = resolve_policy(h, root, nwo, "main", checkout, board_override=board, explicit_hq=explicit_hq)
    labels = [lbl["name"] for lbl in (issue_obj.get("labels") or []) if isinstance(lbl, dict) and lbl.get("name")]
    holds = [
        {"kind": "label", "label": lbl, "target": f"{nwo}#{number}", "reason": f"{nwo}#{number} carries hold label {lbl!r}"}
        for lbl in labels
        if lbl in (gate_label, "status:blocked")
    ]
    issue_closed = str(issue_obj.get("state") or "open").lower() == "closed"
    provisional = "blocked" if holds or issue_closed else "in_progress"
    unverified = [{"code": "no_pull_request", "area": "receipt", "message": f"No pull request found for {nwo}#{number}."}]
    receipt_stub = {
        "status": "missing", "n": None, "sha": None, "matches_head": False, "bookkeeping_only": False,
        "changed_files_after_receipt": [], "trusted": None, "independent": None, "clean": False,
        "author": None, "permission": None, "builder_vendor": None, "checker_vendor": None,
        "checker_model": None, "comment_id": None, "rows": {}, "defects": 0, "blocking_defects": 0,
        "maybes": 0, "reason": "no pull request",
    }
    board_info, board_unv = _evaluate_board(
        h, policy, nwo, None, [number], provisional, holds, receipt_stub, gate_column,
    )
    unverified.extend(board_unv)
    final_state = "unknown" if board_info["status"] == "unavailable" else provisional
    return h.redact_data({
        "schema_version": SCHEMA_VERSION,
        "target": {
            "repo": nwo,
            "kind": "issue",
            "number": number,
            "pr": None,
            "issue": number,
            "linked_issues": [number],
            "title": issue_obj.get("title"),
            "url": issue_obj.get("html_url") or f"https://github.com/{nwo}/issues/{number}",
        },
        "state": final_state,
        "releases_dependents": False,
        "pr_state": "none",
        "policy": policy,
        "head": {
            "sha": None, "initial_sha": None, "ref": None, "base_ref": None, "verified": False,
            "changed_during_read": False, "rechecks": 0, "merged": False, "merged_at": None, "merge_commit_sha": None,
        },
        "receipt": receipt_stub,
        "suites": {"status": "not_configured" if not policy["required_suites"] else "missing", "path": None, "recorded_sha": None, "matches_head": None, "required": []},
        "checks": {"status": "missing" if policy["required_checks"] else "passed", "required": [], "observed": [], "failing": [], "pending": [], "missing": list(policy["required_checks"]), "deferred": []},
        "approvals": {"status": "none", "current": [], "stale": []},
        "holds": holds,
        "board": board_info,
        "unverified": unverified,
        "summary": _build_summary(final_state, None, receipt_stub, {"deferred": []}, holds, board_info, unverified),
    })


def assess_factory(
    h: ModuleType,
    root: Path,
    *,
    repo: str | None = None,
    board: str | None = None,
    explicit_hq: str | None = None,
    factory_meta: dict | None = None,
    open_pulls_fn=None,
    owns=None,
) -> dict:
    """Assess all open pull requests across the factory's connected repos (or one `--repo`)."""
    if board:
        parse_board(h, board, "--board")
    repos = h.connected_repos(root)
    chosen = [h.pick_repo(repos, repo)] if repo else list(repos)
    items: list[dict] = []
    errors: list[str] = []

    for nwo in chosen:
        try:
            pulls = open_pulls_fn(nwo) if open_pulls_fn is not None else _gh_paged(h, f"repos/{nwo}/pulls", "state=open", "per_page=100")
        except h.HqError as exc:
            errors.append(f"{nwo}: {exc}")
            continue
        items.extend(
            _assess_pr_object(h, root, nwo, pr, board_override=board, explicit_hq=explicit_hq, owns=owns)
            for pr in sorted((p for p in pulls if isinstance(p, dict) and p.get("number") is not None), key=lambda p: int(p["number"]))
        )

    cfg = h.load_instance(root)
    meta = factory_meta or {
        "id": root.name,
        "name": str(cfg.get("name") or root.name),
        "root": str(root.resolve()),
    }
    return h.redact_data({
        "schema_version": SCHEMA_VERSION,
        "factory": meta,
        "items": items,
        "errors": errors,
    })


# ---------------------------------------------------------------- CLI entrypoint & human output

def format_assessment(item: dict) -> str:
    t = item["target"]
    ref = f"{t['repo']}#{t['number']}"
    lines = [
        f"{ref} [{item['state']}] releases_dependents={'true' if item['releases_dependents'] else 'false'}",
        f"  {item['summary']}",
    ]
    if item["head"].get("sha"):
        lines.append(f"  head: {item['head']['sha'][:12]} (verified={item['head']['verified']}, pr_state={item['pr_state']})")
    r = item["receipt"]
    if r.get("n") is not None or r.get("status"):
        lines.append(f"  receipt: {r['status']}" + (f" check-{r['n']} @ {(r['sha'] or '')[:12]}" if r.get("n") is not None else ""))
    if item["suites"]["status"] != "not_configured":
        lines.append(f"  suites: {item['suites']['status']}")
    lines.append(f"  checks: {item['checks']['status']}")
    if item["approvals"]["stale"]:
        stale = ", ".join(f"{a['user']}@{(a['approved_sha'] or '')[:7]}" for a in item["approvals"]["stale"])
        lines.append(f"  stale approvals: {stale}")
    if item["holds"]:
        lines.append(f"  holds: {'; '.join(h['reason'] for h in item['holds'])}")
    if item["board"]["configured"]:
        b = item["board"]
        lines.append(f"  board ({b['project']}): {b['status']}" + (f" ({len(b['discrepancies'])} discrepancy)" if b["discrepancies"] else ""))
    lines.extend(f"  unverified [{u['area']}]: {u['message']}" for u in item["unverified"])
    return "\n".join(lines)


def cmd_review_state(h: ModuleType, a) -> None:
    has_target = bool(a.target or a.pr is not None or a.issue is not None)
    root = h.optional_root(a.root) if has_target else h.find_root(a.root)
    explicit_hq = getattr(a, "hq", None)
    if has_target:
        result = assess_target(
            h, root,
            target=a.target,
            repo=a.repo,
            pr=a.pr,
            issue=a.issue,
            board=a.board,
            explicit_hq=explicit_hq,
        )
        if a.json:
            print(json.dumps(result, indent=2))
        else:
            print(format_assessment(result))
        return

    result = assess_factory(h, root, repo=a.repo, board=a.board, explicit_hq=explicit_hq)
    if a.json:
        print(json.dumps(result, indent=2))
        return
    if not result["items"] and not result["errors"]:
        print("No open pull requests to assess.")
        return
    parts = [format_assessment(item) for item in result["items"]]
    parts.extend(f"error: {err}" for err in result["errors"])
    print("\n\n".join(parts))
