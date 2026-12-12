"""Tests for factory brain bootstrap (`hq brain init`), `hq.yml` `dream:` config,
per-factory `hq brain dream --all-factories` and `systemd/hq-dream.*` (#268)."""
from __future__ import annotations

import difflib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent

# Stub brain.py that mimics check, export and dream (filtering sessions by --project and pruning
# bookmarks of projects not passed, just like hq-brain's scripts/brain.py).
STUB_BRAIN_PY = """#!/usr/bin/env python3
import argparse, json, sys
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--root", required=True)
sub = p.add_subparsers(dest="cmd", required=True)
sub.add_parser("check")
sub.add_parser("export")
dp = sub.add_parser("dream")
dp.add_argument("--project", action="append", default=[])
dp.add_argument("--sessions")
dp.add_argument("--state")
dp.add_argument("--writer-harness")
dp.add_argument("--writer-model")
dp.add_argument("--writer-effort")
dp.add_argument("--pruner-harness")
dp.add_argument("--pruner-model")
dp.add_argument("--pruner-effort")
dp.add_argument("--mock", action="store_true")
dp.add_argument("--dry-run", action="store_true")
dp.add_argument("--no-github", action="store_true")
args, rest = p.parse_known_args()
root = Path(args.root)

if args.cmd == "check":
    if not (root / "raw").is_dir() or not (root / "wiki" / "index.md").is_file() or not (root / "wiki" / "log.md").is_file():
        print("missing required brain files", file=sys.stderr)
        sys.exit(1)
    print("brain check passed")
    sys.exit(0)

if args.cmd == "export":
    sys.exit(0)

if (root / "BROKEN").exists():
    print("broken brain", file=sys.stderr)
    sys.exit(1)

projects = {}
for spec in args.project:
    if "=" in spec:
        name, path = spec.split("=", 1)
        projects[name] = Path(path).resolve()

state_path = Path(args.state) if args.state else Path.home() / ".local/state/hq-brain/dream.json"
state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {"bookmarks": {}}
marks = dict(state.get("bookmarks", {}))
# Prune bookmarks of projects not in this call, matching real brain.py.
marks = {k: v for k, v in marks.items() if k.rsplit("@", 1)[-1] in set(projects) | {"hq-brain"}}

seen = []
if args.sessions:
    for f in sorted(Path(args.sessions).glob("*.json")):
        rec = json.loads(f.read_text(encoding="utf-8"))
        cwd = Path(rec["cwd"]).resolve()
        matched = next((n for n, proj in projects.items() if cwd == proj or proj in cwd.parents), None)
        if not matched:
            continue
        source = f"session/{f.stem}@{matched}"
        if marks.get(source):
            continue
        seen.append(source)
        marks[source] = True

if not args.dry_run:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({"bookmarks": marks}, sort_keys=True), encoding="utf-8")

print(json.dumps({
    "root": str(root),
    "state": str(state_path),
    "projects": sorted(projects),
    "seen": seen,
    "writer": [args.writer_harness, args.writer_model, args.writer_effort],
    "pruner": [args.pruner_harness, args.pruner_model, args.pruner_effort],
}))
"""


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local" / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / ".cache"))
    for key in ("HQ_ROOT", "HQ_BRAIN", "HQ_BRAIN_SCRIPT", "HQ_BRAIN_DREAM_STATE"):
        monkeypatch.delenv(key, raising=False)
    return home


@pytest.fixture
def stub_script(tmp_path):
    script = tmp_path / "stub_brain.py"
    script.write_text(STUB_BRAIN_PY, encoding="utf-8")
    return script


def snapshot_tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def make_repo(path: Path, nwo: str) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", f"https://github.com/{nwo}.git"], check=True)
    return path


