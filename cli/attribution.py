"""Optional builder attribution measurement, cost preview, batch cache, and approved fallback dispatch (#346).

Standard library only (plus PyYAML via `hq`), Python 3.9+.
"""
from __future__ import annotations

import contextlib
import copy
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

SCHEMA_VERSION = 1
DEFAULT_BATCH_ID = "default"
BATCH_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
ACP_BIN = {
    "claude": "claude-agent-acp",
    "codex": "codex-acp",
    "copilot": "copilot",
    "antigravity": "agy",
}
HEADLESS_BIN = {
    "claude": "claude",
    "codex": "codex",
    "copilot": "copilot",
    "antigravity": "agy",
}
RELEVANT_CONDUCTOR_ENV = (
    "CONDUCTOR_CONFIG",
    "CONDUCTOR_SANDBOX",
    "CLAUDE_SANDBOX",
    "CODEX_SANDBOX",
    "COPILOT_SANDBOX",
    "ANTHROPIC_BASE_URL",
    "OPENAI_BASE_URL",
    "OPENAI_API_BASE",
    "GEMINI_API_BASE",
    "GOOGLE_GEMINI_BASE_URL",
    "COPILOT_API_URL",
    "COPILOT_PROVIDER_BASE_URL",
    "COPILOT_PROVIDERS_CONFIG",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
)
RELEVANT_GIT_ENV_EXACT = (
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "GIT_CONFIG_NOSYSTEM",
    "GIT_TEMPLATE_DIR",
    "GIT_EXEC_PATH",
)
SECRET_KEY_RE = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|PRIVATE_KEY|AUTH|CREDENTIAL)", re.IGNORECASE)
PROBE_LINE_RE = re.compile(r"^(PASS|FAIL)\s+(\S+)\s+(\S+)\s+(\S+)(?::\s*(.*))?$")
PROBE_TIMEOUT_SECONDS = 300


# ---------------------------------------------------------------- redaction helpers

def collect_config_secrets(conductor_cfg: dict | None) -> tuple[str, ...]:
    """Extract secret-like values from Conductor host config route env without returning raw keys."""
    if not isinstance(conductor_cfg, dict):
        return ()
    values: set[str] = set()
    routes = conductor_cfg.get("routes")
    if isinstance(routes, dict):
        for entry in routes.values():
            if not isinstance(entry, dict):
                continue
            route_env = entry.get("env")
            if not isinstance(route_env, dict):
                continue
            for key, val in route_env.items():
                if not isinstance(val, str) or len(val) < 4:
                    continue
                if (isinstance(key, str) and SECRET_KEY_RE.search(key)) or _looks_secret_value(val):
                    values.add(val)
    return tuple(sorted(values, key=len, reverse=True))


def _looks_secret_value(value: str) -> bool:
    return bool(
        re.search(
            r"\b(?:gh[pousr]_[A-Za-z0-9]{12,}|github_pat_[A-Za-z0-9_]{12,}|"
            r"sk-(?:ant-|proj-)?[A-Za-z0-9_-]{12,}|xox[abp]-[A-Za-z0-9-]{10,}|"
            r"bearer\s+[A-Za-z0-9._~+/=-]{10,})\b",
            value,
            re.IGNORECASE,
        )
    )


