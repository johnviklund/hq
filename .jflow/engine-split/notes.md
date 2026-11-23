# engine-split notes

- Spec session ran on Google `gemini-4-neon` (high effort) instead of the configured Anthropic `claude-opus-5-5` (medium effort) spec seat.
- Build session: Anthropic `claude-opus-5-5` (medium), the configured build seat.

## Judgement calls
- Templates ship as package data in `cli/hq_templates/` (common, work, personal) next to `hq.py`, so `cli/hq.py` stays a runnable script for the workflows and tests. `hq.yml` is written by `hq init`, not copied, because its name comes from the directory. `.gitignore` is stored as `gitignore` and renamed on copy, since setuptools globs skip dotfiles.
- `--root` and `$HQ_ROOT` are strict: one that is not an instance is an error, not a fall-through to the cwd. Legacy checkouts (`routing.yml` + `learnings/`, no `hq.yml`) are accepted from all three sources.
- Gate label and column: flag, then `hq.yml` of the instance found (none is fine), then `needs-human` / `Needs Human`. `--gate-label` and `--gate-column` are on `gate`, `board` and `review`; `gate` and `review` only use the label but take both so a caller can pass the same pair everywhere.
- The workflows pass `--gate-label needs-john --gate-column "Needs John"` instead of reading `hq.yml`, because in business repos they run a sparse `.hq/cli` checkout with no `hq.yml`.
- Engine text that named John was made generic: the injection pattern now matches "do not tell the owner/human/reviewer/anyone"; the overlay upstream URL check uses the `repo` in `skills/j-skills.yml`; the round-2 and reject replies drop their `WORKFLOW.md §N` pointers, since a work instance has no `WORKFLOW.md`.
- `jev` and `hosted_agents` in `hq.yml` are validated as booleans but nothing reads them yet; the spec asks only for the defaults.
- Existing gate and board unit tests now use the engine default `needs-human`; the `test_hq.py` fixture copies `hq.yml` so the review test still sees `needs-john` from this repo.
- Personal starter rubrics: `code.md` (this repo's `mvp.md`, renamed), `ui.md`, `research.md`. Work routing uses two Copilot CLI agents from different families, since `check routing` requires cross-family review.

## Open
- Installing the wheel from a path that contains a personal name writes that path into pip's `direct_url.json` in the venv. That is the installer's record, not package content; install from a neutral path when scanning for row 2.
