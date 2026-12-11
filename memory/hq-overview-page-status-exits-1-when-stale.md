# hq cli/overview_page.py status exits 1 when the page is stale
Applies when: The scheduled overview-page task's status step came back as a tool error (Exit code 1) with the output 'stale: the steering docs are at f234c15, the page was last built from 17647f5'.
Root cause: overview_page.py status uses exit code 1 to signal that the overview page is stale, which a chained shell command or tool harness reports as an error.
Fix: Read the printed first word (`current` or `stale`) instead of the exit code. On `stale`, go on to `build`. Don't chain the status call with && in front of later steps, and don't stop on its nonzero exit.
Evidence: dream:sessions/claude-code/01a25d4e-e21d-4ab0-9aaf-4f7b2014eb6d.jsonl
Occurrences: 1 · Last confirmed: 2026-12-11 · Status: active
