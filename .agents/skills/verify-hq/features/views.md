# Views

A user reads what waits on them and how each factory is set up: Home, the global Inbox, Activity and Settings, and for
each factory the Overview, Queue, Setup, Quality, Improvement and Settings views, on desktop and phone widths. All are read-only but a factory's Settings and Setup,
which edit `hq.yml` and `roster.yml`.

## Sub-features
- `views-home` the start page (no hash, route `new`): the session composer, then `Needs you` (sessions
  waiting for an answer and the queue items waiting on the logged-in user) and `Recent sessions`.
- `views-inbox` a triage split view: the list groups `Answer` (waiting sessions), `Decide` (escalated issues) and
  `Review`; the pane beside it answers a session in place (its timeline and `Your answer`), or offers `Spec in
  session`, `Start run` and GitHub on an issue. `J`/`K` move; after an answer, `Next` (test id `inbox-next`)
  opens the next item. At 390 px the list comes first and an item opens with a back button.
- `views-activity` every session in every factory as a timeline, one row for each factory and issue: newest movement first, grouped by day, with a search, factory and status filters and a count.
- `views-settings` one page in grouped rows: Sessions (default permissions, the backend, and with T3 Code configured why it is off),
  Factories (each with its folder, source and a link to its Settings), HQ (the seeded HQ `acme/hq` read-only: its
  checkout, its factories with their checkouts, its policy, owners, `BRAND.md` and the `STRIPE_KEY` vault name),
  HQs on this host (test ids `host-hq` and `host-factory`: every HQ in `hq:` and `hqs:` with its factories, each with
  `OK`, `Unavailable` or `Conflict` and the reason in words), Server and the startup flags that were set.
- `views-factory` the six views of one factory: `overview`, `queue`, `setup`, `quality`, `improvement`,
  `settings`. Queue groups the feed by board column, the board read right to left, each with a count; a row shows its hq web
  session and its checkout's run, and one action for its column (Decide, Review, Answer or Open session, Start run,
  Spec in session), the rest in its `More for <ref>` menu. Settings is one always-editable `hq.yml` form in plain
  groups (Factory, Repos with each checkout, Escalation, What may leave this machine as switches, Knowledge base, HQ with
  the editable `hq` field and the HQ in use read-only (`inst` declares `hq: acme/hq`; `two` is only listed), Owners, People with
  each login's handle and where its `wiki/people/<handle>.md` was found),
  one save bar, then Workflows. Quality is one page: How we know it works (first the score index's state, reason and
  sources, test ids `index-health` and `index-state`, which Trials shows again; then the last 30 days up to the index's date against the 30
  before, and all time), the check-seat gate and its replays, Trials, Seats, Repos, Retrieval and a filterable Runs table.
  Trials (test id `trial`, one card per trial) reads `scores/trials.jsonl`: an active trial's challenger and incumbent
  runs against 20 and 40, a closed one's three measures and verdict. Setup's `Challenger pool` under Seats edits
  `seats.build.pool` (`pool-add`, `pool-entry-<i>`, `pool-model-<i>`); a save with a candidate and no active trial adds
  `scores/trials.jsonl` to the commit. The stub factories have no `.hq/scores.db`, `benchmarks/` or trials, so they show
  the empty states. To fill them, write `.jflow/<slug>/run.jsonl` runs in `<scratch>/work/demo` and run `hq scores index` in
  `<scratch>/work/inst` with the instance's environment; an index copied from another factory shows no foreign runs.

## How to get to it (user POV)
- The sidebar's `Home`, `Inbox` (with a count of sessions waiting for an answer) and `Activity`, each factory's
  group under `Factories`, and `Settings` at the foot.
- Routes `new` (also no hash), `inbox`, `activity`, `settings`, `f/<factory>/<view>`.

## Driving it with control
Preconditions: baseline, plus a waiting run: start `demo#7` (see [runs.md](runs.md)).
- **Home.** `control open new` → `Start a session`, `Needs you` with `org/demo#7` and `Decide the release date`.
- **Global.** `control open inbox` → `Answer` with `org/demo#7` open in the pane, and `Decide the release date`;
  `control open settings` → `Factories` lists `inst` and `two`.
- **Factory.** `control open f/inst/overview` → `A factory that ships the demo app.`;
  `f/two/queue` → `Review the release notes`; `f/inst/settings` → `inst CI`.
- **Phone width.** `control open f/two/overview --width 390`, then `shot` and `snapshot`.
- All of it, both widths: `control ui views --out DIR`.
- **Several HQs, and a stop.** `control ui hosts --out DIR` registers `globex` beside `acme`, whose two factories get long
  names. `globex`'s private names must not show. It checks `settings` at both widths for the status words, overflow, and
  that Tab reaches every control. `globex` also connects `org/demo`, so `demo#7` starts by naming `inst`. Then, in the open
  tab and at each width, it moves `globex`'s factory away: the page keeps only `hq web has stopped` and the reason, with no
  count in the title, no notification and no control, and fills again once the factory is back. It answers `demo#7` last.
  The `Unavailable` and `Conflict` rows of Settings cannot show while either one stops hq web (until #365).
- **Two factories on one repo.** `control ui shared --out DIR` lets `two` connect `org/demo` as well, then opens chats and runs
  of both factories on #7 and #8. Each factory keeps its own `active-sessions` row, Close, header switch and Activity row, also
  when a page of Activity ends between the two rows of one issue.

## Gotchas
- At 390 px the sidebar is a sheet behind `Toggle Sidebar`; routes reach every view without it.
- Improvement is one page: Lessons (none in the stub: "No brain for this factory"), then Decisions by day, each a
  `decision` row; the seeded decision is one of them.
- Queue reads the stub gh once a minute; reload with the `Refresh` button after relabelling an issue.
- Settings and Setup save only in a factory whose root is a git checkout that passes `hq check all`. The seeded
  factories (`inst` and `two`) are clean git checkouts with `owners: [tester]` and `.github/CODEOWNERS` so local
  Settings commits work out of the box.
