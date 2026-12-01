# In hq, run the CLI with uv --no-project, not `uv run hq`
Applies when: After a check, `.venv/` and an untracked `uv.lock` were left in the hq working tree. `rm -rf .venv uv.lock` was denied as irreversible local destruction.
Root cause: hq has a `pyproject.toml`, so `uv run hq` builds the project into a local virtual environment and writes a lock file.
Fix: Run `uv run -q --no-project --with pyyaml python cli/hq.py ...`. For tests, add `--with pytest --with markdown==3.7` and run `python -m pytest -q`. For lint, run `uv run -q --no-project --with ruff==0.17.6 ruff check --no-cache .`. These leave the tree clean.
Evidence: dream:sessions/claude-code/0f583b5c-9c26-4891-93c6-0b3d314d6cdc.jsonl, dream:sessions/claude-code/00ab41e4-66d6-4be0-bd95-196c20c846df.jsonl
Occurrences: 1 · Last confirmed: 2026-12-01 · Status: active
