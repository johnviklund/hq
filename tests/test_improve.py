"""hq improve: one skill, brain or seat-pool proposal per run, checked in code before any push (#92)."""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml
from conftest import copy_roster, write_index

REPO = Path(__file__).resolve().parent.parent
SHADOWED = "print('SHADOWED')\nraise SystemExit(99)\n"  # a brain's own scripts/brain.py, which hq must never run
TODAY = dt.date.today()
OLD = (TODAY - dt.timedelta(days=40)).isoformat()
IMPACT = ("# SKILL-IMPACT\n\n| Date | Skill | Change | From | Trial until | Outcome |\n|---|---|---|---|---|---|\n"
          "| 2026-11-01 | jflow | Old change. Judge: x | retro | 3 runs | rejected |\n")
ROW = ("| 2026-12-05 | jflow | Stop at two checks. Judge: the next three runs need at most two checks | runs demo #1, "
       "demo #2; builder claude-opus-5-5, checker gpt-6.1-sol | 3 runs | proposed |\n")
SONNET = {"harness": "claude-code", "model": "claude-sonnet-5-5", "vendor": "anthropic"}
# gh: every call goes to $STUB_GH_LOG. `pr list` gives $STUB_OPEN_PRS[repo], `issue list` $STUB_ISSUES, `pr|issue
# view URL` the state in $STUB_STATES (default OPEN); `pr create` and `issue create` print a URL in the --repo. A repo in
# $STUB_PRIVATE is private to `someone`, and no repo has runs on GitHub.
GH = """import json, os, sys
a = sys.argv[1:]
with open(os.environ["STUB_GH_LOG"], "a") as out:
    out.write(json.dumps(a) + "\\n")
env = lambda k, d: json.loads(os.environ.get(k) or d)
repo = a[a.index("--repo") + 1] if "--repo" in a else ""
if a[:1] == ["api"] and len(a) >= 2 and a[1].startswith("repos/") and a[1].count("/") == 2:
    private = a[1][len("repos/"):] in env("STUB_PRIVATE", "[]")
    print(json.dumps({"visibility": "private" if private else "public", "private": private, "default_branch": "main"}))
elif a[:1] == ["api"]:
    print(json.dumps([[{"login": "someone"}] if any(x.endswith("/collaborators") for x in a) else []]))
elif a[1:2] == ["list"] and os.environ.get("STUB_GH_FAIL_LIST"):
    sys.exit(print("HTTP 502", file=sys.stderr) or 1)
elif a[1:2] == ["list"]:
    print(json.dumps(env("STUB_OPEN_PRS", "{}").get(repo, []) if a[0] == "pr" else env("STUB_ISSUES", "[]")))
elif a[1:2] == ["view"]:
    print(json.dumps({"state": env("STUB_STATES", "{}").get(a[2], "OPEN")}))
elif a[1:2] == ["create"]:
    print(f"https://github.com/{repo}/{'pull' if a[0] == 'pr' else 'issues'}/7")
"""
# An agent CLI: logs its argv and cwd to $STUB_AGENT_LOG, then writes $STUB_EDIT's {path: text} into the cwd.
AGENT = """import json, os, sys
with open(os.environ["STUB_AGENT_LOG"], "a") as out:
    out.write(json.dumps({"argv": sys.argv, "cwd": os.getcwd()}) + "\\n")
for path, text in json.loads(os.environ.get("STUB_EDIT") or "{}").items():
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    open(path, "w").write(text)
"""


def page(title, status="active", **fm):
    return "---\n" + yaml.safe_dump({"title": title, "summary": title, "kind": "lesson", "scope": "global",
                                     "status": status, "created": OLD, "last-confirmed": OLD,
                                     "sources": [{"resource": "hq:x", "note": "n"}],
                                     "generated": {"by": "agent:test", "at": f"{OLD}T00:00:00+00:00"}, **fm}) + f"---\n\n# {title}\n\nbody\n"


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, check=True).stdout.strip()


