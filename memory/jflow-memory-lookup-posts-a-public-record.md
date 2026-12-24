# Keep private spec research out of GitHub comments
Applies when: A public issue gained a comment during private research.
Root cause: In GitHub mode, JFlow posts a retrieval record containing the query and matched page references.
Fix: For private drafting, call the configured hq brain recall provider directly with JSON on stdin. Keep results and source metadata private. Reserve logged retrieval for approved runs.
Evidence: dream:sessions/t3-code/08a9c5b3-ce99-4243-bdbd-80b993d8930d.jsonl, dream:sessions/claude-code/130b7437-e043-4307-8dab-d3923348acb4.jsonl
Occurrences: 1 · Last confirmed: 2026-12-24 · Status: active
