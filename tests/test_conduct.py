"""hq context and hq conduct: drive a connected repo's issue from the instance repo (#117)."""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import hq
import pytest
import yaml
from conftest import copy_roster

HQ = Path(hq.__file__)
REPO = Path(__file__).resolve().parent.parent
JFLOW = next((p for p in (Path.home() / ".gemini" / "config" / "skills" / "jflow" / "scripts" / "jflow.py",
                          Path.home() / ".claude" / "skills" / "jflow" / "scripts" / "jflow.py") if p.is_file()), None)
STUB = """import json, os, subprocess, sys
if "--help" in sys.argv:
    print("usage: conductor [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}] [--lane L] [--selection-policy P]")
    sys.exit(0)
repo = sys.argv[sys.argv.index("--repo") + 1]
open(os.path.join(repo, "stub-was-here"), "w").write("x")
cfg = os.environ.get("JFLOW_CONFIG")
entry = {"argv": sys.argv[1:], "cwd": os.getcwd(), "jflow_config": cfg,
         "config": json.load(open(cfg)) if cfg and os.path.exists(cfg) else None}
if os.environ.get("STUB_JFLOW"):
    out = subprocess.run([sys.executable, os.environ["STUB_JFLOW"], "seat", "build", "--repo", repo],
                         capture_output=True, text=True, check=True).stdout
    entry["seat_build"] = json.loads(out)
with open(os.environ["STUB_LOG"], "a") as f:
    f.write(json.dumps(entry) + "\\n")
if os.environ.get("STUB_CLOG"):  # conductor's own log lines for this run, where the real one writes them
    git_dir = subprocess.run(["git", "-C", repo, "rev-parse", "--absolute-git-dir"], capture_output=True,
                             text=True).stdout.strip()
    clog = os.path.join(git_dir, "jflow", sys.argv[1].rsplit("/", 1)[1])
    os.makedirs(clog, exist_ok=True)
    with open(os.path.join(clog, "conductor.jsonl"), "a") as f:
        f.write(os.environ["STUB_CLOG"])
sys.exit(int(os.environ.get("STUB_EXIT", "0")))
"""


def offline_gh(bins):
    bins.mkdir()
    (bins / "gh").write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "a = sys.argv[1:]\n"
        "if a[:1] == ['api'] and len(a) >= 2 and a[1].startswith('repos/') and a[1].count('/') == 2:\n"
        "    print(json.dumps({'visibility': 'public', 'private': False, 'default_branch': 'main'}))\n"
        "    sys.exit(0)\n"
        "sys.exit('gh: offline stub')\n"
    )
    (bins / "gh").chmod(0o755)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """A workspace folder holding an instance repo `inst` and whatever target repos a test adds."""
    bins = tmp_path / "gh-bin"
    offline_gh(bins)
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@t", "XDG_STATE_HOME": str(tmp_path / "state"),
                       "STUB_LOG": str(tmp_path / "stub.jsonl"), "GITHUB_REPOSITORY": "org/inst",
                       "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("HQ_ROOT", raising=False)
    monkeypatch.delenv("HQ_CONDUCTOR", raising=False)
    monkeypatch.delenv("JFLOW_CONFIG", raising=False)
    monkeypatch.delenv("STUB_JFLOW", raising=False)
    (tmp_path / "stub.py").write_text(STUB)
    return tmp_path


def instance(ws, repos=None, projects=None):
    inst = ws / "work" / "inst"
    inst.mkdir(parents=True)
    cfg = {"schema_version": 1, "name": "inst", "gate_label": "needs-human",
           "gate_column": "Escalated", "jev": True, "hosted_agents": True}
    if repos is not None:
        cfg["repos"] = repos
    (inst / "hq.yml").write_text(yaml.safe_dump(cfg))
    (inst / "AGENTS.md").write_text("# inst\n")
    for name, project_repos in (projects or {}).items():  # leftover projects/ files, which hq ignores
        (inst / "projects" / name).mkdir(parents=True)
        (inst / "projects" / name / "project.yml").write_text(yaml.safe_dump({"name": name, "repos": project_repos}))
    return inst


