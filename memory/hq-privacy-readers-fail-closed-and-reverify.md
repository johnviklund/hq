# Recheck current membership, visibility and audience on every HQ read
Applies when: Removed repositories and sources that became private or unknown remained visible in scores, decisions and web views. Failed audience lookups still allowed anonymous counts.
Root cause: Readers trusted cached privacy metadata, bypassed empty membership lists, read tracked decisions directly or treated unresolved destinations as public.
Fix: Restrict membership to current hq.yml repositories and the root's own origin. Reverify indexed rows, route tracked decisions through privacy.filter_tracked_decisions and resolve audiences for private and internal sources. Refuse output, including anonymous counts, when required visibility or audience checks fail.
Evidence: dream:github/johnviklund/hq/issues/326#comment-7876585989, dream:github/johnviklund/hq/issues/326#comment-7876585669, dream:github/johnviklund/hq/issues/326#comment-7876421517, dream:github/johnviklund/hq/issues/326#comment-7876420383, dream:github/johnviklund/hq/issues/326#comment-7876420097
Occurrences: 1 · Last confirmed: 2026-12-20 · Status: active
