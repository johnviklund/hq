# Clear inherited GitHub Actions destination variables in HQ test fixtures
Applies when: Synthetic decision, score and web fixtures passed locally but failed under GitHub Actions with destination refusals and unexpected HTTP 400 responses.
Root cause: The shared fixtures left CI variables inherited. GITHUB_ACTIONS disabled local-only behavior, and GITHUB_REPOSITORY conflicted with synthetic repository origins.
Fix: Clear both variables in the session and function autouse fixtures in tests/conftest.py. Set synthetic CI variables explicitly in CI-mode tests, preserve production privacy checks and run the full suite under simulated CI on Python 3.9 and the default Python.
Evidence: dream:github/johnviklund/hq/issues/326#comment-7877349888, dream:sessions/codex/01a28da8-ffa8-77f0-b10c-9bca5dc61e1f.jsonl, dream:sessions/t3-code/thread_delegated-task_command_3Amcp_3A7dfc17ae-752b-429e-9adc-0162905d8819_3Adelegate-task_3A07befd10-a0c5-438d-af2f-d97c88ad2cd4.jsonl, dream:sessions/codex/01a29058-601c-7fb3-9eb9-0e40130da4e9.jsonl
Occurrences: 1 · Last confirmed: 2026-12-20 · Status: active
