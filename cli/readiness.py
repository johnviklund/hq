"""`hq check readiness`: read-only preflight for a factory, repo, and execution profile (#314).

Validates local configuration, governance, isolation, proof discoverability, pins, HQ policy,
and (via strictly read-only `git` and `gh` queries) external permissions, visibility, base
freshness, and optional issue dispatch gates. Never writes to repo, state, cache, or GitHub,
and never launches agents, arbitrary repo tools, or proof commands.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

if TYPE_CHECKING:
    from types import ModuleType

PROFILES = ("supervised", "unattended")
VALID_STATUSES = ("pass", "fail", "unknown", "not_configured")
EXTRA_SECRET_RE = re.compile("|".join([
    r"(?:authorization\s*:\s*(?:bearer|basic|token)\s+)[A-Za-z0-9._~+/=-]{8,}",
    r"\bbearer\s+[A-Za-z0-9._~+/=-]{12,}",
    r"\bgh[pousr]_[A-Za-z0-9]{16,}",
    r"\bgithub_pat_[A-Za-z0-9_]{16,}",
    r"https?://[^/\s:@]+:[^/\s@]+@",
]), re.IGNORECASE)
DENIAL_RE = re.compile("|".join([
    r"\bhttp\s+40[134]\b",
    r"\b40[134]\b.*\b(?:forbidden|unauthorized|not found|denied|credentials|accessible)\b",
    r"\b(?:forbidden|unauthorized|bad credentials|resource not accessible|must have push access|"
    r"permission denied|access denied|insufficient scope|insufficient permission|not permitted|"
    r"not logged into|authentication required|requires authentication|repository not found|"
    r"not found)\b",
]), re.IGNORECASE)
PROOF_HEADING_RE = re.compile(r"^#{1,4}\s+.*(?:verif|proof|test|check|quality|lint)", re.IGNORECASE)
PROOF_CMD_RE = re.compile(
    r"(?:\b(?:pytest|unittest|vitest|jest|mocha|rspec|phpunit|playwright|cypress|"
    r"ruff|mypy|pyright|flake8|eslint|oxlint|tsc|biome|"
    r"(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?:test|check|lint|verify)|"
    r"cargo\s+(?:test|check|clippy)|go\s+(?:test|vet)|"
    r"(?:make|just)\s+(?:test|check|verify)|hq\s+check\b|"
    r"python3?\s+-m\s+(?:pytest|unittest)|"
    r"uv\s+run\b.*\b(?:pytest|ruff|mypy|unittest|check)\b))",
    re.IGNORECASE,
)
PLACEHOLDER_TEXT_RE = re.compile(
    r"^(?:todo|tbd|placeholder|coming soon|fill in|describe .*|<[^>]+>|[-\u2013\u2014.*#\s]+)$",
    re.IGNORECASE,
)
VERIFY_SKILL_GLOBS = (
    ".agents/skills/verify*/SKILL.md",
    ".github/skills/verify*/SKILL.md",
    ".claude/skills/verify*/SKILL.md",
    "skills/verify*/SKILL.md",
)
PROOF_DOC_NAMES = ("AGENTS.md", "CLAUDE.md", "README.md", "CONTRIBUTING.md")
OPERATOR_ISSUE_REASONS = frozenset({
    "unconnected_repo", "conductor_lock_active", "already_leased", "active_run",
    "spec_missing_base", "spec_stale_base", "base_tip_unknown", "prerequisite_unreadable",
})


def redact_text(h: ModuleType, text: str) -> str:
    """Redact SECRET_RE plus auth headers, bearer tokens, short GH tokens, and URL credentials."""
    return EXTRA_SECRET_RE.sub("[redacted]", h.redact(str(text)))


def redact_obj(h: ModuleType, value):
    """Recursively redact every string inside a JSON-ready structure."""
    if isinstance(value, str):
        return redact_text(h, value)
    if isinstance(value, list):
        return [redact_obj(h, item) for item in value]
    if isinstance(value, dict):
        return {redact_text(h, str(k)) if isinstance(k, str) else k: redact_obj(h, v) for k, v in value.items()}
    return value


def _first_line(h: ModuleType, text: str) -> str:
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    return redact_text(h, lines[0]) if lines else "command failed"


def _classify_gh_error(text: str) -> str:
    if "gh cli is not installed" in text.lower():
        return "unreachable"
    return "denied" if DENIAL_RE.search(text) else "unreachable"


def _git_readonly(path: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)


def _scan_secrets(h: ModuleType, base: Path, paths: list[Path]) -> list[str]:
    """Check `paths` for SECRET_RE and EXTRA_SECRET_RE without echoing matched lines."""
    errors = list(h.check_secrets(base, paths))
    seen = set(errors)
    for path in paths:
        if not path.is_file():
            continue
        try:
            rel = path.relative_to(base).as_posix()
        except ValueError:
            rel = path.name
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for idx, line in enumerate(lines, 1):
            if EXTRA_SECRET_RE.search(line):
                msg = f"{rel}:{idx}: looks like it contains a secret; remove it"
                if msg not in seen:
                    seen.add(msg)
                    errors.append(msg)
    return errors


def _make_check(h: ModuleType, check_id: str, scope: str, status: str, message: str, *,
                owner: str | None = None, remedy: str | None = None) -> dict:
    if status in ("pass", "not_configured"):
        owner = remedy = None
    return {
        "id": check_id, "scope": scope, "status": status,
        "message": redact_text(h, message),
        "owner": owner,
        "remedy": redact_text(h, remedy) if remedy else None,
    }


def _gh_err_check(h: ModuleType, check_id: str, scope: str, kind: str | None,
                  denied_msg: str, denied_remedy: str, unreach_msg: str, unreach_remedy: str) -> dict:
    if kind == "denied":
        return _make_check(h, check_id, scope, "fail", denied_msg, owner="human", remedy=denied_remedy)
    return _make_check(h, check_id, scope, "unknown", unreach_msg, owner="operator", remedy=unreach_remedy)


class _GhProbe:
    """Read-only `gh` query cache shared across one readiness invocation."""

    def __init__(self, h: ModuleType):
        self.h = h
        self._repos: dict[str, tuple[dict | None, str | None, str | None]] = {}
        self._user: tuple[bool, str | None, str | None, str | None] = (False, None, None, None)
        self._perms: dict[tuple[str, str], tuple[str | None, str | None, str | None]] = {}
        self._tips: dict[tuple[str, str], tuple[str | None, str | None, str | None]] = {}

    def repo_info(self, nwo: str) -> tuple[dict | None, str | None, str | None]:
        key = nwo.casefold()
        if key not in self._repos:
            try:
                data = self.h.gh("api", f"repos/{nwo}", parse_json=True)
            except (self.h.HqError, OSError, ValueError, TypeError) as exc:
                self._repos[key] = (None, _classify_gh_error(str(exc)), _first_line(self.h, str(exc)))
            else:
                self._repos[key] = (data, None, None) if isinstance(data, dict) else (
                    None, "unreachable", "gh api repos returned non-object JSON"
                )
        return self._repos[key]

    def viewer(self) -> tuple[str | None, str | None, str | None]:
        if not self._user[0]:
            try:
                data = self.h.gh("api", "user", parse_json=True)
            except (self.h.HqError, OSError, ValueError, TypeError) as exc:
                self._user = (True, None, _classify_gh_error(str(exc)), _first_line(self.h, str(exc)))
            else:
                who = data.get("login").strip() if isinstance(data, dict) and isinstance(data.get("login"), str) else ""
                self._user = (True, who, None, None) if who else (True, None, "unreachable", "gh api user returned no login")
        return self._user[1], self._user[2], self._user[3]

    def collaborator_permission(self, nwo: str, login: str) -> tuple[str | None, str | None, str | None]:
        key = (nwo.casefold(), login.casefold())
        if key not in self._perms:
            try:
                data = self.h.gh("api", f"repos/{nwo}/collaborators/{login}/permission", parse_json=True)
            except (self.h.HqError, OSError, ValueError, TypeError) as exc:
                self._perms[key] = (None, _classify_gh_error(str(exc)), _first_line(self.h, str(exc)))
            else:
                perm = data.get("permission") if isinstance(data, dict) and isinstance(data.get("permission"), str) else None
                self._perms[key] = (perm.strip().lower(), None, None) if perm else (
                    None, "unreachable", "gh collaborator permission response missing permission field"
                )
        return self._perms[key]

    def branch_tip(self, nwo: str, branch: str) -> tuple[str | None, str | None, str | None]:
        key = (nwo.casefold(), branch)
        if key not in self._tips:
            try:
                data = self.h.gh("api", f"repos/{nwo}/commits/{quote(branch, safe='')}", parse_json=True)
            except (self.h.HqError, OSError, ValueError, TypeError) as exc:
                self._tips[key] = (None, _classify_gh_error(str(exc)), _first_line(self.h, str(exc)))
            else:
                sha = data.get("sha").strip() if isinstance(data, dict) and isinstance(data.get("sha"), str) else ""
                self._tips[key] = (sha, None, None) if sha and re.fullmatch(r"[0-9a-fA-F]{7,40}", sha) else (
                    None, "unreachable", f"gh commit lookup for {nwo}@{branch} returned no valid SHA"
                )
        return self._tips[key]


# ---------------------------------------------------------------- factory checks

def _check_factory_config(h: ModuleType, root: Path) -> tuple[dict, dict]:
    cfg = h.load_instance(root)
    errors = h.check_instance(root, lanes=True) + _scan_secrets(h, root, [root / "hq.yml"])
    if errors:
        return cfg, _make_check(h, "factory_config", "factory", "fail", "; ".join(errors),
                                owner="operator", remedy="Fix hq.yml schema, lanes, and remove any secret values.")
    return cfg, _make_check(h, "factory_config", "factory", "pass", "hq.yml schema and lanes are valid")


def _check_product_purpose(h: ModuleType, root: Path) -> dict:
    path = root / "PRODUCT.md"
    if not path.is_file():
        return _make_check(h, "product_purpose", "factory", "fail", "PRODUCT.md is missing",
                           owner="human", remedy="Create PRODUCT.md describing this factory's purpose and desired outcomes.")
    sec = _scan_secrets(h, root, [path])
    if sec:
        return _make_check(h, "product_purpose", "factory", "fail", "; ".join(sec),
                           owner="human", remedy="Remove secrets from PRODUCT.md.")
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return _make_check(h, "product_purpose", "factory", "fail", f"PRODUCT.md cannot be read: {type(exc).__name__}",
                           owner="human", remedy="Ensure PRODUCT.md is readable UTF-8 text describing the factory's purpose.")
    prose_lines = []
    for line in h.strip_comments(raw).splitlines():
        s = line.strip()
        if not s or s.startswith("#") or re.fullmatch(r"[-=*_`~|:\s]+", s):
            continue
        item = re.sub(r"^[-*+]\s+", "", s).strip()
        if item and not PLACEHOLDER_TEXT_RE.fullmatch(item):
            prose_lines.append(item)
    if len(" ".join(prose_lines)) < 10:
        return _make_check(h, "product_purpose", "factory", "fail", "PRODUCT.md has no substantive purpose statement",
                           owner="human", remedy="Write a concrete purpose statement in PRODUCT.md explaining what this factory produces.")
    return _make_check(h, "product_purpose", "factory", "pass", "PRODUCT.md defines factory purpose")


def _check_owners_and_codeowners(h: ModuleType, root: Path, cfg: dict) -> list[dict]:
    results = []
    owners = cfg.get("owners")
    if owners is None:
        results.append(_make_check(h, "owners", "factory", "fail", "hq.yml is missing owners", owner="human",
                                   remedy="Set `owners: [<github-login>]` in hq.yml to name the human owners who approve gated work."))
        owners_valid = False
    else:
        owner_errors = h.check_owners(owners)
        owners_valid = not owner_errors
        if owner_errors:
            results.append(_make_check(h, "owners", "factory", "fail", "; ".join(owner_errors), owner="human",
                                       remedy="Fix `owners` in hq.yml to list valid GitHub logins."))
        else:
            results.append(_make_check(h, "owners", "factory", "pass",
                                       f"hq.yml owners configured ({', '.join(str(o) for o in owners)})"))

    co_path = root / ".github" / "CODEOWNERS"
    co_secrets = _scan_secrets(h, root, [co_path]) if co_path.is_file() else []
    if co_secrets:
        results.append(_make_check(h, "codeowners", "factory", "fail", "; ".join(co_secrets),
                                   owner="human", remedy="Remove secrets from .github/CODEOWNERS."))
    elif not co_path.is_file():
        results.append(_make_check(h, "codeowners", "factory", "fail", ".github/CODEOWNERS is missing", owner="human",
                                   remedy="Add .github/CODEOWNERS covering hq.yml, roster.yml, routing.yml, and .github/ with logins from hq.yml owners."))
    elif not owners_valid:
        results.append(_make_check(h, "codeowners", "factory", "fail", ".github/CODEOWNERS cannot be verified without valid hq.yml owners",
                                   owner="human", remedy="Set valid `owners` in hq.yml and align .github/CODEOWNERS with those logins."))
    else:
        co_errors = h.check_codeowners(root)
        if co_errors:
            results.append(_make_check(h, "codeowners", "factory", "fail", "; ".join(co_errors), owner="human",
                                       remedy="Update .github/CODEOWNERS so hq.yml, roster.yml, routing.yml, and .github/ are owned by logins in hq.yml owners."))
        else:
            results.append(_make_check(h, "codeowners", "factory", "pass", ".github/CODEOWNERS guards factory config for hq.yml owners"))
    return results


def _fallback_errors(h: ModuleType, where: str, seat: dict, step: str, roles: dict, harnesses: dict,
                     seen_chain: set[tuple[str, str, str, str]] | None = None, depth: int = 0) -> list[str]:
    if not isinstance(seat, dict) or seat.get("fallback") is None:
        return []
    if depth > 10:
        return [f"{where}.fallback: fallback chain exceeds maximum depth"]
    fb = seat["fallback"]
    errs = h.check_seat(f"{where}.fallback", fb, step, roles, harnesses, top=False)
    if errs or not isinstance(fb, dict):
        return errs
    def _sig(s: dict) -> tuple[str, str, str, str]:
        return (str(s.get("harness") or ""), str(s.get("vendor") or ""), str(s.get("model") or ""), str(s.get("effort") or ""))

    chain = set(seen_chain or {_sig(seat)})
    fb_sig = _sig(fb)
    if fb_sig in chain:
        return [f"{where}.fallback: fallback repeats seat {fb_sig[0]}/{fb_sig[1]}:{fb_sig[2]} ({fb_sig[3]})"]
    chain.add(fb_sig)
    return _fallback_errors(h, f"{where}.fallback", fb, step, roles, harnesses, chain, depth + 1)


def _repo_override_seats(h: ModuleType, roster: dict, repo: str) -> dict:
    seats = h.roster_repo(roster, repo).get("seats")
    return seats if isinstance(seats, dict) else {}


def _check_roster_seats(h: ModuleType, root: Path, target_repos: list[str]) -> list[dict]:
    results = []
    sec_errors = _scan_secrets(h, root, h.seat_files(root))
    roles, role_errors = h.load_roles(root)
    harnesses, harness_errors = h.load_harnesses(root)

    if not (root / "roster.yml").is_file():
        rh_errors = [*role_errors, *harness_errors]
        if not roles:
            rh_errors.append("no agents/*.yml role definitions found")
        if not harnesses:
            rh_errors.append("no harnesses/*.yml harness definitions found")
        results.append(_make_check(
            h, "roles_and_harnesses", "factory", "fail" if rh_errors else "pass",
            "; ".join(rh_errors) if rh_errors else "roles and harnesses are valid",
            owner="operator", remedy="Add valid agents/*.yml roles and harnesses/*.yml harness definitions.",
        ))
        results.append(_make_check(
            h, "seats", "factory", "fail", "roster.yml is missing", owner="operator",
            remedy="Create roster.yml defining spec, build, and check seats backed by agents/*.yml and harnesses/*.yml.",
        ))
        return results

    try:
        roster = h.load_roster(root)
    except h.HqError as exc:
        return [_make_check(h, "seats", "factory", "fail", str(exc), owner="operator",
                            remedy="Fix roster.yml syntax so it is a valid YAML mapping.")]

    seats_map = roster.get("seats") if isinstance(roster.get("seats"), dict) else {}

    # 1. Roles and harnesses referenced by primary seats
    rh_errs = [*sec_errors, *role_errors, *harness_errors]
    if not roles:
        rh_errs.append("no agents/*.yml role definitions found")
    if not harnesses:
        rh_errs.append("no harnesses/*.yml harness definitions found")

    def _collect_rh(where: str, seat, step: str) -> None:
        if not isinstance(seat, dict):
            return
        role = seat.get("role")
        if not isinstance(role, str) or role not in roles:
            rh_errs.append(f"{where}: role '{role}' has no agents/{role}.yml")
        elif step not in roles[role]["steps"]:
            rh_errs.append(f"{where}: role '{role}' does not fill the {step} step (agents/{role}.yml steps)")
        harness = seat.get("harness")
        if isinstance(harness, str) and harness.strip():
            if harness not in harnesses:
                rh_errs.append(f"{where}: harness '{harness}' has no harnesses/{harness}.yml")
            else:
                offered = harnesses[harness].get("models", {})
                vendor, model = seat.get("vendor"), seat.get("model")
                if not isinstance(vendor, str) or vendor not in offered:
                    rh_errs.append(f"{where}: harness '{harness}' offers no vendor '{vendor}'")
                elif model not in offered[vendor]:
                    rh_errs.append(f"{where}: harness '{harness}' does not offer model '{model}' for vendor '{vendor}'")

    for step in h.SEAT_STEPS:
        if step in seats_map:
            _collect_rh(f"roster.yml seats.{step}", seats_map[step], step)
    if "other_vendor" in roster:
        _collect_rh("roster.yml other_vendor", roster["other_vendor"], "check")
    for repo in target_repos:
        for step, seat in _repo_override_seats(h, roster, repo).items():
            if step in h.SEAT_STEPS:
                _collect_rh(f"roster.yml repos.{repo}.seats.{step}", seat, step)

    rh_errs = list(dict.fromkeys(rh_errs))
    results.append(_make_check(
        h, "roles_and_harnesses", "factory", "fail" if rh_errs else "pass",
        "; ".join(rh_errs) if rh_errs else "roles and harnesses match roster.yml seats",
        owner="operator", remedy="Add or fix the missing agents/*.yml role or harnesses/*.yml harness definition.",
    ))

    # 2. Primary seats & roster schema
    seat_errs = []
    if type(roster.get("schema_version")) is not int or roster["schema_version"] != 1:
        seat_errs.append("roster.yml: schema_version must be 1")
    allowed = {"schema_version", "seats", "different_vendors", "other_vendor", "tools", "secrets", "repos", "rules"}
    seat_errs.extend(f"roster.yml: unknown key '{k}'" for k in roster if k not in allowed)
    if not isinstance(roster.get("seats"), dict):
        seat_errs.append("roster.yml: seats must map jflow steps to seats")
    else:
        seat_errs.extend(f"roster.yml: seats.{k} is not a jflow step; use {', '.join(h.SEAT_STEPS)}"
                         for k in seats_map if k not in h.SEAT_STEPS)
        seat_errs.extend(f"roster.yml: seats.{k} is missing" for k in ("spec", "build", "check") if k not in seats_map)
        for step in h.SEAT_STEPS:
            if step in seats_map:
                no_fb = {k: v for k, v in seats_map[step].items() if k != "fallback"} if isinstance(seats_map[step], dict) else seats_map[step]
                seat_errs.extend(h.check_seat(f"roster.yml seats.{step}", no_fb, step, roles, harnesses))
    if "other_vendor" in roster:
        other = roster["other_vendor"]
        no_fb = {k: v for k, v in other.items() if k != "fallback"} if isinstance(other, dict) else other
        seat_errs.extend(h.check_seat("roster.yml other_vendor", no_fb, "check", roles, harnesses))
    if "rules" in roster:
        seat_errs.extend(h.check_locked_rules("roster.yml", roster["rules"]))
    seat_errs.extend(h.names_list("roster.yml: tools", roster.get("tools", [])))
    seat_errs.extend(h.names_list("roster.yml: secrets", roster.get("secrets", []), secret_names=True))
    seat_errs.extend(h.pool_vendor_errors(roster, seats_map))

    roster_repos = roster.get("repos", {})
    if not isinstance(roster_repos, dict):
        seat_errs.append("roster.yml: repos must map owner/name to per-repo seats")
    else:
        listed = h.load_instance(root).get("repos")
        connected = {r.casefold() for r in listed if isinstance(r, str)} if isinstance(listed, list) else set()
        for repo_key, entry in roster_repos.items():
            where = f"roster.yml repos.{repo_key}"
            if str(repo_key).casefold() not in connected:
                seat_errs.append(f"{where}: {repo_key} is not a connected repo in hq.yml repos")
            if not isinstance(entry, dict) or set(entry) != {"seats"} or not isinstance(entry["seats"], dict):
                seat_errs.append(f"{where}: must be a map with only seats")
                continue
            for step, seat in entry["seats"].items():
                if step not in h.SEAT_STEPS:
                    seat_errs.append(f"{where}.seats.{step} is not a jflow step; use {', '.join(h.SEAT_STEPS)}")
                else:
                    no_fb = {k: v for k, v in seat.items() if k != "fallback"} if isinstance(seat, dict) else seat
                    seat_errs.extend(h.check_seat(f"{where}.seats.{step}", no_fb, step, roles, harnesses, override=True))

    if not seat_errs and not rh_errs and not h.check_roster(root)[0]:
        seat_errs.extend(h.check_own_seats(root))

    rh_set = set(rh_errs)
    seat_errs = [e for e in dict.fromkeys(seat_errs) if e not in rh_set]
    results.append(_make_check(
        h, "seats", "factory", "fail" if seat_errs else "pass",
        "; ".join(seat_errs) if seat_errs else "spec, build, and check seats are configured",
        owner="operator", remedy="Update roster.yml so spec, build, and check seats (and any per-repo overrides) are complete and valid.",
    ))

    # 3. Seat fallbacks
    fb_errs = []
    for step in h.SEAT_STEPS:
        if step in seats_map and isinstance(seats_map[step], dict):
            fb_errs.extend(_fallback_errors(h, f"roster.yml seats.{step}", seats_map[step], step, roles, harnesses))
    if isinstance(roster.get("other_vendor"), dict):
        fb_errs.extend(_fallback_errors(h, "roster.yml other_vendor", roster["other_vendor"], "check", roles, harnesses))
    if isinstance(roster_repos, dict):
        for repo_key, entry in roster_repos.items():
            if isinstance(entry, dict) and isinstance(entry.get("seats"), dict):
                for step, seat in entry["seats"].items():
                    if step in h.SEAT_STEPS and isinstance(seat, dict):
                        fb_errs.extend(_fallback_errors(h, f"roster.yml repos.{repo_key}.seats.{step}", seat, step, roles, harnesses))
    fb_errs = list(dict.fromkeys(fb_errs))
    results.append(_make_check(
        h, "seat_fallbacks", "factory", "fail" if fb_errs else "pass",
        "; ".join(fb_errs) if fb_errs else "all configured seat fallbacks are valid",
        owner="operator", remedy="Fix invalid or cyclic fallback seats in roster.yml (or set fallback: null).",
    ))

    # 4. Distinct vendors
    vendor_errs = []
    if roster.get("different_vendors") is False:
        vendor_errs.append("roster.yml sets different_vendors: false; readiness requires distinct build and check vendors")
    elif "different_vendors" in roster and type(roster["different_vendors"]) is not bool:
        vendor_errs.append("roster.yml: different_vendors must be true or false")
    scopes = [("", seats_map)] + [
        (f" repos.{repo}", {**seats_map, **override})
        for repo in target_repos if (override := _repo_override_seats(h, roster, repo))
    ]
    missing_pair = False
    for suffix, merged in scopes:
        build = merged.get("build") if isinstance(merged.get("build"), dict) else {}
        check = merged.get("check") if isinstance(merged.get("check"), dict) else {}
        bv, cv = build.get("vendor"), check.get("vendor")
        if not (isinstance(bv, str) and bv.strip() and isinstance(cv, str) and cv.strip()):
            missing_pair = True
        elif bv.casefold() == cv.casefold():
            vendor_errs.append(f"roster.yml{suffix}: build and check seats share vendor '{bv}'; configure distinct vendors")
    vendor_errs = list(dict.fromkeys(vendor_errs))
    if vendor_errs:
        results.append(_make_check(h, "distinct_vendors", "factory", "fail", "; ".join(vendor_errs), owner="operator",
                                   remedy="Assign build and check seats in roster.yml to different model vendors and keep different_vendors enabled."))
    elif missing_pair:
        results.append(_make_check(h, "distinct_vendors", "factory", "fail",
                                   "cannot verify distinct vendors because build or check seat vendor is missing",
                                   owner="operator", remedy="Configure both build and check seats with distinct vendors in roster.yml."))
    else:
        results.append(_make_check(h, "distinct_vendors", "factory", "pass", "build and check seats use distinct vendors"))
    return results


def _check_skills_pin(h: ModuleType, root: Path) -> dict:
    pin_path = root / "skills" / "j-skills.yml"
    if not pin_path.exists() and not pin_path.is_symlink():
        return _make_check(h, "skills_pin", "factory", "not_configured", "skills/j-skills.yml is not configured")
    sec_errs = _scan_secrets(h, root, [pin_path, *h.overlay_files(root)])
    if sec_errs:
        return _make_check(h, "skills_pin", "factory", "fail", "; ".join(sec_errs),
                           owner="operator", remedy="Remove secrets from skills/j-skills.yml and overlays/j-skills/.")
    try:
        pin = h.load_pin(root)
    except (h.HqError, OSError, UnicodeError, h.yaml.YAMLError) as exc:
        return _make_check(h, "skills_pin", "factory", "fail", f"skills/j-skills.yml cannot be read: {type(exc).__name__}",
                           owner="operator", remedy="Fix skills/j-skills.yml YAML syntax with repo, version, 40-char ref SHA, and skills list.")
    if not isinstance(pin, dict):
        return _make_check(h, "skills_pin", "factory", "fail", "skills/j-skills.yml must be a YAML map",
                           owner="operator", remedy="Fix skills/j-skills.yml to map repo, version, ref (40-char SHA), and skills.")
    errors = [f"skills/j-skills.yml: missing '{key}'" for key in ("repo", "version", "ref", "skills") if not pin.get(key)]
    if pin.get("repo") is not None and (not isinstance(pin["repo"], str) or not pin["repo"].strip()):
        errors.append("skills/j-skills.yml: repo must be non-empty text")
    if pin.get("ref") is not None and not (isinstance(pin["ref"], str) and re.fullmatch(r"[0-9a-f]{40}", pin["ref"])):
        errors.append("skills/j-skills.yml: ref must be a full 40-character commit SHA, so the pin can't move")
    skills = pin.get("skills")
    skills_valid = isinstance(skills, list) and bool(skills) and all(isinstance(s, str) and s.strip() for s in skills)
    if skills is not None and not skills_valid:
        errors.append("skills/j-skills.yml: skills must be a non-empty list of skill names")
    if skills_valid and isinstance(pin.get("repo"), str):
        for ov in h.overlay_files(root):
            try:
                fm, _ = h.split_front_matter(ov.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, h.yaml.YAMLError) as exc:
                errors.append(f"{ov.relative_to(root)}: invalid front matter: {type(exc).__name__}")
                continue
            if fm is not None and not isinstance(fm, dict):
                errors.append(f"{ov.relative_to(root)}: front matter must be a YAML map")
        if not errors:
            errors.extend(h.check_skills(root))
    errors = list(dict.fromkeys(errors))
    if errors:
        return _make_check(h, "skills_pin", "factory", "fail", "; ".join(errors), owner="operator",
                           remedy="Update skills/j-skills.yml with a valid full 40-character commit SHA and matching overlays.")
    return _make_check(h, "skills_pin", "factory", "pass", f"skills/j-skills.yml pinned to {pin['repo']}@{str(pin['ref'])[:12]}")


def _check_hq_policy(h: ModuleType, root: Path, explicit_hq: str | None) -> tuple[dict | None, dict]:
    cfg = h.load_instance(root)
    decl_errs = h.org.check_declared(h, cfg)
    if decl_errs:
        return None, _make_check(h, "hq_policy", "factory", "fail", "; ".join(decl_errs), owner="operator",
                                 remedy="Set hq.yml `hq:` to your HQ repo as owner/name, or remove it for a standalone factory.")
    declared = cfg.get("hq")
    try:
        host = h.org.read_host(h)
    except h.HqError as exc:
        return None, _make_check(h, "hq_policy", "factory", "fail", str(exc), owner="operator",
                                 remedy="Fix ~/.config/hq/factories.yml so `hq:` and `paths:` match the current schema.")
    try:
        hq_dir, source = h.org.host_hq(h, explicit_hq, host)
    except h.HqError as exc:
        return None, _make_check(h, "hq_policy", "factory", "fail", str(exc), owner="operator",
                                 remedy=f"Point at a valid HQ checkout ({h.org.HOW_TO_POINT}).")

    if hq_dir is None:
        if declared:
            return None, _make_check(h, "hq_policy", "factory", "fail",
                                     f"hq.yml declares hq: {declared}, but this host has no HQ checkout configured",
                                     owner="operator", remedy=f"Clone HQ {declared} and {h.org.HOW_TO_POINT}.")
        return None, _make_check(h, "hq_policy", "factory", "pass", "standalone factory (no HQ configured)")

    org_data, read_errs = h.org.read_org(h, hq_dir)
    factory_id = h.org.factory_repo(h, root, host)
    raw_factories = org_data.get("factories") if isinstance(org_data, dict) else None
    listed = (
        bool(factory_id)
        and isinstance(raw_factories, list)
        and any(isinstance(f, str) and f.casefold() == factory_id for f in raw_factories)
    )
    if not declared and not listed and not read_errs and isinstance(raw_factories, list):
        return None, _make_check(h, "hq_policy", "factory", "pass", "standalone factory (not linked to or listed by the host HQ)")

    org_errors = h.org.check_org(h, hq_dir)
    if org_errors:
        return None, _make_check(h, "hq_policy", "factory", "fail", f"HQ at {hq_dir} failed org check: " + "; ".join(org_errors),
                                 owner="human", remedy=f"Fix org.yml errors in HQ checkout {hq_dir} (`hq org check`).")

    hq_info = {"repo": h.git_origin(hq_dir), "path": hq_dir, "source": source, "org": org_data,
               "factory": factory_id, "declared": declared, "listed": listed}
    viol = h.org.violations(h, root, hq_info)
    if viol:
        return hq_info, _make_check(h, "hq_policy", "factory", "fail", "; ".join(viol), owner="human",
                                    remedy="Align hq.yml, roster.yml, and HQ org.yml so registration, owners, data rules, and principles match.")
    return hq_info, _make_check(h, "hq_policy", "factory", "pass", f"factory complies with HQ {hq_info['repo'] or hq_dir}")


def _submodule_origin(h: ModuleType, base: Path, rel_path: str, brain_path: Path) -> str | None:
    if (brain_path / ".git").exists():
        origin = h.git_origin(brain_path)
        if origin:
            return origin
    gm = base / ".gitmodules"
    if not gm.is_file():
        return None
    r = _git_readonly(base, "config", "--file", str(gm), "--get-regexp", r"^submodule\..*\.(path|url)$")
    if r.returncode != 0:
        return None
    paths: dict[str, str] = {}
    urls: dict[str, str] = {}
    for line in r.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and (m := re.match(r"^submodule\.(.+)\.(path|url)$", parts[0])):
            (paths if m.group(2) == "path" else urls)[m.group(1)] = parts[1].strip()
    target = Path(rel_path).as_posix().rstrip("/")
    for name, spath in paths.items():
        if Path(spath).as_posix().rstrip("/") == target and name in urls and (om := h.ORIGIN_RE.search(urls[name])):
            return om.group(1).casefold()
    return None


def _repo_visibility_status(h: ModuleType, probe: _GhProbe, nwo: str) -> tuple[str | None, str | None, str | None]:
    data, kind, err = probe.repo_info(nwo)
    if data is None:
        return None, kind, err
    vis, _, _ = h.privacy._parse_repo_visibility(data)
    if vis == "unknown":
        return None, "unknown_visibility", f"{nwo} visibility could not be verified from GitHub response"
    return vis, None, None


def _brain_visibility_check(h: ModuleType, probe: _GhProbe, nwo: str, *,
                            pass_msg: str, public_msg: str, public_remedy: str,
                            label: str) -> dict:
    vis, kind, err = _repo_visibility_status(h, probe, nwo)
    if vis == "public":
        return _make_check(h, "brain_isolation", "factory", "fail", public_msg, owner="human", remedy=public_remedy)
    if vis in ("private", "internal"):
        return _make_check(h, "brain_isolation", "factory", "pass", pass_msg.format(vis=vis))
    return _gh_err_check(
        h, "brain_isolation", "factory", kind,
        f"cannot verify visibility of {label} {nwo}: {err}",
        f"Grant gh read access to {nwo} so private brain isolation can be verified.",
        f"visibility of {label} {nwo} is unknown: {err}",
        f"Restore gh access to verify {nwo} is private before unattended runs.",
    )


def _check_brain_isolation(h: ModuleType, root: Path, cfg: dict, probe: _GhProbe) -> dict:
    brain_rel = cfg.get("brain")
    root_res, main = root.resolve(), h.main_checkout(root.resolve())
    if not isinstance(brain_rel, str) or not brain_rel.strip():
        return _make_check(h, "brain_isolation", "factory", "fail", "hq.yml has no brain configured", owner="operator",
                           remedy="Initialize a private factory brain (`hq brain init`) and isolate it in a private repo, submodule, or gitignored folder.")
    rel_p = Path(brain_rel)
    if rel_p.is_absolute() or brain_rel.startswith("~"):
        return _make_check(h, "brain_isolation", "factory", "fail", f"hq.yml brain path {brain_rel!r} must stay inside the factory repo",
                           owner="operator", remedy="Set hq.yml `brain:` to a relative path inside the factory directory (such as `brain`).")
    cands = ((root_res / rel_p).resolve(), (main / rel_p).resolve())
    if not cands[0].is_relative_to(root_res) or not cands[1].is_relative_to(main):
        return _make_check(h, "brain_isolation", "factory", "fail", f"hq.yml brain path {brain_rel!r} escapes the factory directory",
                           owner="operator", remedy="Keep hq.yml `brain:` inside the factory directory.")
    brain_path = next((c for c in cands if (c / "raw").is_dir()), None)
    if brain_path is None:
        return _make_check(h, "brain_isolation", "factory", "fail", f"brain directory '{brain_rel}' is missing or uninitialized (no raw/ directory)",
                           owner="operator", remedy="Initialize the factory brain with `hq brain init` or populate the private brain submodule.")

    git_base = root_res if (root_res / ".git").exists() else (main if (main / ".git").exists() else None)
    rel_posix = rel_p.as_posix().rstrip("/")
    if git_base is not None:
        stage = _git_readonly(git_base, "ls-files", "--stage", "--", rel_posix)
        modes = {line.split()[0] for line in stage.stdout.splitlines() if line.strip()} if stage.returncode == 0 else set()
        if modes - {"160000"}:
            f_origin = h.git_origin(git_base)
            if not f_origin:
                return _make_check(h, "brain_isolation", "factory", "unknown",
                                   f"{rel_posix}/ is tracked in git, but the factory repo has no GitHub origin to verify private visibility",
                                   owner="human", remedy="Verify the factory repo is private on GitHub, or move brain/ to a private submodule or gitignored folder.")
            return _brain_visibility_check(
                h, probe, f_origin, label=f"factory repo tracking {rel_posix}/",
                pass_msg=f"{rel_posix}/ is isolated inside {{vis}} factory repo {f_origin}",
                public_msg=f"{rel_posix}/ is tracked directly in public factory repo {f_origin}",
                public_remedy=f"Move {rel_posix}/ into a private repository submodule (or gitignore it), or make {f_origin} private.",
            )
        if modes == {"160000"}:
            sub_origin = _submodule_origin(h, git_base, rel_posix, brain_path)
            if not sub_origin:
                return _make_check(h, "brain_isolation", "factory", "unknown",
                                   f"{rel_posix}/ submodule has no GitHub origin to verify private visibility",
                                   owner="human", remedy="Point the brain submodule at a private GitHub repository.")
            return _brain_visibility_check(
                h, probe, sub_origin, label="brain submodule",
                pass_msg=f"{rel_posix}/ is isolated in {{vis}} submodule {sub_origin}",
                public_msg=f"{rel_posix}/ submodule points to public repository {sub_origin}",
                public_remedy=f"Make brain repository {sub_origin} private so factory memory stays isolated.",
            )
        ignored = _git_readonly(git_base, "check-ignore", "-q", rel_posix).returncode == 0
        f_origin = h.git_origin(git_base)
        if not ignored:
            if not f_origin:
                return _make_check(h, "brain_isolation", "factory", "unknown",
                                   f"{rel_posix}/ is not gitignored in a git factory repo without a GitHub origin to verify private visibility",
                                   owner="human", remedy=f"Add {rel_posix}/ to .gitignore or verify the factory repo is private on GitHub.")
            vis_check = _brain_visibility_check(
                h, probe, f_origin, label=f"factory repo containing unignored {rel_posix}/",
                pass_msg=f"{rel_posix}/ is inside {{vis}} factory repo {f_origin}",
                public_msg=f"{rel_posix}/ is neither gitignored nor a private submodule in public factory repo {f_origin}",
                public_remedy=f"Add {rel_posix}/ to .gitignore or isolate it as a private git submodule.",
            )
            if vis_check["status"] != "pass":
                return vis_check

    if (brain_path / ".git").exists() and (b_origin := h.git_origin(brain_path)):
        return _brain_visibility_check(
            h, probe, b_origin, label="brain repository",
            pass_msg=f"brain is isolated in {{vis}} repository {b_origin}",
            public_msg=f"brain repository {b_origin} is public",
            public_remedy=f"Make {b_origin} private so factory knowledge is not exposed publicly.",
        )
    return _make_check(h, "brain_isolation", "factory", "pass", f"private brain directory '{brain_rel}' is initialized and not tracked publicly")


def _check_workflows(h: ModuleType, base: Path) -> tuple[list[Path], list[str]]:
    wf_dir = base / ".github" / "workflows"
    wf_files = sorted([*wf_dir.glob("*.yml"), *wf_dir.glob("*.yaml")]) if wf_dir.is_dir() else []
    errors = _scan_secrets(h, base, wf_files) if wf_files else []
    for wf in wf_files:
        data, werrs = h.read_yaml(base, wf)
        if werrs:
            errors.extend(werrs)
        elif not isinstance(data, dict) or not data.get("jobs"):
            errors.append(f"{wf.relative_to(base).as_posix()}: workflow must define jobs")
    return wf_files, errors


def _check_factory_ci_and_gates(h: ModuleType, root: Path, cfg: dict) -> dict:
    errors = []
    if not isinstance(cfg.get("gate_label"), str) or not cfg["gate_label"].strip():
        errors.append("hq.yml: gate_label must be set")
    if not isinstance(cfg.get("gate_column"), str) or not cfg["gate_column"].strip():
        errors.append("hq.yml: gate_column must be set")
    errors.extend(h.check_jflow_config(root)[0])
    if (root / "benchmarks").is_dir():
        errors.extend(h.check_benchmarks(root))
    wf_files, wf_errors = _check_workflows(h, root)
    if not wf_files:
        errors.append(".github/workflows: no workflow YAML files found")
    errors.extend(wf_errors)
    if errors:
        return _make_check(h, "ci_and_gates", "factory", "fail", "; ".join(errors), owner="human",
                           remedy="Fix factory gate configuration, locked rules, benchmarks, and .github/workflows/*.yml.")
    return _make_check(h, "ci_and_gates", "factory", "pass",
                       f"factory gates ({cfg.get('gate_label')}/{cfg.get('gate_column')}) and {len(wf_files)} workflow(s) are valid")


# ---------------------------------------------------------------- repo checks

def _match_connected(connected: list[str], name: str) -> str | None:
    if "/" in name:
        return next((r for r in connected if r.casefold() == name.casefold()), None)
    hits = [r for r in connected if r.split("/", 1)[1].casefold() == name.casefold()]
    return hits[0] if len(hits) == 1 else None


def _resolve_repo_targets(h: ModuleType, cfg: dict, explicit_repo: str | None,
                          issue_repo: str | None) -> tuple[list[str], dict]:
    raw_repos = cfg.get("repos")
    connected = [r for r in raw_repos if isinstance(r, str) and h.REPO_RE.fullmatch(r)] if isinstance(raw_repos, list) else []
    wanted = explicit_repo or issue_repo
    if explicit_repo and issue_repo:
        ex_norm = _match_connected(connected, explicit_repo) or explicit_repo
        is_norm = _match_connected(connected, issue_repo) or issue_repo
        if ex_norm.casefold() != is_norm.casefold():
            return [], _make_check(h, "repo_registration", "factory", "fail",
                                   f"--repo {explicit_repo} does not match --issue repo {issue_repo}",
                                   owner="operator", remedy="Pass matching --repo and --issue values.")
    if not connected:
        msg = f"hq.yml repos is empty; {wanted} is not registered" if wanted else "hq.yml repos is empty; no connected repositories registered"
        return ([wanted] if wanted and h.REPO_RE.fullmatch(wanted) else []), _make_check(
            h, "repo_registration", "factory", "fail", msg, owner="operator",
            remedy="Add the target repository as `owner/name` under `repos:` in hq.yml.",
        )
    if wanted:
        matched = _match_connected(connected, wanted)
        if matched is None:
            return ([wanted] if h.REPO_RE.fullmatch(wanted) else []), _make_check(
                h, "repo_registration", f"repo:{wanted}", "fail",
                f"repo '{wanted}' is not registered in hq.yml repos ({', '.join(connected)})",
                owner="operator", remedy=f"Add '{wanted}' under `repos:` in hq.yml.",
            )
        return [matched], _make_check(h, "repo_registration", f"repo:{matched}", "pass", f"{matched} is registered in hq.yml repos")
    return connected, _make_check(h, "repo_registration", "factory", "pass",
                                  f"{len(connected)} connected repo(s) registered in hq.yml ({', '.join(connected)})")


def _locate_checkout_readonly(h: ModuleType, root: Path, repo: str) -> tuple[Path | None, str | None, str | None]:
    """Find a repo's checkout without failing on mismatched origin so checkout vs origin errors stay separate."""
    root_res = root.resolve()
    bases = list(dict.fromkeys([root_res, h.main_checkout(root_res)]))
    for base in bases:
        mapping = base / ".hq" / "repos.yml"
        if not mapping.is_file():
            continue
        try:
            data = h.yaml.safe_load(mapping.read_text(encoding="utf-8")) or {}
        except (OSError, UnicodeError, h.yaml.YAMLError) as exc:
            return None, str(mapping), f"{mapping}: cannot read: {type(exc).__name__}"
        if not isinstance(data, dict):
            return None, str(mapping), f"{mapping}: must map owner/repo to a local path"
        for key, value in data.items():
            if str(key).casefold() == repo.casefold():
                if not isinstance(value, str) or not value.strip():
                    return None, str(mapping), f"{mapping}: path for {repo} must be non-empty text"
                path = (base / Path(value).expanduser()).resolve()
                if not path.is_dir() or not (path / ".git").exists():
                    return None, str(mapping), f"{mapping} maps {repo} to {path}, which is not a git checkout"
                return path, str(mapping), None

    if (root_res / ".git").exists() and h.git_origin(root_res) == repo.casefold():
        return root_res, "factory checkout", None
    for base in bases:
        if base.parent.is_dir():
            for sibling in sorted(base.parent.iterdir()):
                if (sibling / ".git").is_dir() and h.git_origin(sibling) == repo.casefold():
                    return sibling.resolve(), "sibling checkout", None
    short = repo.split("/", 1)[1]
    for base in bases:
        cand = base.parent / short
        if cand.is_dir() and (cand / ".git").exists():
            return cand.resolve(), "sibling checkout", None
    if (root_res / ".git").exists() and root_res.name.casefold() == short.casefold():
        return root_res, "factory checkout", None
    home = bases[-1]
    return None, None, f"no local checkout of {repo} found beside {home} or in {home / '.hq' / 'repos.yml'}"


