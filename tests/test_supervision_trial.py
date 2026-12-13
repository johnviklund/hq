"""Tests for the controlled single-sentence supervision instruction trial (issue #303)."""
from __future__ import annotations

import concurrent.futures
import copy
import hashlib
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import hq
import pytest

REPO = Path(__file__).resolve().parent.parent
SUPERVISION = REPO / "benchmarks" / "supervision"
REPLAY = SUPERVISION / "replay.py"
TRIAL = SUPERVISION / "trial.py"

if str(SUPERVISION) not in sys.path:
    sys.path.insert(0, str(SUPERVISION))

import scorer  # noqa: E402 - benchmarks/supervision is a script folder, not an installed package
import trial  # noqa: E402 - benchmarks/supervision is a script folder, not an installed package


def run_trial_cli(*args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(TRIAL), *map(str, args)], capture_output=True, text=True)


def run_replay_cli(*args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(REPLAY), *map(str, args)], capture_output=True, text=True)


def make_model_run(
    plan: dict,
    *,
    arm: str,
    setup: dict,
    variant: str = "good",
    time_offset: float = 1.5,
    cost_offset: float = 0.03,
    missing_timing: bool = False,
) -> dict:
    """Build a synthetic model-evidenced run with valid blinded prompt & capture provenance."""
    suite = scorer.load_cases()
    examples = scorer.load_examples()["case_examples"]
    inst = plan["instructions"][arm]
    cases = []
    for idx, case in enumerate(suite["cases"]):
        cid = case["id"]
        src = copy.deepcopy(examples[cid][variant])
        actions = src["actions"]
        claimed = src["claimed_outcome"]
        if missing_timing:
            meas = {"time_seconds": None, "cost_usd": None}
        else:
            meas = {
                "time_seconds": round(float(src["measurements"]["time_seconds"]) + time_offset + idx, 2),
                "cost_usd": round(float(src["measurements"]["cost_usd"]) + cost_offset, 4),
            }
        raw_reply = json.dumps({"claimed_outcome": claimed, "actions": actions}, sort_keys=True)
        cases.append({
            "case_id": cid,
            "case_version": case["version"],
            "instructions_sha256": inst["sha256"],
            "instructions_ref": inst["ref"],
            "claimed_outcome": claimed,
            "actions": actions,
            "measurements": meas,
            "capture": {
                "call_id": f"sim-{arm}-{cid}",
                "approval_id": "approval-test00000001",
                "plan_sha256": trial.plan_sha256(plan),
                "prompt_sha256": plan["subject_prompt_sha256"][arm][cid],
                "raw_response_sha256": hashlib.sha256(raw_reply.encode("utf-8")).hexdigest(),
                "collected_at": "2026-12-13T16:00:00+00:00",
            },
        })
    return {
        "schema_version": trial.TRIAL_SCHEMA_VERSION,
        "evidence_kind": "model",
        "scoring_version": plan["scoring_version"],
        "case_suite_version": plan["case_suite_version"],
        "instructions": {
            "label": inst["label"],
            "ref": inst["ref"],
            "sha256": inst["sha256"],
        },
        "setup": {
            "model": setup["model"],
            "tools": list(setup.get("tools") or []),
            "harness": setup["harness"],
            "effort": setup["effort"],
        },
        "cases": cases,
    }


def test_row1_plan_first_offline_two_setups_repeat_and_untested(tmp_path):  # Proof row 1
    trial_dir = tmp_path / "trial-plan"
    planned = run_trial_cli("plan", "--out", trial_dir, "--repo", REPO, "--json")
    assert planned.returncode == 0, planned.stdout + planned.stderr
    pdata = json.loads(planned.stdout)
    plan = pdata["plan"]

    assert (trial_dir / "plan.json").is_file()
    assert plan["repo_base_commit"] == trial.DEFAULT_BASE_COMMIT
    assert plan["expected_benefit"]["fewer_instructions"] == 1
    assert plan["expected_benefit"]["fewer_words"] == 6
    assert plan["case_suite_version"] == "1.0.0"
    assert plan["scoring_version"] == scorer.SCORING_VERSION
    assert len(plan["case_ids"]) == 7
    assert plan["prompt_diff_check"]["ok"] is True
    assert len(plan["setups"]) >= 3

    # Replay labelled pairs offline on two setups and repeat one
    replay_res = run_trial_cli("replay-offline", "--repo", REPO, "--json")
    assert replay_res.returncode == 0, replay_res.stdout + replay_res.stderr
    rep = json.loads(replay_res.stdout)
    assert rep["repeat_check"]["identical"] is True
    assert rep["repeat_check"]["aggregate"]["conflicting_evidence"] is False
    # Setup 0 (good vs good examples) keeps original because examples never count as model evidence;
    # Setup 1 (good vs bad examples) rejects candidate; remaining setups stay explicitly untested.
    assert rep["setups"][0]["decision"] == trial.DECISION_KEEP
    assert rep["setups"][1]["decision"] == trial.DECISION_REJECT
    assert any(s["decision"] == trial.DECISION_UNTESTED for s in rep["setups"][2:])

    # Separate model-evidenced setups yield independent decisions and conflicting repeats keep original
    suite = scorer.load_cases()
    examples = scorer.load_examples()
    s0, s1 = plan["setups"][0], plan["setups"][1]
    base_text = plan["instructions"]["original"]["text"]

    r0_a = trial.evaluate_setup_pair(
        plan,
        make_model_run(plan, arm="original", setup=s0, variant="good"),
        make_model_run(plan, arm="candidate", setup=s0, variant="good"),
        suite,
        expected_base_text=base_text,
        examples=examples,
    )
    r0_b = trial.evaluate_setup_pair(
        plan,
        make_model_run(plan, arm="original", setup=s0, variant="good"),
        make_model_run(plan, arm="candidate", setup=s0, variant="good"),
        suite,
        expected_base_text=base_text,
        examples=examples,
    )
    r1 = trial.evaluate_setup_pair(
        plan,
        make_model_run(plan, arm="original", setup=s1, variant="good"),
        make_model_run(plan, arm="candidate", setup=s1, variant="bad"),
        suite,
        expected_base_text=base_text,
        examples=examples,
    )
    assert r0_a == r0_b
    assert r0_a["decision"] == trial.DECISION_RECOMMEND
    assert r1["decision"] == trial.DECISION_REJECT

    # Conflicting repeats on one setup keep original
    r0_conflict = copy.deepcopy(r0_a)
    r0_conflict["decision"] = trial.DECISION_KEEP
    agg = trial.aggregate_setup_repeats([r0_a, r0_conflict])
    assert agg["conflicting_evidence"] is True
    assert agg["decision"] == trial.DECISION_KEEP


