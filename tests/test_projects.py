import shutil
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
NAMES = ["my-volvo-cars", "oma-space-launch"]
MODELS = ["claude-opus-5-5", "claude-fable-5-1", "claude-sonnet-5-5", "claude-haiku-5-5",
          "gpt-6.1-sol", "gpt-6-astra", "grok"]
SEATS = {"spec": ("gemini-4-neon", "high"), "build": ("claude-opus-5-5", "medium"), "check": ("gpt-6.1-sol", "high")}


def run(root, *args):
    return subprocess.run([sys.executable, hq.__file__, "--root", str(root), *args],
                          capture_output=True, text=True)


@pytest.fixture
def root(tmp_path):
    for directory in ("projects", "rubrics", "skills", "learnings", "overlays"):
        shutil.copytree(REPO / directory, tmp_path / directory)
    for filename in ("routing.yml", "TEAM.md", "DECISIONS.md"):
        shutil.copy(REPO / filename, tmp_path / filename)
    return tmp_path


def test_real_project_files():
    result = run(REPO, "check", "projects")
    assert result.returncode == 0, result.stdout + result.stderr
    assert sorted(p.parent.name for p in (REPO / "projects").glob("*/project.yml")) == NAMES
    for name in NAMES:
        project = yaml.safe_load((REPO / "projects" / name / "project.yml").read_text())
        expected_models = [*MODELS[:6], "gemini-4-neon", "grok"]
        assert project == dict(name=name, repos=[f"johnviklund/{name}"], owners=["johnviklund"],
                              models=expected_models, data=dict(jev=True, hosted_agents=True, notes=project["data"]["notes"]),
                              lanes=["direct", "design", "jflow", "jflow-plus-review"], seats=project["seats"])
        assert {role: (s["model"], s["effort"]) for role, s in project["seats"].items()} == SEATS
        assert all(s["reason"].strip() for s in project["seats"].values())
        assert isinstance(project["data"]["notes"], str)


@pytest.mark.parametrize("field", ["name", "repos", "owners", "models", "data", "lanes", "seats"])
def test_missing_project_fields(root, field):
    path = root / "projects" / NAMES[0] / "project.yml"
    project = yaml.safe_load(path.read_text())
    del project[field]
    path.write_text(yaml.safe_dump(project))
    result = run(root, "check", "projects")
    assert result.returncode == 1
    assert f"projects/{NAMES[0]}/project.yml: missing '{field}'" in result.stdout


@pytest.mark.parametrize("field, value, message", [
    ("name", "wrong", "name must equal"),
    ("repos", ["johnviklund/oma-space-launch"], "also listed in"),
    ("repos", ["JOHNVIKLUND/OMA-SPACE-LAUNCH"], "also listed in"),
    ("repos", [], "at least one"),
    ("repos", ["no-owner"], "owner/name"),
    ("owners", ["not a login"], "GitHub login"),
    ("models", "gpt-6.1-sol", "list of strings"),
    ("lanes", [1], "list of strings"),
    ("data", {}, "data.jev"),
    ("data", dict(jev="true", hosted_agents=True, notes=""), "data.jev"),
    ("data", dict(jev=True, hosted_agents=1, notes=""), "data.hosted_agents"),
    ("data", dict(jev=True, hosted_agents=True, notes=None), "data.notes"),
    ("seats", [], "seats must be a map"),
    ("seats", dict(builder="gpt-6.1-sol"), "seat 'builder'"),
    ("seats", dict(builder=dict(model="gpt-6.1-sol", effort="high")), "needs reason"),
    ("seats", dict(builder=dict(model="gpt-6.1-sol", effort="high", reason="  ")), "needs reason"),
    ("seats", dict(builder=dict(model="other", effort="high", reason="test")), "outside models"),
])
def test_bad_project_values(root, field, value, message):
    path = root / "projects" / NAMES[0] / "project.yml"
    project = yaml.safe_load(path.read_text())
    project[field] = value
    path.write_text(yaml.safe_dump(project))
    result = run(root, "check", "projects")
    assert result.returncode == 1
    assert f"projects/{NAMES[0]}/project.yml" in result.stdout
    assert message in result.stdout


@pytest.mark.parametrize("text, message", [("[", "cannot read project"), ("[]", "project must be a map")])
def test_malformed_project_file(root, text, message):
    (root / "projects" / NAMES[0] / "project.yml").write_text(text)
    result = run(root, "check", "projects")
    assert result.returncode == 1
    assert f"projects/{NAMES[0]}/project.yml: {message}" in result.stdout


def test_allowed_seat_and_unrestricted_lane(root):
    path = root / "projects" / NAMES[0] / "project.yml"
    project = yaml.safe_load(path.read_text())
    project["seats"] = dict(builder=dict(model="gpt-6.1-sol", effort="high", reason="Project preference"))
    project["lanes"].append("custom lane")
    path.write_text(yaml.safe_dump(project))
    result = run(root, "check", "projects")
    assert result.returncode == 0, result.stdout + result.stderr


def test_check_all_includes_projects(root):
    (root / "projects" / NAMES[0] / "project.yml").write_text("{}")
    result = run(root, "check", "all")
    assert result.returncode == 1
    assert f"projects/{NAMES[0]}/project.yml: missing 'name'" in result.stdout


def test_projects_list():
    result = run(REPO, "projects")
    assert result.returncode == 0
    assert result.stdout.splitlines() == [f"{name}: johnviklund/{name}" for name in NAMES]


@pytest.mark.parametrize("repo, code, message", [
    ("johnviklund/oma-space-launch", 0, "oma-space-launch\n"),
    ("JOHNVIKLUND/OMA-SPACE-LAUNCH", 0, "oma-space-launch\n"),
    ("johnviklund/nope", 1, "unknown repo 'johnviklund/nope'"),
])
def test_project_lookup(repo, code, message):
    result = run(REPO, "projects", "--repo", repo)
    assert result.returncode == code
    assert message in result.stdout + result.stderr


@pytest.mark.parametrize("args", [("check", "all"), ("route", "ui")])
def test_existing_commands(args):
    result = run(REPO, *args)
    assert result.returncode == 0, result.stdout + result.stderr
