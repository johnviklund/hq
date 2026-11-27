---
criteria: {ttv: Time to first value, steps: Steps, clarity: Clarity, recovery: Failure recovery, activation: Activation tracked, followup: Follow-up, evidence: Evidence}
pass: {min_all: 3, min: {evidence: 5, activation: 4}}
---
<!-- Front matter is read by the hq CLI: `hq review` computes the verdict from it. Keep it in sync with the table. -->
# Onboarding rubric (1–5 per criterion)
Covers the path from signup to the user's first real result ("first value").

| Criterion | 1 | 3 | 5 |
|---|---|---|---|
| Time to first value | >15 min or unclear | 5–15 min | <5 min, measured |
| Steps | Many steps, several optional ones forced | Some friction | Only the steps that are strictly needed |
| Clarity | User can't tell what to do next | Next step is findable | Each screen has one obvious next step |
| Failure recovery | Errors dead-end the user | Errors are shown | Errors explain the fix and keep entered data |
| Activation tracked | No events | Signup tracked | Each step and first value tracked as analytics events |
| Follow-up | None | Welcome email | Welcome plus a nudge for users who stall (drafts gated by `needs-human`) |
| Evidence | None | Some screenshots | Screenshot or recording of every step, plus the analytics events firing |

**Pass:** every criterion ≥ 3, Evidence = 5, Activation tracked ≥ 4.
