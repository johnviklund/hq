"""verify-hq's control CLI without a browser (#162): help and dry runs, masking, the up/doctor/down lifecycle on
isolated ports, and the skill's layout. The Chromium scenarios run with `control ui`, not here."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / ".agents" / "skills" / "verify-hq"
CONTROL = SKILL / "scripts" / "control"
sys.path.insert(0, str(SKILL / "scripts"))
import hqverify  # noqa: E402 - the path above makes it importable

SENTINELS = {"HQ_T3_TOKEN": "-".join(("t3", "sentinel", "check")), "GH_TOKEN": "ghp_" + "SENTINEL" * 4}


@pytest.fixture
def control(tmp_path, monkeypatch):
    """Run control with its records in tmp_path; every instance a test starts is stopped after it."""
    monkeypatch.setenv("VERIFY_HQ_EVIDENCE", str(tmp_path / "evidence"))
    started = []

    def run(*args, env=None):
        p = subprocess.run([sys.executable, str(CONTROL), *args], capture_output=True, text=True, timeout=120,
                           env={**os.environ, **(env or {})})
        body = json.loads(p.stdout) if p.stdout.strip().startswith("{") else None
        if args[0] == "up" and body and body.get("id"):
            started.append(body["id"])
        return p, body
    yield run
    for iid in started:
        run("down", "--id", iid)


def scratch_dirs():
    return {p.name for p in hqverify.short_tmp().glob("hqv-*")}


def test_help_and_dry_runs_start_nothing(control, tmp_path):
    for args in (["--help"], ["ui", "--help"], ["up", "--help"], ["click", "--help"]):
        p, _ = control(*args)
        assert p.returncode == 0 and "control " in p.stdout and "example" in p.stdout, args
    before = scratch_dirs()
    for args in (["up", "--dry-run"], ["ui", "all", "--dry-run"]):
        p, body = control(*args)
        assert p.returncode == 0 and body["dry_run"] and body["spawned"] == 0, p.stdout
    assert scratch_dirs() == before and not (tmp_path / "evidence").exists()


def test_two_cycles_and_two_instances_side_by_side(control):
    for _ in range(2):
        p, up = control("up", "--no-browser", env=SENTINELS)
        assert p.returncode == 0, p.stdout + p.stderr
        p, doc = control("doctor", "--id", up["id"])
        assert p.returncode == 0 and {c["name"] for c in doc["checks"] if c["ok"]} >= {
            "server pid alive", "port owned by this run's server", "build revision unchanged since up"}
        p, down = control("down", "--id", up["id"])
        assert p.returncode == 0 and down["stopped"][0]["stopped"]["server"]["was_running"]
        assert not Path(up["scratch"]).exists()
        for text in (json.dumps(up), json.dumps(doc), json.dumps(down)):
            assert not any(v in text for v in SENTINELS.values())
    (_, one), (_, two) = control("up", "--no-browser"), control("up", "--no-browser")
    assert one["url"] != two["url"]
    p, plan = control("click", "--id", one["id"], "--role", "button", "--name", "Start run", "--dry-run")
    assert p.returncode == 0 and plan["would"]["verb"] == "click" and plan["spawned"] == 0, p.stdout
    p, body = control("shot", "--id", one["id"], "--out", str(Path(one["scratch"]).parent), "--name",
                      str(Path(one["scratch"]) / "lost"))
    assert p.returncode == 1 and "file name stem" in body["error"], p.stdout
    inside = Path(one["scratch"]) / "evidence"
    p, body = control("ui", "runs", "--out", str(inside))
    assert p.returncode == 1 and "scratch folder" in body["error"] and not inside.exists()
    p, _ = control("doctor")
    assert p.returncode == 1 and "pass --id" in p.stdout
    control("down", "--id", one["id"])
    p, doc = control("doctor", "--id", two["id"])
    assert p.returncode == 0 and not hqverify.alive(one["pids"]["server"]), doc


def test_masking():
    os.environ["VERIFY_HQ_SAMPLE_TOKEN"] = "plain-secret-value"
    try:
        text = hqverify.mask("a plain-secret-value, ghp_" + "a1" * 12 + ", Bearer abc.def and ?token=xyz&n=1")
    finally:
        del os.environ["VERIFY_HQ_SAMPLE_TOKEN"]
    assert text == "a ***, ***, Bearer *** and ?token=***&n=1"
    os.environ["VERIFY_HQ_SAMPLE_TOKEN"] = 'quo"ted\\secret'
    try:
        assert hqverify.mask_data({"tmp": '/x/quo"ted\\secret', "list": ['quo"ted\\secret']}) == \
            {"tmp": "/x/***", "list": ["***"]}
    finally:
        del os.environ["VERIFY_HQ_SAMPLE_TOKEN"]


def test_skill_layout_and_wiring():
    text = (SKILL / "SKILL.md").read_text()
    front, body = text.split("---", 2)[1:]
    assert re.search(r"^name: verify-hq$", front, re.M)
    description = " ".join(front.split("description: >", 1)[1].split())
    assert len(description) < 900 and "<" not in description and ">" not in description
    assert re.findall(r"^## (.+)$", body, re.M) == ["Launch", "Doctor", "Drive", "Evidence", "Cleanup", "Helpers"]
    assert not re.search(r"\bj(flow|-skills?)\b|conductor skill", text)
    readme = (SKILL / "features" / "README.md").read_text()
    assert re.fullmatch(r"Last maintained: \d{4}-\d\d-\d\d @ [0-9a-f]{7,40}", readme.strip().splitlines()[-1])
    for f in (SKILL / "features").glob("*.md"):
        if f.name != "README.md":
            assert re.findall(r"^## (.+)$", f.read_text(), re.M) == [
                "Sub-features", "How to get to it (user POV)", "Driving it with control", "Gotchas"], f.name
            assert f"]({f.name})" in readme
    assert os.access(SKILL / "scripts" / "control", os.X_OK)
    link = subprocess.run(["git", "-C", str(REPO), "ls-files", "-s", ".claude/skills/verify-hq"], capture_output=True,
                          text=True).stdout.split()
    target = subprocess.run(["git", "-C", str(REPO), "cat-file", "-p", link[1]], capture_output=True, text=True).stdout
    assert link[0] == "120000" and (REPO / ".claude" / "skills" / target).resolve() == SKILL.resolve()
    assert ".verify-evidence/" in (REPO / ".gitignore").read_text().splitlines()
    assert "`verify-hq` skill (`.agents/skills/verify-hq/`)" in (REPO / "AGENTS.md").read_text()
