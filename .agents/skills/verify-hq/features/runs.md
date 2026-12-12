# Conductor runs

A user starts conductor for an issue, watches its steps and tool calls stream, answers it where it stops, and
cancels a run that is still going. Every answer but yes needs a reason, and each answer lands in the factory's
decision log.

## Sub-features
- `runs-start` starts conductor for `repo#N` and opens the issue's thread.
- `runs-watch` streams steps, tool calls and their results while the run goes.
- `runs-answer-yes` approves a wait point.
- `runs-answer-reason` answers anything but yes, with a reason; a blank reason is refused.
- `runs-cancel` stops a running conductor, process and all.
- `runs-log` records each answer in `scores/decisions.jsonl`.
- `runs-hq-label` refuses to start or answer an issue with the `zero-human-merge` label, since HQ `acme/hq` sets `zero_human_merge: false`.
- `runs-external` reloads external `hq conduct` runs live (Running -> Waiting in Inbox -> answered -> Finished) and shows a `SIGKILL`ed external run as Stopped.

## How to get to it (user POV)
- A factory's Queue view: `Issue to run in this factory` (Enter or its `Start run`), or an item's `Start run on
  org/demo#N` button (Ready and In Progress items; others have it in their `More for org/demo#N` menu).
- A Start run card in a live chat (see [chat.md](chat.md)).
- `control ui runs` drives the Queue field only.

## Driving it with control
Preconditions: baseline.
- **Start.** `control open f/inst/queue`, then `control fill --role textbox --name "Issue to run in this factory"
  --value demo#7 --submit` → the route becomes `org/demo/7`.
- **Watch.** `control wait --text "Read 7"` → a `build` step with the tool line `Read 7`, then status `waiting`.
- **Refuse a blank reason.** `control fill --role textbox --name "Your answer" --value no` → a `Reason` field
  appears and `Send answer` is disabled; on the card, `control click --role button --name "B. No"` with an
  empty reason → `Write a reason first`.
- **Approve.** `control click --role button --name "Approve: Yes"` → status `finished` and a results card.
- **Answer no with a reason.** On `demo#8`: fill `Your answer` with `no` and `Reason` with a reason, then
  `control click --role button --name "Send answer"` → a second run, status `waiting` again.
- **Cancel.** Start `demo#91`, `control wait --text "Read 91"`, then
  `control click --role button --name Cancel --exact` → status `cancelled`.
- **Confirm the log.** Read `<scratch>/work/inst/scores/decisions.jsonl`: `approve` for `#7`, `reject` with the
  reason for `#8`, each with `source: hq web`. `<scratch>/logs/signals.log` has `PID n` and `SIGTERM n` for #91.
- **External runs.** Start `hq conduct demo#10` outside `hq web` → appears under Active sessions as Running, moves to Waiting in Inbox with its question, answers from the page to Finished with an `approve` in `scores/decisions.jsonl`. A `SIGKILL`ed external `hq conduct demo#92` leaves Active sessions and shows as Stopped.
- **HQ label refusal.** Add `zero-human-merge` to an issue's `labels` in `<scratch>/gh-seed.json`, then start it
  from the Queue, or answer it while it waits → the page shows `HQ rule: org/demo#N has the zero-human-merge label`
  and no new worktree under `<scratch>/state/hq/worktrees/org/demo/` or decision appears. The stub gh logs each
  `issue view` in `<scratch>/logs/gh.jsonl`.
- All of it: `control ui runs --out DIR`.

## Gotchas
- `Reason` is also the label of a wait-point card's field: scope composer handles to the `Answer` form.
- A no answer at a wait point stops as `Not approved` with no new card; the thread is `waiting` but not at a
  wait point.
- The stub pauses 0.4 s per event (`VERIFY_HQ_STUB_PAUSE`), so a `running` status is brief.
