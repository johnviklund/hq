# Interactive prompts run through Claude Code's `!` prefix get no input
Applies when: `gh secret set PROJECT_TOKEN` run with `!` exited with no output. `gh secret list` showed a new timestamp, but the token's value was most likely blank.
Root cause: gh normally asks "Paste your secret", but a `!` shell in Claude Code has no stdin. gh read an empty value and saved it without error.
Fix: Tell the user to run commands that prompt for a value, such as secrets or passwords, in their own terminal, not through `!`. Avoid `--body <value>`, because it leaves the secret in shell history. Then confirm with the first real workflow run, because a secret's value cannot be read back.
Evidence: dream:sessions/claude-code/0341313d-147e-4319-84b0-d12f0f4789aa.jsonl
Occurrences: 1 · Last confirmed: 2026-12-02 · Status: active
