# Check live GitHub labels on issues when renaming a label that automation watches
Applies when: Every Proof row passed and no file said `needs-john`. Yet no open issue carried `needs-human`: 23 gated issues now had a label called `Escalated`, which the gate workflow does not watch.
Root cause: Someone renamed the live `needs-john` label to `Escalated`, the board column name, instead of moving its issues onto the new `needs-human` label. The spec's proof rows only searched repo files, so the live GitHub state went unchecked.
Fix: When a change renames a label that a workflow triggers on, compare the live label with the code. Run `gh label list` and count open issues under the old and new names (`gh issue list --label X`). Move issues with `gh issue edit --add-label new --remove-label old`, then delete the stray label. Put the migration commands in the PR as a human step that runs right after merge.
Evidence: dream:sessions/claude-code/00ab41e4-66d6-4be0-bd95-196c20c846df.jsonl
Occurrences: 1 · Last confirmed: 2026-12-01 · Status: active
