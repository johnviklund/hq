# Release compatibility

`control release` extends `control install` to verify that the committed `HEAD` `hq-cli` wheel works with explicit isolated revisions of Conductor and JFlow outside every source tree, without touching host installs or running live GitHub or model calls.

## Sub-features
- `release-archive` builds one wheel from `hq` `HEAD`, verifies `Requires-Python >=3.9`, and archives explicit `--conductor-rev` and `--jflow-rev` commits from local git repositories into isolated temporary folders outside every checkout.
- `release-layer1-jflow` runs the isolated JFlow revision alone on a disposable git repo with UTC `Z` commit timestamps, checking `seat`, `next --json --meta` with `meta.spec_sha256`, and `summary`.
- `release-layer2-conductor` runs Conductor's `verify.py` against the isolated JFlow revision and requires non-zero executed integration checks with zero skips.
- `release-layer3-hq` runs the installed `hq` wheel against two differently configured factories and disposable bare git remotes: stops an issue at a wait point, installs upgraded isolated revisions alongside, resumes on original pins through an independent check, runs a fresh issue on the upgraded pins, verifies changed-digest and missing pins fail closed before dispatch, and verifies an incompatible JFlow fails before dispatch.

## How to get to it (user POV)
- Run `.agents/skills/verify-hq/scripts/control release --conductor-rev REV --jflow-rev REV` from the repository or any other directory.
- Pass `--conductor-repo PATH` or `--jflow-repo PATH` when local checkouts are not in `.hq/repos.yml` or beside this repository.
- Pass `--python SPEC` one or more times to override the default host Python and Python 3.9 targets.
- Pass `--dry-run` with explicit revisions to print the planned steps without creating folders or spawning processes.

## Driving it with control
Preconditions: a git repository with `HEAD` committed, local git checkouts of Conductor and JFlow holding the requested revisions, and `uv` or `pip` with cached or reachable build and runtime wheels. No `control up` instance is needed.

- **Default release check on host Python and 3.9.** Run `.agents/skills/verify-hq/scripts/control release --conductor-rev fd2b486a --jflow-rev 4ca38fee`. Expect exit 0, `"ok": true`, `"requires_python_ok": true`, all three layers passing in both environments, disposable remote refs created, redacted compatibility records written, `"cleanup": {"scratch_removed": true}`, and clean `git status`.
- **Single Python target.** Run `.agents/skills/verify-hq/scripts/control release --conductor-rev fd2b486a --jflow-rev 4ca38fee --python 3.9`.
- **Dry run.** Run `.agents/skills/verify-hq/scripts/control release --conductor-rev fd2b486a --jflow-rev 4ca38fee --dry-run`. Expect exit 0, `"ok": true`, `"dry_run": true`, `"spawned": 0`, secrets masked, and no temporary folder written.
- **Missing capability or interpreter.** Run with a Conductor revision lacking `verify.py` or with `--python /nonexistent/python3.9`. Expect exit 1, `"ok": false`, zero silent skips, and no temporary folder left behind.

## Gotchas
- `control release` builds from committed `HEAD` via `git archive`, not uncommitted working-tree edits. Commit changes before running `control release`.
- Both `--conductor-rev` and `--jflow-rev` are required. The command never falls back to host `~/.agents/skills/` installs.
- Every check after wheel install runs offline outside every source tree with `HQ_ROOT`, `PYTHONPATH`, and GitHub credentials cleared.
- Scratch directories use the prefix `hqv-release-` under `$VERIFY_HQ_TMP`, `$TMPDIR`, or `/tmp` and are removed in a `finally` block on both pass and fail.
