# MVP rubric (1–5 per criterion)

| Criterion | 1 | 3 | 5 |
|---|---|---|---|
| Core job works | Broken | Happy path works | Happy path plus main edge cases |
| Done-when met | <50% | Most of it | All of it, verifiably |
| Tests | None | Smoke tests | Core logic covered, CI green |
| Simplicity | Over-built | Some excess | Minimal and clear |
| Security and secrets | Secrets in code / open endpoints | Basic hygiene | Secrets in env, input validated, least privilege |
| Operability by agents | Manual deploy steps | Documented steps | One command or CI deploy, README runbook |

**Pass:** every criterion ≥ 3 and Security = 5. Otherwise list fixes (max 2 rounds).
