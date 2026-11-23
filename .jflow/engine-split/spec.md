# engine-split
Status: ready
Base: b6c3ae4
Serves: A team instance at work

## Problem
`hq`'s engine and personal instance data share one repo, including personal projects and venture workflows. A work instance today requires forking `hq`, and installing `cli/hq.py` ships personal names and falls back to this repo when run outside an instance.

## Goals
1. Installing this repo into a clean Python environment provides the `hq` command with `hq --version` printing the version from `pyproject.toml`. The built wheel and installed package contain only engine code and clean starter templates, with zero personal names, personal or employer project names, personal scripts, venture repo templates, or secrets.
2. An instance repo is identified by `hq.yml`, which holds `schema_version`, `name`, `kind` set to `work` or `personal`, `gate_label`, and `gate_column`. Legacy checkouts with `routing.yml` and `learnings/` still work when targeted directly. `hq` resolves the instance root only from `--root`, `$HQ_ROOT`, or the current working directory and its parents, and never falls back to the installed package directory.
3. `hq init <dir> --kind work` and `hq init <dir> --kind personal` scaffold a declarative instance repo with zero Python code, personal names, employer names, or secrets, and refuse to write into a non-empty directory without modifying existing files.
   - Both kinds create `hq.yml`, `projects/`, `routing.yml`, `learnings/`, `DECISIONS.md`, `AGENTS.md`, and `.gitignore`.
   - `work` defaults to Copilot CLI routing, `gate_label: needs-human`, `gate_column: Needs Human`, `jev: false`, `hosted_agents: false`, and no `rubrics/` or `WORKFLOW.md`.
   - `personal` defaults to `claude`, `codex`, and `antigravity` in `routing.yml`, `gate_label: needs-human`, `gate_column: Needs Human`, `jev: true`, `hosted_agents: true`, and starter `rubrics/`.
   - Both initialized instances pass `hq --root <dir> check all` immediately.
4. `hq check all` validates `hq.yml` when present and checks optional parts only when present: `TEAM.md` tables when `TEAM.md` exists, `skills/j-skills.yml` and overlays when `skills/j-skills.yml` exists, and `rubrics/` when `rubrics/` exists. `hq gate`, `hq board`, `hq review`, and `hq check skills` read `gate_label`, `gate_column`, and the pinned skills repo from instance config or explicit flags, defaulting to `needs-human` and `Needs Human` in engine code.
5. This repo adds a root `hq.yml` with `kind: personal`, `gate_label: needs-john`, and `gate_column: Needs John`, and updates its `needs-john.yml` and `board.yml` workflows to pass or read those settings so existing personal commands, tests, and workflows keep working unchanged.

## Non-goals
- Moving personal files like `projects/`, `routing.yml`, `TEAM.md`, `WORKFLOW.md`, `learnings/`, `rubrics/`, `overlays/`, and `cli/roadmap_page.py` into a separate GitHub repo. That follows before open-source publication.
- Python 3.9 compatibility, tracked in `hq-py39`.
- Renaming `needs-john` across existing personal files and GitHub labels, tracked in `needs-human-label`.
- New Kanban columns in `hq board` or per-person queues, tracked in `kanban-queue` and `per-person-queues`.
- Changes to `jflow` or `conductor`, which live in separate repos.
- Replacing `model_policy` or adding lanes, tracked in `seat-rules` and `lanes`.