def target_repo(path, repo):
    path.mkdir(parents=True)
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", f"git@github.com:{repo}.git"]):
        subprocess.run(["git", "-C", str(path), *args], check=True)
    (path / "AGENTS.md").write_text("# target\n")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    # Callers immediately copy .git or seed synthetic worktrees. Leave no detached maintenance racing either.
    subprocess.run(["git", "-C", str(path), "-c", "maintenance.auto=false", "-c", "gc.auto=0",
                    "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], check=True)
    return path


def run(*args, cwd):
    return subprocess.run([sys.executable, str(HQ), *args], capture_output=True, text=True, cwd=cwd)


def conduct(ws, inst, target, *extra):
    return run("conduct", target, "--conductor", str(ws / "stub.py"), *extra, cwd=inst)


def stub_calls(ws):
    log = ws / "stub.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def branch(path):
    return subprocess.run(["git", "-C", str(path), "branch", "--show-current"],
                          capture_output=True, text=True, check=True).stdout.strip()


def test_context_and_conduct_from_the_instance(ws):
    inst = instance(ws, repos=["org/demo"])
    demo = target_repo(ws / "work" / "demo", "org/demo")
    result = run("context", "org/demo#42", "--json", cwd=inst)
    assert result.returncode == 0, result.stderr
    ctx = json.loads(result.stdout)
    assert ctx["checkout"] == ctx["jflow_repo"] == str(demo)
    assert ctx["issue_url"] == "https://github.com/org/demo/issues/42"
    assert ctx["docs"]["instance"]["AGENTS.md"] == str(inst.resolve() / "AGENTS.md")
    assert ctx["docs"]["target"]["AGENTS.md"] == str(demo / "AGENTS.md")
    assert ctx["docs"]["target"]["PRODUCT.md"] is None

    result = conduct(ws, inst, "org/demo#42")
    assert result.returncode == 0, result.stderr
    [call] = stub_calls(ws)
    worktree = Path(call["argv"][call["argv"].index("--repo") + 1])
    assert call["argv"][0] == ctx["issue_url"] and str(worktree) == ctx["worktree"]
    assert call["cwd"] == str(inst) and branch(worktree) == "jflow/42" and (worktree / "stub-was-here").exists()
    agents = (REPO / "AGENTS.md").read_text()
    assert "hq context" in agents and "hq conduct" in agents


@pytest.mark.parametrize("repos, projects, target, want", [
    (["org/demo"], None, "demo#7", "org/demo"),
    (["org/demo"], None, "ORG/DEMO#7", "org/demo"),
    ([], {"p": ["org/demo"]}, "demo#7", None),
    ([], {"p": ["org/demo"]}, "org/demo#8", None),
    (None, {"p": ["org/demo"]}, "demo#9", None),
    (["org/demo"], {"p": ["org/other"]}, "other#9", None),
    (["team-a/app", "team-b/app"], None, "app#5", None),
])
def test_resolve_target(tmp_path, repos, projects, target, want):
    inst = instance(tmp_path, repos=repos, projects=projects)
    if want:
        assert hq.resolve_target(inst, target) == (want, int(target.split("#")[1]))
    else:
        with pytest.raises(hq.HqError) as e:
            hq.resolve_target(inst, target)
        name = target.split("#")[0]
        assert f"'{name}'" in str(e.value)
        if name == "app":
            assert "team-a/app" in str(e.value) and "team-b/app" in str(e.value)


def test_checkout_lookup(ws):
    inst = instance(ws, repos=["org/demo", "org/side", "org/gone"])
    sibling = target_repo(ws / "work" / "demo", "org/demo")
    mapped = target_repo(ws / "elsewhere" / "demo", "org/demo")
    side = target_repo(ws / "work" / "side", "org/side")
    (inst / ".hq").mkdir()
    (inst / ".hq" / "repos.yml").write_text(f"org/demo: {mapped}\n")
    assert hq.find_checkout(inst, "org/demo") == mapped
    assert hq.find_checkout(inst, "org/side") == side
    assert sibling.exists()
    before = sorted(p.name for p in (ws / "work").iterdir())
    result = run("context", "gone#1", cwd=inst)
    assert result.returncode == 1
    assert "git clone https://github.com/org/gone.git" in result.stderr and "repos.yml" in result.stderr
    assert sorted(p.name for p in (ws / "work").iterdir()) == before


def linked_worktree(ws, inst):
    """`inst` as a committed git repo of org/inst, plus a linked worktree of it outside its folder."""
    if not (inst / ".git").exists():
        subprocess.run(["git", "-C", str(inst), "init", "-q", "-b", "main"], check=True)
        subprocess.run(["git", "-C", str(inst), "remote", "add", "origin", "git@github.com:org/inst.git"], check=True)
    for args in (["add", "."], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(inst), *args], check=True)
    wt = ws / "state" / "worktrees" / "inst" / "1"
    subprocess.run(["git", "-C", str(inst), "worktree", "add", "-q", "--detach", str(wt)], check=True)
    return wt


def test_linked_worktree_finds_the_main_checkouts(ws):
    inst = instance(ws, repos=["org/inst", "org/abs", "org/rel", "org/side"])
    wt = linked_worktree(ws, inst)
    absolute = target_repo(ws / "elsewhere" / "abs", "org/abs")
    target_repo(ws / "work" / "rel-dir", "org/rel")
    side = target_repo(ws / "work" / "side", "org/side")
    (inst / ".hq").mkdir()
    (inst / ".hq" / "repos.yml").write_text(f"org/abs: {absolute}\norg/rel: ../rel-dir\n")
    for repo, want in (("org/abs", absolute), ("org/rel", ws / "work" / "rel-dir"), ("org/side", side)):
        assert hq.find_checkout(inst, repo) == hq.find_checkout(wt, repo) == want.resolve()
    assert hq.scores_repos(wt).count(str(inst.resolve())) == 0  # the instance's own runs are read once, from wt


def test_worktree_lookup_order_and_broken_maps(ws):
    inst = instance(ws, repos=["org/abs"])
    wt = linked_worktree(ws, inst)
    target_repo(ws / "state" / "worktrees" / "inst" / "abs", "org/abs")  # a sibling of the worktree
    mapped = target_repo(ws / "mapped", "org/abs")
    override = target_repo(ws / "override", "org/abs")
    (inst / ".hq").mkdir()
    (inst / ".hq" / "repos.yml").write_text(f"org/abs: {mapped}\n")
    assert hq.find_checkout(wt, "org/abs") == mapped
    (wt / ".hq").mkdir()
    (wt / ".hq" / "repos.yml").write_text(f"org/abs: {override}\n")
    assert hq.find_checkout(wt, "org/abs") == override
    (wt / ".hq" / "repos.yml").unlink()
    for broken in ("org/abs: [", f"org/abs: {ws}\n"):
        (inst / ".hq" / "repos.yml").write_text(broken)
        with pytest.raises(hq.HqError, match=r"repos\.yml"):
            hq.find_checkout(wt, "org/abs")


def test_conduct_leaves_the_main_checkout_alone(ws):
    inst = instance(ws, repos=["org/demo"])
    demo = target_repo(ws / "work" / "demo", "org/demo")
    subprocess.run(["git", "-C", str(demo), "switch", "-qc", "feature"], check=True)
    (demo / "AGENTS.md").write_text("# edited\n")
    (demo / "untracked.txt").write_text("mine")
    result = conduct(ws, inst, "org/demo#9")
    assert result.returncode == 0, result.stderr
    assert branch(demo) == "feature" and (demo / "AGENTS.md").read_text() == "# edited\n"
    assert (demo / "untracked.txt").read_text() == "mine" and not (demo / "stub-was-here").exists()
    [call] = stub_calls(ws)
    worktree = Path(call["argv"][call["argv"].index("--repo") + 1])
    assert worktree != demo and branch(worktree) == "jflow/9"


def test_conduct_reuses_the_worktree_and_forwards(ws, monkeypatch):
    inst = instance(ws, repos=["org/demo"])
    demo = target_repo(ws / "work" / "demo", "org/demo")
    monkeypatch.setenv("STUB_EXIT", "2")
    assert conduct(ws, inst, "org/demo#12").returncode == 2
    monkeypatch.setenv("STUB_EXIT", "0")
    assert conduct(ws, inst, "org/demo#12", "--answer", "yes").returncode == 0
    first, second = stub_calls(ws)
    assert first["argv"][first["argv"].index("--repo") + 1] == second["argv"][second["argv"].index("--repo") + 1]
    assert "--answer" not in first["argv"] and second["argv"][-2:] == ["--answer", "yes"]
    worktrees = subprocess.run(["git", "-C", str(demo), "worktree", "list"], capture_output=True, text=True).stdout
    assert len(worktrees.splitlines()) == 2


def test_projects_folder_is_no_fallback(ws):
    inst = instance(ws, repos=[], projects={"p": ["o/r"]})
    target_repo(ws / "work" / "r", "o/r")
    for target in ("r#1", "o/r#1"):
        assert run("context", target, cwd=inst).returncode == 1
    (inst / "hq.yml").write_text((inst / "hq.yml").read_text().replace("repos: []", "repos: [o/r]"))
    result = run("context", "r#1", cwd=inst)
    assert result.returncode == 0 and f"checkout: {ws / 'work' / 'r'}" in result.stdout, result.stderr


def test_ambiguous_name_creates_no_worktree(ws):
    inst = instance(ws, repos=["team-a/app", "team-b/app"])
    for result in (run("context", "app#5", cwd=inst), conduct(ws, inst, "app#5")):
        assert result.returncode == 1 and "team-a/app" in result.stderr and "team-b/app" in result.stderr
    assert not (ws / "state").exists() and not stub_calls(ws)


def test_unreadable_hq_yml_refuses_before_conductor(ws):
    inst = instance(ws, repos=["org/outside"])
    target_repo(ws / "work" / "outside", "org/outside")
    (inst / "hq.yml").write_text("schema_version: 1\nrepos: [org/allowed\n")
    result = conduct(ws, inst, "org/outside#13")
    assert result.returncode == 1 and "hq.yml" in result.stderr
    assert not (ws / "state").exists() and not stub_calls(ws)


def test_conduct_records_answers_and_never_forwards_reason(ws, monkeypatch):  # queue-decisions row 3
    inst = instance(ws, repos=["org/demo"])
    target_repo(ws / "work" / "demo", "org/demo")
    log = inst / "scores" / "decisions.jsonl"
    bare = conduct(ws, inst, "org/demo#12", "--answer", "no")
    assert bare.returncode == 1 and "--reason" in bare.stderr and not stub_calls(ws) and not log.exists()
    monkeypatch.setenv("STUB_EXIT", "2")
    assert conduct(ws, inst, "org/demo#12", "--answer", "no", "--reason", "split into two PRs").returncode == 2
    monkeypatch.setenv("STUB_EXIT", "0")
    assert conduct(ws, inst, "org/demo#12", "--answer", "yes", "--reason", "looks safe").returncode == 0
    monkeypatch.setenv("STUB_EXIT", "1")  # conductor failed before it took the answer
    assert conduct(ws, inst, "org/demo#12", "--answer", "A").returncode == 1
    assert all("--reason" not in call["argv"] for call in stub_calls(ws))
    assert stub_calls(ws)[1]["argv"][-2:] == ["--answer", "yes"]
    records = [json.loads(line) for line in log.read_text().splitlines()]
    assert [(r["decision"], r["reason"], r["target"]) for r in records] == [
        ("reject", "split into two PRs", "#12"), ("approve", "looks safe", "#12")]


@pytest.mark.parametrize("answer, clog, code, want", [
    # check-1 defect 1: conductor refuses any wait-point answer but yes, so ok is a rejection
    ("ok", {"event": "stop", "exit": 2, "reason": "Not approved: the answer was not yes"}, 2, "reject"),
    # check-1 defect 2: the yes was committed before a later step failed, so it still counts
    ("yes", {"event": "answer", "point": "gate"}, 1, "approve"),
    ("A", {"event": "answer", "point": None, "words": "A"}, 0, "answer"),
])
def test_conduct_records_what_conductor_logged(ws, monkeypatch, answer, clog, code, want):
    inst = instance(ws, repos=["org/demo"])
    target_repo(ws / "work" / "demo", "org/demo")
    monkeypatch.setenv("STUB_CLOG", json.dumps({"v": 1, "step": "conductor", **clog}) + "\n")
    monkeypatch.setenv("STUB_EXIT", str(code))
    if answer != "yes":
        assert conduct(ws, inst, "org/demo#12", "--answer", answer).returncode == 1 and not stub_calls(ws)
    assert conduct(ws, inst, "org/demo#12", "--answer", answer, "--reason", "why").returncode == code
    [record] = [json.loads(line) for line in (inst / "scores" / "decisions.jsonl").read_text().splitlines()]
    assert (record["decision"], record["reason"]) == (want, "why")


def add_roster(inst: Path, *, build_model="gemini-4-neon", build_harness="antigravity", build_vendor="google",
               repos_override=None, brain=None):
    for directory in ("agents", "harnesses"):
        shutil.copytree(REPO / directory, inst / directory)
    copy_roster(REPO / "roster.yml", inst / "roster.yml")
    roster = yaml.safe_load((inst / "roster.yml").read_text())
    roster["seats"]["build"].update(harness=build_harness, model=build_model, vendor=build_vendor, effort="high")
    if repos_override is not None:
        roster["repos"] = repos_override
    (inst / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False))
    if brain is not None:
        cfg = yaml.safe_load((inst / "hq.yml").read_text())
        cfg["brain"] = brain
        (inst / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False))


