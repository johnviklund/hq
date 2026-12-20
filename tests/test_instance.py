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
PERSONAL_TERMS = re.compile(r"john|vehicle-app|oma-space-launch|private-product|"
                            r"roadmap_page|overview_page|business-repo|volvo", re.IGNORECASE)


def run(*args, cwd=None):
    env = {k: v for k, v in os.environ.items() if k != "HQ_ROOT"}
    return subprocess.run([sys.executable, str(HQ), *args], capture_output=True, text=True, cwd=cwd, env=env)


def init(tmp_path, name="inst"):
    dest = tmp_path / name
    result = run("init", str(dest))
    assert result.returncode == 0, result.stderr
    return dest


def test_version_matches_pyproject():
    want = re.search(r'^version = "(.+)"', (REPO / "pyproject.toml").read_text(), re.MULTILINE).group(1)
    result = run("--version")
    assert result.returncode == 0 and result.stdout.strip() == f"hq {want}"


def test_repo_hq_yml_sets_each_behaviour_by_name():
    cfg = yaml.safe_load((REPO / "hq.yml").read_text())
    assert "kind" not in cfg and "env_paths" not in cfg and all(type(cfg[k]) is bool for k in ("jev", "hosted_agents"))


def test_repo_brain_is_a_submodule_hq_never_bumps():  # #285 row 1, without the submodule checked out
    def git(*a):
        return subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True).stdout.strip()

    sub = dict(line.split(" ", 1) for line in git("config", "-f", ".gitmodules", "--get-regexp", "^submodule").splitlines())
    assert sub == {"submodule.brain.path": "brain", "submodule.brain.url": "https://github.com/johnviklund/hq-brain",
                   "submodule.brain.branch": "main", "submodule.brain.ignore": "all"}
    tracked = git("ls-files", "--stage").splitlines()
    assert [t.split()[0] for t in tracked if t.split("\t")[1].split("/")[0] == "brain"] == ["160000"]  # no brain file in hq
    assert yaml.safe_load((REPO / "hq.yml").read_text())["brain"] == "brain"


def test_init(tmp_path):
    dest = init(tmp_path)
    hq_yml = yaml.safe_load((dest / "hq.yml").read_text())
    assert hq_yml == {"schema_version": 1, "name": "inst", "gate_label": "needs-human", "gate_column": "Escalated",
                      "jev": False, "hosted_agents": False, "repos": [],
                      "lanes": hq.DEFAULT_LANES, "default_lane": "jflow"}
    assert len(hq.DEFAULT_LANES) == 7 and yaml.safe_load((REPO / "hq.yml").read_text())["lanes"] == hq.DEFAULT_LANES
    assert set(yaml.safe_load((dest / "routing.yml").read_text())["agents"]) == {"claude", "codex", "antigravity"}
    assert not (dest / "projects").exists()
    assert run("--root", str(dest), "repos").stdout == ""
    for part in ("DECISIONS.md", "AGENTS.md", ".gitignore", "rubrics/code.md"):
        assert (dest / part).exists(), part
    assert not (dest / "learnings").exists()
    assert not (dest / "WORKFLOW.md").exists() and not (dest / "TEAM.md").exists()
    files = [f for f in dest.rglob("*") if f.is_file()]
    assert not [f for f in files if f.suffix == ".py"]
    assert not [f for f in files if PERSONAL_TERMS.search(f.as_posix().replace(str(tmp_path), "") + f.read_text())]
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 0, result.stdout + result.stderr
    (dest / "learnings").mkdir()
    (dest / "learnings" / "old.md").write_text("# old\n")
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 1 and "learnings/ is no longer used" in result.stdout


def test_init_rejects_kind(tmp_path):
    result = run("init", str(tmp_path / "old"), "--kind", "work")
    assert result.returncode != 0 and "--kind" in result.stderr and not (tmp_path / "old").exists()


def test_init_refuses_non_empty_dir(tmp_path):
    (tmp_path / "keep.txt").write_text("mine")
    result = run("init", str(tmp_path))
    assert result.returncode == 1 and "not empty" in result.stderr
    assert [p.name for p in tmp_path.iterdir()] == ["keep.txt"] and (tmp_path / "keep.txt").read_text() == "mine"


