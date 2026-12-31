"""Builder challenger trials: roster.yml seats.build.pool, scores/trials.jsonl, routing, evaluation and promotion (#217)."""
import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import hq
import pytest
import yaml
from conftest import copy_roster, write_index
from test_conduct import target_repo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cli"))
import hq_web
from hq_web import chat, config, views

REPO = Path(__file__).resolve().parent.parent
LANES = {"jflow": {"description": "code", "steps": ["spec", "build", "check", "done"], "effort": "medium"},
         "jflow-plus-review": {"description": "risky", "steps": ["spec", "build", "check", "review", "done"],
                               "effort": "high"}}
GEMINI = {"harness": "antigravity", "model": "gemini-4-neon", "vendor": "google"}
SONNET = {"harness": "claude-code", "model": "claude-sonnet-5-5", "vendor": "anthropic"}
START = "2027-01-04T00:00:00+00:00"  # after the trials a test starts now
# gh: `issue view N` prints $STUB_ISSUES[N] as JSON; `pr create` prints a URL, or fails with $STUB_GH_FAIL, and
# `pr list` lists the pull requests created so far, in $STUB_PR_STATE (default OPEN). Every call goes to $STUB_GH_LOG.
GH = """import json, os, sys
log = os.environ["STUB_GH_LOG"]
with open(log, "a") as out:
    out.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1:2] == ["api"] and len(sys.argv) >= 3 and sys.argv[2].startswith("repos/") and sys.argv[2].count("/") == 2:
    print(json.dumps({"visibility": "public", "private": False, "default_branch": "main"}))
elif sys.argv[1:3] == ["issue", "view"]:
    print(json.dumps(json.loads(os.environ.get("STUB_ISSUES", "{}")).get(sys.argv[3], {"body": "", "labels": []})))
elif sys.argv[1:3] == ["pr", "list"]:
    made = [json.loads(line) for line in open(log)] if os.path.exists(log) else []
    state = os.environ.get("STUB_PR_STATE", "OPEN")
    print(json.dumps([{"url": "https://github.com/org/inst/pull/9", "state": state} for c in made if c[:2] == ["pr", "create"]
                      and c[3] == sys.argv[4] and not c[-1].startswith("FAIL")]))
elif os.environ.get("STUB_GH_FAIL"):
    with open(log, "a") as out:  # marks the logged create as failed
        out.write(json.dumps(sys.argv[1:] + ["FAIL"]) + "\\n")
    sys.exit(print(os.environ["STUB_GH_FAIL"], file=sys.stderr) or 1)
else:
    print("https://github.com/org/inst/pull/9")
"""
# conductor: logs its argv and the JFLOW_CONFIG file it got.
CONDUCTOR = """import json, os, sys
if "--help" in sys.argv:
    print("usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}] [--lane L] [--selection-policy P]")
    sys.exit(0)
config = os.environ.get("JFLOW_CONFIG")
with open(os.environ["STUB_LOG"], "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "config": json.load(open(config)) if config else None}) + "\\n")
"""


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, check=True).stdout.strip()


def hq_run(root, *args, **env):
    argv = ["--root", str(root), *map(str, args)]
    out, err = io.StringIO(), io.StringIO()
    saved = {k: os.environ.get(k) for k in env}
    try:
        os.environ.update(env)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = hq.main(argv)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return subprocess.CompletedProcess([sys.executable, hq.__file__, *argv], rc, out.getvalue(), err.getvalue())


@pytest.fixture(scope="module")
def _fac_template(tmp_path_factory):
    """Build the base git-backed factory and target repo once per module; `fac` copies it per test."""
    base = tmp_path_factory.mktemp("fac_template")
    git_env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    work = base / "work"
    old_env = {k: os.environ.get(k) for k in git_env}
    os.environ.update(git_env)
    try:
        target_repo(work / "demo", "org/demo")
        root = work / "inst"
        root.mkdir()
        (root / "hq.yml").write_text(yaml.safe_dump({"schema_version": 1, "name": "inst", "gate_label": "needs-human",
                                                     "gate_column": "Escalated", "jev": True, "hosted_agents": True,
                                                     "repos": ["org/inst", "org/demo"],
                                                     "default_lane": "jflow", "lanes": LANES}, sort_keys=False))
        for name in ("agents", "harnesses", "prices.yml"):
            (shutil.copytree if (REPO / name).is_dir() else shutil.copy)(REPO / name, root / name)
        (root / "benchmarks").symlink_to(REPO / "benchmarks")
        copy_roster(REPO / "roster.yml", root / "roster.yml")
        (root / ".gitignore").write_text(".hq/\n")
        (root / ".jflow").mkdir()
        (root / ".jflow" / "config.json").write_text(
            json.dumps(hq.jflow_config(hq.load_roster(root), "org/inst", root), indent=2) + "\n")
        bare = base / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
        for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", "git@github.com:org/inst.git"],
                     ["add", "."], ["commit", "-qm", "init"]):
            git(root, *args)
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return base