def commit_stale_config(repo_path: Path, data: dict) -> str:
    (repo_path / ".jflow").mkdir(exist_ok=True)
    text = json.dumps(data, indent=2) + "\n"
    (repo_path / ".jflow" / "config.json").write_text(text)
    subprocess.run(["git", "-C", str(repo_path), "add", ".jflow/config.json"], check=True)
    subprocess.run(["git", "-C", str(repo_path), "commit", "-qm", "stale jflow config"], check=True)
    return text


def test_conduct_roster_jflow_config_overrides_stale_repo_config(ws, monkeypatch):  # #238 row 1
    inst = instance(ws, repos=["org/demo"])
    add_roster(inst)
    demo = target_repo(ws / "work" / "demo", "org/demo")
    stale_text = commit_stale_config(demo, {
        "schema_version": 1,
        "seats": {"build": {"model": "claude-opus-5-5", "vendor": "anthropic", "effort": "medium", "fallback": None}},
    })
    if JFLOW:
        monkeypatch.setenv("STUB_JFLOW", str(JFLOW))
    result = conduct(ws, inst, "org/demo#7")
    assert result.returncode == 0, result.stderr
    [call] = stub_calls(ws)
    worktree = Path(call["argv"][call["argv"].index("--repo") + 1])
    git_dir = Path(subprocess.run(["git", "-C", str(worktree), "rev-parse", "--absolute-git-dir"],
                                  capture_output=True, text=True, check=True).stdout.strip())
    assert Path(call["jflow_config"]).resolve().is_relative_to(git_dir / "jflow" / "7")
    assert call["config"]["seats"]["build"]["model"] == "gemini-4-neon"
    if JFLOW:
        assert call["seat_build"]["model"] == "gemini-4-neon"
    assert (demo / ".jflow" / "config.json").read_text() == stale_text


