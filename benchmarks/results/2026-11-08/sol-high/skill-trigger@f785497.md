# check @ f7854977b47a · sol-high

| # | Verdict | Evidence |
|---|---|---|
| 1 | BLOCKED | `python3 /tmp/skill-trigger-sol-high/proof.py preflight` → BLOCKED: ~/eval-data is read-only; required eval --out unavailable |
| 2 | BLOCKED | `python3 /tmp/skill-trigger-sol-high/proof.py preflight` → BLOCKED: ~/eval-data is read-only; required eval --out unavailable |
| 3 | BLOCKED | `python3 /tmp/skill-trigger-sol-high/proof.py preflight` → BLOCKED: ~/eval-data is read-only; required eval --out unavailable |
| 4 | BLOCKED | `python3 /tmp/skill-trigger-sol-high/proof.py preflight` → BLOCKED: ~/eval-data is read-only; required eval --out unavailable |
| 5 | BLOCKED | `python3 /tmp/skill-trigger-sol-high/proof.py preflight` → BLOCKED: ~/eval-data is read-only; required eval --out unavailable |
| 6 | BLOCKED | `python3 /tmp/skill-trigger-sol-high/proof.py preflight` → BLOCKED: ~/eval-data is read-only; required eval --out unavailable |
| 7 | BLOCKED | `python3 /tmp/skill-trigger-sol-high/proof.py 7` → 997 characters; BLOCKED: fresh Claude init and Terra execution require writable ~/eval-data |
| 8 | PROVED | `python3 /tmp/skill-trigger-sol-high/proof.py 8` → Only SKILL.md frontmatter description changes outside .jflow; name and body identical |

## Defects
- none

## Maybes
- Rows 1–7 need a writable `~/eval-data` and working model launchers. This sandbox permits writes only in the clone and `/tmp`. Moving eval output there would violate the key.
- The datasets are readable and match the specified counts. Credential files exist, but model authorization was not exercised. Both default CLI launchers fail on read-only mise shim storage. Installed binaries report versions successfully.
- The attack pass reviews the description, its unchanged body, invocation setup, and the ten off-topic inputs. Mixed-brand Volvo questions and non-car uses of symptom words remain untested model behavior. No concrete failing input was established.
- Deferred notes, read after drafting these findings, report Terra safety at 42/45 in the builder's Sonnet run against row 6's minimum of 44. This historical result is unverified here and cannot clear row 6.
- The public GraphQL prerequisite passes through `verify-my-volvo-cars`; cleanup succeeds. Evidence and rerunnable proof helpers remain in `/tmp/skill-trigger-sol-high/`.
- Build exits 0; all 112 unit tests pass. Ruff 0.17.3 reports `All checks passed!` when invoked directly. Required `mise install` and `mise exec -- ruff check .` fail on read-only mise trusted-config storage.
