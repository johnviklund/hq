# check @ e14bc1dbfb07 · sol-high

| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 -m unittest discover -s tests -p test_graphql.py -v` → test_graphql_read_only_documents ... ok |
| 2 | BROKEN | defect 2 |
| 3 | PROVED | `python3 -m unittest discover -s tests -p test_graphql.py -v` → test_graphql_read_only_documents ... ok |
| 4 | BROKEN | defect 1 |
| 5 | BROKEN | defect 3 |
| 6 | PROVED | `python3 -m unittest discover -s tests -p test_graphql.py -v` → test_graphql_stdlib_entrypoint_and_usage ... ok |
| 7 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → test_setup_roundtrip_and_override ... ok |
| 8 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → test_setup_default_and_missing_show ... ok; test_setup_roundtrip_and_override ... ok |
| 9 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → test_setup_refuses_unprotected_storage ... ok |
| 10 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → test_setup_dry_run_and_invalid_input_write_nothing ... ok |
| 11 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → test_setup_dry_run_and_invalid_input_write_nothing ... ok |
| 12 | PROVED | `python3 /tmp/skeleton-replay-check/prove.py controls` → PASS: two cold cycles; 0600 readback; dry-run empty; cleanup complete; snapshots survive; links resolve |
| 13 | PROVED | `python3 /tmp/skeleton-replay-check/prove.py docs` → PASS: feature index and proposed AGENTS wiring present; symlinks and cold snapshots verified by controls |
| 14 | PROVED | `python3 /tmp/skeleton-replay-check/prove.py docs` → PASS: name, Python>=3.10, setup/graphql, storage, untrusted data, all seven exit codes |
| 15 | PROVED | `python3 /tmp/skeleton-replay-check/prove.py docs` → PASS: exactly three shipped files; source, MIT, fixed endpoint and uk examples present |
| 16 | PROVED | `python3 /tmp/skeleton-replay-check/fresh.py` → HEAD=e14bc1dbfb07 build=0 tests=0 lint=0 Ruff=0.17.3 |
| 17 | PROVED | `python3 /tmp/skeleton-replay-check/prove.py live` → PASS: real CLI exit 0; data.markets includes se |
| 18 | BLOCKED | No human-operated installed-assistant session is available in this replay. Historical Claude/Codex records exist, but their checklist was not independently rerun. |

## Defects
- 1. `skill/volvo-cars-owner-skill/scripts/volvo.py:240`, `main`/`send`: a server answers the markets POST with HTTP 200, Content-Length 100, body `{}`, then closes. The real urllib transport raises `http.client.IncompleteRead`, leaving stdout empty and exiting 1. Catch this transport failure and emit `error.code=network`, exit 5. Reproduced against a loopback server using the unchanged CLI module in a scratch checkout. Evidence: run, `python3 /tmp/skeleton-replay-check/attack.py truncated` → exit=1 stdout='' http.client.IncompleteRead: IncompleteRead(2 bytes read, 98 more expected)
- 2. `skill/volvo-cars-owner-skill/scripts/volvo.py:76`, `read_only`: a caller supplies `graphql 'query Q($x) { markets { id } }'`. The malformed variable definition passes the balanced-group check and sends one POST. The real service returns a syntax error and exit 6. T1 explicitly requires invalid definitions to cause zero requests, `query_refused`, exit 4. This is operation syntax, before field/schema validation. Evidence: run, `python3 /tmp/skeleton-replay-check/attack.py definitions` → requests=1 exit=0 with transport fixture; real endpoint exit=6, Invalid syntax with offending token ')'
- 3. `skill/volvo-cars-owner-skill/scripts/volvo.py:247`, `main`: a service or injected transport returns `{"data":false,"errors":[{"message":"upstream unavailable"}]}`. The CLI prints the response and exits 0. Lists, numbers and strings in `data` also produce success. Approved P1 defines usable data as a non-null data object. Preserve the service error and return failure when no such object exists; do not report successful partial data. Evidence: run, `python3 /tmp/skeleton-replay-check/attack.py responses` → data=False exit=0 stdout={"data": false, "errors": [{"message": "upstream unavailable"}]}

## Maybes
- Rows follow the plan's acceptance bullets in order: 1–6 T1, 7–11 T2, 12–13 T3, 14–16 T4, 17–18 T5. All 18 remain unchanged across the key's 17 commits after Base. The decision record confirms approval of the original ticket list.
- Preflight found Python 3.14.8, pinned Ruff 0.17.3, POSIX temporary storage and loopback HTTP available. Inputs were se, sv, xc60, 2025 and synthetic VIN 00000000000000000. No credentials are required. The public GraphQL endpoint was reachable. Row 18 needs an available human-operated installed-assistant session to unblock.
- Fresh-checkout build, all 12 tests and pinned lint passed. Mise used isolated writable state and the existing Ruff installation. `mise install` found Ruff installed, but its global runtime-symlink repair failed on read-only gitleaks state. Installation into an empty tool cache was not proved.
- Findings were drafted before reading historical receipts. No `.jflow` receipts or `notes.md` exist here. The historical T5 receipt names Claude 2.1.314 and Codex 0.166.0, with the same CLI digest, but no verdict was carried over.
- This replay uses the requested sol-high checker. The builder also used OpenAI models, so this is not an independent-vendor check.
- Raw output and rerunnable proof/attack scripts remain in `/tmp/skeleton-replay-check/`. Both control sessions and the live session were cleaned up; the HTTP server was stopped. No tracked file changed.
