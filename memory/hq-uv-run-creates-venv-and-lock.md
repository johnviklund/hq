# In hq, use `uv run --no-project` so you don't leave .venv and uv.lock in the repo
Applies when: After a check session, `.venv/` and an untracked `uv.lock` remained in the hq working tree. `rm -rf .venv uv.lock` was denied as irreversible local destruction.
Root cause: `uv run hq` treats hq as a project: it creates a venv and resolves a lockfile in the repo root. pytest was not installed in that venv either.
Fix: Run the CLI as `uv run -q --no-project --with pyyaml python cli/hq.py ...`. Run tests as `uv run -q --no-project --with markdown==3.7 --with pytest --with pyyaml python -m pytest -q` and lint as `uv run -q --no-project --with ruff==0.17.6 ruff check --no-cache .`. None of these writes files into the checkout.
Evidence: dream:sessions/claude-code/0f583b5c-9c26-4891-93c6-0b3d314d6cdc.jsonl, dream:sessions/claude-code/00ab41e4-66d6-4be0-bd95-196c20c846df.jsonl
Occurrences: 1 · Last confirmed: 2026-12-02 · Status: active
