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

## Fix after check-1
- Defect 1: the fix is in the workflows, not the engine. Business repos get `needs-john.yml` and `board.yml` from `templates/business-repo`, which now pass `--gate-label needs-john --gate-column "Needs John"` like this repo's own. An engine fallback to `needs-john` would undo goal 4. No business repo on GitHub carries these workflows yet (checked `gh api` on the four project repos: none have `.github/workflows`), so there are no deployed copies to update. The driver's `business` check calls `hq` with no flags, which is the old workflow's call; with the flags the new workflows pass, it maps to Needs John.
- Defect 2: `route --suggest` refuses when `hq.yml` has `jev: false`, before any request.
- Defect 3: a work instance never falls back to `../hq-brain`; it needs `--brain` or `$HQ_BRAIN`.
- Defects 4, 6, 7: `schema_version` must be the integer 1; `--name` is stripped and a blank one is refused before anything is written; a missing `routing.yml` is a check error, not a traceback.
- Defect 5: `review parse` no longer looks for an instance.

## Fix after check-2
- Defect 1: a work instance takes a brain only from `--brain`; it ignores `$HQ_BRAIN` as well as `../hq-brain`, since a shell's variable is as likely to point at a personal brain as a sibling folder is. Personal and legacy instances keep both defaults.
- Defect 2: Jev is off unless `hq.yml` says `jev: true`. A legacy checkout with no `hq.yml` keeps working as before.
- Defect 3: `routing.yml` that is empty, not a map, or not valid YAML is a check error, not a traceback.
- Defect 4: the instance name is stripped whether it comes from `--name` or the directory, and a blank one is refused before anything is written.

Checks allowed: 4 · "option A" · 2026-11-23

## Fix after check-3
- Defects 1 and 2 share one cause: brain defaults were shared unless `kind` was exactly `work`. Now it is the other way round. `shares_env` lets only a personal instance, a legacy checkout with no `hq.yml`, or no instance at all use `$HQ_BRAIN`, `../hq-brain` and `$HQ_CODE_DIRS`. Any other `hq.yml`, a mistyped `kind` included, takes only `--brain` and `--code`.
- Defect 3: `routing.yml` must have non-empty `agents` and `task_types` maps; `{}` is now a check error, and `route` reports it instead of crashing.

## Human check
- The work starter routed review to an OpenAI agent; at work Copilot gives Anthropic and Gemini models, so its second agent is now `copilot-google` (Gemini). "sorry, I ment Antigravity (Gemini models) via Copilot at work" · 2026-11-23
- Correction: keep the OpenAI agent too. The work starter now has `copilot-anthropic`, `copilot-openai` and `copilot-google`. "no dont remove gpt, I use all three at work" · 2026-11-23

Yes: done · "option A" · 2026-11-23

jflow: 6 sessions · 5 fix rounds · 9 rows · 3 accepted · check 17 defects · net code +167 · tests +163 · docs +103
