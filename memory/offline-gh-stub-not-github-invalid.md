# Never use GH_HOST=github.invalid in tests; put an offline failing gh stub on PATH instead
Applies when: writing or refactoring test fixtures that exercise `hq web` endpoints (`/api/inbox`, `/api/issues`, `cards.details`) or any code path that invokes `gh`.
Root cause: Setting `GH_HOST=github.invalid` still spawns the real `gh` binary, which attempts outbound DNS/TCP to `github.invalid`; Codex's network sandbox actively terminates the whole test run on that blocked network attempt.
Fix: Put an executable offline failing `gh` shell stub on `PATH` (and monkeypatch `hq.gh` / `cards.gh` when running in-process) and unset `GH_HOST` so no test ever invokes real `gh`.
Evidence: #250
Occurrences: 1 · Last confirmed: 2026-12-07 · Status: active
Enforced by: judgement
