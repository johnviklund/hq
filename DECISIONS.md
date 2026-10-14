# Decisions (team-wide)

Newest first. Decisions about one business go in that business's repo. Change a decision with a new entry that links the old one; don't edit history.

## 2026-10-14 — OpenAI models: GPT-6.x only
- **By:** John
- **What:** no agent runs a GPT-5.x model (Sol, Terra, Luna, 5.5). Enforced by `model_policy` in routing.yml.

## 2026-10-14 — Seats: models, machines and billing per member
- **By:** John
- **What:** Claude Code runs Opus 5.5 (Haiku 5.5 helpers) on Claude Max. Codex and OpenClaw run Astra (`gpt-6-astra`) on ChatGPT Pro. Hermes Agent runs Sonnet 5.5 on an Anthropic API key and curates the wiki. Grok Bot picks its own Grok model on xAI's hosted VM. Hermes and OpenClaw share a dedicated laptop.
- **Why:** two $100-tier subscriptions cover the heavy work; maker and reviewer stay in different model families (`hq check routing`). Onboarding is now reviewed by Hermes, and infra and QA by Claude Code, because Codex and OpenClaw are both OpenAI.
- **See:** TEAM.md "Seats", [routing.yml](routing.yml)

## 2026-10-14 — Jev makes narrow typed decisions inside hq, never work or reviews
- **By:** John
- **Why:** it is cheap, fast and returns calibrated confidence, which fits "code over instructions". Code acts only above a confidence threshold and falls back to an agent or John. It never sees hq-evals-private.

## 2026-10-14 — The hq brain is git plus a local search index, not a server
- **By:** John
- **Why:** Grok Bot runs on an xAI-hosted VM that can't join Tailscale, and a laptop-only brain disappears when the laptop is off. Git is the source of truth everyone can reach; each machine builds its own SQLite index. Sources follow the LLM-wiki pattern: immutable raw text, a curated wiki, an index and a log.
- **Alternatives considered:** brain hosted on the dedicated laptop behind Tailscale; may return later as an optional semantic-search server.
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
