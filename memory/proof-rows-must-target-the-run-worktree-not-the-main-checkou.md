# Target Proof rows at a worktree containing the revision under review
Applies when: The row remained blocked through four checks and was accepted unproved after equivalent worktree checks passed.
Root cause: Conductor built the branch in a linked worktree while the named checkout stayed on main.
Fix: Write revision-specific Proof rows against the run worktree or a detached worktree at the revision under review.
Evidence: dream:github/johnviklund/hq/issues/283#comment-7639813732, dream:decisions/hq/decisions.jsonl#answer_3087ffd8c930b0e9, dream:sessions/antigravity/e465c6f8-5617-46eb-b06c-5e55e108d8dc.jsonl
Occurrences: 1 · Last confirmed: 2026-12-12 · Status: active
