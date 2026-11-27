# Business repo template

Copy this into each new business repo (first-tickets #1 creates it as a GitHub template repo). Then:

1. Copy `.github/` (issue and PR templates, `checks.yml`, `evidence.yml`), `.markdownlint.jsonc` and `labels.yml` from `hq`, and sync the labels.
2. Set the repo variable `REQUIRE_TESTS=true` and the secret `HQ_READ_TOKEN` (lets `evidence.yml` and `needs-human.yml` fetch the hq CLI). `needs-human.yml` is already in this template: only the repo owner's `/approve` or `/reject` comment clears the gate.
3. Fill in `AGENTS.md` and `METRICS.md` from the idea issue.
4. Connect a host with preview deploys per PR.
5. Add `"start:ci"` (serves the built app on `$PORT`) to `package.json`, and add `playwright` as a dev dependency, so `screenshots.yml` works.
