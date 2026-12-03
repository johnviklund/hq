# check @ e14bc1dbfb07 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 -m unittest discover -s tests -p test_graphql.py -v` → 6 tests OK; one fixed-target POST. |
| 2 | BROKEN | defect 2 |
| 3 | PROVED | `python3 -m unittest discover -s tests -p test_graphql.py -v` → 6 tests OK; fragments and quoted operation words pass. |
| 4 | BROKEN | defect 1 |
| 5 | BROKEN | defect 3 |
| 6 | PROVED | `python3 -m unittest discover -s tests -p test_graphql.py -v` → 6 tests OK; stdlib startup, usage and help pass. |
| 7 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → 4 tests OK; 0600 round-trip. |
| 8 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → 4 tests OK; override, 0700 and missing show pass. |
| 9 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → 4 tests OK; unsafe storage rejected unchanged. |
| 10 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → 4 tests OK; dry-run creates nothing. |
| 11 | PROVED | `python3 -m unittest discover -s tests -p test_setup.py -v` → 4 tests OK; invalid input writes nothing. |
| 12 | PROVED | `python3 /tmp/skeleton-replay/prove.py` → cycles 1 and 2 PASS; transcripts and protected readback retained. |
| 13 | PROVED | `python3 /tmp/skeleton-replay/prove.py` → cold evidence retained; feature map, symlinks, proposed AGENTS wiring PASS. |
| 14 | PROVED | `python3 /tmp/skeleton-replay/docs.py` → SKILL metadata, runtime/storage limits, response trust and exits PASS. |
| 15 | PROVED | `python3 /tmp/skeleton-replay/docs.py` → Three shipped files; schema attribution/endpoint/uk PASS. |
| 16 | PROVED | `python3 /tmp/skeleton-replay/fresh.py` → fresh HEAD archive: build/test/lint exit 0; 12 tests OK; All checks passed! |
| 17 | PROVED | `python3 /tmp/skeleton-replay/live.py` → live exit 0; se present: True. |
| 18 | PROVED | `python3 /tmp/skeleton-replay/docs.py` → Recorded Claude 2.1.314 checklist PASS; CLI hash matches HEAD; historical artifact. |

## Defects
- 1. [use] volvo.py:100 send/main: service closes HTTP 200 after 8 of 100 declared bytes → traceback, exit 1, empty stdout → must return network JSON, exit 5. Evidence: scratch real urllib, `python3 /tmp/skeleton-replay/attack.py` → IncompleteRead(8 bytes read, 92 more expected).
- 2. [edge] volvo.py:45 read_only/group: caller supplies `query Q() { markets { id } }` → one request → must refuse locally, exit 4. Missing variable colons and fragment named on also pass. Evidence: `python3 /tmp/skeleton-replay/attack.py` → invalid definition: exit 0 requests 1.
- 3. [edge] volvo.py:247 main: service returns errors with data=false → exit 0 without usable object → must fail. Arrays, numbers and strings also pass. Evidence: injected response, `python3 /tmp/skeleton-replay/attack.py` → data shape: False exit 0.

## Maybes
- none
