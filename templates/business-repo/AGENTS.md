# <business> — agent guide

Read this first on every task. Process: `hq/WORKFLOW.md`. Skills: `hq/skills/`.

## What this business is
- **Customer:** <who pays>
- **Problem:** <the pain, in their words>
- **Offer and price:** <what, how much>
- **Idea issue:** <link>

## Stage and metrics
See [METRICS.md](METRICS.md). Current stage: <validate | mvp | mkt | onb | grow>

## Stack
- Hosting and preview deploys: <provider>
- App: <framework>
- Data: <database>
- Payments: <provider> (test mode until John approves)
- Analytics: <tool> — events listed in METRICS.md

## Commands
| Task | Command |
|---|---|
| Install | `npm ci` |
| Dev | `npm run dev` |
| Test | `npm test` |
| Serve for CI screenshots | `npm run start:ci` |
| Screenshots locally | `node scripts/screenshots.mjs --base-url http://localhost:3000 --out shots` |
| Deploy | CI only, on merge to `main` |
| Rollback | <command> |

## Design system
- Colors (tokens): <…>
- Type scale: <…>
- Spacing scale: <…>
- Components: <…>
- References: <links>

## Brand voice
<3 adjectives, words we use, words we avoid>

## Known pitfalls
The most relevant learnings for this business, newest first. Keep this to about 10 links. The rest are found by `hq learn search`.
- <link to hq-brain/wiki/lessons/…> — <one line>

## Decisions
Non-obvious choices go in [DECISIONS.md](DECISIONS.md).
