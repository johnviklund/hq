# project-files
Status: done
Base: e641bde

## Problem
hq has no record of which repos form a project or what each project may use. Roadmap items 2.4,
2.5, 2.8, 2.9 and 2.10 all need one, and today it exists only as roadmap prose. Roadmap item 2.3.

## Goals
1. `projects/my-volvo-cars/project.yml` and `projects/oma-space-launch/project.yml` exist, each
   with these fields:
   - `name`, equal to the folder name
   - `repos`, a list of `owner/name`, at least one
   - `owners`, a list of GitHub logins
   - `models`, the model ids the project may use
   - `data`, with `jev: true|false`, `hosted_agents: true|false` (may Grok Bot's cloud VM see
     the code) and free-text `notes`
   - `lanes`, a list of lane names
   - `seats`, a map of role to `{model, effort, reason}`

   Both start with `owners: [johnviklund]`, every model in `routing.yml` (Opus 5.5, Fable 5.1,
   Sonnet 5.5, Haiku 5.5, Sol, Astra, Grok), `jev: true`, `hosted_agents: true`, lanes `direct`,
   `design`, `jflow`, `jflow-plus-review`, and no seat overrides.
2. `hq check projects` validates every project file, and `hq check all` runs it too. It fails on a
   missing field, a `name` that differs from its folder, a repo listed in two projects, a seat
   override with no `reason`, or a seat model outside the project's `models`. Lane names are
   checked only for being strings.
3. `hq projects` lists each project with its repos. `hq projects --repo OWNER/NAME` prints the
   project that owns the repo, and exits non-zero for an unknown repo.
4. One line in the README names `projects/`.

## Non-goals
- Private work repos.
- Secret names and the secret-value check: item 2.9.
- Writing jflow's `config.json`: item 2.5.
- Lane definitions or checking lane names against them: item 2.4.
- Any change to `routing.yml` or `TEAM.md`.
- A per-project view in `hq scores`.

## Constraints
- Must not break: the other `hq` commands.
- Ask first: a new dependency, or any change to the field set in goal 1.
- Gate: none. Nothing writes outside hq.
- Budget: about 80 lines of code in `cli/`.

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | Goals 1 and 2, the real files pass | CLI in hq | `hq check projects`, and the checker compares both files with goal 1's values | exit 0; both files hold goal 1's values in every field | new | red |
| 2 | Goal 2, each bad file fails | CLI on a temp copy of hq via `--root` | one broken file per case: missing field, name not equal to folder, repo in two projects, seat with no reason, seat model outside `models` | each case exits 1 with a message naming the file and the problem | new | red |
| 3 | Goal 2, no false alarm | same temp copy | a seat override with a reason and an allowed model | exit 0 | new | red |
| 4 | Goal 2, `check all` includes it | same temp copy | one broken project file, then `hq check all` | exit 1, the message names the project file | new | red |
| 5 | Goal 3, the list | CLI in hq | `hq projects` | both projects, each with its repo | new | red |
| 6 | Goal 3, the lookup | CLI in hq | `hq projects --repo johnviklund/oma-space-launch`, then `--repo johnviklund/nope` | first prints `oma-space-launch`, exit 0; second exits non-zero with a message | new | red |
| 7 | Within budget | git | `git diff --numstat e641bde -- cli/` | at most 120 net lines added | new | red |
| 8 | Nothing else breaks | CLI in hq | `hq check all` and `hq route ui` | both exit 0 | keep | green |

## Human checks
- Read both `project.yml` files and say whether the data rules fit each project. Not proof.
