# AGENTS.md

hq is the software factory: the definition of its connected repos, roles, seats and scores, plus the `hq`
CLI. Start with the steering docs below, then [README.md](README.md) for the layout.

## Steering docs

`PRODUCT.md` is the north star, `DESIGN.md` says how it is built, hq's open GitHub issues are the
roadmap, with the `next` label first, and `TODO.md` holds undecided ideas. Specs live in the issues;
a change to `PRODUCT.md` or `DESIGN.md` waits for the human's yes, and in a pull request the edit goes
in the diff so merging is the yes.

Decisions and their reasons are logged in [DECISIONS.md](DECISIONS.md), newest first; a changed
decision is a new entry that links the old one. Commit and push straight to `main`; this repo uses
no pull requests.

## Work in another connected repo

Spec and run an issue in any connected repo from a session here, without changing directory:

1. `hq context <repo>#<N>` (or `owner/repo#N`, or the issue URL) prints the repo's checkout, the
   issue URL, the `jflow.py --repo` target and both repos' `AGENTS.md`, `PRODUCT.md`, `DESIGN.md`
   and `DECISIONS.md`. Read the target's docs as well as this repo's before the spec.
2. Run `jflow spec <issue URL>`, passing `--repo <jflow_repo>` to every `jflow.py` call.
3. `hq conduct <repo>#<N>` runs conductor in the run's own worktree on branch `jflow/<N>`, and
   never touches the checkout's branch or edits. Rerun it with `--answer "<reply>"` after a stop
   (exit 2); it reuses the worktree and returns conductor's exit code. Start it in the background
   with `< /dev/null`, as conductor's skill says.

Connected repos are the `owner/name` entries in `hq.yml` `repos`, and `hq repos` lists them. A checkout is the path mapped
in the gitignored `.hq/repos.yml` (`owner/repo: /path`), else a folder beside this repo whose
`origin` is the repo. hq never clones: a missing checkout fails with the command to run.

## Verifying your work

```sh
uv run -q --isolated --no-project --with markdown==3.7 --with pytest --with pyyaml python -m pytest -q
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

## The overview page

The page is `docs/overview.html`, kept in the repo so anyone with the repo can open it in a browser.
It shows `PRODUCT.md` and `DESIGN.md` only, no issues, and is the file to send when sharing hq.
A daily scheduled job checks `status` and rebuilds it automatically whenever `PRODUCT.md` or
`DESIGN.md` moves, so leave it to that job during normal runs and omit it from `jflow spec` and
`jflow done` `After merge, tell an agent:` prompts. Rebuild it on demand only when asked: run
`uv run -q --no-project --with markdown==3.7 python cli/overview_page.py build`, then commit and push
`docs/overview.html` (plain `python3` fails where the `markdown` module is not installed, and
`build` reads the steering docs as committed, so commit them first). Never edit the page by hand,
and never put another instance's data into these runs.
