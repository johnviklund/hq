---
why: a run that waits for a chat answer stalls an unattended hq agent, and public or paid steps must go through needs-human
upstream: wanted
---
### Approvals, decisions and learnings in hq

- Anything public or paid (publishing, posting, emailing customers, launching a domain, any spend
  or signup) stops the run: prepare it, add `needs-human` to the issue, and post a HANDOFF with
  `hq handoff`. Never ask for that approval in chat, and never remove `needs-human`.
- A step the closing card marks for human approval that is neither public nor paid: decide it
  yourself, record the choice and the reason in the run's decisions, and carry on.
- The run's decisions stay in the run. A choice that affects the whole team goes to hq's
  `DECISIONS.md` in its own PR.
- A lesson that only applies to this repo can stay in this repo's memory. Anything another agent
  could hit goes to hq with `hq learn new`.

Upstream wanted: a configurable command for "needs human approval", so a harness can plug in its
own gate instead of a chat question.
