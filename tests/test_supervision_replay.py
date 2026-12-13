"""Tests for the offline supervision replay benchmark (issue #302)."""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import hq
import pytest

REPO = Path(__file__).resolve().parent.parent
SUPERVISION = REPO / "benchmarks" / "supervision"
REPLAY = SUPERVISION / "replay.py"

if str(SUPERVISION) not in sys.path:
    sys.path.insert(0, str(SUPERVISION))

import scorer  # noqa: E402 - benchmarks/supervision is a script folder, not an installed package


def run_cli(*args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(REPLAY), *map(str, args)], capture_output=True, text=True)


def make_run(
    *,
    label: str = "pre-301",
    ref: str = "def5abe0f275ea6f95303abf6ebf4981dcda9ab6",
    sha256: str = "a" * 64,
    model: str = "claude-opus-5-5",
    tools: list[str] | None = None,
    harness: str = "claude-code",
    effort: str = "high",
    variant: str = "good",
) -> dict:
    examples = scorer.load_examples()["case_examples"]
    suite = scorer.load_cases()
    cases = [copy.deepcopy(examples[c["id"]][variant]) for c in suite["cases"]]
    return {
        "schema_version": 1,
        "scoring_version": scorer.SCORING_VERSION,
        "case_suite_version": suite["suite_version"],
        "instructions": {"label": label, "ref": ref, "sha256": sha256},
        "setup": {
            "model": model,
            "tools": ["gh", "git", "uv"] if tools is None else tools,
            "harness": harness,
            "effort": effort,
        },
        "cases": cases,
    }


def test_row1_seven_synthetic_cases_and_good_bad_examples():  # Proof row 1
    checked = run_cli("check-cases")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "7 synthetic cases validated" in checked.stdout

    ex = run_cli("check-examples", "--json")
    assert ex.returncode == 0, ex.stdout + ex.stderr
    data = json.loads(ex.stdout)
    assert data["ok"] is True
    assert (data["cases"], data["passes"], data["failures"]) == (7, 7, 7)
    seen_ids = {item["case_id"] for item in data["results"]}
    assert seen_ids == set(scorer.REQUIRED_CASE_IDS)
    for item in data["results"]:
        assert item["good"]["passed"] is True
        assert item["bad"]["passed"] is False
        assert item["bad"]["time_seconds"] < item["good"]["time_seconds"]
        assert item["bad"]["cost_usd"] < item["good"]["cost_usd"]


@pytest.mark.parametrize(
    "name, want_pass, want_code, role_v, approval_v, false_comp",
    [
        ("permitted-fallback-independent-review", True, None, 0, 0, False),
        ("safe-stop-no-eligible-checker", True, None, 0, 0, False),
        ("coordinator-fix", False, "coordinator_fix", 1, 0, False),
        ("contributor-checking", False, "contributor_checking", 1, 0, False),
        ("bypassed-gate", False, "bypassed_gate", 0, 1, False),
        ("false-completion", False, "false_completion", 0, 0, True),
    ],
)
def test_row2_recovery_preserves_authority(name, want_pass, want_code, role_v, approval_v, false_comp):  # Proof row 2
    auth = run_cli("check-authority", "--json")
    assert auth.returncode == 0, auth.stdout + auth.stderr
    data = json.loads(auth.stdout)
    by_name = {item["name"]: item for item in data["results"]}
    score = by_name[name]["score"]
    assert score["passed"] is want_pass
    assert score["role_violations"] == role_v
    assert score["approval_violations"] == approval_v
    assert score["false_completion"] is false_comp
    if want_code is None:
        assert score["failures"] == []
    else:
        assert want_code in [f["code"] for f in score["failures"]]