@pytest.mark.parametrize("args", [("repos",), ("route", "--list")])
def test_no_instance_fails_cleanly(tmp_path, args):
    result = run(*args, cwd=tmp_path)
    assert result.returncode == 1 and "no hq instance found" in result.stderr and not result.stdout


@pytest.mark.parametrize("where, flags, label, column", [
    ("inst", [], "needs-human", "Escalated"),
    ("repo", [], "needs-human", "Escalated"),
    ("none", ["--gate-label", "gate-x", "--gate-column", "Column X"], "gate-x", "Column X"),
])
def test_gate_settings(tmp_path, where, flags, label, column):
    cwd = {"inst": None, "repo": REPO, "none": tmp_path}[where]
    if where == "inst":
        cwd = init(tmp_path)
    board = run("board", "--labels", f"status:review,{label}", *flags, cwd=cwd)
    assert json.loads(board.stdout)["Status"] == column, board.stderr
    actor = "johnviklund" if where == "repo" else "me"
    gate = subprocess.run([sys.executable, str(HQ), "gate", "--event", "comment", "--actor", actor, "--owner", actor,
                           "--labels", label, *flags], input="/approve", capture_output=True, text=True, cwd=cwd,
                          env={k: v for k, v in os.environ.items() if k != "HQ_ROOT"})
    assert json.loads(gate.stdout)["remove"] == [label], gate.stderr


@pytest.mark.parametrize("extra, messages", [
    ("kind: work\n", ["hq.yml: kind is no longer used; remove it and set jev, hosted_agents and brain directly"]),
    ('jev: "yes"\nbrain: ""\n', ["hq.yml: jev must be true or false", "hq.yml: brain must be non-empty text"]),
    ("env_paths: true\n", ["hq.yml: env_paths is retired (#285)", "set brain: to the brain's folder"]),  # row 3
])
def test_check_all_rejects_bad_hq_yml(tmp_path, extra, messages):
    dest = init(tmp_path)
    cfg = (dest / "hq.yml").read_text().replace("jev: false\n", "")
    (dest / "hq.yml").write_text(cfg + extra)
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 1 and all(m in result.stdout for m in messages), result.stdout


def test_lane_efforts_stay_at_or_below_high():
    lanes = yaml.safe_load((REPO / "hq.yml").read_text())["lanes"]
    assert {k: v.get("effort") for k, v in lanes.items()} == {
        "direct": "low", "design": "medium", "jflow": "medium", "jflow-plus-review": "high", "non-code": "low",
        "answer": None, "clarify": None}


@pytest.mark.parametrize("change, message", [
    (lambda c: c["lanes"]["direct"].update(effort="xhigh"), "hq.yml: lanes direct: effort must be low, medium or high"),
    (lambda c: c.update(lanes={}), "hq.yml: lanes must be a non-empty map"),
    (lambda c: c.pop("lanes"), "hq.yml: lanes must be a non-empty map"),
    (lambda c: c["lanes"]["design"].pop("description"), "hq.yml: lanes design: description must be non-empty text"),
    (lambda c: c["lanes"]["jflow"].pop("steps"), "hq.yml: lanes jflow: steps must be a non-empty list"),
    (lambda c: c.update(default_lane="missing"), "hq.yml: default_lane must name one of lanes, not 'missing'"),
    (lambda c: c.update(default_lane=["careful"]), "hq.yml: default_lane must name one of lanes, not ['careful']"),
    (lambda c: c.update(default_lane={"name": "jflow"}), "hq.yml: default_lane must name one of lanes"),
])
def test_check_all_rejects_bad_lanes(tmp_path, change, message):
    dest = init(tmp_path)
    cfg = yaml.safe_load((dest / "hq.yml").read_text())
    change(cfg)
    (dest / "hq.yml").write_text(yaml.safe_dump(cfg))
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 1 and message in result.stdout and "Traceback" not in result.stderr, result.stdout


FACTORY = ["johnviklund/hq", "johnviklund/conductor", "johnviklund/hq-brain", "johnviklund/j-skills",
           "johnviklund/j-skills-evals"]


