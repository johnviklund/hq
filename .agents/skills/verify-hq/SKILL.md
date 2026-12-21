---
name: verify-hq
description: >
  Drive hq web, the localhost console of the hq CLI, in headless Chromium against local stubs: an isolated
  instance with two seeded factories, a stub conductor, a stub gh and stub ACP and T3 servers, so no live
  GitHub or model call happens. Use it to prove a change to hq web works in the running app, take before and
  after screenshots, reproduce a reported hq web bug, or test a built wheel offline with control install. Its
  control CLI starts, checks, drives and stops the instance, runs scenario proofs with ui, and verifies the
  installed package on host Python and Python 3.9 with install and release.
---

# verify-hq

Proves `hq web` (`cli/hq_web/`, the page built from `web/`) the way a user drives it, in Chromium, and proves
the packaged `hq` wheel outside the checkout with `control install`. Other `hq` CLI commands are tested with
commands and pytest; see [features/README.md](features/README.md).

Needs Linux, `/usr/bin/chromium` (or `--browser PATH`, `$VERIFY_HQ_BROWSER`), Python 3 with PyYAML (else `uv`),
and `uv` able to fetch Playwright from PyPI. Where it cannot, point `$VERIFY_HQ_PYTHON` at a Python that has
Playwright. Chromium also needs Unix sockets: a sandbox that blocks `socket(AF_UNIX)` stops it at start with
`process_singleton_posix ... socket() failed`, and `control up` reports that line.

## Launch

```sh
S=.agents/skills/verify-hq/scripts
$S/control up              # add --t3 for the T3 Code stub, --t3-oauth for it signed out, --no-browser for API-only work
```

Ready is exit 0 and JSON with `"ok": true`, the instance `id`, its `url` (hq web on a free 127.0.0.1 port) and
`cdp` (Chromium's DevTools port). `up` seeds a scratch folder `<short tmp>/hqv-XXXXXX` with factory `inst`
(org/demo) and factory `two` (org/two) under the HQ `acme/hq`, and runs Chromium with `TMPDIR` inside it, short enough for Chromium's
sockets however long your own `$TMPDIR` is. Instances run side by side: each has its own ports and scratch
folder. Custom Playwright scripts run outside `control` also need `TMPDIR=/tmp` when `$TMPDIR` is long. Teardown is `$S/control down`.

## Doctor

Run `$S/control doctor` (add `--id ID` with several up) before driving, and again after any surprising result or
failed drive. It checks each PID is alive, that the port is held by this instance's server, that `/api/state`
lists both seeded factories, and that `git HEAD` and the built page are what they were at `up`. Exit 0 only when
the instance is worth driving; otherwise do what its `next` says.

## Drive

Start from [features/README.md](features/README.md), then the feature's own file: it says how a user reaches the
feature, which seeded issue to use and what proves it. The drive commands use routes (the URL hash), ARIA roles
and names, and test ids:

```sh
$S/control open inbox
$S/control fill --role textbox --name "Issue to run" --value demo#7
$S/control click --role button --name "Start run" --exact
$S/control wait --text waiting
$S/control click --role button --name "Approve: Yes"
```

`$S/control ui <runs|cards|chat|views|t3|t3-auth|all> --out DIR` runs a whole scenario proof on its own fresh instance
and stops it after; its JSON lists every check, the console errors and the evidence files.

`$S/control install` archives `HEAD`, builds one wheel, checks `Requires-Python >=3.9`, installs the wheel into fresh
virtual environments for host Python and Python 3.9 (override with repeatable `--python`), and runs offline CLI and
`hq web` checks outside the checkout. See [features/install.md](features/install.md).

`$S/control release --conductor-rev REV --jflow-rev REV` extends `install` with isolated Conductor and JFlow git
archives outside every source tree, running three offline layers on host Python and Python 3.9: JFlow alone, Conductor
plus JFlow through `verify.py`, and installed HQ across two factories with stop, fixture upgrade, resume, and
independent check. See [features/release.md](features/release.md).

## Evidence

- Drive the real user path in the page: the sidebar, cards and composers. Never call internal setters, and use
  the API only to read state back or to seed a precondition the feature file names.
- Capture the action and the state it leads to, not only the final screen: `shot` and `snapshot` after each
  step, named after the feature and step.
- Check side effects beside the screen: `scores/decisions.jsonl` in the scratch factory, the stub logs in
  `<scratch>/logs/` (gh calls, ACP requests, T3 calls, conductor signals) and `/api/state`.
- The stubs stand in only where hq web already talks to another process: conductor, `gh`, the ACP agent and
  the T3 Code MCP server. Everything in `cli/hq_web` and the page runs for real.
- A `--dry-run` is checked for what it really skips: `up --dry-run`, `ui --dry-run`, `install --dry-run`, and
  `release --dry-run` must leave no process, folder or instance record behind.
- Output and saved text pass through masking: any environment value whose name ends in TOKEN, SECRET, PASSWORD
  or KEY, and token-shaped strings, become `***`. Child processes get no GitHub credentials at all; after `install`
  finishes building and installing the wheel, package checks run offline outside the checkout with `HQ_ROOT`,
  `PYTHONPATH` and GitHub credentials cleared.

## Cleanup

`$S/control down` (or `--id ID`, or `--all`) after every attempt, failed ones too. It stops only the process
groups `up` started, by recorded PID, never by name, then removes the scratch folder and the instance record in
`.verify-evidence/.instances/`. It never deletes evidence: `--out` folders and `.verify-evidence/<time>/` stay.
`control install` and `control release` stop any processes they start and remove their temporary folders automatically
before returning, even when a check fails or is blocked.

## Helpers

| Script | Run as | Does |
|---|---|---|
| `scripts/control` | `$S/control --help` | the CLI: `up`, `doctor`, `status`, `down`, `open`, `click`, `fill`, `wait`, `shot`, `snapshot`, `ui`, `install`, `release` |
| `scripts/hqverify.py` | imported by `control` | seed, start, doctor, stop, mask, and wheel `install` checks; standard library only |
| `scripts/release_check.py` | imported by `control` | three-layer offline `release` check across isolated revisions; standard library only |
| `scripts/browser.py` | run by `control` under `uv run --isolated --no-project --with playwright` | the drive verbs and the `ui` scenarios |
| `scripts/stubs/conductor.py` | passed to `hq web --conductor` | a conductor whose issue number picks its stop |
| `scripts/stubs/gh.py` | `gh` on the instance's PATH | serves `gh api` reads from `<scratch>/gh-seed.json` |
| `scripts/stubs/t3.py` | started by `up --t3` or `up --t3-oauth` | the repo's `tests/t3_stub.py` as a process |

The ACP agent is the repo's `tests/acp_stub.py`, on the instance's PATH as `claude-agent-acp`.