def make_factory(base: Path, name: str, repo_nwo: str | None = None, *, with_brain: bool = True,
                 script: Path | None = None) -> tuple[Path, Path | None]:
    fac = base / name
    hq.init_instance(fac, name)
    repo_path = None
    if repo_nwo:
        repo_path = make_repo(base / repo_nwo.split("/")[1], repo_nwo)
        cfg = yaml.safe_load((fac / "hq.yml").read_text(encoding="utf-8"))
        cfg["repos"] = [repo_nwo]
        (fac / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        (fac / ".hq").mkdir(exist_ok=True)
        (fac / ".hq" / "repos.yml").write_text(yaml.safe_dump({repo_nwo: str(repo_path)}), encoding="utf-8")
    if with_brain:
        assert script is not None
        assert hq.main(["--root", str(fac), "brain", "--brain-script", str(script), "init"]) == 0
    return fac, repo_path


def register(base: Path, *factories: Path, siblings: tuple[Path, ...] = ()) -> Path:
    """An HQ repo listing each factory as org/<folder>, pointed at by factories.yml `hq:`. `factories` are mapped under
    factories.yml `paths:`; each of `siblings` is found beside the HQ checkout by its git origin (#283)."""
    hq_dir = base / "hq-org"
    hq.org.init_org(hq, hq_dir, "acme", [f"org/{f.name}" for f in (*factories, *siblings)])
    for f in factories:
        subprocess.run(["git", "init", "-q", str(f)], check=True)
    for f in siblings:
        make_repo(f, f"org/{f.name}")
    fcfg = hq.factories_file()
    fcfg.parent.mkdir(parents=True, exist_ok=True)
    fcfg.write_text(yaml.safe_dump({"hq": str(hq_dir), "paths": {f"org/{f.name}": str(f) for f in factories}}),
                    encoding="utf-8")
    return hq_dir


# ---- Proof rows 1 & 2: hq brain init scaffolds brain/ and adds one line to hq.yml

def test_brain_init_scaffolds_and_preserves_hq_yml_comments(tmp_path, isolated_env, stub_script, capfd):
    fac = tmp_path / "alpha"
    hq.init_instance(fac, "alpha")
    hq_yml = fac / "hq.yml"
    before = "# keep this comment\n" + hq_yml.read_text(encoding="utf-8")
    hq_yml.write_text(before, encoding="utf-8")

    assert hq.main(["--root", str(fac), "brain", "--brain-script", str(stub_script), "init"]) == 0
    assert (fac / "brain" / "raw").is_dir()
    assert (fac / "brain" / "raw" / ".gitkeep").is_file()
    assert (fac / "brain" / "wiki" / "index.md").is_file()
    assert (fac / "brain" / "wiki" / "log.md").is_file()

    after = hq_yml.read_text(encoding="utf-8")
    diff = [line for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="")
            if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))]
    assert diff == ["+brain: brain"]
    assert "# keep this comment" in after

    assert hq.main(["--root", str(fac), "brain", "--brain-script", str(stub_script), "check"]) == 0
    assert "brain check passed" in capfd.readouterr().out


# ---- Proof row 3: hq brain init refuses to overwrite

@pytest.mark.parametrize("reason", ["hq_yml_already_sets_brain", "non_empty_folder"])
def test_brain_init_refuses_to_overwrite(tmp_path, isolated_env, stub_script, capsys, reason):
    fac = tmp_path / "beta"
    hq.init_instance(fac, "beta")
    if reason == "hq_yml_already_sets_brain":
        (fac / "hq.yml").write_text((fac / "hq.yml").read_text(encoding="utf-8") + "brain: existing\n", encoding="utf-8")
    else:
        (fac / "brain").mkdir()
        (fac / "brain" / "keep.txt").write_text("do not touch\n", encoding="utf-8")
    before = snapshot_tree(fac)

    assert hq.main(["--root", str(fac), "brain", "--brain-script", str(stub_script), "init"]) != 0
    err = capsys.readouterr().err
    assert ("already sets brain" if reason == "hq_yml_already_sets_brain" else "not empty") in err
    assert snapshot_tree(fac) == before


# ---- Proof row 4, and #286 row 5: a missing brain.py override fails before writing, with no fallback

