"""Effective data-rule policy resolution, adapter classification, verified local-only route binding,
Conductor `--policy` generation, and monotonic run ceilings (#315).

Standard library only (plus PyYAML via `hq`), Python 3.9+.
"""
from __future__ import annotations

import contextlib
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import tempfile
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

SCHEMA_VERSION = 1
DATA_RULES = ("jev", "hosted_agents")
RUN_SEAT_STEPS = ("build", "check", "fix", "live", "accept", "done")
ALL_SEAT_STEPS = ("spec", *RUN_SEAT_STEPS)

# Built-in adapter classification (defaulting to hosted; unknown adapters fail closed).
# Mirrors Conductor's real CLI local destination binding contract.
ADAPTER_BY_HARNESS = {
    "claude-code": "claude",
    "claude": "claude",
    "claude-agent-acp": "claude",
    "codex": "codex",
    "codex-acp": "codex",
    "copilot-cli": "copilot",
    "copilot": "copilot",
    "antigravity": "antigravity",
    "agy": "antigravity",
}
ADAPTER_BY_VENDOR = {
    "anthropic": "claude",
    "openai": "codex",
    "google": "antigravity",
}
ADAPTER_BY_DREAM = {
    "claude": "claude",
    "codex": "codex",
    "copilot": "copilot",
    "agy": "antigravity",
}
VALID_CLIS = frozenset({"claude", "codex", "copilot", "antigravity"})
HOSTED_ONLY_CLIS = frozenset({"antigravity"})
CONFIG_BOUND_CLIS = frozenset({"codex"})
CLI_ENDPOINT_ENVS = {
    "claude": ("ANTHROPIC_BASE_URL",),
    "copilot": ("COPILOT_PROVIDER_BASE_URL",),
}

ROUTE_KEYS = frozenset({"local_only", "cli", "models", "endpoint", "endpoint_env", "env"})
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SAFE_CAP_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,47}$")
URL_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
PROXY_ENV_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
BASE_URL_ENV_VARS = (
    "OPENAI_BASE_URL",
    "OPENAI_API_BASE",
    "ANTHROPIC_BASE_URL",
    "GEMINI_API_BASE",
    "GOOGLE_GEMINI_BASE_URL",
    "COPILOT_API_URL",
    "COPILOT_PROVIDER_BASE_URL",
)
LOCAL_VERIFY_TIMEOUT = 2
MAX_LOCAL_REDIRECTS = 3

DEFAULT_CONDUCTOR_SANDBOX = {
    "required": False,
    "allowed_hosts": None,
    "allow_write": None,
    "deny_read": [],
    "allow_unix_sockets": None,
    "allow_local_unix_sockets": True,
}


def sanitize_capability(capability: str) -> str:
    if isinstance(capability, str) and SAFE_CAP_RE.fullmatch(capability):
        return capability
    return "policy"


class PolicyDenied(Exception):
    """Raised when effective data rules deny a launch, chat, route, or auxiliary model call.

    Carries only safe static capability and reason text: never prompts, secrets, URLs, paths, or accounts.
    """

    def __init__(self, capability: str, reason: str):
        self.capability = sanitize_capability(capability)
        self.reason = str(reason)
        super().__init__(f"policy denied ({self.capability}): {self.reason}")


# ---------------------------------------------------------------- hq.yml repo_rules validation

def check_repo_rules(h: ModuleType, data: dict, org_policy: dict | None = None) -> list[str]:
    """Validate optional tightening-only `hq.yml` `repo_rules` map."""
    if "repo_rules" not in data or data["repo_rules"] is None:
        return []
    raw = data["repo_rules"]
    if not isinstance(raw, dict):
        return ["hq.yml: repo_rules must be a map of connected owner/name to jev and/or hosted_agents"]
    repos = data.get("repos")
    connected = {r.casefold(): r for r in repos if isinstance(r, str)} if isinstance(repos, list) else {}
    errors: list[str] = []
    seen: set[str] = set()
    for repo, entry in raw.items():
        if not isinstance(repo, str) or not h.REPO_RE.fullmatch(repo):
            errors.append("hq.yml: repo_rules keys must be connected owner/name entries")
            continue
        key_cf = repo.casefold()
        if key_cf in seen:
            errors.append(f"hq.yml: repo_rules lists {repo} twice")
            continue
        seen.add(key_cf)
        if key_cf not in connected:
            errors.append(f"hq.yml: repo_rules entry {repo} is not in hq.yml repos")
        if not isinstance(entry, dict) or not entry:
            errors.append(f"hq.yml: repo_rules.{repo} must be a non-empty map with jev and/or hosted_agents")
            continue
        for rule_key, val in entry.items():
            if rule_key not in DATA_RULES:
                errors.append(f"hq.yml: repo_rules.{repo}.{rule_key}: unknown key (use {', '.join(DATA_RULES)})")
                continue
            if type(val) is not bool:
                errors.append(f"hq.yml: repo_rules.{repo}.{rule_key} must be true or false")
                continue
            factory_val = data.get(rule_key) is True
            if val is True and not factory_val:
                errors.append(
                    f"hq.yml: repo_rules.{repo}.{rule_key}: true cannot widen factory {rule_key}: false"
                )
            if org_policy is not None and org_policy.get(rule_key) is False and val is True:
                errors.append(
                    f"hq.yml: repo_rules.{repo}.{rule_key}: true cannot widen HQ {rule_key}: false"
                )
    return errors


def _lookup_repo_rule_entry(cfg: dict, repo: str | None) -> tuple[str | None, dict]:
    if not repo:
        return None, {}
    raw = cfg.get("repo_rules")
    if not isinstance(raw, dict):
        return None, {}
    target = repo.casefold()
    for key, val in raw.items():
        if isinstance(key, str) and key.casefold() == target and isinstance(val, dict):
            return key, val
    return None, {}


def normalized_repo_rules(cfg: dict) -> dict[str, dict[str, bool]]:
    raw = cfg.get("repo_rules")
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict[str, bool]] = {}
    for repo, entry in raw.items():
        if not isinstance(repo, str) or not isinstance(entry, dict):
            continue
        rules = {k: entry[k] for k in DATA_RULES if k in entry and type(entry[k]) is bool}
        if rules:
            out[repo] = rules
    return out


# ---------------------------------------------------------------- host-only paths & saved run ceilings

def _forbidden_roots(repo: Path | None, git_dir: Path | None, common_git_dir: Path | None) -> set[Path]:
    roots: set[Path] = set()
    for p in (repo, git_dir, common_git_dir):
        if p is None:
            continue
        roots.add(Path(os.path.normpath(str(p))))
        roots.add(p.resolve(strict=False))
    if common_git_dir is not None:
        common_res = common_git_dir.resolve(strict=False)
        if common_res.name == ".git":
            roots.add(common_res.parent)
    return roots


def _within_any(candidate: Path, roots: set[Path]) -> bool:
    return any(candidate == root or candidate.is_relative_to(root) for root in roots)


