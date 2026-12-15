# HQ maps todo to Backlog and status:todo to Ready
Applies when: A backlog-only issue can enter Ready through the similarly named status:todo label. Newly created issues can also temporarily lack a board entry or status.
Root cause: HQ maps the labels to different board columns, and board synchronization is asynchronous.
Fix: Create backlog-only issues with --label todo and omit next and status labels. Recheck projectItems after synchronization to confirm each issue appears in Backlog.
Evidence: dream:sessions/codex/01a26bc3-95a3-77d1-a3eb-3e463742dddd.jsonl, dream:sessions/codex/01a26f06-09e4-7b21-9916-5f407fb5dbf3.jsonl
Occurrences: 1 · Last confirmed: 2026-12-15 · Status: active
