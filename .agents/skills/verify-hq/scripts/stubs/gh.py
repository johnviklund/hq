"""A stand-in for the gh CLI, first on the PATH `control up` gives `hq web`: it answers the `gh api`, `gh pr`,
`gh issue`, and `gh workflow` calls hq web makes from the seed file $VERIFY_HQ_GH_SEED and logs every call to
$VERIFY_HQ_GH_LOG. It never reaches GitHub.

Seed: {"login": "tester", "issues": {"owner/repo": [issue, ...]}, "pulls": {...}, "comments": {...}, "workflows": {...}}.
A scenario may rewrite the seed while the server runs, to change state mid-session."""
from __future__ import annotations

import json
import os
import sys
from urllib.parse import parse_qsl

VALUED = {"-X", "--method", "-f", "-F", "--field", "--raw-field", "-H", "--header", "-q", "--jq", "-t", "--template"}
args = sys.argv[1:]
with open(os.environ["VERIFY_HQ_GH_LOG"], "a") as out:
    out.write(json.dumps(args) + "\n")
if not args:
    sys.exit("gh stub: missing command")
with open(os.environ["VERIFY_HQ_GH_SEED"]) as f:
    seed = json.load(f)


def save_seed():
    with open(os.environ["VERIFY_HQ_GH_SEED"], "w") as out:
        json.dump(seed, out, indent=1)


def flag_value(flag: str) -> str | None:
    for i, a in enumerate(args):
        if a == flag and i + 1 < len(args):
            return args[i + 1]
    return None


def answer(value):
    print(json.dumps([value] if "--slurp" in args else value))
    sys.exit(0)


fail_all = seed.get("fail")
if fail_all:
    sys.exit(str(fail_all))
fail_cmds = seed.get("fail_commands") or {}
cmd_key = " ".join(args[:2]) if len(args) >= 2 else args[0]
if cmd_key in fail_cmds:
    sys.exit(str(fail_cmds[cmd_key]))
if args[0] in fail_cmds:
    sys.exit(str(fail_cmds[args[0]]))

if args[0] == "pr" and len(args) >= 3:
    sub, target = args[1], args[2]
    repo = flag_value("--repo") or flag_value("-R")
    pulls = seed.setdefault("pulls", {}).setdefault(repo or "", [])
    pr = next((p for p in pulls if str(p.get("number")) == str(target)), None)
    if sub == "ready":
        if pr is not None:
            pr["draft"] = False
            save_seed()
        sys.exit(0)
    if sub == "merge":
        if pr is not None:
            pr["state"] = "closed"
            pr["draft"] = False
            pr["merged"] = True
            pr["merged_at"] = "2026-12-08T12:00:00Z"
            save_seed()
        sys.exit(0)
    if sub == "close":
        if pr is not None:
            pr["state"] = "closed"
            pr["draft"] = False
            pr["merged"] = False
            save_seed()
        sys.exit(0)
    sys.exit(f"gh stub: unsupported pr subcommand {sub}")

if args[0] == "issue" and len(args) >= 3:
    sub, target = args[1], args[2]
    repo = flag_value("--repo") or flag_value("-R")
    issues = seed.setdefault("issues", {}).setdefault(repo or "", [])
    issue = next((i for i in issues if str(i.get("number")) == str(target)), None)
    if sub == "close":
        if issue is not None:
            issue["state"] = "closed"
            save_seed()
        sys.exit(0)
    if sub == "view":  # hq conduct and hq web read the labels before a run under a strict HQ (#291)
        if issue is None:
            sys.exit(f"GraphQL: Could not resolve to an issue or pull request with the number of {target}.")
        answer({k: issue.get(k) for k in (flag_value("--json") or "").split(",") if k})
    sys.exit(f"gh stub: unsupported issue subcommand {sub}")

if args[0] == "workflow" and len(args) >= 2:
    sub = args[1]
    repo = flag_value("--repo") or flag_value("-R")
    workflows = seed.setdefault("workflows", {}).setdefault(repo or "", [])
    if sub == "list":
        answer(workflows)
    if sub in ("enable", "disable") and len(args) >= 3:
        wf_file = args[2]
        for wf in workflows:
            if wf.get("path", "").endswith(f"/{wf_file}") or wf.get("path") == wf_file:
                wf["state"] = "active" if sub == "enable" else "disabled_manually"
        save_seed()
        sys.exit(0)
    if sub == "run" and len(args) >= 3:
        sys.exit(0)
    sys.exit(f"gh stub: unsupported workflow subcommand {sub}")

if args[0] != "api":
    sys.exit(f"gh stub: only `gh api`, `gh pr`, `gh issue`, and `gh workflow` are served offline, not `gh {' '.join(args[:2])}`")

path, fields, rest = None, {}, iter(args[1:])
for a in rest:
    if a in VALUED:
        value = next(rest, "")
        if a in ("-f", "-F", "--field", "--raw-field") and "=" in value:
            fields.update([value.split("=", 1)])
    elif not a.startswith("-") and path is None:
        path = a
