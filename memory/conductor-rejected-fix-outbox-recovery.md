# Recover a rejected Conductor fix queue without replaying it
Applies when: The fix committed locally and exited successfully, but Conductor stopped with queue-rejected and sent no GitHub writes. JFlow then reported unsynced writes.
Root cause: The fix step cannot queue a PR push. The rejected push and accompanying records remain in outbox.jsonl, blocking the next-step lookup.
Fix: Leave pushing to done. For this specific rejection, have the owner approve recovery, verify that no run holds the locks, confirm a clean worktree and a local HEAD descending from the PR head, and inspect every queued operation. Move the complete outbox without overwriting into the common Git directory under jflow/<issue>/ with directory mode 0700 and file mode 0600. Verify its checksum and entry count without replaying or syncing it. Check the next step before resuming the same worktree. If the run still requires an owner decision, keep it stopped. Archiving grants no approval.
Evidence: Dream review https://github.com/johnviklund/hq/pull/362
Occurrences: 1 · Last confirmed: 2026-12-25 · Status: active
