# Roadmap archive

Done items, newest first. Each heading ends with the item's number in the plan. The open items are
hq's [open issues](https://github.com/johnviklund/hq/issues).

## Done

### replay-command · the replay runs on demand and records its cost · 0.11

- **Status:** done 2026-11-26 aa1e7e6
- **Problem:** the first replay ran 76 checks and 76 judge sessions and recorded no cost, and it is
  not a command anyone can rerun.
- **Impact:** turns the 76-check replay into one repeatable command with token and minute cost
  columns plus a cheap subset pass.
- **Solved when:** one command runs the replay on demand, records tokens and minutes per arm next
  to the defects found, and takes a small subset for a cheap first pass.
- **Budget:** about 80 lines
- **Run:** jflow · j-skills-evals
- **Serves:** Every change proved
- **After:** replay-check

### conductor-github-mode · conductor drives jflow runs in GitHub issue and PR mode · new

- **Status:** done 2026-11-25 55d8891
- **Problem:** `jflow` supports GitHub issue and PR mode (`#N`), where the spec and records live in
  GitHub comments and `.jflow/` files are forbidden in the branch, while `conductor.py` rejects `#N`
  (`bad slug: #3`), writes its own log to `.jflow/<slug>/run.jsonl`, commits `Yes:` lines to
  `.jflow/<slug>/notes.md`, and denies `~/.config/gh` in Codex's permission profile.
- **Impact:** lets `conductor #N` drive any GitHub issue/PR run end to end across the Software
  Factory Kanban without manual step handoffs.
- **Why now:** hit immediately on the first Kanban test (`j-skills#3`), blocking end-to-end
  issue-driven runs.
- **Solved when:** `conductor #N` drives a `jflow` run in GitHub issue and PR mode from build
  through done, keeps conductor's own state outside the git tree, posts `Yes:` approvals via
  `jflow.py note`, and works with both builder and checker seats without touching `.jflow/`.
- **Out of scope:** creating or managing git worktrees, which belongs to `foreman`.
- **Budget:** about 80 lines
- **Run:** jflow · conductor
- **Serves:** A foreman per project
- **After:** none
- **Open for spec:** where should conductor store its local session log in GitHub mode (such as
  `.git/jflow/<issue>/conductor.jsonl`), and how should Codex access `gh` without exposing
  `~/.config/gh` broadly (or should conductor pass/proxy read-only vs scoped `gh` calls)?

### antigravity-harness · conductor drives jflow steps on Antigravity seats · new

- **Status:** done 2026-11-25 02ff0ee
- **Problem:** Antigravity is one of the three harnesses available at home today alongside Codex and
  Claude, while `conductor.py` supports only `claude`, `codex` and `copilot`.
- **Impact:** lets `conductor` drive `jflow` steps on Antigravity seats alongside Claude and Codex,
  covering all three installed personal harnesses.
- **Why now:** Antigravity is installed now, while Hermes Agent is not yet installed.
- **Solved when:** `conductor` runs a `jflow` step headless on an Antigravity seat from config and
  logs its session in `run.jsonl`.
- **Out of scope:** Hermes Agent support, which waits until Hermes Agent is installed, and host
  allowlists, which belong to `sandboxed-runs`.
- **Budget:** about 40 lines
- **Run:** jflow · conductor
- **Serves:** Any harness, any model
- **After:** none
- **Open for spec:** which Antigravity CLI flags handle headless runs, session resume, model
  selection and sandboxing?

### kanban-queue · GitHub Project Kanban replaces ROADMAP.md for live multiplayer queues · new

- **Status:** done 2026-11-25 860a01c
- **Problem:** `ROADMAP.md` holds `Next up` and sections in one file per repo, which causes merge
  conflicts with multiple humans and cannot span multiple repos, while `hq board` still maps only
  the old venture columns and `needs-john`.
- **Impact:** replaces `ROADMAP.md` queues with one multi-repo GitHub Project Kanban filterable by
  human assignee, removing custom web-portal scope.