def check_config_path_trusted(
    config_path: str | None,
    *,
    repo: Path | None,
    git_dir: Path | None,
    common_git_dir: Path | None,
) -> Path | None:
    """Reject a `--config` / `$CONDUCTOR_CONFIG` path inside the repo, worktree, `.git`, or common git dir."""
    if not config_path:
        return None
    if not isinstance(config_path, str) or not config_path.strip() or config_path.splitlines() != [config_path]:
        raise PolicyDenied("policy", "conductor config override path is invalid")
    raw = Path(os.path.join(os.getcwd(), os.path.expanduser(config_path)))
    roots = _forbidden_roots(repo, git_dir, common_git_dir)
    lexical = Path(os.path.normpath(str(raw)))
    resolved = raw.resolve(strict=False)
    if _within_any(lexical, roots) or _within_any(resolved, roots):
        raise PolicyDenied("policy", "config override path is inside repository or git directory")
    if not resolved.is_file():
        raise PolicyDenied("policy", "conductor config override file cannot be read")
    return resolved


def _git_dirs_for(path: Path | None) -> tuple[Path | None, Path | None]:
    if path is None or not path.exists():
        return None, None
    import subprocess

    proc = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"],
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    if proc.returncode != 0:
        return None, None
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if len(lines) < 2:
        return None, None
    return Path(lines[0]), Path(lines[1])


def _policy_state_dir(
    h: ModuleType,
    *,
    repo: Path | None = None,
    git_dir: Path | None = None,
    common_git_dir: Path | None = None,
    create: bool = True,
) -> Path:
    """Host-only directory guaranteed outside repo, worktree, `.git`, and common git dir."""
    roots = _forbidden_roots(repo, git_dir, common_git_dir)
    cand = h.state_dir("policy", "runs", create=False)
    lexical = Path(os.path.normpath(str(cand)))
    resolved = cand.resolve(strict=False)
    if _within_any(lexical, roots) or _within_any(resolved, roots):
        uid = os.getuid() if hasattr(os, "getuid") else 0
        cand = Path(tempfile.gettempdir()) / f"hq-policy-{uid}" / "runs"
    if create:
        cand.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(cand, 0o700)
    return cand


def _run_key(checkout: Path, repo: str, number: int) -> str:
    payload = f"{checkout.resolve(strict=False)}\0{repo.casefold()}\0{int(number)}".encode()
    return hashlib.sha256(payload).hexdigest()[:24]


def run_ceiling_path(
    h: ModuleType,
    checkout: Path,
    repo: str,
    number: int,
    *,
    worktree: Path | None = None,
    create: bool = False,
) -> Path:
    git_dir, common_dir = _git_dirs_for(worktree or checkout)
    base = _policy_state_dir(h, repo=worktree or checkout, git_dir=git_dir, common_git_dir=common_dir, create=create)
    return base / f"ceiling-{_run_key(checkout, repo, number)}.json"


def conductor_policy_path(
    h: ModuleType,
    checkout: Path,
    repo: str,
    number: int,
    *,
    worktree: Path | None = None,
    create: bool = True,
) -> Path:
    git_dir, common_dir = _git_dirs_for(worktree or checkout)
    base = _policy_state_dir(h, repo=worktree or checkout, git_dir=git_dir, common_git_dir=common_dir, create=create)
    return base / f"policy-{_run_key(checkout, repo, number)}.json"


def _write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False,
    ) as tmp:
        tmp_path = Path(tmp.name)
        try:
            with contextlib.suppress(OSError):
                os.chmod(tmp_path, 0o600)
            tmp.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            with contextlib.suppress(OSError):
                tmp_path.unlink()
            raise
    os.replace(tmp_path, path)


def read_run_ceiling(h: ModuleType, checkout: Path, repo: str, number: int, *, worktree: Path | None = None) -> dict | None:
    """Read a saved host-only run ceiling. Fails closed if the file exists but is corrupt."""
    path = run_ceiling_path(h, checkout, repo, number, worktree=worktree, create=False)
    if not path.exists() and not path.is_symlink():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise PolicyDenied("policy", "saved run policy ceiling cannot be read") from None
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise PolicyDenied("policy", "saved run policy ceiling is invalid")
    perms = data.get("permissions")
    if not isinstance(perms, dict) or any(type(perms.get(k)) is not bool for k in DATA_RULES):
        raise PolicyDenied("policy", "saved run policy ceiling is invalid")
    return {k: bool(perms[k]) for k in DATA_RULES}


def write_run_ceiling(
    h: ModuleType,
    checkout: Path,
    repo: str,
    number: int,
    effective: dict[str, bool],
    *,
    worktree: Path | None = None,
) -> Path:
    """Persist the monotonic run ceiling (strictly non-widening) in host-only state."""
    path = run_ceiling_path(h, checkout, repo, number, worktree=worktree, create=True)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "permissions": {k: bool(effective[k]) for k in DATA_RULES},
    }
    _write_json_atomic(path, payload)
    return path


def clear_run_ceiling(h: ModuleType, checkout: Path, repo: str, number: int, *, worktree: Path | None = None) -> None:
    """Remove saved ceiling and conductor policy files when a finished worktree is pruned."""
    for fn in (run_ceiling_path, conductor_policy_path):
        with contextlib.suppress(OSError):
            fn(h, checkout, repo, number, worktree=worktree, create=False).unlink(missing_ok=True)


def build_conductor_policy(effective: dict[str, bool]) -> dict:
    """Versioned Conductor `--policy` JSON object (schema_version 1)."""
    return {
        "schema_version": SCHEMA_VERSION,
        "permissions": {
            "github": True,
            "git_push": True,
            "hosted_agents": bool(effective["hosted_agents"]),
            "jev": bool(effective["jev"]),
        },
        "sandbox": dict(DEFAULT_CONDUCTOR_SANDBOX),
    }


def write_conductor_policy(
    h: ModuleType,
    checkout: Path,
    repo: str,
    number: int,
    effective: dict[str, bool],
    *,
    worktree: Path | None = None,
) -> Path:
    """Write the versioned Conductor `--policy` JSON file outside the repo and `.git`."""
    path = conductor_policy_path(h, checkout, repo, number, worktree=worktree, create=True)
    _write_json_atomic(path, build_conductor_policy(effective))
    return path


# ---------------------------------------------------------------- effective rule resolution

def compute_effective_rules(
    h: ModuleType,
    root: Path,
    *,
    repo: str | None = None,
    explicit_hq: str | None = None,
    hq: dict | None = None,
    need_hq_checkout: bool = True,
    saved_ceiling: dict[str, bool] | None = None,
    strict_config: bool = True,
) -> dict:
    """Compute effective data rules by intersecting org.yml, hq.yml, hq.yml repo_rules, and saved run ceiling."""
    try:
        if strict_config and not h.present(root / "hq.yml"):
            raise h.HqError(f"{root / 'hq.yml'}: missing hq.yml")
        cfg = h.load_instance(root)
    except h.Unreadable as e:
        raise h.HqError(h.denied(e)) from None

    if hq is None:
        hq = h.org.resolve(h, root, explicit_hq, need_checkout=need_hq_checkout)
    org_policy = hq["org"] if hq is not None else None

    if strict_config:
        rr_errors = check_repo_rules(h, cfg, org_policy)
        if rr_errors:
            raise h.HqError("\n".join(rr_errors))
        if hq is not None:
            org_errors = h.org.violations(h, root, hq)
            if org_errors:
                raise h.HqError("\n".join(f"HQ rule: {e}" for e in org_errors))

    matched_repo, repo_entry = _lookup_repo_rule_entry(cfg, repo)
    rules: dict[str, dict] = {}
    effective: dict[str, bool] = {}

    for key in DATA_RULES:
        org_val = bool(org_policy[key]) if org_policy is not None and key in org_policy else None
        factory_explicit = key in cfg and type(cfg[key]) is bool
        factory_val = bool(cfg[key]) if factory_explicit else False
        repo_val = repo_entry[key] if key in repo_entry and type(repo_entry[key]) is bool else None
        ceil_val = bool(saved_ceiling[key]) if saved_ceiling is not None and key in saved_ceiling else None

        # Strictest applicable rule wins (logical AND across all present layers; never widens).
        allowed = factory_val
        if org_val is False:
            allowed = False
        if repo_val is False:
            allowed = False
        if ceil_val is False:
            allowed = False

        if org_val is False:
            source = "org.yml"
        elif not factory_val:
            source = "hq.yml" if factory_explicit else "hq.yml (default)"
        elif repo_val is False:
            source = f"hq.yml repo_rules ({matched_repo or repo})"
        elif ceil_val is False:
            source = "run_ceiling"
        else:
            source = "hq.yml"

        effective[key] = allowed
        rules[key] = {
            "allowed": allowed,
            "source": source,
            "layers": {
                "org": org_val,
                "factory": factory_val,
                "repo": repo_val,
                "run_ceiling": ceil_val,
            },
        }

    return {
        "factory": str(cfg.get("name") or root.name),
        "repo": matched_repo or repo,
        "effective": effective,
        "rules": rules,
        "repo_rules": normalized_repo_rules(cfg),
        "hq": hq,
        "restricted": not (effective["jev"] and effective["hosted_agents"]),
        "conductor_policy": build_conductor_policy(effective),
    }


