#!/usr/bin/env python3
"""Check benchmarks/seed.jsonl against the source repos.

Runs the seed's mechanical Proof rows: fields (1), commits on origin/main (2), the answer key
at found_at (3), found_at against the receipt header (6, jflow lines), one clean line per
defect-free run (7) and no work data (8). Prints the line counts per run for rows 4 and 5,
which a person compares with the receipts and reviews.

Usage: check_seed.py [--work DIR] [--seed FILE]   (DIR holds the source repos; default: ~/Work, then ~)
Exits 1 when any check fails.
"""
import argparse
import collections
import json
import os
import re
import socket
import subprocess
import sys

SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed.jsonl")
FIELDS = ["id", "repo", "run", "source", "base", "found_at", "found_by", "kind", "where",
          "defect", "cleared_at"]
SOURCES = {"jflow", "workflow-review"}
KINDS = {"static", "live", "clean"}
# The personal repos the seed may draw from. Any other repo, a work repo above all, is refused.
REPOS = {"private/vehicle-app", "johnviklund/j-skills", "johnviklund/oma-space-launch"}
SEED_CUTOFF = "2026-11-08T12:39:51+01:00"  # when the seed was last written
FORBIDDEN = re.compile(r"/home/|/Users/|~/|[\w.+-]+@[\w-]+\.\w+",
                       re.IGNORECASE)


def git(path, *args):
    return subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)


def find_repo(repo, roots):
    if repo == "private/vehicle-app":
        local = os.path.join(os.path.dirname(SEED), "..", ".hq", "vehicle-app")
        if os.path.isdir(os.path.join(local, ".git")):
            return os.path.realpath(local)
    name = repo.split("/")[-1]
    for root in roots:
        if os.path.isdir(os.path.join(root, name, ".git")):
            return os.path.join(root, name)
    return None