@pytest.fixture
def fac(_fac_template, tmp_path, monkeypatch):
    """A git-backed factory, org/inst, connecting itself and org/demo, with REPO's roster, roles, harnesses, prices and
    benchmarks, its own .jflow/config.json in sync, a push origin in a local bare repo and a stub gh on PATH."""
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@t", "STUB_GH_LOG": str(tmp_path / "gh.jsonl"),
                       "STUB_LOG": str(tmp_path / "conductor.jsonl"), "XDG_STATE_HOME": str(tmp_path / "state")}.items():
        monkeypatch.setenv(key, value)
    for key in ("HQ_ROOT", "HQ_CONDUCTOR", "JFLOW_CONFIG", "STUB_ISSUES"):
        monkeypatch.delenv(key, raising=False)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(f"#!{sys.executable}\n{GH}")
    (bin_dir / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    (tmp_path / "conductor.py").write_text(CONDUCTOR)
    shutil.copytree(_fac_template / "work", tmp_path / "work", symlinks=True)
    shutil.copytree(_fac_template / "origin.git", tmp_path / "origin.git", symlinks=True)
    root = tmp_path / "work" / "inst"
    git(root, "remote", "set-url", "--push", "origin", str(tmp_path / "origin.git"))

    def fake_gh(*args, parse_json=False):
        if args[:1] == ("api",) and len(args) >= 2 and args[1].startswith("repos/") and args[1].count("/") == 2:
            data = {"visibility": "public", "private": False, "default_branch": "main"}
            return data if parse_json else json.dumps(data)
        if args[:2] == ("issue", "view"):
            issues = json.loads(os.environ.get("STUB_ISSUES", "{}"))
            data = issues.get(args[2], {"body": "", "labels": []})
            return data if parse_json else json.dumps(data)
        out = subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout
        return json.loads(out) if parse_json else out

    monkeypatch.setattr(hq, "gh", fake_gh)
    return root


def set_pool(root, *pool, commit=True, **roster_keys):
    roster = yaml.safe_load((root / "roster.yml").read_text())
    roster["seats"]["build"]["pool"] = list(pool)
    roster.update(roster_keys)
    (root / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False))
    if commit:
        git(root, "commit", "-qam", "pool")


def lines(root):
    path = root / "scores" / "trials.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def close(root, trial, status):
    hq.append_trial(root / hq.TRIALS_LOG, {**trial, "status": status, "ended_at": START, "verdict": f"{status}: test",
                                           "veto_reason": "test" if status == "vetoed" else None, "summary": {}})


def run_row(n, model, cost=1.0, corrections=0, rows=5, checks=1, escaped=0, sweep="swept", fix_rounds=None,
            priced=True):
    """One finished jflow-lane run as .hq/scores.db holds it; its one build step costs `cost` USD at prices.yml. Its
    corrections are fix rounds unless `fix_rounds` says fewer, the rest being CHANGES_REQUESTED reviews."""
    fix_rounds = corrections if fix_rounds is None else fix_rounds
    price = {"gemini-4-neon": 1.25, "claude-opus-5-5": 4.0, "claude-sonnet-5-5": 2.0}[model]
    r = dict.fromkeys(hq.RUN_COLUMNS)
    r.update(grp="org/demo", repo="demo", slug=f"#{n}", status="done", start_at=START,
             builder_model=hq.model_key(model), builder_effort="medium", checker_model="gpt-6.1-sol",
             checker_effort="high", rows=rows, checks=checks, fix_rounds=fix_rounds, corrections=corrections,
             escaped=escaped, sweep=sweep, retrieval="off", healthy=True, lane="jflow")
    step = dict.fromkeys(hq.STEP_USAGE_COLUMNS[1:])
    step.update(step="build", n=1, model=model if priced else "unpriced-model", effort="medium",
                input=round(cost / price * 1_000_000), cached_input=0, cache_write_input=0, output=0,
                active_seconds=60, lane="jflow")
    return dict(r, steps=[step])


def arms(challenger, incumbent, n=(20, 40), **kw):
    """Runs on both arms: `challenger(i)` and `incumbent(i)` give each run's keyword arguments; a third of each arm
    has 9 Proof rows, the rest 5."""
    return [run_row(i, model, **{"rows": 9 if i % 3 == 0 else 5, **fn(i), **kw})
            for model, fn, count, base in (("gemini-4-neon", challenger, n[0], 0), ("claude-opus-5-5", incumbent, n[1], 100))
            for i in range(base, base + count)]