def redact_text(h: ModuleType, text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Redact HQ secret patterns, compat env/token patterns, readiness patterns, and extra config secrets."""
    out = str(text)
    for secret in sorted(set(extra_secrets), key=len, reverse=True):
        if len(secret) >= 4:
            out = out.replace(secret, "[redacted]")
    out = h.compat.redact_text(h, out)
    return h.readiness.redact_text(h, out)


def redact_obj(h: ModuleType, value, extra_secrets: tuple[str, ...] = ()):
    """Recursively redact every string in a JSON-ready structure."""
    if isinstance(value, str):
        return redact_text(h, value, extra_secrets)
    if isinstance(value, dict):
        return {
            redact_text(h, str(k), extra_secrets) if isinstance(k, str) else k: redact_obj(h, v, extra_secrets)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_obj(h, item, extra_secrets) for item in value]
    return value


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file_safe(path: Path | None) -> str | None:
    if path is None or not path.is_file():
        return None
    digest = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError:
        try:
            st = path.stat()
        except OSError:
            return None
        return f"stat:{st.st_size}:{st.st_mtime_ns}"
    return digest.hexdigest()


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


# ---------------------------------------------------------------- seat & pricing helpers

def seat_id(seat: dict) -> str:
    return f"{seat['harness']}/{seat['vendor']}:{seat['model']}:{seat['effort']}"


def seat_chain(root_seat: object) -> list[dict]:
    """Return the linear chain `[primary, fallback_1, ...]` for a roster seat."""
    out: list[dict] = []
    seen_ids: set[int] = set()
    cur = root_seat
    while isinstance(cur, dict) and id(cur) not in seen_ids and len(out) < 16:
        seen_ids.add(id(cur))
        out.append(cur)
        cur = cur.get("fallback")
    return out


def load_price_table(h: ModuleType, root: Path) -> dict:
    """Read-only `prices.yml` metadata and normalized model rates. Never warns or writes."""
    path = root / "prices.yml"
    if not path.is_file():
        return {"as_of": None, "currency": None, "unit": None, "models": {}}
    if h.check_prices(root):
        return {"as_of": None, "currency": None, "unit": None, "models": {}}
    try:
        raw = h.yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, h.yaml.YAMLError):
        return {"as_of": None, "currency": None, "unit": None, "models": {}}
    if not isinstance(raw, dict) or not isinstance(raw.get("models"), dict):
        return {"as_of": None, "currency": None, "unit": None, "models": {}}
    as_of_raw = raw.get("as_of")
    as_of = as_of_raw.isoformat() if isinstance(as_of_raw, dt.date) else str(as_of_raw) if as_of_raw else None
    models: dict[str, dict[str, float]] = {}
    for model, rates in raw["models"].items():
        if not isinstance(model, str) or not isinstance(rates, dict):
            continue
        models[h.model_key(model)] = {
            "input": float(rates["input"]),
            "cached_input": float(rates["cached_input"]),
            "cache_write_input": float(rates.get("cache_write_input", rates["input"])),
            "output": float(rates["output"]),
        }
    return {
        "as_of": as_of,
        "currency": str(raw.get("currency") or "USD"),
        "unit": str(raw.get("unit") or "per_million_tokens"),
        "models": models,
    }


def model_pricing(h: ModuleType, price_table: dict, model: str) -> dict:
    """Dated list rates for `model` from `prices.yml`, or `rates: 'unknown'` when missing (never $0)."""
    entry = price_table["models"].get(h.model_key(model))
    if entry is None:
        return {
            "known": False,
            "currency": price_table.get("currency"),
            "unit": price_table.get("unit"),
            "as_of": price_table.get("as_of"),
            "rates": "unknown",
        }
    return {
        "known": True,
        "currency": price_table["currency"],
        "unit": price_table["unit"],
        "as_of": price_table["as_of"],
        "rates": dict(entry),
    }


def _fmt_usd(val: float) -> str:
    s = f"{float(val):.4f}".rstrip("0").rstrip(".")
    if "." not in s:
        return f"${s}.00"
    whole, frac = s.split(".", 1)
    if len(frac) < 2:
        frac = frac.ljust(2, "0")
    return f"${whole}.{frac}"


def format_pricing(pricing: dict) -> str:
    if not pricing.get("known") or pricing.get("rates") == "unknown":
        return "unknown"
    r = pricing["rates"]
    as_of = f" as_of {pricing['as_of']}" if pricing.get("as_of") else ""
    cur = pricing.get("currency") or "USD"
    return (
        f"{cur}/1M tokens{as_of}: "
        f"input={_fmt_usd(r['input'])}, cached_input={_fmt_usd(r['cached_input'])}, "
        f"cache_write_input={_fmt_usd(r['cache_write_input'])}, output={_fmt_usd(r['output'])}"
    )


# ---------------------------------------------------------------- conductor & git environment inspection

def load_conductor_env_config(
    h: ModuleType,
    conductor_path: Path | None,
    explicit_config: str | None,
    *,
    repo: Path | None = None,
    git_dir: Path | None = None,
    common_git_dir: Path | None = None,
) -> dict:
    """Read-only load of Conductor host config including `transport`, `sandbox`, `clis`, `routes`, and config digests."""
    base = h.policy.load_conductor_host_config(
        conductor_path, explicit_config, repo=repo, git_dir=git_dir, common_git_dir=common_git_dir,
    )
    transport = "acp"
    sandbox: dict = {
        "enabled": True,
        "allow_local_unix_sockets": False,
        "allowed_hosts": [],
        "allow_write": [],
        "deny_read": [],
        "allow_unix_sockets": [],
        "repos": {},
    }
    raw_host_config: dict = {}
    default_cfg_path: Path | None = None
    default_cfg_sha: str | None = None
    if conductor_path is not None:
        cand = conductor_path.parent.parent / "config.json"
        if cand.is_file():
            default_cfg_path = cand.resolve()
            default_cfg_sha = _sha256_file_safe(default_cfg_path)
            with contextlib.suppress(OSError, UnicodeError, ValueError):
                raw_default = json.loads(default_cfg_path.read_text(encoding="utf-8"))
                if isinstance(raw_default, dict):
                    for key in ("clis", "jev", "labels", "steering", "routes"):
                        if isinstance(raw_default.get(key), dict):
                            raw_host_config[key] = copy.deepcopy(raw_default[key])
                    if isinstance(raw_default.get("transport"), str):
                        transport = raw_default["transport"]
                        raw_host_config["transport"] = transport
                    if isinstance(raw_default.get("sandbox"), dict):
                        sandbox.update(copy.deepcopy(raw_default["sandbox"]))

    override_cfg_path: Path | None = None
    override_cfg_sha: str | None = None
    raw_override = explicit_config or os.environ.get("CONDUCTOR_CONFIG")
    if raw_override:
        resolved = h.policy.check_config_path_trusted(
            raw_override, repo=repo, git_dir=git_dir, common_git_dir=common_git_dir,
        )
        assert resolved is not None
        override_cfg_path = resolved
        override_cfg_sha = _sha256_file_safe(resolved)
        raw_ov = json.loads(resolved.read_text(encoding="utf-8"))
        for key in ("clis", "jev", "labels", "steering", "routes"):
            if isinstance(raw_ov.get(key), dict):
                merged_sec = dict(raw_host_config.get(key) or {})
                merged_sec.update(copy.deepcopy(raw_ov[key]))
                raw_host_config[key] = merged_sec
        if isinstance(raw_ov.get("transport"), str):
            transport = raw_ov["transport"]
            raw_host_config["transport"] = transport
        if isinstance(raw_ov.get("sandbox"), dict):
            ov_sb = raw_ov["sandbox"]
            for k, v in ov_sb.items():
                if k == "repos" and isinstance(v, dict):
                    merged_repos = dict(sandbox.get("repos") or {})
                    merged_repos.update(copy.deepcopy(v))
                    sandbox["repos"] = merged_repos
                else:
                    sandbox[k] = copy.deepcopy(v)

    return {
        **base,
        "transport": transport,
        "sandbox": sandbox,
        "raw_host_config": raw_host_config,
        "default_config_path": str(default_cfg_path) if default_cfg_path else None,
        "default_config_sha256": default_cfg_sha,
        "override_config_path": str(override_cfg_path) if override_cfg_path else None,
        "override_config_sha256": override_cfg_sha,
    }


def _repo_sandbox_override(h: ModuleType, conductor_cfg: dict, checkout: Path | None) -> dict:
    """Merge matching `sandbox.repos` entries for `checkout` (and main worktree root) using Conductor's exact matching rule."""
    sb = conductor_cfg.get("sandbox") if isinstance(conductor_cfg.get("sandbox"), dict) else {}
    repos_map = sb.get("repos") if isinstance(sb.get("repos"), dict) else {}
    if checkout is None or not repos_map:
        return {}
    resolved = checkout.resolve(strict=False)
    roots: list[Path] = [resolved]
    _, common_dir = h.policy._git_dirs_for(checkout)
    if common_dir is not None and common_dir.name == ".git":
        main_root = common_dir.parent.resolve(strict=False)
        if main_root not in roots:
            roots.append(main_root)
    matched = [
        entry for key, entry in repos_map.items()
        if isinstance(key, str) and isinstance(entry, dict) and any(
            key == r.name or Path(key).expanduser().resolve(strict=False) == r for r in roots
        )
    ]
    if not matched:
        return {}
    override: dict = {}
    for entry in matched:
        for bkey in ("enabled", "allow_local_unix_sockets"):
            if bkey in entry:
                override[bkey] = bool(entry[bkey])
        for lkey in ("allowed_hosts", "allow_write", "deny_read", "allow_unix_sockets"):
            if isinstance(entry.get(lkey), list):
                override[lkey] = list(dict.fromkeys([*(override.get(lkey) or []), *entry[lkey]]))
    return override


def _effective_sandbox_for_repo(
    h: ModuleType, conductor_cfg: dict, checkout: Path | None, conductor_policy: dict,
) -> dict:
    sb = conductor_cfg.get("sandbox") if isinstance(conductor_cfg.get("sandbox"), dict) else {}
    repo_override = _repo_sandbox_override(h, conductor_cfg, checkout)
    out = {
        "enabled": bool(sb.get("enabled", True)),
        "allow_local_unix_sockets": bool(sb.get("allow_local_unix_sockets", False)),
        "allowed_hosts": list(dict.fromkeys(sb.get("allowed_hosts") or [])),
        "allow_write": list(dict.fromkeys(sb.get("allow_write") or [])),
        "deny_read": list(dict.fromkeys(sb.get("deny_read") or [])),
        "allow_unix_sockets": list(dict.fromkeys(sb.get("allow_unix_sockets") or [])),
    }
    for bkey in ("enabled", "allow_local_unix_sockets"):
        if bkey in repo_override:
            out[bkey] = bool(repo_override[bkey])
    for lkey in ("allowed_hosts", "allow_write", "deny_read", "allow_unix_sockets"):
        if isinstance(repo_override.get(lkey), list):
            out[lkey] = list(dict.fromkeys([*out[lkey], *repo_override[lkey]]))
    pol_sb = conductor_policy.get("sandbox") if isinstance(conductor_policy.get("sandbox"), dict) else {}
    if pol_sb.get("required") is True:
        out["enabled"] = True
    if pol_sb.get("allow_local_unix_sockets") is False:
        out["allow_local_unix_sockets"] = False
    return out


def _binary_identity(name: str | None) -> dict:
    if not name:
        return {"name": None, "path": None, "sha256": None}
    located = shutil.which(name)
    if not located:
        return {"name": name, "path": None, "sha256": None}
    resolved = Path(located).resolve(strict=False)
    return {
        "name": name,
        "path": str(resolved),
        "sha256": _sha256_file_safe(resolved),
    }


def _git_environment_snapshot() -> dict:
    """Read-only snapshot of Git binary identity, version, env vars, and global/system/env config (all hashed)."""
    git_bin = _binary_identity("git")
    git_version = None
    try:
        vproc = subprocess.run(
            ["git", "--version"],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=10,
        )
        if vproc.returncode == 0 and vproc.stdout.strip():
            git_version = vproc.stdout.strip().splitlines()[0]
    except (OSError, subprocess.SubprocessError):
        git_version = None

    git_env = {
        k: v for k, v in os.environ.items()
        if k in RELEVANT_GIT_ENV_EXACT or k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
    }

    # Run outside any repository so only system, global, and GIT_CONFIG_* env settings are captured.
    cfg_list_sha: str | None = None
    try:
        cproc = subprocess.run(
            ["git", "config", "--list"],
            cwd="/", capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=10,
        )
        if cproc.returncode == 0:
            cfg_list_sha = _sha256_bytes(cproc.stdout.encode("utf-8", errors="replace"))
    except (OSError, subprocess.SubprocessError):
        cfg_list_sha = None

    global_cfg_sha: str | None = None
    if os.environ.get("GIT_CONFIG_GLOBAL"):
        gp = Path(os.environ["GIT_CONFIG_GLOBAL"]).expanduser()
        global_cfg_sha = _sha256_file_safe(gp) if gp.is_file() else f"missing:{gp}"

    return {
        "tool": {
            "binary": git_bin,
            "version": git_version,
        },
        "config": {
            "env_sha256": _sha256_bytes(_canonical_json(git_env).encode("utf-8")),
            "list_sha256": cfg_list_sha,
            "global_file_sha256": global_cfg_sha,
        },
    }


def _conductor_tool_snapshot(h: ModuleType, conductor_path: Path | None) -> dict:
    if conductor_path is None or not conductor_path.is_file():
        return {"path": str(conductor_path) if conductor_path else None, "sha256": None, "commit": None}
    resolved = conductor_path.resolve(strict=False)
    return {
        "path": str(resolved),
        "sha256": _sha256_file_safe(resolved),
        "commit": h.compat._git_commit_for_file(resolved),
    }


def _route_fingerprint_summary(vendor: str, conductor_cfg: dict) -> tuple[str, dict]:
    routes = conductor_cfg.get("routes") if isinstance(conductor_cfg.get("routes"), dict) else {}
    entry = routes.get(vendor)
    if not isinstance(entry, dict):
        return "hosted", {"kind": "hosted"}
    kind = "local_only" if entry.get("local_only") else "hosted"
    route_env = entry.get("env") if isinstance(entry.get("env"), dict) else {}
    return kind, {
        "kind": kind,
        "local_only": bool(entry.get("local_only")),
        "cli": entry.get("cli"),
        "endpoint": entry.get("endpoint"),
        "endpoint_env": entry.get("endpoint_env"),
        "models": sorted(entry["models"]) if isinstance(entry.get("models"), list) else None,
        "env_sha256": _sha256_bytes(_canonical_json(route_env).encode("utf-8")),
    }


def compute_environment_fingerprint(
    h: ModuleType,
    *,
    seat: dict,
    cli: str,
    harnesses: dict,
    conductor_cfg: dict,
    conductor_tool: dict,
    git_snap: dict,
    effective_policy: dict,
    checkout: Path | None,
) -> tuple[str, str]:
    """Compute canonical SHA-256 fingerprint for a candidate builder environment.

    Returns `(fingerprint_hex, route_kind)` where `route_kind` is `'hosted'` or `'local_only'`.
    Never stores secret values in plaintext.
    """
    transport = str(conductor_cfg.get("transport") or "acp")
    transport_bin_name = (ACP_BIN if transport == "acp" else HEADLESS_BIN).get(cli)
    base_bin_name = HEADLESS_BIN.get(cli)

    route_kind, route_summary = _route_fingerprint_summary(seat["vendor"], conductor_cfg)
    cond_env = {k: os.environ[k] for k in RELEVANT_CONDUCTOR_ENV if k in os.environ}
    sandbox_summary = _effective_sandbox_for_repo(
        h, conductor_cfg, checkout, effective_policy["conductor_policy"],
    )

    payload = {
        "schema_version": SCHEMA_VERSION,
        "client": {
            "adapter": cli,
            "transport_binary": _binary_identity(transport_bin_name),
            "base_binary": _binary_identity(base_bin_name),
        },
        "seat": {
            "vendor": seat["vendor"],
            "model": seat["model"],
            "effort": seat["effort"],
        },
        "transport": transport,
        "sandbox": sandbox_summary,
        "policy": {
            "hosted_agents": bool(effective_policy["effective"]["hosted_agents"]),
            "jev": bool(effective_policy["effective"]["jev"]),
            "conductor_policy": effective_policy["conductor_policy"],
        },
        "route": route_summary,
        "conductor_config": {
            "clis": conductor_cfg.get("clis") or {},
            "default_config_path": conductor_cfg.get("default_config_path"),
            "default_config_sha256": conductor_cfg.get("default_config_sha256"),
            "override_config_path": conductor_cfg.get("override_config_path"),
            "override_config_sha256": conductor_cfg.get("override_config_sha256"),
            "env_sha256": _sha256_bytes(_canonical_json(cond_env).encode("utf-8")),
        },
        "git_config": git_snap["config"],
        "tools": {
            "conductor": conductor_tool,
            "git": git_snap["tool"],
        },
    }
    return _sha256_bytes(_canonical_json(payload).encode("utf-8")), route_kind


# ---------------------------------------------------------------- private host-local batch cache

def validate_batch_id(h: ModuleType, batch_id: str | None) -> str:
    if batch_id is None:
        return DEFAULT_BATCH_ID
    cleaned = str(batch_id).strip()
    if not cleaned or not BATCH_ID_RE.fullmatch(cleaned):
        raise h.HqError(
            "--batch-id must be 1-64 characters starting with a letter or digit using only letters, digits, '.', '_' or '-'"
        )
    return cleaned


def _forbidden_roots_for_factory(h: ModuleType, root: Path, checkouts: list[Path]) -> set[Path]:
    roots: set[Path] = set()
    for p in [root, *checkouts]:
        if p is None:
            continue
        git_dir, common_dir = h.policy._git_dirs_for(p)
        roots.update(h.policy._forbidden_roots(p, git_dir, common_dir))
    return roots


def batch_cache_path(
    h: ModuleType,
    root: Path,
    batch_id: str,
    *,
    checkouts: list[Path] | None = None,
    create: bool = False,
) -> Path:
    """Private host-local batch-scoped state file guaranteed outside every repo and `.git`."""
    roots = _forbidden_roots_for_factory(h, root, checkouts or [])
    cand = h.state_dir("readiness", "attribution", create=False)
    lexical = Path(os.path.normpath(str(cand)))
    resolved = cand.resolve(strict=False)
    if h.policy._within_any(lexical, roots) or h.policy._within_any(resolved, roots):
        uid = os.getuid() if hasattr(os, "getuid") else 0
        cand = Path(tempfile.gettempdir()) / f"hq-attribution-{uid}"
    if create:
        cand.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(cand, 0o700)
    root_hash = _sha256_bytes(str(root.resolve(strict=False)).encode("utf-8"))[:16]
    batch_hash = _sha256_bytes(batch_id.encode("utf-8"))[:16]
    return cand / f"batch-{root_hash}-{batch_hash}.json"


def load_batch_cache(path: Path) -> dict[str, dict]:
    """Read existing batch cache entries (read-only). Missing or unreadable returns empty dict."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        return {}
    entries = data.get("entries")
    if not isinstance(entries, dict):
        return {}
    return {
        fp: item for fp, item in entries.items()
        if isinstance(fp, str) and isinstance(item, dict) and item.get("status") in ("pass", "fail")
    }


def save_batch_cache(
    h: ModuleType,
    path: Path,
    *,
    batch_id: str,
    factory_name: str,
    entries: dict[str, dict],
    extra_secrets: tuple[str, ...] = (),
) -> None:
    """Persist redacted batch cache atomically with 0600 permissions outside every repo and `.git`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path.parent, 0o700)
    payload = redact_obj(h, {
        "schema_version": SCHEMA_VERSION,
        "batch_id": batch_id,
        "factory": factory_name,
        "entries": entries,
    }, extra_secrets)
    h.policy._write_json_atomic(path, payload)