def parse(text):
    """(line, None) or (None, why it is not JSON)."""
    try:
        return json.loads(text), None
    except ValueError as exc:
        return None, f"not JSON: {exc}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", action="append")
    parser.add_argument("--seed", default=SEED)
    args = parser.parse_args()
    roots = args.work or [os.path.expanduser("~/Work"), os.path.expanduser("~")]
    failures = []

    def fail(row, line_id, message):
        failures.append(f"row {row} · {line_id}: {message}")

    with open(args.seed, encoding="utf-8") as f:
        raw = f.read()
    lines = []
    for number, text in enumerate(raw.splitlines(), 1):
        line, error = parse(text)
        if error:
            fail(1, f"line {number}", error)
        else:
            lines.append(line)
    for line in lines:
        # A work repo's line is refused before any clone is looked for: work data never enters the seed.
        if line.get("repo") not in REPOS:
            fail(8, line.get("id"), f"repo {line.get('repo')!r} is not one of the seed's personal repos")
        elif FORBIDDEN.search(json.dumps(line)):
            fail(8, line.get("id"), f"work repo or personal data in a line from {line.get('repo')!r}")
        if list(line) != FIELDS:
            fail(1, line.get("id"), f"fields {list(line)}")
        if line.get("source") not in SOURCES or line.get("kind") not in KINDS:
            fail(1, line.get("id"), f"source {line.get('source')!r}, kind {line.get('kind')!r}")
    if failures:
        print("\n".join("FAIL " + failure for failure in failures))
        return 1

    forbidden = re.compile(FORBIDDEN.pattern + "|" + re.escape(socket.gethostname()), re.IGNORECASE)
    with open(os.path.join(os.path.dirname(SEED), "README.md"), encoding="utf-8") as f:
        readme = f.read()
    for name, text in (("seed.jsonl", raw), ("README.md", readme)):
        for match in forbidden.finditer(text):
            fail(8, name, f"work data {match.group(0)!r}")

    ids = collections.Counter(line.get("id") for line in lines)
    for line_id, count in ids.items():
        if count > 1:
            fail(1, line_id, f"id used {count} times")

    paths = {}
    for line in lines:
        repo = line["repo"]
        if repo not in paths:
            paths[repo] = find_repo(repo, roots)
            if paths[repo] is None:
                fail(2, line["id"], f"no clone of {repo} under {roots}")
            elif git(paths[repo], "fetch", "-q", "origin").returncode:
                fail(2, line["id"], f"cannot fetch {repo}")
        path = paths[repo]
        if path is None:
            continue
        for key in ("base", "found_at", "cleared_at"):
            sha = line[key]
            if sha is None and key == "cleared_at":
                continue
            if git(path, "merge-base", "--is-ancestor", f"{sha}^{{commit}}", "origin/main").returncode:
                fail(2, line["id"], f"{key} {sha} is not on origin/main")
        if git(path, "merge-base", "--is-ancestor", line["base"], line["found_at"]).returncode:
            fail(2, line["id"], "base is not an ancestor of found_at")
        folder = ".jflow" if line["source"] == "jflow" else ".workflow"
        key = "spec.md" if line["source"] == "jflow" else "plan.md"
        if git(path, "cat-file", "-e", f"{line['found_at']}:{folder}/{line['run']}/{key}").returncode:
            fail(3, line["id"], f"no {folder}/{line['run']}/{key} at found_at")
        match = re.match(r"(check|review|prove)-(\d+) ", line["found_by"])
        if line["source"] == "jflow" and match:
            receipt = f".jflow/{line['run']}/receipts/{match.group(1)}-{match.group(2)}.md"
            header = git(path, "show", f"origin/main:{receipt}").stdout.split("\n", 1)[0]
            header_sha = re.search(r"@ ([0-9a-f]{7,40})", header)
            if not header_sha or not (header_sha.group(1).startswith(line["found_at"])
                                      or line["found_at"].startswith(header_sha.group(1))):
                fail(6, line["id"], f"found_at {line['found_at']} differs from {receipt} header")

    runs = collections.defaultdict(collections.Counter)
    for line in lines:
        runs[(line["repo"], line["run"], line["source"])][line["kind"]] += 1
    for (repo, run, source), kinds in sorted(runs.items()):
        if kinds["clean"] and (kinds["clean"] > 1 or len(kinds) > 1):
            fail(7, run, "a clean run needs exactly one clean line and no defect")
        path = paths.get(repo)
        if path:
            folder = ".jflow" if source == "jflow" else ".workflow"
            key = "spec.md" if source == "jflow" else "plan.md"
            text = git(path, "show", f"origin/main:{folder}/{run}/{key}").stdout
            if not re.search(r"^Status:\s+done", text, re.MULTILINE):
                fail(7, run, "run is not done on origin/main")
        print(f"{repo.split('/')[-1]:18} {source:16} {run:24} "
              + " ".join(f"{k} {v}" for k, v in sorted(kinds.items())))

    for repo, path in paths.items():
        if path is None:
            continue
        folders = [(".jflow", "spec.md", "jflow")]
        if repo == "private/vehicle-app":
            folders.append((".workflow", "plan.md", "workflow-review"))
        # The seed covers runs finished by SEED_CUTOFF; later runs join it only in a seed update.
        ref = git(path, "rev-list", "-1", f"--before={SEED_CUTOFF}", "origin/main").stdout.strip()
        for folder, key, source in folders if ref else []:
            names = git(path, "ls-tree", "-r", "--name-only", ref, folder).stdout.split()
            for name in names:
                parts = name.split("/")
                if len(parts) != 3 or parts[2] != key:
                    continue
                text = git(path, "show", f"{ref}:{name}").stdout
                if re.search(r"^Status:\s+done", text, re.MULTILINE) and (repo, parts[1], source) not in runs:
                    fail(7, parts[1], f"finished {source} run in {repo} has no line")

    for failure in failures:
        print("FAIL", failure)
    groups = {(line["run"], line["found_at"][:7]) for line in lines}
    print(f"{len(lines)} lines across {len(groups)} groups, {len(failures)} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