def repo(path, nwo, files, bare):
    for rel, text in files.items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(text)
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", f"git@github.com:{nwo}.git"],
                 ["remote", "set-url", "--push", "origin", str(bare)], ["add", "."], ["commit", "-qm", "init"]):
        git(path, *args)
    return path


@pytest.fixture
def fac(tmp_path, monkeypatch):
    """Factory org/inst connecting org/j-skills and its brain org/brain, stub gh and agents."""
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@t", "STUB_GH_LOG": tmp_path / "gh.jsonl", "HOME": tmp_path / "home",
                       "STUB_AGENT_LOG": tmp_path / "agent.jsonl", "XDG_CACHE_HOME": tmp_path / "cache",
                       "XDG_CONFIG_HOME": tmp_path / "config", "XDG_STATE_HOME": tmp_path / "state"}.items():
        monkeypatch.setenv(key, str(value))
    for key in ("HQ_ROOT", "HQ_BRAIN", "HQ_BRAIN_SCRIPT", "STUB_EDIT", "STUB_GH_FAIL_LIST", "STUB_OPEN_PRS", "STUB_ISSUES", "STUB_STATES"):
        monkeypatch.delenv(key, raising=False)
    bins = tmp_path / "bin"
    bins.mkdir()
    for name, text in (("gh", GH), ("agy", AGENT), ("codex", AGENT), ("claude", AGENT)):
        (bins / name).write_text(f"#!{sys.executable}\n{text}")
        (bins / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bins}{os.pathsep}{os.environ['PATH']}")
    work = tmp_path / "work"
    repo(work / "j-skills", "org/j-skills", {"skills/jflow/SKILL.md": "# jflow\n",
                                             "skills/jflow/references/check.md": "# check\n",
                                             "skills/checkup/SKILL-IMPACT.md": IMPACT,
                                             "PRODUCT.md": "# j-skills product\n"}, tmp_path / "j-skills.git")
    brain = work / "brain"
    raw = yaml.safe_dump({"kind": "note", "title": "Raw", "url": "https://example.com", "captured_at": f"{OLD}T00:00:00+00:00",
                          "captured_by": "test"})
    repo(brain, "org/brain", {"raw/src.md": f"---\n{raw}---\n\nraw\n", "wiki/lessons/unused.md": page("Unused lesson"),
                              "wiki/index.md": "# Index\n\n- [Unused](lessons/unused.md)\n- [L1](lessons/l1.md)\n"
                                               "- [R](research/r.md)\n",
                              "scripts/brain.py": SHADOWED}, tmp_path / "brain.git")
    root = work / "inst"
    root.mkdir()
    (root / "hq.yml").write_text(yaml.safe_dump({
        "schema_version": 1, "name": "inst", "gate_label": "needs-human", "gate_column": "Escalated",
        "jev": True, "hosted_agents": True,
        "brain": "../brain", "default_lane": "jflow",
        "lanes": {"jflow": {"description": "code", "steps": ["spec", "build", "check", "done"], "effort": "medium"}},
        "repos": ["org/inst", "org/j-skills", "org/brain", "org/demo"]}, sort_keys=False))
    for name in ("agents", "harnesses", "benchmarks", "prices.yml"):
        (shutil.copytree if (REPO / name).is_dir() else shutil.copy)(REPO / name, root / name)
    copy_roster(REPO / "roster.yml", root / "roster.yml")
    (root / "PRODUCT.md").write_text("# inst product\n")
    (root / ".gitignore").write_text(".hq/\n")
    (root / ".jflow").mkdir()
    (root / ".jflow" / "config.json").write_text(
        json.dumps(hq.jflow_config(hq.load_roster(root), "org/inst", root), indent=2) + "\n")
    repo(root, "org/inst", {}, tmp_path / "inst.git")
    return root


def run_row(n, **kw):
    r = dict.fromkeys(hq.RUN_COLUMNS)
    r.update(grp="org/demo", repo="demo", slug=f"#{n}", status="done", start_at=f"{TODAY}T00:00:00+00:00",
             builder_model="claude-opus-5.5", checker_model="gpt-6.1-sol", checks=1, escaped=0, retrieval="on",
             healthy=True)
    r.update(kw)
    return dict(r, steps=[])


