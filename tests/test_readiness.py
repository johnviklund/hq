"""Tests for `hq check readiness` (#314)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml

SECRET_GHP = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
SECRET_ANT = "sk-ant-" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6"
SECRET_BEARER = "Bearer " + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"

GH_STUB = """import json, os, sys
from pathlib import Path

log_path = os.environ.get("STUB_GH_LOG")
if log_path:
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(sys.argv[1:]) + "\\n")

state = json.loads(Path(os.environ["STUB_GH_STATE"]).read_text(encoding="utf-8"))
if state.get("fail_all"):
    sys.stderr.write(state["fail_all"] + "\\n")
    sys.exit(1)

args = sys.argv[1:]
if not args or args[0] != "api":
    sys.stderr.write(f"unsupported gh command: {args}\\n")
    sys.exit(1)

# Collect endpoint (first positional arg after api flags)
endpoint = None
paginate = "--paginate" in args
slurp = "--slurp" in args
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
    entry = responses[endpoint]
    if isinstance(entry, dict) and "__error__" in entry:
        sys.stderr.write(entry["__error__"] + "\\n")
        sys.exit(int(entry.get("__code__", 1)))
    if slurp and paginate:
        print(json.dumps([entry]))
    else:
        print(json.dumps(entry))
    sys.exit(0)