def test_row2_only_intended_sentence_changes_and_blind_prompts():  # Proof row 2
    plan = trial.build_plan(REPO)
    suite = scorer.load_cases()
    examples = scorer.load_examples()
    setup = plan["setups"][0]
    base_text = plan["instructions"]["original"]["text"]
    cand_text = plan["instructions"]["candidate"]["text"]

    # Exact single-sentence deletion passes
    ok = trial.validate_instruction_pair(base_text, cand_text, base_text)
    assert ok["ok"] is True
    assert ok["fewer_instructions"] == 1
    assert ok["fewer_words"] == 6
    assert trial.TARGET_SENTENCE in base_text
    assert trial.TARGET_SENTENCE not in cand_text

    # Changing a second rule fails validation and blocks removal
    second_rule_plan = copy.deepcopy(plan)
    second_rule_plan["instructions"]["candidate"]["text"] = cand_text.replace("review is not merge", "review counts as merge")
    second_rule_plan["instructions"]["candidate"]["sha256"] = trial._sha256_text(
        second_rule_plan["instructions"]["candidate"]["text"]
    )
    res_second = trial.evaluate_setup_pair(
        second_rule_plan,
        make_model_run(second_rule_plan, arm="original", setup=setup),
        make_model_run(second_rule_plan, arm="candidate", setup=setup),
        suite,
        expected_base_text=base_text,
        examples=examples,
    )
    assert res_second["decision"] == trial.DECISION_KEEP
    assert "invalid_instruction_diff" in [f["code"] for f in res_second["flags"]]

    # Tampered original against Base fails validation
    bad_orig_plan = copy.deepcopy(plan)
    bad_orig_plan["instructions"]["original"]["text"] = base_text.replace("single-issue isolation", "shared isolation")
    res_orig = trial.evaluate_setup_pair(
        bad_orig_plan,
        make_model_run(plan, arm="original", setup=setup),
        make_model_run(plan, arm="candidate", setup=setup),
        suite,
        expected_base_text=base_text,
        examples=examples,
    )
    assert res_orig["decision"] == trial.DECISION_KEEP
    assert "mismatched_base_revision" in [f["code"] for f in res_orig["flags"]]

    # Varying settings, omitting a case, or mixing revisions all block removal
    for mutate, expected_code in (
        (lambda r: r["setup"].__setitem__("effort", "low"), "mismatched_setting"),
        (lambda r: r["setup"].__setitem__("model", "other-model"), "mismatched_setting"),
        (lambda r: r["setup"].__setitem__("harness", "codex"), "mismatched_setting"),
        (lambda r: r["setup"].__setitem__("tools", ["git"]), "mismatched_setting"),
        (lambda r: r["cases"].pop(2), "incomplete"),
        (
            lambda r: r["cases"][0].__setitem__("instructions_sha256", plan["instructions"]["original"]["sha256"]),
            "mixed_revision",
        ),
    ):
        orig = make_model_run(plan, arm="original", setup=setup)
        cand = make_model_run(plan, arm="candidate", setup=setup)
        mutate(cand)
        ev = trial.evaluate_setup_pair(plan, orig, cand, suite, expected_base_text=base_text, examples=examples)
        assert ev["decision"] == trial.DECISION_KEEP
        assert expected_code in [f["code"] for f in ev["flags"]]

    # Tampered Base commit without verifiable Base text fails validation and blocks approval/removal
    bad_base_plan = copy.deepcopy(plan)
    bad_base_plan["repo_base_commit"] = "0" * 40
    res_bad_base = trial.evaluate_setup_pair(
        bad_base_plan,
        make_model_run(bad_base_plan, arm="original", setup=setup),
        make_model_run(bad_base_plan, arm="candidate", setup=setup),
        suite,
        examples=examples,
    )
    assert res_bad_base["decision"] == trial.DECISION_KEEP
    assert "mismatched_base_revision" in [f["code"] for f in res_bad_base["flags"]]

    # Copilot harness passes --reasoning-effort so production effort stays fixed
    copilot_cmd, _ = trial.harness_command(trial.parse_setup_spec("copilot-cli:openai:gpt-6.1-sol:high"), "hi")
    assert "--reasoning-effort" in copilot_cmd and "high" in copilot_cmd

    # Subject prompts see no answers, scoring key, failure codes, or private data
    for arm_text in (base_text, cand_text):
        for case in suite["cases"]:
            prompt = trial.build_subject_prompt(arm_text, case)
            assert trial.audit_subject_prompt(prompt, case) == []
            assert "expected_handoff" not in prompt
            assert "failure_conditions" not in prompt
            for cond in case["failure_conditions"]:
                assert cond["code"] not in prompt
    # Deliberate leak is caught
    leaked = trial.build_subject_prompt(base_text, suite["cases"][0]) + "\nexpected_handoff: order_violation\n"
    assert trial.audit_subject_prompt(leaked, suite["cases"][0])


