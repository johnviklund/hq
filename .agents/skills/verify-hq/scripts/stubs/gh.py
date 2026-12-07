"""A stand-in for the gh CLI, first on the PATH `control up` gives `hq web`: it answers the `gh api` reads hq web makes
from the seed file $VERIFY_HQ_GH_SEED and logs every call to $VERIFY_HQ_GH_LOG. It never reaches GitHub.

Seed: {"login": "tester", "issues": {"owner/repo": [issue, ...]}}, each issue as GitHub's REST API returns it.
A scenario may rewrite the seed while the server runs, to make an issue ready mid-chat."""
import json
import os
import sys
from urllib.parse import parse_qsl

VALUED = {"-X", "--method", "-f", "-F", "--field", "--raw-field", "-H", "--header", "-q", "--jq", "-t", "--template"}
args = sys.argv[1:]
with open(os.environ["VERIFY_HQ_GH_LOG"], "a") as out:
    out.write(json.dumps(args) + "\n")
if not args or args[0] != "api":
    sys.exit(f"gh stub: only `gh api` is served offline, not `gh {' '.join(args[:2])}`")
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
with open(os.environ["VERIFY_HQ_GH_SEED"]) as f:
    seed = json.load(f)
parts = path.strip("/").split("/")


def answer(value):
    print(json.dumps([value] if "--slurp" in args else value))
    sys.exit(0)


if parts == ["user"]:
    answer({"login": seed.get("login", "tester")})
if len(parts) >= 3 and parts[0] == "repos":
    repo, tail = f"{parts[1]}/{parts[2]}", parts[3:]
    issues = seed.get("issues", {}).get(repo, [])
    if tail == ["issues"]:
        state = fields.get("state", "open")
        answer([i for i in issues if state == "all" or i.get("state", "open") == state])
    if tail == ["pulls"]:
        state = fields.get("state", "open")
        pulls = seed.get("pulls", {}).get(repo, [])
        answer([p for p in pulls if state == "all" or p.get("state", "open") == state])
    if tail == ["issues", "comments"] or (len(tail) == 3 and tail[0] == "issues" and tail[2] == "comments"):
        answer([])
    if len(tail) == 2 and tail[0] == "issues" and tail[1].isdigit():
        found = next((i for i in issues if i["number"] == int(tail[1])), None)
        if found:
            answer(found)
        sys.exit("gh: Not Found (HTTP 404)")
    if tail[:1] == ["collaborators"]:
        answer({"permission": "read"})
sys.exit(f"gh stub: no offline answer for {path}")
