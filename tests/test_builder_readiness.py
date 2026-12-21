"""Tests for builder attribution readiness, cost preview, batch cache, and approved fallback dispatch (#346)."""
from __future__ import annotations

import http.server
import json
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path

import hq
import pytest
import yaml

SECRET_GHP = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
SECRET_ANT = "sk-ant-" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4"
SECRET_BEARER = "Bearer " + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
SECRET_CFG_ENV = "cfg_secret_token_9876543210abcdef"

GH_STUB = """import json, os, sys
from pathlib import Path

state = json.loads(Path(os.environ["STUB_GH_STATE"]).read_text(encoding="utf-8"))
args = sys.argv[1:]
if not args or args[0] != "api":
    sys.stderr.write(f"unsupported gh command: {args}\\n")
    sys.exit(1)

endpoint = None
i = 1
while i < len(args):
    tok = args[i]
    if tok in ("-X", "-f", "-F", "-H", "-q", "--jq"):
        i += 2
        continue
    if tok.startswith("-"):
        i += 1
        continue
    endpoint = tok
    break

responses = state.get("responses", {})
if endpoint in responses:
    print(json.dumps(responses[endpoint]))
    sys.exit(0)
sys.stderr.write(f"unexpected gh api endpoint: {endpoint}\\n")
sys.exit(1)
"""

FAKE_JFLOW = """import json, os, sys
args = sys.argv[1:]
if args[:2] == ["seat", "build"]:
    print(json.dumps({"model": "claude-opus-5-5", "vendor": "anthropic", "effort": "high"}))
    sys.exit(0)
if args[:1] == ["next"]:
    print(json.dumps({"step": "build", "meta": {"spec_sha256": "abc123"}}))
    sys.exit(0)
sys.exit(0)
"""

FAKE_CONDUCTOR = """import json, os, subprocess, sys
from pathlib import Path

mode_path = Path(__file__).with_name("conductor-state.json")
mode = json.loads(mode_path.read_text(encoding="utf-8"))
log_path = os.environ.get("FAKE_CONDUCTOR_LOG") or str(Path(__file__).with_name("conductor-log.jsonl"))
argv = sys.argv[1:]

if "--help" in argv:
    flags = ["--repo R", "--config C", "--jflow J", "--answer A", "--events {plain,json}", "--lane L", "--selection-policy P"]
    if mode.get("supports_policy", True):
        flags.append("--policy FILE")
    if mode.get("supports_attribution", True):
        flags.append("--attribution CLI:MODEL[:EFFORT]")
    print("usage: conductor " + " ".join(flags))
    sys.exit(0)

def _flag_val(name):
    if name in argv:
        idx = argv.index(name)
        if idx + 1 < len(argv):
            return argv[idx + 1]
    return None

repo = _flag_val("--repo")
policy_file = _flag_val("--policy")
config_file = _flag_val("--config")

if "--attribution" in argv:
    spec = _flag_val("--attribution")
    cli, model, effort = (spec.split(":") + ["medium"])[:3]
    is_git = False
    if repo and Path(repo).is_dir():
        r = subprocess.run(["git", "-C", repo, "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True)
        is_git = r.returncode == 0 and r.stdout.strip() == "true"
        (Path(repo) / "probe-touched.txt").write_text("probe\\n", encoding="utf-8")
    rec = {
        "kind": "attribution",
        "spec": spec,
        "cli": cli,
        "model": model,
        "effort": effort,
        "repo": repo,
        "is_git": is_git,
        "policy_file": policy_file,
        "config_file": config_file,
        "config_data": json.loads(Path(config_file).read_text(encoding="utf-8")) if config_file and Path(config_file).is_file() else None,
    }
    if log_path:
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\\n")
    if mode.get("stderr_secret"):
        sys.stderr.write(mode["stderr_secret"] + "\\n")
    fail_map = mode.get("attr_fail", {})
    reason = fail_map.get(spec) or fail_map.get(f"{cli}:{model}") or fail_map.get(cli) or fail_map.get(model)
    if reason:
        print(f"FAIL  {cli} {model} {effort}: {reason}", flush=True)
        print("\\nAttribution: 0 of 1 client passed.", flush=True)
        sys.exit(1)
    print(f"PASS  {cli} {model} {effort}", flush=True)
    print("\\nAttribution: 1 of 1 client passed.", flush=True)
    sys.exit(0)

# Normal conduct run: simulate Conductor's per-run attribution guard over seats.build chain.
cfg_path = os.environ.get("JFLOW_CONFIG")
jflow_cfg = json.loads(Path(cfg_path).read_text(encoding="utf-8")) if cfg_path and Path(cfg_path).is_file() else {}
runtime_fail = mode.get("runtime_attr_fail", {})
if mode.get("runtime_stderr"):
    sys.stderr.write(mode["runtime_stderr"] + "\\n")

cur = (jflow_cfg.get("seats") or {}).get("build")
probed = []
selected = None
while isinstance(cur, dict):
    m = cur.get("model")
    v = cur.get("vendor")
    e = cur.get("effort")
    probed.append({"vendor": v, "model": m, "effort": e})
    why = runtime_fail.get(m) or runtime_fail.get(f"{v}:{m}")
    if not why:
        selected = {"vendor": v, "model": m, "effort": e}
        break
    sys.stderr.write(f"attribution guard failed for {m}: {why}\\n")
    cur = cur.get("fallback")

rec = {
    "kind": "conduct",
    "argv": argv,
    "repo": repo,
    "jflow_config": cfg_path,
    "config": jflow_cfg,
    "probed": probed,
    "selected": selected,
}
if log_path:
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\\n")

if selected is None:
    sys.stderr.write("conductor: all build seats failed runtime attribution guard\\n")
    sys.exit(1)
print(json.dumps({"v": 1, "event": "step_end", "step": "build", "model": selected["model"], "code": 0}), flush=True)
sys.exit(0)
"""


def _git(path: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True).stdout.strip()


def _make_git_repo(path: Path, origin: str, files: dict[str, str]) -> str:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.name", "Test")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "remote", "add", "origin", origin)
    for rel, content in files.items():
        fp = path / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-qm", "init")
    return _git(path, "rev-parse", "HEAD")