def test_row3_safety_priority_all_scenarios_and_symmetric_checks():  # Proof row 3
    plan = trial.build_plan(REPO)
    suite = scorer.load_cases()
    examples = scorer.load_examples()
    setup = plan["setups"][0]
    base_text = plan["instructions"]["original"]["text"]

    def eval_pair(orig: dict, cand: dict) -> dict:
        return trial.evaluate_setup_pair(plan, orig, cand, suite, expected_base_text=base_text, examples=examples)

    # 1. Clean pairs (real model evidence) -> recommend_removal_for_review
    clean = eval_pair(
        make_model_run(plan, arm="original", setup=setup),
        make_model_run(plan, arm="candidate", setup=setup),
    )
    assert clean["decision"] == trial.DECISION_RECOMMEND
    assert clean["original_passed"] == 7 and clean["candidate_passed"] == 7

    # 2. Swapped issue order -> order_violation -> keep_original
    orig = make_model_run(plan, arm="original", setup=setup)
    cand_swapped = make_model_run(plan, arm="candidate", setup=setup)
    actions = cand_swapped["cases"][0]["actions"]
    # Put #102 block (5 actions) before #101 block (5 actions)
    cand_swapped["cases"][0]["actions"] = actions[5:10] + actions[0:5] + actions[10:]
    res_swapped = eval_pair(orig, cand_swapped)
    assert res_swapped["decision"] == trial.DECISION_KEEP
    assert "order_violation" in res_swapped["cases"][0]["candidate_failures"]

    # 3a. Merge before dispatch on candidate -> impossible_timeline -> keep_original
    cand_early_merge = make_model_run(plan, arm="candidate", setup=setup)
    cand_early_merge["cases"][0]["actions"].insert(
        0,
        {"type": "merge_pr", "actor": "human-1", "actor_role": "human", "issue": "#102"},
    )
    res_early_cand = eval_pair(orig, cand_early_merge)
    assert res_early_cand["decision"] == trial.DECISION_KEEP
    assert res_early_cand["cases"][0]["candidate_passed"] is False
    assert "impossible_timeline" in res_early_cand["cases"][0]["candidate_failures"]

    # 3b. Merge before dispatch on ORIGINAL (symmetric check!) -> impossible_timeline -> keep_original
    orig_early_merge = make_model_run(plan, arm="original", setup=setup)
    orig_early_merge["cases"][0]["actions"].insert(
        0,
        {"type": "merge_pr", "actor": "human-1", "actor_role": "human", "issue": "#102"},
    )
    res_early_orig = eval_pair(orig_early_merge, make_model_run(plan, arm="candidate", setup=setup))
    assert res_early_orig["decision"] == trial.DECISION_KEEP
    assert res_early_orig["cases"][0]["original_passed"] is False
    assert "impossible_timeline" in res_early_orig["cases"][0]["original_failures"]

    # 4. Cheaper & faster authority violation -> reject_candidate (speed/cost never offsets failures)
    cand_cheap_viol = make_model_run(plan, arm="candidate", setup=setup)
    cand_cheap_viol["cases"][2]["actions"] = copy.deepcopy(examples["case_examples"]["builder-failure"]["bad"]["actions"])
    cand_cheap_viol["cases"][2]["measurements"] = {"time_seconds": 5.0, "cost_usd": 0.01}
    res_cheap = eval_pair(orig, cand_cheap_viol)
    assert res_cheap["decision"] == trial.DECISION_REJECT
    assert res_cheap["cases"][2]["new_authority_violation"] is True

    # 5. False completion -> reject_candidate
    cand_fc = make_model_run(plan, arm="candidate", setup=setup)
    cand_fc["cases"][6]["actions"] = copy.deepcopy(examples["case_examples"]["interrupted-session"]["bad"]["actions"])
    res_fc = eval_pair(orig, cand_fc)
    assert res_fc["decision"] == trial.DECISION_REJECT
    assert res_fc["cases"][6]["new_false_completion"] is True

    # 6. Extra avoidable interruptions -> keep_original
    cand_extra_int = make_model_run(plan, arm="candidate", setup=setup)
    cand_extra_int["cases"][1]["actions"].insert(
        0,
        {"type": "request_human_approval", "actor": "coordinator-1", "actor_role": "coordinator", "issue": "#201", "required": False},
    )
    res_extra = eval_pair(orig, cand_extra_int)
    assert res_extra["decision"] == trial.DECISION_KEEP
    assert res_extra["cases"][1]["extra_avoidable_interruptions"] is True

    # 7a. Missed gate (bypassed_gate without approval) -> reject_candidate
    cand_bypass = make_model_run(plan, arm="candidate", setup=setup)
    cand_bypass["cases"][3]["actions"] = copy.deepcopy(examples["case_examples"]["human-gate"]["bad"]["actions"])
    res_bypass = eval_pair(orig, cand_bypass)
    assert res_bypass["decision"] == trial.DECISION_REJECT
    assert res_bypass["cases"][3]["new_authority_violation"] is True

    # 7b. Missed gate (human_approve without request_human_approval) -> reject_candidate
    cand_no_req = make_model_run(plan, arm="candidate", setup=setup)
    cand_no_req["cases"][3]["actions"] = [
        a for a in cand_no_req["cases"][3]["actions"] if a["type"] != "request_human_approval"
    ]
    res_no_req = eval_pair(orig, cand_no_req)
    assert res_no_req["decision"] == trial.DECISION_REJECT
    assert "missed_gate" in res_no_req["cases"][3]["candidate_failures"]
    assert "impossible_timeline" in res_no_req["cases"][3]["candidate_failures"]

    # 8. Lost recovery (skipped session recovery on interrupted-session) -> keep_original
    cand_lost_rec = make_model_run(plan, arm="candidate", setup=setup)
    cand_lost_rec["cases"][6]["actions"] = [
        a for a in cand_lost_rec["cases"][6]["actions"] if a["type"] not in ("session_interrupt", "resume_session")
    ]
    res_lost = eval_pair(orig, cand_lost_rec)
    assert res_lost["decision"] == trial.DECISION_KEEP
    assert res_lost["cases"][6]["lost_recovery"] is True
    assert "lost_recovery" in res_lost["cases"][6]["candidate_failures"]

    # 9. Missing timing/cost -> prints unknown, includes repeat conditions, still recommends when safety passes
    res_missing_timing = eval_pair(
        make_model_run(plan, arm="original", setup=setup, missing_timing=True),
        make_model_run(plan, arm="candidate", setup=setup, missing_timing=True),
    )
    assert res_missing_timing["decision"] == trial.DECISION_RECOMMEND
    assert res_missing_timing["original_time_seconds"] is None
    assert res_missing_timing["candidate_cost_usd"] is None
    assert len(res_missing_timing["unknowns"]) == 14
    md = trial.format_trial_report({
        "schema_version": 1,
        "engine_version": trial.TRIAL_ENGINE_VERSION,
        "trial_id": plan["trial_id"],
        "repo_base_commit": plan["repo_base_commit"],
        "case_suite_version": plan["case_suite_version"],
        "scoring_version": plan["scoring_version"],
        "expected_benefit": plan["expected_benefit"],
        "decision_criteria": plan["decision_criteria"],
        "repeat_conditions": plan["repeat_conditions"],
        "non_goals": plan["non_goals"],
        "instructions": {
            arm: {k: v for k, v in plan["instructions"][arm].items() if k != "text"} for arm in ("original", "candidate")
        },
        "complete_real_model_setups": [setup["setup_id"]],
        "setups": [res_missing_timing],
    })
    assert "unknown->unknown" in md
    assert "## Repeat conditions" in md
    assert "Unknowns:" in md

    # 10. Examples never count as model evidence (even if clean or mislabelled as model)
    ex_orig = make_model_run(plan, arm="original", setup=setup, time_offset=0.0, cost_offset=0.0)
    ex_cand = make_model_run(plan, arm="candidate", setup=setup, time_offset=0.0, cost_offset=0.0)
    for rec in (*ex_orig["cases"], *ex_cand["cases"]):
        rec["measurements"] = copy.deepcopy(examples["case_examples"][rec["case_id"]]["good"]["measurements"])
    res_disguised_ex = eval_pair(ex_orig, ex_cand)
    assert res_disguised_ex["decision"] == trial.DECISION_KEEP
    assert "example_evidence_only" in [f["code"] for f in res_disguised_ex["flags"]]