def trial(**kw):
    return {"v": 1, "trial_id": "t20261205-test", "started_at": START, "status": "active", "skill_hash": "h1",
            "horizon": dict(hq.TRIAL_HORIZON),
            "incumbent": {"harness": "claude-code", "model": "claude-opus-5-5", "vendor": "anthropic", "effort": "medium"},
            "challenger": {**GEMINI, "effort": "medium"},
            "checker": {"harness": "codex", "model": "gpt-6.1-sol", "vendor": "openai", "effort": "high"}, **kw}


def seed(root, rows, **coverage):
    write_index(root, rows, [{"key": "org/demo", "short": "demo", "name": "org/demo"}], **coverage)


EQUAL_CHEAPER = (lambda i: {"cost": 1.0 + i % 5 / 10, "corrections": i % 2},
                 lambda i: {"cost": 4.0 + i % 5 / 10, "corrections": i % 2})


def test_a_pool_candidate_runs_a_trial_routes_a_third_and_wins_by_cost(fac):  # row 1
    set_pool(fac, GEMINI)
    assert hq_run(fac, "check", "seats").returncode == 0
    synced = hq_run(fac, "trials", "sync", "--skill-hash", "h1")
    assert synced.returncode == 0, synced.stderr
    [active] = lines(fac)
    assert active["status"] == "active" and active["challenger"]["model"] == "gemini-4-neon"
    assert active["incumbent"]["effort"] == active["challenger"]["effort"] == "medium"  # hq.yml lanes.jflow.effort
    assert active["checker"]["model"] == "gpt-6.1-sol" and active["horizon"] == {"challenger": 20, "incumbent": 40}
    targets = [f"org/demo#{n}" for n in range(1, 301)]
    passes = [json.loads(hq_run(fac, "trials", "route", *targets, "--lane", "jflow", "--json").stdout) for _ in range(2)]
    assert passes[0] == passes[1]
    share = sum(r["arm"] == "challenger" for r in passes[0]) / 300
    assert 0.25 <= share <= 0.42
    seed(fac, arms(*EQUAL_CHEAPER))
    head = git(fac, "rev-parse", "HEAD")
    done = hq_run(fac, "trials", "evaluate", "--mode", "commit")
    assert done.returncode == 0 and "won" in done.stdout, done.stdout + done.stderr
    assert [t["status"] for t in lines(fac)] == ["active", "won"]
    build = yaml.safe_load((fac / "roster.yml").read_text())["seats"]["build"]
    assert (build["role"], build["model"], build["effort"]) == ("builder", "gemini-4-neon", "medium")
    assert build["fallback"]["model"] == "claude-opus-5-5" and "pool" not in build  # the fallback was the winner
    assert json.loads((fac / ".jflow" / "config.json").read_text()) == hq.jflow_config(hq.load_roster(fac), "org/inst", fac)
    message = git(fac, "log", "-1", "--format=%B")
    assert git(fac, "rev-parse", "HEAD^") == head and "| Measure | Challenger | Incumbent |" in message
    assert "won: quality held" in message and git(fac, "status", "--porcelain") == ""
    assert sorted(git(fac, "show", "--name-only", "--format=", "HEAD").split()) == [
        ".jflow/config.json", "roster.yml", "scores/trials.jsonl"]
    assert hq.check_root(fac, "all")[0] == []


def test_a_challenger_on_the_check_vendor_needs_different_vendors_false(fac):  # row 2
    set_pool(fac, {"harness": "codex", "model": "gpt-6.2-sol", "vendor": "openai"}, commit=False)
    for what in ("seats", "all"):
        refused = hq_run(fac, "check", what)
        assert refused.returncode == 1 and "vendor openai is also the check seat's vendor" in refused.stdout
        assert "certified through the benchmarks/ replay gate" in refused.stdout
    set_pool(fac, {"harness": "codex", "model": "gpt-6.2-sol", "vendor": "openai"}, commit=False, different_vendors=False)
    assert hq_run(fac, "seats", "sync", "--repo", "org/inst").returncode == 0  # different_vendors reaches jflow's config
    assert hq_run(fac, "check", "seats").returncode == 0


