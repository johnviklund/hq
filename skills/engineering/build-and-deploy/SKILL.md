---
name: build-and-deploy
description: Building backend, data, payments and infrastructure for hq businesses, with tests and CI-only deploys, to the standard in rubrics/mvp.md. Use for any engineering or cloud task in a business repo, and when reviewing one.
---

# Build and deploy

Target: pass [rubrics/mvp.md](../../../rubrics/mvp.md) on round 1, with Security = 5.

## Defaults (change them in AGENTS.md per business, with a reason)
- Prefer boring, managed services with free tiers. Every new paid service needs `needs-human`.
- One repo, one deploy command, run by CI. No manual production steps.
- Preview deploy per PR. Production deploys only from `main`.
- Set the repo variable `REQUIRE_TESTS=true` in every business repo.

## Building
- Write the test for each Done-when item first, where possible.
- Validate all input at the boundary. Least-privilege keys. Secrets only in CI and the host's secret store.
- Payments: test mode until John approves going live. Handle webhooks idempotently.
- Analytics: track the events named in `METRICS.md` (signup, activation, payment) from the first MVP PR.

## Deploys
- Deploy evidence: the CI deploy log link, the live URL and a health-check response.
- Every deploy must be reversible: document the rollback command in `AGENTS.md`.

## Reviewing engineering work
Run the tests yourself. Read the diff for secrets, unvalidated input, missing error handling and unnecessary complexity. Check that the deploy is still one command.

<!-- TODO: add the chosen stack, hosting provider, and lessons from failed reviews. -->
