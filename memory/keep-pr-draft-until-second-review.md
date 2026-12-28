# Make pending second reviews visible on GitHub
Applies when: A green PR merged with two blocking security findings while the builder was preparing corrections.
Root cause: Conductor completed its own checks and marked the PR ready. The additional review hold existed only in chat.
Fix: For jflow-plus-review runs, arrange an authorized draft hold until the second review passes on the final published commit. Communicate the reviewed SHA explicitly. If a merge intervenes, prioritize a separate corrective issue ahead of dependent work.
Evidence: dream:sessions/claude-code/c5261bd7-8a06-4955-853f-2141b779003f.jsonl
Occurrences: 1 · Last confirmed: 2026-12-27 · Status: active