def test_one_trial_at_a_time_and_finished_candidates_wait_for_a_change(fac):  # row 3
    set_pool(fac, GEMINI, SONNET)
    seed(fac, [])
    for _ in range(2):
        assert hq_run(fac, "trials", "sync", "--skill-hash", "h1").returncode == 0
    [first] = hq.trial_states(lines(fac))
    assert first["challenger"]["model"] == "gemini-4-neon"
    close(fac, first, "tie")
    assert hq_run(fac, "trials", "sync", "--skill-hash", "h1").returncode == 0
    second = hq.active_trial(fac)
    assert second["challenger"]["model"] == "claude-sonnet-5-5"
    close(fac, second, "lost")
    idle = hq_run(fac, "trials", "sync", "--skill-hash", "h1")
    assert "no untried candidate" in idle.stdout and hq.active_trial(fac) is None
    assert hq_run(fac, "trials", "sync", "--skill-hash", "h2").returncode == 0
    third = hq.active_trial(fac)
    assert third["challenger"]["model"] == "gemini-4-neon" and third["skill_hash"] == "h2"
    assert sum(t["status"] == "active" for t in hq.trial_states(lines(fac))) == 1


def challenger_issue(trial_id, skip=()):
    return next(n for n in range(1, 500) if n not in skip and hq.trial_bucket(trial_id, "org/demo", n) == "challenger")


def calls(tmp):
    log = tmp / "conductor.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_conduct_and_web_pin_the_arm_and_keep_risky_work_on_the_incumbent(fac, monkeypatch):  # row 4
    tmp = fac.parent.parent
    set_pool(fac, GEMINI)
    hq.queue_trial(fac, "h1")
    t = hq.active_trial(fac)
    plain = challenger_issue(t["trial_id"])
    risky = challenger_issue(t["trial_id"], {plain})
    unmerged = challenger_issue(t["trial_id"], {plain, risky})
    webbed = challenger_issue(t["trial_id"], {plain, risky, unmerged})
    monkeypatch.setenv("STUB_ISSUES", json.dumps({
        str(risky): {"body": "Why\n\n- **Run:** jflow-plus-review\n", "labels": []},
        str(unmerged): {"body": "", "labels": [{"name": "zero-human-merge"}]}}))

    def conduct(n, *extra):
        result = hq_run(fac, "conduct", f"org/demo#{n}", "--conductor", tmp / "conductor.py", *extra)
        assert result.returncode == 0, result.stderr
        return calls(tmp)[-1]

    def seat(call):
        argv = call["argv"]
        return (argv[argv.index("--lane") + 1], argv[argv.index("--selection-policy") + 1],
                call["config"]["seats"]["build"]["model"], call["config"]["seats"]["build"]["effort"],
                call["config"]["seats"]["check"]["model"])

    assert seat(conduct(plain)) == ("jflow", "challenger", "gemini-4-neon", "medium", "gpt-6.1-sol")
    started = hq.run_dir(hq.jflow_worktree(fac.parent / "demo", "org/demo", unmerged)[0], unmerged)
    started.mkdir(parents=True)
    (started / "conductor.jsonl").write_text("{}\n")  # a run from before the trial gets no pin and uses roster.yml
    pre_trial = conduct(unmerged)
    assert "--selection-policy" not in pre_trial["argv"]
    assert pre_trial["config"]["seats"]["build"]["model"] == "claude-opus-5-5"
    close(fac, t, "tie")
    assert seat(conduct(plain, "--answer", "yes")) == ("jflow", "challenger", "gemini-4-neon", "medium", "gpt-6.1-sol")
    hq.append_trial(fac / hq.TRIALS_LOG, {**t, "trial_id": "t20261205-again"})  # a trial active again for the rest
    (started / "conductor.jsonl").unlink()
    for n, want in ((risky, "jflow-plus-review"), (unmerged, "jflow")):
        lane, policy, model, _, check = seat(conduct(n))
        assert (lane, policy, model, check) == (want, "incumbent", "claude-opus-5-5", "gpt-6.1-sol")
    routed = json.loads(hq_run(fac, "trials", "route", f"org/demo#{unmerged}", "--lane", "jflow", "--json").stdout)
    assert routed[0]["arm"] == "incumbent"  # check-1 defect 4: --lane still reads the label
    # check-1 defect 3: roster.yml's seats change mid-trial, and new pins keep the seats the trial compares.
    seats = yaml.safe_load((fac / "roster.yml").read_text())["seats"]
    seats["build"].update(model="claude-sonnet-5-5")
    seats["check"].update(model="gpt-6.2-sol")
    (fac / "roster.yml").write_text(yaml.safe_dump({**yaml.safe_load((fac / "roster.yml").read_text()), "seats": seats}))
    home = next(n for n in range(1, 500) if n not in (plain, risky, unmerged, webbed)
                and hq.trial_bucket("t20261205-again", "org/demo", n) == "incumbent")
    config = conduct(home)["config"]["seats"]
    assert (config["build"]["model"], config["check"]["model"]) == ("claude-opus-5-5", "gpt-6.1-sol")
    a = argparse.Namespace(root=str(fac), conductor=str(tmp / "conductor.py"), config=None, jflow=None,
                           chat_permissions=None)
    console = hq_web.Console(hq, a, chat.discover(hq, fac.resolve(), [], []))
    thread = console.run(f"org/demo#{webbed}")
    deadline = time.time() + 30
    while thread.proc is not None and time.time() < deadline:
        time.sleep(0.05)
    again = hq.trial_bucket("t20261205-again", "org/demo", webbed)
    assert seat(calls(tmp)[-1])[:3] == ("jflow", again, "gemini-4-neon" if again == "challenger" else "claude-opus-5-5")


