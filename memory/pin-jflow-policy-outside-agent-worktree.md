# Keep mandatory JFlow policy outside the agent's worktree
Applies when: The different_vendors rule could change after HQ approved the launch.
Root cause: JFlow rereads settings at every step, and HQ assumed the top configuration layer was outside the agent's control without checking its location.
Fix: Resolve the top configuration layer's real path, including symlinks. When it lies inside the worktree, have prepare_launch supply Conductor with HQ's own configuration copy containing the required rule.
Evidence: dream:github/johnviklund/hq/issues/368#comment-8204261876, dream:github/johnviklund/hq/issues/368#comment-8203399046
Occurrences: 1 · Last confirmed: 2026-12-30 · Status: active