# ---------------------------------------------------------------- local-only route verification

def validate_conductor_routes(routes: object, clis: dict) -> str | None:
    if not isinstance(routes, dict):
        return "conductor config routes must be an object"
    for vendor, entry in routes.items():
        if not isinstance(vendor, str) or not vendor.strip() or vendor.splitlines() != [vendor]:
            return "conductor config routes key is invalid"
        if not isinstance(entry, dict):
            return "conductor config route entry must be an object"
        if set(entry) - ROUTE_KEYS:
            return "conductor config route entry has unknown key"
        if type(entry.get("local_only")) is not bool:
            return "conductor config route local_only must be true or false"
        cli = entry.get("cli")
        if cli is not None:
            if not isinstance(cli, str) or cli not in VALID_CLIS:
                return "conductor config route cli is unrecognized"
            mapped = clis.get(vendor)
            if mapped and mapped != cli:
                return "conductor config route cli mismatch"
        models = entry.get("models")
        if models is not None and (
            not isinstance(models, list)
            or not models
            or not all(isinstance(m, str) and m.strip() and m.splitlines() == [m] for m in models)
        ):
            return "conductor config route models is invalid"
        endpoint = entry.get("endpoint")
        if entry["local_only"] and not endpoint:
            return "local route endpoint is missing"
        if endpoint is not None and (
            not isinstance(endpoint, str) or not endpoint.strip() or endpoint.splitlines() != [endpoint]
        ):
            return "local route endpoint is invalid"
        endpoint_env = entry.get("endpoint_env")
        if endpoint_env is not None and (
            not isinstance(endpoint_env, str) or not ENV_NAME_RE.fullmatch(endpoint_env)
        ):
            return "local route endpoint_env is invalid"
        route_env = entry.get("env", {})
        if not isinstance(route_env, dict):
            return "local route env must be an object"
        for k, v in route_env.items():
            if not isinstance(k, str) or not ENV_NAME_RE.fullmatch(k):
                return "local route env contains invalid variable name"
            if not isinstance(v, str) or v.splitlines() != [v]:
                return "local route env contains invalid value"
    return None


def read_launch_file(h: ModuleType, path: Path, what: str, types: dict[str, type], required: bool = False) -> dict | None:
    """One conductor or jflow settings file that a launch uses, None when it is absent and may be. A broken one denies
    the launch, named by `what`, never by its path or content: an ignored file may hold a stricter rule."""
    try:
        data = h.read_settings(path, h.parse_json)
    except h.Unreadable as e:
        raise PolicyDenied("policy", f"{what} cannot be used: {e.strerror}") from None
    if data is None and required:
        raise PolicyDenied("policy", f"{what} cannot be read: it is missing")
    for key, kind in types.items():
        if data and key in data and type(data[key]) is not kind:
            raise PolicyDenied("policy", f"{what}: {key} must be {'true or false' if kind is bool else 'a map'}")
    return data


CONDUCTOR_TYPES = {"clis": dict, "routes": dict, "jev": dict, "different_vendors": bool}
JFLOW_TYPES = {"seats": dict, "different_vendors": bool}


def load_conductor_host_config(
    h: ModuleType,
    conductor_path: Path | None,
    explicit_config: str | None,
    *,
    repo: Path | None = None,
    git_dir: Path | None = None,
    common_git_dir: Path | None = None,
) -> dict:
    """Load Conductor's host config (`clis`, `routes`, `jev`) with trusted-path checks on `--config` / `$CONDUCTOR_CONFIG`."""
    config: dict = {
        "clis": dict(ADAPTER_BY_VENDOR),
        "routes": {},
        "jev": {"enabled": False},
    }
    layers = []
    if conductor_path is not None:
        layers.append(read_launch_file(h, conductor_path.parent.parent / "config.json", "the installed conductor config.json",
                                       CONDUCTOR_TYPES))
    raw_override = explicit_config or os.environ.get("CONDUCTOR_CONFIG")
    if raw_override:
        resolved = check_config_path_trusted(
            raw_override, repo=repo, git_dir=git_dir, common_git_dir=common_git_dir,
        )
        assert resolved is not None
        override = read_launch_file(h, resolved, "conductor config file", CONDUCTOR_TYPES, required=True)
        if override.get("schema_version") != 1:
            raise PolicyDenied("policy", "conductor config file needs schema_version 1")
        layers.append(override)
        if override.get("different_vendors") is False:
            config["vendors_off"] = "conductor config file"
    for layer in layers:
        for key in ("clis", "routes", "jev"):
            config[key].update((layer or {}).get(key) or {})

    route_err = validate_conductor_routes(config["routes"], config["clis"])
    if route_err:
        raise PolicyDenied("hosted_agents", route_err)
    return config


def _resolve_loopback_ips(host: str, port: int, *, reason_non_local: str) -> list[str]:
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        addr = None
    if addr is not None:
        if not addr.is_loopback:
            raise PolicyDenied("hosted_agents", reason_non_local)
        return [str(addr)]
    low = host.rstrip(".").lower()
    if low != "localhost" and not low.endswith(".localhost"):
        raise PolicyDenied("hosted_agents", reason_non_local)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise PolicyDenied("hosted_agents", reason_non_local) from None
    ips: list[str] = []
    for _, _, _, _, sockaddr in infos:
        ip_str = sockaddr[0].split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            raise PolicyDenied("hosted_agents", reason_non_local) from None
        if not ip.is_loopback:
            raise PolicyDenied("hosted_agents", reason_non_local)
        if ip_str not in ips:
            ips.append(ip_str)
    if not ips:
        raise PolicyDenied("hosted_agents", reason_non_local)
    return ips


def _parse_loopback_url(url: str, *, reason_non_local: str) -> tuple[urllib.parse.SplitResult, str, int, list[str]]:
    if not isinstance(url, str) or not url.strip() or url.splitlines() != [url]:
        raise PolicyDenied("hosted_agents", reason_non_local)
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise PolicyDenied("hosted_agents", reason_non_local)
    if parsed.username is not None or parsed.password is not None:
        raise PolicyDenied("hosted_agents", reason_non_local)
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        raise PolicyDenied("hosted_agents", reason_non_local) from None
    host = parsed.hostname
    ips = _resolve_loopback_ips(host, port, reason_non_local=reason_non_local)
    return parsed, host, port, ips