# What a lookup that found only a memory page lists; a retrieval run that lists nothing makes lesson use unknown.
MEMORY = {"ref": "wiki/memory/other.md", "kind": "memory", "layer": "factory", "at": f"{TODAY}T00:00:00+00:00"}


def seed(root, rows, *entries, **coverage):
    rows = [dict(r, retrieval_entries=[MEMORY, *entries] if i == 0 else [MEMORY]) for i, r in enumerate(rows)]
    write_index(root, rows, [{"key": "org/demo", "short": "demo", "name": "org/demo"}], **coverage)


def improve(root, *args, **env):
    return subprocess.run([sys.executable, hq.__file__, "--root", str(root), "improve", *map(str, args)],
                          capture_output=True, text=True,
                          env={**os.environ, **{k: v if isinstance(v, str) else json.dumps(v) for k, v in env.items()}})


def gh_calls(tmp):
    path = tmp / "gh.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def writes(tmp):
    return [c for c in gh_calls(tmp) if c[1:2] == ["create"]]


def agent_calls(tmp):
    return [json.loads(line) for line in (tmp / "agent.jsonl").read_text().splitlines()]


def ledger(root):
    path = root / hq.IMPROVE_LOG
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def branches(bare):
    return git(bare, "branch", "--list").split()


def with_pool(root, *pool, **keys):
    roster = yaml.safe_load((root / "roster.yml").read_text())
    roster["seats"]["build"]["pool"] = list(pool)
    roster["seats"].update(keys)
    return yaml.safe_dump(roster, sort_keys=False)


SKILL_EDIT = {"skills/jflow/SKILL.md": "# jflow\n\nStop at two checks.\n",
              "skills/checkup/SKILL-IMPACT.md": IMPACT.replace("|---|\n", "|---|\n" + ROW, 1)}
CAP = [run_row(1, checks=3), run_row(2, checks=4)]  # one failure pattern in two runs


def test_open_prs_opens_one_draft_pull_request_and_records_it(fac, tmp_path):  # rows 1 and 6
    seed(fac, CAP)
    old = {"v": 1, "id": "improve-agent/skill-1", "at": "2026-12-01T00:00:00+00:00", "key": "failure: earlier",
           "category": "skill", "kind": "pr", "repo": "org/j-skills", "url": "https://github.com/org/j-skills/pull/3",
           "title": "earlier", "state": "open"}
    hq.append_trial(fac / hq.IMPROVE_LOG, old)
    hq.append_trial(fac / hq.DECISIONS_LOG, hq.decision_record("org/demo", "#1", "gate", "reject", "two checks were enough",
                                                               "o", {}, "test"))
    git(fac, "add", ".")
    git(fac, "commit", "-qm", "ledger")
    skills, head = fac.parent / "j-skills", git(fac.parent / "j-skills", "rev-parse", "HEAD")
    r = improve(fac, "--open-prs", STUB_EDIT=SKILL_EDIT, STUB_STATES={old["url"]: "CLOSED"})
    assert r.returncode == 0, r.stdout + r.stderr
    [create] = writes(tmp_path)
    assert create[:2] == ["pr", "create"] and "--draft" in create and create[create.index("--repo") + 1] == "org/j-skills"
    assert not any(c[:2] == ["pr", "merge"] for c in gh_calls(tmp_path))
    [pushed] = branches(tmp_path / "j-skills.git")
    assert ROW.strip() in git(tmp_path / "j-skills.git", "show", f"{pushed}:skills/checkup/SKILL-IMPACT.md")
    assert git(skills, "rev-parse", "HEAD") == head and git(skills, "status", "--porcelain") == ""
    assert git(skills, "branch", "--show-current") == "main" and git(skills, "worktree", "list").count("\n") == 0
    assert git(fac, "status", "--porcelain") == "" and git(fac, "branch", "--show-current") == "main"
    states = {r["id"]: r["state"] for r in ledger(fac)}
    assert states == {old["id"]: "rejected", pushed: "open"}
    [call] = agent_calls(tmp_path)
    prompt = call["argv"][2]
    assert call["cwd"] != str(skills) and '"state": "rejected"' in prompt and "| Old change. Judge: x |" in prompt
    assert "two checks were enough" in prompt and "Do not game the evidence" in prompt and "Never edit scorers, holdouts" in prompt
    for unit in ("hq-improve.service", "hq-improve.timer"):
        assert (REPO / "systemd" / unit).is_file()
    assert "hq improve --open-prs" in (REPO / "systemd" / "hq-improve.service").read_text()
    assert "[Timer]" in (REPO / "systemd" / "hq-improve.timer").read_text()