# ---------------------------------------------------------------- checker & policy eligibility

def _resolve_dispatched_adapter(h: ModuleType, seat: dict, conductor_cfg: dict) -> str:
    """Resolve the CLI adapter Conductor actually dispatches (`clis[vendor]`), failing closed on unknown harnesses."""
    harness = seat.get("harness")
    if harness is not None:
        h.policy.classify_adapter(harness=harness)
    return h.policy.classify_adapter(
        vendor=seat.get("vendor"),
        clis=conductor_cfg.get("clis"),
    )


def _check_seat_policy(
    h: ModuleType,
    seat: dict,
    *,
    effective_hosted: bool,
    conductor_cfg: dict,
) -> tuple[str | None, bool, str | None]:
    """Return `(dispatched_cli, allowed, safe_denial_reason)` for one seat."""
    try:
        cli = _resolve_dispatched_adapter(h, seat, conductor_cfg)
        if not effective_hosted:
            h.policy.verify_local_route(
                cli=cli,
                vendor=seat.get("vendor"),
                model=seat.get("model"),
                conductor_cfg=conductor_cfg,
            )
    except h.policy.PolicyDenied as exc:
        return None, False, exc.reason
    return cli, True, None


def find_independent_checker(
    h: ModuleType,
    roster: dict,
    repo: str,
    builder_vendor: str,
    *,
    effective_hosted: bool,
    conductor_cfg: dict,
) -> tuple[dict | None, str | None]:
    """Find the first eligible checker seat satisfying vendor independence and effective policy.

    Returns `(checker_dict, None)` or `(None, safe_reason)`.
    """
    different = roster.get("different_vendors", True) is not False
    merged = {**(roster.get("seats") or {}), **h.roster_repo(roster, repo).get("seats", {})}
    candidates: list[tuple[str, dict]] = []
    for idx, seat in enumerate(seat_chain(merged.get("check"))):
        candidates.append(("check" if idx == 0 else f"check.fallback.{idx}", seat))
    if isinstance(roster.get("other_vendor"), dict):
        for idx, seat in enumerate(seat_chain(roster["other_vendor"])):
            candidates.append(("other_vendor" if idx == 0 else f"other_vendor.fallback.{idx}", seat))

    if not candidates:
        return None, "no check seat is configured in roster.yml"

    saw_same_vendor = False
    policy_reasons: list[str] = []
    for source, seat in candidates:
        if not all(isinstance(seat.get(k), str) and seat[k].strip() for k in ("harness", "vendor", "model", "effort")):
            continue
        if different and seat["vendor"].casefold() == builder_vendor.casefold():
            saw_same_vendor = True
            continue
        cli, allowed, reason = _check_seat_policy(
            h, seat, effective_hosted=effective_hosted, conductor_cfg=conductor_cfg,
        )
        if not allowed or cli is None:
            if reason and reason not in policy_reasons:
                policy_reasons.append(reason)
            continue
        return {
            "seat_id": seat_id(seat),
            "source": source,
            "harness": seat["harness"],
            "cli": cli,
            "vendor": seat["vendor"],
            "model": seat["model"],
            "effort": seat["effort"],
            "_raw": seat,
        }, None

    if saw_same_vendor and not policy_reasons:
        return (
            None,
            f"no eligible independent checker on a different vendor than '{builder_vendor}' under different_vendors: true",
        )
    if policy_reasons:
        return None, f"no policy-eligible independent checker ({'; '.join(policy_reasons)})"
    return None, f"no eligible independent checker found for builder vendor '{builder_vendor}'"


