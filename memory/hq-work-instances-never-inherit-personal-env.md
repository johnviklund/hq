# HQ restricts shared brain and code defaults to explicitly allowed instance types
Applies when: Work documents entered a personal database, personal code appeared in a work index, and a mistyped instance kind reopened access to inherited defaults.
Root cause: The original implementation shared defaults whenever kind differed from work. Multiple environment variables and sibling-directory discovery provided independent paths around that restriction.
Fix: Keep shared defaults limited to personal instances, legacy checkouts without hq.yml and contexts without an instance. Require explicit --brain and --code paths for work. Keep Jev opt-in for configured instances. Rebuild previously contaminated indexes with --reindex. The run accepted a remaining invalid --root fallback defect, so verify that case separately before relying on isolation.
Evidence: dream:jflow/hq/engine-split
Occurrences: 1 · Last confirmed: 2026-12-18 · Status: active
