# kanban-queue notes

- `status:blocked` goes to the gate column, not a hard-coded `Escalated`. With `--gate-column "Custom Gate"` a blocked item lands there too. There is one escalation column, so both reasons share it.
- `hq.yml` in this repo now says `gate_column: Escalated`. The label stays `needs-john` (renaming it is `needs-human-label`'s job). Without this, this repo's board would write `Needs John`, a column the new six-column project does not have. The workflow finds `hq.yml` because cone-mode sparse checkout keeps root files.
- The board workflow lost its `johnviklund/3` fallback, so this repo's board stops syncing until the human sets the `HQ_BOARD` repo variable. That is the spec's Human check.
- Business repos have no `hq.yml`, so their board uses `needs-human` / `Escalated` unless `HQ_GATE_LABEL` / `HQ_GATE_COLUMN` are set. Their gate workflow `needs-john.yml` still uses `needs-john`, so until `needs-human-label` lands, a business repo needs `HQ_GATE_LABEL=needs-john` for its gate cards to reach Escalated.
- `hq init` ships the board workflow as `hq_templates/common/github/workflows/board.yml` and renames `github/` to `.github/` on copy, like `gitignore`. Checked: the built wheel contains it.
- One generic `board.yml`, three identical copies (this repo, business template, init template). A test asserts they match, so a fix to one cannot drift.
- Open: `DESIGN.md` line 343 still says "the board's Needs John column". The spec's Ask first limits `DESIGN.md` to the default `gate_column` line, so I left it for the human.

## Fix after check-1
- Defect 1: the `sync` job now has `if: vars.HQ_BOARD != ''`, so it skips before either checkout. The shell guard stays for a direct run of the script, which row 3 checks.
- Defect 2: a setup fix, not a code fix. `drive.py business-gate` still prints Backlog because it passes no gate flag and cannot set repo variables. The workflow header and `README.md` now say a repo without `hq.yml` whose gate label is not `needs-human` must set `HQ_GATE_LABEL`. With that override, `hq board --labels needs-john --gate-label needs-john` from `/tmp` prints Escalated. Goal 4 forbids naming `needs-john` in `board.yml`, so only the README names the business-repo case.
- Defect 3: `--draft` alone now means a draft PR again and gives In Progress. A test case covers it.
- Defect 4: the engine checkout reads `vars.HQ_ENGINE_REPO` and falls back to `OWNER/hq`.

## Fix after check-2
- Defect 1: a setup fix. The workflow header and `README.md` now say a private engine repo needs the `HQ_READ_TOKEN` secret with read access, because `GITHUB_TOKEN` can't read another private repo. The checkout already used `secrets.HQ_READ_TOKEN || github.token`, so the code stays as it was.
Yes: done · "yes" · 2026-11-25

## Proposed edits
- `DESIGN.md` line 343, the Queue row's last cell: change "the board's Needs John column" to "the board's Escalated column". The spec's Ask first kept build to the default `gate_column` line, so this stale cell is still there.
- No `PRODUCT.md` edit: "One queue for what needs you" is not reached yet. The board columns ship here; the per-person listing waits on `hq-feed` and `per-person-queues`.
- No `drive.py` verbs to keep: `hq board --labels` already previews a card's column, and the other checks compare files or attack edge cases.
Yes: edits · "yes" · 2026-11-25

## Done
jflow: 5 sessions · 2 fix rounds · 7 rows · 0 accepted · check 5 defects · net code +1 · tests +24 · docs +0