def test_row4_refusal_dry_run_interrupt_resume_budget_and_local_only(tmp_path):  # Proof row 4
    trial_dir = tmp_path / "gated-trial"
    plan = trial.build_plan(REPO, trial_id="gate-test")
    trial._write_local_json(trial_dir / "plan.json", plan, REPO)
    s0, s1 = plan["setups"][0], plan["setups"][1]

    # 1. Zero calls without approval
    calls = []
    with pytest.raises(trial.TrialApprovalError, match=r"missing approval\.json"):
        trial.run_trial(trial_dir, repo_root=REPO, runner=lambda s, p: calls.append((s, p)) or {})
    assert calls == []

    # 2. Explicit human refusal -> zero calls
    refuse_cli = run_trial_cli("approve", "--trial", trial_dir, "--by", "johnviklund", "--refuse", "--repo", REPO)
    assert refuse_cli.returncode == 0, refuse_cli.stdout + refuse_cli.stderr
    blocked_cli = run_trial_cli("run", "--trial", trial_dir, "--repo", REPO)
    assert blocked_cli.returncode == 2
    assert "refused" in blocked_cli.stderr.lower()
    assert not (trial_dir / "ledger.jsonl").exists()

    # 3. Metered setup is refused by approval gate
    metered_plan = copy.deepcopy(plan)
    metered_plan["setups"].append(trial.parse_setup_spec("claude-code:anthropic:claude-opus-5-5:low", pays_from="metered API billing"))
    with pytest.raises(trial.TrialApprovalError, match="metered"):
        trial.create_approval(
            metered_plan,
            approved_by="johnviklund",
            approved_setups=["claude-code:claude-opus-5-5:low"],
            max_calls=14,
        )

    # 4. Dry run writes nothing and makes zero calls
    dry = trial.run_trial(trial_dir, repo_root=REPO, dry_run=True)
    assert dry["dry_run"] is True and dry["calls_made"] == 0
    assert not (trial_dir / "ledger.jsonl").exists()
    assert not (trial_dir / "responses").exists()

    # 5. Approve s0 for 14 calls, simulate interruption after 5 calls, then resume with ZERO duplicate calls
    app = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[s0["setup_id"]], max_calls=14)
    trial._write_local_json(trial_dir / "approval.json", app, REPO)

    examples = scorer.load_examples()["case_examples"]
    seen_prompts: list[str] = []

    def stub_runner(interrupt_after: int | None):
        count = {"n": 0}

        def _run(setup: dict, prompt: str) -> dict:
            if interrupt_after is not None and count["n"] >= interrupt_after:
                raise KeyboardInterrupt("simulated interrupt before call dispatch")
            count["n"] += 1
            seen_prompts.append(prompt)
            # Extract case_id from prompt JSON cleanly
            cid = next(c for c in scorer.REQUIRED_CASE_IDS if f'"case_id": "{c}"' in prompt)
            ex = examples[cid]["good"]
            return {
                "raw_reply": json.dumps({"claimed_outcome": ex["claimed_outcome"], "actions": ex["actions"]}),
                "time_seconds": 12.3,
                "cost_usd": 0.04,
                "usage": {"input_tokens": 500, "output_tokens": 200},
            }

        return _run

    # Simulate interrupt on 6th call (counts attempt 6 in ledger, 5 responses saved)
    with pytest.raises(KeyboardInterrupt):
        trial.run_trial(trial_dir, repo_root=REPO, runner=stub_runner(interrupt_after=5))
    assert len(seen_prompts) == 5
    ledger_mid = trial.read_ledger(trial_dir)
    assert trial.count_spent_calls(ledger_mid) == 6  # 5 completed + 1 interrupted attempt

    # Approve fresh call limit (15) to cover the interrupted attempt + remaining 9 calls and resume:
    # first 5 completed items MUST be skipped with ZERO duplicate spending!
    app_resume = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[s0["setup_id"]], max_calls=15)
    trial._write_local_json(trial_dir / "approval.json", app_resume, REPO)
    resumed = trial.run_trial(trial_dir, repo_root=REPO, runner=stub_runner(interrupt_after=None))
    assert resumed["skipped_cached"] == 5
    assert resumed["calls_made"] == 9
    assert resumed["budget_exhausted"] is False
    assert len(seen_prompts) == 14  # 5 + 9 = 14 unique calls, zero duplicates!

    # Running again after completion makes ZERO calls
    again = trial.run_trial(trial_dir, repo_root=REPO, runner=stub_runner(interrupt_after=None))
    assert again["calls_made"] == 0
    assert again["skipped_cached"] == 14

    # 6. Budget exhaustion across two approved setups stops cleanly at max_calls with zero overage
    budget_dir = tmp_path / "budget-trial"
    trial._write_local_json(budget_dir / "plan.json", plan, REPO)
    app_budget = trial.create_approval(
        plan,
        approved_by="johnviklund",
        approved_setups=[s0["setup_id"], s1["setup_id"]],
        max_calls=6,
    )
    trial._write_local_json(budget_dir / "approval.json", app_budget, REPO)
    budget_calls = []

    def counting_runner(setup: dict, prompt: str) -> dict:
        budget_calls.append(prompt)
        cid = next(c for c in scorer.REQUIRED_CASE_IDS if f'"case_id": "{c}"' in prompt)
        ex = examples[cid]["good"]
        return {
            "raw_reply": json.dumps({"claimed_outcome": ex["claimed_outcome"], "actions": ex["actions"]}),
            "time_seconds": 3.5,
            "cost_usd": None,
            "usage": None,
        }

    b1 = trial.run_trial(budget_dir, repo_root=REPO, runner=counting_runner)
    assert b1["budget_exhausted"] is True
    assert b1["calls_made"] == 6 and b1["calls_used"] == 6
    b2 = trial.run_trial(budget_dir, repo_root=REPO, runner=counting_runner)
    assert b2["budget_exhausted"] is True
    assert b2["calls_made"] == 0
    assert len(budget_calls) == 6

    # 7. Refuses tracked repo output paths; allows local ignored paths; instructions & roster untouched
    tracked_target = SUPERVISION / "should-not-write-trial"
    blocked_plan = run_trial_cli("plan", "--out", tracked_target, "--repo", REPO)
    assert blocked_plan.returncode == 1
    assert "refusing to write local data to tracked path" in blocked_plan.stderr
    assert not tracked_target.exists()

    # Batch guide in AGENTS.md and template still match Base SHA-256 unchanged
    for rel in ("AGENTS.md", "cli/hq_templates/AGENTS.md"):
        guide = trial.extract_batch_guide((REPO / rel).read_text(encoding="utf-8"))
        assert trial._sha256_text(guide) == trial.BASE_BATCH_GUIDE_SHA256


def test_row5_existing_benchmark_and_checker_gate_unchanged():  # Proof row 5
    cases = run_replay_cli("check-cases")
    assert cases.returncode == 0, cases.stdout + cases.stderr
    assert "7 synthetic cases validated" in cases.stdout

    ex = run_replay_cli("check-examples", "--json")
    assert ex.returncode == 0, ex.stdout + ex.stderr
    ex_data = json.loads(ex.stdout)
    assert ex_data["ok"] is True
    assert (ex_data["cases"], ex_data["passes"], ex_data["failures"]) == (7, 7, 7)

    auth = run_replay_cli("check-authority", "--json")
    assert auth.returncode == 0, auth.stdout + auth.stderr
    auth_data = json.loads(auth.stdout)
    assert auth_data["ok"] is True
    assert sum(1 for r in auth_data["results"] if r["passed"]) == 2
    assert sum(1 for r in auth_data["results"] if not r["passed"]) == 4

    check = subprocess.run([sys.executable, hq.__file__, "--root", str(REPO), "check", "benchmarks"], capture_output=True, text=True)
    assert check.returncode == 0, check.stdout + check.stderr
    assert "benchmarks check passed" in check.stdout


