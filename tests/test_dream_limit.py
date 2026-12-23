"""`hq brain dream` keeps every inline request under the client's input limit, in one repo's own calls (#354)."""
import json
import os
import re
import sys

import pytest
from test_repo_brain import git, hq_cmd, note, page, session, world  # noqa: F401 - world is a fixture

LIMIT = 1_048_576
# Stands in for both clients. The analyzer returns one candidate per topic and fix, the pruner echoes its candidates, and the
# reconciler does what $RECONCILE says. $FAIL="<repo>:<n>" fails the nth pruner-seat call that holds that repo.
STUB = """#!{python}
import json, os, pathlib, re, sys
name, stdin = pathlib.Path(sys.argv[0]).name, sys.stdin.read()
files = {{str(p.relative_to(".")): p.read_text() for p in pathlib.Path(".").rglob("*") if p.is_file()}}
if name == "codex":
    parts = re.split(r"(?:^|\\n\\n)== (\\S+)\\n", stdin)
    files = dict(zip(parts[1::2], parts[2::2]))
prompt = max(sys.argv, key=len)
stage = re.search(r"You are the (\\w+) stage", prompt)[1]
index = json.loads(files["items/index.json"])
repo = "+".join(sorted({{e["source"].rsplit("@", 1)[1] for e in index}}))
found = json.loads(files.get("candidates.json", '{{"candidates": []}}'))["candidates"]
log = pathlib.Path(os.environ["STAGE_LOG"])
calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
calls.append(dict(name=name, stage=stage, repo=repo, size=len(prompt) + len(stdin) if name == "codex" else 0,
                  items=sorted(k[6:-4] for k in files if k.endswith(".txt")),
                  cited=sorted({{i for c in found for i in c["items"]}})))
log.write_text("".join(json.dumps(c) + "\\n" for c in calls))
if os.environ.get("FAIL") == f"{{repo}}:{{sum(c['repo'] == repo and c['stage'] != 'analyzer' for c in calls)}}":
    sys.exit("stub failure")
reply = dict(candidates=found)
if stage == "analyzer":
    topics = {{}}
    for e in index:
        for m in re.finditer(r"dream-mock:\\s*(\\{{.*\\}})", files["items/" + e["file"]]):
            c = json.loads(m[1])
            topics.setdefault((c["topic"], c["fix"]), dict(c, items=[]))["items"].append(e["id"])
    reply = dict(candidates=list(topics.values()))
elif stage == "reconciler" and os.environ.get("RECONCILE") != "echo":
    ids = calls[-1]["cited"]
    reply = dict(candidates=[dict(found[0], items=ids)])
    if os.environ.get("RECONCILE"):
        reply["candidates"][0]["items"] = ids[1:]
        reply["dropped"] = [dict(item=ids[0], reason=os.environ["RECONCILE"].strip())]
print(json.dumps(reply))
"""


