# check-1 @ 24a0e60 · claude-opus-5-5 high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `uv run hq check projects` → `projects check passed`, exit 0; both files match goal 1 field by field, model ids per TEAM.md, Grok as `grok` |
| 2 | PROVED | `uv run python .jflow/project-files/drive.py` → all five cases exit=1, e.g. `projects/my-volvo-cars/project.yml: seat 'build' model is outside models` |
| 3 | PROVED | same drive.py, case `OK: seat with reason and allowed model` → `check projects exit=0`, `projects check passed` |
| 4 | PROVED | same drive.py, case `ALL: missing field` → `check all exit=1`, `projects/my-volvo-cars/project.yml: missing 'owners'` |
| 5 | PROVED | `uv run hq projects` → `my-volvo-cars: johnviklund/my-volvo-cars` and `oma-space-launch: johnviklund/oma-space-launch` |
| 6 | PROVED | `uv run hq projects --repo johnviklund/oma-space-launch` → `oma-space-launch` exit 0; `--repo johnviklund/nope` → `hq: unknown repo 'johnviklund/nope'` exit 1 |
| 7 | PROVED | `git diff --numstat e641bde -- cli/` → `84  2  cli/hq.py`, 82 net |
| 8 | PROVED | `uv run hq check all` → `all check passed` exit 0; `uv run hq route ui` → JSON for `ui`, exit 0 |

## Defects
- none

## Maybes
- A project folder whose file is named `project.yaml`, or that has no `project.yml`, is skipped silently: `hq check projects` passes and `hq projects` leaves it out. The spec only covers files named `project.yml`, so this is not a defect.
- `grok` is a stand-in id. Grok has no pinned model id in TEAM.md or routing.yml.
- A seat with no `model` reports both `needs model` and `model is outside models`.