def _probe_loopback_http(scheme: str, ip: str, port: int, target: str, host_header: str) -> tuple[int, str | None]:
    for method in ("HEAD", "GET"):
        conn = None
        try:
            if scheme == "https":
                conn = http.client.HTTPSConnection(
                    ip, port, timeout=LOCAL_VERIFY_TIMEOUT, context=ssl.create_default_context(),
                )
            else:
                conn = http.client.HTTPConnection(ip, port, timeout=LOCAL_VERIFY_TIMEOUT)
            conn.request(method, target, headers={"Host": host_header, "Connection": "close"})
            resp = conn.getresponse()
            status = resp.status
            location = resp.getheader("Location")
            resp.read(0)
            if method == "HEAD" and status in (405, 501):
                continue
            return status, location
        except (OSError, http.client.HTTPException, ssl.SSLError):
            raise PolicyDenied("hosted_agents", "local route destination is unreachable") from None
        finally:
            if conn is not None:
                with contextlib.suppress(OSError):
                    conn.close()
    return 200, None


def verify_local_endpoint(endpoint: str) -> None:
    """Verify endpoint resolves only to loopback and never redirects to a non-local destination."""
    current = endpoint
    for _ in range(MAX_LOCAL_REDIRECTS + 1):
        parsed, host, port, ips = _parse_loopback_url(
            current, reason_non_local="local route endpoint is not local loopback",
        )
        target = parsed.path or "/"
        if parsed.query:
            target = f"{target}?{parsed.query}"
        host_header = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        status, location = _probe_loopback_http(parsed.scheme, ips[0], port, target, host_header)
        if 300 <= status < 400:
            if not location:
                raise PolicyDenied("hosted_agents", "local route redirects to non-local destination")
            nxt = urllib.parse.urljoin(current, location)
            _parse_loopback_url(nxt, reason_non_local="local route redirects to non-local destination")
            current = nxt
            continue
        return
    raise PolicyDenied("hosted_agents", "local route redirects to non-local destination")


def _canonical_endpoint(url: str) -> tuple[str, str, int, str, str]:
    parsed = urllib.parse.urlsplit(url.strip())
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return (parsed.scheme.lower(), (parsed.hostname or "").lower(), port, parsed.path or "/", parsed.query)


def _route_env(route: dict) -> dict[str, str]:
    out = dict(route.get("env") or {})
    if route.get("endpoint_env") and route.get("endpoint"):
        out[route["endpoint_env"]] = route["endpoint"]
    return out


def classify_adapter(
    *,
    harness: str | None = None,
    vendor: str | None = None,
    clis: dict | None = None,
    dream_harness: str | None = None,
) -> str:
    """Resolve a built-in canonical CLI adapter (`claude`, `codex`, `copilot`, `antigravity`).

    Fails closed on any unrecognized adapter.
    """
    if dream_harness is not None:
        cli = ADAPTER_BY_DREAM.get(str(dream_harness))
        if cli is None:
            raise PolicyDenied("adapter", "unrecognized dream adapter")
        return cli
    if harness is not None:
        cli = ADAPTER_BY_HARNESS.get(str(harness))
        if cli is None:
            raise PolicyDenied("adapter", "unrecognized harness adapter")
        return cli
    if vendor is not None:
        mapped = (clis or {}).get(str(vendor)) or ADAPTER_BY_VENDOR.get(str(vendor))
        cli = ADAPTER_BY_HARNESS.get(str(mapped)) if mapped else None
        if cli is None or cli not in VALID_CLIS:
            raise PolicyDenied("adapter", "unrecognized vendor adapter")
        return cli
    raise PolicyDenied("adapter", "adapter is missing")


def verify_local_route(
    *,
    cli: str,
    vendor: str | None,
    model: str | None,
    conductor_cfg: dict,
    base_env: dict[str, str] | None = None,
    supports_codex_config_binding: bool = True,
) -> tuple[dict[str, str], str]:
    """Verify a bound loopback `local_only` route for `cli`/`vendor`/`model`.

    Returns `(route_env, endpoint)` on success or raises `PolicyDenied`.
    """
    if cli not in VALID_CLIS:
        raise PolicyDenied("adapter", "unrecognized adapter")
    if cli in HOSTED_ONLY_CLIS:
        raise PolicyDenied("hosted_agents", "adapter has no local-only destination binding")
    routes = conductor_cfg.get("routes") or {}
    route = routes.get(vendor) if vendor else None
    if route is None and vendor is None:
        # Auxiliary callers (e.g. `hq brain dream`) may only know the CLI name.
        clis = conductor_cfg.get("clis") or {}
        matches = [
            r for v, r in routes.items()
            if isinstance(r, dict) and r.get("local_only")
            and (r.get("cli") == cli or (r.get("cli") is None and (clis.get(v) == cli or ADAPTER_BY_VENDOR.get(v) == cli)))
        ]
        if len(matches) == 1:
            route = matches[0]
    if not isinstance(route, dict) or not route.get("local_only"):
        raise PolicyDenied("hosted_agents", "hosted agents are denied by policy")
    if route.get("cli") and route["cli"] != cli:
        raise PolicyDenied("hosted_agents", "local route cli mismatch")
    if route.get("models") is not None and (not model or model not in route["models"]):
        raise PolicyDenied("hosted_agents", "local route model is not bound")
    endpoint = route.get("endpoint")
    if not endpoint:
        raise PolicyDenied("hosted_agents", "local route endpoint is missing")
    verify_local_endpoint(endpoint)

    extra_env = _route_env(route)
    for val in extra_env.values():
        if URL_SCHEME_RE.match(val.strip()):
            _parse_loopback_url(val, reason_non_local="local route environment points to non-local destination")
    merged_env = dict(os.environ if base_env is None else base_env)
    merged_env.update(extra_env)
    for var in (*PROXY_ENV_VARS, *BASE_URL_ENV_VARS):
        val = merged_env.get(var, "").strip()
        if val:
            _parse_loopback_url(val, reason_non_local="local route environment points to non-local destination")

    if cli in CONFIG_BOUND_CLIS:
        if not supports_codex_config_binding:
            raise PolicyDenied("hosted_agents", "caller cannot bind codex local-only destination")
        if route.get("endpoint_env"):
            raise PolicyDenied("hosted_agents", "local route does not bind cli destination")
        return extra_env, endpoint

    cli_vars = CLI_ENDPOINT_ENVS.get(cli, ())
    bound_vars = [v for v in cli_vars if extra_env.get(v, "").strip()]
    if not bound_vars:
        raise PolicyDenied("hosted_agents", "local route does not bind cli destination")
    if cli == "copilot" and merged_env.get("COPILOT_PROVIDERS_CONFIG", "").strip():
        raise PolicyDenied("hosted_agents", "local route environment overrides cli destination")
    expected_ep = _canonical_endpoint(endpoint)
    for var in cli_vars:
        val = merged_env.get(var, "").strip()
        if val and _canonical_endpoint(val) != expected_ep:
            raise PolicyDenied("hosted_agents", "local route destination binding mismatch")
    return extra_env, endpoint


