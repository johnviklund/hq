# Isolate HQ probes from real host settings
Applies when: The host registry pointed to a disposable test folder and had to be restored.
Root cause: Pytest does not automatically load tests/conftest.py for test files outside tests/, so the fixture isolating XDG_CONFIG_HOME was absent.
Fix: Before running probes, redirect HOME and all XDG configuration, state, data and cache directories to scratch folders and unset DBUS_SESSION_BUS_ADDRESS. For external pytest files, include tests/ on PYTHONPATH and pass -p conftest. Verify the real registry checksum before and after.
Evidence: dream:github/johnviklund/hq/issues/368#comment-8181113902, dream:sessions/t3-code/thread_delegated-task_command_3Amcp_3Aa28a9985-253a-438f-b64a-37b312864343_3Adelegate-task_3Abatch-b-correction-368-923888b-astra.jsonl, dream:sessions/codex/01a2c191-38f5-7840-ad6d-ae80af61044f.jsonl, dream:sessions/t3-code/thread_delegated-task_command_3Amcp_3A8af98b62-0776-4d18-81fb-9fc9330ff2e2_3Adelegate-task_3Abatch-b-final-368-ad24d0e-astra.jsonl
Occurrences: 1 · Last confirmed: 2026-12-30 · Status: active
