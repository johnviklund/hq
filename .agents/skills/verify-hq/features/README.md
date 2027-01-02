# hq web feature map

The primary surface is `hq web`, the localhost page `hq web` serves from `cli/hq_web/` and the build of `web/`.
The packaged `hq` wheel is proved outside the checkout with `control install` (see [install.md](install.md)) and across isolated Conductor and JFlow revisions with `control release` (see [release.md](release.md)).
Other `hq` CLI commands (`cli/hq.py`: `context`, `conduct`, `feed`, `queue`, `scores`, `check` and more) are proved
with their commands, stdout, stderr, exit code, and the pytest suite in `tests/`.

## Baseline preconditions

- `control up` (add `--t3` for T3 Code, `--t3-oauth` for T3 Code signed out), then `control doctor` exits 0.
- Seeded factories: `inst`, the active one, connects `org/demo`; `two` connects `org/two`. Each has a
  `roster.yml` spec seat `m-spec`, a `PRODUCT.md` purpose, a `ci.yml` workflow, lanes and one seeded decision.
- Seeded HQ: `<scratch>/work/hq-org`, origin `acme/hq`, lists both factories in `org.yml` with `BRAND.md` as its doc and
  `STRIPE_KEY` as its vault name. `<scratch>/config/hq/factories.yml` points `hq:` at it and maps both under `paths:`.
  `inst` declares `hq: acme/hq` in its `hq.yml`; `two` is only listed.
- The stub `gh` serves these open issues, logged in as `tester`:

| Issue | Labels | What the stub conductor does with it |
|---|---|---|
| org/demo#7, #8, #10 | ready-for-agent | stops at the approach wait point; `yes` runs check and finishes |
| org/demo#11 | none | the same; not ready, so a chat offers no Start run for it |
| org/demo#30 | needs-human, assigned to tester | Inbox and Queue item in Escalated |
| org/demo#51 | ready-for-agent | a human blocker: check-1 could not prove row 2; any reply runs a fix and finishes |
| org/demo#61 | ready-for-agent | no spec yet |
| org/demo#91 | ready-for-agent | hangs in its build step until Cancel |
| org/two#42 | ready-for-agent | the approach wait point, in factory two |
| org/two#43 | status:review, assigned to tester | Inbox and Queue item in Review |

## Driving conventions

- Start every recipe from the baseline, on a fresh `control up`, so the issues are in the state above.
- Use stable handles: routes (`inbox`, `new`, `activity`, `settings`, `org/demo/7`, `chat/<id>`,
  `f/<factory>/<view>`), ARIA role and name, `data-testid`, and the cards' `data-card` and `data-state`.
  Never CSS classes or positions.
- Commands in the feature files are literal; run them as written.
- A recipe that changes seeded state (a run, a relabelled issue) is undone by `control down` and a new `up`.

## Proof rules

- UI proof is a screenshot plus an ARIA text snapshot of the same moment (`control shot` and
  `control snapshot`, or what `control ui` saves).
- CLI proof is the command, its stdout, stderr and exit code.
- Mutation proof is a second, read-only view of the stored value: `scores/decisions.jsonl`, `/api/state`, the
  stub logs, or the page after a reload.
- Every artifact names its feature and entry point: `control ui` names files `NN-<scenario>-<step>`.
- An unreachable path is reported with the command tried and the missing precondition, never as verified
  through another path.
- Zero console or page errors: `control ui` fails a scenario on any.

## Features

- [Conductor runs](runs.md): start, watch, answer, cancel, and the decision log.
- [Stop cards](cards.md): the A2UI cards for wait points, blockers, a missing spec and check results.
- [Live chat](chat.md): factory switching, safe Markdown, Start run gating and permission cards.
- [Views](views.md): Inbox, Activity, Settings and the six views of each factory, on desktop and phone.
- [T3 Code](t3.md): its conversations are off in hq web until #397; what each place shows instead.
- [Installed package](install.md): wheel build from `HEAD`, metadata check, fresh venvs on host Python and 3.9, and offline CLI and `hq web` checks.
- [Release compatibility](release.md): three-layer offline release check across isolated Conductor and JFlow revisions, two HQ factories, stop/upgrade/resume pinning, and independent check.

Last maintained: 2026-12-21 @ ff959a3
