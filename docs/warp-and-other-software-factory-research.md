# Warp and other software factory research

A detailed breakdown of Zach Lloyd's software factory at Warp, the Latent Space interview, and StrongDM's contrasting approach. Research as of 6 Nov 2026.

Source page: [Warp and other software factory research](https://cursor.com/canvas/store-3c88fedf-5600-444d-b92b-841d12ee9a45/4d6923a2-3985-4bbe-aff7-dfaadf43409f)

Companion page: [hq and jflow: target state and roadmap](https://cursor.com/canvas/store-3c88fedf-5600-444d-b92b-841d12ee9a45/ecf34f1d-e2d4-4f71-a37c-e64dfd9982ac)

## Contents

- [Bottom line](#bottom-line)
- [Who and what](#who-and-what)
- [What counts as a factory](#what-counts-as-a-factory)
- [The factory stack](#the-factory-stack)
- [The work loop](#the-work-loop)
- [How he builds one](#how-he-builds-one)
- [The interview](#the-interview)
- [What not to copy blindly](#what-not-to-copy-blindly)
- [Another approach: StrongDM](#another-approach-strongdm)
- [Companion page](#companion-page)
- [Sources](#sources)

## Bottom line

**Define the factory as code, store every trace, and measure on your own past tasks.**

Zach's core idea is a shared, code-defined cloud agent system, "the same way engineers agree on CI". The goal is a factory that is closed-loop, measurable and self-improving, explicitly "not to get to full automation (not today)". In the interview he also says a full factory platform is overkill below about 5 to 10 engineers, and that subscriptions are the cheap path for a small team. Buy the tools to do the measurement; don't buy any one model or harness.

Labels on this page: primary means Zach's or Warp's own words. Secondary means other Warp staff or third parties. Inference means my reading, not his claim. This page is the research file. The hq and jflow target state and roadmap are on [hq and jflow: target state and roadmap](https://cursor.com/canvas/store-3c88fedf-5600-444d-b92b-841d12ee9a45/ecf34f1d-e2d4-4f71-a37c-e64dfd9982ac)

## Who and what

Zach Lloyd is the founder and CEO of Warp. Since mid-2026 his theme has been "software engineering is becoming factory engineering". He sells Warp Factories (closed beta since 18 Aug 2026), so read the stack as a vendor's view. He himself warns that people tweeting their tool is best have a vested interest.

> Centralizing your system of agents into one place to build software. This means going from custom coding setups on everyone's machines to a single definition in code that runs in the cloud. The same way engineers agree on CI, we should agree on how agents are run.
>
> — Zach Lloyd on X, 2 Nov 2026 (primary)

<!-- Separate quotations. -->

> Buy the tools to do the measurement, don't buy any one model or harness.
>
> — Zach Lloyd on X, 3 Nov 2026 (primary)

## What counts as a factory

On 6 Nov 2026 Zach posted a glossary so these words stop sliding around. The five tests below are what he says you need before something is a software factory, rather than a string of prompts. [Coding agent glossary](https://x.com/zachlloydtweets/status/2118725953966715217)

| Term | What it is | Examples he gave |
| --- | --- | --- |
| Coding agent | The thing you prompt directly: one context window, a system prompt and tool definitions | Claude Code, OpenCode, Pi, Cursor Agent, Warp Agent |
| Cloud coding agent | A coding agent that runs in a cloud sandbox, often entered through Slack or Jira | Devin, Cursor Cloud Agents |
| Cloud coding agent automation | A trigger that invokes a cloud coding agent with a prompt | Devin automations, Cursor automations; his example is a Sentry event that tries to fix the crash |
| Software factory | A code-defined closed loop of those cloud workflows, plus the infrastructure to measure, improve and secure them at scale | Warp Factories; also what he says Uber and Stripe build internally, and what platform teams ask for |

> It's only a "software factory" imo if it's headless infrastructure
>
> — Zach Lloyd on X, 6 Nov 2026 (primary)

1. All agent workflows are defined in code so they can be versioned, tested and self-improved
2. It runs in the cloud, otherwise you cannot govern it or automate around it
3. It can run different coding agents: the factory is a higher layer than any one agent, so you can test how each performs
4. It stores all of the agent data for use in self-improvement
5. It is measurable, testable and self-improving

He says many products marketed as factories are only prompts chained across local or cloud coding agents, and he agrees with critics who call that marketing. The interesting work, in his view, is what platform teams want: more productivity at lower cost, through headless infrastructure rather than a chain of chats.

## The factory stack

| Layer | What it holds (primary: The Factory Stack, 5 Sep) |
| --- | --- |
| 1. Factory as code | `factory.yaml` plus markdown: prompts, skills, MCPs, model routing, runners, repos, automations, integrations, scorers. "Terraform for factories." |
| 2. Data and context | Internal MCPs/CLIs with RBAC, memories, full agent traces with cost and time, audit logs, versioned skills |
| 3. Compute | Fast remote sandboxes that can pause and resume, computer and browser use, Linux/Mac/Windows. Pluggable and self-hostable. |
| 4. Inference | Any model and any harness (Claude Code, Codex, Pi, open-weight), routing you can tune |
| 5. Improvement | Metrics, LLM-as-judge scorers, hermetic replay, own-data benchmarks, self-improvement agents |
| 6. Orchestration | Durable control plane: launch, track, recover, crons, subagents, steering, cloud-to-local handoff |
| 7. Access | Slack/Teams, Linear/Jira, GitHub, factory MCP, API. "Headless infrastructure", not a web portal. |

Inference: compute, orchestration and access are the layers Warp sells. The layers he says every org must build itself are skills, MCPs and context.

## The work loop

```mermaid
flowchart TD
  in["Work item<br/>Slack, tracker, alert, monitor agent"] --> tri["Triage agent<br/>reproduce and classify"]
  tri --> d{"Automatable?"}
  d -->|"yes"| impl["Implementation agent"]
  d -->|"needs spec"| spec["Spec agent + human spec review"]
  d -->|"ambiguous"| park["Ask human or park"]
  spec --> impl
  impl --> rev["Code-review agent"]
  rev --> ver["Verification agent<br/>computer use"]
  ver --> hum["Human reviews code + verification"]
  hum -->|"rework"| impl
  hum --> ship["CI/CD and ship"]
  ship --> mon["Monitor agent files new issues"]
```

Primary source: the crawl, walk, run post (15 Sep). The two human gates, spec review and the final code plus verification review, are the actual safety model.

## How he builds one

1. **Crawl: point automations.** Trigger then agent: issue repro, PR review, Sentry fix, self-healing CI, changelogs, visual QA, simple bugs.
2. **Walk: one full loop on a simple surface.** Warp's marketing site is about 75% automated end to end. Don't start with a backlog autopilot ("slop cannon", 21 Oct).
3. **Run: harder repos.** Model routing, security, a PR pile-up and verification become the bottlenecks.
4. **Everyone does factory engineering.** Engineers improve skills, models and context, and own factory cost and ROI (23 Oct).
5. **Measure the right things.** Cost per PR and cycle time from conversation start to merge. Not lines of code, not tokens (22 Oct).

**Cost per PR $80 to $20** (primary) — Self-reported, with 40% higher throughput and a lower revert rate (28 Oct). The interview also says $15 to $20. Not audited.

**Adversarial code review: +140% cost for +7.5% quality** (primary) — About $12 versus about $5 per review, and 71% versus 66% correctness. "So, probably not, although maybe for really impt changes" (6 Nov).

**About 30% of Warp tasks automated** (primary) — As of 18 Aug.

## The interview

Latent Space with swyx, "The 2026 Software Factory Infra Stack", published 3 Nov 2026, about 35 minutes: [YouTube](https://www.youtube.com/watch?v=LL0YmIyBKSU). The notes below come from YouTube's automatic captions; where a caption was garbled I used the matching wording from Zach's own posts. YouTube chapters: 00:00 Intro; 00:53 AIE CODE; 01:31 Zach and factories; 04:30 Define factory in code; 07:34 Slack to PR; 08:41 Measure cost, throughput and quality; 14:32 Agents improving the factory; 16:10 Benchmark your own tasks; 23:59 $80 to $15 to 20 per PR; 27:03 Who needs factories?; 33:23 Product versus factory engineers.

| Time | Topic | Notes |
| --- | --- | --- |
| 02:35 | Definition | An agentic system in the cloud with defined agent roles and some autonomy, "very measurable, very closed loop". |
| 04:22 | One factory per product surface | Each factory has its own repos, skills, MCPs and a workflow that mirrors what the team already does, all in YAML. |
| 05:40 | Two personas | Product engineers put work in through Slack, Linear, GitHub, API or MCP. Platform and DevX teams tune the factory. |
| 08:45 | Automation metric | For every merged PR, how many times a human had to touch it. Cost can be sliced by person, automation and SDLC stage. |
| 10:31 | Scorers | An LLM judge retroactively grades stored runs, for example for redundant tests. Each scorer has a judge model, a prompt and a sampling rate to control cost. |
| 14:52 | Self-improvement | Agents found 54 triage failures that a subagent would have fixed and opened a PR against the factory definition. Replaying runs to validate a suggestion is not built yet. |
| 17:31 | Own-data benchmark | One model was 95% correct at about $6 per task, another 93% at about $2. The result feeds model or harness routing. Captions garble the model names. |
| 24:01 | $80 to $15 to 20 per PR | Opus was used where it wasn't needed, the triage model was too strong, and there were too many subagents. |
| 25:18 | Access | About 60% of Warp's factory work starts in Slack. A developer can also write a spec locally and submit it. |
| 27:01 | Who it's for | "If you're like a few people… this is overkill. Don't do this. Use the Claude Code sub or the Codex sub." He puts the floor at roughly 5 to 10 engineers. |
| 31:00 | Subscriptions versus API | swyx says API is 5 to 50 times more expensive than subs. Zach agrees subs are cheapest for small teams but don't scale. |

## What not to copy blindly

### Copy

- Factory definition as versioned code that agents can propose diffs to
- Cost per merged unit and cycle time as the north-star metrics
- Measure before adding agents, review rounds or subagents
- Work enters where it already lives (GitHub, chat), not through a factory web portal
- Two human gates: spec review, and a final review of code plus verification

### Don't copy blindly

- Durable cloud orchestration and pre-warmed sandboxes: built for a team platform
- Treating Warp's own cost-per-PR figures as transferable; they are self-reported and not audited
- Assuming adversarial review is always worth it: Warp's own bench was about 140% more cost for about 7.5% better quality
- Starting with a backlog autopilot ("slop cannon") instead of one full loop on a simple surface
- Coding-only metrics if the factory also covers validate, marketing or revenue work

## Another approach: StrongDM

StrongDM's factory (6 Feb 2026, [factory.strongdm.ai](https://factory.strongdm.ai/)) takes the opposite stance: code is neither written nor reviewed by humans. Validation uses end-to-end scenarios kept outside the repo, so agents can't game them, an LLM-scored "satisfaction" rate, and behavioral clones of Okta, Jira, Slack and Google services. The holdout-eval idea is useful. The no-human-review rule is the contrast with Zach, who keeps two human gates.

## Companion page

The hq and jflow target state, current gaps, and sequenced solo-developer roadmap are on a separate page, so this file can stay the research record: [hq and jflow: target state and roadmap](https://cursor.com/canvas/store-3c88fedf-5600-444d-b92b-841d12ee9a45/ecf34f1d-e2d4-4f71-a37c-e64dfd9982ac)

## Sources

- [The Factory Stack](https://www.warp.dev/blog/the-factory-stack) — warp.dev, 5 Sep 2026
- [Don't vibe code your software factory](https://www.warp.dev/blog/build-production-software-factory) — warp.dev, 4 Nov 2026
- [Adopting the software factory model: crawl, walk, run](https://www.warp.dev/blog/adopting-the-software-factory-model-crawl-walk-run) — warp.dev, 15 Sep 2026
- [Introducing Warp Factories](https://www.warp.dev/blog/open-infrastructure-for-building-a-software-factory) — warp.dev, 18 Aug 2026
- [Latent Space: The 2026 Software Factory Infra Stack](https://www.youtube.com/watch?v=LL0YmIyBKSU) — YouTube, 3 Nov 2026
- [Definition post](https://x.com/zachlloydtweets/status/2117270515715043690) — x.com, 2 Nov 2026
- [Me Bench: benchmark on your own data](https://x.com/zachlloydtweets/status/2117995298165580153) — x.com, 4 Nov 2026
- [One home for agent conversations](https://x.com/zachlloydtweets/status/2117738605531808210) — x.com, 3 Nov 2026
- [Coding agent glossary](https://x.com/zachlloydtweets/status/2118725953966715217) — x.com, 6 Nov 2026
- [Adversarial review benchmark](https://x.com/zachlloydtweets/status/2118519684387512450) — x.com, 6 Nov 2026
- [Good vs bad factory metrics](https://x.com/zachlloydtweets/status/2113405050903237103) — x.com, 22 Oct 2026
- [StrongDM Software Factory (comparison)](https://factory.strongdm.ai/) — strongdm.ai, 6 Feb 2026
