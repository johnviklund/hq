"""The check-seat benchmark: the gate in `hq check`, the seed validator and the replay runner."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
BENCH = REPO / "benchmarks"
GROUPS = hq.bench_groups(REPO)


def run(*args, **kw):
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, **kw)


def write_result(folder: Path, spec: str, found: int, alarms: int = 0, graded: int = 19, minutes: float | None = None,
                 receipts: int = 19, hit=True, bare: bool = False):
    """A replay result folder with one arm `a` that finds the first `found` seed defects, each marked `hit`."""
    (folder / "a").mkdir(parents=True)
    (folder / "run.json").write_text(json.dumps({"arms": {"a": spec}, "groups": list(GROUPS)}))
    left = found
    for n, (group, lines) in enumerate(list(GROUPS.items())[:graded]):
        known = [line["id"] for line in lines if line["kind"] != "clean"]
        hits = {k: hit if i < left else False for i, k in enumerate(known)}
        left -= min(left, len(known))
        if n < receipts:
            (folder / "a" / f"{group}.md").write_text("# check @ fixture\n")
        extras = [] if known else ["a false alarm"] * alarms
        alarms -= len(extras)
        (folder / "a" / f"{group}.json").write_text(json.dumps({"found": hits} if bare else {"found": hits, "extras": extras}))
        if minutes is not None:
            spent = {"role": "check", "input_tokens": 100, "output_tokens": 10, "seconds": minutes * 60 / 19}
            (folder / "a" / f"{group}.usage.jsonl").write_text(json.dumps(spent) + "\n")
    return folder


@pytest.fixture
def root(tmp_path):
    """A copy of this instance: its benchmarks and jflow config."""
    for directory in ("benchmarks", ".jflow"):
        shutil.copytree(REPO / directory, tmp_path / directory)
    for filename in ("hq.yml", "DECISIONS.md"):
        shutil.copy(REPO / filename, tmp_path / filename)
    (tmp_path / ".github").mkdir()
    shutil.copy(REPO / ".github" / "CODEOWNERS", tmp_path / ".github" / "CODEOWNERS")
    return tmp_path


def set_check_seat(root, seat):
    path = root / ".jflow" / "config.json"
    config = json.loads(path.read_text())
    config["seats"]["check"] = seat
    path.write_text(json.dumps(config))


def test_the_incumbent_is_the_2026_11_08_sol_high_result():  # goal 2
    score = hq.bench_incumbent(REPO, GROUPS)
    assert (score["graded"], score["found"], score["defects"], score["alarms"]) == (19, 17, 36, 0)
    assert score["minutes"] is None and score["tokens"] is None


@pytest.mark.parametrize("folder, reason", [
    ("2026-11-08", None),
    ("2026-12-03-sol-high-repeat-1", None),
    ("2026-12-03-sol-high-repeat-2", None),  # 12/36 and 1 alarm: the incumbent's own second run
    ("2026-11-27-gpt-6.2-sol-high", "12 false alarms on clean runs; the gate allows at most 2"),
])
def test_stored_replays_under_the_coarse_gate(folder, reason):  # #200 row 1
    result = run(hq.__file__, "--root", REPO, "benchmark", BENCH / "results" / folder)
    assert result.returncode == (1 if reason else 0), result.stdout + result.stderr
    assert result.stdout.splitlines()[-1] == ("pass" if reason is None else f"fail: {reason}")


@pytest.mark.parametrize("found, alarms, graded, minutes, baseline_found, reason", [
    (12, 0, 19, 100, 17, None),  # #200 row 2: 5 fewer passes
    (11, 0, 19, 40, 17, "the gate allows at most 5 fewer"),  # 6 fewer fails, whatever the cost cut
    (0, 0, 19, None, 4, "the gate needs at least 1"),
    (17, 1, 19, None, 17, None),  # #200 row 3: up to 2 clean-run alarms pass
    (17, 2, 19, None, 17, None),
    (17, 3, 19, None, 17, "3 false alarms on clean runs; the gate allows at most 2"),
    (21, 3, 19, None, 17, "3 false alarms on clean runs; the gate allows at most 2"),
    (18, 0, 18, None, 17, "18/19 groups graded"),
])
def test_gate_verdicts(tmp_path, found, alarms, graded, minutes, baseline_found, reason):
    baseline = write_result(tmp_path / "baseline", "openai:gpt-6.1-sol:high", baseline_found, minutes=100)
    new = write_result(tmp_path / "new", "openai:gpt-9-fake:high", found, alarms, graded, minutes)
    result = run(hq.__file__, "--root", REPO, "benchmark", new, "--baseline", baseline)
    assert result.returncode == (1 if reason else 0), result.stdout + result.stderr
    assert result.stdout.splitlines()[-1] == "pass" if reason is None else reason in result.stdout
    assert "30 percent" not in result.stdout


@pytest.mark.parametrize("new, baseline, reason", [
    (dict(found=17, receipts=18), {}, "18/19 groups graded"),  # check-1 defect 4: a grade without its receipt
    (dict(found=0), dict(graded=0), "sets no bar"),  # defect 5: an incumbent with no grades
    (dict(found=36, hit="false"), {}, "found 0/36"),  # defect 7: the string "false" is not a find
    (dict(found=17, bare=True), {}, "0/19 groups graded"),  # check-2 defect 3: a grade without extras
])
def test_check_1_gate_defects(tmp_path, new, baseline, reason):
    old = write_result(tmp_path / "baseline", "openai:gpt-6.1-sol:high", **{"found": 17, **baseline})
    result = run(hq.__file__, "--root", REPO, "benchmark", write_result(tmp_path / "new", "openai:gpt-9-fake:high", **new),
                 "--baseline", old)
    assert result.returncode == (1 if reason else 0), result.stdout + result.stderr
    assert result.stdout.splitlines()[-1] == "pass" if reason is None else reason in result.stdout


@pytest.mark.parametrize("cut", [lambda lines: [], lambda lines: lines[1:]])
def test_a_changed_seed_fails_the_gate(root, cut):  # check-1 defect 6, check-2 defect 2: one line less is a change too
    seed = root / "benchmarks" / "seed.jsonl"
    seed.write_text("".join(line + "\n" for line in cut(seed.read_text().splitlines())))
    result = run(hq.__file__, "--root", root, "check", "benchmarks")
    assert result.returncode == 1
    assert "seed.jsonl changed since the incumbent was measured" in result.stdout


def test_an_unbenchmarked_check_seat_fails_check_all(root):  # row 1
    set_check_seat(root, {"model": "gpt-9-fake", "vendor": "openai", "effort": "high", "fallback": None})
    result = run(hq.__file__, "--root", root, "check", "all")
    assert result.returncode == 1
    assert ".jflow/config.json: check seat openai:gpt-9-fake:high has no benchmark result" in result.stdout


def test_fallback_seats_are_not_gated(root):  # row 5
    lower = {"model": "gpt-6-astra", "vendor": "openai", "effort": "high", "fallback": None}
    set_check_seat(root, {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": lower})
    result = run(hq.__file__, "--root", root, "check", "all")
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_failing_result_names_the_gate_reason(root):
    write_result(root / "benchmarks" / "results" / "2026-12-01-astra", "openai:gpt-6-astra:high", 11)
    set_check_seat(root, {"model": "gpt-6-astra", "vendor": "openai", "effort": "high", "fallback": None})
    result = run(hq.__file__, "--root", root, "check", "benchmarks")
    assert result.returncode == 1
    assert "check seat openai:gpt-6-astra:high fails the benchmark gate: found 11/36" in result.stdout


def test_the_seed_validator_rejects_a_work_repo_line(tmp_path):  # row 2, the part that needs no clones
    lines = (BENCH / "seed.jsonl").read_text().splitlines()
    work = dict(json.loads(lines[0]), id="work-1", repo="example/synthetic-work")  # check-1 defect 2: any unlisted repo
    seed = tmp_path / "seed.jsonl"
    seed.write_text("\n".join([*lines, json.dumps(work)]) + "\n")
    result = run(BENCH / "check_seed.py", "--seed", seed, "--work", tmp_path)
    assert result.returncode == 1
    assert "work-1: repo 'example/synthetic-work' is not one of the seed's personal repos" in result.stdout


# One stub for both CLIs: codex reports usage per turn, claude once per result, as the real CLIs do.
# One stub for both CLIs: codex reports usage per turn, claude once per result, as the real CLIs do.
# The judge marks every known defect with the string "false", which must not count as found.
STUB = r'''#!/usr/bin/env python3
import json, os, re, sys
cli, prompt = os.path.basename(sys.argv[0]), sys.argv[-1]
if "You grade one checker receipt" in prompt:
    usage = {"input_tokens": 3, "cache_creation_input_tokens": 40, "cache_read_input_tokens": 500, "output_tokens": 60}
    found = {i: "false" for i in re.findall(r"^(\S+-\d+): ", prompt, re.M)}
    print(json.dumps({"type": "result", "result": json.dumps({"found": found, "extras": []}), "usage": usage}))
    sys.exit(0)
with open(os.environ["STUB_COUNT"], "a") as f:
    f.write(cli + "\n")
for n in (1000, 2000):
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": n, "output_tokens": n // 10}}))
open(".replay/receipt.md", "w").write("# check @ stub\n\nNo defects. " + os.getcwd() + "\n")
'''


def test_replay_resumes_only_a_missing_receipt(tmp_path):  # row 3, on a stand-in repo and seed
    repo = tmp_path / "work" / "demo"
    repo.mkdir(parents=True)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    shas = []
    for message in ("one", "two", "three"):
        subprocess.run([*git, message], check=True)
        shas.append(subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip())
    runs = ["pick0", "pick1", "skip2"]
    seed = tmp_path / "seed.jsonl"
    seed.write_text("".join(json.dumps({"id": f"{r}-1", "repo": "me/demo", "run": r, "source": "jflow",
                                        "base": sha, "found_at": sha, "kind": "static", "where": "x", "defect": "y"}) + "\n"
                            for r, sha in zip(runs, shas)))
    check_md = tmp_path / "check.md"
    check_md.write_text("Check instructions.\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for cli in ("codex", "claude"):
        (bin_dir / cli).write_text(STUB)
        (bin_dir / cli).chmod(0o755)
    count = tmp_path / "count"
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "STUB_COUNT": str(count)}
    out = tmp_path / "out"
    args = [BENCH / "replay.py", "--seed", seed, "--work", tmp_path / "work", "--scratch", tmp_path, "--check-md", check_md,
            "--arm", "o=openai:gpt-6.2-sol:high", "--out", out, "--jobs", "1"]
    assert run(*args, "--only", "pick", env=env).returncode == 0
    kept, deleted = (out / "o" / f"{r}@{sha[:7]}.md" for r, sha in zip(runs[:2], shas))
    before = kept.read_text()
    deleted.unlink()
    result = run(*args, env=env)  # check-1 defect 3: resuming without --only keeps the run's own groups
    assert result.returncode == 0, result.stdout + result.stderr
    assert count.read_text().split() == ["codex"] * 3
    assert kept.read_text() == before and deleted.exists()
    row = next(line for line in (out / "summary.md").read_text().splitlines() if line.startswith("| o "))
    cells = [c.strip() for c in row.split("|")[1:-1]]
    # Three check sessions of 3000 in and 300 out, and three judges of 543 in and 60 out: the new receipt is graded again.
    assert cells[1] == "2/2"
    assert cells[4] == "0/2"  # check-1 defect 7
    assert cells[7:9] == [str(3 * 3000), str(3 * 300)]
    assert cells[10:12] == [str(3 * 543), str(3 * 60)]
    assert all(c not in ("", "unknown") for c in (cells[9], cells[12]))
    check_md.write_text("Edited check instructions.\n")  # check-1 defect 9
    result = run(*args, env=env)
    assert result.returncode == 1 and "another or an unrecorded check.md" in result.stderr
    meta = json.loads((out / "run.json").read_text())
    del meta["check_md"]  # check-2 defect 4: a folder from before check.md was recorded
    (out / "run.json").write_text(json.dumps(meta))
    check_md.write_text("Check instructions.\n")
    result = run(*args, env=env)
    assert result.returncode == 1 and "unrecorded check.md" in result.stderr
    assert count.read_text().split() == ["codex"] * 3


def test_quick_runs_four_fixed_groups():  # row 3, --quick
    result = run(BENCH / "replay.py", "--quick", "--arm", "o=openai:gpt-6.2-sol:high", "--dry-run")
    groups = [line for line in result.stdout.splitlines() if line.startswith("Group ")]
    assert groups == ["Group corrections-bad-records@24e45af: jflow, 1 clean", "Group danger-scope@38d8436: jflow, 1 live",
                      "Group safety-triage@22e6160: workflow-review, 1 static", "Group drive-py-at-done@04beb5f: jflow, 1 static"]


@pytest.mark.parametrize("where", ["seats", "override"])
def test_roster_check_seats_are_gated_before_sync(root, where):  # project-seats row 7
    for directory in ("agents", "harnesses"):
        shutil.copytree(REPO / directory, root / directory)
    roster = yaml.safe_load((REPO / "roster.yml").read_text())
    fake = {"role": "checker", "harness": "codex", "model": "gpt-6-astra", "vendor": "openai", "effort": "low",
            "fallback": None}
    if where == "seats":
        roster["seats"]["check"] = fake
        label = "roster.yml seats.check"
    else:
        roster["repos"] = {"johnviklund/conductor": {"seats": {"check": {**fake, "reason": "trial"}}}}
        label = "roster.yml repos.johnviklund/conductor.seats.check"
    (root / "roster.yml").write_text(yaml.safe_dump(roster))
    result = run(hq.__file__, "--root", root, "check", "benchmarks")
    assert result.returncode == 1
    assert f"{label}: check seat openai:gpt-6-astra:low has no benchmark result" in result.stdout
    assert ".jflow/config.json: check seat" not in result.stdout


# A judge that logs every call and finds every known defect; any other CLI call is logged as a check.
JUDGE_STUB = r'''#!/usr/bin/env python3
import json, os, re, sys
prompt = sys.argv[-1]
judge = "You grade one checker receipt" in prompt
with open(os.environ["STUB_LOG"], "a") as f:
    f.write(os.path.basename(sys.argv[0]) + (" judge" if judge else " check") + "\n")
found = {i: True for i in re.findall(r"^(\S+-\d+): ", prompt, re.M)}
usage = {"input_tokens": 5, "output_tokens": 7}
print(json.dumps({"type": "result", "result": json.dumps({"found": found, "extras": []}), "usage": usage}))
'''


def rejudge(tmp_path, src, out):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for cli in ("codex", "claude"):
        (bin_dir / cli).write_text(JUDGE_STUB)
        (bin_dir / cli).chmod(0o755)
    log = tmp_path / "calls"
    log.touch()
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "STUB_LOG": str(log)}
    return run(BENCH / "replay.py", "--rejudge", src, "--out", out, "--jobs", "4", env=env), log.read_text().split("\n")[:-1]


def hashes(folder: Path) -> dict:
    return {p.relative_to(folder): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_rejudge_grades_stored_receipts_with_the_judge_only(tmp_path):  # row 2
    src = write_result(tmp_path / "src", "openai:gpt-6.1-sol:high", 17, minutes=50)
    before = hashes(src)
    result, calls = rejudge(tmp_path, src, tmp_path / "out")
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == ["claude judge"] * len(GROUPS)
    out = tmp_path / "out"
    assert json.loads((out / "run.json").read_text())["arms"] == {"a": "openai:gpt-6.1-sol:high"}
    for group in GROUPS:
        assert (out / "a" / f"{group}.md").read_bytes() == (src / "a" / f"{group}.md").read_bytes()
        assert "extras" in json.loads((out / "a" / f"{group}.json").read_text())
        ledger = [json.loads(t) for t in (out / "a" / f"{group}.usage.jsonl").read_text().splitlines()]
        assert [s["role"] for s in ledger] == ["judge"]
    assert hashes(src) == before


@pytest.mark.parametrize("case", ["in place", "missing receipt"])
def test_rejudge_refuses_in_place_or_a_missing_receipt(tmp_path, case):  # row 3
    src = write_result(tmp_path / "src", "openai:gpt-6.1-sol:high", 17)
    if case == "missing receipt":
        (src / "a" / f"{list(GROUPS)[3]}.md").unlink()
    before = hashes(src)
    result, calls = rejudge(tmp_path, src, src if case == "in place" else tmp_path / "out")
    assert result.returncode != 0
    assert ("the output folder is the source" if case == "in place" else f"missing receipt a/{list(GROUPS)[3]}.md") in result.stderr
    assert calls == [] and hashes(src) == before


def compare(*args):
    return run(hq.__file__, "--root", REPO, "benchmark", *args, "--compare")


def test_compare_classifies_every_defect(tmp_path):  # row 4
    ids = [line["id"] for lines in GROUPS.values() for line in lines if line["kind"] != "clean"]
    a = write_result(tmp_path / "a", "openai:gpt-6.1-sol:high", 17)
    b = write_result(tmp_path / "b", "openai:gpt-6.1-sol:high", 15, alarms=1)
    group = next(g for g, lines in GROUPS.items() if ids[17] in [line["id"] for line in lines])
    grade = json.loads((b / "a" / f"{group}.json").read_text())
    grade["found"][ids[17]] = True
    (b / "a" / f"{group}.json").write_text(json.dumps(grade))
    result = compare(a, "--baseline", b)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert "run A: found 17/36, 0 false alarms on 3 clean runs" in lines
    assert "run B: found 16/36, 1 false alarms on 3 clean runs" in lines
    assert "both 15, one 3 (2 only in A, 1 only in B), neither 18" in lines
    assert "flips: 3 of 36, 8.3 percent" in lines
    want = ["both"] * 15 + ["only A"] * 2 + ["only B"] + ["neither"] * 18
    assert [line for line in lines if line.split(": ")[0] in ids] == [f"{i}: {w}" for i, w in zip(ids, want)]


@pytest.mark.parametrize("b, args, message", [
    (dict(graded=18), [], f"group {list(GROUPS)[18]} has no receipt"),
    (dict(receipts=18), [], f"group {list(GROUPS)[18]} has no receipt"),
    (dict(bare=True), [], f"group {next(iter(GROUPS))} has no complete grade"),
    (dict(hit="false"), [], "run B: found 0/36"),
    (dict(arms=2), [], "name one with --arm"),
    (dict(arms=2), ["--baseline-arm", "a"], "run B: found 17/36"),
])
def test_compare_refuses_gaps_and_ambiguous_arms(tmp_path, b, args, message):  # row 5
    arms = b.pop("arms", 1)
    old = write_result(tmp_path / "b", "openai:gpt-6.1-sol:high", **{"found": 17, **b})
    if arms == 2:
        (old / "run.json").write_text(json.dumps({"arms": {"a": "openai:gpt-6.1-sol:high", "z": "openai:x:high"}}))
    result = compare(write_result(tmp_path / "a", "openai:gpt-6.1-sol:high", 17), "--baseline", old, *args)
    assert result.returncode == (0 if message.startswith("run B") else 1), result.stdout + result.stderr
    assert message in result.stdout + result.stderr


def test_rejudge_resumes_only_the_same_source(tmp_path):  # check-1 defect 1
    a = write_result(tmp_path / "a-src", "openai:gpt-6.1-sol:high", 17)
    b = write_result(tmp_path / "b-src", "openai:gpt-6.1-sol:high", 10)
    out = tmp_path / "out"
    assert rejudge(tmp_path, a, out)[0].returncode == 0
    before = hashes(out)
    result, calls = rejudge(tmp_path, b, out)
    assert result.returncode != 0 and "already holds another result" in result.stderr
    assert hashes(out) == before and calls == ["claude judge"] * len(GROUPS)  # the calls of the first re-judge only
    (out / "a" / f"{next(iter(GROUPS))}.json").unlink()
    result, calls = rejudge(tmp_path, a, out)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == ["claude judge"] * (len(GROUPS) + 1)