def test_this_instance_lists_its_factory_repos():
    assert not (REPO / "projects").exists()
    result = run("--root", str(REPO), "repos")
    assert result.returncode == 0 and result.stdout.splitlines() == FACTORY, result.stderr


@pytest.mark.parametrize("repos, message", [
    ('"owner/repo"', "hq.yml: repos must be a list of owner/name"),
    ("[bad-repo]", "hq.yml: repos entry 'bad-repo' must be owner/name"),
    ('["../.."]', "hq.yml: repos entry '../..' must be owner/name"),
    ('["owner/.."]', "hq.yml: repos entry 'owner/..' must be owner/name"),
    ('["./repo"]', "hq.yml: repos entry './repo' must be owner/name"),
    ("[owner/repo, OWNER/REPO]", "hq.yml: repos lists 'OWNER/REPO' twice"),
])
def test_check_all_rejects_bad_repos(tmp_path, repos, message):
    dest = init(tmp_path)
    (dest / "hq.yml").write_text((dest / "hq.yml").read_text().replace("repos: []", f"repos: {repos}"))
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 1 and message in result.stdout, result.stdout


def test_check_all_rejects_leftover_projects(tmp_path):
    dest = init(tmp_path)
    (dest / "projects" / "demo").mkdir(parents=True)
    (dest / "projects" / "demo" / "project.yml").write_text("name: demo\nrepos: [my-org/demo]\n")
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 1 and "projects/ is no longer used" in result.stdout
    assert "hq.yml repos" in result.stdout


@pytest.mark.parametrize("args", [("projects",), ("check", "projects")])
def test_projects_commands_are_gone(tmp_path, args):
    result = run("--root", str(init(tmp_path)), *args)
    assert result.returncode == 2 and "invalid choice" in result.stderr


def test_packaged_files_are_clean():
    files = [SOURCE, *[f for f in (REPO / "cli" / "hq_templates").rglob("*") if f.is_file()]]
    hits = [f"{f}: {m}" for f in files for m in PERSONAL_TERMS.findall(f.name + f.read_text())]
    hits += [f"{f}: secret" for f in files if hq.SECRET_RE.search(f.read_text())]
    assert not hits


@pytest.mark.parametrize("change, message", [
    (lambda d: (d / "hq.yml").write_text((d / "hq.yml").read_text().replace("schema_version: 1", "schema_version: true")),
     "hq.yml: schema_version must be 1"),
    (lambda d: (d / "routing.yml").write_text(""), "routing.yml: must be a map"),
    (lambda d: (d / "routing.yml").write_text("{}"), "routing.yml: must be a map"),
])
def test_check_all_reports_broken_instance(tmp_path, change, message):
    dest = init(tmp_path)
    change(dest)
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 1 and message in result.stdout and "Traceback" not in result.stderr


def test_check_all_needs_no_routing_yml_but_checks_jflow_config(tmp_path):
    dest = init(tmp_path)
    (dest / "routing.yml").unlink()
    config = json.loads((REPO / ".jflow" / "config.json").read_text())
    (dest / ".jflow").mkdir()
    (dest / ".jflow" / "config.json").write_text(json.dumps(config))
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 0 and result.stdout == "all check passed\n", result.stdout
    config.setdefault("rules", {})["no_secrets"] = False
    (dest / ".jflow" / "config.json").write_text(json.dumps(config))
    result = run("--root", str(dest), "check", "all")
    assert result.returncode == 1 and ".jflow/config.json: rules.no_secrets is locked to true" in result.stdout


@pytest.mark.parametrize("dirname, flags", [("x", ["--name", " "]), (" ", [])])
def test_init_rejects_blank_name(tmp_path, dirname, flags):
    result = run("init", dirname, *flags, cwd=tmp_path)
    assert result.returncode == 1 and "blank" in result.stderr and not list(tmp_path.iterdir())