def reject(n):
    return {"v": 1, "id": f"x{n}", "at": START, "repo": "org/demo", "target": f"#{n}", "kind": "gate",
            "decision": "reject", "reason": "no", "actor": "h", "context": {}, "source": "test"}


def few(challenger, incumbent=lambda i: {}):
    return arms(challenger, incumbent, n=(5, 10))


@pytest.mark.parametrize("rows, decisions, status", [
    (few(lambda i: {}), [reject(1)], "vetoed"),  # a /reject decision
    (few(lambda i: {"corrections": 1, "fix_rounds": 0} if i == 2 else {}), [], "vetoed"),  # a CHANGES_REQUESTED review
    (few(lambda i: {"checks": 4} if i == 0 else {"escaped": 1} if i == 1 else {}), [], "active"),
    (few(lambda i: {"checks": 4} if i < 2 else {}), [], "vetoed"),
    (few(lambda i: {"escaped": 1} if i < 2 else {}), [], "vetoed"),
], ids=["rejected", "changes-requested", "isolated", "check-caps", "escaped"])
def test_vetoes_stop_early_only_on_clear_signals(rows, decisions, status):  # row 5
    result = hq.evaluate_trial(trial(), rows, decisions, hq.load_prices(REPO))
    assert result["status"] == status
    if status == "vetoed":
        assert "demo #" in result["veto_reason"]


@pytest.mark.parametrize("challenger, incumbent, priced, status", [
    (lambda i: {"cost": 1.0, "corrections": 2 + i % 2}, lambda i: {"cost": 4.0, "corrections": i % 2}, True, "lost"),
    (*EQUAL_CHEAPER, True, "won"),
    (lambda i: {"cost": 0.9 + 2 * (i % 2)}, lambda i: {"cost": 1.0 + 2 * (i % 2)}, True, "tie"),
    (*EQUAL_CHEAPER, False, "tie"),
    (lambda i: {**EQUAL_CHEAPER[0](i), "sweep": "open"}, lambda i: {**EQUAL_CHEAPER[1](i), "sweep": "open"}, True,
     "active"),  # check-1 defect 1: no swept run, so no escaped-defect evidence yet
    (lambda i: {**EQUAL_CHEAPER[0](i), "sweep": "swept" if i < 2 else "open"},
     lambda i: {**EQUAL_CHEAPER[1](i), "sweep": "swept" if i < 102 else "open"}, True,
     "active"),  # check-2 defect 1: one swept run per arm and stratum is not a horizon's worth
    (lambda i: {**EQUAL_CHEAPER[0](i), "rows": 9 if i == 0 else 5}, EQUAL_CHEAPER[1], True,
     "tie"),  # check-2 defect 1: a single challenger run in the 8+ stratum has no estimable variance
    (lambda i: {**EQUAL_CHEAPER[0](i), "rows": 9, "corrections": 3} if i == 0 else {**EQUAL_CHEAPER[0](i), "rows": 5},
     EQUAL_CHEAPER[1], True, "tie"),  # check-3 defect 1: nor can it decide a loss
    (lambda i: {**EQUAL_CHEAPER[0](i), "rows": 5} if i > 1 else {"cost": 1.0, "corrections": 2, "rows": 9},
     lambda i: {**EQUAL_CHEAPER[1](i), "rows": 5}, True, "tie"),  # check-1 defect 2: 8+ rows on one arm only
], ids=["worse-but-cheaper", "clear-cost-win", "small-gap", "unknown-cost", "unswept", "partly-swept", "one-run-stratum",
                                                                            "one-run-regression", "one-arm-stratum"])
