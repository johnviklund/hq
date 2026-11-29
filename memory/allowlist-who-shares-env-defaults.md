# Allow shared defaults only for explicitly eligible instance kinds
Applies when: Work data reached a personal index through a sibling default or an inherited HQ_BRAIN. Inherited HQ_CODE_DIRS also let a work index read personal code. A misspelled instance kind reopened the same boundary.
Root cause: Default inheritance was enabled for every kind except the exact string work.
Fix: Use one predicate to allow inheritance for personal instances, legacy checkouts without instance configuration, and standalone use. Require explicit brain and code paths for other configured kinds. Reject an invalid explicit root before writing.
Evidence: dream:jflow/hq/engine-split
Occurrences: 1 · Last confirmed: 2026-11-29 · Status: active
