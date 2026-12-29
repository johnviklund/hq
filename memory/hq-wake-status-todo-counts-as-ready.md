# Keep backlog labels separate from authorization to start a run
Applies when: Wake selected a failed idea twice. Another issue disappeared from subsequent wakes after a failed launch removed its ready label.
Root cause: READY_LABELS included status:todo alongside ready-for-agent, and the eligibility logic insufficiently excluded failed and escalated work.
Fix: Keep the explicit ready-for-agent requirement in cli/wake.py. In tests, verify that status:todo alone, failed ideas and escalated work stay out of automatic dispatch. Verify that a failed launch is recoverable or visibly escalated.
Evidence: Dream review https://github.com/johnviklund/hq/pull/363
Occurrences: 1 · Last confirmed: 2026-12-26 · Status: active