def _doc_has_proof_command(text: str) -> str | None:
    in_section = in_fence = False
    fence: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(("```", "~~~")):
            if not in_fence:
                in_fence, fence = True, []
            else:
                in_fence = False
                if in_section and any(ln.strip() and not ln.strip().startswith("#") and not PLACEHOLDER_TEXT_RE.fullmatch(ln.strip()) for ln in fence):
                    return "verification section code block"
                if PROOF_CMD_RE.search("\n".join(fence)):
                    return "documented test/check command"
                fence = []
            continue
        if in_fence:
            fence.append(line)
        elif s.startswith("#"):
            in_section = bool(PROOF_HEADING_RE.match(s))
        elif in_section:
            for code in re.findall(r"`([^`]+)`", s):
                c = code.strip()
                if c and not PLACEHOLDER_TEXT_RE.fullmatch(c) and (" " in c or "/" in c or PROOF_CMD_RE.search(c)):
                    return "verification section command"
    return None


def _discover_proof_surface(checkout: Path) -> tuple[bool, str]:
    """Statically inspect `checkout` for a verify skill or documented proof/test command. Never runs anything."""
    for pattern in VERIFY_SKILL_GLOBS:
        for path in sorted(checkout.glob(pattern)):
            if path.is_file():
                try:
                    if path.read_text(encoding="utf-8").strip():
                        return True, f"verify skill {path.relative_to(checkout).as_posix()}"
                except (OSError, UnicodeError):
                    continue
    for doc_name in PROOF_DOC_NAMES:
        doc = checkout / doc_name
        if doc.is_file():
            try:
                found = _doc_has_proof_command(doc.read_text(encoding="utf-8"))
            except (OSError, UnicodeError):
                continue
            if found:
                return True, f"{doc_name} ({found})"
    return False, "no verify skill (.agents/skills/verify*/SKILL.md) or documented proof command in AGENTS.md/README.md"