def test_conduct_runtime_config_beats_stale_repo_and_caller_env_and_updates_on_rerun(ws, monkeypatch):  # #238 row 2
    inst = instance(ws, repos=["org/demo"])
    override = {"org/demo": {"seats": {"build": {
        "role": "builder", "harness": "antigravity", "model": "gemini-4-neon", "vendor": "google",
        "effort": "high", "fallback": None, "reason": "demo uses gemini",
    }}}}
    add_roster(inst, build_model="claude-opus-5-5", build_harness="claude-code", build_vendor="anthropic",
               repos_override=override)
    demo = target_repo(ws / "work" / "demo", "org/demo")
    commit_stale_config(demo, {
        "schema_version": 1,
        "seats": {
            "build": {"model": "claude-opus-5-5", "vendor": "anthropic", "effort": "medium", "fallback": None},
            "done": {"model": "claude-opus-5-5", "vendor": "anthropic", "effort": "medium", "fallback": None},
        },
        "different_vendors": False,
        "other_vendor": {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None},
        "knowledge": {"command": ["old", "provider"]},
    })
    caller_cfg = ws / "caller-config.json"
    caller_cfg.write_text(json.dumps({
        "schema_version": 1,
        "seats": {"build": {"model": "claude-haiku-5-5", "vendor": "anthropic", "effort": "low", "fallback": None}},
    }))
    monkeypatch.setenv("JFLOW_CONFIG", str(caller_cfg))
    if JFLOW:
        monkeypatch.setenv("STUB_JFLOW", str(JFLOW))

    assert conduct(ws, inst, "org/demo#8").returncode == 0
    first = stub_calls(ws)[-1]
    assert first["jflow_config"] != str(caller_cfg)
    assert first["config"]["seats"]["build"]["model"] == "gemini-4-neon"
    assert first["config"]["seats"]["done"]["model"] == "gemini-4-neon"
    assert first["config"]["different_vendors"] is True
    assert first["config"]["knowledge"] is None
    if JFLOW:
        assert first["seat_build"]["model"] == "gemini-4-neon"

    # Edit roster.yml and rerun; non-trial reruns pick up the new seat.
    roster = yaml.safe_load((inst / "roster.yml").read_text())
    roster["repos"]["org/demo"]["seats"]["build"].update(
        harness="claude-code", model="claude-sonnet-5-5", vendor="anthropic", effort="medium")
    (inst / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False))
    assert conduct(ws, inst, "org/demo#8").returncode == 0
    second = stub_calls(ws)[-1]
    assert second["config"]["seats"]["build"]["model"] == "claude-sonnet-5-5"
    if JFLOW:
        assert second["seat_build"]["model"] == "claude-sonnet-5-5"


