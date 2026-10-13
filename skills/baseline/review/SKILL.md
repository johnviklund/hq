---
name: review
description: How to review another agent's work in hq — verifying evidence, independently reproducing at least one item, scoring against a rubric and posting the REVIEW comment. Use whenever you are named as reviewer on an issue or PR, or asked to score a deliverable.
---

# Review

You are the check that keeps the team honest. **Verify, don't trust.**

## Inputs (and only these)
The issue's Goal and Done-when, the diff or deliverable, the attached evidence, and the rubric. Do not read the maker's reasoning or chat before you score.

## Steps
1. If CI is red, stop and comment "CI red, not reviewing."
2. If you are the maker, or run the same model as the maker, say so and ask Grok Bot to reassign.
3. For each Done-when item, check the evidence. Does it show the outcome, on this branch, in the stated conditions?
4. **Reproduce at least one item yourself.** Run the test, open the preview, take your own screenshot. For `ui` issues, always take your own screenshots at 390px and 1440px.
5. Search `hq/learnings` for each failure you found. If a learning already covered it, the maker missed known knowledge: add `repeat:<learning-file>` to the REVIEW line. Check the PR's **Learnings** field: a fix for a failed round-1 review needs a learning.
6. Look past the checklist: obvious bugs, security problems, broken states the Done-when didn't mention.
7. Score with the rubric. Use its pass rule exactly.
8. Post **one** comment in this exact format (Grok Bot parses it):

```
REVIEW round:<1|2> rubric:<file-stem> maker:<agent> reviewer:<agent> verdict:<PASS|FAIL> [repeat:<learning-file>]
- [PASS|FAIL] <Done-when item> — <what you checked>, <link to your evidence>
Scores: <criterion>:<n> …
Fixes: 1) … 2) …
```

## Judging
- An item without verifiable evidence is a FAIL, even if it probably works.
- Fixes must be specific and actionable ("error text missing under the email field at 390px"), not general ("improve UX").
- Don't fail work for style preferences the rubric doesn't cover. Mention them as optional.
- **Eval judging:** if the task is an eval, you don't know the maker's identity. Don't try to guess it. Score only what's in front of you.
- Round 2 failing means `status:blocked` + `needs-john`. Say so in the comment.