def _local_base_sha(checkout: Path, default_branch: str | None) -> tuple[str | None, str | None]:
    candidates: list[str] = []
    if default_branch:
        candidates.extend([f"refs/remotes/origin/{default_branch}", f"refs/heads/{default_branch}"])
    else:
        sym = _git_readonly(checkout, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
        if sym.returncode == 0 and sym.stdout.strip():
            candidates.append(sym.stdout.strip())
        candidates.extend(["refs/heads/main", "refs/heads/master"])
    candidates.append("HEAD")
    for ref in candidates:
        res = _git_readonly(checkout, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip(), ref
    return None, None


def _check_single_repo(h: ModuleType, root: Path, repo: str, profile: str, probe: _GhProbe) -> list[dict]:
    scope = f"repo:{repo}"
    results: list[dict] = []

    checkout, source_label, checkout_err = _locate_checkout_readonly(h, root, repo)
    if checkout is None:
        results.append(_make_check(h, "repo_checkout", scope, "fail", checkout_err or f"no local checkout found for {repo}",
                                   owner="operator", remedy=f"Clone https://github.com/{repo}.git beside the factory or map it in .hq/repos.yml."))
    else:
        results.append(_make_check(h, "repo_checkout", scope, "pass", f"found checkout at {checkout} ({source_label})"))
        raw_origin = _git_readonly(checkout, "remote", "get-url", "origin").stdout.strip()
        origin = h.git_origin(checkout)
        if not raw_origin:
            results.append(_make_check(h, "repo_origin", scope, "fail", f"{checkout} has no git 'origin' remote",
                                       owner="operator", remedy=f"Set git remote 'origin' in {checkout} to https://github.com/{repo}.git."))
        elif not origin or origin != repo.casefold():
            results.append(_make_check(h, "repo_origin", scope, "fail", f"{checkout} origin is {origin or redact_text(h, raw_origin)}, expected {repo}",
                                       owner="operator", remedy=f"Point {checkout} origin (or .hq/repos.yml) at https://github.com/{repo}.git."))
        else:
            results.append(_make_check(h, "repo_origin", scope, "pass", f"origin matches {repo}"))

        has_proof, proof_detail = _discover_proof_surface(checkout)
        results.append(_make_check(
            h, "proof_surface", scope, "pass" if has_proof else "fail",
            f"discovered {proof_detail}" if has_proof else proof_detail,
            owner="operator",
            remedy=f"Document a verification command under a `## Verifying` or `## Testing` section in {repo} AGENTS.md/README.md, or add `.agents/skills/verify-<app>/SKILL.md`.",
        ))

        wf_files, wf_errs = _check_workflows(h, checkout)
        if wf_files:
            results.append(_make_check(
                h, "repo_ci", scope, "fail" if wf_errs else "pass",
                "; ".join(wf_errs) if wf_errs else f"{len(wf_files)} workflow(s) in {repo} .github/workflows/ are valid",
                owner="operator", remedy=f"Fix workflow YAML errors or secret leaks in {repo} .github/workflows/.",
            ))

    repo_data, repo_err_kind, repo_err_msg = probe.repo_info(repo)
    default_branch = None
    if repo_data is not None:
        raw_branch = repo_data.get("default_branch")
        default_branch = raw_branch.strip() if isinstance(raw_branch, str) and raw_branch.strip() else None

        vis, _, _ = h.privacy._parse_repo_visibility(repo_data)
        if vis in ("public", "internal", "private"):
            results.append(_make_check(h, "repo_visibility", scope, "pass", f"repository visibility is {vis}"))
        else:
            results.append(_make_check(h, "repo_visibility", scope, "unknown",
                                       f"repository visibility for {repo} could not be verified from GitHub response",
                                       owner="human", remedy=f"Confirm repository visibility metadata for {repo} on GitHub."))

        perms = repo_data.get("permissions")
        if isinstance(perms, dict) and any(k in perms for k in ("push", "admin", "maintain")):
            if perms.get("push") is True or perms.get("admin") is True or perms.get("maintain") is True:
                results.append(_make_check(h, "gh_permissions", scope, "pass", f"gh write permission verified on {repo}"))
            else:
                results.append(_make_check(h, "gh_permissions", scope, "fail", f"gh identity lacks write/push permission on {repo}",
                                           owner="human", remedy=f"Grant write/push permission on {repo} to the GitHub account or token used by gh."))
        else:
            login, u_kind, u_err = probe.viewer()
            if login is None:
                results.append(_gh_err_check(
                    h, "gh_permissions", scope, u_kind,
                    f"gh authentication denied while checking permissions on {repo}: {u_err}",
                    "Authenticate gh with an account or token that has write access to the repository.",
                    f"cannot verify gh write permission on {repo}: {u_err}",
                    "Ensure gh is authenticated and can reach GitHub, then rerun readiness.",
                ))
            else:
                perm, p_kind, p_err = probe.collaborator_permission(repo, login)
                if perm in ("admin", "maintain", "write"):
                    results.append(_make_check(h, "gh_permissions", scope, "pass", f"gh user {login} has {perm} permission on {repo}"))
                elif perm is not None:
                    results.append(_make_check(h, "gh_permissions", scope, "fail",
                                               f"gh user {login} has only '{perm}' permission on {repo} (write required)",
                                               owner="human", remedy=f"Grant write/push permission on {repo} to @{login}."))
                else:
                    results.append(_gh_err_check(
                        h, "gh_permissions", scope, p_kind,
                        f"permission check denied for @{login} on {repo}: {p_err}",
                        f"Grant write/push permission on {repo} to @{login}.",
                        f"cannot verify gh write permission for @{login} on {repo}: {p_err}",
                        "Restore gh connectivity to verify repository write permissions.",
                    ))
    else:
        results.append(_gh_err_check(
            h, "repo_visibility", scope, repo_err_kind,
            f"GitHub access denied for {repo}: {repo_err_msg}",
            f"Verify {repo} exists and grant the gh identity access to it.",
            f"cannot verify visibility of {repo} (gh unreachable): {repo_err_msg}",
            "Restore gh connectivity on this host to verify repository visibility.",
        ))
        results.append(_gh_err_check(
            h, "gh_permissions", scope, repo_err_kind,
            f"GitHub access denied for {repo}: {repo_err_msg}",
            f"Grant write/push access on {repo} to the GitHub account or token used by gh.",
            f"cannot verify gh permissions on {repo} (gh unreachable): {repo_err_msg}",
            "Restore gh connectivity on this host to verify repository write permissions.",
        ))

    if checkout is not None:
        local_sha, local_ref = _local_base_sha(checkout, default_branch)
        if not local_sha:
            results.append(_make_check(h, "repo_base", scope, "fail", f"{checkout} has no valid HEAD or default-branch commit",
                                       owner="operator", remedy=f"Create an initial commit or check out the default branch in {checkout}."))
        elif default_branch:
            tip_sha, tip_kind, tip_err = probe.branch_tip(repo, default_branch)
            if tip_sha is None:
                results.append(_gh_err_check(
                    h, "repo_base", scope, tip_kind,
                    f"denied reading {repo}@{default_branch} tip: {tip_err}",
                    f"Grant read/write access on {repo} so {default_branch} can be verified.",
                    f"local base {local_ref} is {local_sha[:12]}, but remote {default_branch} tip is unreachable: {tip_err}",
                    f"Restore gh connectivity to verify {checkout} matches remote {default_branch}.",
                ))
            elif local_sha.casefold() != tip_sha.casefold():
                if profile == "unattended":
                    results.append(_make_check(h, "repo_base", scope, "fail",
                                               f"stale base: {local_ref} is {local_sha[:12]}, remote {default_branch} tip is {tip_sha[:12]}",
                                               owner="operator", remedy=f"Fast-forward {checkout} to {repo} {default_branch} ({tip_sha[:12]}) before unattended runs."))
                else:
                    results.append(_make_check(h, "repo_base", scope, "pass",
                                               f"local base {local_ref} is {local_sha[:12]} (remote {default_branch} is {tip_sha[:12]}; exact match required in unattended)"))
            else:
                results.append(_make_check(h, "repo_base", scope, "pass",
                                           f"base {local_ref} matches remote {default_branch} ({tip_sha[:12]})"))
        elif repo_data is None:
            results.append(_gh_err_check(
                h, "repo_base", scope, repo_err_kind,
                f"cannot verify remote default branch for {repo}: {repo_err_msg}",
                f"Grant access to {repo} so the default branch tip can be verified.",
                f"local base {local_ref} is {local_sha[:12]}; remote default branch tip could not be checked ({repo_err_msg})",
                f"Restore gh connectivity to verify {checkout} base matches the remote default branch.",
            ))
        else:
            results.append(_make_check(h, "repo_base", scope, "unknown",
                                       f"local base {local_ref} is {local_sha[:12]}, but GitHub repo metadata omitted default_branch",
                                       owner="operator", remedy=f"Ensure {repo} has a default branch configured on GitHub."))
    return results


# ---------------------------------------------------------------- optional --issue gate

def _parse_issue_arg(raw: str) -> tuple[str | None, int | None, str | None]:
    text = (raw or "").strip()
    if not text:
        return None, None, "empty --issue value"
    for pattern in (
        r"^https?://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)(?:[/?#].*)?$",
        r"^([\w.-]+/[\w.-]+)#(\d+)$",
        r"^([\w.-]+)#(\d+)$",
    ):
        if m := re.match(pattern, text, re.I):
            return m.group(1), int(m.group(2)), None
    if m := re.match(r"^#?(\d+)$", text):
        return None, int(m.group(1)), None
    return None, None, f"invalid --issue value {raw!r}; use N, #N, owner/repo#N, or an issue URL"


def _issue_remedy(reason: str, nwo: str, num: int, gate_label: str) -> tuple[str, str]:
    owner = "operator" if reason in OPERATOR_ISSUE_REASONS else "human"
    hints = {
        "missing_intent": f"Add the `ready-for-agent` label to {nwo}#{num} once a human approves unattended execution.",
        "needs_human": f"Resolve the human gate on {nwo}#{num} and have a human remove `{gate_label}`.",
        "status_blocked": f"Unblock {nwo}#{num} and remove `status:blocked`.",
        "gate_failed": f"Address the failed gate on {nwo}#{num} and remove `gate:fail`.",
        "stage_idea": f"Promote {nwo}#{num} out of `stage:idea` before running unattended.",
        "spec_missing": f"Write and record a trusted `jflow:spec` comment on {nwo}#{num} via `jflow spec`.",
        "spec_untrusted": f"Have a repo writer post the `jflow:spec` comment on {nwo}#{num}.",
        "spec_record_missing": f"Record the spec on {nwo}#{num} with `jflow.py record` so a trusted `jflow:record` exists.",
        "spec_record_untrusted": f"Have a repo writer record the spec on {nwo}#{num}.",
        "spec_edited": f"Re-run `jflow spec` on {nwo}#{num} so `jflow:spec` matches `jflow:record` `spec_sha256`.",
        "spec_not_ready": f"Mark the spec on {nwo}#{num} `Status: ready`.",
        "spec_missing_proof": f"Add valid rows to the `## Proof` table in {nwo}#{num}'s spec.",
        "spec_missing_base": f"Set `Base:` in {nwo}#{num}'s spec to the current default-branch commit SHA.",
        "spec_stale_base": f"Re-spec {nwo}#{num} forward onto the current default-branch tip.",
        "base_tip_unknown": f"Restore gh connectivity to verify {nwo}'s default-branch tip.",
        "conductor_lock_active": f"Wait for the active conductor run on {nwo}#{num} to finish or release its lock.",
        "already_leased": f"Wait for the active lease on {nwo}#{num} to complete or expire.",
        "active_run": f"Finish or clear the active run labels on {nwo}#{num} before starting another.",
    }
    fallback = (f"Resolve the blocking condition on {nwo}#{num} before running unattended." if owner == "human"
                else f"Fix the workspace or sync condition on {nwo}#{num} before running unattended.")
    return owner, hints.get(reason, fallback)


def _check_issue_gate(h: ModuleType, root: Path, cfg: dict, hq_info: dict | None,
                      target_repos: list[str], issue_num: int, profile: str, probe: _GhProbe) -> dict:
    if len(target_repos) != 1:
        return _make_check(h, "issue_gate", f"issue:#{issue_num}", "fail",
                           "pass --repo with --issue when the factory does not select a single repository",
                           owner="operator", remedy="Rerun with `--repo <owner/name> --issue <N>`.")
    nwo, scope = target_repos[0], f"issue:{target_repos[0]}#{issue_num}"
    gate_label = str(cfg.get("gate_label") or h.DEFAULT_GATE_LABEL)
    connected = h.connected_repos(root) if isinstance(cfg.get("repos"), list) else []

    try:
        issue = h.gh("api", f"repos/{nwo}/issues/{issue_num}", parse_json=True)
    except (h.HqError, OSError, ValueError, TypeError) as exc:
        return _gh_err_check(
            h, "issue_gate", scope, _classify_gh_error(str(exc)),
            f"cannot read {nwo}#{issue_num}: {_first_line(h, str(exc))}",
            f"Verify {nwo}#{issue_num} exists and grant gh access to {nwo}.",
            f"cannot verify issue gates for {nwo}#{issue_num} (gh unreachable): {_first_line(h, str(exc))}",
            "Restore gh connectivity on this host to verify issue gates.",
        )

    if not isinstance(issue, dict) or issue.get("number") is None:
        return _make_check(h, "issue_gate", scope, "unknown", f"gh returned invalid issue payload for {nwo}#{issue_num}",
                           owner="operator", remedy="Check gh API output for the issue and rerun readiness.")

    labels = set(h.label_names(issue))
    if (hq_info is not None and hq_info["org"]["zero_human_merge"] is False
            and any(lbl.casefold() == h.ZERO_HUMAN_MERGE for lbl in labels)):
        hq_name = hq_info["repo"] or str(hq_info["path"])
        return _make_check(h, "issue_gate", scope, "fail",
                           f"{nwo}#{issue_num} has label '{h.ZERO_HUMAN_MERGE}', which HQ {hq_name} forbids (zero_human_merge: false)",
                           owner="human", remedy=f"Remove the `{h.ZERO_HUMAN_MERGE}` label from {nwo}#{issue_num}.")

    if profile == "supervised":
        if "pull_request" in issue:
            return _make_check(h, "issue_gate", scope, "fail", f"{nwo}#{issue_num} is a pull request, not an issue",
                               owner="human", remedy="Target an open issue number rather than a pull request.")
        if issue.get("state") != "open":
            return _make_check(h, "issue_gate", scope, "fail", f"{nwo}#{issue_num} is {issue.get('state') or 'closed'}",
                               owner="human", remedy=f"Reopen {nwo}#{issue_num} or select an open issue.")
        for bad_label, reason in ((gate_label, "needs_human"), ("status:blocked", "status_blocked"), ("gate:fail", "gate_failed")):
            if bad_label in labels:
                owner, rem = _issue_remedy(reason, nwo, issue_num, gate_label)
                return _make_check(h, "issue_gate", scope, "fail", f"{nwo}#{issue_num} is blocked by label '{bad_label}'",
                                   owner=owner, remedy=rem)
        return _make_check(h, "issue_gate", scope, "pass", f"{nwo}#{issue_num} is open with no blocking human gate")

    # Unattended profile: enforce full dispatch eligibility without requiring wake.enabled.
    try:
        comments = h.gh_paged(f"repos/{nwo}/issues/{issue_num}/comments", "per_page=100")
        pulls = h.gh_paged(f"repos/{nwo}/pulls", "state=all", "per_page=100")
    except (h.HqError, OSError, ValueError, TypeError) as exc:
        return _gh_err_check(
            h, "issue_gate", scope, _classify_gh_error(str(exc)),
            f"denied reading comments or pull requests for {nwo}#{issue_num}: {_first_line(h, str(exc))}",
            f"Grant gh read/write access to issues and pull requests on {nwo}.",
            f"cannot read comments or pull requests for {nwo}#{issue_num}: {_first_line(h, str(exc))}",
            "Restore gh connectivity to verify unattended issue gates.",
        )

    open_pulls = [p for p in pulls if isinstance(p, dict) and p.get("state") == "open"]
    ctx = h.wake.DispatchContext(h, connected or [nwo], open_issues_by_repo={nwo: {issue_num: issue}},
                                 comments_by_repo={nwo: {issue_num: comments}})
    ctx._all_pulls[nwo.casefold()] = pulls
    repo_data = probe.repo_info(nwo)[0]
    if isinstance(repo_data, dict) and isinstance(repo_data.get("default_branch"), str) and repo_data["default_branch"].strip():
        branch = repo_data["default_branch"].strip()
        ctx._default_branch[nwo.casefold()] = branch
        if tip_sha := probe.branch_tip(nwo, branch)[0]:
            ctx._tip_sha[nwo.casefold()] = (branch, tip_sha)

    try:
        reason, detail = h.wake.check_dispatch_eligibility(
            h, root, nwo, issue, repos=connected, gate_label=gate_label,
            comments=comments, open_pulls=open_pulls, trust=h.wake.TrustCache(h),
            now=h.utc_now(), ctx=ctx, live=False,
        )
    except (h.HqError, OSError, ValueError, TypeError) as exc:
        return _gh_err_check(
            h, "issue_gate", scope, _classify_gh_error(str(exc)),
            f"denied verifying unattended gates for {nwo}#{issue_num}: {_first_line(h, str(exc))}",
            f"Grant gh access to {nwo} and its prerequisite repositories.",
            f"cannot verify unattended gates for {nwo}#{issue_num}: {_first_line(h, str(exc))}",
            "Restore gh connectivity to verify unattended issue gates.",
        )

    if reason is not None:
        status = "unknown" if reason in ("base_tip_unknown", "prerequisite_unreadable") else "fail"
        owner, rem = _issue_remedy(reason, nwo, issue_num, gate_label)
        return _make_check(h, "issue_gate", scope, status, f"{reason}: {detail}", owner=owner, remedy=rem)
    return _make_check(h, "issue_gate", scope, "pass", f"{nwo}#{issue_num} passed all unattended dispatch gates")


# ---------------------------------------------------------------- entry point & rendering

def _parse_batch_item(raw: str) -> tuple[str | None, int | None, str | None]:
    """Parse a `--item` value as `owner/repo#N`, `repo#N`, issue URL, `#N`/`N`, or repo name."""
    text = (raw or "").strip()
    if not text:
        return None, None, "empty --item value"
    repo_part, num, err = _parse_issue_arg(text)
    if err is None:
        return repo_part, num, None
    if re.fullmatch(r"[\w.-]+/[\w.-]+", text) or re.fullmatch(r"[\w.-]+", text):
        return text, None, None
    return None, None, f"invalid --item value {raw!r}; use owner/repo#N, repo#N, issue URL, or repo name"


def _resolve_batch_items(
    h: ModuleType,
    cfg: dict,
    explicit_repo: str | None,
    issue_repo: str | None,
    issue_num: int | None,
    raw_items: list[str] | None,
) -> tuple[list[str], list[dict], dict]:
    """Resolve target repos and optional batch items without touching disk or GitHub."""
    if not raw_items:
        target_repos, reg_check = _resolve_repo_targets(h, cfg, explicit_repo, issue_repo)
        if issue_num is not None and len(target_repos) == 1:
            items = [{"item": f"{target_repos[0]}#{issue_num}", "repo": target_repos[0], "issue": issue_num}]
        else:
            items = [{"item": r, "repo": r, "issue": None} for r in target_repos]
        return target_repos, items, reg_check

    raw_repos = cfg.get("repos")
    connected = [r for r in raw_repos if isinstance(r, str) and h.REPO_RE.fullmatch(r)] if isinstance(raw_repos, list) else []
    if not connected:
        return [], [], _make_check(
            h, "repo_registration", "factory", "fail",
            "hq.yml repos is empty; no connected repositories registered",
            owner="operator", remedy="Add target repositories as `owner/name` under `repos:` in hq.yml.",
        )

    explicit_matched = None
    if explicit_repo:
        explicit_matched = _match_connected(connected, explicit_repo)
        if explicit_matched is None:
            return [], [], _make_check(
                h, "repo_registration", f"repo:{explicit_repo}", "fail",
                f"repo '{explicit_repo}' is not registered in hq.yml repos ({', '.join(connected)})",
                owner="operator", remedy=f"Add '{explicit_repo}' under `repos:` in hq.yml.",
            )

    if issue_repo:
        issue_matched = _match_connected(connected, issue_repo)
        if issue_matched is None:
            return [], [], _make_check(
                h, "repo_registration", f"repo:{issue_repo}", "fail",
                f"repo '{issue_repo}' is not registered in hq.yml repos ({', '.join(connected)})",
                owner="operator", remedy=f"Add '{issue_repo}' under `repos:` in hq.yml.",
            )
        if explicit_matched and explicit_matched.casefold() != issue_matched.casefold():
            return [], [], _make_check(
                h, "repo_registration", "factory", "fail",
                f"--repo {explicit_repo} does not match --issue repo {issue_repo}",
                owner="operator", remedy="Pass matching --repo and --issue values.",
            )

    resolved_items: list[dict] = []
    target_repos: list[str] = []
    seen_repos: set[str] = set()
    for raw in raw_items:
        item_repo_raw, item_num, perr = _parse_batch_item(raw)
        if perr:
            raise h.HqError(perr)
        if item_repo_raw is None:
            if explicit_matched:
                matched = explicit_matched
            elif len(connected) == 1:
                matched = connected[0]
            else:
                return [], [], _make_check(
                    h, "repo_registration", "factory", "fail",
                    f"--item {raw!r} needs a repo prefix (owner/repo#N) or --repo when multiple repos are connected",
                    owner="operator", remedy="Pass each batch item as `owner/repo#N` or specify `--repo`.",
                )
        else:
            matched = _match_connected(connected, item_repo_raw)
            if matched is None:
                return [], [], _make_check(
                    h, "repo_registration", f"repo:{item_repo_raw}", "fail",
                    f"repo '{item_repo_raw}' is not registered in hq.yml repos ({', '.join(connected)})",
                    owner="operator", remedy=f"Add '{item_repo_raw}' under `repos:` in hq.yml.",
                )
            if explicit_matched and matched.casefold() != explicit_matched.casefold():
                return [], [], _make_check(
                    h, "repo_registration", "factory", "fail",
                    f"--item {raw!r} targets {matched}, which does not match --repo {explicit_matched}",
                    owner="operator", remedy="Pass matching --repo and --item values.",
                )
        label = f"{matched}#{item_num}" if item_num is not None else matched
        resolved_items.append({"item": label, "repo": matched, "issue": item_num})
        if matched.casefold() not in seen_repos:
            seen_repos.add(matched.casefold())
            target_repos.append(matched)

    return target_repos, resolved_items, _make_check(
        h, "repo_registration", "factory", "pass",
        f"{len(target_repos)} connected repo(s) registered in hq.yml ({', '.join(target_repos)})",
    )


def evaluate_readiness(h: ModuleType, root: Path, *, repo: str | None = None,
                       profile: str = "supervised", issue: str | None = None,
                       explicit_hq: str | None = None,
                       items: list[str] | None = None,
                       measure_attribution: bool = False,
                       attribution_preview: bool = False,
                       authorize_attribution: bool = False,
                       batch_id: str | None = None,
                       explicit_conductor: str | None = None,
                       explicit_config: str | None = None,
                       explicit_jflow: str | None = None) -> dict:
    """Run all read-only readiness checks and optional attribution workflow; return a redacted report dict."""
    if profile not in PROFILES:
        raise h.HqError(f"--profile must be one of {', '.join(PROFILES)}, got {profile!r}")
    if authorize_attribution and not measure_attribution:
        raise h.HqError("--authorize-attribution requires --measure-attribution")
    if attribution_preview and authorize_attribution:
        raise h.HqError("--attribution-preview cannot be combined with --authorize-attribution")
    issue_repo = issue_num = None
    if issue is not None:
        issue_repo, issue_num, parse_err = _parse_issue_arg(issue)
        if parse_err:
            raise h.HqError(parse_err)

    root_res = root.resolve()
    probe = _GhProbe(h)
    checks: list[dict] = []

    cfg, cfg_check = _check_factory_config(h, root_res)
    checks.append(cfg_check)
    checks.append(_check_product_purpose(h, root_res))
    checks.extend(_check_owners_and_codeowners(h, root_res, cfg))

    target_repos, batch_items, reg_check = _resolve_batch_items(h, cfg, repo, issue_repo, issue_num, items)
    checks.append(reg_check)
    checks.extend(_check_roster_seats(h, root_res, target_repos))
    checks.append(_check_skills_pin(h, root_res))

    hq_info, hq_check = _check_hq_policy(h, root_res, explicit_hq)
    checks.append(hq_check)
    checks.append(_check_brain_isolation(h, root_res, cfg, probe))
    checks.append(_check_factory_ci_and_gates(h, root_res, cfg))

    checkouts_by_repo: dict[str, Path | None] = {}
    if reg_check["status"] == "pass":
        for nwo in target_repos:
            checks.extend(_check_single_repo(h, root_res, nwo, profile, probe))
            checkouts_by_repo[nwo] = _locate_checkout_readonly(h, root_res, nwo)[0]

    if issue_num is not None:
        if reg_check["status"] != "pass":
            checks.append(_make_check(h, "issue_gate", f"issue:#{issue_num}", "fail",
                                      "cannot verify issue gates until the target repository is registered in hq.yml repos",
                                      owner="operator", remedy="Register the target repository in hq.yml repos and rerun with --repo and --issue."))
        else:
            checks.append(_check_issue_gate(h, root_res, cfg, hq_info, target_repos, issue_num, profile, probe))

    attribution_section: dict | None = None
    auth_blocked = False
    if measure_attribution or attribution_preview:
        attribution_section, attr_checks, auth_blocked = h.attribution.evaluate_builder_attribution(
            h, root_res,
            items=batch_items if reg_check["status"] == "pass" else [],
            hq_info=hq_info,
            explicit_hq=explicit_hq,
            explicit_conductor=explicit_conductor,
            explicit_config=explicit_config,
            explicit_jflow=explicit_jflow,
            batch_id=batch_id,
            authorize=bool(measure_attribution and authorize_attribution),
            preview_only=bool(attribution_preview and not measure_attribution),
            checkouts_by_repo=checkouts_by_repo,
        )
        checks.extend(attr_checks)

    counts = {s: sum(1 for c in checks if c["status"] == s) for s in VALID_STATUSES}
    ok = counts["fail"] == 0 and (profile != "unattended" or counts["unknown"] == 0)
    remedies = {"operator": [], "human": []}
    for c in checks:
        if c["status"] in ("fail", "unknown") and c["remedy"]:
            bucket = c["owner"] if c["owner"] in remedies else "operator"
            remedies[bucket].append({"id": c["id"], "scope": c["scope"], "status": c["status"], "remedy": c["remedy"]})

    report: dict = {
        "schema_version": 1, "ok": ok, "status": "ready" if ok else "not_ready",
        "profile": profile, "root": str(root_res), "repos": target_repos,
        "issue": (f"{target_repos[0]}#{issue_num}" if issue_num is not None and len(target_repos) == 1
                  else f"#{issue_num}" if issue_num is not None else None),
        "counts": counts, "checks": checks, "remedies": remedies,
    }
    if attribution_section is not None:
        report["attribution"] = attribution_section
        if auth_blocked:
            report["authorization_required"] = True
    return redact_obj(h, report)


def format_readiness(h: ModuleType, report: dict) -> str:
    """Render a readiness report as plain text with separated operator and human remedies."""
    c = report["counts"]
    lines = [
        f"readiness ({report['profile']}): {'ready' if report['ok'] else 'not ready'} "
        f"({c['pass']} pass, {c['fail']} fail, {c['unknown']} unknown, {c['not_configured']} not configured)"
    ]
    for item in report["checks"]:
        tag = "not configured" if item["status"] == "not_configured" else item["status"]
        scope_part = "" if item["scope"] == "factory" else f" [{item['scope']}]"
        lines.append(f"  [{tag}] {item['id']}{scope_part}: {item['message']}")
    if isinstance(report.get("attribution"), dict):
        lines.extend(h.attribution.format_attribution_section(h, report["attribution"]))
    for label, key in (("Operator remedies", "operator"), ("Human remedies", "human")):
        if report["remedies"][key]:
            lines.extend(["", f"{label}:"])
            for r in report["remedies"][key]:
                scope_part = "" if r["scope"] == "factory" else f" [{r['scope']}]"
                lines.append(f"  - {r['id']}{scope_part} ({r['status']}): {r['remedy']}")
    return redact_text(h, "\n".join(lines))
