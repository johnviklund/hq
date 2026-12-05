"""roster.yml, agents/ and harnesses/: `hq check seats` and `hq seats sync`."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml
from conftest import copy_roster

REPO = Path(__file__).resolve().parent.parent
JFLOW = Path.home() / ".claude" / "skills" / "jflow" / "scripts" / "jflow.py"
OVERRIDE = {"role": "builder", "harness": "antigravity", "model": "gemini-4-neon", "vendor": "google",
            "effort": "high", "fallback": None, "reason": "this repo's builds run where only Antigravity is logged in"}


def run(*args, cwd=None):
    env = {k: v for k, v in os.environ.items() if k != "HQ_ROOT"}
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, cwd=cwd, env=env)


def hq_run(root, *args):
    return run(hq.__file__, "--root", root, *args)


def edit_roster(root, change):
    roster = yaml.safe_load((root / "roster.yml").read_text())
    change(roster)
    (root / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False))


@pytest.fixture
def root(tmp_path):
    """A new instance from `hq init` with this repo's roles, harnesses and roster, and two connected repos
    checked out beside it through .hq/repos.yml: one/a takes the defaults, one/b overrides build."""
    inst = tmp_path / "inst"
    assert hq_run(REPO, "init", inst).returncode == 0
    for directory in ("agents", "harnesses"):
        shutil.copytree(REPO / directory, inst / directory)
    copy_roster(REPO / "roster.yml", inst / "roster.yml")
    hq_yml = yaml.safe_load((inst / "hq.yml").read_text())
    (inst / "hq.yml").write_text(yaml.safe_dump({**hq_yml, "repos": ["one/a", "one/b"]}))
    mapping = {}
    for name in ("a", "b"):
        subprocess.run(["git", "init", "-q", str(tmp_path / name)], check=True)
        mapping[f"one/{name}"] = str(tmp_path / name)
    (inst / ".hq").mkdir()
    (inst / ".hq" / "repos.yml").write_text(yaml.safe_dump(mapping))
    edit_roster(inst, lambda r: r.update(repos={"one/b": {"seats": {"build": OVERRIDE}}}))
    return inst


def test_this_instance_passes_seats_and_all():  # row 1
    for what in ("seats", "all"):
        result = hq_run(REPO, "check", what)
        assert result.returncode == 0 and f"{what} check passed" in result.stdout, result.stdout + result.stderr


@pytest.mark.skipif(not JFLOW.is_file(), reason="needs the installed jflow skill")
def test_sync_writes_jflow_config_with_overrides(root):  # row 2
    result = hq_run(root, "seats", "sync")
    assert result.returncode == 0, result.stdout + result.stderr
    want = {"a": "claude-opus-5-5", "b": "gemini-4-neon"}
    for name, model in want.items():
        path = root.parent / name / ".jflow" / "config.json"
        text = path.read_text()
        assert json.loads(text)["schema_version"] == 1
        assert '"harness"' not in text and '"reason"' not in text and '"role"' not in text
        seat = json.loads(run(JFLOW, "seat", "build", "--config", path).stdout)
        assert seat["model"] == model


def test_sync_check_names_drift_and_writes_nothing(root):  # row 3
    assert hq_run(root, "seats", "sync").returncode == 0
    path = root.parent / "b" / ".jflow" / "config.json"
    path.write_text(path.read_text().replace("gemini-4-neon", "claude-opus-5-5", 1))
    drifted = path.read_text()
    result = hq_run(root, "seats", "sync", "--check")
    assert result.returncode == 1 and "one/b" in result.stderr and "one/a" not in result.stderr
    assert path.read_text() == drifted


@pytest.mark.parametrize("change, message", [  # rows 4 and 5
    (lambda r: r["repos"]["one/b"]["seats"]["build"].pop("reason"), "repos.one/b.seats.build: a per-repo seat needs a reason"),
    (lambda r: r["repos"].update({"other/c": {"seats": {"build": OVERRIDE}}}), "other/c is not a connected repo"),
    (lambda r: r["seats"]["build"].update(harness="nowhere"), "harness 'nowhere' has no harnesses/nowhere.yml"),
    (lambda r: r["seats"]["build"].update(model="claude-opus-9"),
     "harness 'claude-code' does not offer model 'claude-opus-9'"),
    (lambda r: r["seats"]["check"]["fallback"].update(vendor="google"), "harness 'codex' offers no vendor 'google'"),
    (lambda r: r["seats"]["check"].update(role="builder"), "role 'builder' does not fill the check step"),
    (lambda r: r["seats"]["spec"].pop("harness"), "seats.spec: harness must be non-empty text"),
    (lambda r: r.update(other_vendor={**r["seats"]["check"], "fallback": None}) or r["repos"]["one/b"]["seats"].update(
        build={**OVERRIDE, "harness": "codex", "model": "gpt-6.1-sol", "vendor": "openai"}),  # check-1 defect 1
     "repos.one/b: build and check seats are both openai, so jflow checks with other_vendor"),
    (lambda r: r["repos"]["one/b"]["seats"].update(build={**OVERRIDE, "harness": "codex", "model": "gpt-6.1-sol",
                                                          "vendor": "openai"}), "set roster.yml other_vendor"),
])
def test_check_seats_rejects_bad_seats(root, change, message):
    edit_roster(root, change)
    result = hq_run(root, "check", "seats")
    assert result.returncode == 1 and message in result.stdout, result.stdout + result.stderr
    assert hq_run(root, "seats", "sync").returncode == 1  # sync refuses an invalid roster


def test_secrets_are_rejected_without_echo(root):  # row 6
    tokens = ["ghp_" + "A1b2C3d4" * 5, "sk-ant-" + "Zy9Xw8Vu7" * 3, "AKIA" + "QWERTYUIOP123456"]
    for path, token in zip(("roster.yml", "agents/builder.yml", "harnesses/codex.yml"), tokens):
        with open(root / path, "a") as f:
            f.write(f"# pasted by mistake: {token}\n")
    result = hq_run(root, "check", "all")
    out = result.stdout + result.stderr
    assert result.returncode == 1
    for path in ("roster.yml:", "agents/builder.yml:", "harnesses/codex.yml:"):
        assert f"{path}" in out and "looks like it contains a secret" in out
    assert not any(token in out for token in tokens)


def test_secret_names_must_be_names(root):
    edit_roster(root, lambda r: r.update(secrets=["GH_TOKEN", "hunter2-is-my-password"]))
    result = hq_run(root, "check", "seats")
    assert result.returncode == 1 and "secrets[1] must be a secret name" in result.stdout
    assert "hunter2" not in result.stdout + result.stderr


def test_missing_checkout_fails_sync_but_not_check_all(root):  # row 8
    (root / ".hq" / "repos.yml").unlink()
    result = hq_run(root, "seats", "sync")
    assert result.returncode == 1 and "git clone https://github.com/one/a.git" in result.stderr
    assert ".hq/repos.yml" in result.stderr
    assert not (root.parent / "b" / ".jflow").exists()  # nothing is written while a checkout is missing
    result = hq_run(root, "check", "all")
    assert result.returncode == 0 and "warning" not in result.stdout, result.stdout + result.stderr


def test_check_all_fails_when_own_config_drifts(tmp_path):  # goal 6
    inst = tmp_path / "hq"
    for directory in ("agents", "harnesses", ".jflow"):
        shutil.copytree(REPO / directory, inst / directory)
    for filename in ("hq.yml", "roster.yml"):
        shutil.copy(REPO / filename, inst / filename)
    subprocess.run(["git", "init", "-q", str(inst)], check=True)
    subprocess.run(["git", "-C", str(inst), "remote", "add", "origin", "https://github.com/johnviklund/hq.git"], check=True)
    assert hq_run(inst, "seats", "sync", "--check", "--repo", "johnviklund/hq").returncode == 0
    effort = yaml.safe_load((inst / "roster.yml").read_text())["seats"]["build"]["effort"]
    edit_roster(inst, lambda r: r["seats"]["build"].update(effort="medium" if effort == "high" else "high"))
    result = hq_run(inst, "check", "seats")
    assert result.returncode == 1 and ".jflow/config.json does not match roster.yml" in result.stdout


def edit_hq(root, **keys):
    data = yaml.safe_load((root / "hq.yml").read_text())
    (root / "hq.yml").write_text(yaml.safe_dump({**data, **keys}, sort_keys=False))


@pytest.mark.parametrize("keys, knowledge", [  # #207 row 2: hq.yml alone decides, no brain checkout on disk
    ({"env_paths": True}, True),
    ({"brain": "../no-brain-here"}, True),
    ({"upstream_brains": ["shared"]}, True),
    ({}, False),
])
def test_sync_adds_knowledge_when_hq_yml_sets_a_brain(root, keys, knowledge):
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "remote", "add", "origin", "https://github.com/one/inst"], check=True)
    edit_hq(root, repos=["one/inst", "one/a", "one/b"], **keys)
    assert hq_run(root, "seats", "sync").returncode == 0
    for path in (root / ".jflow" / "config.json", root.parent / "a" / ".jflow" / "config.json"):
        assert json.loads(path.read_text()).get("knowledge") == ({"command": ["hq", "brain", "recall"]}
                                                                 if knowledge else None)
    for what in ("seats", "all"):
        result = hq_run(root, "check", what)
        assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("people, error", [  # #207 row 8
    ({"alicegh": "alice", "Bob-GH": "bob_2"}, None),
    (["alicegh"], "hq.yml: people must map a GitHub login to a person handle"),
    ({"alicegh": "Alice"}, "hq.yml: people entry 'alicegh'"),
    ({"alicegh": "../alice"}, "hq.yml: people entry 'alicegh'"),
    ({"bad login": "alice"}, "hq.yml: people entry 'bad login'"),
    ({"alicegh": ["alice"]}, "hq.yml: people entry 'alicegh'"),
    ({"alicegh": "sk-" + "abcdefghij" * 3}, "hq.yml: people entry 'alicegh'"),
])
def test_check_all_validates_people(root, people, error):
    edit_hq(root, people=people)
    result = hq_run(root, "check", "all")
    assert result.returncode == (1 if error else 0), result.stdout + result.stderr
    if error:
        assert error in result.stdout and "abcdefghij" not in result.stdout