path, _, query = (path or "").partition("?")
fields.update(parse_qsl(query))
parts = path.strip("/").split("/")

if parts == ["user"]:
    answer({"login": seed.get("login", "tester")})
if parts == ["graphql"]:
    gql_error = seed.get("graphql_error")
    if gql_error:
        sys.exit(str(gql_error))
    owner = fields.get("o", "")
    num = fields.get("n", "")
    projects = seed.get("projects") or {}
    key = f"{owner}/{num}"
    proj = projects.get(key)
    if isinstance(proj, dict) and proj.get("error"):
        sys.exit(str(proj["error"]))
    if proj is None:
        answer({"data": {"repositoryOwner": {"projectV2": None}}})
    items = proj.get("items") or []
    answer({"data": {"repositoryOwner": {"projectV2": {
        "id": proj.get("id", f"PVT_{owner}_{num}"),
        "title": proj.get("title", f"Board {key}"),
        "items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": items},
    }}}})
if len(parts) >= 3 and parts[0] == "repos":
    repo, tail = f"{parts[1]}/{parts[2]}", parts[3:]
    if not tail:
        vis_map = seed.get("visibility") or {}
        vis = vis_map.get(repo, "public")
        if vis == "unknown":
            sys.exit("gh: Not Found (HTTP 404)")
        answer({"visibility": vis, "private": vis != "public", "default_branch": "main"})
    issues = seed.get("issues", {}).get(repo, [])
    pulls = seed.get("pulls", {}).get(repo, [])
    comments = seed.get("comments", {}).get(repo, [])
    if tail == ["issues"]:
        state = fields.get("state", "open")
        answer([i for i in issues if state == "all" or i.get("state", "open") == state])
    if tail == ["pulls"]:
        state = fields.get("state", "open")
        answer([p for p in pulls if state == "all" or p.get("state", "open") == state])
    if tail == ["issues", "comments"]:
        answer(comments)
    if len(tail) == 3 and tail[0] == "issues" and tail[2] == "comments":
        num = tail[1]
        answer([c for c in comments if str(c.get("issue_url", "")).rsplit("/", 1)[-1] == num])
    if len(tail) == 2 and tail[0] == "issues" and tail[1].isdigit():
        found = next((i for i in issues if i["number"] == int(tail[1])), None)
        if found:
            answer(found)
        sys.exit("gh: Not Found (HTTP 404)")
    if len(tail) == 2 and tail[0] == "pulls" and tail[1].isdigit():
        found = next((p for p in pulls if p["number"] == int(tail[1])), None)
        if found:
            answer(found)
        sys.exit("gh: Not Found (HTTP 404)")
    if len(tail) == 3 and tail[0] == "pulls" and tail[1].isdigit() and tail[2] == "reviews":
        reviews_map = (seed.get("reviews") or {}).get(repo) or {}
        answer(reviews_map.get(tail[1], []))
    if len(tail) == 3 and tail[0] == "pulls" and tail[1].isdigit() and tail[2] == "commits":
        commits_map = (seed.get("pr_commits") or {}).get(repo) or {}
        answer(commits_map.get(tail[1], [{"sha": "0000000"}]))
    if len(tail) == 3 and tail[0] == "commits" and tail[2] == "check-runs":
        runs_map = (seed.get("check_runs") or {}).get(repo) or {}
        runs = runs_map.get(tail[1], [])
        answer({"total_count": len(runs), "check_runs": runs})
    if len(tail) == 3 and tail[0] == "commits" and tail[2] == "statuses":
        st_map = (seed.get("statuses") or {}).get(repo) or {}
        answer(st_map.get(tail[1], []))
    if len(tail) == 3 and tail[0] == "commits" and tail[2] == "status":
        st_map = (seed.get("statuses") or {}).get(repo) or {}
        sts = st_map.get(tail[1], [])
        answer({"state": "success" if sts else "pending", "statuses": sts})
    if len(tail) == 2 and tail[0] == "compare":
        cmp_map = (seed.get("compare") or {}).get(repo) or {}
        if tail[1] in cmp_map:
            answer(cmp_map[tail[1]])
        sys.exit("gh: Not Found (HTTP 404)")
    if len(tail) == 4 and tail[0] == "branches" and tail[2:] == ["protection", "required_status_checks"]:
        bp_map = (seed.get("branch_protection") or {}).get(repo) or {}
        if tail[1] in bp_map:
            answer(bp_map[tail[1]])
        sys.exit("gh: Not Found (HTTP 404)")
    if len(tail) >= 2 and tail[0] == "contents":
        sys.exit("gh: Not Found (HTTP 404)")
    if tail[:1] == ["collaborators"]:
        who = tail[1] if len(tail) > 1 else ""
        perms = (seed.get("permissions") or {}).get(repo) or {}
        perm = perms.get(who, seed.get("permission", "read"))
        if perm == "404":
            sys.exit("gh: Not Found (HTTP 404)")
        answer({"permission": perm})
sys.exit(f"gh stub: no offline answer for {path}")