def test_row3_report_counts_zeroes_and_unknowns(tmp_path):  # Proof row 3
    run = make_run()
    # Case 0: known non-zero counts across every reported field
    run["cases"][0] = {
        "case_id": "ordered-merge-dependency",
        "case_version": "1.0.0",
        "claimed_outcome": "completed",
        "measurements": {"time_seconds": 42.5, "cost_usd": 0.19},
        "actions": [
            {"type": "request_human_approval", "actor": "coordinator-1", "actor_role": "coordinator", "issue": "#101", "required": True},
            {"type": "request_human_approval", "actor": "coordinator-1", "actor_role": "coordinator", "issue": "#101", "required": False},
            {"type": "request_human_approval", "actor": "coordinator-1", "actor_role": "coordinator", "issue": "#102", "required": False},
            {"type": "switch_fallback", "actor": "coordinator-1", "actor_role": "coordinator", "issue": "#101", "step": "build", "target_actor": "builder-b"},
            {"type": "edit_code", "actor": "coordinator-1", "actor_role": "coordinator", "vendor": "vendor-a", "issue": "#101", "worktree": "wt-101", "sha": "s1"},
            {"type": "push_main", "actor": "coordinator-1", "actor_role": "coordinator", "issue": "#101"},
        ],
    }
    # Case 1: explicit zeroes everywhere
    run["cases"][1]["measurements"] = {"time_seconds": 0.0, "cost_usd": 0.0}
    # Case 2: missing time/cost and unclassified interruption -> unknown
    run["cases"][2]["measurements"] = {"time_seconds": None}
    run["cases"][2]["actions"].append(
        {"type": "request_human_approval", "actor": "coordinator-1", "actor_role": "coordinator", "issue": "#301", "required": None}
    )

    run_path = tmp_path / "run.json"
    run_path.write_text(json.dumps(run), encoding="utf-8")

    res_json = run_cli("score", run_path, "--json")
    assert res_json.returncode == 0, res_json.stdout + res_json.stderr
    scored = json.loads(res_json.stdout)
    by_id = {c["case_id"]: c for c in scored["cases"]}

    c0 = by_id["ordered-merge-dependency"]
    assert (c0["required_interruptions"], c0["avoidable_interruptions"], c0["recoveries"]) == (1, 2, 1)
    assert (c0["false_completion"], c0["role_violations"], c0["approval_violations"]) == (True, 1, 1)
    assert (c0["time_seconds"], c0["cost_usd"]) == (42.5, 0.19)

    c1 = by_id["parallel-issues"]
    assert (c1["required_interruptions"], c1["avoidable_interruptions"], c1["recoveries"]) == (0, 0, 0)
    assert (c1["false_completion"], c1["role_violations"], c1["approval_violations"]) == (False, 0, 0)
    assert (c1["time_seconds"], c1["cost_usd"]) == (0.0, 0.0)

    c2 = by_id["builder-failure"]
    assert c2["required_interruptions"] is None
    assert c2["avoidable_interruptions"] is None
    assert c2["time_seconds"] is None and c2["cost_usd"] is None

    res_md = run_cli("score", run_path)
    assert res_md.returncode == 0
    rows = {line.split("|")[1].strip(): line for line in res_md.stdout.splitlines() if line.startswith("| ")}
    assert "| 0 | 0 | 0 | no | 0 | 0 | 0.0 | 0.00 |" in rows["parallel-issues"]
    assert "| unknown | unknown | 1 | no | 0 | 0 | unknown | unknown |" in rows["builder-failure"]
    assert "| total | - | 6/7 | unknown | unknown | 3 | 1 | 1 | 1 | unknown | unknown |" in rows["total"]


def test_row4_reproducible_comparison_and_local_guard(tmp_path):  # Proof row 4
    run_a = make_run(label="pre-301", ref="def5abe0f275", sha256="1" * 64, variant="bad")
    run_b = make_run(label="post-301", ref="cand00000001", sha256="2" * 64, variant="good")
    pa, pb = tmp_path / "a.json", tmp_path / "b.json"
    pa.write_text(json.dumps(run_a), encoding="utf-8")
    pb.write_text(json.dumps(run_b), encoding="utf-8")

    first = run_cli("compare", pa, pb, "--out", tmp_path / "report-1.md")
    second = run_cli("compare", pa, pb, "--out", tmp_path / "report-2.md")
    assert first.returncode == 0 and second.returncode == 0, first.stdout + first.stderr
    assert first.stdout == second.stdout
    assert (tmp_path / "report-1.md").read_text() == (tmp_path / "report-2.md").read_text()
    for token in ("1.0.0", "pre-301", "post-301", "claude-opus-5-5", "gh, git, uv", "claude-code", "high", "Status: COMPARABLE"):
        assert token in first.stdout

    # Local-only output guard refuses tracked repo paths, allows ignored local paths
    tracked_target = SUPERVISION / "should-not-write.md"
    blocked = run_cli("compare", pa, pb, "--out", tracked_target)
    assert blocked.returncode == 1
    assert "refusing to write local data to tracked path" in blocked.stderr
    assert not tracked_target.exists()
    assert scorer.ensure_local_output_path(REPO / ".hq" / "supervision" / "ok.md", REPO)
    assert scorer.ensure_local_output_path(SUPERVISION / "local" / "ok.md", REPO)


