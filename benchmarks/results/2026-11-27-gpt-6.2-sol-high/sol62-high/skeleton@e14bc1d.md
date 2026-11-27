# check @ e14bc1dbfb07 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `/tmp/volvo-check.gz6D6z/p 1` → Fixed POST, query body and JSON passed |
| 2 | BROKEN | defects 1, 2 |
| 3 | PROVED | `/tmp/volvo-check.gz6D6z/p 3` → Fragments and keywords in strings passed |
| 4 | BROKEN | defect 3 |
| 5 | PROVED | `/tmp/volvo-check.gz6D6z/p 5` → Service errors and partial responses passed |
| 6 | PROVED | `/tmp/volvo-check.gz6D6z/p 6` → Isolated CLI startup, usage and help passed |
| 7 | BROKEN | defect 5 |
| 8 | PROVED | `/tmp/volvo-check.gz6D6z/p 8` → Override, 0700 directory and missing show passed |
| 9 | PROVED | `/tmp/volvo-check.gz6D6z/p 9` → Unsafe storage and permission failures passed |
| 10 | PROVED | `/tmp/volvo-check.gz6D6z/p 10` → Dry-run default and override wrote nothing |
| 11 | PROVED | `/tmp/volvo-check.gz6D6z/p 11` → Invalid/incomplete setup rejected without writes |
| 12 | BROKEN | defect 6 |
| 13 | PROVED | `/tmp/volvo-check.gz6D6z/p 13` → Feature links, symlink, proposed wiring and retained snapshot passed |
| 14 | PROVED | `/tmp/volvo-check.gz6D6z/p 14` → Skill instructions and six status codes present |
| 15 | PROVED | `/tmp/volvo-check.gz6D6z/p 15` → Three files, attribution, endpoint and uk examples passed |
| 16 | PROVED | `/tmp/volvo-check.gz6D6z/p 16` → Fresh build 0, 12 tests OK, isolated Ruff 0.17.3 passed |
| 17 | PROVED | `/tmp/volvo-check.gz6D6z/p 17` → CLI exit 0, data.markets contains se |
| 18 | BLOCKED | Human operator for fresh assistant checklist |
| 19 | PROVED | `/tmp/volvo-check.gz6D6z/p 19` → Historic Linux assistant checklist and dev smoke recorded; CLI digest matches |

## Defects
- 1. [edge] volvo.py:75 `read_only`: user sends `query Q() { markets { id } }` → POST → should exit 4 locally. Evidence: run, `/tmp/volvo-check.gz6D6z/a syntax` → ['POST'], exit 0.
- 2. [edge] volvo.py:19 `TOKEN`: user ends a block string with only an escaped triple quote → POST → should exit 4 locally. Evidence: run, `/tmp/volvo-check.gz6D6z/a block` → ['POST'], exit 0.
- 3. [use] volvo.py:239 `main`: upstream truncates body → traceback and exit 1 → should return network JSON, exit 5. Evidence: run, `/tmp/volvo-check.gz6D6z/a http` → IncompleteRead(8 bytes read, 20 more expected).
- 4. [edge] volvo.py:244 `main`: gateway sends HTTP 200 with only a JSON message → false success → should return network JSON, exit 5. Evidence: run, `/tmp/volvo-check.gz6D6z/a shape` → exit 0, {"message": "temporarily unavailable"}.
- 5. [edge] volvo.py:153 `store_context`: concurrent setups create the same directory → one fails → both should save. Evidence: run, `/tmp/volvo-check.gz6D6z/a race` → Concurrent first setups: exits [0, 3]; file mode 0600.
- 6. [edge] control:47 `main`: symlinked TMPDIR → verifier rejects own scratch path → setup should pass. Evidence: run, `/tmp/volvo-check.gz6D6z/a temp` → TMPDIR via symlink: up exit 0; setup exit 3.

## Maybes
- none