@pytest.mark.parametrize("via", ["flag", "env"])
def test_brain_init_fails_before_writing_on_a_missing_override(tmp_path, isolated_env, capsys, monkeypatch, via):
    fac = tmp_path / "gamma"
    hq.init_instance(fac, "gamma")
    before = snapshot_tree(fac)
    missing = str(tmp_path / "no" / "such" / "brain.py")
    if via == "env":
        monkeypatch.setenv("HQ_BRAIN_SCRIPT", missing)

    assert hq.main(["--root", str(fac), "brain", *(["--brain-script", missing] if via == "flag" else []), "init"]) != 0
    assert missing in capsys.readouterr().err
    assert not (fac / "brain").exists()
    assert snapshot_tree(fac) == before


# ---- Proof rows 5 & 6: per-factory session and bookmark isolation

def test_dream_all_factories_isolates_sessions_and_bookmarks(tmp_path, isolated_env, stub_script, capfd):
    fac_a, repo_a = make_factory(tmp_path, "fac-a", "org/repo-a", script=stub_script)
    fac_b, repo_b = make_factory(tmp_path, "fac-b", "org/repo-b", script=stub_script)

    register(tmp_path, fac_a, siblings=(fac_b,))  # #283 row 4: one through paths:, one beside the HQ checkout

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    (sessions / "sa.json").write_text(json.dumps({"cwd": str(repo_a)}), encoding="utf-8")
    (sessions / "sb.json").write_text(json.dumps({"cwd": str(repo_b)}), encoding="utf-8")

    capfd.readouterr()
    assert hq.main(["brain", "--brain-script", str(stub_script), "dream", "--all-factories",
                    "--mock", "--sessions", str(sessions)]) == 0
    runs = [json.loads(line) for line in capfd.readouterr().out.strip().splitlines()]
    assert len(runs) == 2
    assert runs[0]["seen"] == ["session/sa@repo-a"]
    assert runs[1]["seen"] == ["session/sb@repo-b"]

    state_a, state_b = Path(runs[0]["state"]), Path(runs[1]["state"])
    assert state_a != state_b
    assert json.loads(state_a.read_text(encoding="utf-8")) == {"bookmarks": {"session/sa@repo-a": True}}
    assert json.loads(state_b.read_text(encoding="utf-8")) == {"bookmarks": {"session/sb@repo-b": True}}
    a_bytes = state_a.read_bytes()

    # Dream B alone again with a new session for B: A's bookmark file stays byte-identical.
    (sessions / "sb2.json").write_text(json.dumps({"cwd": str(repo_b)}), encoding="utf-8")
    assert hq.main(["--root", str(fac_b), "brain", "--brain-script", str(stub_script),
                    "dream", "--mock", "--sessions", str(sessions)]) == 0
    b_run = json.loads(capfd.readouterr().out.strip())
    assert b_run["seen"] == ["session/sb2@repo-b"]
    assert state_a.read_bytes() == a_bytes
    assert json.loads(state_b.read_text(encoding="utf-8")) == {
        "bookmarks": {"session/sb@repo-b": True, "session/sb2@repo-b": True}
    }


# ---- Proof row 7: hq factory carries over legacy dream.json

