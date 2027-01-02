"""Pre-dispatch release compatibility checks, tool pinning, and redacted rollback records (#313)."""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import importlib.metadata
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import hosts
from hq_engine import settings

if TYPE_CHECKING:
    from collections.abc import Iterable
    from types import ModuleType

SCHEMA_VERSION = 1
RECORD_FILE = "release-compatibility.json"
RULE_CONFIG = "vendor-rule-config.json"  # beside it: the run's top jflow layer, with the vendor rule that hq checked
BASE_CONDUCTOR_FLAGS = ("--repo", "--events", "--jflow", "--answer", "--config")
JFLOW_SKILL_DIRS = ("~/.claude/skills", "~/.agents/skills", "~/.codex/skills", "~/.copilot/skills")
SECRET_ENV_RE = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|PRIVATE_KEY|CREDENTIALS?)$", re.IGNORECASE)
EXTRA_SECRET_RE = re.compile("|".join([
    r"(?:authorization\s*:\s*(?:bearer|basic|token)\s+)[A-Za-z0-9._~+/=-]{8,}",
    r"\bbearer\s+[A-Za-z0-9._~+/=-]{12,}",
    r"\bgh[pousr]_[A-Za-z0-9]{16,}",
    r"\bgithub_pat_[A-Za-z0-9_]{16,}",
    r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}",
    r"\bxox[abp]-[A-Za-z0-9-]{10,}",
    r"https?://[^/\s:@]+:[^/\s@]+@",
    r"(?<=token=)[^\s&\"']+",
]), re.IGNORECASE)
PROBE_PROOF = (
    "## Proof\n"
    "| # | Claim | Surface | Check | Pass signal | Kind | Base |\n"
    "|---|---|---|---|---|---|---|\n"
    "| 1 | probe | cli | echo ok | ok | new | red |\n"
)


def _env_secret_values() -> list[str]:
    values = {v for k, v in os.environ.items() if SECRET_ENV_RE.search(k) and len(v) >= 4}
    return sorted(values, key=len, reverse=True)


def redact_text(h: ModuleType, text: str) -> str:
    """Redact HQ secret patterns, extra token patterns, and live secret-named env var values."""
    out = str(text)
    for secret in _env_secret_values():
        out = out.replace(secret, "[redacted]")
    out = h.redact(out)
    return EXTRA_SECRET_RE.sub("[redacted]", out)


