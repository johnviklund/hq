# In hq, run Python through `uv run --no-project --with ...`
Applies when: Untracked `.venv/` and `uv.lock` remain in the repo because `rm -rf .venv uv.lock` is denied as irreversible local destruction, and `uv run pytest` fails with 'Failed to spawn: pytest'.
Root cause: Project-mode `uv run` creates a project virtual environment and lockfile in the repo root without dev test dependencies, whereas hq commands expect ephemeral `--no-project --with ...` runs.
Fix: Use `uv run -q --no-project --with pyyaml python cli/hq.py ...` and `uv run -q --no-project --with markdown==3.7 --with pytest --with pyyaml python -m pytest -q` instead of bare `uv run hq` or `uv run pytest`.
Evidence: dream:sessions/claude-code/0f583b5c-9c26-4891-93c6-0b3d314d6cdc.jsonl, dream:sessions/claude-code/00ab41e4-66d6-4be0-bd95-196c20c846df.jsonl
Occurrences: 1 · Last confirmed: 2026-12-03 · Status: active