def test_stratified_rule_needs_two_standard_errors(challenger, incumbent, priced, status):  # row 6
    rows = arms(challenger, incumbent)
    if not priced:
        rows[0]["steps"][0]["model"] = "unpriced-model"
    result = hq.evaluate_trial(trial(), rows, [], hq.load_prices(REPO))
    assert result["status"] == status, result
    assert set(result["summary"]["strata"]) == {"<= 7 rows", ">= 8 rows"}
    cost = (result["summary"].get("metrics") or {}).get("cost")
    if status == "tie" and priced and not cost["unmatched"] and not cost["thin"]:
        assert -2 < cost["diff"] / cost["se"] < 0


def test_a_win_opens_a_pull_request_and_reports_show_trials(fac, tmp_path):  # row 7
    set_pool(fac, GEMINI)
    hq.queue_trial(fac, "h1")
    git(fac, "add", "scores/trials.jsonl")
    git(fac, "commit", "-qm", "trial")
    seed(fac, arms(*EQUAL_CHEAPER))
    head = git(fac, "rev-parse", "HEAD")
    tid = hq.active_trial(fac)["trial_id"]
    failed = hq_run(fac, "trials", "evaluate", STUB_GH_FAIL="HTTP 502")  # check-1 defect 5: pushed, no pull request
    assert failed.returncode == 1 and "next `hq trials sync` retries" in failed.stderr
    (tmp_path / "gh.jsonl").unlink()
    done = hq_run(fac, "trials", "evaluate")
    assert done.returncode == 0 and f"from trial/{tid}" in done.stdout, done.stdout + done.stderr
    assert git(fac, "rev-parse", "HEAD") == head and git(fac, "status", "--porcelain") == ""
    assert git(fac, "branch", "--show-current") == "main" and hq.active_trial(fac)["trial_id"] == tid
    [listed, create] = [json.loads(line) for line in (tmp_path / "gh.jsonl").read_text().splitlines()]
    assert listed[:2] == ["pr", "list"]
    assert create[:4] == ["pr", "create", "--head", f"trial/{tid}"] and "| Measure |" in create[create.index("--body") + 1]
    bare = tmp_path / "origin.git"
    pushed = yaml.safe_load(git(bare, "show", f"trial/{tid}:roster.yml"))
    assert pushed["seats"]["build"]["model"] == "gemini-4-neon"
    assert json.loads(git(bare, "show", f"trial/{tid}:scores/trials.jsonl").splitlines()[-1])["status"] == "won"
    again = hq_run(fac, "trials", "evaluate")
    assert "has pull request https://github.com/org/inst/pull/9" in again.stdout  # the next sync waits for the human
    steps = yaml.safe_load((REPO / ".github" / "workflows" / "defect-sweep.yml").read_text())["jobs"]["sweep"]["steps"]
    runs = [s.get("run", "") for s in steps]
    order = [next(i for i, r in enumerate(runs) if cmd in r) for cmd in ("hq.py sweep", "decisions sync", "trials sync")]
    assert order == sorted(order) and "scores/trials.jsonl" in runs[-1]
    git(bare, "branch", "-D", f"trial/{tid}")  # check-3 defect 2: GitHub deletes the branch as the PR closes
    closed = hq_run(fac, "trials", "evaluate", STUB_PR_STATE="CLOSED")  # check-2 defect 2: the human said no
    assert closed.returncode == 0 and "without merging" in closed.stdout, closed.stdout + closed.stderr
    assert git(bare, "branch", "--list", f"trial/{tid}") == ""  # nothing pushed again
    assert sum(c[:2] == ["pr", "create"] for c in map(json.loads, (tmp_path / "gh.jsonl").read_text().splitlines())) == 1
    assert hq.active_trial(fac) is None and lines(fac)[-1]["status"] == "vetoed"
    assert yaml.safe_load((fac / "roster.yml").read_text())["seats"]["build"]["model"] == "claude-opus-5-5"
    report = hq_run(fac, "scores")
    assert report.returncode == 0 and "\nTrials\n| Trial | Status |" in report.stdout and "| vetoed |" in report.stdout
    assert hq_run(fac, "scores", "scorecard").returncode == 0
    assert "## Trials" in (fac / "docs" / "scorecard.md").read_text()


