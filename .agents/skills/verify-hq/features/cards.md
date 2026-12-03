# Stop cards

When conductor stops for the human, the issue's thread shows an A2UI card: what it asks, the spec's Proof rows
with the newest verdicts, and a button per option. A finished run shows a read-only results card. Answered
cards settle and keep no buttons, also after a reload.

## Sub-features
- `cards-wait-point` an approach wait point with Proof rows, `Approve` and `B. No`.
- `cards-blocker` a human blocker (rows no fix can prove) that needs a reply for any option.
- `cards-no-spec` `No spec yet`, with `Spec in session` opening a session that asks for the spec.
- `cards-results` the finished check's verdicts.
- `cards-settled` an answered card loses its buttons and stays so after a reload.

## How to get to it (user POV)
- An issue's thread, `#owner/repo/N`, after a run stops.
- The Inbox's Waiting runs list opens the same thread.

## Driving it with control
Preconditions: baseline.
- **Wait point.** Start `demo#7` (see [runs.md](runs.md)) → a card with `data-card="approach"` and
  `data-state="waiting"`, Proof rows `The health endpoint answers 200`, buttons `Approve: Yes` and `B. No`.
- **Results and settlement.** `control click --role button --name "Approve: Yes"` → a results card with
  `check-1` and `PROVED`; `control open org/demo/7` again → the approach card says `Answered: yes`, no buttons.
- **Blocker.** Start `demo#51` → `Rows no fix can prove`, row 2 `BLOCKED`. Clicking `A. Supply the key` with an
  empty `Reply` → `Write a reason first`; fill the card's `Reply` box, click again → a results card `check-2`.
- **No spec.** Start `demo#61` → `No spec yet` and `jflow spec #61`;
  `control click --role button --name "Spec in session"` → a session whose first message is
  `jflow spec https://github.com/org/demo/issues/61`.
- All of it: `control ui cards --out DIR`.

## Gotchas
- Proof rows come from the run's `.jflow/demo/` files in the issue's worktree, which the stub conductor writes.
- A blocker's answer is `A. <reply>`: the decision log keeps the reply as its reason.
