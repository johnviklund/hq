# gh secret set run without a terminal saves an empty secret
Applies when: `gh secret set PROJECT_TOKEN` printed nothing, but `gh secret list` showed a new timestamp. The board workflow would later log that PROJECT_TOKEN is not set.
Root cause: `gh secret set` reads the value from an interactive 'Paste your secret' prompt. A shell started by the agent harness (`! cmd`) has no keyboard input, so gh read an empty value and saved it. GitHub never shows a secret's value back, so nothing showed the secret was empty.
Fix: Have the human run `gh secret set` in their own terminal window and paste the value at the prompt. Don't use `--body <token>`, because the token then lands in shell history. To confirm the secret works, trigger a workflow that uses it and read its log.
Evidence: dream:sessions/claude-code/0341313d-147e-4319-84b0-d12f0f4789aa.jsonl
Occurrences: 1 · Last confirmed: 2026-12-01 · Status: active