@pytest.fixture
def dream(world, tmp_path, monkeypatch):  # noqa: F811 - the imported fixture
    """A factory with repos alpha and beta. dream(*flags, **env) runs the CLI on tmp_path/sessions with stub clients
    and returns the result and this run's calls; dream.known(chars) grows lessons.json by about that much."""
    f, repos = world(bare=True, alpha={"memory/.gitkeep": ""}, beta={"memory/.gitkeep": ""})
    bin_dir, log = tmp_path / "bin", tmp_path / "stages.jsonl"
    bin_dir.mkdir()
    for name, text in {"claude": STUB.format(python=sys.executable), "codex": STUB.format(python=sys.executable),
                       "gh": '#!/bin/sh\ncase "$PWD" in */beta) echo PRIVATE;; *) echo PUBLIC;; esac\n'}.items():
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STAGE_LOG", str(log))

    def run(*flags, **env):
        log.unlink(missing_ok=True)
        with monkeypatch.context() as m:
            for key, value in env.items():
                m.setenv(key, value)
            r = hq_cmd("brain", "dream", "--include-routine", "--no-github", *flags,
                       "--sessions", str(tmp_path / "sessions"), cwd=f)
        calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        assert all(c["size"] <= LIMIT and c["repo"] in ("alpha", "beta") for c in calls), calls
        assert all(c["items"] == c["cited"] for c in calls if c["stage"] == "pruner"), calls
        return r, calls

    run.known = lambda chars: (f / "brain/wiki/lessons/keep.md").write_text(page("lesson", "k" * (chars // 2), "b"))
    run.factory, run.repos = f, repos
    run.branches = lambda name: git(repos[name], "branch", "--list", "dream/*", "--format=%(refname:short)").split()
    run.marked = lambda: sorted(
        s.rsplit("@", 1)[1] for p in (tmp_path / "state/hq/dream").glob("*.json")
        for s in json.loads(p.read_text())["bookmarks"])
    return run


def fill(tmp_path, repos, name, count, *topics, **fields):
    """count sessions of about 60,000 characters in one repo, newest first, the nth on topics[n % len(topics)], with
    fields added to its candidates."""
    for n in range(count):
        mocks = [{**note(t), **fields} for t in (topics[n % len(topics)] if topics else f"{name}-note").split()]
        session(tmp_path / "sessions", f"{name}{n:02d}", repos[name], *mocks, pad=15)
        os.utime(tmp_path / "sessions/claude-code" / f"{name}{n:02d}.jsonl", (2e9 - n, 2e9 - n))


def evidence(repo, branch):
    """The alpha sessions each note on a branch cites, by file."""
    names = git(repo, "diff", "--name-only", "main", branch, "--", "memory").split()
    return {n: sorted(set(re.findall(r"alpha\d\d", git(repo, "show", f"{branch}:{n}")))) for n in names}


ALL = [f"alpha{n:02d}" for n in range(20)]


@pytest.mark.parametrize(("mode", "code", "want"), [
    (None, 0, {"memory/one.md": ALL}),
    ("echo", 0, {"memory/one.md": ALL[0::4] + ALL[1::4] + ALL[2::4], "memory/two.md": ALL[1::4] + ALL[2::4] + ALL[3::4]}),
    ("off topic", 0, {"memory/one.md": ALL[1:]}),
    (" ", 1, None),  # drops an item without a reason
])
def test_several_pruner_calls_reconcile_into_one_note(dream, tmp_path, mode, code, want):  # rows 1 and 3
    fill(tmp_path, dream.repos, "alpha", 20, "one", "one two", "one two", "two")
    fill(tmp_path, dream.repos, "beta", 1)
    dream.known(100_000)  # moves the split into the fourth chunk, so its two candidates share items across calls
    r, calls = dream(**({"RECONCILE": mode} if mode else {}))
    assert r.returncode == code, r.stdout + r.stderr
    pruned = [c for c in calls if c["repo"] == "alpha" and c["stage"] == "pruner"]
    assert len(pruned) == 2 and set(pruned[0]["items"]) & set(pruned[1]["items"]), pruned
    assert [c["name"] for c in calls if c["stage"] == "reconciler"] == ["codex"]
    assert dream.branches("beta") == ["dream/beta-note"]
    if want is None:
        assert "without a reason" in r.stderr and dream.branches("alpha") == [] and dream.marked() == ["beta"]
        return
    [branch] = dream.branches("alpha")
    assert evidence(dream.repos["alpha"], branch) == {n: sorted(refs) for n, refs in want.items()}
    assert dream.marked() == ["alpha", "beta"] and (mode != "off topic" or "alpha00.jsonl: off topic" in r.stderr)


@pytest.mark.parametrize(("kind", "fixes", "want"), [
    ("lesson", ["Retry"], "Retry"),
    ("lesson", ["Retry", "Limit"], "(1) Retry (2) Limit"),
    ("memory", ["Retry", "Limit"], "(1) Retry (2) Limit")])
def test_a_topic_two_chunks_repeat_lands_once_with_every_claim_and_source(dream, tmp_path, kind, fixes, want):
    for n, sid in enumerate(ALL[:8]):
        fix = fixes[n % len(fixes)]
        claim = {**note("downloads"), "kind": kind, "title": f"{fix} downloads", "tags": ["x", "y"], "fix": fix}
        session(tmp_path / "sessions", sid, dream.repos["alpha"], claim, pad=15)
        os.utime(tmp_path / "sessions/claude-code" / f"{sid}.jsonl", (2e9 - n, 2e9 - n))
    r, calls = dream()
    assert r.returncode == 0 and sum(c["stage"] == "analyzer" for c in calls) == 2, r.stdout + r.stderr
    repo, folder = (dream.factory, "brain/wiki/lessons") if kind == "lesson" else (dream.repos["alpha"], "memory")
    [path] = git(repo, "diff", "--name-only", "main", "dream/downloads", "--", folder).split()
    text = git(repo, "show", f"dream/downloads:{path}")
    assert re.search(r"Fix:\**\s*(.*)", text)[1] == want, text
    assert set(re.findall(r"alpha\d\d", text)) == set(ALL[:8]) and dream.marked() == ["alpha"]


@pytest.mark.parametrize(("flags", "count", "known"), [
    ((), 12, 400_000), (("--writer-harness", "codex", "--pruner-harness", "claude"), 4, 900_000)])
def test_the_limit_counts_what_surrounds_the_items(dream, tmp_path, flags, count, known):  # row 2
    fill(tmp_path, dream.repos, "alpha", count)
    dream.known(known)
    r, calls = dream(*flags)
    assert r.returncode == 0, r.stdout + r.stderr
    assert sum(c["name"] == "codex" and bool(c["items"]) for c in calls) == 2
    assert len(dream.branches("alpha")) == 1 and dream.marked() == ["alpha"]


def test_a_candidate_too_big_for_one_call_holds_only_its_repo(dream, tmp_path):  # row 4
    fill(tmp_path, dream.repos, "alpha", 4)
    fill(tmp_path, dream.repos, "beta", 1)
    dream.known(900_000)
    r, calls = dream()
    assert r.returncode == 1 and [c["repo"] for c in calls if c["name"] == "codex"] == ["beta"]
    size = int(re.search(rf"measures (\d+) characters, over the {LIMIT}-character limit", r.stderr)[1])
    assert size > LIMIT
    assert (dream.branches("alpha"), dream.branches("beta"), dream.marked()) == ([], ["dream/beta-note"], ["beta"])


@pytest.mark.parametrize(("fail", "bad", "good"), [("beta:1", "beta", "alpha"), ("alpha:2", "alpha", "beta")])
def test_a_failed_pruner_call_is_retried_without_duplicates(dream, tmp_path, fail, bad, good):  # row 5
    fill(tmp_path, dream.repos, "alpha", 20)
    fill(tmp_path, dream.repos, "beta", 1)
    r, _ = dream(FAIL=fail)
    assert r.returncode == 1 and "stub failure" in r.stderr
    assert (dream.branches(bad), len(dream.branches(good)), dream.marked()) == ([], 1, [good])
    r, calls = dream()
    assert r.returncode == 0 and {c["repo"] for c in calls} == {bad}, r.stdout + r.stderr
    assert [len(dream.branches(n)) for n in ("alpha", "beta")] == [1, 1] and dream.marked() == ["alpha", "beta"]


def test_small_runs_keep_vendors_and_private_repos_apart(dream, tmp_path):  # rows 6 and 7
    lesson = {**note("shared"), "kind": "lesson", "tags": ["x"]}
    session(tmp_path / "sessions", "a", dream.repos["alpha"], note("small-note"))
    session(tmp_path / "sessions", "b", dream.repos["beta"], lesson)
    r, calls = dream("--writer-harness", "codex", "--pruner-harness", "codex")
    assert r.returncode == 1 and "both openai models" in r.stderr and calls == []
    r, calls = dream()
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted((c["repo"], c["stage"]) for c in calls) == [
        (n, s) for n in ("alpha", "beta") for s in ("analyzer", "pruner")]
    assert (dream.branches("alpha"), dream.branches("beta")) == (["dream/small-note"], ["dream/shared"])
    assert git(dream.factory, "branch", "--list", "dream/*") == "" and dream.marked() == ["alpha", "beta"]
