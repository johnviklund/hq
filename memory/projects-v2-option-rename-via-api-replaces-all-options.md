# Rename a GitHub Projects single-select option in the web UI, not with updateProjectV2Field
Applies when: A Status column of a live board needed renaming (Needs John to Escalated) while 22 cards sat in it.
Root cause: The GraphQL mutation updateProjectV2Field(singleSelectOptions: [...]) writes a new option list. It does not edit one option in place, so existing items can lose their value. The API is fine for creating options on a new, empty board.
Fix: Rename an option on a board that holds cards in the GitHub web UI (project settings, field options). That rename kept all 22 cards in place. Afterwards, check with `gh project field-list` and count items per status with `gh project item-list`.
Evidence: dream:sessions/claude-code/00ab41e4-66d6-4be0-bd95-196c20c846df.jsonl, dream:sessions/claude-code/0341313d-147e-4319-84b0-d12f0f4789aa.jsonl
Occurrences: 1 · Last confirmed: 2026-12-02 · Status: active
