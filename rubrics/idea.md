---
criteria: {pain: Market pain, effort: Effort for agents, ttr: Time to first revenue, ceiling: Revenue ceiling, risk: Legal and platform risk, autonomy: How fully agents can run it}
pass: {weights: {pain: 5, effort: 3, ttr: 4, ceiling: 3, risk: 3, autonomy: 2}, min_total: 65, min_all: 2, min: {risk: 3}}
---
<!-- Front matter is read by the hq CLI: `hq review` computes the verdict from it. Keep it in sync with the table. -->
# Idea rubric
Each panelist scores **independently** on a 1–5 scale. Weight × score, max 100.

| Criterion | Wt | 1 | 3 | 5 |
|---|---|---|---|---|
| Market pain, with evidence | 5 | No evidence beyond a hunch | A few forum or review complaints | Many recurring complaints and people already paying for workarounds (links) |
| Effort for agents | 3 | Months, custom infra | 2–4 weeks | MVP in ≤1 week on standard tools |
| Time to first revenue | 4 | >3 months | 1–3 months | <2 weeks |
| Revenue ceiling | 3 | <$500/mo | ~$5k/mo | >$20k/mo plausible |
| Legal and platform risk (5 = low) | 3 | Regulated, or depends on ToS-grey scraping | Some platform dependency | Clean, with no single-platform risk |
| How fully agents can run it | 2 | Needs a human daily | Weekly human touch | Agents end to end; John only gates |

**Score** = Σ(wt × score), max 100.
**Pass:** average across panelists ≥ **65**, no criterion averaging below 2, and legal/platform risk ≥ 3. John picks from the passing ideas.

Panel comment format: `SCORE pain:x effort:x ttr:x ceiling:x risk:x autonomy:x total:NN — one-line reason`