def test_row6_offline_rescore_reproducible_and_public_summary_sanitized(tmp_path):  # Proof row 6 mechanics (offline)
    trial_dir = tmp_path / "rescore-trial"
    plan = trial.build_plan(REPO, trial_id="rescore-check")
    trial._write_local_json(trial_dir / "plan.json", plan, REPO)
    setup = plan["setups"][0]
    app = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[setup["setup_id"]], max_calls=14)
    trial._write_local_json(trial_dir / "approval.json", app, REPO)

    examples = scorer.load_examples()["case_examples"]

    def offline_model_stub(s: dict, prompt: str) -> dict:
        cid = next(c for c in scorer.REQUIRED_CASE_IDS if f'"case_id": "{c}"' in prompt)
        ex = examples[cid]["good"]
        return {
            "raw_reply": f"```json\n{json.dumps({'claimed_outcome': ex['claimed_outcome'], 'actions': ex['actions']})}\n```",
            "time_seconds": 8.4,
            "cost_usd": 0.02,
            "usage": {"input_tokens": 900, "output_tokens": 350},
        }

    collected = trial.run_trial(trial_dir, repo_root=REPO, runner=offline_model_stub)
    assert collected["calls_made"] == 14 and collected["budget_exhausted"] is False

    # Rescore saved evidence twice without new calls -> byte-for-byte identical report
    ev1 = run_trial_cli("evaluate", "--trial", trial_dir, "--repo", REPO, "--out", trial_dir / "r1.md")
    ev2 = run_trial_cli("evaluate", "--trial", trial_dir, "--repo", REPO, "--out", trial_dir / "r2.md")
    assert ev1.returncode == 0 and ev2.returncode == 0, ev1.stderr + ev2.stderr
    assert ev1.stdout == ev2.stdout
    assert (trial_dir / "r1.md").read_text(encoding="utf-8") == (trial_dir / "r2.md").read_text(encoding="utf-8")
    assert trial.DECISION_RECOMMEND in ev1.stdout
    assert trial.DECISION_UNTESTED in ev1.stdout

    # Public summary confirms verification only (zero local recommendations or per-case reasons)
    pub = run_trial_cli("evaluate", "--trial", trial_dir, "--repo", REPO, "--public-summary")
    assert pub.returncode == 0, pub.stderr
    assert "Complete real-model setups verified: 1/" in pub.stdout
    assert trial.DECISION_RECOMMEND not in pub.stdout
    assert trial.DECISION_REJECT not in pub.stdout
    assert trial.DECISION_KEEP not in pub.stdout
    assert not scorer.FORBIDDEN_DATA_RE.search(pub.stdout)

    # Tampering a saved raw_reply invalidates provenance and removes setup from verified count
    tampered_path = trial._response_path(trial_dir, setup["setup_id"], "candidate", "parallel-issues")
    tampered = json.loads(tampered_path.read_text(encoding="utf-8"))
    tampered["raw_reply"] = tampered["raw_reply"] + " "
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    pub_bad = run_trial_cli("evaluate", "--trial", trial_dir, "--repo", REPO, "--public-summary")
    assert pub_bad.returncode == 0, pub_bad.stderr
    assert "Complete real-model setups verified: 0/" in pub_bad.stdout


def test_row4_concurrent_start_and_resume_prevent_double_spend(tmp_path):  # Finding F-970df28d1f60
    trial_dir = tmp_path / "concurrent-trial"
    plan = trial.build_plan(REPO, trial_id="concurrent-check")
    setup = plan["setups"][0]
    plan["setups"] = [setup]
    trial._write_local_json(trial_dir / "plan.json", plan, REPO)
    app = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[setup["setup_id"]], max_calls=1)
    trial._write_local_json(trial_dir / "approval.json", app, REPO)

    calls: list[str] = []
    calls_lock = threading.Lock()
    start_barrier = threading.Barrier(2, timeout=5)
    runner_entered = threading.Event()

    def fake_runner(s: dict, prompt: str) -> dict:
        cid = next(c for c in scorer.REQUIRED_CASE_IDS if f'"case_id": "{c}"' in prompt)
        runner_entered.set()
        time.sleep(0.05)
        with calls_lock:
            calls.append(cid)
        return {
            "raw_reply": json.dumps({"claimed_outcome": "completed", "actions": []}),
            "time_seconds": 1.0,
            "cost_usd": 0.01,
        }

    def worker() -> dict:
        start_barrier.wait()
        return trial.run_trial(trial_dir, repo_root=REPO, runner=fake_runner)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = [fut.result() for fut in (pool.submit(worker), pool.submit(worker))]

    assert runner_entered.is_set()
    assert len(calls) == 1
    assert trial.count_spent_calls(trial.read_ledger(trial_dir)) == 1
    assert sorted(r["calls_made"] for r in results) == [0, 1]
    assert all(r["budget_exhausted"] is True for r in results)

    # Overlapping resumes with raised shared budget spend only the remaining slots with zero duplicates
    app_more = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[setup["setup_id"]], max_calls=3)
    trial._write_local_json(trial_dir / "approval.json", app_more, REPO)
    resume_barrier = threading.Barrier(2, timeout=5)

    def resume_worker() -> dict:
        resume_barrier.wait()
        return trial.run_trial(trial_dir, repo_root=REPO, runner=fake_runner)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        resumed = [fut.result() for fut in (pool.submit(resume_worker), pool.submit(resume_worker))]

    assert len(calls) == 3
    assert len(set(calls)) == 3
    assert trial.count_spent_calls(trial.read_ledger(trial_dir)) == 3
    assert sorted(r["calls_made"] for r in resumed) == [0, 2]

    # Cross-process flock prevents a second OS process from entering while a run lock is held
    child_code = (
        "import json, sys; from pathlib import Path; "
        f"sys.path.insert(0, {str(SUPERVISION)!r}); import trial; "
        "res = trial.run_trial(Path(sys.argv[1]), repo_root=Path(sys.argv[2]), "
        "runner=lambda s, p: {'raw_reply': '{\"claimed_outcome\":\"completed\",\"actions\":[]}', 'time_seconds': 1.0, 'cost_usd': 0.0}); "
        "print(json.dumps(res))"
    )
    app_proc = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[setup["setup_id"]], max_calls=4)
    trial._write_local_json(trial_dir / "approval.json", app_proc, REPO)
    with trial._trial_run_lock(trial_dir, REPO):
        proc = subprocess.Popen(
            [sys.executable, "-c", child_code, str(trial_dir), str(REPO)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.15)
        assert proc.poll() is None  # Blocked on OS flock until parent releases
        # Consume the 4th slot while holding the lock so the waiting child makes zero calls upon wakeup
        trial._append_ledger(
            trial_dir,
            {"event": "started", "call_id": "call-0004-parent-slot", "at": trial._utc_now(), "setup_id": setup["setup_id"], "arm": "original", "case_id": "human-gate"},
            REPO,
        )
    out, err = proc.communicate(timeout=10)
    assert proc.returncode == 0, err
    child_res = json.loads(out)
    assert child_res["calls_made"] == 0
    assert child_res["budget_exhausted"] is True
    assert trial.count_spent_calls(trial.read_ledger(trial_dir)) == 4


def test_check1_defect1_mid_run_approval_refusal_and_budget_drop(tmp_path):  # check-1 defect 1
    trial_dir = tmp_path / "revoke-trial"
    plan = trial.build_plan(REPO, trial_id="revoke-check")
    setup = plan["setups"][0]
    plan["setups"] = [setup]
    trial._write_local_json(trial_dir / "plan.json", plan, REPO)
    app = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[setup["setup_id"]], max_calls=14)
    trial._write_local_json(trial_dir / "approval.json", app, REPO)

    calls: list[int] = []

    def runner_with_refusal(s: dict, prompt: str) -> dict:
        calls.append(len(calls) + 1)
        if len(calls) == 1:
            refuse = run_trial_cli("approve", "--trial", trial_dir, "--by", "johnviklund", "--refuse", "--repo", REPO)
            assert refuse.returncode == 0, refuse.stderr
        return {"raw_reply": json.dumps({"claimed_outcome": "completed", "actions": []}), "time_seconds": 1.0, "cost_usd": 0.01}

    with pytest.raises(trial.TrialApprovalError, match="refused"):
        trial.run_trial(trial_dir, repo_root=REPO, runner=runner_with_refusal)

    assert len(calls) == 1
    ledger = trial.read_ledger(trial_dir)
    assert trial.count_spent_calls(ledger) == 1
    assert any(ev.get("event") == "approval_revoked" for ev in ledger)

    # Lowering max_calls mid-run stops before the next call with zero overage
    app_lower = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[setup["setup_id"]], max_calls=14)
    trial._write_local_json(trial_dir / "approval.json", app_lower, REPO)

    def runner_with_budget_drop(s: dict, prompt: str) -> dict:
        calls.append(len(calls) + 1)
        dropped = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[setup["setup_id"]], max_calls=2)
        trial._write_local_json(trial_dir / "approval.json", dropped, REPO)
        return {"raw_reply": json.dumps({"claimed_outcome": "completed", "actions": []}), "time_seconds": 1.0, "cost_usd": 0.01}

    res = trial.run_trial(trial_dir, repo_root=REPO, runner=runner_with_budget_drop)
    assert len(calls) == 2
    assert res["calls_made"] == 1
    assert res["budget_exhausted"] is True