def redact_obj(h: ModuleType, value):
    """Recursively redact every string inside a JSON-ready structure."""
    if isinstance(value, str):
        return redact_text(h, value)
    if isinstance(value, dict):
        return {redact_text(h, str(k)) if isinstance(k, str) else k: redact_obj(h, v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_obj(h, item) for item in value]
    return value


def _sha256_file(path: Path, inside: Path | None = None) -> str:
    return hashlib.sha256(path.read_bytes() if inside is None else settings.read_inside(path, inside)).hexdigest()


def _utc_now_z() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git_commit_for_file(path: Path) -> str | None:
    """Git HEAD commit when `path` is a tracked file outside site-packages/dist-packages, else None."""
    resolved = path.resolve()
    if any(part in ("site-packages", "dist-packages") for part in resolved.parts):
        return None
    env = {
        **{k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "SYSTEMROOT") if k in os.environ},
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
    }
    try:
        tracked = subprocess.run(
            ["git", "-C", str(resolved.parent), "ls-files", "--error-unmatch", resolved.name],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=10,
        )
        if tracked.returncode != 0:
            return None
        head = subprocess.run(
            ["git", "-C", str(resolved.parent), "rev-parse", "HEAD"],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    sha = head.stdout.strip()
    return sha if head.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", sha) else None


def hq_identity(h: ModuleType) -> dict:
    """Version, install identity, resolved path, commit (if tracked checkout), and content SHA-256 of active HQ."""
    hq_path = Path(h.__file__).resolve()
    ver = h.version()
    identity = f"checkout:hq-cli@{ver}:{hq_path}"
    with contextlib.suppress(importlib.metadata.PackageNotFoundError, OSError, ValueError):
        dist = importlib.metadata.distribution("hq-cli")
        located = Path(dist.locate_file("hq.py")).resolve()
        if located == hq_path:
            ver = dist.version or ver
            kind = "installed"
            raw_direct = dist.read_text("direct_url.json")
            if raw_direct:
                direct = json.loads(raw_direct)
                if isinstance(direct, dict):
                    if (direct.get("dir_info") or {}).get("editable"):
                        kind = "editable"
                    elif str(direct.get("url") or "").endswith(".whl"):
                        kind = "wheel"
            identity = f"{kind}:hq-cli@{ver}:{hq_path}"
    return {
        "version": ver,
        "install_identity": identity,
        "path": str(hq_path),
        "commit": _git_commit_for_file(hq_path),
        "sha256": _sha256_file(hq_path),
    }


def _probe_env(root: Path) -> dict[str, str]:
    """Minimal read-only subprocess environment for capability probes: no secrets, no GitHub auth, no JFLOW_CONFIG."""
    for sub in ("home", "tmp", "config", "state"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    keep = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "SYSTEMROOT", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update({
        "HOME": str(root / "home"),
        "TMPDIR": str(root / "tmp"),
        "XDG_CONFIG_HOME": str(root / "config"),
        "XDG_STATE_HOME": str(root / "state"),
        "GH_TOKEN": "",
        "GITHUB_TOKEN": "",
        "GH_HOST": "github.invalid",
        "GIT_AUTHOR_NAME": "hq-probe",
        "GIT_AUTHOR_EMAIL": "hq-probe@example.invalid",
        "GIT_COMMITTER_NAME": "hq-probe",
        "GIT_COMMITTER_EMAIL": "hq-probe@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    return env


def resolve_conductor(h: ModuleType, explicit: str | None) -> Path:
    try:
        return h.find_conductor(explicit)
    except h.HqError as exc:
        raise h.HqError(redact_text(h, str(exc))) from None


def resolve_jflow(h: ModuleType, explicit: str | None, conductor_path: Path | None = None) -> Path:
    """Resolve jflow.py in conductor's order: --jflow, $CONDUCTOR_JFLOW, sibling skill, then skill dirs."""
    if explicit is not None:
        if explicit:
            path = Path(explicit).expanduser()
            if path.is_file():
                return path.resolve()
        raise h.HqError(redact_text(h, f"jflow.py not found at --jflow {explicit or '<empty>'}"))
    env_path = os.environ.get("CONDUCTOR_JFLOW")
    if env_path is not None and env_path != "":
        path = Path(env_path).expanduser()
        if path.is_file():
            return path.resolve()
        raise h.HqError(redact_text(h, f"jflow.py not found at CONDUCTOR_JFLOW {env_path}"))
    candidates: list[Path] = []
    if conductor_path is not None:
        candidates.extend(
            base.parents[2] / "jflow" / "scripts" / "jflow.py"
            for base in (conductor_path.absolute(), conductor_path.resolve())
            if len(base.parents) >= 3
        )
    candidates.extend(Path(d).expanduser() / "jflow" / "scripts" / "jflow.py" for d in JFLOW_SKILL_DIRS)
    seen: set[Path] = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        if path.is_file():
            return path.resolve()
    raise h.HqError(redact_text(h, "jflow.py not found; pass --jflow or set CONDUCTOR_JFLOW"))


def probe_conductor(h: ModuleType, conductor_path: Path, required_flags: Iterable[str] = BASE_CONDUCTOR_FLAGS) -> dict:
    """Verify Conductor supports required launch flags via a read-only `--help` probe."""
    if not conductor_path.is_file():
        raise h.HqError(redact_text(h, f"incompatible conductor: file not found at {conductor_path}"))
    req = tuple(dict.fromkeys(required_flags))
    with tempfile.TemporaryDirectory(prefix="hq-cond-probe-") as tmp:
        env = _probe_env(Path(tmp))
        try:
            proc = subprocess.run(
                [sys.executable, str(conductor_path), "--help"],
                capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise h.HqError(redact_text(h, f"incompatible conductor ({conductor_path}): --help probe failed: {exc}")) from None
    help_text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if proc.returncode != 0:
        detail = help_text.strip().splitlines()[-1] if help_text.strip() else f"exit {proc.returncode}"
        raise h.HqError(redact_text(h, f"incompatible conductor ({conductor_path}): --help exited {proc.returncode}: {detail}"))
    missing = [flag for flag in req if not re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", help_text)]
    if missing:
        raise h.HqError(redact_text(
            h, f"incompatible conductor ({conductor_path}): missing required launch flags {', '.join(missing)}",
        ))
    if "--events" in req and not re.search(r"--events\b[^\n]*\bjson\b", help_text, re.IGNORECASE):
        raise h.HqError(redact_text(
            h, f"incompatible conductor ({conductor_path}): --events json support not advertised in --help",
        ))
    supports_policy = bool(re.search(r"(?<![\w-])--policy(?![\w-])", help_text))
    return {"flags": list(req), "supports_policy": supports_policy}


def _parse_probe_json(h: ModuleType, proc: subprocess.CompletedProcess, label: str, jflow_path: Path) -> dict:
    if proc.returncode != 0:
        raw = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        detail = raw.splitlines()[-1] if raw else f"exit {proc.returncode}"
        raise h.HqError(redact_text(h, f"incompatible jflow ({jflow_path}): '{label}' failed: {detail}"))
    try:
        data = json.loads(proc.stdout)
    except ValueError as exc:
        raise h.HqError(redact_text(h, f"incompatible jflow ({jflow_path}): '{label}' returned invalid JSON: {exc}")) from None
    if not isinstance(data, dict):
        raise h.HqError(redact_text(h, f"incompatible jflow ({jflow_path}): '{label}' did not return a JSON object"))
    return data


def probe_jflow(h: ModuleType, jflow_path: Path) -> dict:
    """Verify JFlow supports `seat` and `next --json --meta` with `meta.spec_sha256` on a disposable repo."""
    if not jflow_path.is_file():
        raise h.HqError(redact_text(h, f"incompatible jflow: file not found at {jflow_path}"))
    with tempfile.TemporaryDirectory(prefix="hq-jflow-probe-") as tmp:
        root = Path(tmp)
        env = _probe_env(root)
        repo = root / "repo"
        repo.mkdir()
        try:
            for git_args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
                if git_args[0] == "add":
                    (repo / "README.md").write_text("probe\n", encoding="utf-8")
                subprocess.run(["git", "-C", str(repo), *git_args], check=True, capture_output=True, text=True,
                               env=env, stdin=subprocess.DEVNULL, timeout=20)
            head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True,
                                  text=True, env=env, stdin=subprocess.DEVNULL, timeout=20).stdout.strip()
            run_dir = repo / ".jflow" / "probe"
            run_dir.mkdir(parents=True)
            (run_dir / "spec.md").write_text(
                f"# probe\nStatus: ready\nBase: {head}\n\n## Constraints\n\n{PROBE_PROOF}",
                encoding="utf-8",
            )
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True,
                           env=env, stdin=subprocess.DEVNULL, timeout=20)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "spec"], check=True, capture_output=True,
                           text=True, env=env, stdin=subprocess.DEVNULL, timeout=20)
            seat_proc = subprocess.run(
                [sys.executable, str(jflow_path), "seat", "build", "--repo", str(repo)],
                capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30,
            )
            seat = _parse_probe_json(h, seat_proc, "seat build", jflow_path)
            for key in ("model", "vendor", "effort"):
                if not isinstance(seat.get(key), str) or not seat[key].strip():
                    raise h.HqError(redact_text(h, f"incompatible jflow ({jflow_path}): 'seat build' missing {key}"))
            next_proc = subprocess.run(
                [sys.executable, str(jflow_path), "next", "probe", "--json", "--meta", "--repo", str(repo)],
                capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30,
            )
            nxt = _parse_probe_json(h, next_proc, "next --json --meta", jflow_path)
            meta = nxt.get("meta")
            if nxt.get("step") != "build" or not isinstance(meta, dict) or not isinstance(meta.get("spec_sha256"), str) \
                    or not meta["spec_sha256"].strip():
                raise h.HqError(redact_text(
                    h, f"incompatible jflow ({jflow_path}): 'next --json --meta' missing step or meta.spec_sha256",
                ))
        except h.HqError:
            raise
        except (OSError, subprocess.SubprocessError) as exc:
            raise h.HqError(redact_text(h, f"incompatible jflow ({jflow_path}): capability probe failed: {exc}")) from None
    return {"seat": True, "next_meta": True}


def record_path(folder: Path) -> Path:
    return folder / RECORD_FILE


def _write_json_atomic(path: Path, data: dict) -> None:
    hosts.write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def read_record(h: ModuleType, folder: Path) -> dict | None:
    path = record_path(folder)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, NotADirectoryError):
        return None
    except PermissionError as exc:  # is_file calls a file in a locked folder absent on Python 3.14
        raise h.policy.PolicyDenied("policy", redact_text(
            h, f"cannot resume run: its compatibility record cannot be read: {exc.strerror}. "
               "Safe recovery: make the run's folder readable again.",
        )) from None
    except (OSError, ValueError) as exc:
        raise h.HqError(redact_text(
            h,
            f"cannot resume run: unreadable compatibility record at {path}: {exc}. "
            "Safe recovery: restore the compatibility record or archive/remove this run's worktree and start a fresh run.",
        )) from None
    if not isinstance(data, dict):
        raise h.HqError(redact_text(
            h,
            f"cannot resume run: malformed compatibility record at {path}. "
            "Safe recovery: restore the compatibility record or archive/remove this run's worktree and start a fresh run.",
        ))
    return data


def _last_stop_exit(h: ModuleType, folder: Path) -> int | None:
    clog = folder / "conductor.jsonl"
    if not clog.is_file():
        return None
    for line in reversed(h.read_jsonl(clog)):
        if line.get("step") == "conductor" and line.get("event") == "stop":
            val = line.get("exit")
            if isinstance(val, int):
                return val
    return None


def is_active_pin(h: ModuleType, folder: Path, record: dict | None, *, answer: str | None = None) -> bool:
    """True when an existing compatibility record belongs to an in-flight or stopped run being resumed."""
    if record is None:
        return False
    if answer is not None:
        return True
    if record.get("state") != "completed":
        return True
    last_exit = _last_stop_exit(h, folder)
    return last_exit is not None and last_exit != 0


def _verify_pinned_file(h: ModuleType, label: str, entry: object, *, allow_none: bool = False,
                        worktree: Path | None = None) -> Path | None:
    """The pinned file, once it is there with the digest it had. A missing or changed one raises HqError. One hq cannot
    open denies the launch, since nobody can tell whether it changed, and so does one of `worktree`'s own that leads out."""
    if not isinstance(entry, dict):
        raise h.HqError(redact_text(
            h,
            f"cannot resume run: compatibility record is missing '{label}' pin details. "
            "Safe recovery: archive/remove this run's worktree and start a fresh run on the current tools.",
        ))
    raw_path = entry.get("path")
    expected_sha = entry.get("sha256")
    if raw_path is None and allow_none:
        if expected_sha is not None:
            raise h.HqError(redact_text(
                h,
                f"cannot resume run: compatibility record has inconsistent '{label}' pin (null path with digest). "
                "Safe recovery: archive/remove this run's worktree and start a fresh run on the current tools.",
            ))
        return None
    if not isinstance(raw_path, str) or not raw_path.strip() or not isinstance(expected_sha, str) or not expected_sha.strip():
        raise h.HqError(redact_text(
            h,
            f"cannot resume run: compatibility record has invalid '{label}' pin metadata. "
            "Safe recovery: archive/remove this run's worktree and start a fresh run on the current tools.",
        ))
    path = Path(raw_path)
    inside = h.policy.holder(path, worktree, f"pinned {label}")
    try:
        # is_file calls a file in a locked folder absent on Python 3.14
        actual_sha = _sha256_file(path, inside) if stat.S_ISREG(path.stat().st_mode) else None
    except (FileNotFoundError, NotADirectoryError):
        actual_sha = None
    except OSError as exc:
        raise h.policy.PolicyDenied(
            "policy", f"cannot resume run: pinned {label} cannot be read: {exc.strerror or type(exc).__name__}") from None
    if actual_sha is None:
        raise h.HqError(redact_text(
            h,
            f"cannot resume run: pinned {label} is missing at {path} (expected sha256 {expected_sha}). "
            f"Safe recovery: restore the original {label} at {path}, or archive/remove this run's worktree "
            "and start a fresh run on the upgraded tools.",
        ))
    if actual_sha != expected_sha:
        raise h.HqError(redact_text(
            h,
            f"cannot resume run: pinned {label} changed digest in place at {path} "
            f"(old sha256 {expected_sha}, new sha256 {actual_sha}). "
            f"Safe recovery: restore the original {label} revision at {path}, or archive/remove this run's "
            "worktree and start a fresh run on the upgraded tools.",
        ))
    return path


def _extra_flags(extra: list[str]) -> list[str]:
    return [arg for arg in extra if arg.startswith("--")]


def _existing_worktree(h: ModuleType, checkout: Path, number: int) -> Path | None:
    """Return the existing linked worktree path for `jflow/<number>` if git already has one, else None."""
    target_ref = f"refs/heads/jflow/{number}"
    try:
        out = h.git("-C", str(checkout), "worktree", "list", "--porcelain")
    except h.HqError:
        return None
    for block in out.strip().split("\n\n"):
        entry = dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
        if entry.get("branch") == target_ref and entry.get("worktree"):
            wt = Path(entry["worktree"])
            if wt.is_dir():
                return wt
    return None


def active_run(h: ModuleType, worktree: Path | None, number: int, *,
               answer: str | None = None) -> tuple[dict, Path, Path, Path | None] | None:
    """The record of the run under way in `worktree`, with its pinned conductor, jflow and jflow config, each checked. None
    without such a run. A record or pin that hq may not read raises PolicyDenied, and a changed or missing one HqError."""
    if worktree is None:
        return None
    folder = h.run_dir(worktree, number)
    record = read_record(h, folder)
    if not is_active_pin(h, folder, record, answer=answer):
        return None
    assert record is not None
    conductor = _verify_pinned_file(h, "conductor", record.get("conductor"))
    jflow = _verify_pinned_file(h, "jflow", record.get("jflow"))
    config = _verify_pinned_file(h, "jflow_config", record.get("jflow_config"), allow_none=True, worktree=worktree)
    assert conductor is not None and jflow is not None
    return record, conductor, jflow, config


def preflight_wake(h: ModuleType, checkout: Path, repo: str, number: int, *,
                   explicit_conductor: str | None = None, explicit_jflow: str | None = None,
                   root: Path | None = None, explicit_config: str | None = None,
                   explicit_hq: str | None = None, roster: dict | None = None) -> dict | None:
    """Read-only pre-dispatch compatibility and policy check for `hq wake` before claiming a lease."""
    existing_wt = _existing_worktree(h, checkout, number)
    run = active_run(h, existing_wt, number)
    if run is not None:
        _record, conductor_path, jflow_path, pinned_cfg = run
        try:
            cond_caps = probe_conductor(h, conductor_path, BASE_CONDUCTOR_FLAGS)
            probe_jflow(h, jflow_path)
        except h.HqError as exc:
            raise h.HqError(redact_text(
                h,
                f"cannot resume run: pinned tool failed compatibility check: {exc}. "
                "Safe recovery: restore compatible pinned tools, or archive/remove this run's worktree "
                "and start a fresh run.",
            )) from None
        if root is not None:
            ev = h.policy.evaluate_launch(
                h, root, repo=repo, number=number, checkout=checkout, worktree=existing_wt,
                explicit_hq=explicit_hq, conductor_path=conductor_path,
                conductor_supports_policy=cond_caps["supports_policy"],
                explicit_config=explicit_config, jflow_path=jflow_path,
                jflow_config_override=str(pinned_cfg or ""),
                roster=roster, need_hq_checkout=True, apply_saved_ceiling=True, jflow_probed=True,
            )
            h.policy.raise_if_denied(ev)
            return ev
        return None
    conductor_path = resolve_conductor(h, explicit_conductor)
    jflow_path = resolve_jflow(h, explicit_jflow, conductor_path)
    cond_caps = probe_conductor(h, conductor_path, BASE_CONDUCTOR_FLAGS)
    probe_jflow(h, jflow_path)
    if root is not None:
        ev = h.policy.evaluate_launch(
            h, root, repo=repo, number=number, checkout=checkout, worktree=existing_wt,
            explicit_hq=explicit_hq, conductor_path=conductor_path,
            conductor_supports_policy=cond_caps["supports_policy"],
            explicit_config=explicit_config, jflow_path=jflow_path,
            jflow_config_override=h.policy.pinned_jflow_config_for_worktree(h, existing_wt, number),
            roster=roster, need_hq_checkout=True, apply_saved_ceiling=existing_wt is not None, jflow_probed=True,
        )
        h.policy.raise_if_denied(ev)
        return ev
    return None


def _rule_env(h: ModuleType, worktree: Path, number: int, config: dict) -> dict[str, str]:
    """The JFLOW_CONFIG that holds a run to its HQ's vendor rule, written anew for each launch; none when `config` is empty."""
    return {"JFLOW_CONFIG": str(h.write_runtime_config(h.run_dir(worktree, number) / RULE_CONFIG, config))} if config else {}


def _keep_run(h: ModuleType, undo: hosts.Undo, checkout: Path, repo: str, number: int, worktree: Path) -> None:
    """Keep each file of the run that getting it ready may write: its pins, configs, ceiling and conductor policy."""
    folder = h.run_dir(worktree, number)
    undo.keep(*(find(h, checkout, repo, number, worktree=worktree, create=False)
                for find in (h.policy.run_ceiling_path, h.policy.conductor_policy_path)),
              *(folder / name for name in h.org.PINS))


def spawn(h: ModuleType, undo: hosts.Undo, refs: list[dict], lock_fd: int, run: tuple, args: list[str], look=None, **popen) -> subprocess.Popen:
    """Start conductor: the last step of a launch, after which nothing is put back. Conductor holds the issue's launch lock
    too, so the issue stays locked while it runs, also when hq dies. `look()` raises when the caller may not start it any more."""
    with h.checkouts.retiring(h, refs):
        if look:
            look()  # here, because the lock on checkouts is the last wait
        try:
            h.org.write_context(h, *run, undo)  # whose run it is: checked again, now that no wait is left, and written
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, text=True, pass_fds=(lock_fd,), **popen)
        except (OSError, ValueError) as e:  # ValueError: an answer that no argument can hold
            raise h.HqError(f"cannot start conductor: {getattr(e, 'strerror', None) or e}") from None
        undo.done()
    return proc


