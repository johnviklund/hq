# Hold the HQ confirmations lock from the first read through rollback or commit
Applies when: A failed launch restored a confirmation and its earlier grant after another issue had launched successfully against the same checkout.
Root cause: The preliminary lookup ran before locking, allowing a concurrent launch to mistake provisional state for a committed change.
Fix: Acquire the confirmations lock before reading rows and hold it through retirement, process spawn and commit or restoration. Have readers making binding decisions use the same lock. Test by pausing the first launch after its save, starting a second launch and failing the first.
Evidence: dream:github/johnviklund/hq/issues/386#comment-8267632689, dream:sessions/t3-code/thread_delegated-task_command_3Amcp_3Ab89e3f6a-6701-4e5c-be4c-244f6ae87a12_3Adelegate-task_3Abatchb-386-astra-recheck-v1.jsonl, dream:sessions/t3-code/thread_delegated-task_command_3Amcp_3A8627c9d6-1bb6-414f-870c-9c9ed89a2b2c_3Adelegate-task_3Abatchb-386-astra-specialist-v1.jsonl
Occurrences: 1 · Last confirmed: 2027-01-01 · Status: active