def codex_local_cli_args(endpoint: str) -> list[str]:
    """`-c` overrides matching Conductor's codex local route binding."""
    return [
        "-c", 'model_provider="conductor_local"',
        "-c", 'model_providers.conductor_local.name="conductor_local"',
        "-c", f"model_providers.conductor_local.base_url={json.dumps(endpoint)}",
        "-c", 'model_providers.conductor_local.wire_api="responses"',
        "-c", f"openai_base_url={json.dumps(endpoint)}",
    ]


# ---------------------------------------------------------------- effective jflow seats & chain inspection

def read_jflow_file(h: ModuleType, path: Path, what: str, required: bool = False) -> tuple[str, dict]:
    """(its name, one jflow layer, {} when it is absent and may be)."""
    data = read_launch_file(h, path, what, JFLOW_TYPES, required) or {}
    if not isinstance(data.get("other_vendor"), (dict, type(None))) or not all(
            isinstance(seat, dict) for seat in data.get("seats", {}).values()):
        raise PolicyDenied("policy", f"{what}: each seat and other_vendor must be a map")
    return what, data


def check_worktree_config(h: ModuleType, worktree: Path) -> None:
    """A run worktree's own .jflow/config.json, checked before hq writes anything for the run."""
    read_jflow_file(h, worktree / ".jflow" / "config.json", ".jflow/config.json")


def _merge_jflow_configs(layers: list[tuple[str, dict]]) -> dict:
    """The layers with the later ones winning. `vendors_off` names the layer that leaves different_vendors false."""
    merged: dict = {"seats": {}, "different_vendors": True}
    for name, layer in layers:
        if "different_vendors" in layer:
            merged["different_vendors"] = layer["different_vendors"]
            merged["vendors_off"] = name if layer["different_vendors"] is False else None
        if "other_vendor" in layer:
            merged["other_vendor"] = layer["other_vendor"]
        merged["seats"].update(layer.get("seats") or {})
    return merged


def _roster_seat_harnesses(h: ModuleType, roster: dict | None, repo: str | None) -> dict[tuple[str, str], str]:
    """Map `(vendor, model)` to harness name from `roster.yml` (including per-repo overrides and fallbacks)."""
    if not isinstance(roster, dict):
        return {}
    mapping: dict[tuple[str, str], str] = {}

    def walk(node):
        while isinstance(node, dict):
            harness = node.get("harness")
            vendor = node.get("vendor")
            model = node.get("model")
            if isinstance(harness, str) and isinstance(vendor, str) and isinstance(model, str):
                mapping[(vendor, model)] = harness
            for item in node.get("pool") or []:
                if isinstance(item, dict):
                    walk(item)
            node = node.get("fallback")

    seats = dict(roster.get("seats") or {})
    if repo:
        seats.update(h.roster_repo(roster, repo).get("seats") or {})
    for s in seats.values():
        walk(s)
    if isinstance(roster.get("other_vendor"), dict):
        walk(roster["other_vendor"])
    return mapping


def effective_jflow_config(
    h: ModuleType,
    root: Path,
    *,
    repo: str | None = None,
    worktree_or_checkout: Path | None = None,
    jflow_path: Path | None = None,
    jflow_config_override: str | None = None,
    roster: dict | None = None,
) -> dict:
    """Reconstruct the exact effective jflow seat config a run will read."""
    layers: list[tuple[str, dict]] = []
    if jflow_path is not None:
        layers.append(read_jflow_file(h, jflow_path.parent.parent / "config.json", "the installed jflow config.json"))
    if worktree_or_checkout is not None:
        layers.append(read_jflow_file(h, worktree_or_checkout / ".jflow" / "config.json", ".jflow/config.json"))
    if jflow_config_override:
        top = Path(jflow_config_override)
        layers.append(read_jflow_file(h, top, f"jflow config override {top.name}", required=True))
    elif roster is not None and repo:
        layers.append(("roster.yml", h.runtime_jflow_config(roster, repo, root)))
    elif roster is not None:
        # Factory-wide inspection without a specific repo: synthesize from roster seats.
        seats = roster.get("seats") or {}
        if all(k in seats for k in ("spec", "build", "check")):
            layers.append(("roster.yml", h.runtime_jflow_config(roster, "", root)))
    elif os.environ.get("JFLOW_CONFIG"):
        layers.append(read_jflow_file(h, Path(os.environ["JFLOW_CONFIG"]), "inherited JFLOW_CONFIG", required=True))
    elif worktree_or_checkout != root:
        layers.append(read_jflow_file(h, root / ".jflow" / "config.json", "the factory's .jflow/config.json"))
    return _merge_jflow_configs(layers)


def _iter_seat_chain(seat: object):
    seen: set[int] = set()
    cur = seat
    depth = 0
    while isinstance(cur, dict) and id(cur) not in seen and depth < 16:
        seen.add(id(cur))
        yield cur, depth > 0
        cur = cur.get("fallback")
        depth += 1


def check_run_seats(
    h: ModuleType,
    *,
    effective_hosted: bool,
    jflow_cfg: dict,
    conductor_cfg: dict,
    roster: dict | None = None,
    repo: str | None = None,
) -> list[dict]:
    """Validate every reachable run seat (primary, fallback, other_vendor) against adapter and hosted_agents rules.

    Returns a list of safe denial dicts `{capability, reason, seat}` (empty when allowed).
    """
    denials: list[dict] = []
    seats = jflow_cfg.get("seats") or {}
    clis = conductor_cfg.get("clis") or {}
    harness_map = _roster_seat_harnesses(h, roster, repo)
    roster_seats = dict((roster or {}).get("seats") or {})
    if roster and repo:
        roster_seats.update(h.roster_repo(roster, repo).get("seats") or {})

    targets: list[tuple[str, object]] = [(step, seats[step]) for step in RUN_SEAT_STEPS if step in seats]
    if jflow_cfg.get("different_vendors", True) is not False and jflow_cfg.get("other_vendor"):
        targets.append(("other_vendor", jflow_cfg["other_vendor"]))

    # If no seat config exists anywhere (minimal stub test without jflow/roster), there is still no verified local route.
    if not targets:
        if not effective_hosted:
            denials.append({
                "capability": "hosted_agents",
                "reason": "hosted agents are denied by policy and no verified local seat route is configured",
                "seat": "build",
            })
        return denials

    checked_keys: set[tuple[str, str | None, str | None, str | None]] = set()
    for step_name, root_seat in targets:
        roster_step = roster_seats.get(step_name) if step_name in roster_seats else None
        roster_chain = [s for s, _ in _iter_seat_chain(roster_step)] if isinstance(roster_step, dict) else []
        for idx, (seat, is_fallback) in enumerate(_iter_seat_chain(root_seat)):
            label = f"{step_name}.fallback" if is_fallback else step_name
            vendor = seat.get("vendor")
            model = seat.get("model")
            harness = seat.get("harness")
            if harness is None and idx < len(roster_chain):
                rc = roster_chain[idx]
                if rc.get("vendor") == vendor and rc.get("model") == model:
                    harness = rc.get("harness")
            if harness is None and isinstance(vendor, str) and isinstance(model, str):
                harness = harness_map.get((vendor, model))
            dedup = (label, harness, vendor, model)
            if dedup in checked_keys:
                continue
            checked_keys.add(dedup)
            try:
                cli = classify_adapter(harness=harness, vendor=vendor, clis=clis)
                if not effective_hosted:
                    verify_local_route(cli=cli, vendor=vendor, model=model, conductor_cfg=conductor_cfg)
            except PolicyDenied as exc:
                denials.append({"capability": exc.capability, "reason": exc.reason, "seat": label})
    return denials