def test_index_stores_retrieval_entries_and_flags_only_unused_factory_lessons(fac, tmp_path):  # row 2
    app = tmp_path / "app"
    lookup = {"v": 1, "step": "retrieval", "at": "2026-12-05T10:00:00+00:00", "status": "ok", "tokens": 9,
              "entries": [{"ref": "wiki/lessons/unused.md#Fix", "kind": "lesson", "layer": "factory", "tokens": 9}]}
    spec = {"v": 1, "step": "spec", "at": "2026-12-05T10:01:00+00:00", "model": "m", "effort": "high"}
    (app / ".jflow" / "run1").mkdir(parents=True)
    (app / ".jflow" / "run1" / "run.jsonl").write_text(json.dumps(lookup) + "\n" + json.dumps(spec) + "\n")
    write_index(fac, *hq.scores_collect([str(app)], None))
    import sqlite3
    con = sqlite3.connect(fac / ".hq" / "scores.db")
    assert con.execute("SELECT * FROM retrieval_entries").fetchall() == [
        ("wiki/lessons/unused.md#Fix", "lesson", "factory", "2026-12-05T10:00:00+00:00", "app", "run1")]
    con.close()
    brain = fac.parent / "brain"
    runs = [dict(run_row(n), retrieval_entries=[MEMORY]) for n in range(10)]
    hit = [{"ref": "wiki/lessons/unused.md#Fix", "layer": "factory", "at": f"{TODAY}T00:00:00+00:00"}]
    assert hq.unused_lessons(brain, runs[:5], [], TODAY, 30, 10) == []  # case 1: too few runs
    assert hq.unused_lessons(brain, runs, [MEMORY], TODAY, 30, 10) == [("wiki/lessons/unused.md", 10)]  # case 2
    assert hq.unused_lessons(brain, runs, hit, TODAY, 30, 10) == []  # case 3: retrieved once
    seed(fac, runs)
    retired = page("Unused lesson", status="retired")
    r = improve(fac, STUB_EDIT={"wiki/lessons/unused.md": retired})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "retire unused lesson wiki/lessons/unused.md" in r.stdout and "status: retired" in r.stdout
    assert writes(tmp_path) == []


def entry(ref="wiki/lessons/a.md", **kw):
    return {"ref": ref, "kind": "lesson", "layer": "factory", "at": f"{TODAY}T00:00:00+00:00", **kw}


BOTH = ["wiki/lessons/a.md", "wiki/lessons/unused.md"]


@pytest.mark.parametrize("found, unused, why", [
    ([entry("lrev-0123456789abcdef")], [], "names a factory lesson by an ID"),
    ([entry("lrev-0123456789abcdef", kind=None)], [], "names a factory lesson by an ID"),
    ([], [], "returned knowledge without listing"),
    ([entry(None, kind=None, layer=None)], [], "returned knowledge without listing"),
    ([entry(layer=None)], [], "without its layer"),
    ([entry("a.md#Fix")], BOTH, None),  # not a lesson page of this brain
    ([entry("org/brain:wiki/lessons/a.md#Fix")], BOTH[1:], None),
    ([entry()], BOTH[1:], None),
    ([entry("wiki/lessons/other.md")], BOTH, None),
    ([entry("lrev-0123456789abcdef", at=f"{OLD}T00:00:00+00:00")], BOTH, None),  # before the window
    ([entry("lrev-0123456789abcdef", layer="upstream")], BOTH, None),  # another layer's lesson
], ids=["opaque", "opaque-no-kind", "nothing-listed", "placeholder", "no-layer", "other-path", "prefixed", "readable",
        "other-page", "old-opaque", "upstream"])