- **Why now:** needed for multiplayer work across multiple repos alongside `jflow-issue-pr-mode`.
- **Solved when:** `hq board` and its workflow sync issues and PRs across repos into deterministic
  Kanban columns (`Backlog`, `Ready`, `In Progress`, `Needs Human`, `Done`) driven by labels such as
  `ready-for-agent` and `needs-human`, with assignee views per human.
- **Out of scope:** building a custom web UI; GitHub Projects is the UI.
- **Budget:** about 80 lines
- **Run:** jflow · hq
- **Serves:** One queue for what needs you
- **After:** none
- **Open for spec:** which exact Kanban columns and label mappings work best for both personal and
  work GitHub orgs?

### first-hq-run · conductor starts a jflow run from an hq issue · 2.8

- **Status:** done 2026-11-24 45db97c
- **Problem:** conductor drives jflow, and hq knows its projects, but no run has started from an hq
  issue yet. Until one does, nothing in Phases 2 to 4 has been tried end to end.
- **Impact:** proves one full `conductor` run from an `hq` issue and unblocks all Phase 2 items.
- **Solved when:** a my-volvo-cars task goes from an hq issue through spec, build, check and done,
  with the human at the spec and conductor running the rest.
- **Budget:** one run
- **Run:** conductor · my-volvo-cars
- **Serves:** A foreman per project
- **After:** conductor-drives-jflow, project-files
- **Done in my-volvo-cars:** `ask-tables` from `hq#73`, 6 of 6 Proof rows proved at check-2 (1
  escaping defect caught at check-1 and fixed), net code +74, tests +34, docs +21, 4 sessions, 2
  checks, 1 fix round. Trial finding: headless `done` stopped with exit 1 (`no progress`) because it
  asked for human approval on `DESIGN.md` and `TODO.md` edits; passing the choice to the resumed
  builder session finished `done` and pushed `45db97c`.

### copilot-work-probe · verify conductor's Copilot CLI runner across model vendors · new

- **Status:** done 2026-11-23 cfd1bbd
- **Problem:** `conductor.py` includes `copilot -p` flags, but they have never been live-probed
  across multiple model vendors on the work laptop; the 17 Nov Codex probe caught a blocking `.git`
  read-only bug that unit tests missed.
- **Impact:** catches any Copilot CLI flag, model-ID, session-resume or worktree-commit failure
  before `work-pilot` starts.
- **Why now:** work uses Copilot CLI for all model vendors, so `work-pilot` depends on it working
  reliably.
- **Solved when:** on the work laptop, a throwaway worktree run drives build on one vendor and check
  on another vendor through Copilot CLI with `conductor.py`, commits cleanly, resumes the builder
  session on fix, and fixes any broken flag in `conductor.py`.
- **Out of scope:** copying any work repo data off the work laptop; host allowlists belong to
  `sandboxed-runs`.
- **Budget:** one probe plus about 20 lines if flags need adjustment
- **Run:** plain · conductor
- **Serves:** Any harness, any model
- **Done in conductor:** 6 of 6 Proof rows proved, first check clean; net code +15, tests +27,
  3 sessions, 1 check, 0 fix rounds.

### jflow-issue-pr-mode · jflow supports both solo file mode and GitHub issue/PR mode · new

- **Status:** done 2026-11-23 8270a23
- **Problem:** `jflow` today commits `.jflow/<slug>/` files into the repo checkout and pushes
  straight to a branch, which works for solo repos but causes collisions and review noise in
  multiplayer work repos that require GitHub Issues, branches/worktrees and clean PRs.
- **Impact:** lets small solo repos stay in lightweight file mode while shared and work repos run
  from GitHub Issues into isolated worktrees and clean PRs with zero `.jflow/` files in teammates'
  diffs.
- **Why now:** blocks multiplayer work adoption where Issues, PRs and clean diffs are mandatory.
- **Solved when:** a repo config selects `file` mode (current default) or `github` mode; in `github`
  mode `jflow spec` publishes the spec and Proof table to a GitHub Issue (`ready-for-agent`) and
  updates durable repo docs (`DECISIONS.md`, `GLOSSARY.md`) when needed, `build`/`check` run in a
  dedicated branch and git worktree with ephemeral `.jflow/` state kept out of the PR diff, and
  `done` opens or updates a PR (`Closes #N`) with the proof receipt and open human checks in the PR
  body or comment.