def test_dream_carries_over_legacy_hq_brain_bookmarks(tmp_path, isolated_env, stub_script, monkeypatch, capfd):
    old_brain = isolated_env / "hq-brain"
    (old_brain / "raw").mkdir(parents=True)
    monkeypatch.setenv("HQ_BRAIN_SCRIPT", str(stub_script))

    fac, repo = make_factory(tmp_path, "hq", "org/hq", with_brain=False)
    cfg = yaml.safe_load((fac / "hq.yml").read_text(encoding="utf-8"))
    cfg["env_paths"] = True
    (fac / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("HQ_BRAIN", str(old_brain))

    legacy = isolated_env / ".local" / "state" / "hq-brain" / "dream.json"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(json.dumps({"bookmarks": {"session/old@hq": True}}), encoding="utf-8")

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    (sessions / "old.json").write_text(json.dumps({"cwd": str(repo)}), encoding="utf-8")

    register(tmp_path, fac)

    capfd.readouterr()
    assert hq.main(["brain", "dream", "--all-factories", "--dry-run", "--sessions", str(sessions)]) == 0
    out = json.loads(capfd.readouterr().out.strip())
    assert out["seen"] == []
    assert Path(out["state"]) == legacy


# ---- Proof row 8: one bad factory does not stop the others

def test_dream_all_factories_skips_no_brain_and_continues_past_broken(tmp_path, isolated_env, stub_script, capfd):
    fac_a, _ = make_factory(tmp_path, "fac-a", "org/repo-a", script=stub_script)
    (fac_a / "brain" / "BROKEN").write_text("boom", encoding="utf-8")
    fac_b, _ = make_factory(tmp_path, "fac-b", "org/repo-b", with_brain=False)
    fac_c, _ = make_factory(tmp_path, "fac-c", "org/repo-c", script=stub_script)

    register(tmp_path, fac_a, fac_b, fac_c)

    capfd.readouterr()
    rc = hq.main(["brain", "--brain-script", str(stub_script), "dream", "--all-factories", "--mock"])
    cap = capfd.readouterr()
    assert rc != 0
    assert "fac-a" in cap.err
    assert "skipping fac-b" in cap.err and "no brain" in cap.err
    c_run = json.loads(cap.out.strip())
    assert Path(c_run["root"]) == (fac_c / "brain").resolve()


@pytest.mark.parametrize("config, error", [  # #283 row 4
    ({"factories": ["/x"]}, "`factories:` is retired (#283)"),
    ({"chat_permissions": "ask"}, "no HQ is configured"),
])
def test_dream_all_factories_needs_an_hq(isolated_env, capsys, config, error):
    hq.factories_file().parent.mkdir(parents=True)
    hq.factories_file().write_text(yaml.safe_dump(config), encoding="utf-8")
    assert hq.main(["brain", "dream", "--all-factories", "--mock", "--dry-run"]) == 1
    err = capsys.readouterr().err
    assert error in err and "hq:" in err and ("org.yml" in err or "HQ_ORG" in err)


# ---- Proof row 9: hq.yml dream: validation and flags

def test_dream_config_validation_and_flags(tmp_path, isolated_env, stub_script, capfd):
    fac, _ = make_factory(tmp_path, "delta", "org/delta", script=stub_script)
    capfd.readouterr()

    # Without dream: block, no model flags are passed.
    assert hq.main(["--root", str(fac), "brain", "--brain-script", str(stub_script), "dream", "--dry-run"]) == 0
    plain = json.loads(capfd.readouterr().out.strip())
    assert plain["writer"] == [None, None, None]
    assert plain["pruner"] == [None, None, None]

    # With dream: block, all six flags are forwarded and hq check all passes.
    cfg = yaml.safe_load((fac / "hq.yml").read_text(encoding="utf-8"))
    cfg["dream"] = {
        "writer": {"harness": "claude", "model": "claude-opus-5-5", "effort": "medium"},
        "pruner": {"harness": "agy", "model": "gemini-4-neon", "effort": "high"},
    }
    (fac / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    assert hq.check_instance(fac, lanes=True) == []

    assert hq.main(["--root", str(fac), "brain", "--brain-script", str(stub_script), "dream", "--dry-run"]) == 0
    configured = json.loads(capfd.readouterr().out.strip())
    assert configured["writer"] == ["claude", "claude-opus-5-5", "medium"]
    assert configured["pruner"] == ["agy", "gemini-4-neon", "high"]

    # Bad harness rejected by hq check all naming the key.
    cfg["dream"]["writer"]["harness"] = "bogus"
    (fac / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    errors = hq.check_instance(fac, lanes=True)
    assert any("dream.writer.harness" in e for e in errors)


# ---- Proof row 10: systemd/hq-dream.{service,timer}

def test_systemd_dream_units():
    service = REPO / "systemd" / "hq-dream.service"
    timer = REPO / "systemd" / "hq-dream.timer"
    assert service.is_file() and timer.is_file()
    text = service.read_text(encoding="utf-8")
    assert "hq brain dream --all-factories --open-prs" in text and "org.yml" in text and "factories.yml" not in text
    if shutil.which("systemd-analyze"):
        r = subprocess.run(["systemd-analyze", "--user", "verify", str(service), str(timer)],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


# ---- hq web Settings reads and saves hq.yml dream:

def test_web_settings_dream_roundtrip(tmp_path):
    sys.path.insert(0, str(REPO / "cli"))
    from hq_web import config as web_config
    from hq_web import views as web_views

    fac = tmp_path / "web-fac"
    hq.init_instance(fac, "web-fac")
    subprocess.run(["git", "init", "-q", "-b", "main", str(fac)], check=True)
    subprocess.run(["git", "-C", str(fac), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(fac), "config", "user.name", "t"], check=True)
    subprocess.run(["git", "-C", str(fac), "add", "."], check=True)
    subprocess.run(["git", "-C", str(fac), "commit", "-q", "-m", "init"], check=True)

    dream = {
        "writer": {"harness": "claude", "model": "claude-opus-5-5", "effort": "medium"},
        "pruner": {"harness": "agy", "model": "gemini-4-neon", "effort": "medium"},
    }
    web_config.save(hq, fac, {"hq.yml": {"dream": dream}}, "commit")
    view = web_views.settings(hq, fac, wake_live={"enabled": False, "heartbeat": {"status": "never"},
                                                  "leases": [], "followups": [], "errors": []},
                              workflows_live={"states": {}, "repo": None, "writable": False, "warning": None})
    assert view["dream"]["values"] == dream


# ---- Regression tests for check-1 defects

def test_brain_init_survives_git_commit_and_clone(tmp_path, isolated_env, stub_script, capfd):
    fac = tmp_path / "src-fac"
    hq.init_instance(fac, "src-fac")
    assert hq.main(["--root", str(fac), "brain", "--brain-script", str(stub_script), "init"]) == 0
    subprocess.run(["git", "init", "-q", "-b", "main", str(fac)], check=True)
    subprocess.run(["git", "-C", str(fac), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(fac), "config", "user.name", "t"], check=True)
    subprocess.run(["git", "-C", str(fac), "add", "."], check=True)
    subprocess.run(["git", "-C", str(fac), "commit", "-q", "-m", "init"], check=True)

    cloned = tmp_path / "cloned-fac"
    subprocess.run(["git", "clone", "-q", str(fac), str(cloned)], check=True)
    capfd.readouterr()
    assert (cloned / "brain" / "raw").is_dir()
    assert hq.main(["--root", str(cloned), "brain", "--brain-script", str(stub_script), "check"]) == 0
    assert "brain check passed" in capfd.readouterr().out


def test_dream_all_factories_refuses_shared_state_flag(tmp_path, isolated_env, stub_script, capsys):
    fac_a, _ = make_factory(tmp_path, "fac-a", "org/repo-a", script=stub_script)
    register(tmp_path, fac_a)

    capsys.readouterr()
    assert hq.main(["brain", "--brain-script", str(stub_script), "dream", "--all-factories",
                    "--state", str(tmp_path / "shared.json")]) != 0
    assert "--state" in capsys.readouterr().err


def test_dream_all_factories_handles_malformed_projects_yml(tmp_path, isolated_env, stub_script, capfd):
    fac_a, _ = make_factory(tmp_path, "fac-a", "org/repo-a", script=stub_script)
    (fac_a / "brain" / ".hq").mkdir(parents=True, exist_ok=True)
    (fac_a / "brain" / ".hq" / "projects.yml").write_text("projects: [mistyped]\n", encoding="utf-8")
    fac_c, _ = make_factory(tmp_path, "fac-c", "org/repo-c", script=stub_script)

    register(tmp_path, fac_a, fac_c)

    capfd.readouterr()
    rc = hq.main(["brain", "--brain-script", str(stub_script), "dream", "--all-factories", "--mock"])
    cap = capfd.readouterr()
    assert rc != 0
    assert "fac-a" in cap.err and "projects must be a map" in cap.err
    c_run = json.loads(cap.out.strip())
    assert Path(c_run["root"]) == (fac_c / "brain").resolve()
