# Run the j-skills JFlow suite in a clean clone
Applies when: Historical next and summary fixtures fail in GitHub mode, linked worktrees report unknown commit SHAs, and conductor runs produce additional test failures.
Root cause: The main checkout sets jflow.mode=github, the history fixture expects .git/objects to be a directory, and JFLOW_GH_LOCAL and JFLOW_CONFIG affect test behavior. Forcing local mode across the entire suite also breaks GitHub-mode tests.
Fix: Run all three suites in a temporary clone of the exact HEAD with JFLOW_GH_LOCAL and JFLOW_CONFIG unset. All 136 JFlow tests passed there. For validation in the main checkout, use a temporary includeIf.gitdir override scoped to that checkout without changing its saved configuration.
Evidence: dream:sessions/codex/01a26f08-f4d2-7363-b118-9c8b3fdaf831.jsonl, dream:sessions/codex/01a26ec2-1880-7150-911b-50cb03d6b390.jsonl
Occurrences: 1 · Last confirmed: 2026-12-15 · Status: active
