# hq and jflow: target state and roadmap

The desired state of hq and jflow as a code factory for one developer, what exists today, the gaps, and a sequenced roadmap. Early development as of 6 Nov 2026.

Source page: [hq and jflow: target state and roadmap](https://cursor.com/canvas/store-3c88fedf-5600-444d-b92b-841d12ee9a45/ecf34f1d-e2d4-4f71-a37c-e64dfd9982ac)

Companion page: [Warp and other software factory research](https://cursor.com/canvas/store-3c88fedf-5600-444d-b92b-841d12ee9a45/4d6923a2-3985-4bbe-aff7-dfaadf43409f)

## Contents

- [Bottom line](#bottom-line)
- [Desired state](#desired-state)
- [Current state](#current-state)
- [The gap](#the-gap)
- [Zach's five factory tests](#zachs-five-factory-tests)
- [The roadmap](#the-roadmap)
- [What not to build](#what-not-to-build)
- [Open questions](#open-questions)
- [Sources](#sources)

## Bottom line

**Close the loop. Don't stand up a platform.**

hq and jflow are early, and that is the right scale for one developer. jflow is the workflow: a simpler replacement for the heavier `workflow` skill, with a proof checklist before the build and a check from another vendor. hq is the platform: rules, routing, evals and gates. The factory is not missing infrastructure. It is missing the front door, the scoreboard and the feedback path: a brainstorm or triage step, a way to see cost and performance of each run, a learning loop that writes those results back into skills and routing, and a light watch after something ships.

The detailed breakdown of Zach Lloyd's Warp stack, the interview, and StrongDM is on the companion page: [Warp and other software factory research](https://cursor.com/canvas/store-3c88fedf-5600-444d-b92b-841d12ee9a45/4d6923a2-3985-4bbe-aff7-dfaadf43409f)

## Desired state

When this works, a piece of work arrives and gets a short triage or brainstorm: ready to spec, needs thought, or park. Ready work goes through jflow: spec with a Proof table the builder cannot edit, one build session, a check from the other vendor, then done. Every run leaves numbers (sessions, usage-pool share, human minutes, first-check pass, defects, spec-to-done time) that flow into hq's scorecard. Those numbers change skills and routing. After something ships, a light monitor files follow-up work; it does not auto-fix or auto-release. hq and jflow share one model table. After the jflow trial, hq can launch a run instead of starting it only by hand. John still writes the Proof table and holds the `needs-john` gate on anything public or paid.

```mermaid
flowchart TD
  in["Work you want done"] --> tri{"Triage or brainstorm<br/>Add this"}
  tri -->|"ready"| spec["jflow spec<br/>Have: Proof table"]
  tri -->|"ambiguous"| park["Park"]
  spec --> build["jflow build<br/>Have"]
  build --> check["jflow check<br/>Have: other vendor"]
  check -->|"rework"| build
  check --> done["jflow done<br/>Have"]
  done --> mon["Monitor cost and quality<br/>Add this"]
  mon --> learn["Learn back into hq and jflow<br/>Strengthen this"]
  learn -.->|"skills and routing"| tri
```

The two human gates that stay: writing the Proof table before anyone builds, and stepping in when a check is blocked, unreachable, or at its cap.

## Current state

hq is the platform. jflow, in j-skills, is the workflow. The older `workflow` skill tried to do too much; jflow is the simplified version, four steps, still on trial. They are not wired together yet: hq pins j-skills 2.3.0 and installs verify, design, workflow, plain, retro and understand, not jflow. Models are set twice, in hq `routing.yml` and in jflow's own seat table. jflow is started by hand in product repos such as my-volvo-cars, not from hq issues.

jflow wins its trial only if a change takes a median of 3 or fewer agent sessions, against `workflow`'s 6.5 (`ROADMAP.md`, 5 Nov). The my-volvo-cars `software-update` run already shows the check working: the first review found two defects the proof checks had missed. That run used the older prove-plus-review layout, merged into one `check` step on 5 Nov.

## The gap

| Capability | Today | Gap |
| --- | --- | --- |
| A workflow you will finish | jflow (spec, build, check, done) replaced the heavier `workflow` skill and is on trial | Keep jflow |
| Triage or brainstorm | The human starts at `jflow spec` | Missing |
| Spec with an answer key | Proof table written with the human; the builder never edits it | Have |
| Build | One builder session, kept for every fix | Have |
| Independent check | Other vendor, at most 3 checks; already caught defects the proof missed | Have |
| Ship | `jflow done`: build, test, lint, then push | Have |
| Platform rules and evals | hq: `routing.yml`, CI rules, rubrics, labels, `needs-john` | Have |
| hq runs jflow | hq pins j-skills 2.3.0 without jflow; the pin predates jflow | Not wired |
| One model table | hq `routing.yml` and jflow's seat table both set models | Split |
| Cost and performance | Scorecard is defined and empty; a jflow trial can log sessions, usage, minutes and defects per run | Not collected |
| Learning loop | `retro` and `memory.compact` read `.jflow` runs by hand; hq gardening is not driven by those numbers | Weak |
| After-ship monitor | None | Missing |
| Own-data benchmark | Done runs already have a spec, a base commit and known defects | No replay yet |

Sources for the repo facts: j-skills at 9e55600 (5 Nov) and hq at 1e1df86 (31 Oct). The connection gap is expected at this stage. Moving the hq pin counts as a harness upgrade and has to go through hq evals.

## Zach's five factory tests

Zach's 6 Nov glossary says it is only a software factory if it passes five tests. They are useful as a checklist, not as a build order. The cloud-and-govern item is the one this roadmap deliberately skips at solo scale; the rest map onto work already planned. The full glossary is on the companion page: [Warp and other software factory research](https://cursor.com/canvas/store-3c88fedf-5600-444d-b92b-841d12ee9a45/4d6923a2-3985-4bbe-aff7-dfaadf43409f)

| Test | hq and jflow today | Stance |
| --- | --- | --- |
| Workflows defined in code, so they can be versioned, tested and improved | hq already holds routing, evals and gates; jflow is a versioned skill | Keep; strengthen through the learning loop |
| Runs in the cloud, so it can be governed and automated | Runs are local and started by hand | Skip at this scale |
| Can run different coding agents, to compare how they perform | The check uses another vendor; hq does not yet pick a harness the way it picks a model | Partial |
| Stores agent data for self-improvement | Each `.jflow/<slug>/` run keeps a spec, receipt and known defects | Partial |
| Measurable, testable and self-improving | The scorecard is defined and empty; `retro` is still manual | Main remaining work |

## The roadmap

Status as of 6 Nov 2026. Sequenced for one developer who is still proving jflow. Do the first phase while the trial is running; it does not depend on hq launching jflow.

- [x] jflow in use as the simplified workflow — on trial vs workflow at 6.5 sessions
- [x] Proof-before-build and a cross-vendor check
- [x] hq factory-as-code: routing, evals, gates
- [ ] Triage or brainstorm step before spec
- [ ] Every run writes cost and performance into the scorecard
- [ ] Those numbers change skills and routing
- [ ] A watch after something ships
- [ ] hq launches jflow after the trial, through evals
- [ ] One seat table shared by hq and jflow
- [ ] Replay past Proof tables when a model or check step changes

### 1. Add a thin triage or brainstorm step

Sit it in front of `jflow spec`. Classify the ask: ready to spec, needs a short brainstorm, or park. This is the front door, not a return to the old `workflow` skill.

### 2. Measure every run you already do

On each receipt, record sessions, share of the weekly usage pool, human minutes, first-check pass, defects the check found, and time from spec to done. Flow those rows into hq's empty scorecard. For a solo factory on subscriptions, pool share and cycle time replace dollars per PR.

### 3. Let the jflow trial finish, then wire it through hq

If the median stays at 3 or fewer sessions, open an eval issue to move the j-skills pin and add jflow to `skills/j-skills.yml`. Until then, keep running it by hand in the product repo.

### 4. Use one model table

Have hq generate jflow's seats from `routing.yml`, the same way the overlay already overrides `workflow`. Stop seating models in two places.

### 5. Close the learning loop

Point `retro` and hq gardening at the scorecard. When a check keeps finding the same class of miss, or a model keeps losing on cost or quality, the change is a diff to a skill or to `routing.yml`, reviewed like any other change.

### 6. Replay your own past runs

Each done `.jflow/<slug>/` folder is a tiny own-data benchmark: a spec, a base commit and known defects. When you change models or the check step, replay those checks and keep the result.

### 7. Watch what shipped, lightly

After `jflow done`, a monitor that files follow-up work when output regresses or looks off. It should not auto-fix or auto-release.

### 8. Spend extra review only where blast radius is high

Keep jflow's check on every run; save a deeper or second-family pass for auth, billing, migrations and similar. The Warp adversarial-review bench that supports this gate is on the companion page.

## What not to build

### Worth keeping

- A factory defined as versioned code that you can diff when the data says so
- Cycle time and cost per finished change as the north-star metrics
- An answer key written before the build, then checked by another vendor
- Work that enters where it already lives, GitHub and chat, not a factory portal
- Human gates on the spec and on anything public or paid

### Skip at this scale

- Durable cloud orchestration, pre-warmed sandboxes and a control plane
- Dollars per PR: the constraint is the shared subscription pool
- Going back to the heavier `workflow` skill
- A backlog autopilot that starts work you have not triaged
- Auto-release or error-to-fix before the scorecard has any rows

## Open questions

- Should triage live as a jflow step before spec, or as an hq route that decides whether a jflow run should start?
- Once the trial passes, should hq issues launch jflow runs, or should they stay hand-started in the product repo?
- Does the human-written Proof table replace a final human code review on low-risk changes, or only shrink it?

## Sources

- [Warp and other software factory research](https://cursor.com/canvas/store-3c88fedf-5600-444d-b92b-841d12ee9a45/4d6923a2-3985-4bbe-aff7-dfaadf43409f) — companion page, 6 Nov 2026
- [Coding agent glossary](https://x.com/zachlloydtweets/status/2118725953966715217) — x.com, 6 Nov 2026
- [j-skills: jflow SKILL.md](https://github.com/johnviklund/j-skills/blob/main/.github/skills/jflow/SKILL.md) — github.com, 5 Nov 2026
- [j-skills ROADMAP (jflow trial)](https://github.com/johnviklund/j-skills/blob/main/ROADMAP.md) — github.com, 5 Nov 2026
- [hq: j-skills pin](https://github.com/johnviklund/hq/blob/main/skills/j-skills.yml) — github.com, 31 Oct 2026
- [my-volvo-cars: software-update jflow run](https://github.com/johnviklund/my-volvo-cars/tree/main/.jflow/software-update) — github.com, 5 Nov 2026