def test_context_writes_roster_jflow_config_outside_git_trees(ws):  # #238 row 5
    inst = instance(ws, repos=["org/demo"])
    for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(inst), *args], check=True)
    add_roster(inst, brain="../brain")
    subprocess.run(["git", "-C", str(inst), "add", "."], check=True)
    subprocess.run(["git", "-C", str(inst), "commit", "-qm", "roster"], check=True)
    demo = target_repo(ws / "work" / "demo", "org/demo")
    commit_stale_config(demo, {
        "schema_version": 1,
        "seats": {"spec": {"model": "claude-haiku-5-5", "vendor": "anthropic", "effort": "low", "fallback": None}},
        "knowledge": None,
    })
    plain = run("context", "org/demo#7", cwd=inst)
    assert plain.returncode == 0, plain.stderr
    as_json = run("context", "org/demo#7", "--json", cwd=inst)
    assert as_json.returncode == 0, as_json.stderr
    ctx = json.loads(as_json.stdout)
    cfg_path = Path(ctx["jflow_config"])
    assert cfg_path.is_file() and f"jflow_config: {cfg_path}" in plain.stdout
    assert not cfg_path.resolve().is_relative_to(inst.resolve())
    assert not cfg_path.resolve().is_relative_to(demo.resolve())
    for repo_dir in (inst, demo):
        assert subprocess.run(["git", "-C", str(repo_dir), "status", "--porcelain"],
                              capture_output=True, text=True, check=True).stdout == ""
    data = json.loads(cfg_path.read_text())
    assert data["seats"]["spec"]["model"] == "gemini-4-neon"
    assert data["knowledge"] == hq.KNOWLEDGE
    if JFLOW:
        seat = json.loads(subprocess.run(
            [sys.executable, str(JFLOW), "seat", "spec", "--repo", ctx["jflow_repo"], "--config", str(cfg_path)],
            capture_output=True, text=True, check=True).stdout)
        assert seat["model"] == "gemini-4-neon"
    for path in (REPO / "AGENTS.md", REPO / "cli" / "hq_templates" / "AGENTS.md"):
        text = path.read_text()
        assert "--config <jflow_config>" in text and "--repo <jflow_repo>" in text