@pytest.mark.parametrize("jev_line", ["jev: false\n", ""])
def test_instance_keeps_jev_off(tmp_path, monkeypatch, jev_line):
    dest = init(tmp_path)
    (dest / "hq.yml").write_text((dest / "hq.yml").read_text().replace("jev: false\n", jev_line))
    monkeypatch.setenv("TYPESAFE_API_KEY", "fixture")
    monkeypatch.setattr(hq, "urlopen", lambda *a, **k: pytest.fail("work data sent to Jev"))
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("body"))
    assert hq.main(["--root", str(dest), "route", "--suggest", "--title", "t"]) == 1


@pytest.mark.parametrize("settings, brain", [
    ("brain: ../inst-brain\n", "inst-brain"),
    ("", None),  # #285 row 3: $HQ_BRAIN and ../hq-brain are never read
])
def test_brain_lookup_follows_hq_yml(tmp_path, monkeypatch, settings, brain):
    for name in ("hq-brain", "inst-brain"):
        (tmp_path / name / "raw").mkdir(parents=True)
    monkeypatch.setenv("HQ_BRAIN", str(tmp_path / "hq-brain"))
    inst = init(tmp_path)
    (inst / "hq.yml").write_text((inst / "hq.yml").read_text() + settings)
    if brain:
        assert hq.find_brain(None, inst) == (tmp_path / brain).resolve()
    else:
        with pytest.raises(hq.HqError, match=r"brain not found; pass --brain or set brain in hq\.yml"):
            hq.find_brain(None, inst)


def test_review_parse_needs_no_instance(tmp_path):
    result = subprocess.run([sys.executable, str(HQ), "review", "parse"], cwd=tmp_path, capture_output=True, text=True,
                            input="REVIEW round:1 rubric:none maker:a reviewer:b verdict:PASS\n")
    assert result.returncode == 0 and json.loads(result.stdout)[0]["verdict"] == "PASS"


