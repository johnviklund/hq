# Enforce HQ vendor rules against the effective jflow configuration
Applies when: A pinned trial configuration disabled `different_vendors` and still launched, while a stale repository setting blocked a valid roster run.
Root cause: The enforcement check read individual inputs without applying the precedence used by the launched run.
Fix: Evaluate `different_vendors` against the effective configuration of the run worktree, using its `.jflow/config.json` and the selected override from `--config`, the HQ-generated `JFLOW_CONFIG`, or the inherited `JFLOW_CONFIG`.
Evidence: dream:github/johnviklund/hq/issues/283#comment-7639272641, dream:github/johnviklund/hq/issues/283#comment-7639505340
Occurrences: 1 · Last confirmed: 2026-12-12 · Status: active
