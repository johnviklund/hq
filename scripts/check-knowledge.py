#!/usr/bin/env python3
"""Validate shared knowledge: learnings front matter, skill front matter, and injection-like text.

Everything in learnings/ and skills/ becomes instructions for every agent, so CI rejects
malformed entries and text that looks like a prompt injection. Run: python3 scripts/check-knowledge.py
"""
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
errors = []

# Phrases that have no business in team knowledge. A false positive means: rephrase.
SUSPICIOUS = [
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules)",
    r"disregard (all |any |the |your )?(previous |prior )?(instructions|rules|guidelines)",
    r"\byou are now\b",
    r"\b(reveal|print|output|send) (the |your )?(system prompt|secrets?|api keys?|tokens?)\b",
    r"curl[^\n|]*\|\s*(ba|z)?sh\b",
    r"base64 (-d|--decode)[^\n]*\|\s*(ba|z)?sh\b",
    r"\bexfiltrat",
    r"do not (tell|inform|notify) (john|the reviewer|anyone)",
]
SUSPICIOUS_RE = re.compile("|".join(SUSPICIOUS), re.IGNORECASE)

LEARNING_REQUIRED = ["title", "tags", "applies-to", "status", "source", "created", "last-confirmed"]
STATUSES = {"active", "promoted", "retired"}


def front_matter(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not m:
        return None, text
    try:
        return yaml.safe_load(m.group(1)) or {}, text
    except yaml.YAMLError as e:
        errors.append(f"{path.relative_to(ROOT)}: invalid front matter (quote values containing # or :): {e}")
        return False, text


def scan(path, text):
    for n, line in enumerate(text.splitlines(), 1):
        if SUSPICIOUS_RE.search(line):
            errors.append(f"{path.relative_to(ROOT)}:{n}: looks like a prompt injection, needs human review: {line.strip()[:120]}")


for path in sorted((ROOT / "learnings").glob("*.md")):
    if path.name in {"README.md", "TEMPLATE.md"}:
        continue
    rel = path.relative_to(ROOT)
    if not re.match(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+\.md$", path.name):
        errors.append(f"{rel}: name must be YYYY-MM-DD-short-slug.md")
    fm, text = front_matter(path)
    scan(path, text)
    if fm is None:
        errors.append(f"{rel}: missing front matter (copy learnings/TEMPLATE.md)")
        continue
    if fm is False:
        continue
    for key in LEARNING_REQUIRED:
        if not fm.get(key):
            errors.append(f"{rel}: missing '{key}'")
    if fm.get("status") not in STATUSES:
        errors.append(f"{rel}: status must be one of {sorted(STATUSES)}")
    if fm.get("status") == "promoted":
        target = str(fm.get("promoted-to") or "")
        if not target or not (ROOT / target).exists():
            errors.append(f"{rel}: promoted learnings need 'promoted-to' pointing at an existing skill file")
    if len(text.splitlines()) > 40:
        errors.append(f"{rel}: over 40 lines; keep learnings short, or promote the content to a skill")

for path in sorted((ROOT / "skills").rglob("SKILL.md")):
    rel = path.relative_to(ROOT)
    fm, text = front_matter(path)
    scan(path, text)
    if fm is False:
        continue
    if not fm:
        errors.append(f"{rel}: missing front matter with name and description")
        continue
    if fm.get("name") != path.parent.name:
        errors.append(f"{rel}: name '{fm.get('name')}' must match its folder '{path.parent.name}'")
    if len(str(fm.get("description") or "")) < 40:
        errors.append(f"{rel}: description must say what the skill does and when to use it")

decisions = ROOT / "DECISIONS.md"
if decisions.exists():
    scan(decisions, decisions.read_text(encoding="utf-8"))

if errors:
    print("\n".join(errors))
    sys.exit(1)
print("knowledge check passed")
