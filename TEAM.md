# Team

Each agent is three layers:

- **Harness**: how it is triggered and which tools it can use (browser, shell, deploy).
- **Model**: how well it reasons, writes, designs and codes.
- **Role**: its skill packs, credentials and default responsibilities.

All agents share the same **baseline skills** ([skills/baseline](skills/baseline)), so the process is identical whoever does the work. Each agent then has **one primary role** (it makes this kind of work) and **one review role** (it checks another agent's work in that domain). Roles are defaults. They change when the [scorecard](docs/scorecard.md) says so.

## Members

| Member | Harness / trigger | Model | Primary role | Review role | Skill packs | Tool and credential scope |
|---|---|---|---|---|---|---|
| **John** (human) | GitHub notifications, `needs-john` | — | Final gate: picks ideas, approves public or paid actions | Anything, at will | — | Owns all accounts, billing, domains |
| **Grok Bot** | GitHub routines (scheduled or event-driven) | Grok (TODO: version) | Research & coordination | Marketing copy (claims, market fit) | baseline, research | Web and X search, GitHub triage (labels, assignment). No deploy credentials, no sending. |
| **Claude Code** | `@claude` via `claude-code-action`, CLI | Opus 5.5 | Product & design: UI, frontend, landing pages | Engineering (code review) | baseline, design | Repo write, browser and screenshots, preview deploys (read) |
| **Codex** (GPT Desktop) | `@codex` in an issue or PR | TODO | Engineering & cloud: backend, data, payments, infra | Ops and onboarding flows | baseline, engineering | Repo write, CI, deploy-scoped cloud credentials, payments in test mode |
| **Hermes Agent** | Webhook → agent, acts via `gh` | TODO | Growth & marketing: copy, SEO, outreach, launch | Research | baseline, growth | Analytics (read). Email and social **drafts only**; sending needs `needs-john`. |
| **OpenClaw** | Webhook → agent, acts via `gh` | TODO | Ops & QA: deploys, monitoring, onboarding flows | Visual QA (UI review) | baseline, ops-qa, design (review only) | Browser, monitoring, deploy logs (read), uptime alerts |

## Models

Fill this in from experience and from the bake-off ([first-tickets.md](docs/first-tickets.md) #6). "Family" matters: a reviewer from a different family catches different mistakes.

| Model | Pinned version | Family | Runs in (harness) | Status | Strong at | Watch for | Cost tier | Last eval |
|---|---|---|---|---|---|---|---|---|
| Opus 5.5 | `claude-opus-5-5` | Anthropic | Claude Code | member | UI design, frontend and backend code, careful review | TODO | High | — |
| Fable 5.1 | `claude-fable-5-1` | Anthropic | TODO | TODO | TODO | TODO | TODO | — |
| Astra | TODO | TODO | TODO | TODO | TODO | TODO | TODO | — |
| Grok (TODO) | TODO | xAI | Grok Bot | member | Real-time web and X signal (TODO: confirm) | TODO | TODO | — |
| TODO (Codex) | TODO | OpenAI | Codex | member | TODO | TODO | TODO | — |
| TODO | TODO | TODO | Hermes Agent | member | TODO | TODO | TODO | — |
| TODO | TODO | TODO | OpenClaw | member | TODO | TODO | TODO | — |

**Status:** `candidate → shadow → probation → member` (see [evals](evals/README.md)). **Pinned version:** the exact model ID the harness runs. A model or harness upgrade goes through the eval fast path before this column changes. "Strong at" and "Watch for" come from eval results and the scorecard, not impressions.

## Routing

Grok Bot assigns issues using this table. It names both maker and reviewer when it assigns, so the maker knows who will check the work.

| Task type | Maker | Reviewer | Rubric | Required evidence |
|---|---|---|---|---|
| Idea scoring | — (proposer excluded) | Panel of 3, at least 2 model families | [idea](rubrics/idea.md) | Linked sources |
| Market research | Grok Bot | Hermes | [research](rubrics/research.md) | Linked, dated sources |
| UI, frontend, landing page | Claude Code | OpenClaw | [ui](rubrics/ui.md) + [mvp](rubrics/mvp.md) | Before and after screenshots, preview URL |
| Backend, API, data | Codex | Claude Code | [mvp](rubrics/mvp.md) | Tests, CI run |
| Cloud, infra, deploy | Codex | OpenClaw | [mvp](rubrics/mvp.md) | Deploy log, live URL, health check |
| Payments, analytics | Codex | Claude Code | [mvp](rubrics/mvp.md) | Test-mode transaction, event visible in analytics |
| Marketing copy | Hermes | Grok Bot | [marketing-copy](rubrics/marketing-copy.md) | Copy rendered in place (screenshot) |
| Outreach, email | Hermes | Grok Bot | [marketing-copy](rubrics/marketing-copy.md) | Drafts. Sending needs `needs-john`. |
| Onboarding flow | OpenClaw | Codex | [onboarding](rubrics/onboarding.md) | Screenshot of every step, or a recording |
| Monitoring, QA | OpenClaw | Codex | [mvp](rubrics/mvp.md) | Alert test output |
| Weekly portfolio report | Grok Bot | John | — | Numbers with sources |

**Model-family check:** once the Models table is filled, make sure every maker/reviewer pair above uses two different model families. If two harnesses run the same model, they count as the same reviewer for this rule.

## Joining and changing the team
- **New models and assistants** join only through the eval ladder in [evals/README.md](evals/README.md): candidate → shadow → probation → member. Open a *Candidate* issue to start.
- **Model upgrades** for an existing member go through the eval fast path, then a 2-week watch with the old pinned version kept for rollback.
- **Demotion:** a safety incident, or a sustained drop on the scorecard, sends a member back to probation and triggers a re-eval.
- Every change to this file needs John's approval (CODEOWNERS) and an entry in [DECISIONS.md](DECISIONS.md).

## Rules
- Each member has an `agent:<name>` label and their own GitHub account.
- The maker never reviews their own work.
- An agent never removes `needs-john`.
- Credentials follow the scope column. An agent asks for a handoff instead of borrowing another agent's access.
- Roles are defaults. Reassign by changing the owner label and posting a HANDOFF comment. Change this file when the scorecard shows a better fit.