def test_lessons_retire_only_when_every_recent_lookup_can_be_read(fac, found, unused, why):  # #312 row 2
    brain = fac.parent / "brain"
    (brain / "wiki" / "lessons" / "a.md").write_text(page("Lesson A"))
    rows = [dict(run_row(n), retrieval_entries=[MEMORY]) for n in range(10)] + [dict(run_row(10), retrieval_entries=found)]
    entries = [MEMORY, *found]
    assert [rel for rel, _ in hq.unused_lessons(brain, rows, entries, TODAY, 30, 10)] == unused
    if why is None:
        return
    write_index(fac, rows, [{"key": "org/demo", "short": "demo", "name": "org/demo"}])
    r = improve(fac, STUB_EDIT={"roster.yml": with_pool(fac, SONNET)})
    assert r.returncode == 0 and "retire unused" not in r.stdout, r.stdout + r.stderr
    assert "no lesson retired, since lesson use is unknown: a recent lookup" in r.stdout and why in r.stdout


def test_only_an_index_that_holds_every_lookup_retires_a_lesson(fac):  # #312 row 2
    def record(slug, *entries, scored=True):
        at = f"{TODAY}T00:00:00+00:00"
        lookup = {"step": "retrieval", "at": at, "status": "ok", "tokens": 9, "entries": list(entries)}
        path = fac / ".jflow" / slug / "run.jsonl"
        path.parent.mkdir(exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in [lookup, {"step": "spec", "at": at}][:1 + scored]))

    def outcome(edit, **env):
        r = subprocess.run([sys.executable, hq.__file__, "--root", str(fac), "scores", "index"], capture_output=True,
                           text=True, env={**os.environ, **{k: json.dumps(v) for k, v in env.items()}})
        assert r.returncode == 0, r.stdout + r.stderr
        out = improve(fac, STUB_EDIT=edit, **env)
        assert out.returncode == 0, out.stdout + out.stderr
        return "retire unused lesson wiki/lessons/unused.md" in out.stdout, r.stdout, out.stdout

    for n in range(10):
        record(f"run{n}", MEMORY)
    retires = {"wiki/lessons/unused.md": page("Unused lesson", status="retired")}
    pool = {"roster.yml": with_pool(fac, SONNET)}
    listed, opaque = fac / ".hq" / "scores-repos.txt", "lrev-0123456789abcdef"
    record("asked", MEMORY, scored=False)  # a run with no step yet, whose lookup can be read
    assert outcome(retires)[0]
    record("asked", entry(opaque), scored=False)
    retired, _, out = outcome(pool)
    assert not retired and "names a factory lesson by an ID" in out
    record("asked", entry(opaque, layer=" "))
    retired, _, out = outcome(pool)
    assert not retired and "without its layer" in out
    record("asked", MEMORY)
    listed.write_text(f"{fac}\n")
    retired, indexed, out = outcome(pool)
    assert not retired and "Score index: outdated." in indexed and "skipped lesson retirement" in out
    listed.unlink()
    retired, indexed, out = outcome(pool, STUB_PRIVATE=["org/demo"])
    assert not retired and "Score index: current. The index is within the age limit" in indexed
    assert "lesson use is unknown: the index may not hold every lookup" in out and "demo" not in indexed + out


def test_a_lookup_that_lists_nothing_is_stored_as_unknown():  # #312 row 2
    at = "2026-12-05T10:00:00+00:00"
    blank = {"ref": None, "kind": None, "layer": None, "at": at}
    assert hq.retrieval_entries([{"status": "ok", "tokens": 9, "at": at}]) == [blank]
    assert hq.retrieval_entries([{"status": "ok", "tokens": 9, "at": at, "entries": ["x", {"ref": "a.md"}]}]) == [
        blank, {**blank, "ref": "a.md"}]
    assert hq.retrieval_entries([{"status": "ok", "tokens": 0, "at": at}, {"status": "error", "at": at}]) == []