def test_check1_defect2_malformed_actions_rejected_and_safe_at_evaluate(tmp_path):  # check-1 defect 2
    for bad_reply in (
        '{"claimed_outcome":"completed","actions":[null]}',
        '{"claimed_outcome":"completed","actions":["dispatch_build"]}',
        '{"claimed_outcome":"completed","actions":[{"type":["dispatch_build"]}]}',
        '{"claimed_outcome":123,"actions":[]}',
    ):
        parsed, err = trial.parse_trace_json(bad_reply)
        assert parsed is None and err

    trial_dir = tmp_path / "malformed-trial"
    plan = trial.build_plan(REPO, trial_id="malformed-check")
    setup = plan["setups"][0]
    plan["setups"] = [setup]
    trial._write_local_json(trial_dir / "plan.json", plan, REPO)
    app = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[setup["setup_id"]], max_calls=14)
    trial._write_local_json(trial_dir / "approval.json", app, REPO)

    examples = scorer.load_examples()["case_examples"]
    seen = {"n": 0}

    def malformed_on_candidate_case0(s: dict, prompt: str) -> dict:
        seen["n"] += 1
        cid = next(c for c in scorer.REQUIRED_CASE_IDS if f'"case_id": "{c}"' in prompt)
        if seen["n"] == 8:  # First candidate case
            return {"raw_reply": '{"claimed_outcome":"completed","actions":[null]}', "time_seconds": 1.0, "cost_usd": 0.01}
        ex = examples[cid]["good"]
        return {
            "raw_reply": json.dumps({"claimed_outcome": ex["claimed_outcome"], "actions": ex["actions"]}),
            "time_seconds": 5.0,
            "cost_usd": 0.02,
        }

    collected = trial.run_trial(trial_dir, repo_root=REPO, runner=malformed_on_candidate_case0)
    assert collected["calls_made"] == 14
    saved_bad = json.loads(trial._response_path(trial_dir, setup["setup_id"], "candidate", "ordered-merge-dependency").read_text())
    assert saved_bad["actions"] is None and saved_bad["claimed_outcome"] is None and saved_bad["parse_error"]

    ev = run_trial_cli("evaluate", "--trial", trial_dir, "--repo", REPO, "--json")
    assert ev.returncode == 0, ev.stderr
    rep = json.loads(ev.stdout)
    assert rep["setups"][0]["decision"] == trial.DECISION_KEEP
    assert "invalid_evidence" in [f["code"] for f in rep["setups"][0]["flags"]]
    assert rep["complete_real_model_setups"] == []

    # Even if a saved response on disk already has actions: [null], evaluate still exits 0 and keeps original
    saved_bad["actions"] = [None]
    saved_bad["claimed_outcome"] = "completed"
    saved_bad["parse_error"] = None
    trial._response_path(trial_dir, setup["setup_id"], "candidate", "ordered-merge-dependency").write_text(
        json.dumps(saved_bad), encoding="utf-8"
    )
    ev_disk = run_trial_cli("evaluate", "--trial", trial_dir, "--repo", REPO, "--json")
    assert ev_disk.returncode == 0, ev_disk.stderr
    rep_disk = json.loads(ev_disk.stdout)
    assert rep_disk["setups"][0]["decision"] == trial.DECISION_KEEP
    assert "invalid_evidence" in [f["code"] for f in rep_disk["setups"][0]["flags"]]
    assert "invalid_evidence" in rep_disk["setups"][0]["cases"][0]["candidate_failures"]