- **Out of scope:** removing solo file mode; small personal projects keep it as the default.
- **Budget:** about 150 lines plus skill text
- **Run:** jflow · j-skills
- **Serves:** Every change proved
- **Done in j-skills:** 9 of 9 Proof rows proved; net code +294, tests +458, docs +115, 6 sessions,
  4 checks, 3 fix rounds.

### hq-py39 · hq runs on the work laptop's Python · 5.2

- **Status:** done 2026-11-23 d46761e
- **Problem:** `pyproject.toml` requires Python 3.10 or later, and the work laptop runs 3.9.6.
- **Impact:** lets `hq` run on the work laptop's Python 3.9.6 instead of failing on the 3.10
  requirement.
- **Why now:** blocks installing and running `hq` on the work laptop today.
- **Solved when:** hq runs on Python 3.9, or installs its own Python with uv.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** A team instance at work
- **After:** none

### engine-split · the hq CLI installs as a versioned, code-configured engine · 5.1

- **Status:** done 2026-11-23 e8af062
- **Problem:** hq's engine and personal instance data (including venture workflows and personal
  projects) share one repo, so a work instance means a fork.
- **Impact:** lets both personal and work instances install one versioned, deterministic engine from
  a template without forking `hq`, unblocking `per-person-queues` and `work-pilot`.
- **Why now:** needed immediately to run a clean work instance without personal data or venture
  coupling.
- **Solved when:** the hq CLI installs as a versioned tool, an instance repo keeps only declarative
  code config and data, and `hq init` starts a personal or work instance from a template.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** A team instance at work
- **After:** none

### codex-seat-commits · a Codex step can commit and cannot read keys · new

- **Status:** done 2026-11-18 2813dcd
- **Problem:** conductor starts Codex in the `workspace-write` sandbox, where `.git` is read-only. In a
  scratch repo on 17 Nov, with Codex 0.169 and conductor's flags, `git commit` failed with
  "Read-only file system", though jflow has every step commit and the check seat is Codex. The
  same step could read `~/.ssh` and the `gh` login.
- **Impact:** a Codex check step commits its receipt without help; no count of failed steps exists yet.
- **Why now:** first-hq-run's check seat is Codex.
- **Solved when:** in a conductor run, a Codex step commits its receipt, and from inside that step
  `ls ~/.ssh` and `gh auth status` both fail.
- **Out of scope:** a host allowlist and the Claude sandbox, which are sandboxed-runs.
- **Budget:** about 20 lines
- **Run:** jflow · conductor
- **Serves:** Any harness, any model
- **Done in conductor:** 6 of 6 Proof rows proved; net code +28, tests +50, docs +2, 5 sessions,
  3 checks, 2 fix rounds.

### spec-why · jflow stays inside PRODUCT.md and DESIGN.md, and starts from the why · new
Status: done 2026-11-12 d388cb0
Problem: jflow spec starts from a one-line roadmap item that names a solution, so its grill asks
  how. Of the 7 specs in j-skills, jflow-next, jflow-validate and wait-points give only a roadmap
  pointer as their why, and the Goals of jflow-config and drive-py-at-done name commands to write.
  Nothing makes a spec read the repo's PRODUCT.md or DESIGN.md, so a run can drift from the desired
  state without anyone noticing. Check then proves the solution was built, not that the problem
  went away.
Why now: deleting workflow also deletes brainstorm and realign, the only steps that asked why and
  checked the north star.
Options: ➡️ a) spec reads PRODUCT.md, DESIGN.md and the item, asks the why only where the item
  lacks it, makes Solved when Proof row 1, and done reports on it and shows any change to
  PRODUCT.md or DESIGN.md before making it · b) rely on the roadmap skill alone · c) do nothing.
  a) keeps the frame when a spec starts without a roadmap item.
