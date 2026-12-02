# Views

A user reads what waits on them and how each factory is set up: the global Inbox, Activity and Settings, and for
each factory the Overview, Queue, Setup, Quality, Improvement and Settings views, on desktop and phone widths. All are read-only but a factory's Settings and Setup,
which edit `hq.yml` and `roster.yml`.

## Sub-features
- `views-inbox` waiting runs and the queue items waiting on the logged-in user.
- `views-activity` every factory's runs and chats.
- `views-settings` the factories, their sources and the server.
- `views-factory` the six views of one factory: `overview`, `queue`, `setup`, `quality`, `improvement`,
  `settings`.

## How to get to it (user POV)
- The sidebar's `Inbox`, `Activity` and `Settings`, and each factory's group under `Factories`.
- Routes `inbox`, `activity`, `settings`, `f/<factory>/<view>`.

## Driving it with control
Preconditions: baseline, plus a waiting run: start `demo#7` (see [runs.md](runs.md)).
- **Global.** `control open inbox` → `Waiting runs` with `org/demo#7`, and `Decide the release date`;
  `control open settings` → `Factories` lists `inst` and `two`.
- **Factory.** `control open f/inst/overview` → `A factory that ships the demo app.`;
  `f/two/queue` → `Review the release notes`; `f/inst/settings` → `inst CI`.
- **Phone width.** `control open f/two/overview --width 390`, then `shot` and `snapshot`.
- All of it, both widths: `control ui views --out DIR`.

## Gotchas
- At 390 px the sidebar is a sheet behind `Toggle Sidebar`; routes reach every view without it.
- Improvement opens on Lessons; the seeded decision is under the `Decisions` tab.
- Queue reads the stub gh once a minute; reload with the `Refresh` button after relabelling an issue.
- Settings and Setup save only in a factory whose root is a git checkout that passes `hq check all`. The seeded
  factories are neither, so their Save buttons return the error `... is not the top of a git checkout`. To prove
  a save, `git init` a factory with valid `roster.yml`, `agents/` and `harnesses/` (copy this repo's), serve it
  with `hq web --factory PATH`, and read the result back from `git log` and the page after a reload.
