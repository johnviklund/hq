# HQ Wake can dispatch failed or escalated issues carrying status:todo
Applies when: Wake selected a failed idea twice. Another issue disappeared from subsequent wakes after a failed launch removed its ready label.
Root cause: READY_LABELS included status:todo alongside ready-for-agent, and the eligibility logic insufficiently excluded failed and escalated work.
Fix: Check the current Wake eligibility rules before enabling unattended dispatch. Require explicit readiness, exclude failed and escalated work, and verify that failed launches remain recoverable or visibly escalated.
Evidence: dream:sessions/codex/01a28000-be50-7723-9bd7-3558b2702b21.jsonl, dream:sessions/codex/01a27fef-1636-7c71-8ec8-b54e5f310b81.jsonl
Occurrences: 1 · Last confirmed: 2026-12-26 · Status: active