@pytest.mark.parametrize("state", ["outdated", "unknown", "current"])
def test_index_backed_proposals_wait_for_a_current_index(fac, state):  # #312 row 5
    seed(fac, [run_row(n, checks=3, escaped=1) for n in range(10)],
         started=hq.utc_now() - dt.timedelta(hours=25 if state == "outdated" else 0))
    if state == "unknown":
        (fac / ".hq" / "scores-status.json").write_text("{")
    old = {"v": 1, "id": "improve-agent/skill-1", "at": "2026-12-01T00:00:00+00:00", "key": "failure: earlier",
           "category": "skill", "kind": "pr", "repo": "org/j-skills", "url": "https://github.com/org/j-skills/pull/3",
           "title": "earlier", "state": "open"}
    hq.append_trial(fac / hq.IMPROVE_LOG, old)
    git(fac, "add", ".")
    git(fac, "commit", "-qm", "ledger")
    roster = with_pool(fac, SONNET)
    r = improve(fac, "--open-prs", STUB_EDIT={"roster.yml": roster} if state != "current" else SKILL_EDIT,
                STUB_STATES={old["url"]: "CLOSED"})
    assert r.returncode == 0, r.stdout + r.stderr
    offered = "\n".join(line for line in r.stdout.splitlines() if line.startswith("  - "))
    backed = ["retire unused lesson wiki/lessons/unused.md" in offered, "skill in org/j-skills" in offered,
              "let escaped defects through" in offered]
    assert backed == [state == "current"] * 3 and "pool in org/inst" in offered, r.stdout
    skipped = f"skipped lesson retirement, repeated failures and check-seat escaped defects. Score index: {state}."
    assert (skipped in r.stdout and "`hq scores index`" in r.stdout) is (state != "current")
    assert {r["id"]: r["state"] for r in ledger(fac)}[old["id"]] == "rejected"  # the ledger follows GitHub either way


def test_failures_need_two_runs_and_one_backlog_issue_is_never_filed_twice(fac, tmp_path):  # row 3
    assert hq.failure_candidates([run_row(1, checks=3)], "org/j-skills") == []
    brain = fac.parent / "brain"
    (brain / "wiki" / "research").mkdir()
    (brain / "wiki" / "research" / "r.md").write_text(
        "# R\n\n1. **Proposals need two sources.** Label: `supports` (High confidence) `hq/PRODUCT.md`.\n")
    escaped = [run_row(1, escaped=1), run_row(2, escaped=2)]  # a repeated failure and a checker seat anomaly
    (brain / "wiki" / "lessons" / "l1.md").write_text(page("Lesson 1", sources=[{"resource": f"hq:{n}", "note": "n"}
                                                                               for n in range(3)]))
    seed(fac, escaped)
    r = improve(fac, "--open-prs", STUB_EDIT=SKILL_EDIT)
    assert r.returncode == 0, r.stdout + r.stderr
    made = writes(tmp_path)
    assert [c[:2] for c in made] == [["issue", "create"], ["pr", "create"]]
    issue = made[0]
    assert issue[issue.index("--label") + 1] == "todo" and "next" not in issue
    assert issue[issue.index("--title") + 1] == "improve-agent: Proposals need two sources"
    assert "skill in org/j-skills: promote lesson wiki/lessons/l1.md into a skill" in r.stdout
    assert "issue in org/inst: improve-agent: check seat gpt-6.1-sol let escaped defects through in 2 runs" in r.stdout
    (tmp_path / "gh.jsonl").unlink()
    (fac / hq.IMPROVE_LOG).write_text("")  # forget the ledger, so only GitHub's open issue stops a duplicate
    git(fac, "commit", "-qam", "forget")
    again = improve(fac, "--open-prs", STUB_EDIT=SKILL_EDIT,
                    STUB_ISSUES=[{"title": "improve-agent: Proposals need two sources", "url": "u"}],
                    STUB_OPEN_PRS={r: [{"headRefName": "improve-agent/x", "url": "p"}] for r in ("org/j-skills", "org/inst")})
    assert again.returncode == 0 and "skipped: u is already open" in again.stdout, again.stdout + again.stderr
    assert writes(tmp_path) == [] and "no change to propose" in again.stdout


