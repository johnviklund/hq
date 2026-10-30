# Decisions (team-wide)

Newest first. Decisions about one business go in that business's repo. Change a decision with a new entry that links the old one; don't edit history.

## 2026-10-29 — hq uses j-skills as a pinned user, with overlays, and feeds fixes back upstream
- **By:** John
- **What:** hq installs six j-skills skills (verify, design, workflow, plain, retro, understand) at the release pinned in [skills/j-skills.yml](skills/j-skills.yml), with `hq skills install`. hq changes how a skill behaves only through overlays in [overlays/j-skills/](overlays/j-skills/README.md), which take effect when their hq PR merges. A fix that would help any j-skills user is also opened as an ordinary PR on j-skills, worded without hq's names; hq never waits for it. Moving the pin is a harness upgrade and goes through evals. New task type `improve` carries these changes.
- **Why:** j-skills is open source and John uses it on other projects, so hq's needs must not change it directly, yet hq's real work is the best source of improvements for it. Pin plus overlays lets hq move at its own pace and keeps j-skills' dependency on hq at zero.
- **Alternatives considered:** a fork of j-skills that hq agents auto-merge into (drifts, and John merges two histories by hand); giving hq agents merge rights on j-skills (its changelog is what outside users trust); tracking j-skills `main` (John's in-progress work would break hq).
- **See:** [skills/README.md](skills/README.md), WORKFLOW.md §11

## 2026-10-14 — Grok Bot: chat interface, signals and copy; gate and upkeep move into code
- **By:** John (from Grok Bot's review of the repo)
- **What:** Grok Bot sends John `needs-john` decision cards in chat, sweeps X and news into hq-brain daily (task type `signal`), may open idea issues (max 3 a week) and now writes marketing copy (Hermes reviews). John decides with `/approve` or `/reject` on GitHub; the `needs-john` workflow (`hq gate`) accepts only the owner and restores the label if anyone else removes it. Monthly gardening and the scorecard run as the `maintenance` workflow, and Hermes acts on its issue.
- **Why:** play to Grok Bot's real-time X and web strength and John's chat habit, without letting a relay agent hold the approval. Hermes builds with Sol, a coding model, so copy fits Grok Bot better.
- **Alternatives considered:** Grok Bot relaying John's chat answers back to GitHub; rejected because a tricked or compromised relay could approve paid or public actions.

## 2026-10-14 — Seats: a build model and a plan/review model per member, subscriptions only
- **By:** John
- **What:** Claude Code builds with Opus 5.5 and plans and reviews with Fable 5.1 (Sonnet and Haiku as helpers), on Claude Max, on mac-mini-old, mac-air-old and John's machines. Codex, Hermes and OpenClaw build with Sol (`gpt-6.1-sol`) and plan and review with Astra (`gpt-6-astra`), on ChatGPT Pro; Hermes and OpenClaw run on mac-air-old. Grok Bot picks its own Grok model on xAI's hosted VM.
- **Rules (enforced by `hq check routing`):** OpenAI models are GPT-6.x only; Sol never plans or reviews; maker and reviewer are always different model families.
- **Why:** no API billing (too expensive), so Anthropic models run only inside Claude Code. Sol is a strong, cheap builder but not a planner or reviewer; Fable and Astra are. With three OpenAI members, Claude Code reviews all their code (onboarding, infra, QA, backend, payments), and OpenClaw reviews Claude's UI.
- **See:** TEAM.md "Seats", [routing.yml](routing.yml)

## 2026-10-14 — Jev makes narrow typed decisions inside hq, never work or reviews
- **By:** John
- **Why:** it is cheap, fast and returns calibrated confidence, which fits "code over instructions". Code acts only above a confidence threshold and falls back to an agent or John. It never sees hq-evals-private.

## 2026-10-14 — The hq brain is git plus a local search index, not a server
- **By:** John
- **Why:** Grok Bot runs on an xAI-hosted VM that can't join Tailscale, and a laptop-only brain disappears when the laptop is off. Git is the source of truth everyone can reach; each machine builds its own SQLite index. Sources follow the LLM-wiki pattern: immutable raw text, a curated wiki, an index and a log.
- **Alternatives considered:** brain hosted on mac-air-old behind Tailscale; may return later as an optional semantic-search server.
- **See:** [hq-brain](https://github.com/johnviklund/hq-brain)

## 2026-10-13 — New models and members join only through evals
- **By:** John
- **Why:** models are released every 3–4 weeks, and impressions are unreliable. Every candidate passes the safety and baseline suites and is compared to the incumbent on the same tasks before doing real work.
- **See:** [evals/README.md](evals/README.md)

## 2026-10-13 — Team knowledge lives in hq git, not in harness memory
- **By:** John
- **Why:** each harness's memory is private and unreviewed. Learnings, decisions and skills in `hq` are shared, reviewed and versioned.
- **See:** [learnings/README.md](learnings/README.md), WORKFLOW.md §11

## 2026-10-13 — Shared baseline skills plus one primary role per agent
- **By:** John
- **Why:** identical generalists collide and blur accountability; model-only differences ignore what skills and tools add. A coordinator routes work by a table that the scorecard updates.
- **Alternatives considered:** all agents identical and self-selecting tasks.

## 2026-10-13 — Nothing is done without evidence verified by a different agent
- **By:** John
- **Why:** reviewers need something to judge. Every Done-when item names its evidence; UI work needs before and after screenshots; the reviewer reproduces at least one item.
