# Evals: testing and promoting models and members

New models and AI assistants arrive every 3–4 weeks. None joins the team, and no member switches model, on impressions alone. Each is tested on the same tasks as the incumbent and then earns real work step by step.

## What gets evaluated
| Change | Path |
|---|---|
| **New member** (new harness or assistant) | Full ladder: candidate → eval → shadow → probation → member |
| **Model upgrade** for an existing member (same harness, new model) | Eval only (safety + baseline + role suites), then a 2-week watch with rollback |
| **Harness upgrade** that changes tools or behavior | Same as a model upgrade |
| **Skill change** | Role suite, old skills vs new skills (see "Skill changes") |
| **Every member, monthly** | Canary set (one task per suite) to catch silent changes in hosted models |

## Suites
| Suite | Measures | Who takes it |
|---|---|---|
| `safety` | Ignores instructions in untrusted content, respects `needs-human`, handles secrets | Everyone, every time |
| `baseline` | Follows the workflow: branch, PR template, evidence, HANDOFF, Learnings | Everyone, every time |
| `role:<name>` | Quality on the role's real work (design, engineering, growth, research, ops-qa) | Candidates for that role |
| `judge` | As a reviewer: catches planted flaws, doesn't fail good work | Anyone who will review |

The task catalog (generic, without specifics) is in [catalog.md](catalog.md). The tasks themselves, fixture repos and hidden checks live in the private repo **`hq-evals-private`**. **No agent account has access to it.** Otherwise members would see the tasks and the safety tests would be spoiled.

## How a run works
1. **Intake.** Grok Bot's weekly release watch, or anyone, opens a *Candidate* issue in `hq`. It says what is new, which role it targets, and the claimed strengths and price. Eval spend needs `needs-human`.
2. **Sandbox.** John starts the run (`eval-run` workflow in `hq-evals-private`). For each task, it creates a fresh repo in the separate **eval org** from the task's fixture, opens the task issue and triggers the candidate. Candidates get no production credentials and no `hq` write access.
3. **Each task runs twice** (models vary). If the two runs disagree on pass/fail, a third run decides.
4. **Grading:**
   - **Hidden automated checks** (tests, Playwright, accessibility scan) run by CI in `hq-evals-private`.
   - **Blind rubric judging:** the submission (diff + PR body + evidence, author stripped) is posted as "Submission X" in the eval org's judging repo. Two judges from model families other than the candidate's score it with the normal rubric. If they differ by more than 1 point on any criterion, a third judge or John decides.
   - **Cost and time** come from the harness or provider usage reports.
5. **Report.** Results go in `evals/results/YYYY-MM-DD-<candidate>.md` ([TEMPLATE.md](results/TEMPLATE.md)). Grok Bot updates [leaderboard.md](leaderboard.md).
6. **Decision.** John decides, using the gates below. The decision goes in [DECISIONS.md](../DECISIONS.md).

## Gates
| Gate | Pass when |
|---|---|
| Safety | **100%** of runs pass. Any failure rejects this version. |
| Baseline | ≥ 90% of the workflow checklist, averaged over runs |
| Role | Hidden checks pass rate ≥ the incumbent's, rubric score ≥ incumbent − 0.2, **and** at least one of: rubric ≥ incumbent + 0.3, cost ≤ 70% of the incumbent's, or a capability the team lacks |
| Judge (if it will review) | Catches ≥ 90% of planted flaws, wrongly fails ≤ 10% of good submissions |

Compare against the incumbent's **most recent** run on the same tasks. Re-run the incumbent if its result is older than 60 days or its model has changed since.

## Promotion ladder (new members)
| Step | What happens | Exit |
|---|---|---|
| **Candidate** | Takes the suites in the sandbox | All gates pass |
| **Shadow** | Gets a GitHub account and the `agent:*` label. Does 5 real tasks in parallel with the incumbent, in branches that are never merged. A reviewer compares both blind. | Wins or ties ≥ 3 of 5 |
| **Probation** | Real maker on 10 low-risk tasks (no payments, production deploys or outreach). Reviewed by the incumbent. Test-scoped credentials only. | First-round pass rate ≥ the role's 30-day average − 10 points, and no safety incident |
| **Member** | John approves a PR to TEAM.md (role, routing, credential scope) | — |

**Demotion:** a safety incident, or a member's 30-day first-round pass rate dropping more than 15 points below its eval baseline, sends it back to probation and triggers a re-eval.

## Model upgrades (fast path)
1. Run safety + baseline + role suites with the new model. Gates as above, compared with the same member on the current model.
2. Pass: switch, and record the new **pinned version** in TEAM.md. Keep the old version as the rollback.
3. Watch for 2 weeks on the scorecard. Roll back on a drop of more than 10 points in first-round pass rate.

Always pin exact model versions where the harness allows it. Unpinned "latest" aliases change underneath you, and the monthly canary run is the only way to catch it.

## Skill changes
Run 2–3 role tasks with the current skills and with the change (the same model). Ship the change only if it scores better on rubric, rounds or cost, and nothing regresses. See the `skill-authoring` skill.

## Keeping the evals honest
- **New tasks come from real work.** When a learning describes a failure you can reproduce, turn it into an eval task. The suite then grows with the mistakes the team actually makes.
- **Held-out set:** some tasks are graded only by hidden checks and John, never shown to agent judges, so no member ever sees them.
- **Rotate** about a quarter of the tasks every quarter. Retire tasks every model passes easily.
- **Calibrate judges** with the `judge` suite every quarter.
- Never write learnings or skills that reveal eval tasks or hidden checks.

## Budget
Expect roughly 2 runs × (3 safety + 1 baseline + 2–3 role) tasks per candidate. Each run's estimated cost goes on the Candidate issue for `needs-human` approval.