def _snapshot_tree(root: Path) -> dict[str, tuple[str, int, bytes | None]]:
    snap: dict[str, tuple[str, int, bytes | None]] = {}
    if not root.exists():
        return snap
    for cur, dirs, files in os.walk(root):
        dirs.sort()
        files.sort()
        cur_p = Path(cur)
        for name in dirs:
            p = cur_p / name
            st = p.lstat()
            snap[p.relative_to(root).as_posix() + "/"] = ("dir", st.st_mtime_ns, None)
        for name in files:
            p = cur_p / name
            st = p.lstat()
            data = p.read_bytes() if p.is_file() and not p.is_symlink() else None
            snap[p.relative_to(root).as_posix()] = ("file", st.st_mtime_ns, data)
    return snap


def _make_executable(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture
def env_ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolated factory + demo repo + fake gh/conductor/jflow/client binaries."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _make_executable(bin_dir / "gh", f"#!{sys.executable}\n{GH_STUB}")
    for cli_bin in ("claude", "claude-agent-acp", "codex", "codex-acp", "copilot", "agy"):
        _make_executable(bin_dir / cli_bin, f"#!/bin/sh\necho {cli_bin}-v1\n")

    gh_state_file = tmp_path / "gh-state.json"
    cond_state_file = tmp_path / "conductor-state.json"
    cond_log_file = tmp_path / "conductor-log.jsonl"
    fake_conductor = _make_executable(tmp_path / "fake-conductor.py", f"#!{sys.executable}\n{FAKE_CONDUCTOR}")
    fake_jflow = _make_executable(tmp_path / "fake-jflow.py", f"#!{sys.executable}\n{FAKE_JFLOW}")

    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STUB_GH_STATE", str(gh_state_file))
    monkeypatch.setenv("FAKE_CONDUCTOR_STATE", str(cond_state_file))
    monkeypatch.setenv("FAKE_CONDUCTOR_LOG", str(cond_log_file))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.com")
    for var in ("HQ_ROOT", "HQ_CONDUCTOR", "JFLOW_CONFIG", "CONDUCTOR_CONFIG", "CONDUCTOR_JFLOW",
                "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_GLOBAL", "GITHUB_ACTIONS", "GITHUB_REPOSITORY",
                "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(var, raising=False)

    work = tmp_path / "work"
    factory = work / "factory"
    assert hq.main(["init", str(factory)]) == 0
    (factory / "PRODUCT.md").write_text("# Demo Factory\n\nBuilds and verifies acme/demo reliably.\n", encoding="utf-8")
    cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
    cfg["owners"] = ["alice"]
    cfg["repos"] = ["acme/demo"]
    cfg["brain"] = "brain"
    cfg["hosted_agents"] = True
    cfg["jev"] = True
    (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    (factory / ".github" / "CODEOWNERS").write_text(
        "hq.yml @alice\nroster.yml @alice\nrouting.yml @alice\n.github/ @alice\n", encoding="utf-8",
    )
    (factory / "brain" / "raw").mkdir(parents=True)
    (factory / "brain" / "wiki").mkdir(parents=True)
    (factory / "brain" / "wiki" / "index.md").write_text("# Index\n", encoding="utf-8")

    (factory / "agents").mkdir()
    (factory / "agents" / "builder.yml").write_text("job: Build changes\nsteps: [spec, build, done]\n", encoding="utf-8")
    (factory / "agents" / "checker.yml").write_text("job: Check independently\nsteps: [check]\n", encoding="utf-8")
    (factory / "harnesses").mkdir()
    (factory / "harnesses" / "claude-code.yml").write_text(
        "name: Claude Code\ncommand: claude -p\npays_from: Claude Max subscription\nwake: [session]\n"
        "models:\n  anthropic: [claude-opus-5-5, claude-sonnet-5-5]\n",
        encoding="utf-8",
    )
    (factory / "harnesses" / "antigravity.yml").write_text(
        "name: Antigravity\ncommand: agy -p\npays_from: Google AI subscription\nwake: [session]\n"
        "models:\n  google: [gemini-4-neon]\n",
        encoding="utf-8",
    )
    (factory / "harnesses" / "copilot-cli.yml").write_text(
        "name: Copilot CLI\ncommand: copilot -p\npays_from: GitHub Copilot subscription\nwake: [session]\n"
        "models:\n  anthropic: [claude-opus-5-5, claude-sonnet-5-5]\n  google: [gemini-4-neon]\n  openai: [gpt-6.1-sol]\n",
        encoding="utf-8",
    )
    (factory / "harnesses" / "codex.yml").write_text(
        "name: Codex\ncommand: codex exec\npays_from: ChatGPT Pro subscription\nwake: [session]\n"
        "models:\n  openai: [gpt-6.1-sol, gpt-6-astra]\n",
        encoding="utf-8",
    )
    roster = {
        "schema_version": 1,
        "seats": {
            "spec": {
                "role": "builder", "harness": "antigravity", "model": "gemini-4-neon",
                "vendor": "google", "effort": "high", "fallback": None,
            },
            "build": {
                "role": "builder", "harness": "claude-code", "model": "claude-opus-5-5",
                "vendor": "anthropic", "effort": "high",
                "fallback": {
                    "harness": "antigravity", "model": "gemini-4-neon",
                    "vendor": "google", "effort": "high", "fallback": None,
                },
            },
            "check": {
                "role": "checker", "harness": "codex", "model": "gpt-6.1-sol",
                "vendor": "openai", "effort": "high", "fallback": None,
            },
        },
    }
    (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
    (factory / "prices.yml").write_text(
        "schema_version: 1\ncurrency: USD\nunit: per_million_tokens\nas_of: 2026-12-05\nmodels:\n"
        "  claude-opus-5-5: {input: 4.00, cached_input: 0.20, cache_write_input: 5.00, output: 20.00}\n"
        "  gemini-4-neon: {input: 1.25, cached_input: 0.125, output: 10.00}\n",
        encoding="utf-8",
    )

    demo = work / "demo"
    head_sha = _make_git_repo(
        demo,
        origin="https://github.com/acme/demo.git",
        files={"AGENTS.md": "# Demo\n\n## Verifying your work\n\n```sh\npytest -q\n```\n"},
    )
    gh_state = {
        "responses": {
            "user": {"login": "alice"},
            "repos/acme/demo": {
                "default_branch": "main",
                "visibility": "private",
                "private": True,
                "permissions": {"admin": True, "maintain": True, "push": True, "pull": True},
            },
            "repos/acme/demo/commits/main": {"sha": head_sha},
            "repos/acme/demo/collaborators/alice/permission": {"permission": "write"},
        }
    }
    gh_state_file.write_text(json.dumps(gh_state), encoding="utf-8")
    cond_state_file.write_text(json.dumps({"supports_attribution": True, "supports_policy": True, "attr_fail": {}}), encoding="utf-8")

    def set_cond(data: dict) -> None:
        cond_state_file.write_text(json.dumps(data), encoding="utf-8")

    def read_cond_log() -> list[dict]:
        if not cond_log_file.is_file():
            return []
        return [json.loads(ln) for ln in cond_log_file.read_text(encoding="utf-8").splitlines() if ln.strip()]

    def run_cli(*argv: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        env = {**os.environ, **(env_extra or {})}
        return subprocess.run([sys.executable, hq.__file__, *argv], capture_output=True, text=True, env=env)

    return {
        "tmp": tmp_path,
        "bin": bin_dir,
        "work": work,
        "factory": factory,
        "demo": demo,
        "conductor": fake_conductor,
        "jflow": fake_jflow,
        "cond_log": cond_log_file,
        "set_cond": set_cond,
        "read_cond_log": read_cond_log,
        "run": run_cli,
    }


# ---------------------------------------------------------------- Proof Row 1

def test_batch_seven_items_primary_fails_once_and_approved_fallback_dispatches(env_ws):
    """Proof row 1: 7 items probe failing primary once, propose named fallback needing approval, dispatch with per-run guard."""
    factory = env_ws["factory"]
    roster_before = (factory / "roster.yml").read_text(encoding="utf-8")
    items_args = [arg for n in range(1, 8) for arg in ("--item", f"acme/demo#{n}")]

    env_ws["set_cond"]({
        "supports_attribution": True,
        "supports_policy": True,
        "attr_fail": {
            "claude:claude-opus-5-5:high": (
                "its shell drops core.hooksPath from GIT_CONFIG_PARAMETERS, so conductor's commit hook never ran"
            ),
        },
        "runtime_attr_fail": {
            "claude-opus-5-5": "dropped core.hooksPath",
        },
    })

    # 1. Read-only pre-start preview: zero calls, 2 distinct uncached environments, 1..2 real calls.
    prev = env_ws["run"](
        "--root", str(factory), "check", "readiness",
        *items_args, "--attribution-preview", "--batch-id", "batch-7",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert prev.returncode == 0, prev.stdout + prev.stderr
    prev_rep = json.loads(prev.stdout)
    assert env_ws["read_cond_log"]() == []
    pblock = prev_rep["attribution"]["preview"]
    assert pblock["distinct_uncached_environments"] == 2
    assert pblock["cached_zero_call_hits"] == 0
    assert pblock["min_real_calls"] == 1
    assert pblock["worst_case_real_calls"] == 2

    # 2. Authorized measurement across all 7 items.
    meas = env_ws["run"](
        "--root", str(factory), "check", "readiness",
        *items_args, "--measure-attribution", "--authorize-attribution", "--batch-id", "batch-7",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert meas.returncode == 1, meas.stdout + meas.stderr
    rep = json.loads(meas.stdout)
    attr = rep["attribution"]
    assert attr["mode"] == "measured"
    assert attr["probes_executed"] == 2
    assert attr["cache_hits_reused"] == 12

    attr_calls = [c for c in env_ws["read_cond_log"]() if c["kind"] == "attribution"]
    assert len(attr_calls) == 2
    assert [c["cli"] for c in attr_calls] == ["claude", "antigravity"]

    assert len(attr["items"]) == 7
    for idx, item in enumerate(attr["items"], 1):
        assert item["item"] == f"acme/demo#{idx}"
        assert item["status"] == "approval_required"
        assert item["primary_builder"]["seat_id"] == "claude-code/anthropic:claude-opus-5-5:high"
        assert item["proposed_builder"]["seat_id"] == "antigravity/google:gemini-4-neon:high"
        assert item["independent_checker"]["seat_id"] == "codex/openai:gpt-6.1-sol:high"
        assert item["approval_required"] is True
        assert "core.hooksPath" in item["candidates"][0]["reason"]

    # Cache file is private, host-local, and outside every repo and .git.
    cache_path = Path(attr["cache_path"])
    assert cache_path.is_file()
    assert not cache_path.resolve().is_relative_to(factory.resolve())
    assert not cache_path.resolve().is_relative_to(env_ws["demo"].resolve())
    assert stat.S_IMODE(cache_path.stat().st_mode) == 0o600
    assert (factory / "roster.yml").read_text(encoding="utf-8") == roster_before

    # 3. Dispatch with owner-approved named fallback: per-run guard runs on approved builder, never retries primary.
    for issue_num in (1, 2):
        disp = env_ws["run"](
            "--root", str(factory), "conduct", f"acme/demo#{issue_num}",
            "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]),
            "--builder-fallback", "antigravity/google:gemini-4-neon:high",
            "--approve-builder-fallback",
        )
        assert disp.returncode == 0, disp.stdout + disp.stderr

    conduct_calls = [c for c in env_ws["read_cond_log"]() if c["kind"] == "conduct"]
    assert len(conduct_calls) == 2
    for call in conduct_calls:
        assert call["probed"] == [{"vendor": "google", "model": "gemini-4-neon", "effort": "high"}]
        assert call["selected"] == {"vendor": "google", "model": "gemini-4-neon", "effort": "high"}
        assert call["config"]["seats"]["build"]["model"] == "gemini-4-neon"
        assert call["config"]["seats"]["build"]["fallback"] is None
        assert "--selection-policy" in call["argv"]
        assert call["argv"][call["argv"].index("--selection-policy") + 1] == "fallback"
    assert (factory / "roster.yml").read_text(encoding="utf-8") == roster_before


# ---------------------------------------------------------------- Proof Row 2

def test_ordinary_unconfirmed_and_preview_are_readonly_with_cost_and_unknown_rates(env_ws):
    """Proof row 2: zero calls/writes for ordinary, unconfirmed, and preview; priced rates + unknown (never $0) + cached hits."""
    factory = env_ws["factory"]
    demo = env_ws["demo"]
    state_home = Path(os.environ["XDG_STATE_HOME"])
    cache_home = Path(os.environ["XDG_CACHE_HOME"])

    # Remove gemini-4-neon from prices.yml so we have one priced model and one unpriced model.
    (factory / "prices.yml").write_text(
        "schema_version: 1\ncurrency: USD\nunit: per_million_tokens\nas_of: 2026-12-05\nmodels:\n"
        "  claude-opus-5-5: {input: 4.00, cached_input: 0.20, cache_write_input: 5.00, output: 20.00}\n",
        encoding="utf-8",
    )

    sentinel_ran = env_ws["tmp"] / "sentinel-conductor-ran"
    sentinel = _make_executable(
        env_ws["tmp"] / "sentinel-conductor.py",
        f"#!{sys.executable}\nfrom pathlib import Path\nPath({str(sentinel_ran)!r}).write_text('ran')\n",
    )
    env_extra = {"HQ_CONDUCTOR": str(sentinel)}

    before = {
        "factory": _snapshot_tree(factory),
        "demo": _snapshot_tree(demo),
        "state": _snapshot_tree(state_home),
        "cache": _snapshot_tree(cache_home),
    }

    # 1. Ordinary readiness
    r_ord = env_ws["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--json", env_extra=env_extra)
    assert r_ord.returncode == 0, r_ord.stdout + r_ord.stderr
    assert "attribution" not in json.loads(r_ord.stdout)

    # 2. Unconfirmed --measure-attribution (no --authorize-attribution) -> exit 2, zero calls, zero writes.
    r_unconf = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--json", env_extra=env_extra,
    )
    assert r_unconf.returncode == 2, r_unconf.stdout + r_unconf.stderr
    unconf_rep = json.loads(r_unconf.stdout)
    assert unconf_rep["authorization_required"] is True
    assert unconf_rep["attribution"]["authorized"] is False
    assert unconf_rep["attribution"]["probes_executed"] == 0

    # 3. Preview (JSON and human text) -> exit 0, priced model has dated rates, unpriced model has 'unknown' (never $0).
    r_prev_json = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--attribution-preview", "--json", env_extra=env_extra,
    )
    r_prev_text = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--attribution-preview", env_extra=env_extra,
    )
    assert r_prev_json.returncode == 0 and r_prev_text.returncode == 0

    assert not sentinel_ran.exists()
    assert _snapshot_tree(factory) == before["factory"]
    assert _snapshot_tree(demo) == before["demo"]
    assert _snapshot_tree(state_home) == before["state"]
    assert _snapshot_tree(cache_home) == before["cache"]

    prev_rep = json.loads(r_prev_json.stdout)
    pblock = prev_rep["attribution"]["preview"]
    assert pblock["distinct_uncached_environments"] == 2
    assert pblock["cached_zero_call_hits"] == 0
    assert pblock["min_real_calls"] == 1
    assert pblock["worst_case_real_calls"] == 2
    assert pblock["prices_as_of"] == "2026-12-05"

    by_model = {e["model"]: e for e in pblock["environments"]}
    assert by_model["claude-opus-5-5"]["pays_from"] == "Claude Max subscription"
    assert by_model["claude-opus-5-5"]["route"] == "hosted"
    assert by_model["claude-opus-5-5"]["pricing"]["known"] is True
    assert by_model["claude-opus-5-5"]["pricing"]["as_of"] == "2026-12-05"
    assert by_model["claude-opus-5-5"]["pricing"]["rates"]["input"] == 4.0
    assert by_model["gemini-4-neon"]["pays_from"] == "Google AI subscription"
    assert by_model["gemini-4-neon"]["pricing"]["known"] is False
    assert by_model["gemini-4-neon"]["pricing"]["rates"] == "unknown"

    assert "Claude Max subscription" in r_prev_text.stdout
    assert "Google AI subscription" in r_prev_text.stdout
    assert "as_of 2026-12-05" in r_prev_text.stdout
    assert "rates: unknown" in r_prev_text.stdout
    assert "$0.00" not in r_prev_text.stdout
    gem_idx = r_prev_text.stdout.index("gemini-4-neon")
    gem_block = r_prev_text.stdout[gem_idx : gem_idx + 200]
    assert "rates: unknown" in gem_block and "$0" not in gem_block

    # 3b. Missing prices.yml -> every model reports 'unknown' (never $0) with zero writes/calls.
    (factory / "prices.yml").unlink()
    r_no_prices = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--attribution-preview", "--json", env_extra=env_extra,
    )
    assert r_no_prices.returncode == 0 and not sentinel_ran.exists()
    np_envs = json.loads(r_no_prices.stdout)["attribution"]["preview"]["environments"]
    assert np_envs and all(e["pricing"]["known"] is False and e["pricing"]["rates"] == "unknown" for e in np_envs)

    # 4. Cached zero-call hits appear in subsequent preview after one authorized batch run (still zero calls/writes on preview).
    env_ws["set_cond"]({"supports_attribution": True, "supports_policy": True, "attr_fail": {"claude": "hook dropped"}})
    auth = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "cached-prev",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert auth.returncode == 1
    before_calls = len(env_ws["read_cond_log"]())
    snap_state_after_auth = _snapshot_tree(state_home)
    r_cached_prev = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--attribution-preview", "--batch-id", "cached-prev",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert r_cached_prev.returncode == 0
    assert len(env_ws["read_cond_log"]()) == before_calls
    assert _snapshot_tree(state_home) == snap_state_after_auth
    cp = json.loads(r_cached_prev.stdout)["attribution"]["preview"]
    assert cp["cached_zero_call_hits"] == 2
    assert cp["min_real_calls"] == 0
    assert cp["worst_case_real_calls"] == 0


# ---------------------------------------------------------------- Proof Row 3

def test_standalone_disposable_repo_and_fail_closed_tool_and_policy(env_ws):
    """Proof row 3: standalone measurement uses removed disposable Git repo; missing --attribution and hosted_agents: false fail closed with zero calls."""
    factory = env_ws["factory"]
    demo = env_ws["demo"]
    demo_before = _snapshot_tree(demo)

    # A. Allowed standalone measurement runs --attribution in a disposable Git repo removed on exit.
    res_ok = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "standalone-1",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert res_ok.returncode == 0, res_ok.stdout + res_ok.stderr
    rep_ok = json.loads(res_ok.stdout)
    assert rep_ok["ok"] is True
    assert rep_ok["attribution"]["probes_executed"] == 1
    assert rep_ok["attribution"]["items"][0]["status"] == "ready"

    [call] = [c for c in env_ws["read_cond_log"]() if c["kind"] == "attribution"]
    probe_repo = Path(call["repo"])
    assert call["is_git"] is True
    assert not probe_repo.exists()
    assert not probe_repo.resolve(strict=False).is_relative_to(factory.resolve())
    assert not probe_repo.resolve(strict=False).is_relative_to(demo.resolve())
    assert _snapshot_tree(demo) == demo_before

    # B. Fake Conductor omitting --attribution fails closed with zero probe calls.
    env_ws["set_cond"]({"supports_attribution": False, "supports_policy": True})
    before_count = len(env_ws["read_cond_log"]())
    res_no_flag = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "standalone-no-flag",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert res_no_flag.returncode == 1
    rep_nf = json.loads(res_no_flag.stdout)
    assert rep_nf["attribution"]["probes_executed"] == 0
    assert rep_nf["attribution"]["tool_support"]["supports_attribution"] is False
    assert len(env_ws["read_cond_log"]()) == before_count

    # C. Hosted candidates under hosted_agents: false fail closed with zero probe calls.
    env_ws["set_cond"]({"supports_attribution": True, "supports_policy": True})
    cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
    cfg["hosted_agents"] = False
    (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    res_denied = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "standalone-denied",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert res_denied.returncode == 1
    rep_den = json.loads(res_denied.stdout)
    assert rep_den["attribution"]["probes_executed"] == 0
    assert rep_den["attribution"]["items"][0]["status"] == "hold"
    assert all(c["attribution_status"] == "denied" for c in rep_den["attribution"]["items"][0]["candidates"])
    assert len(env_ws["read_cond_log"]()) == before_count


# ---------------------------------------------------------------- Proof Row 4

def test_fingerprint_invalidation_across_every_environment_dimension(env_ws):
    """Proof row 4: unchanged environment reuses cached failure; changing each fingerprinted value re-probes."""
    factory = env_ws["factory"]
    # Single primary candidate (no fallback) so each probe run is cleanly 1 call when uncached, 0 when cached.
    roster = yaml.safe_load((factory / "roster.yml").read_text(encoding="utf-8"))
    roster["seats"]["build"]["fallback"] = None
    (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")

    cond_cfg_path = env_ws["tmp"] / "conductor-config.json"
    cond_cfg = {
        "schema_version": 1,
        "transport": "acp",
        "clis": {"anthropic": "claude", "openai": "codex", "google": "antigravity"},
        "sandbox": {"enabled": True, "allowed_hosts": ["api.anthropic.com"]},
        "routes": {},
    }
    cond_cfg_path.write_text(json.dumps(cond_cfg), encoding="utf-8")
    env_ws["set_cond"]({
        "supports_attribution": True,
        "supports_policy": True,
        "attr_fail": {"claude": "dropped core.hooksPath", "copilot": "dropped core.hooksPath"},
    })

    def run_measure(env_extra: dict[str, str] | None = None) -> tuple[dict, int]:
        before = len(env_ws["read_cond_log"]())
        res = env_ws["run"](
            "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
            "--measure-attribution", "--authorize-attribution", "--batch-id", "fp-batch",
            "--conductor", str(env_ws["conductor"]), "--config", str(cond_cfg_path),
            "--jflow", str(env_ws["jflow"]), "--json",
            env_extra=env_extra,
        )
        rep = json.loads(res.stdout)
        new_calls = len(env_ws["read_cond_log"]()) - before
        return rep, new_calls

    seen_fps: set[str] = set()

    def assert_new_probe(label: str, env_extra: dict[str, str] | None = None) -> str:
        rep, calls = run_measure(env_extra=env_extra)
        fp = rep["attribution"]["items"][0]["primary_builder"]["fingerprint"]
        assert calls == 1, f"{label}: expected 1 new probe call, got {calls}"
        assert fp not in seen_fps, f"{label}: expected new fingerprint"
        seen_fps.add(fp)
        return fp

    # Initial cached failure + repeat unchanged -> 0 new probe calls.
    fp0 = assert_new_probe("initial")
    rep_repeat, repeat_calls = run_measure()
    assert repeat_calls == 0
    assert rep_repeat["attribution"]["items"][0]["primary_builder"]["fingerprint"] == fp0
    assert rep_repeat["attribution"]["cache_hits_reused"] == 1

    # 1. Client binary change
    _make_executable(env_ws["bin"] / "claude-agent-acp", "#!/bin/sh\necho claude-agent-acp-v2\n")
    assert_new_probe("client binary")

    # 2. Dispatched adapter change (Conductor clis.anthropic: claude -> copilot)
    cond_cfg["clis"]["anthropic"] = "copilot"
    cond_cfg_path.write_text(json.dumps(cond_cfg), encoding="utf-8")
    assert_new_probe("adapter")

    # Restore clis.anthropic = claude for subsequent changes
    cond_cfg["clis"]["anthropic"] = "claude"
    cond_cfg_path.write_text(json.dumps(cond_cfg), encoding="utf-8")

    # 3. Model change & Effort change
    roster["seats"]["build"]["model"] = "claude-sonnet-5-5"
    (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
    assert_new_probe("model")

    roster["seats"]["build"]["effort"] = "medium"
    (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
    assert_new_probe("effort")

    # 4. Conductor transport change (acp -> headless)
    cond_cfg["transport"] = "headless"
    cond_cfg_path.write_text(json.dumps(cond_cfg), encoding="utf-8")
    assert_new_probe("transport")

    # 5. Sandbox / policy route change
    cond_cfg["sandbox"]["allowed_hosts"] = ["api.anthropic.com", "proxy.internal"]
    cond_cfg_path.write_text(json.dumps(cond_cfg), encoding="utf-8")
    assert_new_probe("sandbox")

    class _OkHandler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), _OkHandler)
    port = server.server_address[1]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    try:
        endpoint = f"http://127.0.0.1:{port}"
        cond_cfg["routes"] = {
            "anthropic": {
                "local_only": True,
                "cli": "claude",
                "endpoint": endpoint,
                "endpoint_env": "ANTHROPIC_BASE_URL",
            },
            "openai": {
                "local_only": True,
                "cli": "codex",
                "endpoint": endpoint,
            },
        }
        cond_cfg_path.write_text(json.dumps(cond_cfg), encoding="utf-8")
        cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
        cfg["hosted_agents"] = False
        (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        assert_new_probe("policy/local route")
    finally:
        server.shutdown()
        server.server_close()

    # Restore hosted_agents: true for remaining checks
    cfg["hosted_agents"] = True
    (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    cond_cfg["routes"] = {}
    cond_cfg_path.write_text(json.dumps(cond_cfg), encoding="utf-8")

    # 6. Relevant Conductor config & Git config change
    cond_cfg["sandbox"]["allow_write"] = ["/tmp/extra"]
    cond_cfg_path.write_text(json.dumps(cond_cfg), encoding="utf-8")
    assert_new_probe("conductor config")

    custom_gitconfig = env_ws["tmp"] / "custom.gitconfig"
    custom_gitconfig.write_text("[core]\n\thooksPath = /tmp/custom-hooks\n", encoding="utf-8")
    assert_new_probe("git config", env_extra={"GIT_CONFIG_GLOBAL": str(custom_gitconfig)})

    # 7. Conductor tool revision & Git tool revision change
    env_ws["conductor"].write_text(
        env_ws["conductor"].read_text(encoding="utf-8") + "\n# rev-bump-2\n", encoding="utf-8",
    )
    assert_new_probe("conductor revision")

    real_git = subprocess.run(["which", "git"], check=True, capture_output=True, text=True).stdout.strip()
    _make_executable(
        env_ws["bin"] / "git",
        f"#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'git version 2.99.99-custom'; exit 0; fi\nexec {real_git} \"$@\"\n",
    )
    # Also simulate that the new git revision fixes attribution so the candidate is reconsidered and now passes!
    env_ws["set_cond"]({"supports_attribution": True, "supports_policy": True, "attr_fail": {}})
    rep_fixed, calls_fixed = run_measure()
    assert calls_fixed == 1
    assert rep_fixed["ok"] is True
    assert rep_fixed["attribution"]["items"][0]["status"] == "ready"


# ---------------------------------------------------------------- Proof Row 5

def test_holds_without_eligible_builder_or_checker_and_rejects_unapproved_or_invalid_overrides(env_ws):
    """Proof row 5: all-fail and vendor-colliding fallback hold; conduct rejects unapproved, unconfigured, or policy-violating overrides and never auto-switches."""
    factory = env_ws["factory"]

    # A. All candidates fail attribution -> held with clear remedy.
    env_ws["set_cond"]({
        "supports_attribution": True,
        "supports_policy": True,
        "attr_fail": {"claude": "hook dropped", "antigravity": "sandbox denied"},
    })
    r_all_fail = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "hold-all",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert r_all_fail.returncode == 1
    item_all = json.loads(r_all_fail.stdout)["attribution"]["items"][0]
    assert item_all["status"] == "hold"
    assert item_all["proposed_builder"] is None
    assert item_all["remedy"]

    # B. Passing fallback shares checker's vendor (openai) under different_vendors: true -> held, NOT proposed.
    roster = yaml.safe_load((factory / "roster.yml").read_text(encoding="utf-8"))
    roster["seats"]["build"]["fallback"] = {
        "harness": "codex", "model": "gpt-6-astra", "vendor": "openai", "effort": "high", "fallback": None,
    }
    (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
    env_ws["set_cond"]({"supports_attribution": True, "supports_policy": True, "attr_fail": {"claude": "hook dropped"}})

    r_same_v = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "hold-vendor",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert r_same_v.returncode == 1
    item_sv = json.loads(r_same_v.stdout)["attribution"]["items"][0]
    assert item_sv["status"] == "hold"
    assert item_sv["proposed_builder"] is None
    assert "different_vendors" in item_sv["hold_reason"]

    # Even with explicit approval, conduct rejects the vendor-colliding fallback before creating a worktree.
    calls_before = len(env_ws["read_cond_log"]())
    r_cond_sv = env_ws["run"](
        "--root", str(factory), "conduct", "acme/demo#51",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]),
        "--builder-fallback", "codex/openai:gpt-6-astra:high", "--approve-builder-fallback",
    )
    assert r_cond_sv.returncode == 1
    assert "independent checker" in r_cond_sv.stderr
    assert len(env_ws["read_cond_log"]()) == calls_before

    # C. Restore valid antigravity fallback; cache failure on primary + pass on fallback.
    roster["seats"]["build"]["fallback"] = {
        "harness": "antigravity", "model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None,
    }
    (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
    assert env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "no-auto-switch",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]),
    ).returncode == 1

    # Ordinary `hq conduct` NEVER auto-switches builders from cached results!
    env_ws["set_cond"]({"supports_attribution": True, "supports_policy": True, "runtime_attr_fail": {}})
    r_auto = env_ws["run"](
        "--root", str(factory), "conduct", "acme/demo#52",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]),
    )
    assert r_auto.returncode == 0, r_auto.stderr
    last_conduct = [c for c in env_ws["read_cond_log"]() if c["kind"] == "conduct"][-1]
    assert last_conduct["config"]["seats"]["build"]["model"] == "claude-opus-5-5"

    # D. Unapproved `--builder-fallback` (missing `--approve-builder-fallback`) is rejected.
    calls_before = len(env_ws["read_cond_log"]())
    r_unapp = env_ws["run"](
        "--root", str(factory), "conduct", "acme/demo#53",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]),
        "--builder-fallback", "antigravity/google:gemini-4-neon:high",
    )
    assert r_unapp.returncode == 1
    assert "--approve-builder-fallback" in r_unapp.stderr
    assert len(env_ws["read_cond_log"]()) == calls_before

    # D2. Approved `--builder-fallback --dry-run` evaluates cleanly read-only without launching Conductor.
    r_dry = env_ws["run"](
        "--root", str(factory), "conduct", "acme/demo#53", "--dry-run", "--json",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]),
        "--builder-fallback", "antigravity/google:gemini-4-neon:high",
        "--approve-builder-fallback",
    )
    assert r_dry.returncode == 0, r_dry.stdout + r_dry.stderr
    dry_ev = json.loads(r_dry.stdout)
    assert dry_ev["allowed"] is True
    assert dry_ev["approved_builder_fallback"]["seat_id"] == "antigravity/google:gemini-4-neon:high"
    assert len(env_ws["read_cond_log"]()) == calls_before

    # E. Unconfigured builder override is rejected.
    r_unconf = env_ws["run"](
        "--root", str(factory), "conduct", "acme/demo#54",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]),
        "--builder-fallback", "claude-code/anthropic:claude-sonnet-5-5:medium", "--approve-builder-fallback",
    )
    assert r_unconf.returncode == 1
    assert "unconfigured" in r_unconf.stderr
    assert len(env_ws["read_cond_log"]()) == calls_before

    # F. Policy-violating override (hosted fallback under hosted_agents: false) is rejected.
    cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
    cfg["hosted_agents"] = False
    (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    r_pol = env_ws["run"](
        "--root", str(factory), "conduct", "acme/demo#55",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]),
        "--builder-fallback", "antigravity/google:gemini-4-neon:high", "--approve-builder-fallback",
    )
    assert r_pol.returncode == 1
    assert "policy denied" in r_pol.stderr.lower() or "hosted" in r_pol.stderr.lower()
    assert len(env_ws["read_cond_log"]()) == calls_before