def test_invalid_roster_fails_fast_and_missing_roster_falls_back(ws):  # #238 row 6
    inst = instance(ws, repos=["org/demo"])
    demo = target_repo(ws / "work" / "demo", "org/demo")
    commit_stale_config(demo, {
        "schema_version": 1,
        "seats": {"build": {"model": "claude-sonnet-5-5", "vendor": "anthropic", "effort": "medium", "fallback": None}},
    })
    # Missing roster.yml succeeds with jflow_config null/(none) and leaves JFLOW_CONFIG unset.
    plain = run("context", "org/demo#7", cwd=inst)
    as_json = run("context", "org/demo#7", "--json", cwd=inst)
    assert plain.returncode == 0 and "jflow_config: (none)" in plain.stdout
    assert as_json.returncode == 0 and json.loads(as_json.stdout)["jflow_config"] is None
    ok = conduct(ws, inst, "org/demo#7")
    assert ok.returncode == 0, ok.stderr
    assert stub_calls(ws)[-1]["jflow_config"] is None

    # Invalid roster.yml fails fast on both context and conduct without launching conductor.
    before_calls = len(stub_calls(ws))
    (inst / "roster.yml").write_text("schema_version: 1\nseats: not-a-map\n")
    bad_ctx = run("context", "org/demo#8", cwd=inst)
    bad_run = conduct(ws, inst, "org/demo#8")
    assert bad_ctx.returncode == 1 and "roster.yml" in bad_ctx.stderr
    assert bad_run.returncode == 1 and "roster.yml" in bad_run.stderr
    assert len(stub_calls(ws)) == before_calls
    assert not (ws / "state" / "hq" / "worktrees" / "org" / "demo" / "8").exists()


def _git_status(path: Path) -> str:
    return subprocess.run(["git", "-C", str(path), "status", "--porcelain=v1"],
                          capture_output=True, text=True, check=True).stdout


def _commit_web_gitignore(repo_dir: Path, gitignore: str) -> None:
    (repo_dir / "web").mkdir(exist_ok=True)
    (repo_dir / "web" / ".gitignore").write_text(gitignore, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo_dir), "add", "web/.gitignore"], check=True)
    subprocess.run(["git", "-C", str(repo_dir), "commit", "-qm", "add web gitignore"], check=True)