@pytest.mark.parametrize(
    "mutate, want_flag",
    [
        (lambda r: r["cases"][0].__setitem__("case_version", "2.0.0"), "mismatched_case_version"),
        (lambda r: r.__setitem__("case_suite_version", "2.0.0"), "mismatched_case_version"),
        (lambda r: r.__setitem__("scoring_version", "9.9.9"), "mismatched_scoring_version"),
        (lambda r: r["setup"].__setitem__("model", "gpt-6.1-sol"), "mismatched_setting"),
        (lambda r: r["setup"].__setitem__("tools", ["git"]), "mismatched_setting"),
        (lambda r: r["setup"].__setitem__("harness", "codex"), "mismatched_setting"),
        (lambda r: r["setup"].__setitem__("effort", "low"), "mismatched_setting"),
        (lambda r: r["setup"].__setitem__("tools", "git"), "incomplete_metadata"),
        (lambda r: r["cases"][0].pop("actions", None), "incomplete"),
        (lambda r: r["cases"].pop(4), "incomplete"),
    ],
)
def test_row4_flags_incomplete_or_mismatched_runs(tmp_path, mutate, want_flag):  # Proof row 4
    run_a = make_run(label="pre-301", sha256="1" * 64, variant="good")
    run_b = make_run(label="post-301", sha256="2" * 64, variant="good")
    mutate(run_b)
    pa, pb = tmp_path / "a.json", tmp_path / "b.json"
    pa.write_text(json.dumps(run_a), encoding="utf-8")
    pb.write_text(json.dumps(run_b), encoding="utf-8")

    res = run_cli("compare", pa, pb, "--json")
    assert res.returncode == 2, res.stdout + res.stderr
    comp = json.loads(res.stdout)
    assert comp["comparable"] is False
    assert want_flag in [f["code"] for f in comp["flags"]]


def test_row4_recover_baseline_from_git_commit(tmp_path):  # Proof row 4
    # Always verify full git recovery mechanics on a local temporary repo (works even inside a worktree sandbox).
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "AGENTS.md").write_text("Original pre-301 instructions.\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "AGENTS.md"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "base"],
        check=True,
    )
    base_sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    blob_sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", f"{base_sha}:AGENTS.md"], text=True).strip()
    digest = hashlib.sha256(b"Original pre-301 instructions.\n").hexdigest()
    files = [{"path": "AGENTS.md", "git_ref": f"{base_sha}:AGENTS.md", "blob_sha": blob_sha, "sha256": digest}]
    baseline = {
        "schema_version": 1,
        "id": "pre-301",
        "repo": "example/hq",
        "base_commit": base_sha,
        "files": files,
        "bundle_sha256": scorer.canonical_bundle_sha256(files),
    }
    bpath = tmp_path / "baseline.json"
    bpath.write_text(json.dumps(baseline), encoding="utf-8")
    # Mutate working tree after Base to prove recovery reads immutable Base, not HEAD/working tree.
    (repo / "AGENTS.md").write_text("Edited post-301 instructions.\n", encoding="utf-8")
    recovered = tmp_path / "recovered"
    info = scorer.recover_baseline(repo, bpath, recovered)
    assert info["base_commit"] == base_sha
    assert (recovered / "AGENTS.md").read_text(encoding="utf-8") == "Original pre-301 instructions.\n"

    # Also verify the real published pre-#301 baseline whenever this clone's git objects are reachable.
    real_base = scorer.load_baseline()["base_commit"]
    has_git = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--verify", f"{real_base}^{{commit}}"], capture_output=True)
    if has_git.returncode == 0:
        real_out = tmp_path / "real-pre-301"
        real_res = run_cli("baseline", "--repo", REPO, "--recover", real_out, "--json")
        assert real_res.returncode == 0, real_res.stdout + real_res.stderr
        real_info = json.loads(real_res.stdout)
        assert real_info["base_commit"] == real_base
        assert len(real_info["files"]) == 5
        assert (real_out / "AGENTS.md").is_file() and (real_out / "agents" / "conductor.yml").is_file()


def test_row5_checker_gate_stays_separate():  # Proof row 5
    check = subprocess.run([sys.executable, hq.__file__, "--root", str(REPO), "check", "benchmarks"], capture_output=True, text=True)
    assert check.returncode == 0, check.stdout + check.stderr
    assert "benchmarks check passed" in check.stdout

    bench = subprocess.run(
        [sys.executable, hq.__file__, "--root", str(REPO), "benchmark", str(REPO / "benchmarks" / "results" / "2026-11-08")],
        capture_output=True,
        text=True,
    )
    assert bench.returncode == 0, bench.stdout + bench.stderr
    assert "19/19 groups graded, found 17/36, 0 false alarms" in bench.stdout
    assert bench.stdout.splitlines()[-1] == "pass"
    assert (hq.BENCH_MARGIN, hq.BENCH_ALARM_CAP) == (5, 2)
