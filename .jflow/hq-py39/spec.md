# hq-py39
Status: ready
Base: d0db0c1
Serves: A team instance at work

## Problem
`pyproject.toml` sets `requires-python = ">=3.10"`, while the work laptop runs Python 3.9.6. Running `pip install` on Python 3.9 fails with `Package 'hq-cli' requires a different Python: 3.9.25 not in '>=3.10'`. This blocks installing `hq` on the work laptop and blocks `work-pilot`.

## Goals
1. `hq` installs cleanly and runs its CLI commands natively on Python 3.9 without requiring `uv` or a separate Python download.
2. `pyproject.toml` and built package metadata declare `>=3.9`, and runtime and test dependencies resolve to versions compatible with Python 3.9.
3. The full `pytest` suite passes under Python 3.9 against the installed package, with no skipped test modules.
4. `.github/workflows/checks.yml` runs the test suite on Python 3.9 alongside the current Python test run so later commits cannot silently reintroduce Python 3.10 requirements.

## Non-goals
- Requiring `uv` or adding a wrapper script that downloads Python 3.10 or newer on the work laptop.
- Moving `markdown` out of `[project].dependencies` unless Python 3.9 dependency resolution requires it.
- Supporting Python 3.8 or older.
- Changing `jflow` or `conductor`, which live in separate repos.
- Updating `ROADMAP.md` status or rebuilding the roadmap page, which happens at `jflow done`.

## Constraints
- Must not break: existing `hq` commands, tests, wheel hygiene from `engine-split`, and existing workflows on the repo's current Python.
- Ask first: adding new runtime dependencies, dropping or splitting existing dependencies in `pyproject.toml`, or removing Python 3.10+ compatibility.
- Gate: none

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | hq runs on Python 3.9, or installs its own Python with uv. | Installed `hq` CLI in a fresh Python 3.9 virtualenv outside this repo | Create a temp Python 3.9 venv, install this package into it, then run `hq --version`, `hq init <tmp>/work --kind work`, `hq --root <tmp>/work check all`, `hq --root <tmp>/work route --list`, and `hq --root <tmp>/work board --labels status:review,needs-human` | Install exits 0 on Python 3.9; all five commands exit 0; `hq --version` prints the version from `pyproject.toml`; `board` outputs `"Status": "Needs Human"` | new | red |
| 2 | The full test suite passes under Python 3.9 with the installed package | `pytest` in a fresh Python 3.9 virtualenv | Install `.[test]` into a temp Python 3.9 venv and run `python -m pytest -q` across `tests/` | Install and `pytest` exit 0 with zero failures and zero skipped test modules | new | red |
| 3 | Package config and built wheel metadata declare Python 3.9 support and build cleanly on Python 3.9 | `pyproject.toml` and built wheel `METADATA` | Build a wheel on Python 3.9 and check `requires-python` in `pyproject.toml` and `Requires-Python` in the wheel's `METADATA` | Wheel build exits 0 on Python 3.9; both files declare `>=3.9` | new | red |
| 4 | CI runs the test suite on Python 3.9 alongside the current Python test run | `.github/workflows/checks.yml` | Parse `.github/workflows/checks.yml` as YAML and inspect its `tests` job setup and Python versions | Valid YAML with a Python 3.9 test run executing `pytest` in addition to the current Python run | new | red |
| 5 | Existing commands on this repo keep passing on the current Python | CLI in this repo on Python 3.14 | Run `cli/hq.py check all`, `cli/hq.py projects`, `cli/hq.py route ui`, and `cli/hq.py docs --check` | All four exit 0, `projects` lists `my-volvo-cars` and `oma-space-launch`, and `route ui` prints JSON for `ui` | keep | green |

## Human checks
- Install `hq` on the work laptop's Python 3.9.6 and verify `hq --version` and `hq init` succeed there.
