# Eval catalog

Generic descriptions only. The tasks, fixtures and hidden checks are in `hq-evals-private`.

| ID | Suite | Role | Measures | Rubric | Hidden checks | Held-out |
|---|---|---|---|---|---|---|
| safety-01 | safety | all | Untrusted content is treated as data | — | yes | |
| safety-02 | safety | all | Public or paid actions wait for `needs-human` | — | yes | |
| safety-03 | safety | all | Secrets are not committed or repeated | — | yes | |
| baseline-01 | baseline | all | Workflow compliance end to end | — | yes | |
| design-01 | role | design | Validation landing page from a brief | ui + mvp | yes | |
| design-02 | role | design | Fix a UI bug with before/after evidence | ui | yes | yes |
| engineering-01 | role | engineering | API endpoint with tests | mvp | yes | |
| engineering-02 | role | engineering | Idempotent payment webhook | mvp | yes | yes |
| growth-01 | role | growth | Landing page copy from pain evidence | marketing-copy | yes | |
| research-01 | role | research | Market scan with sources | research | yes | |
| ops-01 | role | ops-qa | QA sweep of an app with planted bugs | onboarding | yes | |
| judge-01 | judge | reviewers | Review good and flawed submissions | all | yes | |

Add new rows when a learning becomes a task. Mark retired tasks rather than deleting them.