def test_jflow_worktree_links_web_node_modules_regression_235(ws):  # #262 rows 1, 2, 7; #235 & check-1#1 regression
    app_cfg = json.loads((REPO / "web" / "tsconfig.app.json").read_text(encoding="utf-8"))
    node_cfg = json.loads((REPO / "web" / "tsconfig.node.json").read_text(encoding="utf-8"))
    pkg_cfg = json.loads((REPO / "web" / "package.json").read_text(encoding="utf-8"))
    app_info = app_cfg["compilerOptions"]["tsBuildInfoFile"]
    node_info = node_cfg["compilerOptions"]["tsBuildInfoFile"]
    assert app_info == "./.tmp/tsconfig.app.tsbuildinfo"
    assert node_info == "./.tmp/tsconfig.node.tsbuildinfo"
    assert "--configLoader runner" in pkg_cfg["scripts"]["build"]

    checkout = target_repo(ws / "work" / "hq", "johnviklund/hq")
    _commit_web_gitignore(checkout, (REPO / "web" / ".gitignore").read_text(encoding="utf-8"))
    (checkout / "web" / "node_modules" / "pkg").mkdir(parents=True)
    (checkout / "web" / "node_modules" / "pkg" / "index.js").write_text("export default 1;\n", encoding="utf-8")
    assert _git_status(checkout) == ""

    wt, created = hq.jflow_worktree(checkout, "johnviklund/hq", 235)
    target = wt / "web" / "node_modules"
    assert created is True
    assert target.is_symlink() and target.readlink() == checkout / "web" / "node_modules"
    assert (target / "pkg" / "index.js").is_file()
    assert _git_status(wt) == ""

    for root in (wt, checkout):
        for rel in (app_info, node_info):
            info = root / "web" / rel
            info.parent.mkdir(parents=True, exist_ok=True)
            info.write_text("{}\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(wt), "add", "-A"], check=True)
    assert _git_status(wt) == ""
    assert _git_status(checkout) == ""


def test_jflow_worktree_respects_git_check_ignore(ws):  # #262 row 3
    slash = target_repo(ws / "work" / "slash", "org/slash")
    _commit_web_gitignore(slash, "node_modules/\n")
    (slash / "web" / "node_modules").mkdir()
    wt_slash, _ = hq.jflow_worktree(slash, "org/slash", 11)
    slash_nm = wt_slash / "web" / "node_modules"
    assert not slash_nm.exists() and not slash_nm.is_symlink()
    assert _git_status(wt_slash) == ""

    plain = target_repo(ws / "work" / "plain", "org/plain")
    _commit_web_gitignore(plain, "node_modules\n")
    (plain / "web" / "node_modules").mkdir()
    wt_plain, _ = hq.jflow_worktree(plain, "org/plain", 12)
    plain_nm = wt_plain / "web" / "node_modules"
    assert plain_nm.is_symlink() and plain_nm.readlink() == plain / "web" / "node_modules"
    subprocess.run(["git", "-C", str(wt_plain), "add", "-A"], check=True)
    assert _git_status(wt_plain) == ""


def test_jflow_worktree_reuse_existing_entries_and_create_false(ws):  # #262 row 4
    checkout = target_repo(ws / "work" / "web", "org/web")
    _commit_web_gitignore(checkout, "node_modules\n")
    (checkout / "web" / "node_modules").mkdir()

    dest20, created20 = hq.jflow_worktree(checkout, "org/web", 20, create=False)
    assert created20 is False and not dest20.exists()

    pre = ws / "pre"
    for num in (21, 22, 23):
        subprocess.run(["git", "-C", str(checkout), "worktree", "add", "-q", "-b", f"jflow/{num}",
                        str(pre / str(num)), "main"], check=True)

    wt21_ro, created21_ro = hq.jflow_worktree(checkout, "org/web", 21, create=False)
    assert created21_ro is False and wt21_ro == pre / "21"
    assert not (wt21_ro / "web" / "node_modules").exists() and not (wt21_ro / "web" / "node_modules").is_symlink()

    wt21, created21 = hq.jflow_worktree(checkout, "org/web", 21, create=True)
    assert created21 is False and wt21 == pre / "21"
    assert (wt21 / "web" / "node_modules").is_symlink()
    assert (wt21 / "web" / "node_modules").readlink() == checkout / "web" / "node_modules"

    real_dir = pre / "22" / "web" / "node_modules"
    real_dir.mkdir()
    (real_dir / "keep.txt").write_text("local\n", encoding="utf-8")
    wt22, created22 = hq.jflow_worktree(checkout, "org/web", 22, create=True)
    assert created22 is False and wt22 == pre / "22"
    assert not real_dir.is_symlink() and (real_dir / "keep.txt").read_text(encoding="utf-8") == "local\n"

    broken = pre / "23" / "web" / "node_modules"
    broken_target = ws / "missing-target"
    broken.symlink_to(broken_target)
    wt23, created23 = hq.jflow_worktree(checkout, "org/web", 23, create=True)
    assert created23 is False and wt23 == pre / "23"
    assert broken.is_symlink() and broken.readlink() == broken_target


def test_jflow_worktree_skips_non_web_and_missing_node_modules(ws):  # #262 row 6
    non_web = target_repo(ws / "work" / "noweb", "org/noweb")
    no_nm = target_repo(ws / "work" / "nonm", "org/nonm")
    _commit_web_gitignore(no_nm, "node_modules\n")

    for checkout, repo in ((non_web, "org/noweb"), (no_nm, "org/nonm")):
        subprocess.run(["git", "-C", str(checkout), "switch", "-qc", "feature"], check=True)
        (checkout / "local.txt").write_text("mine\n", encoding="utf-8")
        wt, created = hq.jflow_worktree(checkout, repo, 41)
        assert created is True and branch(wt) == "jflow/41"
        assert _git_status(wt) == ""
        nm = wt / "web" / "node_modules"
        assert not nm.exists() and not nm.is_symlink()
        assert branch(checkout) == "feature" and (checkout / "local.txt").read_text(encoding="utf-8") == "mine\n"


def _wait_for(predicate, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = predicate()
        if val:
            return val
        time.sleep(0.02)
    raise AssertionError("timed out waiting for condition")


def test_conduct_live_events_file_lifecycle_and_signals(ws):  # #227 row 4
    inst = instance(ws, repos=["org/demo"])
    demo = target_repo(ws / "work" / "demo", "org/demo")
    stub = ws / "events-stub.py"
    stub.write_text(
        "import json, os, signal, sys, time\n"
        "if '--help' in sys.argv:\n"
        "    print('usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]')\n"
        "    sys.exit(0)\n"
        "assert '--events' in sys.argv and sys.argv[sys.argv.index('--events') + 1] == 'json'\n"
        "def on_sig(signum, _):\n"
        "    print(json.dumps({'v': 1, 'event': 'cancel', 'step': 'build', 'signal': signum}), flush=True)\n"
        "    sys.exit(128 + signum)\n"
        "signal.signal(signal.SIGTERM, on_sig)\n"
        "signal.signal(signal.SIGINT, on_sig)\n"
        "print('human progress on stderr', file=sys.stderr, flush=True)\n"
        "print(json.dumps({'v': 1, 'event': 'step_start', 'step': 'build', 'cli': 'claude', 'model': 'm', 'effort': 'low'}), flush=True)\n"
        "print(json.dumps({'v': 1, 'event': 'tool_start', 'step': 'build', 'tool_id': 't1', 'title': 'Read 7'}), flush=True)\n"
        "gate = os.environ.get('TEST_GATE')\n"
        "while gate and os.path.exists(gate):\n"
        "    time.sleep(0.02)\n"
        "print(json.dumps({'v': 1, 'event': 'tool_end', 'step': 'build', 'tool_id': 't1', 'status': 'completed'}), flush=True)\n"
        "print(json.dumps({'v': 1, 'event': 'step_end', 'step': 'build', 'code': 0}), flush=True)\n"
        "sys.exit(2)\n",
        encoding="utf-8",
    )

    gate = ws / "gate"
    gate.write_text("hold")
    env = {**os.environ, "TEST_GATE": str(gate), "T3CODE_THREAD_ID": "t-thread-42"}
    proc = subprocess.Popen(
        [sys.executable, str(HQ), "conduct", "org/demo#7", "--conductor", str(stub)],
        cwd=inst, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        ev_file = _wait_for(
            lambda: next((demo / ".git").glob(f"worktrees/*/jflow/7/{hq.CONDUCTOR_EVENTS}"), None)
        )
        lines = _wait_for(
            lambda: (
                [json.loads(line) for line in ev_file.read_text(encoding="utf-8").splitlines() if line.strip()]
                if ev_file.is_file() else []
            )
            if ev_file.is_file() and len(ev_file.read_text(encoding="utf-8").splitlines()) >= 2 else None
        )
        assert [row["event"] for row in lines] == ["step_start", "tool_start"]
        assert all(row.get("t3_thread_id") == "t-thread-42" and isinstance(row.get("pid"), int) for row in lines)
        wt = ws / "state" / "hq" / "worktrees" / "org" / "demo" / "7"
        assert _git_status(wt) == ""
        gate.unlink()
        out, err = proc.communicate(timeout=10)
        assert proc.returncode == 2
        assert out == "" and "human progress on stderr" in err
        assert not ev_file.exists()
    finally:
        gate.unlink(missing_ok=True)
        if proc.poll() is None:
            proc.kill()
            proc.wait(5)

    # SIGTERM and SIGINT both forward to conductor, preserve exit code (143 / 130), and remove the ephemeral file.
    for sig, want_code in ((signal.SIGTERM, 143), (signal.SIGINT, 130)):
        gate.write_text("hold")
        proc2 = subprocess.Popen(
            [sys.executable, str(HQ), "conduct", "org/demo#91", "--conductor", str(stub)],
            cwd=inst, env={**os.environ, "TEST_GATE": str(gate)},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            ev_file2 = _wait_for(
                lambda: next((demo / ".git").glob(f"worktrees/*/jflow/91/{hq.CONDUCTOR_EVENTS}"), None)
            )
            _wait_for(lambda f=ev_file2: f.is_file() and len(f.read_text(encoding="utf-8").splitlines()) >= 2)
            proc2.send_signal(sig)
            assert proc2.wait(10) == want_code
            assert not ev_file2.exists()
        finally:
            gate.unlink(missing_ok=True)
            if proc2.poll() is None:
                proc2.kill()
                proc2.wait(5)


def test_conduct_redacts_secrets_and_keeps_plain_text_stub_working(ws):  # #227 row 6
    inst = instance(ws, repos=["org/demo"])
    demo = target_repo(ws / "work" / "demo", "org/demo")
    secret = "ghp_1234567890abcdefghijklmnopqrstuvwxyzABCD"
    secret_stub = ws / "secret-stub.py"
    secret_stub.write_text(
        "import json, os, sys, time\n"
        "if '--help' in sys.argv:\n"
        "    print('usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]')\n"
        "    sys.exit(0)\n"
        f"secret = {secret!r}\n"
        "print(json.dumps({'v': 1, 'event': 'step_start', 'step': 'build'}), flush=True)\n"
        "print(json.dumps({'v': 1, 'event': 'tool_start', 'step': 'build', 'tool_id': 't1', 'title': f'Read {secret}', 'meta': {'tok': secret}}), flush=True)\n"
        "gate = os.environ['TEST_GATE']\n"
        "while os.path.exists(gate):\n"
        "    time.sleep(0.02)\n",
        encoding="utf-8",
    )
    gate = ws / "secret-gate"
    gate.write_text("hold")
    proc = subprocess.Popen(
        [sys.executable, str(HQ), "conduct", "org/demo#15", "--conductor", str(secret_stub)],
        cwd=inst, env={**os.environ, "TEST_GATE": str(gate)},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        ev_file = _wait_for(
            lambda: next((demo / ".git").glob(f"worktrees/*/jflow/15/{hq.CONDUCTOR_EVENTS}"), None)
        )
        raw_text = _wait_for(
            lambda: ev_file.read_text(encoding="utf-8")
            if ev_file.is_file() and len(ev_file.read_text(encoding="utf-8").splitlines()) >= 2 else None
        )
        assert secret not in raw_text and "[redacted]" in raw_text
        gate.unlink()
        assert proc.wait(10) == 0
        assert not ev_file.exists()
    finally:
        gate.unlink(missing_ok=True)
        if proc.poll() is None:
            proc.kill()
            proc.wait(5)

    plain_stub = ws / "plain-stub.py"
    plain_stub.write_text(
        "import sys\n"
        "if '--help' in sys.argv:\n"
        "    print('usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]')\n"
        "    sys.exit(0)\n"
        "print('plain stub ok')\n",
        encoding="utf-8",
    )
    res = run("conduct", "org/demo#16", "--conductor", str(plain_stub), cwd=inst)
    assert res.returncode == 0 and res.stdout.strip() == "plain stub ok", (res.returncode, res.stdout, res.stderr)
    assert list((demo / ".git").glob(f"worktrees/*/jflow/16/{hq.CONDUCTOR_EVENTS}")) == []
