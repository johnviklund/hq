# AGENTS.md

hq is the software factory: the definition of its connected repos, roles, seats and scores, plus the `hq`
CLI. Start with the steering docs below, then [README.md](README.md) for the layout.

## Steering docs

`PRODUCT.md` is the north star, `DESIGN.md` says how it is built, hq's open GitHub issues are the
roadmap, with the `next` label first, and `TODO.md` holds undecided ideas. Specs live in the issues;
a change to `PRODUCT.md` or `DESIGN.md` waits for the human's yes, and in a pull request the edit goes
in the diff so merging is the yes.

Decisions and their reasons are logged in [DECISIONS.md](DECISIONS.md), newest first; a changed
decision is a new entry that links the old one. Push direct changes to `main`. For `hq conduct`,
leave the pull request for human review.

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

## Verifying your work

Test each distinct outcome at the cheapest layer that can catch the failure. Cover input
combinations once at the shared rule. At each CLI or web boundary, exercise the wiring and
any distinct side effects. Keep a working control for refusals. Extend shared fixtures first.
For changes to tests, report the net change in test lines and collected cases (including
parameter variants), the time for the affected tests, and what each new group catches.
Use focused tests while iterating and run the required checks before handoff.

```sh
uv run -q --isolated --no-project --with markdown==3.7 --with pytest --with pytest-xdist --with pyyaml python -m pytest -n auto -q
uv run -q --no-project --with ruff==0.17.6 ruff check --no-cache .
```

Healthy output ends with `passed` and no failures, then Ruff's `All checks passed!`.

`jflow done` also runs these two, from the run's checkout:

```sh
uv run -q --isolated --no-project --with pyyaml python cli/hq.py check all
uv run -q --isolated --no-project --with pyyaml python cli/hq.py check web --base <Base>
```

`<Base>` is the spec's `Base:`. The first must print `all check passed`. The second exits 0 when hq web
kept up with the run's config and CLI changes. It exits 2 when it did not, and prints an
`After merge, tell an agent:` block: paste it as it stands into the pull request body under
**What you need to do**. Exit 1 is a parity error or a bad revision; fix it before done. Run both
before reporting build, fix, or done (`jflow check` runs only its Proof rows); add `--offline`
when the sandbox blocks PyPI. A Ruff `# noqa` names its rule code and says why.

Drive the running app with the `verify-hq` skill (`.agents/skills/verify-hq/`); start with its
`features/README.md`.
