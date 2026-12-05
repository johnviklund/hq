# An unattended step that ends its turn while tests run in the background makes no progress
Applies when: hq conduct exited 1 with 'no progress: done ran and jflow next is unchanged' (hq#209) and 'no progress: fix ran and jflow next is unchanged' (hq#198). outbox.jsonl was empty, background tasks were marked stopped on session teardown, and fixed files stayed uncommitted.
Root cause: In an unattended session, nothing wakes the agent when a background command finishes. Ending the turn ends the step and tears down background shell tasks before commit or `jflow.py record` runs.
Fix: In conductor-run steps, run tests in the foreground (or wait for them with a monitor) and finish committing and running `jflow.py record` before ending the turn. If a suite appears hung, run each test file under a time limit. To recover from a stall, rerun conductor to resume at that step.
Evidence: dream:sessions/antigravity/25a5a267-9139-4131-8c2d-4039d9c9e292.jsonl, dream:sessions/antigravity/6c74d03d-0094-4464-9fa1-8804c1007d32.jsonl, dream:sessions/claude-code/fff1030f-da28-4900-9939-27e7306b6166.jsonl
Occurrences: 1 · Last confirmed: 2026-12-05 · Status: active