@pytest.mark.parametrize("state", ["outdated", "unknown"])
def test_an_index_that_is_not_current_decides_no_trial(fac, tmp_path, state):  # #312 row 5
    set_pool(fac, GEMINI)
    (fac / hq.TRIALS_LOG).parent.mkdir(exist_ok=True)
    (fac / hq.TRIALS_LOG).write_text(json.dumps(trial()) + "\n")
    git(fac, "add", ".")
    git(fac, "commit", "-qm", "trial")
    runs = arms(*EQUAL_CHEAPER)  # enough to win
    seed(fac, runs, started=hq.utc_now() - hq.dt.timedelta(hours=25))
    if state == "unknown":
        (fac / ".hq" / "scores-status.json").unlink()
    before = (fac / hq.TRIALS_LOG).read_bytes()
    for cmd in ("evaluate", "sync"):
        r = hq_run(fac, "trials", cmd)
        assert r.returncode == 1 and f"Score index: {state}." in r.stderr and "`hq scores index`" in r.stderr
    assert (fac / hq.TRIALS_LOG).read_bytes() == before and git(fac, "status", "--porcelain") == ""
    assert not [c for c in map(json.loads, (tmp_path / "gh.jsonl").read_text().splitlines()) if c[:1] == ["pr"]] \
        if (tmp_path / "gh.jsonl").exists() else True
    shown = hq_run(fac, "trials", "status")
    assert shown.returncode == 0 and "| active |" in shown.stdout and f"Score index: {state}." in shown.stdout
    (fac / hq.TRIALS_LOG).write_text("")  # with no active trial the gate is not reached, so a sync still starts one
    (fac / hq.DECISIONS_LOG).symlink_to("gone")  # evidence that only an active trial needs
    assert hq_run(fac, "trials", "evaluate").returncode == 0
    queued = hq_run(fac, "trials", "sync", "--skill-hash", "h2")
    assert queued.returncode == 0 and lines(fac)[-1]["status"] == "active", queued.stdout + queued.stderr
    before = (fac / hq.TRIALS_LOG).read_bytes()
    refused = hq_run(fac, "trials", "sync", "--skill-hash", "h2")
    assert refused.returncode == 1 and "decisions.jsonl: cannot read this ledger" in refused.stderr
    assert (fac / hq.TRIALS_LOG).read_bytes() == before


def test_setup_save_queues_a_trial_and_quality_shows_it(fac):  # row 8
    seats = yaml.safe_load((fac / "roster.yml").read_text())["seats"]
    result = config.save(hq, fac, {"roster.yml": {"seats": {**seats, "build": {**seats["build"], "pool": [GEMINI]}}}},
                         "commit")
    assert result["files"] == ["roster.yml", "scores/trials.jsonl"]
    assert git(fac, "status", "--porcelain") == "" and "Start a builder challenger trial" in git(fac, "log", "-1", "--format=%B")
    [active] = lines(fac)
    assert active["status"] == "active" and active["challenger"]["model"] == "gemini-4-neon"
    seed(fac, arms(*EQUAL_CHEAPER, n=(3, 4)))
    close(fac, active, "tie")
    hq.append_trial(fac / hq.TRIALS_LOG, {**active, "trial_id": "t20261206-next"})
    shown = views.quality(hq, fac)["trials"]
    assert [r[:2] for r in shown["rows"]] == [["t20261206-next", "active"], [active["trial_id"], "tie"]]
    assert shown["rows"][0][5:7] == ["3 of 20", "4 of 40"]
    (fac / ".hq" / "scores.db").write_text("damaged")  # without runs to count there is no table, only which trials (#312)
    assert "rows" not in (shown := views.quality(hq, fac)["trials"]) and "t20261206-next is active" in shown["missing"]
    status = hq_run(fac, "trials", "status")
    assert status.returncode == 1 and "t20261206-next: active" in status.stdout and "|" not in status.stdout


def test_trial_pin_keeps_precedence_and_carries_full_roster_config(fac):  # #238 row 3
    tmp = fac.parent.parent
    hq_yml = yaml.safe_load((fac / "hq.yml").read_text())
    hq_yml["brain"] = "../no-brain-here"
    (fac / "hq.yml").write_text(yaml.safe_dump(hq_yml, sort_keys=False))
    set_pool(fac, GEMINI, commit=False)
    hq.queue_trial(fac, "h1")
    t = hq.active_trial(fac)
    issue = challenger_issue(t["trial_id"])
    assert not (fac.parent / "demo" / ".jflow").exists()

    first = hq_run(fac, "conduct", f"org/demo#{issue}", "--conductor", tmp / "conductor.py")
    assert first.returncode == 0, first.stderr
    cfg1 = calls(tmp)[-1]["config"]
    roster = hq.load_roster(fac)
    assert cfg1["seats"]["build"]["model"] == "gemini-4-neon"
    assert cfg1["seats"]["check"]["model"] == "gpt-6.1-sol"
    assert cfg1["seats"]["spec"] == hq.jflow_seat(roster["seats"]["spec"])
    assert cfg1["knowledge"] == hq.KNOWLEDGE
    assert cfg1["different_vendors"] is True

    # Edit roster.yml build seat mid-run; the pinned trial config must keep precedence on rerun.
    roster["seats"]["build"]["model"] = "claude-sonnet-5-5"
    (fac / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False))
    second = hq_run(fac, "conduct", f"org/demo#{issue}", "--conductor", tmp / "conductor.py")
    assert second.returncode == 0, second.stderr
    cfg2 = calls(tmp)[-1]["config"]
    assert cfg2 == cfg1
    assert not (fac.parent / "demo" / ".jflow").exists()