## Constraints
- Must not break: existing `hq` commands, tests, and the `checks.yml`, `needs-john.yml`, and `board.yml` workflows in this repo.
- Ask first: new runtime dependencies, changes to the `projects/*/project.yml` schema, or moving personal files out of this repo.
- Gate: none

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | the hq CLI installs as a versioned tool, an instance repo keeps only declarative code config and data, and `hq init` starts a personal or work instance from a template. | Installed `hq` CLI in a fresh temp virtualenv outside this repo | Install the package into a temp venv, run `hq --version`, run `hq init <tmp>/work --kind work` and `hq init <tmp>/personal --kind personal`, inspect generated files, and run `hq --root <dir> check all` on each | `hq --version` prints the package version and exits 0; both dirs hold only declarative config and docs with no Python files; `hq check all` exits 0 on both | new | red |
| 2 | The built wheel and installed package contain zero personal names, personal or employer projects, personal scripts, or secrets | Built wheel and installed package files | Build a wheel and scan every file path and file text inside the wheel and installed package for `john`, `johnviklund`, `my-volvo-cars`, `oma-space-launch`, `cx-intelligence`, `business-inspector`, `roadmap_page`, `business-repo`, `needs-john`, `Needs John`, and secret patterns | Zero matches across all packaged paths and contents | new | red |
| 3 | `hq init --kind work` creates a lean work instance with work-safe defaults and zero venture coupling | Generated `work` instance directory | Read `hq.yml` and `routing.yml`, check for `rubrics/`, `WORKFLOW.md`, and `TEAM.md`, and scan all files for personal or employer names and secrets | `hq.yml` has `kind: work`, `gate_label: needs-human`, `gate_column: Needs Human`, `jev: false`, `hosted_agents: false`; `routing.yml` uses Copilot CLI; no `rubrics/` or `WORKFLOW.md`; zero personal or employer names or secrets | new | red |
| 4 | `hq init --kind personal` creates a personal instance with personal defaults and zero personal names or secrets | Generated `personal` instance directory | Read `hq.yml`, `routing.yml`, and `rubrics/`, and scan all files for `john`, `johnviklund`, employer names, and secrets | `hq.yml` has `kind: personal`, `gate_label: needs-human`, `gate_column: Needs Human`, `jev: true`, `hosted_agents: true`; `routing.yml` lists `claude`, `codex`, and `antigravity`; `rubrics/` exists; zero personal names or secrets | new | red |
| 5 | `hq init` refuses to overwrite an existing non-empty directory and leaves existing files intact | CLI on a temp directory holding `keep.txt` | Run `hq init <tmp>/existing --kind work`, then inspect exit code, directory contents, and `keep.txt` | Exits non-zero with a clear error; `keep.txt` is unchanged and no partial instance files appear | new | red |
| 6 | Running `hq` outside an instance fails cleanly instead of falling back to the personal `hq` checkout | Installed `hq` CLI in an empty temp directory with `HQ_ROOT` unset | From an empty temp cwd with `HQ_ROOT` unset, run `hq projects` and `hq route --list` | Both exit non-zero naming no instance found, and neither prints personal project or routing data | new | red |
| 7 | Engine defaults use `needs-human` and `Needs Human` while instance config and flags support `needs-john` and `Needs John` | CLI `gate` and `board` | Run `gate` with `/approve` and `board --labels needs-human` in the `work` instance; then run `gate` and `board` with `needs-john` against this repo and via explicit `--gate-label needs-john` and `--gate-column "Needs John"` without a root | `work` instance approves `needs-human` and maps it to `Needs Human`; this repo and explicit flags approve `needs-john` and map it to `Needs John` | new | red |
| 8 | `hq check all` rejects an invalid `hq.yml` and accepts a minimal instance with projects and no optional venture files | CLI on a temp `work` instance | Break `hq.yml` with an invalid `kind`, run `hq --root <tmp> check all`, then restore `hq.yml`, add a valid `projects/demo/project.yml`, and re-run `hq --root <tmp> check all` | Broken `hq.yml` exits 1 naming `hq.yml` and the error; restored minimal instance with `projects/demo/project.yml` exits 0 | new | red |
| 9 | Existing commands on this repo keep passing | CLI in this repo | Run `python3 cli/hq.py check all`, `python3 cli/hq.py projects`, `python3 cli/hq.py route ui`, and `python3 cli/hq.py docs --check` | All four exit 0, `projects` lists `my-volvo-cars` and `oma-space-launch`, and `route ui` prints JSON for `ui` | keep | green |

## Human checks
- Review the `work` and `personal` starter files produced by `hq init` and confirm they are clean for open-source release with zero personal or employer details.

## Accepted
- Defect 1 · a work brain index built before the upgrade with inherited `HQ_CODE_DIRS` keeps returning personal code on search until `--reindex` · "option A." · 2026-11-23 · c21ede1d7b86e6350daea61b6a1df4cde31f97e2
- Defect 2 · `brain` commands swallow an invalid explicit `--root`, so `brain add` writes into `$HQ_BRAIN` · "option A." · 2026-11-23 · c21ede1d7b86e6350daea61b6a1df4cde31f97e2
- Defect 3 · `routing.yml` with `task_types: {}` now fails `check all` and `route --list` where it passed before · "option A." · 2026-11-23 · c21ede1d7b86e6350daea61b6a1df4cde31f97e2
