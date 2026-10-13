#!/usr/bin/env bash
# Search active learnings by keyword(s). Matches title, tags and body; all keywords must match.
# Usage: scripts/learnings.sh stripe webhook      (add --all to include promoted and retired)
set -euo pipefail
dir="$(cd "$(dirname "$0")/../learnings" && pwd)"
all=no
if [ "${1:-}" = "--all" ]; then all=yes; shift; fi
[ $# -gt 0 ] || { echo "usage: $0 [--all] <keyword>..." >&2; exit 2; }

files=$(find "$dir" -name '20*.md' | sort -r)
for kw in "$@"; do
  files=$(printf '%s\n' "$files" | xargs -r grep -lis -- "$kw" || true)
done
for f in $files; do
  status=$(sed -n 's/^status:[[:space:]]*\([a-z]*\).*/\1/p' "$f" | head -1)
  [ "$all" = yes ] || [ "$status" = active ] || [ "$status" = promoted ] || continue
  title=$(sed -n 's/^title:[[:space:]]*//p' "$f" | head -1)
  promoted=$(sed -n 's/^promoted-to:[[:space:]]*"\{0,1\}\([^"]*\)"\{0,1\}/\1/p' "$f" | head -1)
  printf '%-9s %s\n          %s%s\n' "[$status]" "$title" "learnings/$(basename "$f")" "${promoted:+  → $promoted}"
done
