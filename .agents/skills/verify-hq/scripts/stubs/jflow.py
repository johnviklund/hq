#!/usr/bin/env python3
"""Minimal offline jflow.py stub for `verify-hq` `control up` / `control ui` pre-dispatch capability probes."""
import hashlib
import json
import sys
from pathlib import Path

argv = sys.argv[1:]
if argv[:1] == ["seat"]:
    print(json.dumps({"model": "stub-model", "vendor": "anthropic", "effort": "high", "fallback": None}))
    sys.exit(0)
if argv[:1] == ["next"] and "--json" in argv and "--meta" in argv:
    repo = Path(argv[argv.index("--repo") + 1]) if "--repo" in argv else Path.cwd()
    slug = argv[1] if len(argv) > 1 else "probe"
    spec = repo / ".jflow" / slug / "spec.md"
    digest = hashlib.sha256(spec.read_bytes()).hexdigest() if spec.is_file() else hashlib.sha256(b"stub").hexdigest()
    print(json.dumps({"schema_version": 1, "slug": slug, "step": "build", "meta": {"spec_sha256": digest}}))
    sys.exit(0)
print(f"verify-hq jflow stub: unsupported args {argv}", file=sys.stderr)
sys.exit(1)
