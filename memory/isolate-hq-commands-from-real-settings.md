# Redirect HOME and XDG directories for HQ tests and probes
Applies when: A test run changed the user's actual HQ configuration.
Root cause: A separate repository clone still allows HQ to resolve configuration, state and cache through the user's normal environment.
Fix: Use a disposable clone and redirect HOME, XDG_CONFIG_HOME, XDG_STATE_HOME and XDG_CACHE_HOME to temporary directories. Verify the effective paths inside the test environment and compare the real factories.yml checksum before and after the run.
Evidence: dream:sessions/t3-code/thread_delegated-task_command_3Amcp_3Ab89e3f6a-6701-4e5c-be4c-244f6ae87a12_3Adelegate-task_3Abatchb-386-astra-recheck-v1.jsonl, dream:sessions/t3-code/thread_delegated-task_command_3Amcp_3A8627c9d6-1bb6-414f-870c-9c9ed89a2b2c_3Adelegate-task_3Abatchb-386-astra-specialist-v1.jsonl
Occurrences: 1 · Last confirmed: 2027-01-01 · Status: active
