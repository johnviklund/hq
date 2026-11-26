# AGENTS.md

hq is the software factory: the definition of its projects, roles, seats and scores, plus the `hq`
CLI. Start with the steering docs below, then [README.md](README.md) for the layout.

## Steering docs

`PRODUCT.md` is the north star, `DESIGN.md` says how it is built, hq's open GitHub issues are the
roadmap, with the `next` label first, and `TODO.md` holds undecided ideas. Specs live in the issues;
a change to `PRODUCT.md` or `DESIGN.md` waits for the human's yes.

Decisions and their reasons are logged in [DECISIONS.md](DECISIONS.md), newest first; a changed
decision is a new entry that links the old one. Commit and push straight to `main`; this repo uses
no pull requests.

## Verifying your work

```sh
uv run -q --no-project --with markdown==3.7 --with pytest --with pyyaml python -m pytest -q
uv run -q --no-project --with ruff==0.17.6 ruff check --no-cache .
```

Healthy output ends with `passed` and no failures, then Ruff's `All checks passed!`. Run both
before reporting any step done. A Ruff `# noqa` names its rule code and says why.

## The roadmap page

After any commit to `PRODUCT.md` or `DESIGN.md` reaches `main`, or a roadmap issue changes, update the page. A
Claude session does it in hq: run
`uv run -q --no-project --with markdown==3.7 python cli/roadmap_page.py build`, publish
`.hq/roadmap-page.html` to the page's URL with the Artifact tool, then run the same command with
`published`. Plain `python3` fails where the `markdown` module is not installed. A session without
the Artifact tool leaves it to the daily check, which runs `status` and republishes when the page is
behind. `build` and `status` read the issues through `gh`. Work data never goes into any of these runs.
