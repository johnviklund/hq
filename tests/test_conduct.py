"""hq context and hq conduct: drive a connected repo's issue from the instance repo (#117)."""
import json
import shutil
import subprocess
import sys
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


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """A workspace folder holding an instance repo `inst` and whatever target repos a test adds."""
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@t", "XDG_STATE_HOME": str(tmp_path / "state"),
                       "STUB_LOG": str(tmp_path / "stub.jsonl")}.items():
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
           "gate_column": "Escalated"}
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
    subprocess.run(["git", "-C", str(path), "commit", "-qm", "init"], check=True)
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
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", "git@github.com:org/inst.git"],
                 ["add", "."], ["commit", "-qm", "init"]):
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