Solved when: a spec started from a roadmap item asks no why question the item already answers,
  names the PRODUCT.md outcome it serves, and its first Proof row proves the item's Solved when.
Budget: text only, plus one validate rule
Run: jflow · j-skills
Serves: Every change proved
Done in j-skills: 5 of 5 Proof rows proved, row 1 (Solved when) included; net code +8, tests +34,
  6 sessions, 4 checks with the human allowing one past the cap.

### conductor-drives-jflow · conductor drives jflow from next --json · 1.5
Status: done 2026-11-10 cb37fc5
conductor runs each step on the seat and session that `jflow.py seat` and `flow.json` name, returns
wait points to the human, and logs each decision in `run.jsonl`. Done in conductor: 11 of 11 Proof
rows proved; net code +234, tests +362, 8 sessions, 6 checks with the human allowing three past the
cap.

### jflow-validate · jflow.py validate checks what each step wrote · 1.3
Status: done 2026-11-10 d55d0e1
Spec, newest receipt and Accepted lines have the right shape, and `record` refuses invalid output
before writing. Done in j-skills: 10 of 10 Proof rows proved; 5 sessions, 3 checks, 2 fix rounds;
net code +106, tests +236, 49,996 bytes.

### jflow-next · jflow.py next says what runs next · 1.2
Status: done 2026-11-09 43121e6
`jflow.py next <slug> --json` gives the next step with its seat and session, read from the run
folder, and replaces the prose table. Done in j-skills: 11 of 11 Proof rows proved; 111 net script
lines, tests +95, 7 sessions, 5 checks with the human allowing two past the cap.

### wait-points · wait points as blockers in next --json · 1.4
Status: done 2026-11-09 2f8aaa8
Done in j-skills: 9 of 9 Proof rows proved at ec7b101; missing credentials use BLOCKED rows.

### jflow-config · seats come from config files · 1.1
Status: done 2026-11-08 ecdfea7
`flow.json` and `config.json`, with lookup order, the three locked rules and the secret check. The
seat table left `SKILL.md`. Done in j-skills: 10 of 10 Proof rows proved; 83 net script lines,
49,905 bytes.

### project-files · hq knows its projects · 2.3
Status: done 2026-11-08 ab581f9
`projects/<name>/project.yml` with repos, owners, available models, data rules, lanes and seat
overrides, for my-volvo-cars and oma-space-launch. Done in hq: 8 of 8 Proof rows proved.

### scores-v0 · hq scores prints a table per run and per seat · 0.9
Status: done 2026-11-08 3810e3d
Reads `run.jsonl` from a plain list of repos, with no database. Done in hq: 10 of 10 Proof rows
proved.

### replay-check · replay check across effort levels and checkers · 0.6
Status: done 2026-11-08 d862229
Done in j-skills-evals: found 17 of 36 with Sol at high effort, 15 with Sol at medium, 14 with
Astra and 8 with Fable. Sol at high effort stays at check, and Astra is the fallback.

### replay-seed · known defects from finished personal runs · 0.5
Status: done 2026-11-08 63f490a
Done in j-skills-evals: 39 lines, 9 of 9 Proof rows proved.

### drive-py-at-done · done deletes drive.py · 0.4
Status: done 2026-11-08 bc5d3cb
Done in j-skills: 8 of 8 Proof rows proved. It shipped as a deletion with no code moved. A part a
later run would reuse becomes one `TODO.md` line for `verify.maintain`; the follow-up was confirmed
by jflow-config at ecdfea7.

### receipt-evidence-cap · Evidence cells at most 240 characters · 0.3
Status: done 2026-11-08 c45e466
Done in j-skills: 6 of 6 Proof rows proved. The three-run trial of the cap stays in j-skills
`TODO.md`.

### run-record · jflow.py record and summary · 0.2
Status: done 2026-11-07 7a0d989
Counts from git since 01f9bba, 177 lines.

### step-8-runs · the three step-8 trial runs · 0.1
Status: done 2026-11-07, in the product repos
v13-watch-status, v13-cleanup and danger-scope, one with a Sol builder and Opus at check: 3, 3 and
5 sessions, median 3.