# ---------------------------------------------------------------- conductor capability & full evaluation

def probe_conductor_policy_support(h: ModuleType, conductor_path: Path | None) -> tuple[bool | None, str | None]:
    """Read-only `--help` probe of Conductor for `--policy` support. Never invokes a model."""
    if conductor_path is None or not conductor_path.is_file():
        return None, "conductor.py is not installed"
    try:
        caps = h.compat.probe_conductor(h, conductor_path, h.compat.BASE_CONDUCTOR_FLAGS)
    except h.HqError:
        return None, "installed conductor failed read-only --help capability probe"
    return bool(caps.get("supports_policy")), None


LEGACY_CONDUCTOR_WARNING = (
    "installed conductor does not advertise --policy; continuing because effective data rules are unrestricted"
)


def evaluate_launch(
    h: ModuleType,
    root: Path,
    *,
    repo: str | None = None,
    number: int | None = None,
    checkout: Path | None = None,
    worktree: Path | None = None,
    explicit_hq: str | None = None,
    hq: dict | None = None,
    explicit_conductor: str | None = None,
    conductor_path: Path | None = None,
    conductor_supports_policy: bool | None = None,
    explicit_config: str | None = None,
    explicit_jflow: str | None = None,
    jflow_path: Path | None = None,
    jflow_config_override: str | None = None,
    roster: dict | None = None,
    need_hq_checkout: bool = True,
    apply_saved_ceiling: bool = False,
    require_tools: bool = True,
    jflow_probed: bool = False,
    answer: str | None = None,
) -> dict:
    """Single source of truth for launch, resume, dry-run, and `hq policy` evaluation (read-only)."""
    saved_ceiling = None
    if apply_saved_ceiling and checkout is not None and repo and number is not None:
        saved_ceiling = read_run_ceiling(h, checkout, repo, number, worktree=worktree)

    base = compute_effective_rules(
        h, root, repo=repo, explicit_hq=explicit_hq, hq=hq,
        need_hq_checkout=need_hq_checkout, saved_ceiling=saved_ceiling, strict_config=True,
    )
    denials: list[dict] = []
    warnings: list[str] = []
    unsupported_restrictions: list[dict] = []

    resuming_pin = False
    pinned_conductor_err: str | None = None
    jflow_err: str | None = None
    if worktree is not None and number is not None and (conductor_path is None or jflow_path is None):
        folder: Path | None = None
        with contextlib.suppress(h.HqError):
            folder = h.run_dir(worktree, number)
        if folder is not None:
            try:
                rec = h.compat.read_record(h, folder)
            except h.HqError:
                resuming_pin = True
                if require_tools:
                    denials.append({
                        "capability": "policy",
                        "reason": "saved compatibility record is unreadable or malformed",
                        "seat": None,
                    })
                pinned_conductor_err = "saved compatibility record is unreadable or malformed"
            else:
                if h.compat.is_active_pin(h, folder, rec, answer=answer):
                    assert rec is not None
                    resuming_pin = True
                    if conductor_path is None:
                        try:
                            conductor_path = h.compat._verify_pinned_file(h, "conductor", rec.get("conductor"))
                        except h.HqError:
                            pinned_conductor_err = "pinned conductor is missing or altered"
                    if jflow_path is None:
                        try:
                            jflow_path = h.compat._verify_pinned_file(h, "jflow", rec.get("jflow"))
                        except h.HqError:
                            jflow_err = "pinned jflow is missing or altered"
                    try:
                        verified_cfg = h.compat._verify_pinned_file(
                            h, "jflow_config", rec.get("jflow_config"), allow_none=True,
                        )
                    except h.HqError:
                        if require_tools:
                            denials.append({
                                "capability": "policy",
                                "reason": "pinned jflow config is missing or altered",
                                "seat": None,
                            })
                    else:
                        if jflow_config_override is None and verified_cfg is not None:
                            jflow_config_override = str(verified_cfg)

    if not resuming_pin:
        if conductor_path is None:
            with contextlib.suppress(h.HqError):
                conductor_path = h.compat.resolve_conductor(h, explicit_conductor)

        if jflow_path is None:
            try:
                jflow_path = h.compat.resolve_jflow(h, explicit_jflow, conductor_path)
            except h.HqError:
                jflow_err = "jflow.py is not installed"
        elif not jflow_path.is_file():
            jflow_err = "jflow.py is not installed"

    if pinned_conductor_err is not None:
        supports_policy, probe_err = None, pinned_conductor_err
    elif conductor_supports_policy is None:
        supports_policy, probe_err = probe_conductor_policy_support(h, conductor_path)
    else:
        supports_policy, probe_err = bool(conductor_supports_policy), None

    if supports_policy is False:
        unsupported_restrictions.append({
            "capability": "conductor_policy",
            "flag": "--policy",
            "reason": probe_err or "installed conductor does not advertise --policy",
        })
        if base["restricted"]:
            denials.append({
                "capability": "conductor_policy",
                "reason": "installed conductor does not advertise --policy to enforce active data-rule restrictions",
                "seat": None,
            })
        else:
            warnings.append(LEGACY_CONDUCTOR_WARNING)
    elif supports_policy is None:
        unsupported_restrictions.append({
            "capability": "conductor_policy",
            "flag": "--policy",
            "reason": probe_err or "conductor is unavailable",
        })
        if base["restricted"]:
            denials.append({
                "capability": "conductor_policy",
                "reason": probe_err or "conductor is unavailable to enforce active data-rule restrictions",
                "seat": None,
            })
        elif require_tools:
            denials.append({
                "capability": "conductor",
                "reason": probe_err or "conductor is unavailable",
                "seat": None,
            })

    if require_tools:
        if jflow_err is not None:
            denials.append({
                "capability": "jflow",
                "reason": jflow_err,
                "seat": None,
            })
        elif not jflow_probed and jflow_path is not None:
            try:
                h.compat.probe_jflow(h, jflow_path)
            except h.HqError:
                denials.append({
                    "capability": "jflow",
                    "reason": "installed jflow failed read-only compatibility probe",
                    "seat": None,
                })

    target_dir = worktree or checkout
    git_dir, common_dir = _git_dirs_for(target_dir)
    conductor_cfg: dict | None = None
    try:
        conductor_cfg = load_conductor_host_config(
            h, conductor_path, explicit_config,
            repo=target_dir, git_dir=git_dir, common_git_dir=common_dir,
        )
    except PolicyDenied as exc:
        denials.append({"capability": exc.capability, "reason": exc.reason, "seat": None})

    # Each side is read whatever the other says, so a good --config never hides a broken jflow file, or the reverse.
    jflow_cfg: dict | None = None
    try:
        jflow_cfg = effective_jflow_config(
            h, root, repo=repo, worktree_or_checkout=target_dir,
            jflow_path=jflow_path, jflow_config_override=jflow_config_override, roster=roster,
        )
    except PolicyDenied as exc:
        denials.append({"capability": exc.capability, "reason": exc.reason, "seat": None})
    if base["hq"] and base["hq"]["org"]["different_vendors"]:
        denials.extend({"capability": "policy", "seat": None,
                        "reason": f"{cfg['vendors_off']}: different_vendors: false, but HQ "
                                  f"{base['hq']['repo'] or base['hq']['org']['name']} sets different_vendors: true"}
                       for cfg in (conductor_cfg, jflow_cfg) if cfg and cfg.get("vendors_off"))
    if conductor_cfg is not None and jflow_cfg is not None:
        denials.extend(check_run_seats(
            h,
            effective_hosted=base["effective"]["hosted_agents"],
            jflow_cfg=jflow_cfg,
            conductor_cfg=conductor_cfg,
            roster=roster,
            repo=repo,
        ))

    # Surface verdicts for read-only inspection (never include secrets/paths/URLs/prompts).
    surfaces: dict[str, dict] = {
        "conduct": {"allowed": not denials},
        "route": {"allowed": base["effective"]["jev"]},
        "t3": {
            "allowed": base["effective"]["hosted_agents"],
            **({} if base["effective"]["hosted_agents"] else {
                "reason": "T3 Code cannot enforce hosted_agents: false",
            }),
        },
    }
    if not base["effective"]["hosted_agents"]:
        unsupported_restrictions.append({
            "capability": "t3",
            "flag": None,
            "reason": "T3 Code does not support local-only model routing under hosted_agents: false",
        })

    result = {
        "schema_version": SCHEMA_VERSION,
        "factory": base["factory"],
        "repo": base["repo"],
        "target": f"{base['repo']}#{number}" if base["repo"] and number is not None else None,
        "allowed": not denials,
        "restricted": base["restricted"],
        "rules": base["rules"],
        "repo_rules": base["repo_rules"],
        "conductor_policy": base["conductor_policy"],
        "conductor": {"supports_policy": supports_policy},
        "unsupported_restrictions": unsupported_restrictions,
        "warnings": warnings,
        "denials": denials,
        "surfaces": surfaces,
    }
    return h.compat.redact_obj(h, result)


