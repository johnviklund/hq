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

## Supervising a batch

When supervising two or more issues across connected repos, keep single-issue isolation and follow these rules:

1. **Order, dependencies and resume.** Work issues in the requested order. Before starting or restarting an issue, check active runs, `jflow/<N>` worktrees, branches and open pull requests. Reuse an existing run or worktree instead of starting a duplicate. Wait until a prerequisite pull request is merged before starting a dependent issue, because review is not merge.
2. **Parallel work and conflicts.** Run issues in parallel only when authorized. Before overlapping issues, check for likely code or file conflicts, flag any conflict before overlap, and sequence conflicting items. When one run fails or exits 2, let independent authorized items continue.
3. **Seats, builder ownership and decisions.** Use only eligible builders from the configured seats and an independent checker from another vendor. If no eligible builder or independent checker is available, stop that item and report why. Never write a coordinator patch or edit a run worktree directly, even if offered. Route failures and review findings to the builder with `conductor.py <issue_url> --repo <worktree> --finding FILE < /dev/null`, using `issue_url` and the existing `worktree` from `hq context`. Keep private notes and secrets out of `FILE` and public evidence. A finding never replaces a human answer or grants approval. Keep each decision with its owner. When `hq conduct` exits 2 or a human choice is needed, never invent an answer. Relay the question with one recommendation and reason, then resume the same worktree with `hq conduct <repo>#<N> --answer "<reply>"` after the human replies.
4. **Pull request head, board and privacy checks.** Match the latest proof receipt and CI checks to each pull request's current head SHA. Treat commits after the receipt as stale proof, and treat missing proof or pending or failing checks as unverified. Never report stale, pending or unverified work as ready or complete, and never report an open review pull request as merged. Check the board card against the pull request state. Report any board mismatch, such as a `Ready` card for a review pull request, or any unknown board state instead of repairing the board. Keep private notes out of public issues, pull requests and proof comments.
5. **Batch handoff.** Separate `merged`, `ready for review`, `in progress`, `blocked` and `unknown` for every item. Report head-matched proof, check and board evidence, builder and checker attribution, and any material changes. End with the review and merge order, outstanding decisions for their owner, and remaining work or next actions.
