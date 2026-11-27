---
name: ops-and-onboarding
description: Operating hq businesses — deploy checks, monitoring, uptime, link checks — and building and testing user onboarding flows to the standard in rubrics/onboarding.md. Use for ops, QA and onboarding tasks, and when reviewing them.
---

# Ops and onboarding

## Ops
- Every live business has: uptime monitoring on the main URL and the signup/checkout path, error alerting, and a weekly link check.
- Test that alerts actually fire (evidence: the alert output) when setting them up.
- Incidents: comment on a `status:doing` issue in the business repo with timeline, cause, fix. Anything customer-facing → `needs-human`.

## Onboarding
Target: pass [rubrics/onboarding.md](../../../rubrics/onboarding.md).
- Walk the flow as a brand-new user in a clean browser profile, on mobile and desktop. Time it.
- Screenshot every step (numbered), including error states.
- Confirm each step's analytics event fires. Evidence: the event visible in the analytics tool.
- Remove every step that isn't strictly needed to reach first value.

## QA sweep (before any launch)
Signup, login, password reset, payment in test mode, cancel, the empty state of every main screen, 390px and 1440px. File one issue per bug with screenshots.