@pytest.mark.parametrize(("edit", "blocked"), [
    ({"skills/jflow/references/check.md": "# weaker\n"}, "skills/jflow/references/check.md"),
    ({"benchmarks/seed.jsonl": "{}\n"}, "benchmarks/seed.jsonl"),
    ({".github/workflows/checks.yml": "on: push\n"}, ".github/workflows/checks.yml"),
    ({"skills/jflow/evals/case.md": "x\n"}, "skills/jflow/evals/case.md"),
    ({"cli/hq.py": "print()\n"}, "cli/hq.py"),
    ({"skills/checkup/SKILL-IMPACT.md": IMPACT.replace("| rejected |", "| kept |").replace("|---|\n", "|---|\n" + ROW, 1)},
     "changes or removes an earlier line"),  # check-1 defect 2: past results stay as they are
    ("check-seat", "seats.check"),
])
def test_forbidden_diffs_are_refused_before_any_push(fac, tmp_path, edit, blocked):  # row 4
    if edit == "check-seat":
        seed(fac, [run_row(1)])  # no failure pattern, so the pool candidate goes first
        roster = yaml.safe_load(with_pool(fac, SONNET))
        roster["seats"]["check"]["model"] = "gpt-6-astra"
        edit = {"roster.yml": yaml.safe_dump(roster, sort_keys=False)}
        bare = tmp_path / "inst.git"
    else:
        seed(fac, CAP)
        edit = {**SKILL_EDIT, **edit}
        bare = tmp_path / "j-skills.git"
    r = improve(fac, "--open-prs", STUB_EDIT=edit)
    assert r.returncode == 1 and "rejected before any push" in r.stderr and blocked in r.stderr, r.stdout + r.stderr
    assert branches(bare) == [] and writes(tmp_path) == [] and ledger(fac) == []
    for path in (fac, fac.parent / "j-skills"):
        assert git(path, "status", "--porcelain") == "" and git(path, "branch", "--list").split() == ["*", "main"]


def test_one_pull_request_per_run_skips_a_busy_repo_and_never_an_installed_copy(fac, tmp_path):  # row 5
    seed(fac, CAP)
    r = improve(fac, "--open-prs", STUB_EDIT={"roster.yml": with_pool(fac, SONNET)},
                STUB_OPEN_PRS={"org/j-skills": [{"headRefName": "improve-agent/skill-1", "url": "busy"}]})
    assert r.returncode == 0 and "skipped org/j-skills" in r.stdout, r.stdout + r.stderr
    [create] = writes(tmp_path)
    assert create[create.index("--repo") + 1] == "org/inst"
    assert branches(tmp_path / "j-skills.git") == [] and len(branches(tmp_path / "inst.git")) == 1
    installed = Path(os.environ["HOME"]) / ".claude" / "skills" / "jflow" / "SKILL.md"
    installed.parent.mkdir(parents=True)
    installed.write_text("# installed\n")
    data = yaml.safe_load((fac / "hq.yml").read_text())
    data["repos"].remove("org/j-skills")
    (fac / "hq.yml").write_text(yaml.safe_dump(data, sort_keys=False))
    git(fac, "commit", "-qam", "no j-skills")
    seed(fac, CAP)
    (tmp_path / "gh.jsonl").unlink()
    again = improve(fac, STUB_EDIT={"SKILL.md": "# edited\n", **SKILL_EDIT})
    assert "skill in" not in again.stdout and installed.read_text() == "# installed\n"
    for path in (fac, fac.parent / "j-skills"):
        assert git(path, "status", "--porcelain") == "" and git(path, "branch", "--show-current") == "main"