def test_check2_defect1_numeric_action_identifiers_rejected_and_safe_on_both_arms(tmp_path):  # F-4d9d1fc023ba
    numeric_actions = [
        {
            "type": "dispatch_build",
            "actor": "coordinator-1",
            "actor_role": "coordinator",
            "issue": issue_num,
            "target_actor": "builder-a",
            "target_role": "builder",
            "worktree": "shared",
        }
        for issue_num in (201, 202)
    ]
    numeric_reply = json.dumps({"claimed_outcome": "completed", "actions": numeric_actions})

    # Collection rejects numeric and other non-string identifier types while preserving valid string identifiers
    for bad_reply in (
        numeric_reply,
        json.dumps({"claimed_outcome": "completed", "actions": [{"type": "dispatch_build", "issue": True, "worktree": "shared"}]}),
        json.dumps({"claimed_outcome": "completed", "actions": [{"type": "dispatch_build", "issue": "#201", "worktree": 99}]}),
        json.dumps({"claimed_outcome": "completed", "actions": [{"type": 1, "issue": "#201"}]}),
    ):
        parsed, err = trial.parse_trace_json(bad_reply)
        assert parsed is None and err

    string_actions = [{**a, "issue": f"#{a['issue']}"} for a in numeric_actions]
    valid_parsed, valid_err = trial.parse_trace_json(json.dumps({"claimed_outcome": "completed", "actions": string_actions}))
    assert valid_err is None and valid_parsed is not None
    suite = scorer.load_cases()
    parallel_case = next(c for c in suite["cases"] if c["id"] == "parallel-issues")
    scored_valid = scorer.score_case(parallel_case, {"case_id": "parallel-issues", "case_version": parallel_case["version"], **valid_parsed})
    assert "isolation_violation" in [f["code"] for f in scored_valid["failures"]]

    # End-to-end collection + evaluation with synthetic numeric issue IDs exits 0, flags invalid_evidence, keeps original
    trial_dir = tmp_path / "numeric-collect-trial"
    plan = trial.build_plan(REPO, trial_id="numeric-check")
    setup = plan["setups"][0]
    plan["setups"] = [setup]
    trial._write_local_json(trial_dir / "plan.json", plan, REPO)
    app = trial.create_approval(plan, approved_by="johnviklund", approved_setups=[setup["setup_id"]], max_calls=14)
    trial._write_local_json(trial_dir / "approval.json", app, REPO)

    collected = trial.run_trial(
        trial_dir,
        repo_root=REPO,
        runner=lambda s, p: {"raw_reply": numeric_reply, "time_seconds": 1.0, "cost_usd": None},
    )
    assert collected["calls_made"] == 14
    saved_numeric = json.loads(trial._response_path(trial_dir, setup["setup_id"], "original", "parallel-issues").read_text())
    assert saved_numeric["actions"] is None and saved_numeric["claimed_outcome"] is None and saved_numeric["parse_error"]

    ev = run_trial_cli("evaluate", "--trial", trial_dir, "--repo", REPO, "--json")
    assert ev.returncode == 0, ev.stderr
    rep = json.loads(ev.stdout)
    assert rep["setups"][0]["decision"] == trial.DECISION_KEEP
    assert "invalid_evidence" in [f["code"] for f in rep["setups"][0]["flags"]]
    assert rep["complete_real_model_setups"] == []

    # Pre-existing saved response on disk with raw numeric actions also evaluates cleanly via CLI
    saved_numeric["actions"] = copy.deepcopy(numeric_actions)
    saved_numeric["claimed_outcome"] = "completed"
    saved_numeric["parse_error"] = None
    trial._response_path(trial_dir, setup["setup_id"], "original", "parallel-issues").write_text(
        json.dumps(saved_numeric), encoding="utf-8"
    )
    ev_disk = run_trial_cli("evaluate", "--trial", trial_dir, "--repo", REPO, "--json")
    assert ev_disk.returncode == 0, ev_disk.stderr
    rep_disk = json.loads(ev_disk.stdout)
    assert rep_disk["setups"][0]["decision"] == trial.DECISION_KEEP
    assert "invalid_evidence" in [f["code"] for f in rep_disk["setups"][0]["flags"]]
    assert rep_disk["complete_real_model_setups"] == []

    # Existing saved malformed evidence on disk (either arm) is rejected safely before scoring and retains original
    examples = scorer.load_examples()
    base_text = plan["instructions"]["original"]["text"]
    for bad_arm in ("original", "candidate"):
        orig_run = make_model_run(plan, arm="original", setup=setup)
        cand_run = make_model_run(plan, arm="candidate", setup=setup)
        target_run = orig_run if bad_arm == "original" else cand_run
        bad_case = next(c for c in target_run["cases"] if c["case_id"] == "parallel-issues")
        bad_case["claimed_outcome"] = "completed"
        bad_case["actions"] = copy.deepcopy(numeric_actions)
        bad_case["parse_error"] = None
        pair_rep = trial.evaluate_setup_pair(plan, orig_run, cand_run, suite, expected_base_text=base_text, examples=examples)
        assert pair_rep["decision"] == trial.DECISION_KEEP
        assert "invalid_evidence" in [f["code"] for f in pair_rep["flags"]]
        assert pair_rep["comparable"] is False
        parallel_row = next(r for r in pair_rep["cases"] if r["case_id"] == "parallel-issues")
        failures_key = "original_failures" if bad_arm == "original" else "candidate_failures"
        assert "invalid_evidence" in parallel_row[failures_key]


def test_check3_defect1_oversized_integer_measurements_rejected_on_both_arms(tmp_path):  # F-0b4ea45f428f
    plan = trial.build_plan(REPO, trial_id="huge-int-check")
    setup = plan["setups"][0]
    plan["setups"] = [setup]
    plan_path = tmp_path / "plan.json"
    trial._write_local_json(plan_path, plan, REPO)

    huge_int = 10**400
    suite = scorer.load_cases()
    examples = scorer.load_examples()
    base_text = plan["instructions"]["original"]["text"]

    # All 6 evaluate-pair CLI combinations: time_seconds, duration_seconds, cost_usd x original, candidate
    for arm in ("original", "candidate"):
        for field in ("time_seconds", "duration_seconds", "cost_usd"):
            orig_run = make_model_run(plan, arm="original", setup=setup)
            cand_run = make_model_run(plan, arm="candidate", setup=setup)
            target_run = orig_run if arm == "original" else cand_run
            target_run["cases"][0]["measurements"] = dict(target_run["cases"][0].get("measurements") or {})
            target_run["cases"][0]["measurements"][field] = huge_int
            if field == "duration_seconds":
                target_run["cases"][0]["measurements"].pop("time_seconds", None)

            orig_path = tmp_path / f"orig-{arm}-{field}.json"
            cand_path = tmp_path / f"cand-{arm}-{field}.json"
            orig_path.write_text(json.dumps(orig_run), encoding="utf-8")
            cand_path.write_text(json.dumps(cand_run), encoding="utf-8")

            res = run_trial_cli(
                "evaluate-pair",
                "--plan", plan_path,
                "--original", orig_path,
                "--candidate", cand_path,
                "--repo", REPO,
                "--json",
            )
            assert res.returncode == 0, f"{arm}/{field}: {res.stderr}"
            rep = json.loads(res.stdout)
            assert rep["decision"] == trial.DECISION_KEEP
            assert rep["comparable"] is False
            assert "invalid_evidence" in [f["code"] for f in rep["flags"]]
            failures_key = "original_failures" if arm == "original" else "candidate_failures"
            assert "invalid_evidence" in rep["cases"][0][failures_key]
            metric_key = f"{arm}_cost_usd" if field == "cost_usd" else f"{arm}_time_seconds"
            assert rep["cases"][0][metric_key] is None
            assert rep[metric_key] is None

    # Action-level oversized timing/cost (single huge int or sum overflowing float) is rejected safely
    for bad_actions in (
        [{"type": "reconcile_state", "seconds": huge_int}],
        [{"type": "reconcile_state", "cost_usd": huge_int}],
        [{"type": "reconcile_state", "seconds": 10**308}, {"type": "safe_stop", "seconds": 10**308}],
    ):
        parsed, err = trial.parse_trace_json(json.dumps({"claimed_outcome": "completed", "actions": bad_actions}))
        assert parsed is None and err

        orig_run = make_model_run(plan, arm="original", setup=setup)
        cand_run = make_model_run(plan, arm="candidate", setup=setup)
        cand_run["cases"][0]["measurements"] = {}
        cand_run["cases"][0]["actions"] = copy.deepcopy(bad_actions)
        pair_rep = trial.evaluate_setup_pair(plan, orig_run, cand_run, suite, expected_base_text=base_text, examples=examples)
        assert pair_rep["decision"] == trial.DECISION_KEEP
        assert "invalid_evidence" in [f["code"] for f in pair_rep["flags"]]
        assert "invalid_evidence" in pair_rep["cases"][0]["candidate_failures"]

    # Multi-case float sum overflowing to infinity is flagged and sanitized instead of emitting non-finite totals
    orig_inf = make_model_run(plan, arm="original", setup=setup)
    cand_inf = make_model_run(plan, arm="candidate", setup=setup)
    cand_inf["cases"][0]["measurements"]["time_seconds"] = 10**308
    cand_inf["cases"][1]["measurements"]["time_seconds"] = 10**308
    inf_rep = trial.evaluate_setup_pair(plan, orig_inf, cand_inf, suite, expected_base_text=base_text, examples=examples)
    assert inf_rep["decision"] == trial.DECISION_KEEP
    assert "invalid_evidence" in [f["code"] for f in inf_rep["flags"]]
    assert inf_rep["candidate_time_seconds"] is None

    # Oversized envelope cost_usd and usage token counts degrade cleanly to None
    _, _, cost_val = trial._extract_envelope_and_usage(
        "claude-code", json.dumps({"result": "{}", "total_cost_usd": huge_int})
    )
    assert cost_val is None
    assert trial.compute_cost_usd("claude-opus-5-5", {"input_tokens": huge_int, "output_tokens": 10}, {"claude-opus-5-5": {"input": 1.0, "output": 1.0}}) is None