def raise_if_denied(evaluation: dict) -> None:
    """Raise `PolicyDenied` with the first safe denial reason when `evaluation['allowed']` is False."""
    if evaluation.get("allowed"):
        return
    denials = evaluation.get("denials") or []
    first = denials[0] if denials else {"capability": "policy", "reason": "disallowed by effective data rules"}
    seat = first.get("seat")
    reason = f"{seat}: {first['reason']}" if seat else str(first["reason"])
    raise PolicyDenied(str(first.get("capability") or "policy"), reason)


# ---------------------------------------------------------------- surface-specific enforcers

def enforce_jev(h: ModuleType, root: Path, *, repo: str | None = None, explicit_hq: str | None = None) -> dict:
    """Enforce effective `jev` rule before `hq route --suggest` sends any request."""
    base = compute_effective_rules(h, root, repo=repo, explicit_hq=explicit_hq, need_hq_checkout=True)
    if not base["effective"]["jev"]:
        src = base["rules"]["jev"]["source"]
        raise PolicyDenied("jev", f"Jev is disabled by {src}")
    return base


def enforce_chat(
    h: ModuleType,
    root: Path,
    *,
    repo: str | None = None,
    explicit_hq: str | None = None,
    explicit_config: str | None = None,
    explicit_conductor: str | None = None,
    backend: str = "acp",
    seat: dict | None = None,
) -> tuple[dict, dict[str, str], str | None]:
    """Enforce effective data rules on `hq web` direct ACP chats, T3 Code chats, and Open in T3 Code.

    Returns `(effective_info, route_env, local_endpoint_or_None)`.
    """
    base = compute_effective_rules(h, root, repo=repo, explicit_hq=explicit_hq, need_hq_checkout=True)
    if backend == "t3":
        if not base["effective"]["hosted_agents"]:
            raise PolicyDenied("hosted_agents", "T3 Code is denied while hosted_agents is false")
        if seat is not None:
            classify_adapter(harness=seat.get("harness"), vendor=seat.get("vendor"))
        return base, {}, None

    if seat is None:
        raise PolicyDenied("adapter", "chat seat is missing")
    conductor_path = None
    with contextlib.suppress(h.HqError):
        conductor_path = h.compat.resolve_conductor(h, explicit_conductor)
    conductor_cfg = load_conductor_host_config(h, conductor_path, explicit_config)
    cli = classify_adapter(harness=seat.get("harness"), vendor=seat.get("vendor"), clis=conductor_cfg.get("clis"))
    if base["effective"]["hosted_agents"]:
        return base, {}, None
    route_env, endpoint = verify_local_route(
        cli=cli, vendor=seat.get("vendor"), model=seat.get("model"),
        conductor_cfg=conductor_cfg, supports_codex_config_binding=True,
    )
    return base, route_env, endpoint


def enforce_improve(
    h: ModuleType,
    root: Path,
    seat: dict,
    *,
    repo: str | None = None,
    explicit_hq: str | None = None,
    explicit_config: str | None = None,
    explicit_conductor: str | None = None,
) -> tuple[dict, dict[str, str], str | None]:
    """Enforce effective `hosted_agents` and adapter classification before `hq improve` invokes a model CLI."""
    base = compute_effective_rules(h, root, repo=repo, explicit_hq=explicit_hq, need_hq_checkout=True)
    cli = classify_adapter(harness=seat.get("harness"))
    if base["effective"]["hosted_agents"]:
        return base, {}, None
    conductor_path = None
    with contextlib.suppress(h.HqError):
        conductor_path = h.compat.resolve_conductor(h, explicit_conductor)
    conductor_cfg = load_conductor_host_config(h, conductor_path, explicit_config)
    vendor = seat.get("vendor")
    if not vendor:
        harnesses, _ = h.load_harnesses(root)
        h_def = harnesses.get(seat.get("harness")) or {}
        for v, models in (h_def.get("models") or {}).items():
            if seat.get("model") in models:
                vendor = v
                break
        if not vendor and len(h_def.get("models") or {}) == 1:
            vendor = next(iter(h_def["models"]))
    route_env, endpoint = verify_local_route(
        cli=cli, vendor=vendor, model=seat.get("model"),
        conductor_cfg=conductor_cfg, supports_codex_config_binding=True,
    )
    return base, route_env, endpoint


def _dream_flag_value(rest: list[str], flag: str) -> str | None:
    for i, arg in enumerate(rest):
        if arg == "--":
            break
        if arg == flag and i + 1 < len(rest):
            return rest[i + 1]
        if arg.startswith(flag + "="):
            return arg.split("=", 1)[1]
    return None