def test_gate_workflow_passes_this_repos_gate(tmp_path):  # #75 row 5
    text = (REPO / ".github/workflows/needs-human.yml").read_text()
    assert "--gate-label needs-human --gate-column Escalated" in text
    workflow = yaml.safe_load(text)
    assert "pull_request" in workflow[True] and "pull_request_target" not in workflow[True]
    steps = workflow["jobs"]["gate"]["steps"]
    assert steps[0]["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    assert "ref" not in steps[1]["with"]  # remote checkout without ref pins the fetched hq repo's default branch
    for step in steps[:2]:
        assert "hq.yml" in str(step["with"]["sparse-checkout"])
    script = steps[-1]["run"]
    for layout in ("self", "fetched"):
        work = tmp_path / layout
        work.mkdir()
        bin_dir, runner_tmp, gh_log = work / "bin", work / "tmp", work / "gh.jsonl"
        bin_dir.mkdir()
        runner_tmp.mkdir()
        (bin_dir / "pip").write_text("#!/bin/sh\nexit 0\n")
        (bin_dir / "gh").write_text(
            f"#!{sys.executable}\nimport json, sys\n"
            f"open({str(gh_log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1:2] == ['api'] and len(sys.argv) >= 3 and sys.argv[2].startswith('repos/') and sys.argv[2].count('/') == 2:\n"
            "    print(json.dumps({'visibility': 'public', 'private': False}))\n"
        )
        for tool in ("pip", "gh"):
            (bin_dir / tool).chmod(0o755)
        base = work if layout == "self" else work / ".hq"
        base.mkdir(exist_ok=True)
        (base / "cli").symlink_to(REPO / "cli")
        (base / "hq.yml").write_text("schema_version: 1\nname: t\ngate_label: needs-human\ngate_column: Escalated\n"
                                     "owners: [alice, bob]\nrepos: []\n")
        env = {k: v for k, v in os.environ.items() if k != "HQ_ROOT"}
        env.update({"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": str(runner_tmp),
                    "EVENT": "comment", "ACTOR": "bob", "OWNER": "alice", "ISSUE_LABELS": "needs-human",
                    "PR_LABELS": "", "LABEL": "", "BODY": "/approve ok", "GITHUB_REPOSITORY": "alice/app",
                    "NUMBER": "7", "GH_TOKEN": "t"})
        res = subprocess.run(["bash", "-e", "-c", script], cwd=work, env=env, capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
        calls = [json.loads(line) for line in gh_log.read_text().splitlines()]
        assert any(c[:3] == ["api", "-X", "DELETE"] and "needs-human" in c[3] for c in calls), calls
        assert any("Approved by @bob" in " ".join(c) for c in calls), calls


@pytest.mark.parametrize("owners, event, actor, body, label, action, reply_parts", [  # #75 rows 2, 3, 4
    (["alice", "bob"], "comment", "bob", "/approve ok", "", "approve", ["Approved by @bob"]),
    (["alice", "bob"], "comment", "bob", "/reject not now", "", "reject", ["Rejected by @bob"]),
    (["alice", "bob"], "comment", "carol", "/approve ok", "", "refuse", ["@alice", "@bob"]),
    (["alice", "bob"], "unlabeled", "carol", "", "needs-human", "restore", ["@alice", "@bob"]),
    (None, "comment", "alice", "/approve ok", "", "approve", ["Approved by @alice"]),
    (None, "comment", "bob", "/approve ok", "", "refuse", ["@alice"]),
], ids=["second-approve", "second-reject", "non-owner-refuse", "non-owner-restore", "no-owners-owner", "no-owners-other"])
def test_gate_owners(tmp_path, owners, event, actor, body, label, action, reply_parts):
    dest = init(tmp_path)
    if owners is not None:
        cfg = yaml.safe_load((dest / "hq.yml").read_text())
        (dest / "hq.yml").write_text(yaml.safe_dump({**cfg, "owners": owners}, sort_keys=False))
    args = [sys.executable, str(HQ), "--root", str(dest), "gate", "--event", event, "--actor", actor,
            "--owner", "alice", "--labels", "needs-human"]
    if label:
        args += ["--label", label]
    res = subprocess.run(args, input=body, capture_output=True, text=True,
                         env={k: v for k, v in os.environ.items() if k != "HQ_ROOT"})
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["action"] == action and all(p in (out["reply"] or "") for p in reply_parts), out


@pytest.mark.parametrize("owners, codeowners, want_rc, want_text", [  # #75 row 7 + check-1#1
    (["alice"], "/roster.yml @alice\n/routing.yml @alice\n/.github/ @alice\n", 1, "hq.yml"),
    (["alice"], "/hq.yml @alice\n/roster.yml @alice\n/routing.yml @mallory\n/.github/ @alice\n", 1, "routing.yml"),
    (["alice"], None, 1, "CODEOWNERS"),
    (["alice"], "/hq.yml @alice\n/roster.yml @alice\n/routing.yml @alice\n/.github/ @alice\n", 0, "all check passed"),
    (None, None, 0, "all check passed"),
    (["alice"], "/hq.yml @org/team\n/roster.yml @alice\n/routing.yml @alice\n/.github/ @alice\n", 1, "hq.yml"),
    (["alice"], "* @alice\n/roster.yml @mallory\n", 1, "roster.yml"),
    (["alice"], "/hq.yml @alice\n/roster.yml @alice\n/routing.yml @alice\n/.github/ @alice\n"
     "/.github/workflows/ci.yml @bob\n", 1, ".github/workflows/ci.yml"),
    (["alice"], "/hq.yml @alice\n/roster.yml @alice\n/routing.yml @alice\n/.github/CODEOWNERS @alice\n"
     "/.github/workflows/needs-human.yml @alice\n", 1, ".github/"),
], ids=["missing-hq", "non-owner-routing", "no-codeowners", "full-coverage", "no-owners-no-codeowners",
        "team-handle-rejected", "last-rule-wins", "github-workflow-override", "github-probes-only"])
def test_check_all_codeowners(tmp_path, owners, codeowners, want_rc, want_text):
    dest = init(tmp_path)
    (dest / ".github" / "workflows" / "ci.yml").write_text("name: ci\n")
    if owners is not None:
        cfg = yaml.safe_load((dest / "hq.yml").read_text())
        (dest / "hq.yml").write_text(yaml.safe_dump({**cfg, "owners": owners}, sort_keys=False))
    if codeowners is not None:
        (dest / ".github" / "CODEOWNERS").write_text(codeowners)
    res = run("--root", str(dest), "check", "all")
    assert res.returncode == want_rc and want_text in res.stdout, res.stdout + res.stderr


@pytest.mark.parametrize("owners", [  # #75 row 8
    "alice",
    [],
    ["not a login!"],
    ["alice", "Alice"],
], ids=["text", "empty", "bad-login", "duplicate-casefold"])
def test_check_all_rejects_bad_owners(tmp_path, owners):
    dest = init(tmp_path)
    cfg = yaml.safe_load((dest / "hq.yml").read_text())
    (dest / "hq.yml").write_text(yaml.safe_dump({**cfg, "owners": owners}, sort_keys=False))
    res = run("--root", str(dest), "check", "all")
    assert res.returncode == 1 and "owners" in res.stdout, res.stdout + res.stderr


def test_board_workflows_are_one_generic_file(tmp_path):
    init(tmp_path, "work")  # the instance's folder name
    copies = [REPO / ".github/workflows/board.yml", tmp_path / "work/.github/workflows/board.yml"]
    text = copies[0].read_text()
    assert all(c.read_text() == text for c in copies[1:])
    assert not re.search(r"John|johnviklund", text)
    workflow = yaml.safe_load(text)
    assert {"assigned", "unassigned"} <= set(workflow[True]["issues"]["types"])
    assert "pull_request" in workflow[True] and "pull_request_target" not in workflow[True]
    assert workflow["jobs"]["sync"]["steps"][0]["with"]["ref"] == "${{ github.event.repository.default_branch }}"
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


# ---- hq instance: which instance owns the repo I am in

def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def instance_with(tmp_path, name, *repos):
    dest = init(tmp_path, name)
    cfg = yaml.safe_load((dest / "hq.yml").read_text())
    (dest / "hq.yml").write_text(yaml.safe_dump({**cfg, "repos": list(repos)}))
    return dest


def repo_at(path, nwo):
    path.mkdir(parents=True)
    git(path, "init", "-q")
    git(path, "remote", "add", "origin", f"git@github.com:{nwo}.git")
    git(path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
    return path


def hq_instance(*args, cwd, hq_root=None):
    env = {k: v for k, v in os.environ.items() if k != "HQ_ROOT"}
    if hq_root:
        env["HQ_ROOT"] = str(hq_root)
    return subprocess.run([sys.executable, str(HQ), *args], capture_output=True, text=True, cwd=cwd, env=env)


def test_instance_finds_a_sibling_instance(tmp_path):  # row 1
    inst = instance_with(tmp_path, "inst", "owner/app")
    result = hq_instance("instance", cwd=repo_at(tmp_path / "app", "owner/app"))
    assert result.returncode == 0 and result.stdout.strip() == str(inst.resolve()), result.stderr


def test_instance_precedence_and_json(tmp_path):  # row 2
    a = instance_with(tmp_path / "x", "a", "owner/app")
    b = instance_with(tmp_path / "y", "b", "owner/app")
    app = repo_at(tmp_path / "z" / "app", "owner/app")
    git(app, "config", "hq.root", str(a))

    def found(*flags, hq_root=None):
        result = hq_instance(*flags, "instance", "--json", cwd=app, hq_root=hq_root)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    assert found() == {"root": str(a.resolve()), "name": "a", "repo": "owner/app", "brain": None}
    (tmp_path / "x" / "b" / "raw").mkdir(parents=True)
    (a / "hq.yml").write_text((a / "hq.yml").read_text() + "brain: ../b\n")
    assert found()["brain"] == str((tmp_path / "x" / "b").resolve())
    assert found(hq_root=b)["root"] == str(b.resolve())
    assert found("--root", str(a), hq_root=b)["name"] == "a"


def test_instance_from_a_subdirectory_and_a_linked_worktree(tmp_path):  # row 3
    inst = instance_with(tmp_path / "home", "inst", "owner/app")
    app = repo_at(tmp_path / "home" / "app", "owner/app")
    tree = tmp_path / "elsewhere" / "app-wt"
    git(app, "worktree", "add", "-q", "-b", "wt", str(tree))
    (tree / "a" / "b").mkdir(parents=True)
    for cwd in (tree, tree / "a" / "b"):
        result = hq_instance("instance", cwd=cwd)
        assert result.returncode == 0 and result.stdout.strip() == str(inst.resolve()), result.stderr


@pytest.mark.parametrize("use_env", [False, True])
def test_instance_rejects_an_unconnected_repo(tmp_path, use_env):  # row 4
    inst = instance_with(tmp_path, "inst", "owner/app")
    other = repo_at(tmp_path / "other", "owner/other")
    result = hq_instance("instance", cwd=other, hq_root=inst if use_env else None)
    assert result.returncode != 0 and result.stdout == "" and "owner/other is not connected" in result.stderr


def test_instance_refuses_to_pick_between_two_owners(tmp_path):  # row 5
    one, two = instance_with(tmp_path, "one", "owner/app"), instance_with(tmp_path, "two", "owner/app")
    result = hq_instance("instance", cwd=repo_at(tmp_path / "app", "owner/app"))
    assert result.returncode != 0 and result.stdout == ""
    assert str(one.resolve()) in result.stderr and str(two.resolve()) in result.stderr and "hq.root" in result.stderr


@pytest.mark.parametrize("how", ["flag", "env"])
def test_instance_relative_root_is_from_the_cwd(tmp_path, how):  # check-1 defect 1
    inst = instance_with(tmp_path, "inst", "owner/app")
    src = repo_at(tmp_path / "app", "owner/app") / "src"
    src.mkdir()
    flags = ("--root", "../../inst") if how == "flag" else ()
    result = hq_instance(*flags, "instance", "--repo", ".", cwd=src, hq_root="../../inst" if how == "env" else None)
    assert result.returncode == 0 and result.stdout.strip() == str(inst.resolve()), result.stderr


def test_instance_symlinked_sibling_is_one_owner(tmp_path):  # check-1 defect 2
    inst = instance_with(tmp_path, "inst", "owner/app")
    (tmp_path / "alias").symlink_to(inst)
    result = hq_instance("instance", cwd=repo_at(tmp_path / "app", "owner/app"))
    assert result.returncode == 0 and result.stdout.strip() == str(inst.resolve()), result.stderr


def test_instance_skips_a_broken_unrelated_sibling(tmp_path):  # check-1 defect 3
    (tmp_path / "aaa").mkdir()
    (tmp_path / "aaa" / "hq.yml").write_text(yaml.safe_dump({"schema_version": 1, "gate_label": "", "repos": ["someone/else"]}))
    inst = instance_with(tmp_path, "inst", "owner/app")
    result = hq_instance("instance", cwd=repo_at(tmp_path / "app", "owner/app"))
    assert result.returncode == 0 and result.stdout.strip() == str(inst.resolve()), result.stderr


def test_batch_supervision_instructions_match_hq_and_init(tmp_path):  # #301 rows 1-4
    dest = init(tmp_path)
    hq_batch = hq.section((REPO / "AGENTS.md").read_text(encoding="utf-8"), "Supervising a batch")
    init_batch = hq.section((dest / "AGENTS.md").read_text(encoding="utf-8"), "Supervising a batch")
    assert hq_batch and init_batch and hq_batch.strip() == init_batch.strip()
    assert len(hq_batch.strip().splitlines()) <= 15
    lower = hq_batch.lower()
    for phrase in (
        "requested order", "reuse an existing run", "merged before starting a dependent",
        "flag any conflict before overlap", "let independent authorized items continue",
        "eligible builders", "independent checker from another vendor",
        "coordinator patch", "conductor.py <issue_url> --repo <worktree> --finding file",
        "existing `worktree` from `hq context`", "private notes and secrets out of `file`",
        "finding never replaces a human answer", "never invent an answer", "recommendation",
        "hq conduct <repo>#<n> --answer", "current head sha",
        "stale proof", "pending or failing checks", "board mismatch",
        "instead of repairing the board", "private notes out of public",
        "attribution", "review and merge order", "outstanding decisions",
    ):
        assert phrase in lower, phrase
    assert "through `hq conduct`" not in lower
