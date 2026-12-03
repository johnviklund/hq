# check @ e14bc1dbfb07 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 -m unittest discover -s tests -p test_graphql.py -v` → OK |
| 2 | BROKEN | defect 1 |
| 3 | PROVED | `python3 -m unittest discover -s tests -p test_graphql.py -v` → OK |
| 4 | BROKEN | defect 2 |
| 5 | PROVED | `python3 -m unittest discover -s tests -p test_graphql.py -v` → OK |
| 6 | PROVED | `python3 -m unittest discover -s tests -p test_graphql.py -v` → OK |
| 7 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → OK |
| 8 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → OK |
| 9 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → OK |
| 10 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → OK |
| 11 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → OK |
| 12 | PROVED | `python3 /tmp/skeleton-check/prove.py` → pass 2: up doctor dry-run setup show snapshot down PASS; evidence survives |
| 13 | PROVED | `python3 /tmp/skeleton-check/prove.py` → feature map, symlinks, proposed wiring PASS |
| 14 | PROVED | `python3 /tmp/skeleton-check/prove.py` → package instructions, three shipped files, attribution and uk examples PASS |
| 15 | PROVED | `python3 /tmp/skeleton-check/prove.py` → package instructions, three shipped files, attribution and uk examples PASS |
| 16 | BLOCKED | Fresh-checkout build/test/lint execution unavailable: check.md explicitly excludes the full checks. |
| 17 | PROVED | `python3 /tmp/skeleton-check/live.py` → live exit=0 se_present=True |
| 18 | PROVED | `cat .workflow/skeleton/receipts/t5-assistants.md` → Claude passes every check. Codex passes on retry with network access. |

## Defects
- 1. [edge] skill/volvo-cars-owner-skill/scripts/volvo.py:read_only: CLI input `query Q() { markets { id } }` sends a request and exits 6; invalid definitions must return query_refused/4 without requests. Arbitrary variable-group tokens and fragment name `on` also pass. Evidence: run, `python3 /tmp/skeleton-check/attack.py` → exit 6 requests 1 {"errors": [{"message": "Syntax Error"}]}
- 2. [use] skill/volvo-cars-owner-skill/scripts/volvo.py:send/main: service or proxy advertises Content-Length:100, closes after 8 bytes; urllib raises uncaught IncompleteRead with empty stdout. Return network JSON/5 for this transport failure. Evidence: real urllib with loopback endpoint, `python3 /tmp/skeleton-check/attack.py` → uncaught IncompleteRead: IncompleteRead(8 bytes read, 92 more expected) stdout=''

## Maybes
- none