def test_legacy_trial_pin_fills_missing_roster_fields_on_resume(fac):  # #238 check-1 defect 1
    tmp = fac.parent.parent
    hq_yml = yaml.safe_load((fac / "hq.yml").read_text())
    hq_yml["brain"] = "../no-brain-here"
    (fac / "hq.yml").write_text(yaml.safe_dump(hq_yml, sort_keys=False))
    issue = 41
    worktree, _ = hq.jflow_worktree(fac.parent / "demo", "org/demo", issue)
    folder = hq.run_dir(worktree, issue)
    folder.mkdir(parents=True, exist_ok=True)
    pinned_build = {"model": "gemini-4-neon", "vendor": "google", "effort": "medium", "fallback": None}
    pinned_check = {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None}
    (folder / hq.TRIAL_PIN).write_text(json.dumps({
        "trial_id": "t-legacy", "repo": "org/demo", "number": issue, "lane": "jflow",
        "arm": "challenger", "selection_policy": "challenger", "eligible": True, "reason": "legacy",
    }) + "\n")
    (folder / hq.TRIAL_CONFIG).write_text(json.dumps({
        "schema_version": 1, "seats": {"build": pinned_build, "check": pinned_check},
    }) + "\n")

    res = hq_run(fac, "conduct", f"org/demo#{issue}", "--conductor", tmp / "conductor.py")
    assert res.returncode == 0, res.stderr
    cfg = calls(tmp)[-1]["config"]
    assert cfg["seats"]["build"] == pinned_build and cfg["seats"]["check"] == pinned_check
    assert cfg["seats"]["spec"]["model"] == "gemini-4-neon"
    assert cfg["knowledge"] == hq.KNOWLEDGE and cfg["different_vendors"] is True


def test_trial_config_picks_non_colliding_other_vendor_for_repo_overrides(fac, monkeypatch):  # #238 check-1 defect 2
    tmp = fac.parent.parent
    roster = yaml.safe_load((fac / "roster.yml").read_text())
    roster["seats"]["spec"] = {"role": "builder", "harness": "codex", "model": "gpt-6.1-sol", "vendor": "openai",
                               "effort": "high", "fallback": None}
    roster["seats"]["build"]["pool"] = [GEMINI]
    roster["repos"] = {"org/demo": {"seats": {
        "build": {"role": "builder", "harness": "codex", "model": "gpt-6.1-sol", "vendor": "openai",
                  "effort": "high", "fallback": None, "reason": "demo builds on openai"},
        "check": {"role": "checker", "harness": "claude-code", "model": "claude-opus-5-5", "vendor": "anthropic",
                  "effort": "high", "fallback": None, "reason": "demo checks on anthropic"},
    }}}
    (fac / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False))
    assert hq.check_roster(fac)[0] == []
    hq.queue_trial(fac, "h1")
    monkeypatch.setenv("STUB_ISSUES", json.dumps({"52": {"body": "- **Run:** jflow-plus-review\n", "labels": []}}))

    res = hq_run(fac, "conduct", "org/demo#52", "--conductor", tmp / "conductor.py")
    assert res.returncode == 0, res.stderr
    cfg = calls(tmp)[-1]["config"]
    assert cfg["seats"]["check"]["vendor"] == "openai" and cfg["different_vendors"] is True
    assert cfg["other_vendor"]["vendor"] == "anthropic"
    jflow = next((p for p in (Path.home() / ".gemini" / "config" / "skills" / "jflow" / "scripts" / "jflow.py",
                              Path.home() / ".claude" / "skills" / "jflow" / "scripts" / "jflow.py")
                  if p.is_file()), None)
    if jflow:
        worktree = hq.jflow_worktree(fac.parent / "demo", "org/demo", 52, create=False)[0]
        cfg_path = hq.run_dir(worktree, 52) / hq.TRIAL_CONFIG
        seat = subprocess.run([sys.executable, str(jflow), "seat", "check", "--repo", str(worktree),
                               "--config", str(cfg_path)], capture_output=True, text=True)
        assert seat.returncode == 0 and json.loads(seat.stdout)["vendor"] == "anthropic", seat.stderr