def prepare_launch(
    h: ModuleType,
    root: Path,
    repo: str,
    number: int,
    checkout: Path,
    undo: hosts.Undo,
    *,
    explicit_conductor: str | None = None,
    explicit_jflow: str | None = None,
    explicit_config: str | None = None,
    explicit_hq: str | None = None,
    lane: str | None = None,
    zero_human_merge: bool = False,
    roster: dict | None = None,
    hq: dict | None = None,
    answer: str | None = None,
) -> dict:
    """Resolve, verify, and pin tools + runtime config + effective policy before dispatching Conductor.

    - Active/stopped runs reuse their original pinned Conductor, JFlow, and runtime JFLOW_CONFIG while intact
      and compatible, enforce monotonic non-widening data-rule ceilings, and fail closed with safe recovery
      steps if missing, altered in place, incompatible, or denied by policy.
    - Fresh runs probe Conductor and JFlow and enforce effective policy before creating a worktree, then write
      the redacted JSON compatibility record in `<git-dir>/jflow/<N>/release-compatibility.json` and the
      host-only Conductor `--policy` file outside the repo and `.git`.
    - `undo` keeps every file written here, for a launch that fails later. A new worktree stays for the next try.
    """
    existing_wt = _existing_worktree(h, checkout, number)
    run = active_run(h, existing_wt, number, answer=answer)
    if run is not None:
        existing_rec, conductor_path, jflow_path, pinned_cfg = run
        worktree, created = existing_wt, False
        _keep_run(h, undo, checkout, repo, number, worktree)
        pin, extra, env = h.conduct_launch(
            root, repo, number, worktree, lane, zero_human_merge,
            roster=roster, preserve_runtime_config=True, pinned_config=pinned_cfg,
        )
        req_flags = (*BASE_CONDUCTOR_FLAGS, *_extra_flags(extra))
        try:
            cond_caps = probe_conductor(h, conductor_path, req_flags)
            probe_jflow(h, jflow_path)
        except h.HqError as exc:
            raise h.HqError(redact_text(
                h,
                f"cannot resume run: pinned tool failed compatibility check: {exc}. "
                "Safe recovery: restore compatible pinned tools, or archive/remove this run's worktree "
                "and start a fresh run.",
            )) from None
        effective_cfg = str(pinned_cfg or "")  # "": the run was started without one, whatever this process inherited
        rule_config: dict = {}
        ev = h.policy.evaluate_launch(
            h, root, repo=repo, number=number, checkout=checkout, worktree=worktree,
            explicit_hq=explicit_hq, hq=hq, conductor_path=conductor_path,
            conductor_supports_policy=cond_caps["supports_policy"],
            explicit_config=explicit_config, jflow_path=jflow_path,
            jflow_config_override=effective_cfg, roster=roster,
            need_hq_checkout=True, apply_saved_ceiling=True, jflow_probed=True, rule_config=rule_config,
        )
        h.policy.raise_if_denied(ev)
        eff_bools = {k: ev["rules"][k]["allowed"] for k in h.policy.DATA_RULES}
        h.policy.write_run_ceiling(h, checkout, repo, number, eff_bools, worktree=worktree)
        policy_file = (
            str(h.policy.write_conductor_policy(h, checkout, repo, number, eff_bools, worktree=worktree))
            if cond_caps["supports_policy"] else None
        )
        env = {**env, "JFLOW_CONFIG": effective_cfg or None, **_rule_env(h, worktree, number, rule_config),
               "CONDUCTOR_JFLOW": str(jflow_path)}
        return {
            "worktree": worktree,
            "created": created,
            "conductor": conductor_path,
            "jflow": jflow_path,
            "pin": pin,
            "extra": extra,
            "env": env,
            "record": existing_rec,
            "resumed": True,
            "policy_file": policy_file,
            "policy_warnings": list(ev["warnings"]),
            "policy": ev,
        }

    # Fresh run: resolve, probe tools, and enforce effective data-rule policy before creating a worktree.
    conductor_path = resolve_conductor(h, explicit_conductor)
    jflow_path = resolve_jflow(h, explicit_jflow, conductor_path)
    cond_caps = probe_conductor(h, conductor_path, BASE_CONDUCTOR_FLAGS)
    jflow_caps = probe_jflow(h, jflow_path)

    pre_ev = h.policy.evaluate_launch(
        h, root, repo=repo, number=number, checkout=checkout, worktree=existing_wt,
        explicit_hq=explicit_hq, hq=hq, conductor_path=conductor_path,
        conductor_supports_policy=cond_caps["supports_policy"],
        explicit_config=explicit_config, jflow_path=jflow_path,
        jflow_config_override=h.policy.pinned_jflow_config_for_worktree(h, existing_wt, number),
        roster=roster, need_hq_checkout=True, apply_saved_ceiling=existing_wt is not None, jflow_probed=True,
    )
    h.policy.raise_if_denied(pre_ev)

    worktree, created = h.jflow_worktree(checkout, repo, number)
    h.policy.check_worktree_config(h, worktree)  # its branch may hold another file than the checkout's
    _keep_run(h, undo, checkout, repo, number, worktree)
    pin, extra, env = h.conduct_launch(root, repo, number, worktree, lane, zero_human_merge, roster=roster)
    extra_f = _extra_flags(extra)
    if any(f not in BASE_CONDUCTOR_FLAGS for f in extra_f):
        cond_caps = probe_conductor(h, conductor_path, (*BASE_CONDUCTOR_FLAGS, *extra_f))
    effective_cfg_raw = env.get("JFLOW_CONFIG") or os.environ.get("JFLOW_CONFIG")
    rule_config = {}

    ev = h.policy.evaluate_launch(
        h, root, repo=repo, number=number, checkout=checkout, worktree=worktree,
        explicit_hq=explicit_hq, hq=hq, conductor_path=conductor_path,
        conductor_supports_policy=cond_caps["supports_policy"],
        explicit_config=explicit_config, jflow_path=jflow_path,
        jflow_config_override=effective_cfg_raw, roster=roster,
        need_hq_checkout=True, apply_saved_ceiling=not created, jflow_probed=True, rule_config=rule_config,
    )
    h.policy.raise_if_denied(ev)
    eff_bools = {k: ev["rules"][k]["allowed"] for k in h.policy.DATA_RULES}
    h.policy.write_run_ceiling(h, checkout, repo, number, eff_bools, worktree=worktree)
    policy_file = (
        str(h.policy.write_conductor_policy(h, checkout, repo, number, eff_bools, worktree=worktree))
        if cond_caps["supports_policy"] else None
    )

    cfg_entry: dict[str, str | None] = {"path": None, "sha256": None}
    if effective_cfg_raw:
        cfg_path = Path(effective_cfg_raw).resolve()
        if cfg_path.is_file():
            cfg_entry = {"path": str(cfg_path), "sha256": _sha256_file(cfg_path)}

    record = redact_obj(h, {
        "schema_version": SCHEMA_VERSION,
        "state": "active",
        "recorded_at": _utc_now_z(),
        "python": {
            "executable": str(Path(sys.executable).resolve()),
            "version": ".".join(map(str, sys.version_info[:3])),
        },
        "jflow_config": cfg_entry,
        "hq": hq_identity(h),
        "conductor": {
            "path": str(conductor_path),
            "commit": _git_commit_for_file(conductor_path),
            "sha256": _sha256_file(conductor_path),
            "capabilities": cond_caps,
        },
        "jflow": {
            "path": str(jflow_path),
            "commit": _git_commit_for_file(jflow_path),
            "sha256": _sha256_file(jflow_path),
            "capabilities": jflow_caps,
        },
    })
    folder = h.run_dir(worktree, number)
    _write_json_atomic(record_path(folder), record)

    env = {**env, **_rule_env(h, worktree, number, rule_config), "CONDUCTOR_JFLOW": str(jflow_path)}
    return {
        "worktree": worktree,
        "created": created,
        "conductor": conductor_path,
        "jflow": jflow_path,
        "pin": pin,
        "extra": extra,
        "env": env,
        "record": record,
        "resumed": False,
        "policy_file": policy_file,
        "policy_warnings": list(ev["warnings"]),
        "policy": ev,
    }


def mark_exit(folder: Path, code: int) -> None:
    """Update the compatibility record's completion state after Conductor exits, keeping all original pins."""
    path = record_path(folder)
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    data["state"] = "completed" if code == 0 else "active"
    data["last_exit_code"] = int(code)
    _write_json_atomic(path, data)
