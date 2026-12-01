"""hq context and hq conduct: drive a connected repo's issue from the instance repo (#117)."""
import json
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml

HQ = Path(hq.__file__)
REPO = Path(__file__).resolve().parent.parent
STUB = """import json, os, sys
repo = sys.argv[sys.argv.index("--repo") + 1]
open(os.path.join(repo, "stub-was-here"), "w").write("x")
with open(os.environ["STUB_LOG"], "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}) + "\\n")
if os.environ.get("STUB_CLOG"):  # conductor's own log lines for this run, where the real one writes them
    import subprocess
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