# ---------------------------------------------------------------- Conductor --attribution probing

def probe_conductor_attribution_support(
    h: ModuleType,
    conductor_path: Path | None,
    extra_secrets: tuple[str, ...] = (),
) -> dict:
    """Read-only `--help` check verifying Conductor advertises `--attribution` (and `--policy`)."""
    if conductor_path is None or not conductor_path.is_file():
        return {
            "conductor_available": False,
            "supports_attribution": False,
            "supports_policy": None,
            "error": "conductor.py is not installed",
        }
    with tempfile.TemporaryDirectory(prefix="hq-attr-help-") as tmp:
        env = h.compat._probe_env(Path(tmp))
        try:
            proc = subprocess.run(
                [sys.executable, str(conductor_path), "--help"],
                capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return {
                "conductor_available": False,
                "supports_attribution": False,
                "supports_policy": None,
                "error": redact_text(h, f"conductor --help probe failed: {exc}", extra_secrets),
            }
    help_text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if proc.returncode != 0:
        lines = [ln.strip() for ln in help_text.splitlines() if ln.strip()]
        detail = lines[-1] if lines else f"exit {proc.returncode}"
        return {
            "conductor_available": False,
            "supports_attribution": False,
            "supports_policy": None,
            "error": redact_text(h, f"conductor --help exited {proc.returncode}: {detail}", extra_secrets),
        }
    supports_attr = bool(re.search(r"(?<![\w-])--attribution(?![\w-])", help_text))
    supports_policy = bool(re.search(r"(?<![\w-])--policy(?![\w-])", help_text))
    supports_jflow = bool(re.search(r"(?<![\w-])--jflow(?![\w-])", help_text))
    return {
        "conductor_available": True,
        "supports_attribution": supports_attr,
        "supports_policy": supports_policy,
        "supports_jflow": supports_jflow,
        "error": None if supports_attr else "installed conductor does not advertise --attribution",
    }


def _safe_probe_tmp_parent(h: ModuleType, forbidden: set[Path]) -> str | None:
    """Choose a temp parent guaranteed outside every repo and `.git`."""
    default_tmp = Path(tempfile.gettempdir())
    lexical = Path(os.path.normpath(str(default_tmp)))
    resolved = default_tmp.resolve(strict=False)
    if not (h.policy._within_any(lexical, forbidden) or h.policy._within_any(resolved, forbidden)):
        return None
    for fallback in (Path("/tmp"), Path("/var/tmp")):
        if fallback.is_dir():
            f_res = fallback.resolve(strict=False)
            if not h.policy._within_any(f_res, forbidden):
                return str(fallback)
    return None


def _init_disposable_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    clean_env = {
        k: v for k, v in os.environ.items()
        if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")
    }
    clean_env.update({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_AUTHOR_NAME": "hq-attribution-probe",
        "GIT_AUTHOR_EMAIL": "hq-attribution-probe@example.invalid",
        "GIT_COMMITTER_NAME": "hq-attribution-probe",
        "GIT_COMMITTER_EMAIL": "hq-attribution-probe@example.invalid",
    })
    init_res = subprocess.run(
        ["git", "-C", str(repo_dir), "init", "-q", "-b", "main"],
        capture_output=True, text=True, env=clean_env, stdin=subprocess.DEVNULL, timeout=20,
    )
    if init_res.returncode != 0:
        subprocess.run(
            ["git", "-C", str(repo_dir), "init", "-q"],
            check=True, capture_output=True, text=True, env=clean_env, stdin=subprocess.DEVNULL, timeout=20,
        )
    for k, v in (("user.name", "hq-attribution-probe"), ("user.email", "hq-attribution-probe@example.invalid"), ("commit.gpgsign", "false")):
        subprocess.run(
            ["git", "-C", str(repo_dir), "config", k, v],
            check=True, capture_output=True, text=True, env=clean_env, stdin=subprocess.DEVNULL, timeout=20,
        )
    (repo_dir / "README.md").write_text("attribution probe\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(repo_dir), "add", "README.md"],
        check=True, capture_output=True, text=True, env=clean_env, stdin=subprocess.DEVNULL, timeout=20,
    )
    subprocess.run(
        ["git", "-C", str(repo_dir), "commit", "-q", "-m", "init"],
        check=True, capture_output=True, text=True, env=clean_env, stdin=subprocess.DEVNULL, timeout=20,
    )


def _parse_attribution_output(
    h: ModuleType,
    stdout: str,
    stderr: str,
    returncode: int,
    extra_secrets: tuple[str, ...] = (),
) -> tuple[str, str | None]:
    """Parse Conductor `--attribution` stdout/stderr into `('pass'|'fail', safe_reason)`."""
    matched_pass = False
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        m = PROBE_LINE_RE.match(line)
        if not m:
            continue
        verdict = m.group(1)
        detail = (m.group(5) or "").strip()
        if verdict == "FAIL":
            reason = detail or f"attribution probe failed (exit {returncode})"
            return "fail", redact_text(h, reason, extra_secrets)
        if verdict == "PASS":
            matched_pass = True
    if returncode == 0 and matched_pass:
        return "pass", None
    if returncode == 0 and not stdout.strip() and not stderr.strip():
        return "pass", None
    for stream in (stderr, stdout):
        for raw_line in stream.splitlines():
            line = raw_line.strip()
            if line:
                return "fail", redact_text(h, line, extra_secrets)
    return "fail", f"attribution probe exited {returncode}"


def _build_probe_conductor_config(
    h: ModuleType,
    *,
    conductor_cfg: dict,
    vendor: str,
    cli: str,
    checkout: Path | None,
    probe_repo: Path,
) -> dict:
    """Build a probe-scoped Conductor config preserving target repo sandbox overrides and vendor route binding."""
    raw_host = conductor_cfg.get("raw_host_config")
    probe_cfg: dict = {"schema_version": 1}
    if isinstance(raw_host, dict):
        for key in ("transport", "clis", "jev", "labels", "steering", "routes"):
            if key in raw_host and raw_host[key] is not None:
                probe_cfg[key] = copy.deepcopy(raw_host[key])

    sb = conductor_cfg.get("sandbox") if isinstance(conductor_cfg.get("sandbox"), dict) else {}
    sb_out = {k: copy.deepcopy(v) for k, v in sb.items() if k != "repos"}
    repo_override = _repo_sandbox_override(h, conductor_cfg, checkout)
    sb_out["repos"] = {probe_repo.name: copy.deepcopy(repo_override)} if repo_override else {}
    probe_cfg["sandbox"] = sb_out

    # Conductor.measure sets seat['vendor'] = cli; alias routes[vendor] -> routes[cli] so local-only route
    # verification and route env bindings stay bound to the configured vendor during measurement.
    routes = copy.deepcopy(probe_cfg.get("routes") if isinstance(probe_cfg.get("routes"), dict) else (conductor_cfg.get("routes") or {}))
    clis = copy.deepcopy(probe_cfg.get("clis") if isinstance(probe_cfg.get("clis"), dict) else (conductor_cfg.get("clis") or {}))
    if vendor and cli and vendor != cli and isinstance(routes.get(vendor), dict):
        routes[cli] = copy.deepcopy(routes[vendor])
        clis[cli] = cli
        probe_cfg["routes"] = routes
        probe_cfg["clis"] = clis
    return probe_cfg


def run_conductor_attribution_probe(
    h: ModuleType,
    *,
    conductor_path: Path,
    cli: str,
    vendor: str,
    model: str,
    effort: str,
    conductor_cfg: dict,
    checkout: Path | None,
    jflow_path: Path | None,
    conductor_policy: dict | None,
    supports_policy: bool,
    forbidden_roots: set[Path],
    extra_secrets: tuple[str, ...] = (),
) -> tuple[str, str | None]:
    """Run Conductor's `--attribution` probe in a disposable Git repo outside every repo and `.git`, then remove it."""
    tmp_parent = _safe_probe_tmp_parent(h, forbidden_roots)
    with tempfile.TemporaryDirectory(prefix="hq-attr-probe-", dir=tmp_parent) as tmp_str:
        tmp_dir = Path(tmp_str)
        probe_repo = tmp_dir / "repo"
        try:
            _init_disposable_git_repo(probe_repo)
        except (OSError, subprocess.SubprocessError) as exc:
            return "fail", redact_text(h, f"failed to initialize disposable probe repo: {exc}", extra_secrets)

        probe_cfg_path = tmp_dir / "conductor-config.json"
        probe_cfg = _build_probe_conductor_config(
            h,
            conductor_cfg=conductor_cfg,
            vendor=vendor,
            cli=cli,
            checkout=checkout,
            probe_repo=probe_repo,
        )
        h.policy._write_json_atomic(probe_cfg_path, probe_cfg)

        cmd = [
            sys.executable,
            str(conductor_path),
            "--repo", str(probe_repo),
            "--config", str(probe_cfg_path),
        ]
        if jflow_path is not None:
            cmd += ["--jflow", str(jflow_path)]
        if supports_policy and conductor_policy is not None:
            pol_file = tmp_dir / "policy.json"
            h.policy._write_json_atomic(pol_file, conductor_policy)
            cmd += ["--policy", str(pol_file)]
        cmd += ["--attribution", f"{cli}:{model}:{effort}"]

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(probe_repo),
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=PROBE_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return "fail", redact_text(h, f"conductor --attribution failed to run: {exc}", extra_secrets)
        return _parse_attribution_output(h, proc.stdout or "", proc.stderr or "", proc.returncode, extra_secrets)


# ---------------------------------------------------------------- readiness workflow

def _item_display(repo: str, issue: int | None) -> str:
    return f"{repo}#{issue}" if issue is not None else repo


def _utc_now_z() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def evaluate_builder_attribution(
    h: ModuleType,
    root: Path,
    *,
    items: list[dict],
    hq_info: dict | None,
    explicit_hq: str | None = None,
    explicit_conductor: str | None = None,
    explicit_config: str | None = None,
    explicit_jflow: str | None = None,
    batch_id: str | None = None,
    authorize: bool = False,
    preview_only: bool = False,
    checkouts_by_repo: dict[str, Path | None] | None = None,
) -> tuple[dict, list[dict], bool]:
    """Evaluate builder attribution preview or authorized measurement.

    Returns `(attribution_section, checks_to_append, authorization_blocked)`:
    - When `authorize=False` (preview or unconfirmed measurement): strictly read-only, zero disk writes,
      zero Conductor launches, zero model calls.
    - When `authorize=True`: verifies Conductor `--attribution` (and `--policy` when restricted) via `--help`,
      enforces policy first, probes each distinct uncached eligible environment once in a disposable Git repo,
      stores redacted results in the private host-local batch cache, and proposes only eligible named fallbacks
      that preserve an independent checker.
    """
    bid = validate_batch_id(h, batch_id)
    root_res = root.resolve()
    cfg = h.load_instance(root_res)
    factory_name = str(cfg.get("name") or root_res.name)
    checkouts_map = dict(checkouts_by_repo or {})
    checkouts_list = [p for p in checkouts_map.values() if p is not None]
    forbidden_roots = _forbidden_roots_for_factory(h, root_res, checkouts_list)

    # Load roster & harnesses read-only; fail closed with zero probe calls if invalid.
    roster: dict | None = None
    roster_err: str | None = None
    try:
        roster = h.load_valid_roster(root_res)
    except h.HqError as exc:
        roster_err = str(exc)
    if roster is None and roster_err is None:
        roster_err = "roster.yml is missing"

    harnesses, _ = h.load_harnesses(root_res)
    price_table = load_price_table(h, root_res)

    # Resolve Conductor path (read-only file check, never runs Conductor in preview).
    conductor_path: Path | None = None
    conductor_resolve_err: str | None = None
    try:
        conductor_path = h.compat.resolve_conductor(h, explicit_conductor)
    except h.HqError as exc:
        conductor_resolve_err = str(exc)

    jflow_path: Path | None = None
    with contextlib.suppress(h.HqError):
        jflow_path = h.compat.resolve_jflow(h, explicit_jflow, conductor_path)

    conductor_cfg: dict | None = None
    config_err: str | None = None
    try:
        conductor_cfg = load_conductor_env_config(
            h, conductor_path, explicit_config,
            repo=root_res,
            git_dir=h.policy._git_dirs_for(root_res)[0],
            common_git_dir=h.policy._git_dirs_for(root_res)[1],
        )
        raw_ov = explicit_config or os.environ.get("CONDUCTOR_CONFIG")
        if raw_ov:
            ov_raw = Path(os.path.join(os.getcwd(), os.path.expanduser(raw_ov)))
            if (h.policy._within_any(Path(os.path.normpath(str(ov_raw))), forbidden_roots)
                    or h.policy._within_any(ov_raw.resolve(strict=False), forbidden_roots)):
                raise h.policy.PolicyDenied("policy", "config override path is inside repository or git directory")
    except h.policy.PolicyDenied as exc:
        config_err = exc.reason

    extra_secrets = collect_config_secrets(conductor_cfg)

    cache_file = batch_cache_path(h, root_res, bid, checkouts=checkouts_list, create=False)
    cache_entries = load_batch_cache(cache_file)

    if roster_err or config_err or not items:
        err_msg = redact_text(h, roster_err or config_err or "no target repos or items selected for attribution check", extra_secrets)
        section = redact_obj(h, {
            "schema_version": SCHEMA_VERSION,
            "mode": "preview" if not authorize else "measured",
            "authorized": bool(authorize),
            "authorization_required": not authorize and not preview_only,
            "batch_id": bid,
            "cache_path": str(cache_file) if cache_file.is_file() else None,
            "tool_support": {
                "conductor_available": conductor_path is not None,
                "supports_attribution": None,
                "supports_policy": None,
                "error": redact_text(h, conductor_resolve_err, extra_secrets) if conductor_resolve_err else None,
            },
            "preview": {
                "distinct_uncached_environments": 0,
                "cached_zero_call_hits": 0,
                "min_real_calls": 0,
                "worst_case_real_calls": 0,
                "prices_as_of": price_table.get("as_of"),
                "environments": [],
            },
            "probes_executed": 0,
            "cache_hits_reused": 0,
            "items": [],
        }, extra_secrets)
        chk = h.readiness._make_check(
            h, "builder_attribution", "factory", "fail", err_msg,
            owner="operator",
            remedy="Fix roster.yml, Conductor config, or target selection before running builder attribution readiness.",
        )
        return section, [chk], False

    assert roster is not None and conductor_cfg is not None
    conductor_tool = _conductor_tool_snapshot(h, conductor_path)
    git_snap = _git_environment_snapshot()

    # Build per-item candidate chains with effective policy, checker eligibility, pricing, and fingerprints.
    eff_policy_by_repo: dict[str, dict] = {}
    env_index: dict[str, dict] = {}
    item_plans: list[dict] = []

    for entry in items:
        repo = entry["repo"]
        issue_num = entry.get("issue")
        label = entry.get("item") or _item_display(repo, issue_num)
        if repo not in eff_policy_by_repo:
            eff_policy_by_repo[repo] = h.policy.compute_effective_rules(
                h, root_res, repo=repo, explicit_hq=explicit_hq, hq=hq_info,
                need_hq_checkout=False, strict_config=False,
            )
        eff_pol = eff_policy_by_repo[repo]
        eff_hosted = bool(eff_pol["effective"]["hosted_agents"])
        checkout = checkouts_map.get(repo)

        merged_seats = {**(roster.get("seats") or {}), **h.roster_repo(roster, repo).get("seats", {})}
        b_chain = seat_chain(merged_seats.get("build"))
        cand_plans: list[dict] = []
        for idx, seat in enumerate(b_chain):
            pos = "primary" if idx == 0 else "fallback"
            h_def = harnesses.get(seat["harness"]) or {}
            pays_from = str(h_def.get("pays_from") or "unknown")
            pricing = model_pricing(h, price_table, seat["model"])
            cli, pol_ok, pol_reason = _check_seat_policy(
                h, seat, effective_hosted=eff_hosted, conductor_cfg=conductor_cfg,
            )
            checker_info = None
            checker_reason = None
            if pol_ok:
                checker_info, checker_reason = find_independent_checker(
                    h, roster, repo, seat["vendor"],
                    effective_hosted=eff_hosted, conductor_cfg=conductor_cfg,
                )

            fp = None
            route_kind = _route_fingerprint_summary(seat["vendor"], conductor_cfg)[0]
            if cli is not None:
                fp, route_kind = compute_environment_fingerprint(
                    h,
                    seat=seat,
                    cli=cli,
                    harnesses=harnesses,
                    conductor_cfg=conductor_cfg,
                    conductor_tool=conductor_tool,
                    git_snap=git_snap,
                    effective_policy=eff_pol,
                    checkout=checkout,
                )

            # A candidate is eligible to probe only if policy allows it AND it has an eligible independent checker.
            eligible = bool(pol_ok and cli is not None and checker_info is not None and fp is not None)
            cached_entry = cache_entries.get(fp) if fp else None
            cand_plan = {
                "position": pos,
                "fallback_index": idx,
                "seat_id": seat_id(seat),
                "harness": seat["harness"],
                "cli": cli,
                "vendor": seat["vendor"],
                "model": seat["model"],
                "effort": seat["effort"],
                "pays_from": pays_from,
                "route": route_kind,
                "pricing": pricing,
                "fingerprint": fp,
                "policy_allowed": pol_ok,
                "policy_reason": redact_text(h, pol_reason, extra_secrets) if pol_reason else None,
                "independent_checker": (
                    {k: v for k, v in checker_info.items() if k != "_raw"} if checker_info else None
                ),
                "checker_reason": redact_text(h, checker_reason, extra_secrets) if checker_reason else None,
                "eligible": eligible,
                "cached": cached_entry is not None,
                "cached_status": cached_entry["status"] if cached_entry else None,
                "cached_reason": cached_entry.get("reason") if cached_entry else None,
                "effective_policy": eff_pol,
            }
            cand_plans.append(cand_plan)

            if eligible and fp is not None:
                if fp not in env_index:
                    env_index[fp] = {
                        "fingerprint": fp,
                        "seat_id": cand_plan["seat_id"],
                        "harness": seat["harness"],
                        "cli": cli,
                        "vendor": seat["vendor"],
                        "model": seat["model"],
                        "effort": seat["effort"],
                        "positions": [pos],
                        "pays_from": pays_from,
                        "route": route_kind,
                        "pricing": pricing,
                        "cached": cached_entry is not None,
                        "cached_status": cached_entry["status"] if cached_entry else None,
                        "real_calls": 0 if cached_entry is not None else 1,
                        "items": [label],
                    }
                else:
                    if pos not in env_index[fp]["positions"]:
                        env_index[fp]["positions"].append(pos)
                    if label not in env_index[fp]["items"]:
                        env_index[fp]["items"].append(label)

        item_plans.append({
            "item": label,
            "repo": repo,
            "issue": issue_num,
            "effective_policy": eff_pol,
            "candidates": cand_plans,
        })

    # Compute exact min and worst-case real call counts across primary seats and named fallbacks.
    min_uncached_fps: set[str] = set()
    worst_uncached_fps: set[str] = set()
    cached_hit_fps: set[str] = set()
    for plan in item_plans:
        elig_cands = [c for c in plan["candidates"] if c["eligible"] and c["fingerprint"]]
        found_min = False
        for c in elig_cands:
            fp = c["fingerprint"]
            if c["cached"]:
                cached_hit_fps.add(fp)
                if c["cached_status"] == "pass":
                    found_min = True
                    break
                continue
            if not found_min:
                min_uncached_fps.add(fp)
                found_min = True
            worst_uncached_fps.add(fp)

    environments_list = list(env_index.values())
    distinct_uncached_count = sum(1 for e in environments_list if not e["cached"])
    cached_hits_count = len(cached_hit_fps)
    preview_block = {
        "distinct_uncached_environments": distinct_uncached_count,
        "cached_zero_call_hits": cached_hits_count,
        "min_real_calls": len(min_uncached_fps),
        "worst_case_real_calls": len(worst_uncached_fps),
        "prices_as_of": price_table.get("as_of"),
        "environments": environments_list,
    }

    # Unconfirmed / preview mode: NEVER launch Conductor, NEVER write to disk!
    if not authorize:
        preview_items = []
        for plan in item_plans:
            primary = plan["candidates"][0] if plan["candidates"] else None
            preview_items.append({
                "item": plan["item"],
                "repo": plan["repo"],
                "issue": plan["issue"],
                "status": "preview",
                "primary_builder": _public_seat_summary(primary) if primary else None,
                "proposed_builder": None,
                "independent_checker": primary["independent_checker"] if primary else None,
                "approval_required": False,
                "approved_dispatch_args": None,
                "hold_reason": None,
                "remedy": (
                    "Review cost preview and rerun with --measure-attribution --authorize-attribution to probe."
                    if worst_uncached_fps else None
                ),
                "candidates": [_public_candidate_row(c, "not_run", None) for c in plan["candidates"]],
            })
        section = redact_obj(h, {
            "schema_version": SCHEMA_VERSION,
            "mode": "preview",
            "authorized": False,
            "authorization_required": not preview_only,
            "batch_id": bid,
            "cache_path": str(cache_file) if cache_file.is_file() else None,
            "tool_support": {
                "conductor_available": conductor_path is not None,
                "supports_attribution": None,
                "supports_policy": None,
                "error": redact_text(h, conductor_resolve_err, extra_secrets) if conductor_resolve_err else None,
            },
            "preview": preview_block,
            "probes_executed": 0,
            "cache_hits_reused": 0,
            "items": preview_items,
        }, extra_secrets)
        checks: list[dict] = []
        if not preview_only:
            checks.append(h.readiness._make_check(
                h, "builder_attribution", "factory", "fail",
                f"explicit authorization required before running up to {preview_block['worst_case_real_calls']} "
                f"real model attribution probe(s) ({preview_block['min_real_calls']} minimum, "
                f"{preview_block['cached_zero_call_hits']} cached zero-call hit(s))",
                owner="human",
                remedy="Review the attribution cost preview and rerun with `--measure-attribution --authorize-attribution`.",
            ))
        return section, checks, (not preview_only)

    # Authorized measurement: verify Conductor tool support BEFORE running any probe.
    tool_support = probe_conductor_attribution_support(h, conductor_path, extra_secrets)
    if not tool_support["conductor_available"] or not tool_support["supports_attribution"]:
        err_msg = tool_support.get("error") or "installed conductor does not advertise --attribution"
        failed_items = []
        for plan in item_plans:
            primary = plan["candidates"][0] if plan["candidates"] else None
            failed_items.append({
                "item": plan["item"],
                "repo": plan["repo"],
                "issue": plan["issue"],
                "status": "hold",
                "primary_builder": _public_seat_summary(primary) if primary else None,
                "proposed_builder": None,
                "independent_checker": None,
                "approval_required": False,
                "approved_dispatch_args": None,
                "hold_reason": err_msg,
                "remedy": "Upgrade Conductor to a release supporting `--attribution`, then rerun authorized attribution measurement.",
                "candidates": [_public_candidate_row(c, "not_run", err_msg) for c in plan["candidates"]],
            })
        section = redact_obj(h, {
            "schema_version": SCHEMA_VERSION,
            "mode": "measured",
            "authorized": True,
            "authorization_required": False,
            "batch_id": bid,
            "cache_path": str(cache_file) if cache_file.is_file() else None,
            "tool_support": tool_support,
            "preview": preview_block,
            "probes_executed": 0,
            "cache_hits_reused": 0,
            "items": failed_items,
        }, extra_secrets)
        chk = h.readiness._make_check(
            h, "builder_attribution", "factory", "fail", err_msg,
            owner="operator",
            remedy="Install or upgrade Conductor so `--attribution` is supported before running builder attribution probes.",
        )
        return section, [chk], False

    assert conductor_path is not None
    # Execute probes only for uncached eligible environments, stopping per item once a candidate passes.
    probes_executed = 0
    cache_hits_reused = 0
    cache_dirty = False
    measured_items: list[dict] = []
    checks_out: list[dict] = []
    supports_policy = bool(tool_support.get("supports_policy"))
    supports_jflow = bool(tool_support.get("supports_jflow"))

    for plan in item_plans:
        item_label = plan["item"]
        eff_pol = plan["effective_policy"]
        primary = plan["candidates"][0] if plan["candidates"] else None
        cand_rows: list[dict] = []
        chosen: dict | None = None
        policy_restricted_blocked = bool(eff_pol["restricted"] and not supports_policy)

        for c in plan["candidates"]:
            if chosen is not None:
                cand_rows.append(_public_candidate_row(c, "not_run", None))
                continue
            if not c["policy_allowed"]:
                cand_rows.append(_public_candidate_row(c, "denied", c["policy_reason"]))
                continue
            if policy_restricted_blocked:
                reason = "installed conductor does not advertise --policy to enforce active data-rule restrictions"
                cand_rows.append(_public_candidate_row(c, "denied", reason))
                continue
            if c["independent_checker"] is None:
                cand_rows.append(_public_candidate_row(c, "ineligible", c["checker_reason"]))
                continue

            fp = c["fingerprint"]
            assert fp is not None and c["cli"] is not None
            if fp in cache_entries:
                cached = cache_entries[fp]
                cache_hits_reused += 1
                st = cached["status"]
                reason = cached.get("reason")
                row = _public_candidate_row(c, st, reason, cached_override=True)
            else:
                st, reason = run_conductor_attribution_probe(
                    h,
                    conductor_path=conductor_path,
                    cli=c["cli"],
                    vendor=c["vendor"],
                    model=c["model"],
                    effort=c["effort"],
                    conductor_cfg=conductor_cfg,
                    checkout=checkouts_map.get(plan["repo"]),
                    jflow_path=jflow_path if (explicit_jflow or supports_jflow) else None,
                    conductor_policy=eff_pol["conductor_policy"],
                    supports_policy=supports_policy,
                    forbidden_roots=forbidden_roots,
                    extra_secrets=extra_secrets,
                )
                probes_executed += 1
                cache_entries[fp] = {
                    "fingerprint": fp,
                    "status": st,
                    "reason": reason,
                    "checked_at": _utc_now_z(),
                    "seat": {
                        "harness": c["harness"],
                        "cli": c["cli"],
                        "vendor": c["vendor"],
                        "model": c["model"],
                        "effort": c["effort"],
                    },
                    "summary": {
                        "transport": str(conductor_cfg.get("transport") or "acp"),
                        "route": c["route"],
                        "hosted_agents": bool(eff_pol["effective"]["hosted_agents"]),
                    },
                }
                cache_dirty = True
                row = _public_candidate_row(c, st, reason, cached_override=False)

            cand_rows.append(row)
            if st == "pass":
                chosen = c

        scope = f"item:{item_label}"
        if chosen is not None and chosen["fallback_index"] == 0:
            measured_items.append({
                "item": item_label,
                "repo": plan["repo"],
                "issue": plan["issue"],
                "status": "ready",
                "primary_builder": _public_seat_summary(primary),
                "proposed_builder": _public_proposed_summary(chosen),
                "independent_checker": chosen["independent_checker"],
                "approval_required": False,
                "approved_dispatch_args": None,
                "hold_reason": None,
                "remedy": None,
                "candidates": cand_rows,
            })
            checks_out.append(h.readiness._make_check(
                h, "builder_attribution", scope, "pass",
                f"primary builder {chosen['seat_id']} passed attribution with independent checker {chosen['independent_checker']['seat_id']}",
            ))
        elif chosen is not None:
            primary_fail = cand_rows[0]["reason"] if cand_rows else "primary builder unavailable"
            dispatch_args = ["--builder-fallback", chosen["seat_id"], "--approve-builder-fallback"]
            rem = (
                f"Owner approval required before dispatch: approve named fallback {chosen['seat_id']} "
                f"(checker: {chosen['independent_checker']['seat_id']}) by dispatching with "
                f"`hq conduct {item_label} {' '.join(dispatch_args)}`, or fix primary builder "
                f"{primary['seat_id'] if primary else 'build'}."
            )
            measured_items.append({
                "item": item_label,
                "repo": plan["repo"],
                "issue": plan["issue"],
                "status": "approval_required",
                "primary_builder": _public_seat_summary(primary),
                "proposed_builder": _public_proposed_summary(chosen),
                "independent_checker": chosen["independent_checker"],
                "approval_required": True,
                "approved_dispatch_args": dispatch_args,
                "hold_reason": None,
                "remedy": rem,
                "candidates": cand_rows,
            })
            checks_out.append(h.readiness._make_check(
                h, "builder_attribution", scope, "fail",
                f"primary builder {primary['seat_id']} failed ({primary_fail}); "
                f"proposed named fallback {chosen['seat_id']} passed with independent checker "
                f"{chosen['independent_checker']['seat_id']} (owner approval required before dispatch)",
                owner="human",
                remedy=rem,
            ))
        else:
            hold_reason, remedy, owner = _hold_diagnosis(plan["candidates"], cand_rows, policy_restricted_blocked)
            measured_items.append({
                "item": item_label,
                "repo": plan["repo"],
                "issue": plan["issue"],
                "status": "hold",
                "primary_builder": _public_seat_summary(primary) if primary else None,
                "proposed_builder": None,
                "independent_checker": None,
                "approval_required": False,
                "approved_dispatch_args": None,
                "hold_reason": hold_reason,
                "remedy": remedy,
                "candidates": cand_rows,
            })
            checks_out.append(h.readiness._make_check(
                h, "builder_attribution", scope, "fail",
                f"held: {hold_reason}",
                owner=owner,
                remedy=remedy,
            ))

    if cache_dirty:
        save_path = batch_cache_path(h, root_res, bid, checkouts=checkouts_list, create=True)
        save_batch_cache(
            h, save_path, batch_id=bid, factory_name=factory_name,
            entries=cache_entries, extra_secrets=extra_secrets,
        )
        cache_file = save_path

    section = redact_obj(h, {
        "schema_version": SCHEMA_VERSION,
        "mode": "measured",
        "authorized": True,
        "authorization_required": False,
        "batch_id": bid,
        "cache_path": str(cache_file) if cache_file.is_file() else None,
        "tool_support": tool_support,
        "preview": preview_block,
        "probes_executed": probes_executed,
        "cache_hits_reused": cache_hits_reused,
        "items": measured_items,
    }, extra_secrets)
    return section, checks_out, False


def _public_seat_summary(c: dict | None) -> dict | None:
    if c is None:
        return None
    return {
        "seat_id": c["seat_id"],
        "harness": c["harness"],
        "cli": c["cli"],
        "vendor": c["vendor"],
        "model": c["model"],
        "effort": c["effort"],
        "pays_from": c["pays_from"],
        "route": c["route"],
        "pricing": c["pricing"],
        "fingerprint": c["fingerprint"],
    }


def _public_proposed_summary(c: dict) -> dict:
    return {
        "seat_id": c["seat_id"],
        "position": c["position"],
        "fallback_index": c["fallback_index"],
        "harness": c["harness"],
        "cli": c["cli"],
        "vendor": c["vendor"],
        "model": c["model"],
        "effort": c["effort"],
        "pays_from": c["pays_from"],
        "route": c["route"],
        "fingerprint": c["fingerprint"],
    }


def _public_candidate_row(
    c: dict,
    status: str,
    reason: str | None,
    *,
    cached_override: bool | None = None,
) -> dict:
    return {
        "position": c["position"],
        "fallback_index": c["fallback_index"],
        "seat_id": c["seat_id"],
        "harness": c["harness"],
        "cli": c["cli"],
        "vendor": c["vendor"],
        "model": c["model"],
        "effort": c["effort"],
        "fingerprint": c["fingerprint"],
        "policy_allowed": c["policy_allowed"],
        "policy_reason": c["policy_reason"],
        "independent_checker": c["independent_checker"],
        "checker_reason": c["checker_reason"],
        "attribution_status": status,
        "cached": c["cached"] if cached_override is None else cached_override,
        "reason": reason,
    }


def _hold_diagnosis(candidates: list[dict], rows: list[dict], policy_restricted_blocked: bool) -> tuple[str, str, str]:
    if not candidates:
        return (
            "no build seat configured in roster.yml",
            "Configure seats.build in roster.yml before dispatching.",
            "operator",
        )
    if policy_restricted_blocked:
        return (
            "installed conductor does not advertise --policy to enforce active data-rule restrictions",
            "Upgrade Conductor to a release supporting `--policy` before running under restricted data rules.",
            "operator",
        )
    if all(r["attribution_status"] == "denied" for r in rows):
        reasons = "; ".join(dict.fromkeys(r["reason"] for r in rows if r.get("reason")))
        return (
            f"effective policy denied all configured builders ({reasons or 'policy denied'})",
            "Configure a policy-compliant local-only builder route or adjust effective data rules with owner approval.",
            "human",
        )
    ineligible = [r for r in rows if r["attribution_status"] == "ineligible"]
    failed = [r for r in rows if r["attribution_status"] == "fail"]
    parts: list[str] = []
    if failed:
        parts.append(
            "failed attribution: "
            + "; ".join(f"{r['seat_id']} ({r['reason'] or 'failed'})" for r in failed)
        )
    if ineligible:
        parts.append(
            "no independent checker: "
            + "; ".join(f"{r['seat_id']} ({r['reason'] or 'ineligible'})" for r in ineligible)
        )
    reason = "; ".join(parts) or "no eligible passing builder and independent checker available"
    remedy = (
        "Hold dispatch: fix the builder sandbox/hook configuration or configure an eligible named build fallback "
        "and an independent checker on a different vendor in roster.yml."
    )
    return reason, remedy, "human"


# ---------------------------------------------------------------- formatting

def format_attribution_section(h: ModuleType, attr: dict) -> list[str]:
    lines: list[str] = [""]
    preview = attr.get("preview") or {}
    mode = attr.get("mode")
    bid = attr.get("batch_id") or DEFAULT_BATCH_ID
    if mode == "preview":
        lines.append(
            f"Builder attribution preview (read-only, batch {bid}): "
            f"{preview.get('distinct_uncached_environments', 0)} distinct uncached environment(s), "
            f"{preview.get('cached_zero_call_hits', 0)} cached zero-call hit(s), "
            f"real calls: min {preview.get('min_real_calls', 0)}, worst-case {preview.get('worst_case_real_calls', 0)}"
        )
    else:
        lines.append(
            f"Builder attribution measurement (batch {bid}): "
            f"{attr.get('probes_executed', 0)} probe(s) executed, "
            f"{attr.get('cache_hits_reused', 0)} cached hit(s) reused "
            f"(preview min {preview.get('min_real_calls', 0)}, worst-case {preview.get('worst_case_real_calls', 0)})"
        )
    for env in preview.get("environments") or []:
        cache_note = f"cached {env['cached_status']}, 0 calls" if env.get("cached") else "uncached, 1 call"
        pos_str = "/".join(env.get("positions") or [])
        lines.append(
            f"  - {env['seat_id']} ({pos_str}, route={env['route']}, pays_from={env['pays_from']}, {cache_note})"
        )
        lines.append(f"    rates: {format_pricing(env.get('pricing') or {})}")
    if attr.get("authorization_required"):
        lines.append(
            "  Authorization required: rerun with `--measure-attribution --authorize-attribution` to start real probes."
        )
    if mode == "measured" and attr.get("items"):
        lines.append("Item builder readiness:")
        for item in attr["items"]:
            prim = (item.get("primary_builder") or {}).get("seat_id") or "none"
            prop = (item.get("proposed_builder") or {}).get("seat_id") or "none"
            chk = (item.get("independent_checker") or {}).get("seat_id") or "none"
            app = "yes" if item.get("approval_required") else "no"
            lines.append(
                f"  - {item['item']} [{item['status']}]: primary={prim}, proposed={prop}, "
                f"checker={chk}, approval_required={app}"
            )
            lines.extend(
                f"    {cand['position']} {cand['seat_id']}: {cand['reason']}"
                for cand in item.get("candidates") or []
                if cand.get("attribution_status") in ("fail", "denied", "ineligible") and cand.get("reason")
            )
            if item.get("hold_reason"):
                lines.append(f"    hold: {item['hold_reason']}")
    return lines


# ---------------------------------------------------------------- owner-approved fallback for `hq conduct`

def _match_fallback_seat(fallbacks: list[dict], spec: str) -> tuple[int, dict]:
    raw = (spec or "").strip()
    if not raw or raw.splitlines() != [raw]:
        raise ValueError("fallback seat selector must be a single non-empty line")
    target = raw.casefold()
    matches: list[tuple[int, dict]] = []
    for idx, seat in enumerate(fallbacks):
        keys = {
            seat_id(seat).casefold(),
            f"{seat['vendor']}:{seat['model']}:{seat['effort']}".casefold(),
            f"{seat['harness']}:{seat['model']}:{seat['effort']}".casefold(),
            f"{seat['model']}:{seat['effort']}".casefold(),
            str(seat["model"]).casefold(),
        }
        if target in keys:
            matches.append((idx, seat))
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        choices = ", ".join(seat_id(s) for _, s in matches)
        raise ValueError(f"ambiguous build fallback {raw!r}; specify one of: {choices}")
    configured = ", ".join(seat_id(s) for s in fallbacks) or "none"
    raise ValueError(
        f"unconfigured build fallback {raw!r}; configured build fallbacks for this repo: {configured}"
    )


def _to_jflow_seat_chain(seats: list[dict]) -> dict | None:
    node: dict | None = None
    for seat in reversed(seats):
        node = {
            "model": seat["model"],
            "vendor": seat["vendor"],
            "effort": seat["effort"],
            "fallback": node,
        }
    return node


def resolve_approved_build_fallback(
    h: ModuleType,
    root: Path,
    roster: dict | None,
    repo: str,
    fallback_spec: str,
    *,
    explicit_hq: str | None = None,
    hq: dict | None = None,
    explicit_conductor: str | None = None,
    explicit_config: str | None = None,
    checkout: Path | None = None,
) -> dict:
    """Validate an owner-approved named build fallback and build the runtime `JFLOW_CONFIG` dict.

    Never edits `roster.yml`. Rejects unconfigured, policy-violating, or vendor-colliding fallbacks.
    Preserves only eligible remaining fallbacks in the chain after the approved seat.
    """
    if roster is None:
        raise h.HqError("--builder-fallback requires roster.yml in the factory repo")
    merged = {**(roster.get("seats") or {}), **h.roster_repo(roster, repo).get("seats", {})}
    chain = seat_chain(merged.get("build"))
    fallbacks = chain[1:]
    if not fallbacks:
        raise h.HqError(f"repo {repo} has no configured build fallbacks in roster.yml")
    try:
        sel_idx, selected = _match_fallback_seat(fallbacks, fallback_spec)
    except ValueError as exc:
        raise h.HqError(str(exc)) from None

    eff = h.policy.compute_effective_rules(
        h, root, repo=repo, explicit_hq=explicit_hq, hq=hq, need_hq_checkout=True, strict_config=True,
    )
    eff_hosted = bool(eff["effective"]["hosted_agents"])
    conductor_path = None
    with contextlib.suppress(h.HqError):
        conductor_path = h.compat.resolve_conductor(h, explicit_conductor)
    git_dir, common_dir = h.policy._git_dirs_for(checkout)
    conductor_cfg = h.policy.load_conductor_host_config(
        conductor_path, explicit_config, repo=checkout, git_dir=git_dir, common_git_dir=common_dir,
    )
    raw_ov = explicit_config or os.environ.get("CONDUCTOR_CONFIG")
    if raw_ov:
        root_git, root_common = h.policy._git_dirs_for(root)
        h.policy.check_config_path_trusted(raw_ov, repo=root, git_dir=root_git, common_git_dir=root_common)

    cli, pol_ok, pol_reason = _check_seat_policy(
        h, selected, effective_hosted=eff_hosted, conductor_cfg=conductor_cfg,
    )
    if not pol_ok or cli is None:
        raise h.policy.PolicyDenied("hosted_agents", f"approved build fallback {seat_id(selected)}: {pol_reason}")

    checker_info, checker_reason = find_independent_checker(
        h, roster, repo, selected["vendor"], effective_hosted=eff_hosted, conductor_cfg=conductor_cfg,
    )
    if checker_info is None:
        raise h.HqError(
            f"cannot dispatch approved build fallback {seat_id(selected)}: {checker_reason}"
        )

    # Keep only remaining fallbacks after `selected` that also satisfy effective policy and vendor independence.
    approved_tail: list[dict] = [selected]
    for tail_seat in fallbacks[sel_idx + 1:]:
        t_cli, t_ok, _ = _check_seat_policy(
            h, tail_seat, effective_hosted=eff_hosted, conductor_cfg=conductor_cfg,
        )
        if not t_ok or t_cli is None:
            continue
        t_checker, _ = find_independent_checker(
            h, roster, repo, tail_seat["vendor"], effective_hosted=eff_hosted, conductor_cfg=conductor_cfg,
        )
        if t_checker is None:
            continue
        approved_tail.append(tail_seat)

    base_cfg = h.runtime_jflow_config(roster, repo, root)
    build_node = _to_jflow_seat_chain(approved_tail)
    assert build_node is not None
    seats = dict(base_cfg["seats"])
    seats["build"] = build_node
    seats["fix"] = build_node
    seats["live"] = build_node
    seats["accept"] = build_node
    if "done" not in merged:
        seats["done"] = build_node

    # Ensure check / other_vendor cleanly preserve the verified independent checker.
    different = base_cfg.get("different_vendors", True) is not False
    if different and seats["check"]["vendor"].casefold() == selected["vendor"].casefold():
        checker_raw = checker_info["_raw"]
        seats["check"] = _to_jflow_seat_chain([checker_raw])
    other_vendor = base_cfg.get("other_vendor")
    if isinstance(roster.get("other_vendor"), dict):
        other_vendor = h.jflow_seat(roster["other_vendor"])
    else:
        other_vendor = _to_jflow_seat_chain([selected])

    jflow_cfg = {
        **base_cfg,
        "seats": seats,
        "other_vendor": other_vendor,
    }
    return {
        "seat": selected,
        "seat_id": seat_id(selected),
        "cli": cli,
        "checker": {k: v for k, v in checker_info.items() if k != "_raw"},
        "remaining_fallbacks": [seat_id(s) for s in approved_tail[1:]],
        "jflow_config": jflow_cfg,
    }
