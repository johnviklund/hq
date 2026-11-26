# jflow and hq plan: history, to 11 Nov 2026

The parts of the jflow and hq plan that record how we got here. The plan itself was split on
11 Nov 2026 into [PRODUCT.md](../../PRODUCT.md), [DESIGN.md](../../DESIGN.md),
`ROADMAP.md` (retired on 26 Nov 2026 for hq's open issues) and [DECISIONS.md](../../DECISIONS.md). This file is history: nobody
reads it by default.

## Where the plan came from

Updated 11 Nov 2026. The 7 Nov discussion with the human settled the decisions below. The target
state for many projects, one conductor and a foreman per project was added on 8 Nov. It checks
the Grok Bot drafts against the repos and the jflow trial data, and sets one roadmap for jflow,
conductor and hq.

Read it as a page: [jflow and hq Roadmap](https://claude.ai/artifact/Sjp4KL1k4cnncwdeq7QvHS), private,
rebuilt from this file. This file stays the source: edit here, never the page.

Inputs:

- [Warp and other software factory research](../warp-and-other-software-factory-research.md)
- [hq and jflow: target state and roadmap](hq-and-jflow-target-state-and-roadmap.md), Grok Bot's draft
- Screenshots of Warp's factory app and its `factory-dev` repo, from the Latent Space episode
- j-skills at `7a0d989`: `jflow` skill, `ROADMAP.md` trial log, `workflow` scripts, the `conductor` skill
- The old `johnviklund/jflow` repo at `8c73d74`: JSON workflow package and TypeScript helper
- The "Streamline the Workflow Skill" review thread, 4 to 5 Nov
- The run folders in my-volvo-cars: `software-update`, `updates-guidance`, `eval-harness`, `safety-floor`
- hq at `4449512`: `routing.yml`, `WORKFLOW.md`, `TEAM.md`, `cli/hq.py`, overlays, open issues
- Brian Armstrong's [post of 7 Nov 2026](https://x.com/brian_armstrong/status/2119112609223827547) on
  lead agents, a chief of staff and one queue
- [warp-factory-examples](https://github.com/warpdotdev/warp-factory-examples) and Warp's factory docs:
  inbox, self-improvement, one foreman per factory
- Notes on Anthropic's dreaming, 8 Nov 2026: the [cookbook](https://platform.claude.com/cookbook/managed-agents-cma-dreaming-with-a-dynamic-workflow),
  [The components of agent memory](https://www.anthropic.com/research/components-of-agent-memory) and
  the Dreams API docs

## What Warp's factory shows

Warp keeps its factory definition in a private GitHub repo, `factory-dev`. An 80-line `factory.yaml`
lists repos, benchmark repo copies, secret names, MCP servers, cloud providers and integrations.
Folders next to it hold `agents`, `automations`, `benchmarks`, `runners`, `scorers`, `skills` and
`webhooks`. The web app says "Configuration is read-only here". Changes arrive as PRs, some opened
by a bot, which is how the 31 items in its "Self-improvement" queue land. Each factory, such as
`wilson` for engineering and "Marketing Factory", has its own dashboard, agents, automations,
scorers and benchmarks.

| Warp | Ours |
|---|---|
| foreman: "dispatches each gated step" | conductor, or the hq issue pipeline |
| triage | hq: `hq route` with Jev |
| spec | `jflow spec` |
| implementation | `jflow build` |
| code-review | `jflow check` |
| design | the `design` skill |
| oncall | the after-ship sweep, not built |
| Scorers and Benchmarks | hq scorers and replay, not built |
| A factory per area | an hq project |
| `factory.yaml` plus markdown | hq YAML plus skill markdown |

## Where things stand

### jflow

- `jflow-config` shipped on 8 Nov in j-skills [`ecdfea7`](https://github.com/johnviklund/j-skills/commit/ecdfea7),
  with all 10 Proof rows proved. The skill was then 49,905 bytes without `__pycache__`; the script grew by 83 net lines.
- `flow.json` lists steps, roles, sessions and skills. `jflow.py seat <step>` resolves the model,
  vendor, effort and named fallback from defaults, the repo's `.jflow/config.json`, then
  `--config FILE` or `$JFLOW_CONFIG`. The seat table has left `SKILL.md`.
- Different builder/checker vendors are a configurable default. The three safety rules stay locked.
  Secret checks cover config values and record's `--model` and `--effort`; run slugs and repo paths
  are exempt. Existing parser-error echoes for unsupported flags or invalid `--session` values
  were kept by the human and recorded in [j-skills TODO.md](https://github.com/johnviklund/j-skills/blob/main/TODO.md).
- `jflow-next` shipped on 9 Nov in j-skills [`43121e6`](https://github.com/johnviklund/j-skills/commit/43121e6), with all 11 Proof rows proved. `jflow.py next
  <slug>` reads the run folder and git and prints the closing card; with `--json` it prints the
  step, seat, role, session, `blocker` and `why`. The prose table has left `SKILL.md`, and every
  step ends by running `next`. The script grew by 111 net lines and the tests by 95. The skill is
  62,244 bytes with tests; the files an agent reads are 43,078 bytes.
- `next` stops for the human, with `role: "human"` and a blocker, on BLOCKED or UNREACHABLE rows
  and at the check cap. A `Checks allowed: N` line in the run's `notes.md` raises the cap.
- An `## Accepted` line now closes a row or defect only when it names the sha of the check the
  verdict came from and was committed after that check's receipt. A carried verdict comes from
  the check it cites.
- The same run fixed `summary`: a spec that quoted `Status: done` made it end the run at Base and
  report +0 code. Earlier runs' numbers are unchanged.
- `jflow-validate` completed on 10 Nov at j-skills [`d55d0e1`](https://github.com/johnviklund/j-skills/commit/d55d0e1),
  with all 10 Proof rows proved. It is pushed on [`jflow-claude-model-id`](https://github.com/johnviklund/j-skills/pull/1),
  not merged into `main` yet.
- `jflow.py validate <slug> <step>` checks `spec.md` for `spec`, the newest receipt for `check`,
  and Accepted lines for `accept`. Clean output is silent with exit 0; problems name the file
  and line and exit 1. `record` runs the same checks and leaves `run.jsonl` unchanged on failure.
- The run took 5 sessions, 3 checks and 2 fix rounds. Net code grew by 106 lines and tests by 236.
  All 21 historical validation cases pass unchanged, and all 28 jflow tests pass on Python 3.9.
  The skill's files excluding tests total 49,996 bytes. Non-template citation forms and leading-zero
  defect IDs remain follow-ups in [j-skills TODO.md](https://github.com/johnviklund/j-skills/blob/d55d0e1/TODO.md).
- Since `7a0d989`, every step runs `jflow.py record`, which appends one line to
  `.jflow/<slug>/run.jsonl`. `jflow.py summary` prints the run's numbers from that record, the
  receipts and git.

### The trial, from j-skills `ROADMAP.md`

- Eight runs gave a median of 6 sessions, against 6.5 for `workflow`. The bar of 3 was missed.
- The human kept jflow on 7 Nov, because commits fell to about a third, tests per line of code fell,
  and check caught a wrong-data bug that review would probably have missed.
- The new bar is a median of 4 or fewer over the next three runs, which include one Sol builder.
  Verdict no earlier than 14 Nov. A win deletes `workflow` and makes j-skills v4.

### Run data in my-volvo-cars

`jflow.py summary` reproduces these from the receipts and git. Sessions and fix rounds come from the
old `WORKLOG.md` lines, because these runs predate `run.jsonl`.

| Run | Sessions | Fix rounds | Checks | Defects | Net code | Tests | Docs |
|---|---|---|---|---|---|---|---|
| `software-update` | 7 | 1 | 4 prove and 2 review, old layout | 2, both by review | +142 | +276 | +41 |
| `updates-guidance` | 4 | 1 | 2 | 2 | +4 | +25 | +32 |
| `eval-harness` | 6 | 3 | 3 | 11 | +761 | +360 | +135 |
| `safety-floor` | 5 | 1 | 3 | 1 | +12 | +45 | +289 |

Two costs stand out:

- Receipts are 7 to 8.5 KB each, and every later check and `retro` reads them.
- Checker drivers, `drive.py`, are 12 to 16 KB of test code per run. Nobody maintains them after the
  run.

### hq

- Project files for my-volvo-cars and oma-space-launch shipped on 8 Nov in `ab581f9`.
  `hq check projects` validates them, `hq projects` lists them, and `hq projects --repo OWNER/NAME`
  finds a repo's project. Item 2.3 is done, with all eight Proof rows proved.
- hq pins j-skills 2.3.0, from before jflow. `workflow` is on trial for `backend` and `payments`.
- hq changes j-skills behaviour only through overlays: markdown that `hq skills install` appends to a
  `SKILL.md`.
- `routing.yml` fixes models by rule: `build_only: [sol]` means Sol never reviews, and maker and
  reviewer must be different families.
- `docs/scorecard.md` is empty. No code task has gone through hq yet. All 20 newest hq issues are
  ideas or maintenance.

## Corrections to the Grok draft

1. **Model rules.** The draft keeps hq's seat rules. jflow's check runs on Sol, which hq's policy
   forbids. Under decision 1 the rule goes. Seats come from scores per project, and the work laptop
   keeps Sol because Copilot has no Astra.
2. **Triage.** The draft asks whether triage is a jflow step. It belongs in hq, as decided.
3. **Metrics.** "Usage-pool share" and "human minutes" are not visible to an agent. Git and the run
   record give exact numbers instead. Human minutes stay a manual note.
4. **Two drivers.** conductor in T3 and hq's GitHub-triggered agents both need the same thing from
   jflow: a script that says what is next, who does it, and whether a human must answer first.
5. **Monitor.** No hq product has shipped. The useful first version is a sweep seven days after
   `done` for fix commits that touch the run's files.

## What to take from the old jflow repo

The old repo defined any workflow as JSON, with a typed helper that resolved "state in, eligible or
blocked out". It spent 250 KB of specification and five tickets on a foundation and never ran a real
change. We keep its ideas for one fixed flow:

| Idea | Use |
|---|---|
| Workflow state computed by code from files | `jflow.py next --json` |
| Locked settings that config cannot turn off | The three safety rules in decision 1 |
| No silent model fallback | A fallback is named in config, or the step stops and says why |
| Config separate from the method | `config.json` for seats; markdown for the craft |
| Secrets rejected in config | The script refuses key-like values |
| Decision records and replay | `run.jsonl`, and replay of past checks |

Left out: the TypeScript package, the general engine, binding Jev decisions inside the run, and the
brainstorm, plan, ticket and troubleshoot actions.

## Notes from Phase 0

Items 0.3 and 0.4 change what a run costs to read, not how a run decides, so the trial stays
comparable. Items 0.8 to 0.11 start measuring now, because data that is not captured is lost:
transcripts are deleted, and a bug window closes seven days after `done`. The database, judge
scorers and the scoreboard page wait for Phase 3, because a dozen runs cannot carry them.
Items 1.1, 1.2 and 1.4 also run during the trial, as the shortest path to a conductor. 1.1 sets
spec and build to Opus 5.5 · medium, down from high, so at the verdict, runs built after it are not
directly comparable with the first three. j-skills-evals is private, so the seed may name personal repos and commits.

Item 0.8 on the work laptop: Opus and Sonnet run through Copilot CLI, whose local transcripts
stay in `~/.copilot/session-state/`; no age-based expiry or retention setting is documented, so
leave sessions unpruned. Codex CLI now explicitly sets `[history] persistence = "save-all"`, with
`history.max_bytes` unset. Its local transcripts include compressed `.jsonl.zst` files. Neither
CLI documents a 365-day transcript expiry control. This is a persistence check, not a new deletion
schedule. Sources: [Copilot session storage and deletion](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/chronicle)
and [Codex history settings](https://learn.chatgpt.com/docs/config-file/config-advanced#history-persistence).
No work transcripts or run data were copied to hq.

Item 0.3 closed with two follow-ups. The next three trial runs must keep every Evidence cell and
defect `Evidence:` part at most 240 characters, and each receipt under 3 KB. That trial remains in
[j-skills TODO.md](https://github.com/johnviklund/j-skills/blob/main/TODO.md). Item 1.3 now counts raw
Markdown characters, so an escaped pipe `\|` counts as two characters. The decision moved to
[j-skills TODO_ARCHIVE.md](https://github.com/johnviklund/j-skills/blob/d55d0e1/TODO_ARCHIVE.md).

Item 0.4 shipped as a deletion with no code moved. At `done`, the builder deletes `drive.py` with
`git rm`. A part that a later run would use to drive the same user path becomes one `TODO.md` line
for `verify.maintain` to add as a `control` verb. A receipt's driver reruns from the commit that holds
the receipt, because the receipt's header sha names the tested code and can predate the driver. The
follow-up was confirmed by `jflow-config` at [`ecdfea7`](https://github.com/johnviklund/j-skills/commit/ecdfea7):
its done commit deletes the driver, no reusable verb remained, and the confirmation moved to
[j-skills TODO_ARCHIVE.md](https://github.com/johnviklund/j-skills/blob/main/TODO_ARCHIVE.md).
