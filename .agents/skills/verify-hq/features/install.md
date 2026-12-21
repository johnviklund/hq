# Installed package

`control install` verifies the built `hq-cli` wheel outside the source tree. It archives `HEAD`, builds one wheel, checks its Python version metadata, installs the wheel into fresh virtual environments, and runs offline CLI and `hq web` checks.

## Sub-features
- `install-wheel` archives `HEAD` into a temporary folder, builds one wheel, and checks `Requires-Python >=3.9` metadata.
- `install-venvs` installs that wheel into fresh virtual environments on host Python and Python 3.9 by default, or on the interpreters named by repeatable `--python` flags.
- `install-offline-checks` runs outside the checkout with `HQ_ROOT`, `PYTHONPATH`, and GitHub credentials cleared. It checks venv import paths, `--version`, `init`, `check all`, `route --list`, `board --labels status:review,needs-human`, `brain init`, `brain check`, `org init`, `org check`, and `hq web` HTTP 200 on `/` and `/api/state`.
- `install-blocked` exits 1 with `"ok": false` and `"blocked": true` when a requested Python interpreter or build or runtime dependency is missing, masks secrets, and cleans up every temporary folder and `hq web` process.

## How to get to it (user POV)
- Run `.agents/skills/verify-hq/scripts/control install` from the repository or any other directory.
- Pass `--python SPEC` one or more times to target specific Python versions or executables.
- Pass `--dry-run` to see the planned steps without creating folders or spawning processes.

## Driving it with control
Preconditions: a git repository with `HEAD` committed, plus `uv` or `pip` with either network access or cached build and runtime wheels. No `control up` instance is needed.

- **Default check on host Python and 3.9.** Run `.agents/skills/verify-hq/scripts/control install`. Expect exit 0, `"ok": true`, `"requires_python_ok": true`, all checks passing in both environments, imports inside each venv and outside the checkout, `"cleanup": {"scratch_removed": true, "web_stopped": true}`, and clean `git status`.
- **Single or custom Python targets.** Run `.agents/skills/verify-hq/scripts/control install --python 3.9` or repeat `--python` for several interpreters.
- **Dry run.** Run `.agents/skills/verify-hq/scripts/control install --dry-run`. Expect exit 0, `"ok": true`, `"dry_run": true`, `"spawned": 0`, and no temporary folder written.
- **Blocked missing interpreter.** Run `.agents/skills/verify-hq/scripts/control install --python /nonexistent/python3.9`. Expect exit 1, `"ok": false`, `"blocked": true`, an error naming the missing path, masked secrets, and no temporary folder left behind.
- **Blocked offline empty cache.** Run `UV_OFFLINE=1 UV_CACHE_DIR=/tmp/empty-cache .agents/skills/verify-hq/scripts/control install`. Expect exit 1, `"ok": false`, `"blocked": true`, an error naming the missing dependencies, and no temporary folder left behind.

## Gotchas
- `control install` builds from committed `HEAD` via `git archive`, not from uncommitted working-tree edits. Commit changes before testing them with `control install`.
- Build and wheel installation run first and may use local caches or downloads. Every `hq` command after install runs offline with a failing `gh` stub on `PATH`, `PYTHONNOUSERSITE=1`, and no proxy for `127.0.0.1`.
- Missing Python 3.9 or missing dependencies never silently skip an environment. The command fails with exit 1 and `"blocked": true` so a gap is visible.
- Scratch directories use the prefix `hqv-install-` under `$VERIFY_HQ_TMP`, `$TMPDIR`, or `/tmp` and are deleted in a `finally` block on both pass and fail.