def enforce_dream(
    h: ModuleType,
    root: Path | None,
    rest: list[str],
    *,
    repo: str | None = None,
    explicit_hq: str | None = None,
    explicit_config: str | None = None,
    explicit_conductor: str | None = None,
) -> dict[str, str]:
    """Enforce effective `hosted_agents` and adapter classification before `hq brain dream` runs model CLIs.

    Returns extra environment variables to apply when verified local routes are used.
    """
    is_mock = h.has_cli_flag(rest, "--mock")
    is_dry = h.has_cli_flag(rest, "--dry-run")
    is_catch_up = h.has_cli_flag(rest, "--catch-up")

    dream_cfg = (h.load_instance(root).get("dream") or {}) if root else {}
    if not isinstance(dream_cfg, dict):
        dream_cfg = {}

    stages: list[tuple[str, str, str | None]] = []
    for role, default_h in (("writer", "claude"), ("pruner", "codex")):
        role_cfg = dream_cfg.get(role) if isinstance(dream_cfg.get(role), dict) else {}
        harness = _dream_flag_value(rest, f"--{role}-harness") or role_cfg.get("harness") or default_h
        model = _dream_flag_value(rest, f"--{role}-model") or role_cfg.get("model")
        stages.append((role, str(harness), str(model) if model else None))

    # Always reject unrecognized dream adapters before invoking brain.py.
    stage_clis: list[tuple[str, str, str | None]] = []
    for role, harness, model in stages:
        cli = classify_adapter(dream_harness=harness)
        stage_clis.append((role, cli, model))

    if is_mock or is_dry or is_catch_up or root is None:
        return {}

    base = compute_effective_rules(h, root, repo=repo, explicit_hq=explicit_hq, need_hq_checkout=True)
    if base["effective"]["hosted_agents"]:
        return {}

    conductor_path = None
    with contextlib.suppress(h.HqError):
        conductor_path = h.compat.resolve_conductor(h, explicit_conductor)
    conductor_cfg = load_conductor_host_config(h, conductor_path, explicit_config)
    extra_env: dict[str, str] = {}
    for _role, cli, model in stage_clis:
        # brain.py invokes `codex exec` directly without Conductor's `-c model_provider` overrides,
        # so codex cannot be bound to a local-only endpoint for `hq brain dream`.
        env_part, _ = verify_local_route(
            cli=cli, vendor=None, model=model,
            conductor_cfg=conductor_cfg, supports_codex_config_binding=False,
        )
        extra_env.update(env_part)
    return extra_env


# ---------------------------------------------------------------- web & CLI formatting

def factory_settings_summary(
    h: ModuleType,
    root: Path,
    *,
    explicit_hq: str | None = None,
    explicit_conductor: str | None = None,
    explicit_config: str | None = None,
) -> dict:
    """Read-only effective data-rule summary for `hq web` Factory Settings (never raises on invalid config)."""
    try:
        base = compute_effective_rules(
            h, root, repo=None, explicit_hq=explicit_hq, need_hq_checkout=False, strict_config=False,
        )
    except h.HqError as exc:
        return {
            "effective": {},
            "repo_rules": {},
            "repos": [],
            "conductor": {"supports_policy": None},
            "unsupported_restrictions": [],
            "warnings": [h.compat.redact_text(h, str(exc))],
        }

    conductor_path = None
    with contextlib.suppress(h.HqError):
        conductor_path = h.compat.resolve_conductor(h, explicit_conductor)
    supports_policy, probe_err = probe_conductor_policy_support(h, conductor_path)

    unsupported: list[dict] = []
    warnings: list[str] = []
    if supports_policy is False:
        unsupported.append({
            "capability": "conductor_policy",
            "flag": "--policy",
            "reason": probe_err or "installed conductor does not advertise --policy",
        })
        if base["restricted"]:
            warnings.append("Installed conductor does not advertise --policy; restricted runs will fail closed.")
        else:
            warnings.append(LEGACY_CONDUCTOR_WARNING)
    elif supports_policy is None:
        unsupported.append({
            "capability": "conductor_policy",
            "flag": "--policy",
            "reason": probe_err or "conductor is unavailable",
        })

    repos_out = []
    for repo in h.connected_repos(root):
        r_base = compute_effective_rules(
            h, root, repo=repo, explicit_hq=explicit_hq, hq=base["hq"],
            need_hq_checkout=False, strict_config=False,
        )
        repos_out.append({
            "repo": repo,
            "effective": r_base["rules"],
            "overrides": base["repo_rules"].get(repo) or {},
        })

    return h.compat.redact_obj(h, {
        "effective": base["rules"],
        "repo_rules": base["repo_rules"],
        "repos": repos_out,
        "conductor": {"supports_policy": supports_policy},
        "unsupported_restrictions": unsupported,
        "warnings": warnings,
    })


def format_evaluation_text(ev: dict) -> str:
    """Human-readable summary for `hq policy` and `hq conduct --dry-run`."""
    verdict = "allowed" if ev["allowed"] else "denied"
    head = f"policy: {verdict} (factory {ev['factory']}"
    if ev.get("target"):
        head += f", target {ev['target']}"
    elif ev.get("repo"):
        head += f", repo {ev['repo']}"
    head += ")"
    lines = [head]
    for key in DATA_RULES:
        info = ev["rules"][key]
        state = "allowed" if info["allowed"] else "denied"
        lines.append(f"  {key}: {state} (source: {info['source']})")
    if ev.get("repo_rules"):
        lines.append("  repo_rules:")
        for r, vals in sorted(ev["repo_rules"].items()):
            pairs = ", ".join(f"{k}={str(v).lower()}" for k, v in sorted(vals.items()))
            lines.append(f"    {r}: {pairs}")
    sp = ev["conductor"]["supports_policy"]
    sp_label = "supported" if sp is True else ("unavailable" if sp is None else "unsupported")
    lines.append(f"  conductor --policy: {sp_label}")
    lines.extend(f"  unsupported: {item['capability']}: {item['reason']}" for item in ev.get("unsupported_restrictions") or [])
    lines.extend(f"  warning: {warn}" for warn in ev.get("warnings") or [])
    for d in ev.get("denials") or []:
        prefix = f"{d['seat']}: " if d.get("seat") else ""
        lines.append(f"  denied ({d['capability']}): {prefix}{d['reason']}")
    return "\n".join(lines)


def pinned_jflow_config_for_worktree(h: ModuleType, worktree: Path | None, number: int | None) -> str | None:
    """Read-only lookup of a run worktree's pinned `JFLOW_CONFIG` (trial or release-compatibility record)."""
    if worktree is None or number is None:
        return None
    try:
        folder = h.run_dir(worktree, number)
    except h.HqError:
        return None
    trial_cfg = folder / h.TRIAL_CONFIG
    if (folder / h.TRIAL_PIN).is_file() and trial_cfg.is_file():
        return str(trial_cfg)
    rec = None
    with contextlib.suppress(h.HqError):
        rec = h.compat.read_record(h, folder)
    if isinstance(rec, dict):
        jc = rec.get("jflow_config")
        if isinstance(jc, dict) and isinstance(jc.get("path"), str) and jc["path"].strip():
            return jc["path"]
    return None


def cmd_policy(h: ModuleType, a) -> None:
    """Read-only inspection of effective data rules for a factory, repo, or issue target."""
    root = h.find_root(a.root)
    repo: str | None = None
    number: int | None = None
    checkout: Path | None = None
    worktree: Path | None = None
    if getattr(a, "target", None):
        repo, number = h.resolve_target(root, a.target)
        with contextlib.suppress(h.HqError):
            checkout = h.find_checkout(root, repo)
            worktree = h.compat._existing_worktree(h, checkout, number)
    elif getattr(a, "repo", None):
        repo = h.pick_repo(h.connected_repos(root), a.repo)
        with contextlib.suppress(h.HqError):
            checkout = h.find_checkout(root, repo)
    roster = h.load_valid_roster(root)
    pinned_cfg = pinned_jflow_config_for_worktree(h, worktree, number)
    ev = evaluate_launch(
        h,
        root,
        repo=repo,
        number=number,
        checkout=checkout,
        worktree=worktree,
        explicit_hq=getattr(a, "hq", None),
        explicit_conductor=getattr(a, "conductor", None),
        explicit_config=getattr(a, "config", None),
        explicit_jflow=getattr(a, "jflow", None),
        jflow_config_override=pinned_cfg,
        roster=roster,
        need_hq_checkout=True,
        apply_saved_ceiling=worktree is not None,
    )
    if getattr(a, "json", False):
        print(json.dumps(ev, indent=2))
    else:
        print(format_evaluation_text(ev))
