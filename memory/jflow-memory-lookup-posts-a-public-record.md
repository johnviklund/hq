# Keep private spec research out of GitHub comments
Applies when: A public issue gained a comment during private research.
Root cause: In GitHub mode, JFlow posts a retrieval record containing the query and matched page references.
Fix: For private drafting, call the configured hq brain recall provider directly with JSON on stdin. Keep results and source metadata private. Reserve logged retrieval for approved runs.
Evidence: Dream review https://github.com/johnviklund/hq/pull/361
Occurrences: 1 · Last confirmed: 2026-12-24 · Status: active
