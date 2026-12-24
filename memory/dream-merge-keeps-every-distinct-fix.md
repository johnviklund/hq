# Preserve distinct fixes when Dream merges candidates
Applies when: The merged note cited both sources but lost the second fix.
Root cause: The merge treated matching topics and paths or similar titles and tags as proof that the claims were identical.
Fix: Keep every distinct candidate text in the merged note, numbered by candidate. Collapse only exact repeats. Test two candidates with the same topic and different fixes.
Evidence: dream:github/johnviklund/hq/issues/354#comment-7996513756
Occurrences: 1 · Last confirmed: 2026-12-24 · Status: active
