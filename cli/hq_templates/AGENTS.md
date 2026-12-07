# AGENTS.md

This is an hq instance repo. It holds the factory's data, not its code: `hq.yml` names the
instance and lists its connected repos under `repos`, `routing.yml` says who builds and who reviews
each kind of task, and the brain set by `hq.yml` `brain` keeps the team's lessons in `wiki/lessons/`.
The `hq` command reads all of it.

## Working here

- Search lessons before a task: `hq learn search <keywords>`.
- Before a pull request: `hq check all` must pass.
- Changes that are public or paid wait for a human: they carry the gate label in `hq.yml`, and only
  a human removes it.
- Log decisions and their reasons in [DECISIONS.md](DECISIONS.md), newest first.

## Work in another connected repo

Spec and run an issue in any connected repo from a session here, without changing directory:

1. `hq context <repo>#<N>` (or `owner/repo#N`, or the issue URL) prints the repo's checkout, the
   issue URL, the `jflow.py --repo` target, the `jflow_config` path when `roster.yml` exists, and
   both repos' `AGENTS.md`, `PRODUCT.md`, `DESIGN.md` and `DECISIONS.md`. Read the target's docs as
   well as this repo's before the spec.
2. Run `jflow spec <issue URL>`, passing `--repo <jflow_repo>` to every `jflow.py` call, plus
   `--config <jflow_config>` when `jflow_config` is not `(none)`.
3. `hq conduct <repo>#<N>` runs conductor in the run's own worktree on branch `jflow/<N>`, and
   never touches the checkout's branch or edits. Rerun it with `--answer "<reply>"` after a stop
   (exit 2); it reuses the worktree and returns conductor's exit code. Start it in the background
   with `< /dev/null`, as conductor's skill says.

Connected repos are the `owner/name` entries in `hq.yml` `repos`, and `hq repos` lists them. A checkout is the path mapped
in the gitignored `.hq/repos.yml` (`owner/repo: /path`), else a folder beside this repo whose
`origin` is the repo. hq never clones: a missing checkout fails with the command to run.
