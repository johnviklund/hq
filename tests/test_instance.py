"""The engine/instance split: hq init, hq.yml, root lookup, gate settings and a clean package."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
SOURCE = REPO / "cli" / "hq.py"
HQ = Path(hq.__file__)  # the copy the suite imported: the installed one when there is one
PERSONAL_TERMS = re.compile(r"john|my-volvo-cars|oma-space-launch|cx-intelligence|business-inspector|"
                            r"roadmap_page|business-repo|volvo", re.IGNORECASE)


def run(*args, cwd=None):
    env = {k: v for k, v in os.environ.items() if k != "HQ_ROOT"}
    return subprocess.run([sys.executable, str(HQ), *args], capture_output=True, text=True, cwd=cwd, env=env)


def init(tmp_path, kind):
    dest = tmp_path / kind
    result = run("init", str(dest), "--kind", kind)
    assert result.returncode == 0, result.stderr
    return dest


def test_version_matches_pyproject():
    want = re.search(r'^version = "(.+)"', (REPO / "pyproject.toml").read_text(), re.MULTILINE).group(1)
    result = run("--version")
    assert result.returncode == 0 and result.stdout.strip() == f"hq {want}"


@pytest.mark.parametrize("kind, cfg, agents, rubrics", [
    ("work", {"kind": "work", "jev": False, "hosted_agents": False}, {"copilot-anthropic", "copilot-openai", "copilot-google"}, False),
    ("personal", {"kind": "personal", "jev": True, "hosted_agents": True}, {"claude", "codex", "antigravity"}, True),
])
def test_init_kinds(tmp_path, kind, cfg, agents, rubrics):
    dest = init(tmp_path, kind)
    hq_yml = yaml.safe_load((dest / "hq.yml").read_text())
    assert hq_yml == {"schema_version": 1, "name": kind, "gate_label": "needs-human",
                      "gate_column": "Escalated", **cfg}
    assert set(yaml.safe_load((dest / "routing.yml").read_text())["agents"]) == agents
    for part in ("projects", "learnings", "DECISIONS.md", "AGENTS.md", ".gitignore"):
        assert (dest / part).exists(), part
    assert (dest / "rubrics").is_dir() == rubrics
    assert not (dest / "WORKFLOW.md").exists() and not (dest / "TEAM.md").exists()
    files = [f for f in dest.rglob("*") if f.is_file()]
    assert not [f for f in files if f.suffix == ".py"]
    assert not [f for f in files if PERSONAL_TERMS.search(f.as_posix().replace(str(tmp_path), "") + f.read_text())]
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 0, result.stdout + result.stderr


def test_init_refuses_non_empty_dir(tmp_path):
    (tmp_path / "keep.txt").write_text("mine")
    result = run("init", str(tmp_path), "--kind", "work")
    assert result.returncode == 1 and "not empty" in result.stderr
    assert [p.name for p in tmp_path.iterdir()] == ["keep.txt"] and (tmp_path / "keep.txt").read_text() == "mine"


@pytest.mark.parametrize("args", [("projects",), ("route", "--list")])
def test_no_instance_fails_cleanly(tmp_path, args):
    result = run(*args, cwd=tmp_path)
    assert result.returncode == 1 and "no hq instance found" in result.stderr and not result.stdout


@pytest.mark.parametrize("where, flags, label, column", [
    ("work", [], "needs-human", "Escalated"),
    ("repo", [], "needs-john", "Escalated"),
    ("none", ["--gate-label", "needs-john", "--gate-column", "Needs John"], "needs-john", "Needs John"),
])
def test_gate_settings(tmp_path, where, flags, label, column):
    cwd = {"work": None, "repo": REPO, "none": tmp_path}[where]
    if where == "work":
        cwd = init(tmp_path, "work")
    board = run("board", "--labels", f"status:review,{label}", *flags, cwd=cwd)
    assert json.loads(board.stdout)["Status"] == column, board.stderr
    gate = subprocess.run([sys.executable, str(HQ), "gate", "--event", "comment", "--actor", "me", "--owner", "me",
                           "--labels", label, *flags], input="/approve", capture_output=True, text=True, cwd=cwd,
                          env={k: v for k, v in os.environ.items() if k != "HQ_ROOT"})
    assert json.loads(gate.stdout)["remove"] == [label], gate.stderr


def test_check_all_validates_hq_yml(tmp_path):
    dest = init(tmp_path, "work")
    good = (dest / "hq.yml").read_text()
    (dest / "hq.yml").write_text(good.replace("kind: work", "kind: team"))
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 1 and "hq.yml: kind must be one of work, personal" in result.stdout
    (dest / "hq.yml").write_text(good)
    (dest / "projects" / "demo").mkdir()
    (dest / "projects" / "demo" / "project.yml").write_text(yaml.safe_dump(dict(
        name="demo", repos=["my-org/demo"], owners=["me"], models=["m"],
        data=dict(jev=False, hosted_agents=False, notes="none"), lanes=[], seats={})))
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 0, result.stdout + result.stderr


def test_packaged_files_are_clean():
    files = [SOURCE, *[f for f in (REPO / "cli" / "hq_templates").rglob("*") if f.is_file()]]
    hits = [f"{f}: {m}" for f in files for m in PERSONAL_TERMS.findall(f.name + f.read_text())]
    hits += [f"{f}: secret" for f in files if hq.SECRET_RE.search(f.read_text())]
    assert not hits


@pytest.mark.parametrize("change, message", [
    (lambda d: (d / "hq.yml").write_text((d / "hq.yml").read_text().replace("schema_version: 1", "schema_version: true")),
     "hq.yml: schema_version must be 1"),
    (lambda d: (d / "routing.yml").unlink(), "routing.yml: missing"),
    (lambda d: (d / "routing.yml").write_text(""), "routing.yml: must be a map"),
    (lambda d: (d / "routing.yml").write_text("{}"), "routing.yml: must be a map"),
])
def test_check_all_reports_broken_instance(tmp_path, change, message):
    dest = init(tmp_path, "work")
    change(dest)
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 1 and message in result.stdout and "Traceback" not in result.stderr


@pytest.mark.parametrize("dirname, flags", [("x", ["--name", " "]), (" ", [])])
def test_init_rejects_blank_name(tmp_path, dirname, flags):
    result = run("init", dirname, "--kind", "work", *flags, cwd=tmp_path)
    assert result.returncode == 1 and "blank" in result.stderr and not list(tmp_path.iterdir())


@pytest.mark.parametrize("jev_line", ["jev: false\n", ""])
def test_work_instance_keeps_jev_off(tmp_path, monkeypatch, jev_line):
    dest = init(tmp_path, "work")
    (dest / "hq.yml").write_text((dest / "hq.yml").read_text().replace("jev: false\n", jev_line))
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    monkeypatch.setattr(hq, "urlopen", lambda *a, **k: pytest.fail("work data sent to Jev"))
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("body"))
    assert hq.main(["--root", str(dest), "route", "--suggest", "--title", "t"]) == 1


@pytest.mark.parametrize("kind_line", ["kind: work", "kind: works"])
def test_work_instance_needs_its_own_brain(tmp_path, monkeypatch, kind_line):
    (tmp_path / "hq-brain" / "raw").mkdir(parents=True)
    monkeypatch.setenv("HQ_BRAIN", str(tmp_path / "hq-brain"))
    monkeypatch.setenv("HQ_CODE_DIRS", str(tmp_path))
    work = init(tmp_path, "work")
    (work / "hq.yml").write_text((work / "hq.yml").read_text().replace("kind: work", kind_line))
    with pytest.raises(hq.HqError, match="work instance needs --brain"):
        hq.find_brain(None, work)
    assert hq.code_dirs(None, work) == []
    assert hq.find_brain(None, init(tmp_path, "personal")) == (tmp_path / "hq-brain").resolve()


def test_review_parse_needs_no_instance(tmp_path):
    result = subprocess.run([sys.executable, str(HQ), "review", "parse"], cwd=tmp_path, capture_output=True, text=True,
                            input="REVIEW round:1 rubric:none maker:a reviewer:b verdict:PASS\n")
    assert result.returncode == 0 and json.loads(result.stdout)[0]["verdict"] == "PASS"


@pytest.mark.parametrize("workflow", [".github/workflows", "templates/business-repo/.github/workflows"])
def test_gate_workflows_pass_this_repos_gate(workflow):
    assert '--gate-label needs-john --gate-column "Needs John"' in (REPO / workflow / "needs-john.yml").read_text()


def test_board_workflows_are_one_generic_file(tmp_path):
    init(tmp_path, "work")
    copies = [REPO / ".github/workflows/board.yml", REPO / "templates/business-repo/.github/workflows/board.yml",
              tmp_path / "work/.github/workflows/board.yml"]
    text = copies[0].read_text()
    assert all(c.read_text() == text for c in copies[1:])
    assert not re.search(r"needs-john|Needs John|johnviklund", text)
    workflow = yaml.safe_load(text)
    assert {"assigned", "unassigned"} <= set(workflow[True]["issues"]["types"])
    assert workflow["jobs"]["sync"]["if"] == "vars.HQ_BOARD != ''"  # skips before fetching the CLI
    script = workflow["jobs"]["sync"]["steps"][-1]["run"]
    skip = subprocess.run(["bash", "-e", "-c", script], env={"BOARD": "", "GH_TOKEN": "t", "PATH": os.environ["PATH"]},
                          capture_output=True, text=True)
    assert skip.returncode == 0 and "HQ_BOARD isn't set" in skip.stdout


def test_tests_import_the_installed_hq_when_there_is_one(tmp_path):
    where = subprocess.run([sys.executable, "-c", "import hq; print(hq.__file__)"], cwd=tmp_path,
                           text=True, capture_output=True)
    want = Path(where.stdout.strip() if where.returncode == 0 else SOURCE).resolve()
    assert Path(hq.__file__).resolve() == HQ.resolve() == want
