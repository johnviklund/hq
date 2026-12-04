# Rename a GitHub Projects single-select option in the web UI, not through the API
Applies when: Board 3 needed its Needs John Status option renamed to Escalated without moving its 22 cards.
Root cause: The Projects v2 field update API sets the full list of options. Options get new ids, so items that pointed at the old option can lose their value.
Fix: Have the human rename the option in the project's web settings (about a minute; all 22 cards stayed in Escalated), then confirm with gh project field-list and an item count. Use the API only when it is fine to lose the values.
Evidence: dream:sessions/claude-code/00ab41e4-66d6-4be0-bd95-196c20c846df.jsonl
Occurrences: 1 · Last confirmed: 2026-12-04 · Status: active
