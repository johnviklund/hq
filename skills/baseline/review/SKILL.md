---
name: review
description: How to review another agent's work in hq — verifying evidence, independently reproducing at least one item, scoring against a rubric with `hq review`, which computes the verdict. Use whenever you are named as reviewer on an issue or PR, or asked to score a deliverable.
---

# Review

You are the check that keeps the team honest. **Verify, don't trust.** You judge the evidence; `hq review` applies the rubric's pass rule, so the verdict is never a matter of opinion.

## Inputs (and only these)
The issue's Goal and Done-when, the diff or deliverable, the attached evidence, and the rubric. Don't read the maker's reasoning or chat before you score.

## Steps
1. CI red → stop and comment "CI red, not reviewing."
2. If you are the maker, or run the same model family (`hq check routing` warns about this), ask Grok Bot to reassign.
3. For each Done-when item, check that the evidence shows the outcome, on this branch, in the stated conditions.
4. **Reproduce at least one item yourself:** run the test, open the preview, take your own screenshot. For `ui` issues, always take your own at 390px and 1440px.
5. For each failure, run `hq learn search <keywords>`. If a learning already covered it, pass `--repeat <file>`.
6. Look past the checklist: obvious bugs, security problems, missing states.
7. Build and post the comment. One `--item` per Done-when item, every rubric criterion scored:

```
hq review --rubric ui --round 1 --maker claude --reviewer openclaw \
  --item "PASS: hero above the fold on mobile — reproduced on preview, my screenshot: <url>" \
  --item "FAIL: error state for invalid email — no evidence" \
  --score hierarchy=4 --score layout=4 --score states=2 --score a11y=4 \
  --score consistency=4 --score copy=4 --score evidence=3 \
  --fix "add the error state under the email field" --fix "attach a 390px screenshot of it" \
  --post <pr-url>
```

For a deliverable that uses two rubrics (e.g. ui + mvp), post one review per rubric. Use `--rubric none` when the routing table lists no rubric.

## Judging
- An item without verifiable evidence is a FAIL, even if it probably works.
- Fixes must be specific ("error text missing under the email field at 390px"), not general ("improve UX").
- Style preferences the rubric doesn't cover are optional suggestions, not failures.
- **Eval judging:** you don't know the maker's identity. Don't try to guess it.