def test_check_all_validates_the_ledger(fac):  # row 6
    good = {"v": 1, "id": "a", "at": "t", "key": "k", "category": "skill", "kind": "pr", "repo": "o/r", "url": "u",
            "title": "t", "state": "open"}
    for text, ok in ((json.dumps(good), True), ("{not json", False), (json.dumps({**good, "state": "maybe"}), False),
                     (json.dumps({**good, "title": "ghp_" + "a" * 36}), False)):
        (fac / hq.IMPROVE_LOG).parent.mkdir(exist_ok=True)
        (fac / hq.IMPROVE_LOG).write_text(text + "\n")
        assert (hq.check_improvements(fac) == []) is ok, text
    (fac / hq.IMPROVE_LOG).unlink()
    assert hq.check_improvements(fac) == []


def test_dry_run_is_the_default_and_takes_the_spec_seat_or_the_flags(fac, tmp_path):  # row 7
    seed(fac, CAP)
    r = improve(fac, STUB_EDIT=SKILL_EDIT)
    assert r.returncode == 0 and "dry run: nothing pushed" in r.stdout and "+Stop at two checks." in r.stdout
    o = improve(fac, "--harness", "codex", "--model", "gpt-6.1-sol", "--effort", "medium", STUB_EDIT=SKILL_EDIT)
    assert o.returncode == 0, o.stdout + o.stderr
    first, second = (c["argv"] for c in agent_calls(tmp_path))
    assert Path(first[0]).name == "agy" and first[first.index("--model") + 1] == "gemini-4-neon"
    assert first[first.index("--effort") + 1] == "high"
    assert Path(second[0]).name == "codex" and second[second.index("-m") + 1] == "gpt-6.1-sol"
    assert 'model_reasoning_effort="medium"' in second
    assert writes(tmp_path) == [] and branches(tmp_path / "j-skills.git") == [] and ledger(fac) == []
    assert git(fac.parent / "j-skills", "branch", "--list").split() == ["*", "main"]


def test_a_pool_addition_passes_check_all_and_a_check_vendor_one_is_refused(fac, tmp_path):  # row 8
    seed(fac, [run_row(1)])
    conflict = {"harness": "codex", "model": "gpt-6.2-sol", "vendor": "openai"}
    r = improve(fac, "--open-prs", STUB_EDIT={"roster.yml": with_pool(fac, conflict)})
    assert r.returncode == 1 and "vendor openai is also the check seat's vendor" in r.stderr, r.stdout + r.stderr
    assert writes(tmp_path) == [] and branches(tmp_path / "inst.git") == []
    ok = improve(fac, "--open-prs", STUB_EDIT={"roster.yml": with_pool(fac, SONNET)})
    assert ok.returncode == 0, ok.stdout + ok.stderr
    [branch] = branches(tmp_path / "inst.git")
    pushed = yaml.safe_load(git(tmp_path / "inst.git", "show", f"{branch}:roster.yml"))
    assert pushed["seats"]["build"]["pool"] == [SONNET]
    assert [c[:2] for c in writes(tmp_path)] == [["pr", "create"]] and ledger(fac)[-1]["category"] == "pool"


def test_an_index_without_retrieval_entries_retires_nothing(fac, tmp_path):  # check-1 defect 1
    import sqlite3
    seed(fac, [run_row(n) for n in range(10)])
    con = sqlite3.connect(fac / ".hq" / "scores.db")
    con.execute("DROP TABLE retrieval_entries")
    con.commit()
    con.close()
    r = improve(fac, STUB_EDIT={"roster.yml": with_pool(fac, SONNET)})
    assert r.returncode == 0 and "Score index: unknown. .hq/scores.db has no retrieval_entries table." in r.stdout
    assert "retire unused" not in r.stdout and "pool in org/inst" in r.stdout


def test_an_unreadable_pull_request_list_skips_the_repo(fac, tmp_path):  # check-1 defect 3
    seed(fac, CAP)
    r = improve(fac, "--open-prs", STUB_EDIT=SKILL_EDIT, STUB_GH_FAIL_LIST="1")
    assert r.returncode == 0 and "skipped org/j-skills: open improve-agent pull request: unknown" in r.stdout, \
        r.stdout + r.stderr
    assert writes(tmp_path) == [] and "no change to propose" in r.stdout and ledger(fac) == []