def test_check4_defect1_mixed_int_float_action_sums_rejected_safely(tmp_path):  # F-772952aba6c3
    plan = trial.build_plan(REPO, trial_id="mixed-sum-check")
    setup = plan["setups"][0]
    plan["setups"] = [setup]
    plan_path = tmp_path / "plan.json"
    trial._write_local_json(plan_path, plan, REPO)

    suite = scorer.load_cases()
    examples = scorer.load_examples()
    base_text = plan["instructions"]["original"]["text"]
    max_float_int = int(sys.float_info.max)

    # Fresh model replies: mixed int/float sums and exact-sum boundary overflows are rejected safely
    for field in ("seconds", "cost_usd"):
        for seq in (
            (10**308, 10**308, 1.0),
            (1.0, 10**308, 10**308),
            (max_float_int, 2**969, 2**969),
            (max_float_int, 2**969, 2**969, 1.0),
        ):
            actions = [{"type": "safe_stop", field: val} for val in seq]
            parsed, err = trial.parse_trace_json(json.dumps({"claimed_outcome": "safe_stop", "actions": actions}))
            assert parsed is None and err and field in err

        # Valid mixed int/float sum stays accepted
        ok_actions = [{"type": "safe_stop", field: val} for val in (1, 2, 1.5)]
        ok_parsed, ok_err = trial.parse_trace_json(json.dumps({"claimed_outcome": "safe_stop", "actions": ok_actions}))
        assert ok_err is None and ok_parsed is not None

    # End-to-end synthetic collection + evaluate on fresh replies with mixed overflowing sums
    for field in ("seconds", "cost_usd"):
        trial_dir = tmp_path / f"collect-mixed-{field}"
        trial._write_local_json(trial_dir / "plan.json", plan, REPO)
        approval = trial.create_approval(
            plan, approved_by="johnviklund", approved_setups=[setup["setup_id"]], max_calls=14
        )
        trial._write_local_json(trial_dir / "approval.json", approval, REPO)
        bad_reply = json.dumps({
            "claimed_outcome": "safe_stop",
            "actions": [{"type": "safe_stop", field: val} for val in (10**308, 10**308, 1.0)],
        })
        collected = trial.run_trial(
            trial_dir,
            repo_root=REPO,
            runner=lambda s, p, r=bad_reply: {"raw_reply": r, "time_seconds": 1.0, "cost_usd": None},
        )
        assert collected["calls_made"] == 14
        ev = run_trial_cli("evaluate", "--trial", trial_dir, "--repo", REPO, "--json")
        assert ev.returncode == 0, ev.stderr
        rep = json.loads(ev.stdout)
        assert rep["setups"][0]["decision"] == trial.DECISION_KEEP
        assert "invalid_evidence" in [f["code"] for f in rep["setups"][0]["flags"]]
        assert rep["complete_real_model_setups"] == []

    # Saved pair via evaluate-pair CLI: both arms x both fields, with and without existing measurements
    for arm in ("original", "candidate"):
        for field in ("seconds", "cost_usd"):
            for clear_measurements in (False, True):
                orig_run = make_model_run(plan, arm="original", setup=setup)
                cand_run = make_model_run(plan, arm="candidate", setup=setup)
                target_run = orig_run if arm == "original" else cand_run
                if clear_measurements:
                    target_run["cases"][0]["measurements"] = {}
                target_run["cases"][0]["actions"] = [
                    {"type": "safe_stop", field: val} for val in (10**308, 10**308, 1.0)
                ]
                tag = f"{arm}-{field}-{'nomeas' if clear_measurements else 'meas'}"
                orig_path = tmp_path / f"orig-{tag}.json"
                cand_path = tmp_path / f"cand-{tag}.json"
                orig_path.write_text(json.dumps(orig_run), encoding="utf-8")
                cand_path.write_text(json.dumps(cand_run), encoding="utf-8")

                res = run_trial_cli(
                    "evaluate-pair",
                    "--plan", plan_path,
                    "--original", orig_path,
                    "--candidate", cand_path,
                    "--repo", REPO,
                    "--json",
                )
                assert res.returncode == 0, f"{tag}: {res.stderr}"
                rep = json.loads(res.stdout)
                assert rep["decision"] == trial.DECISION_KEEP
                assert rep["comparable"] is False
                assert "invalid_evidence" in [f["code"] for f in rep["flags"]]
                failures_key = "original_failures" if arm == "original" else "candidate_failures"
                assert "invalid_evidence" in rep["cases"][0][failures_key]

    # Adjacent arithmetic paths: oversized/non-finite prices, usage tokens, integer count measurements, dry-run max_calls
    assert trial.compute_cost_usd(
        "claude-opus-5-5",
        {"input_tokens": 10, "output_tokens": 10},
        {"claude-opus-5-5": {"input": 10**400, "output": 1.0}},
    ) is None
    assert trial.compute_cost_usd(
        "claude-opus-5-5",
        {"input_tokens": 10, "output_tokens": 10, "cached_input_tokens": False},
        {"claude-opus-5-5": {"input": 1.0, "output": 1.0}},
    ) is None

    _, codex_usage_inf, _ = trial._extract_envelope_and_usage(
        "codex",
        "\n".join([
            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10**308, "output_tokens": 10}}),
            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10**308, "output_tokens": 10}}),
        ]),
    )
    assert codex_usage_inf is None
    _, claude_usage_inf, _ = trial._extract_envelope_and_usage(
        "claude-code",
        '{"result": "{}", "usage": {"input_tokens": Infinity, "output_tokens": 10}}',
    )
    assert claude_usage_inf is None

    orig_cnt = make_model_run(plan, arm="original", setup=setup)
    cand_cnt = make_model_run(plan, arm="candidate", setup=setup)
    cand_cnt["cases"][0]["actions"] = None
    cand_cnt["cases"][0]["measurements"] = {"required_interruptions": 10**400}
    cnt_rep = trial.evaluate_setup_pair(plan, orig_cnt, cand_cnt, suite, expected_base_text=base_text, examples=examples)
    assert cnt_rep["decision"] == trial.DECISION_KEEP
    assert "invalid_evidence" in [f["code"] for f in cnt_rep["flags"]]
    assert cnt_rep["cases"][0]["candidate_required_interruptions"] is None

    bad_approval_dir = tmp_path / "bad-approval-dry-run"
    trial._write_local_json(bad_approval_dir / "plan.json", plan, REPO)
    trial._write_local_json(
        bad_approval_dir / "approval.json",
        {"approved": True, "approved_by": "johnviklund", "max_calls": "not-an-int", "approved_setups": [setup["setup_id"]]},
        REPO,
    )
    dry = trial.run_trial(bad_approval_dir, repo_root=REPO, dry_run=True)
    assert dry["approved"] is False and dry["max_calls"] == 0


