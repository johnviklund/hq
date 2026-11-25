# kanban-queue notes

- `status:blocked` goes to the gate column, not a hard-coded `Escalated`. With `--gate-column "Custom Gate"` a blocked item lands there too. There is one escalation column, so both reasons share it.
- `hq.yml` in this repo now says `gate_column: Escalated`. The label stays `needs-john` (renaming it is `needs-human-label`'s job). Without this, this repo's board would write `Needs John`, a column the new six-column project does not have. The workflow finds `hq.yml` because cone-mode sparse checkout keeps root files.
- The board workflow lost its `johnviklund/3` fallback, so this repo's board stops syncing until the human sets the `HQ_BOARD` repo variable. That is the spec's Human check.
- Business repos have no `hq.yml`, so their board uses `needs-human` / `Escalated` unless `HQ_GATE_LABEL` / `HQ_GATE_COLUMN` are set. Their gate workflow `needs-john.yml` still uses `needs-john`, so until `needs-human-label` lands, a business repo needs `HQ_GATE_LABEL=needs-john` for its gate cards to reach Escalated.
- `hq init` ships the board workflow as `hq_templates/common/github/workflows/board.yml` and renames `github/` to `.github/` on copy, like `gitignore`. Checked: the built wheel contains it.
- One generic `board.yml`, three identical copies (this repo, business template, init template). A test asserts they match, so a fix to one cannot drift.
- Open: `DESIGN.md` line 343 still says "the board's Needs John column". The spec's Ask first limits `DESIGN.md` to the default `gate_column` line, so I left it for the human.
