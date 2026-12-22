# Enforce current factory ownership throughout session indexing
Applies when: One factory could read another factory's sessions, and cached results survived conflicting ownership metadata.
Root cause: Queries filtered only by repository, while unchanged exports and cached rows skipped ownership verification.
Fix: Filter search and read queries by both scope_factory and scope_git. Revalidate trusted ownership metadata on unchanged exports and cached rows, then purge or update stale entries.
Evidence: dream:github/johnviklund/hq/issues/311#comment-7894193355, dream:github/johnviklund/hq/issues/311#comment-7894192928
Occurrences: 1 · Last confirmed: 2026-12-22 · Status: active
