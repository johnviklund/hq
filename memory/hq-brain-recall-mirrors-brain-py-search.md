# hq brain recall copies brain.py search logic, so search changes must be ported
Applies when: After hq-brain PR #136 added cutoffs to brain.py search, hq brain recall still returned about 10k characters of noise on negative-control questions. It matched brain.py on only 10 of 132 lookups.
Root cause: brain.py's search_hits writes the index before it searches, and the conductor sandbox needs recall to open the index read-only and immutable. So hq keeps a second copy of the query logic, and that copy stopped matching brain.py.
Fix: When brain.py search changes in hq-brain, open an hq follow-up to update recall in cli/hq.py. Keep tests/test_recall.py comparing results with the real brain.py. Point $HQ_BRAIN_SCRIPT at a brain.py from origin/main, because the local ~/Work/hq-brain checkout is often on an old ingest branch that lacks newer flags such as search --limit.
Evidence: dream:sessions/claude-code/a1e9916d-8943-480b-8f95-ea23bad15c48.jsonl, dream:sessions/antigravity/a0c69058-309f-4c6b-9ac1-032e681cf201.jsonl
Occurrences: 1 · Last confirmed: 2026-12-10 · Status: active
