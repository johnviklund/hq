# hq web must keep a fd open on conductor-events.jsonl to read final events
Applies when: When the conductor exited between hq web's 0.5 s polls, the final tool_end failure from an external hq conduct run was lost and shown as done.
Root cause: hq web reopened the events path on each poll, and only while conductor.lock was held. Once conductor unlinked the file, the last events could no longer be read.
Fix: Keep one read-only O_CLOEXEC fd open on conductor-events.jsonl for each Timeline, and read everything left in it before applying stop. Don't go back to reopening the file on every poll.
Evidence: dream:github/johnviklund/hq/issues/227#comment-7540142183
Occurrences: 1 · Last confirmed: 2026-12-10 · Status: active