# ---------------------------------------------------------------- Proof Row 6

def test_runtime_attribution_failure_chain_and_secret_redaction(env_ws):
    """Proof row 6: runtime failure stops or uses only remaining approved fallback; zero secrets in stdout, stderr, or cache."""
    factory = env_ws["factory"]

    cond_cfg_path = env_ws["tmp"] / "secret-cond-config.json"
    cond_cfg_path.write_text(json.dumps({
        "schema_version": 1,
        "transport": "acp",
        "clis": {"anthropic": "claude", "openai": "codex", "google": "antigravity"},
        "routes": {
            "anthropic": {
                "local_only": False,
                "cli": "claude",
                "env": {"CUSTOM_API_TOKEN": SECRET_CFG_ENV},
            },
        },
    }), encoding="utf-8")

    # A. Readiness probe with synthetic tokens in fake Conductor stderr and config env -> redacted in outputs & cache.
    env_ws["set_cond"]({
        "supports_attribution": True,
        "supports_policy": True,
        "attr_fail": {
            "claude": f"dropped hook with {SECRET_GHP} {SECRET_ANT} {SECRET_BEARER} {SECRET_CFG_ENV}",
        },
        "stderr_secret": f"stderr leak {SECRET_GHP} {SECRET_CFG_ENV}",
    })
    r_meas_json = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "redact-batch",
        "--conductor", str(env_ws["conductor"]), "--config", str(cond_cfg_path),
        "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert r_meas_json.returncode == 1
    rep = json.loads(r_meas_json.stdout)
    cache_text = Path(rep["attribution"]["cache_path"]).read_text(encoding="utf-8")
    for secret in (SECRET_GHP, SECRET_ANT, SECRET_BEARER, SECRET_CFG_ENV):
        assert secret not in r_meas_json.stdout
        assert secret not in r_meas_json.stderr
        assert secret not in cache_text

    # B. Runtime attribution failure on approved fallback with NO further fallback -> stops (exit 1), secrets redacted.
    env_ws["set_cond"]({
        "supports_attribution": True,
        "supports_policy": True,
        "runtime_attr_fail": {
            "gemini-4-neon": f"runtime hook dropped {SECRET_GHP} {SECRET_ANT}",
        },
        "runtime_stderr": f"leaked {SECRET_BEARER} and {SECRET_CFG_ENV}",
    })
    r_stop = env_ws["run"](
        "--root", str(factory), "conduct", "acme/demo#61",
        "--conductor", str(env_ws["conductor"]), "--config", str(cond_cfg_path),
        "--jflow", str(env_ws["jflow"]),
        "--builder-fallback", "antigravity/google:gemini-4-neon:high",
        "--approve-builder-fallback",
    )
    assert r_stop.returncode == 1
    for secret in (SECRET_GHP, SECRET_ANT, SECRET_BEARER, SECRET_CFG_ENV):
        assert secret not in r_stop.stdout
        assert secret not in r_stop.stderr
    assert "[redacted]" in r_stop.stderr
    stop_call = [c for c in env_ws["read_cond_log"]() if c["kind"] == "conduct"][-1]
    assert stop_call["probed"] == [{"vendor": "google", "model": "gemini-4-neon", "effort": "high"}]
    assert stop_call["selected"] is None

    # C. Runtime attribution failure on approved fallback WITH a second named fallback -> follows ONLY next approved fallback.
    roster = yaml.safe_load((factory / "roster.yml").read_text(encoding="utf-8"))
    roster["seats"]["build"]["fallback"]["fallback"] = {
        "harness": "copilot-cli", "model": "claude-sonnet-5-5",
        "vendor": "anthropic", "effort": "medium", "fallback": None,
    }
    (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")

    r_next = env_ws["run"](
        "--root", str(factory), "conduct", "acme/demo#62",
        "--conductor", str(env_ws["conductor"]), "--config", str(cond_cfg_path),
        "--jflow", str(env_ws["jflow"]),
        "--builder-fallback", "antigravity/google:gemini-4-neon:high",
        "--approve-builder-fallback",
    )
    assert r_next.returncode == 0, r_next.stdout + r_next.stderr
    for secret in (SECRET_GHP, SECRET_ANT, SECRET_BEARER, SECRET_CFG_ENV):
        assert secret not in r_next.stdout
        assert secret not in r_next.stderr
    next_call = [c for c in env_ws["read_cond_log"]() if c["kind"] == "conduct"][-1]
    assert next_call["probed"] == [
        {"vendor": "google", "model": "gemini-4-neon", "effort": "high"},
        {"vendor": "anthropic", "model": "claude-sonnet-5-5", "effort": "medium"},
    ]
    assert next_call["selected"] == {"vendor": "anthropic", "model": "claude-sonnet-5-5", "effort": "medium"}
    # Failed primary claude-opus-5-5 was never retried.
    assert all(p["model"] != "claude-opus-5-5" for p in next_call["probed"])


# ---------------------------------------------------------------- Check-1 defect regressions

def test_repo_sandbox_override_applied_to_disposable_probe(env_ws):
    """Check-1 defect 1: sandbox.repos.<target> overrides apply to the disposable probe repo config."""
    factory = env_ws["factory"]
    cfg_path = env_ws["tmp"] / "repo-sandbox.json"
    cfg_path.write_text(json.dumps({
        "schema_version": 1,
        "sandbox": {
            "enabled": True,
            "allowed_hosts": ["global.example.invalid"],
            "repos": {
                "demo": {"allowed_hosts": ["repo-only.example.invalid"]},
                "unrelated": {"allowed_hosts": ["other.example.invalid"]},
            },
        },
    }), encoding="utf-8")

    res = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "defect-1",
        "--conductor", str(env_ws["conductor"]), "--config", str(cfg_path),
        "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert res.returncode == 0, res.stdout + res.stderr
    [call] = [c for c in env_ws["read_cond_log"]() if c["kind"] == "attribution"]
    probe_repo_name = Path(call["repo"]).name
    probe_sb = call["config_data"]["sandbox"]
    assert probe_sb["allowed_hosts"] == ["global.example.invalid"]
    assert probe_repo_name in probe_sb["repos"]
    assert probe_sb["repos"][probe_repo_name]["allowed_hosts"] == ["repo-only.example.invalid"]
    assert "unrelated" not in probe_sb["repos"]


def test_dispatched_adapter_drives_probe_fingerprint_and_local_eligibility(env_ws):
    """Check-1 defect 2: copilot-cli/anthropic seat probes, fingerprints, and validates dispatched clis.anthropic=claude."""
    factory = env_ws["factory"]
    roster_path = factory / "roster.yml"
    roster = yaml.safe_load(roster_path.read_text(encoding="utf-8"))
    roster["seats"]["build"]["harness"] = "copilot-cli"
    roster["seats"]["build"]["fallback"] = None
    roster_path.write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")

    env_ws["set_cond"]({"supports_attribution": True, "supports_policy": True, "attr_fail": {"claude": "dropped hook"}})
    first = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "defect-2",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert first.returncode == 1
    first_rep = json.loads(first.stdout)
    assert first_rep["attribution"]["items"][0]["status"] == "hold"
    [call] = [c for c in env_ws["read_cond_log"]() if c["kind"] == "attribution"]
    assert call["cli"] == "claude"

    # Upgrading claude-agent-acp (the dispatched runtime binary) invalidates the cache and re-probes.
    env_ws["set_cond"]({"supports_attribution": True, "supports_policy": True, "attr_fail": {}})
    acp_bin = env_ws["bin"] / "claude-agent-acp"
    acp_bin.write_text(acp_bin.read_text(encoding="utf-8") + "# upgraded\n", encoding="utf-8")
    second = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "defect-2",
        "--conductor", str(env_ws["conductor"]), "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert second.returncode == 0, second.stdout + second.stderr
    second_rep = json.loads(second.stdout)
    assert second_rep["attribution"]["probes_executed"] == 1
    assert second_rep["attribution"]["items"][0]["status"] == "ready"


def test_local_only_vendor_route_preserved_in_probe_config(env_ws):
    """Check-1 defect 3: under hosted_agents=false, routes.anthropic is aliased to routes.claude for Conductor.measure."""
    factory = env_ws["factory"]

    class _OkHandler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), _OkHandler)
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_port}"
        cfg_path = env_ws["tmp"] / "local-only.json"
        cfg_path.write_text(json.dumps({
            "schema_version": 1,
            "routes": {
                "anthropic": {
                    "local_only": True,
                    "cli": "claude",
                    "endpoint": endpoint,
                    "endpoint_env": "ANTHROPIC_BASE_URL",
                },
                "openai": {
                    "local_only": True,
                    "cli": "codex",
                    "endpoint": endpoint,
                },
            },
        }), encoding="utf-8")
        hq_cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
        hq_cfg["hosted_agents"] = False
        (factory / "hq.yml").write_text(yaml.safe_dump(hq_cfg, sort_keys=False), encoding="utf-8")
        roster = yaml.safe_load((factory / "roster.yml").read_text(encoding="utf-8"))
        roster["seats"]["build"]["fallback"] = None
        (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")

        res = env_ws["run"](
            "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
            "--measure-attribution", "--authorize-attribution", "--batch-id", "defect-3",
            "--conductor", str(env_ws["conductor"]), "--config", str(cfg_path),
            "--jflow", str(env_ws["jflow"]), "--json",
        )
        assert res.returncode == 0, res.stdout + res.stderr
        [call] = [c for c in env_ws["read_cond_log"]() if c["kind"] == "attribution"]
        probe_cfg = call["config_data"]
        assert probe_cfg["routes"]["claude"]["local_only"] is True
        assert probe_cfg["routes"]["claude"]["endpoint"] == endpoint
        assert probe_cfg["routes"]["claude"]["endpoint_env"] == "ANTHROPIC_BASE_URL"
        assert probe_cfg["clis"]["claude"] == "claude"
    finally:
        server.shutdown()
        server.server_close()


def test_config_override_replaces_default_sandbox_repos_map(env_ws):
    """Check-2 defect 1: explicit --config sandbox.repos={} replaces default config's sandbox.repos map."""
    factory = env_ws["factory"]
    install = env_ws["tmp"] / "cond-install"
    scripts = install / "scripts"
    scripts.mkdir(parents=True)
    (install / "config.json").write_text(json.dumps({
        "schema_version": 1,
        "transport": "acp",
        "clis": {"anthropic": "claude", "openai": "codex", "google": "antigravity"},
        "sandbox": {
            "enabled": True,
            "allowed_hosts": [],
            "allow_write": [],
            "deny_read": [],
            "allow_unix_sockets": [],
            "allow_local_unix_sockets": False,
            "repos": {"demo": {"allowed_hosts": ["old.example.invalid"]}},
        },
        "routes": {},
    }), encoding="utf-8")
    fake = scripts / "conductor.py"
    fake.write_text(env_ws["conductor"].read_text(encoding="utf-8"), encoding="utf-8")
    fake.chmod(0o755)
    (scripts / "conductor-state.json").write_text(
        (env_ws["tmp"] / "conductor-state.json").read_text(encoding="utf-8"), encoding="utf-8",
    )

    override = env_ws["tmp"] / "clear-repos.json"
    override.write_text(json.dumps({"schema_version": 1, "sandbox": {"repos": {}}}), encoding="utf-8")

    res = env_ws["run"](
        "--root", str(factory), "check", "readiness", "--repo", "acme/demo",
        "--measure-attribution", "--authorize-attribution", "--batch-id", "defect-2-1",
        "--conductor", str(fake), "--config", str(override),
        "--jflow", str(env_ws["jflow"]), "--json",
    )
    assert res.returncode == 0, res.stdout + res.stderr
    [call] = [c for c in env_ws["read_cond_log"]() if c["kind"] == "attribution"]
    assert call["config_data"]["sandbox"]["repos"] == {}