sys.stderr.write(f"unexpected gh api endpoint: {endpoint}\\n")
sys.exit(1)
"""


def _git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(path), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _make_git_repo(path: Path, origin: str | None = None, files: dict[str, str] | None = None) -> str:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.name", "Test")
    _git(path, "config", "user.email", "test@example.com")
    if origin:
        _git(path, "remote", "add", "origin", origin)
    for rel, content in (files or {"README.md": "# Demo\n"}).items():
        fp = path / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-qm", "init")
    return _git(path, "rev-parse", "HEAD")


def _snapshot_tree(root: Path) -> dict[str, tuple[str, int, bytes | None]]:
    """Snapshot relative paths, types, mtimes_ns, and file bytes without touching anything."""
    snap: dict[str, tuple[str, int, bytes | None]] = {}
    if not root.exists():
        return snap
    for cur, dirs, files in os.walk(root):
        dirs.sort()
        files.sort()
        cur_p = Path(cur)
        for name in dirs:
            p = cur_p / name
            rel = p.relative_to(root).as_posix()
            st = p.lstat()
            snap[rel + "/"] = ("dir", st.st_mtime_ns, None)
        for name in files:
            p = cur_p / name
            rel = p.relative_to(root).as_posix()
            st = p.lstat()
            data = p.read_bytes() if p.is_file() and not p.is_symlink() else None
            snap[rel] = ("file", st.st_mtime_ns, data)
    return snap


def _make_spec_comments(base_sha: str, *, author: str = "alice", status: str = "ready", valid_proof: bool = True) -> list[dict]:
    proof_row = "| 1 | Works | CLI | Run pytest | Exits 0 | new | red |" if valid_proof else ""
    spec_body = (
        f"<!-- jflow:spec v1 sha={base_sha} -->\n"
        f"# demo-change\n"
        f"Status: {status}\n"
        f"Base: {base_sha}\n"
        f"Serves: Reliable delivery\n\n"
        f"## Proof\n"
        f"| # | Claim | Surface | Check | Pass signal | Kind | Base |\n"
        f"|---|---|---|---|---|---|---|\n"
        f"{proof_row}\n"
    )
    digest = hashlib.sha256(spec_body.replace("\r\n", "\n").encode("utf-8")).hexdigest()
    record_body = (
        f"<!-- jflow:record v1 sha={base_sha} -->\n"
        f"```json\n"
        f'{{"v": 1, "step": "spec", "sha": "{base_sha}", "spec_sha256": "{digest}"}}\n'
        f"```\n"
    )
    return [
        {"id": 101, "created_at": "2026-12-20T10:00:00Z", "user": {"login": author}, "body": spec_body},
        {"id": 102, "created_at": "2026-12-20T10:00:01Z", "user": {"login": author}, "body": record_body},
    ]


@pytest.fixture
def starter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Minimal passing factory + sibling repo `acme/demo` + stub `gh`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh_bin = bin_dir / "gh"
    gh_bin.write_text(f"#!{sys.executable}\n{GH_STUB}", encoding="utf-8")
    gh_bin.chmod(0o755)

    state_file = tmp_path / "gh-state.json"
    gh_log = tmp_path / "gh-calls.jsonl"
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("STUB_GH_STATE", str(state_file))
    monkeypatch.setenv("STUB_GH_LOG", str(gh_log))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))

    work = tmp_path / "work"
    factory = work / "factory"
    assert hq.main(["init", str(factory)]) == 0

    (factory / "PRODUCT.md").write_text(
        "# Demo Factory\n\nBuilds and verifies the acme/demo service cleanly.\n",
        encoding="utf-8",
    )
    cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
    cfg["owners"] = ["alice"]
    cfg["repos"] = ["acme/demo"]
    cfg["brain"] = "brain"
    (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    (factory / ".github" / "CODEOWNERS").write_text(
        "hq.yml @alice\nroster.yml @alice\nrouting.yml @alice\n.github/ @alice\n",
        encoding="utf-8",
    )
    (factory / "brain" / "raw").mkdir(parents=True)
    (factory / "brain" / "wiki").mkdir(parents=True)
    (factory / "brain" / "wiki" / "index.md").write_text("# Index\n", encoding="utf-8")

    (factory / "agents").mkdir()
    (factory / "agents" / "builder.yml").write_text(
        "job: Build changes\nsteps: [spec, build, done]\n",
        encoding="utf-8",
    )
    (factory / "agents" / "checker.yml").write_text(
        "job: Check changes independently\nsteps: [check]\n",
        encoding="utf-8",
    )
    (factory / "harnesses").mkdir()
    (factory / "harnesses" / "claude-code.yml").write_text(
        "name: Claude Code\ncommand: claude\npays_from: Subscription\nwake: [session]\n"
        "models:\n  anthropic: [claude-opus-5-5, claude-sonnet-5]\n",
        encoding="utf-8",
    )
    (factory / "harnesses" / "codex.yml").write_text(
        "name: Codex\ncommand: codex\npays_from: Subscription\nwake: [session]\n"
        "models:\n  openai: [gpt-6.1-sol, gpt-6-astra]\n",
        encoding="utf-8",
    )
    roster = {
        "schema_version": 1,
        "seats": {
            "spec": {
                "role": "builder",
                "harness": "claude-code",
                "model": "claude-opus-5-5",
                "vendor": "anthropic",
                "effort": "high",
                "fallback": None,
            },
            "build": {
                "role": "builder",
                "harness": "claude-code",
                "model": "claude-opus-5-5",
                "vendor": "anthropic",
                "effort": "high",
                "fallback": {
                    "harness": "claude-code",
                    "model": "claude-sonnet-5",
                    "vendor": "anthropic",
                    "effort": "medium",
                    "fallback": None,
                },
            },
            "check": {
                "role": "checker",
                "harness": "codex",
                "model": "gpt-6.1-sol",
                "vendor": "openai",
                "effort": "high",
                "fallback": {
                    "harness": "codex",
                    "model": "gpt-6-astra",
                    "vendor": "openai",
                    "effort": "high",
                    "fallback": None,
                },
            },
        },
    }
    (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")

    demo = work / "demo"
    head_sha = _make_git_repo(
        demo,
        origin="https://github.com/acme/demo.git",
        files={
            "AGENTS.md": "# Demo\n\n## Verifying your work\n\n```sh\npytest -q\n```\n",
        },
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
    state_file.write_text(json.dumps(gh_state), encoding="utf-8")

    def run_cli(*argv: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        env = {**os.environ, **(env_extra or {})}
        return subprocess.run(
            [sys.executable, hq.__file__, *argv],
            capture_output=True,
            text=True,
            env=env,
        )

    def set_gh(data: dict) -> None:
        state_file.write_text(json.dumps(data), encoding="utf-8")

    return {
        "tmp": tmp_path,
        "work": work,
        "factory": factory,
        "demo": demo,
        "head_sha": head_sha,
        "gh_state": gh_state,
        "gh_log": gh_log,
        "set_gh": set_gh,
        "run": run_cli,
    }


def _checks_by_id(report: dict) -> dict[str, dict]:
    return {c["id"]: c for c in report["checks"]}


# ---------------------------------------------------------------- Proof Row 1 & Row 6

def test_fresh_template_fails_and_minimal_starter_passes(starter, tmp_path):
    """Proof row 1 & row 6: fresh `hq init` passes `hq check all`, fails readiness with gaps; starter passes."""
    fresh = tmp_path / "fresh"
    init_res = starter["run"]("init", str(fresh))
    assert init_res.returncode == 0, init_res.stderr

    # Proof row 6: `hq check all` stays unchanged and green on fresh template.
    all_res = starter["run"]("--root", str(fresh), "check", "all")
    assert all_res.returncode == 0, all_res.stdout + all_res.stderr
    assert "all check passed" in all_res.stdout

    # Fresh template fails readiness and names the exact missing prerequisites.
    rd_res = starter["run"]("check", "readiness", "--root", str(fresh), "--json")
    assert rd_res.returncode == 1
    report = json.loads(rd_res.stdout)
    by_id = _checks_by_id(report)
    assert report["ok"] is False
    for gap in ("product_purpose", "owners", "codeowners", "repo_registration", "roles_and_harnesses", "seats", "brain_isolation"):
        assert by_id[gap]["status"] == "fail", f"expected {gap} to fail on fresh template"
    assert by_id["skills_pin"]["status"] == "not_configured"
    assert report["remedies"]["operator"] and report["remedies"]["human"]

    # Minimal configured starter exits 0 (human text and --json).
    ok_text = starter["run"]("--root", str(starter["factory"]), "check", "readiness", "--repo", "acme/demo")
    assert ok_text.returncode == 0, ok_text.stdout + ok_text.stderr
    assert "readiness (supervised): ready" in ok_text.stdout
    assert "[not configured] skills_pin" in ok_text.stdout

    ok_json = starter["run"]("check", "readiness", "--root", str(starter["factory"]), "--repo", "acme/demo", "--json")
    assert ok_json.returncode == 0
    ok_report = json.loads(ok_json.stdout)
    assert ok_report["ok"] is True
    assert ok_report["counts"]["fail"] == 0
    assert ok_report["counts"]["unknown"] == 0


# ---------------------------------------------------------------- Proof Row 2

@pytest.mark.parametrize(
    "case, expected_id, expected_owner",
    [
        ("remove_repo", "repo_registration", "operator"),
        ("remove_checker", "seats", "operator"),
        ("remove_role", "roles_and_harnesses", "operator"),
        ("remove_owner", "owners", "human"),
        ("remove_gh_write", "gh_permissions", "human"),
    ],
)
def test_single_removals_fail_with_exact_cause_and_remedy(starter, case, expected_id, expected_owner):
    """Proof row 2: removing repo, checker, role, owner, or gh write permission fails with exact remedy."""
    factory = starter["factory"]
    if case == "remove_repo":
        cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
        cfg["repos"] = []
        (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    elif case == "remove_checker":
        roster = yaml.safe_load((factory / "roster.yml").read_text(encoding="utf-8"))
        del roster["seats"]["check"]
        (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
    elif case == "remove_role":
        (factory / "agents" / "checker.yml").unlink()
    elif case == "remove_owner":
        cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
        del cfg["owners"]
        (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    elif case == "remove_gh_write":
        state = json.loads(json.dumps(starter["gh_state"]))
        state["responses"]["repos/acme/demo"]["permissions"] = {"admin": False, "maintain": False, "push": False, "pull": True}
        starter["set_gh"](state)

    res = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--json")
    assert res.returncode == 1
    report = json.loads(res.stdout)
    by_id = _checks_by_id(report)
    assert by_id[expected_id]["status"] == "fail"
    assert by_id[expected_id]["owner"] == expected_owner
    assert by_id[expected_id]["remedy"]
    assert any(r["id"] == expected_id for r in report["remedies"][expected_owner])


# ---------------------------------------------------------------- Proof Row 3

@pytest.mark.parametrize(
    "case, expected_id",
    [
        ("bad_origin", "repo_origin"),
        ("missing_checkout", "repo_checkout"),
        ("hq_mismatch", "hq_policy"),
        ("bad_fallback", "seat_fallbacks"),
        ("same_vendor", "distinct_vendors"),
        ("bad_pin_sha", "skills_pin"),
        ("missing_brain", "brain_isolation"),
        ("public_tracked_brain", "brain_isolation"),
    ],
)
def test_static_config_hq_pin_brain_failures(starter, case, expected_id):
    """Proof row 3: static failure cases fail with exact check id."""
    factory = starter["factory"]
    demo = starter["demo"]
    extra_args: list[str] = []

    if case == "bad_origin":
        _git(demo, "remote", "set-url", "origin", "https://github.com/other/wrong.git")
    elif case == "missing_checkout":
        shutil.rmtree(demo)
    elif case == "hq_mismatch":
        hq_dir = starter["work"] / "other-hq"
        assert hq.main(["org", "init", str(hq_dir), "--name", "other"]) == 0
        _git(hq_dir, "remote", "add", "origin", "https://github.com/other/org-hq.git")
        cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
        cfg["hq"] = "acme/hq"
        (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        extra_args = ["--hq", str(hq_dir)]
    elif case == "bad_fallback":
        roster = yaml.safe_load((factory / "roster.yml").read_text(encoding="utf-8"))
        roster["seats"]["build"]["fallback"]["model"] = "nonexistent-model"
        (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
    elif case == "same_vendor":
        roster = yaml.safe_load((factory / "roster.yml").read_text(encoding="utf-8"))
        roster["seats"]["check"] = {
            "role": "checker",
            "harness": "claude-code",
            "model": "claude-sonnet-5",
            "vendor": "anthropic",
            "effort": "high",
            "fallback": None,
        }
        (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
    elif case == "bad_pin_sha":
        (factory / "skills").mkdir()
        (factory / "skills" / "j-skills.yml").write_text(
            "repo: johnviklund/j-skills\nversion: '1.0'\nref: not-a-40-char-sha\nskills: [jflow]\n",
            encoding="utf-8",
        )
    elif case == "missing_brain":
        shutil.rmtree(factory / "brain")
    elif case == "public_tracked_brain":
        _make_git_repo(factory, origin="https://github.com/acme/factory.git", files={"brain/raw/note.md": "secret\n"})
        state = json.loads(json.dumps(starter["gh_state"]))
        state["responses"]["repos/acme/factory"] = {
            "default_branch": "main",
            "visibility": "public",
            "private": False,
        }
        starter["set_gh"](state)

    res = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--json", *extra_args)
    assert res.returncode == 1
    report = json.loads(res.stdout)
    assert _checks_by_id(report)[expected_id]["status"] == "fail"


def test_proof_doc_missing_with_trap_script_and_standalone_omitted_pin(starter):
    """Proof row 3: missing proof doc fails without running trap script; standalone HQ and omitted pin pass."""
    factory = starter["factory"]
    demo = starter["demo"]

    # Standalone HQ + omitted pin pass (and omitted pin reports not_configured).
    unlisted_hq = starter["work"] / "host-hq"
    assert hq.main(["org", "init", str(unlisted_hq), "--name", "host"]) == 0
    _git(unlisted_hq, "remote", "add", "origin", "https://github.com/host/hq.git")
    res_ok = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--hq", str(unlisted_hq), "--json")
    assert res_ok.returncode == 0
    rep_ok = json.loads(res_ok.stdout)
    assert _checks_by_id(rep_ok)["hq_policy"]["status"] == "pass"
    assert _checks_by_id(rep_ok)["skills_pin"]["status"] == "not_configured"

    # Remove AGENTS.md proof doc and place an executable trap script in the target repo.
    (demo / "AGENTS.md").unlink()
    trap_sentinel = starter["tmp"] / "trap-ran"
    trap_script = demo / "verify.sh"
    trap_script.write_text(f"#!/bin/sh\necho boom > {trap_sentinel}\n", encoding="utf-8")
    trap_script.chmod(0o755)

    res_fail = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--json")
    assert res_fail.returncode == 1
    assert _checks_by_id(json.loads(res_fail.stdout))["proof_surface"]["status"] == "fail"
    assert not trap_sentinel.exists()


# ---------------------------------------------------------------- Proof Row 4

def test_profiles_denials_unknown_and_unattended_issue_gates(starter):
    """Proof row 4: denials fail both; unknown passes supervised & fails unattended; unattended --issue 1 gates work with Wake off."""
    factory = starter["factory"]

    # 1. Unreachable gh -> visible unknown; passes supervised, fails unattended.
    starter["set_gh"]({"fail_all": "dial tcp: network is unreachable"})
    sup_unk = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", "supervised", "--json")
    assert sup_unk.returncode == 0
    sup_rep = json.loads(sup_unk.stdout)
    assert sup_rep["counts"]["unknown"] > 0
    assert _checks_by_id(sup_rep)["gh_permissions"]["status"] == "unknown"

    unatt_unk = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", "unattended", "--json")
    assert unatt_unk.returncode == 1
    assert json.loads(unatt_unk.stdout)["counts"]["unknown"] > 0

    # 2. Confirmed denial -> fails BOTH supervised and unattended.
    starter["set_gh"]({"fail_all": "gh: HTTP 403: Resource not accessible by integration (Forbidden)"})
    for profile in ("supervised", "unattended"):
        den = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", profile, "--json")
        assert den.returncode == 1
        assert _checks_by_id(json.loads(den.stdout))["gh_permissions"]["status"] == "fail"

    # 3. Unverified visibility & stale base fail closed in unattended.
    unverified_vis = json.loads(json.dumps(starter["gh_state"]))
    unverified_vis["responses"]["repos/acme/demo"] = {
        "default_branch": "main",
        "permissions": {"push": True, "pull": True},
    }
    starter["set_gh"](unverified_vis)
    assert starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", "supervised").returncode == 0
    assert starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", "unattended").returncode == 1

    stale_state = json.loads(json.dumps(starter["gh_state"]))
    stale_state["responses"]["repos/acme/demo/commits/main"] = {"sha": "1" * 40}
    starter["set_gh"](stale_state)
    stale_res = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", "unattended", "--json")
    assert stale_res.returncode == 1
    assert _checks_by_id(json.loads(stale_res.stdout))["repo_base"]["status"] == "fail"

    # 4. Unattended --issue 1: unready fails, valid passes with wake.enabled: false (Wake off).
    cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
    cfg["wake"] = {"enabled": False}
    (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    issue_state = json.loads(json.dumps(starter["gh_state"]))
    issue_state["responses"]["repos/acme/demo/issues/1"] = {
        "number": 1,
        "state": "open",
        "title": "Add feature",
        "body": "Body",
        "labels": [{"name": "todo"}],
    }
    issue_state["responses"]["repos/acme/demo/issues/1/comments"] = []
    issue_state["responses"]["repos/acme/demo/pulls"] = []
    starter["set_gh"](issue_state)

    unready = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", "unattended", "--issue", "1", "--json")
    assert unready.returncode == 1
    assert _checks_by_id(json.loads(unready.stdout))["issue_gate"]["status"] == "fail"

    # Make issue 1 fully dispatch-ready (still with wake.enabled: false).
    issue_state["responses"]["repos/acme/demo/issues/1"]["labels"] = [{"name": "ready-for-agent"}]
    issue_state["responses"]["repos/acme/demo/issues/1/comments"] = _make_spec_comments(starter["head_sha"])
    starter["set_gh"](issue_state)

    valid = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", "unattended", "--issue", "1", "--json")
    assert valid.returncode == 0, valid.stdout + valid.stderr
    valid_rep = json.loads(valid.stdout)
    assert valid_rep["ok"] is True
    assert _checks_by_id(valid_rep)["issue_gate"]["status"] == "pass"


# ---------------------------------------------------------------- Proof Row 5

def test_write_free_no_launch_role_split_and_secret_redaction(starter):
    """Proof row 5: zero writes across repo/state/cache, HQ_CONDUCTOR untouched, remedies split, zero secrets leaked."""
    factory = starter["factory"]
    demo = starter["demo"]
    state_home = Path(os.environ["XDG_STATE_HOME"])
    cache_home = Path(os.environ["XDG_CACHE_HOME"])

    # Set sentinel HQ_CONDUCTOR that would create a file if ever launched.
    cond_ran = starter["tmp"] / "conductor-ran"
    sentinel_cond = starter["tmp"] / "fake-conductor.py"
    sentinel_cond.write_text(f"#!/usr/bin/env python3\nfrom pathlib import Path\nPath({str(cond_ran)!r}).write_text('ran')\n", encoding="utf-8")
    sentinel_cond.chmod(0o755)

    # Inject secrets into config (hq.yml comment) and remove PRODUCT.md so both operator & human remedies appear.
    (factory / "PRODUCT.md").unlink()
    hq_yml = (factory / "hq.yml").read_text(encoding="utf-8")
    (factory / "hq.yml").write_text(hq_yml + f"# leaked: {SECRET_GHP}\n# ant: {SECRET_ANT}\n", encoding="utf-8")

    # Inject secret into stub gh stderr.
    starter["set_gh"]({"fail_all": f"HTTP 403 Forbidden: {SECRET_BEARER} token={SECRET_GHP}"})

    before = {
        "factory": _snapshot_tree(factory),
        "demo": _snapshot_tree(demo),
        "state": _snapshot_tree(state_home),
        "cache": _snapshot_tree(cache_home),
    }

    env_extra = {"HQ_CONDUCTOR": str(sentinel_cond)}
    res_text = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", env_extra=env_extra)
    res_json = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--json", env_extra=env_extra)

    assert res_text.returncode == 1 and res_json.returncode == 1
    assert not cond_ran.exists()

    # Zero writes across repo, target checkout, XDG state, and XDG cache.
    assert _snapshot_tree(factory) == before["factory"]
    assert _snapshot_tree(demo) == before["demo"]
    assert _snapshot_tree(state_home) == before["state"]
    assert _snapshot_tree(cache_home) == before["cache"]

    # Every gh call was strictly read-only (`api` GET only).
    calls = [json.loads(line) for line in starter["gh_log"].read_text(encoding="utf-8").splitlines() if line.strip()]
    assert calls
    for argv in calls:
        assert argv[0] == "api"
        assert not any(flag in argv for flag in ("POST", "PUT", "PATCH", "DELETE", "-f", "-F"))

    # Operator and human remedies are separated.
    assert "Operator remedies:" in res_text.stdout
    assert "Human remedies:" in res_text.stdout
    report = json.loads(res_json.stdout)
    assert report["remedies"]["operator"]
    assert report["remedies"]["human"]

    # Zero secrets leaked in text, JSON, or stderr.
    combined = res_text.stdout + res_text.stderr + res_json.stdout + res_json.stderr
    for secret in (SECRET_GHP, SECRET_ANT, SECRET_BEARER):
        assert secret not in combined


# ---------------------------------------------------------------- Check-1 defect regressions

def test_untracked_unignored_brain_handles_denied_and_unknown_factory_visibility(starter):
    """Defect 1 regression: untracked, non-ignored brain in a git factory fails on 403 and stays unknown when unreachable."""
    factory = starter["factory"]
    _make_git_repo(factory, origin="https://github.com/acme/factory.git", files={"README.md": "# Factory\n"})
    # Ensure brain/ is untracked and not gitignored.
    _git(factory, "rm", "-rf", "--cached", "brain")
    (factory / "brain" / "raw" / "note.md").write_text("private\n", encoding="utf-8")

    # HTTP 403 on factory metadata while target repo is healthy -> FAIL in both profiles.
    denied_state = json.loads(json.dumps(starter["gh_state"]))
    denied_state["responses"]["repos/acme/factory"] = {"__error__": "HTTP 403: Forbidden", "__code__": 1}
    starter["set_gh"](denied_state)
    for profile in ("supervised", "unattended"):
        res = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", profile, "--json")
        assert res.returncode == 1
        assert _checks_by_id(json.loads(res.stdout))["brain_isolation"]["status"] == "fail"

    # Unreachable factory metadata while target repo is healthy -> unknown (passes supervised, fails unattended).
    unk_state = json.loads(json.dumps(starter["gh_state"]))
    unk_state["responses"]["repos/acme/factory"] = {"__error__": "dial tcp: network is unreachable", "__code__": 1}
    starter["set_gh"](unk_state)
    sup = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", "supervised", "--json")
    assert sup.returncode == 0
    assert _checks_by_id(json.loads(sup.stdout))["brain_isolation"]["status"] == "unknown"

    unatt = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--profile", "unattended", "--json")
    assert unatt.returncode == 1
    assert _checks_by_id(json.loads(unatt.stdout))["brain_isolation"]["status"] == "unknown"


def test_malformed_roster_repo_seats_and_nested_skills_pin_report_failures_without_traceback(starter):
    """Defect 2 regression: malformed YAML shapes in roster.yml repos.*.seats and skills/j-skills.yml fail cleanly."""
    factory = starter["factory"]
    roster = yaml.safe_load((factory / "roster.yml").read_text(encoding="utf-8"))
    roster["repos"] = {"acme/demo": {"seats": ["check"]}}
    (factory / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")

    (factory / "skills").mkdir(exist_ok=True)
    (factory / "skills" / "j-skills.yml").write_text(
        f"repo: johnviklund/j-skills\nversion: '1.0'\nref: {'a' * 40}\nskills:\n  - [jflow]\n",
        encoding="utf-8",
    )

    res = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--json")
    assert res.returncode == 1
    assert "Traceback" not in res.stderr
    report = json.loads(res.stdout)
    by_id = _checks_by_id(report)
    assert by_id["seats"]["status"] == "fail"
    assert by_id["skills_pin"]["status"] == "fail"
    assert report["remedies"]["operator"]


def test_standalone_factory_ignores_unrelated_host_hq_org_errors(starter):
    """Defect 3 regression: a standalone factory with no hq: is not blocked by an unrelated host HQ's invalid org.yml."""
    factory = starter["factory"]
    host_hq = starter["work"] / "broken-host-hq"
    assert hq.main(["org", "init", str(host_hq), "--name", "host"]) == 0
    org_cfg = yaml.safe_load((host_hq / "org.yml").read_text(encoding="utf-8"))
    org_cfg["name"] = ""
    org_cfg["factories"] = []
    (host_hq / "org.yml").write_text(yaml.safe_dump(org_cfg, sort_keys=False), encoding="utf-8")

    res = starter["run"]("--root", str(factory), "check", "readiness", "--repo", "acme/demo", "--hq", str(host_hq), "--json")
    assert res.returncode == 0, res.stdout + res.stderr
    report = json.loads(res.stdout)
    assert report["ok"] is True
    assert _checks_by_id(report)["hq_policy"]["status"] == "pass"

