# Skip optional GitHub Actions jobs before checkout
Applies when: A template repository without `HQ_BOARD` could fail while fetching the engine, before reaching the shell guard that would skip board sync.
Root cause: The guard ran in a later step. The earlier checkout could require access to a separate private repository.
Fix: Set `if: vars.HQ_BOARD != ''` on the sync job and keep the shell guard for direct script runs. Let repositories configure the engine checkout through `HQ_ENGINE_REPO` and document the read credential required for a private engine.
Evidence: dream:jflow/hq/kanban-queue
Occurrences: 1 · Last confirmed: 2026-11-30 · Status: active
