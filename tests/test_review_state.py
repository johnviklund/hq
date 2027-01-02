"""Read-only `hq review-state` CLI, `repo_review` config validation, and `hq web` parity (#320)."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import urllib.request
from pathlib import Path

import hq
import pytest
import yaml
from test_web import web  # noqa: F401 - pytest fixture

HQ = Path(hq.__file__)
SECRET_TOKEN = "ghp_" + "Z9" * 20

STUB_GH_SOURCE = """#!/usr/bin/env python3
import json, os, sys
from urllib.parse import parse_qsl

VALUED = {"-X", "--method", "-f", "-F", "--field", "--raw-field", "-H", "--header", "-q", "--jq"}
args = sys.argv[1:]
with open(os.environ["STUB_GH_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
with open(os.environ["STUB_GH_STATE"], "r", encoding="utf-8") as fh:
    state = json.load(fh)

def save_state():
    with open(os.environ["STUB_GH_STATE"], "w", encoding="utf-8") as fh:
        json.dump(state, fh)

if state.get("fail_all"):
    sys.exit(str(state["fail_all"]))

if not args or args[0] != "api":
    sys.exit(f"unsupported gh command: {args}")

method = "GET"
path = None
fields = {}
slurp = "--slurp" in args
it = iter(args[1:])
for a in it:
    if a in ("-X", "--method"):
        method = next(it, "GET").upper()
    elif a in VALUED:
        val = next(it, "")
        if a in ("-f", "-F", "--field", "--raw-field") and "=" in val:
            k, v = val.split("=", 1)
            fields[k] = v
    elif not a.startswith("-") and path is None:
        path = a

path, _, qs = (path or "").partition("?")
fields.update(parse_qsl(qs))
parts = path.strip("/").split("/")

def emit(val, already_pages=False):
    if slurp:
        print(json.dumps(val if already_pages else [val]))
    else:
        print(json.dumps(val))
    sys.exit(0)

if parts == ["graphql"]:
    q = fields.get("query", "")
    if "mutation" in q.lower():
        sys.exit("FORBIDDEN MUTATION")
    if state.get("graphql_error"):
        sys.exit(str(state["graphql_error"]))
    key = f"{fields.get('o')}/{fields.get('n')}"
    proj = (state.get("projects") or {}).get(key)
    if isinstance(proj, dict) and proj.get("error"):
        sys.exit(str(proj["error"]))
    if proj is None:
        emit({"data": {"repositoryOwner": {"projectV2": None}}})
    emit({"data": {"repositoryOwner": {"projectV2": {
        "id": "PVT_1",
        "title": "Board",
        "items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": proj.get("items", [])},
    }}}})

if len(parts) < 3 or parts[0] != "repos":
    sys.exit(f"gh: Not Found (HTTP 404) for {path}")

repo = f"{parts[1]}/{parts[2]}"
tail = parts[3:]

if tail == ["pulls"]:
    st_filter = fields.get("state", "open")
    pulls = [p for p in (state.get("pulls") or {}).get(repo, []) if st_filter == "all" or p.get("state", "open") == st_filter]
    emit(pulls)

if len(tail) == 2 and tail[0] == "pulls" and tail[1].isdigit():
    num = int(tail[1])
    seq_key = f"{repo}#{num}"
    seqs = state.get("pr_head_sequence") or {}
    pulls = (state.get("pulls") or {}).get(repo, [])
    found = next((p for p in pulls if p["number"] == num), None)
    if not found:
        sys.exit("gh: Not Found (HTTP 404)")
    pr_out = json.loads(json.dumps(found))
    if seq_key in seqs and seqs[seq_key]:
        nxt = seqs[seq_key].pop(0)
        if not seqs[seq_key]:
            seqs[seq_key] = [nxt]
        pr_out["head"]["sha"] = nxt
        found["head"]["sha"] = nxt
        save_state()
    emit(pr_out)

if len(tail) == 2 and tail[0] == "issues" and tail[1].isdigit():
    num = int(tail[1])
    err = ((state.get("issue_errors") or {}).get(repo) or {}).get(tail[1])
    if err:
        sys.exit(str(err))
    issues = (state.get("issues") or {}).get(repo, [])
    found = next((i for i in issues if i["number"] == num), None)
    if not found:
        sys.exit("gh: Not Found (HTTP 404)")
    emit(found)

if len(tail) == 3 and tail[0] == "issues" and tail[1].isdigit() and tail[2] == "comments":
    num = tail[1]
    pages_map = (state.get("comment_pages") or {}).get(repo) or {}
    if num in pages_map:
        emit(pages_map[num], already_pages=True)
    comments = (state.get("comments") or {}).get(repo, [])
    emit([c for c in comments if str(c.get("issue_url", "")).rsplit("/", 1)[-1] == num])

if len(tail) == 3 and tail[0] == "pulls" and tail[1].isdigit() and tail[2] == "reviews":
    revs = ((state.get("reviews") or {}).get(repo) or {}).get(tail[1], [])
    emit(revs)

if len(tail) == 3 and tail[0] == "pulls" and tail[1].isdigit() and tail[2] == "commits":
    commits = ((state.get("pr_commits") or {}).get(repo) or {}).get(tail[1], [{"sha": "0000000"}])
    emit(commits)

if len(tail) == 3 and tail[0] == "commits" and tail[2] == "check-runs":
    runs = ((state.get("check_runs") or {}).get(repo) or {}).get(tail[1], [])
    emit({"total_count": len(runs), "check_runs": runs})

if len(tail) == 3 and tail[0] == "commits" and tail[2] == "statuses":
    sts = ((state.get("statuses") or {}).get(repo) or {}).get(tail[1], [])
    emit(sts)

if len(tail) == 3 and tail[0] == "commits" and tail[2] == "status":
    sts = ((state.get("statuses") or {}).get(repo) or {}).get(tail[1], [])
    emit({"state": "success" if sts else "pending", "statuses": sts})

if len(tail) == 2 and tail[0] == "compare":
    comp = ((state.get("compare") or {}).get(repo) or {}).get(tail[1])
    if comp is None:
        sys.exit("gh: Not Found (HTTP 404)")
    emit(comp)

if len(tail) == 4 and tail[0] == "branches" and tail[2:] == ["protection", "required_status_checks"]:
    bp = ((state.get("branch_protection") or {}).get(repo) or {}).get(tail[1])
    if bp is None:
        sys.exit("gh: Not Found (HTTP 404)")
    emit(bp)

if len(tail) >= 2 and tail[0] == "contents":
    sys.exit("gh: Not Found (HTTP 404)")

if len(tail) == 3 and tail[0] == "collaborators" and tail[2] == "permission":
    who = tail[1]
    mut = state.get("mutate_head_on_permission")
    if isinstance(mut, dict) and mut.get("repo") == repo and not mut.get("done"):
        for p in (state.get("pulls") or {}).get(repo, []):
            if p["number"] == mut["pr"]:
                p["head"]["sha"] = mut["new_sha"]
        mut["done"] = True
        save_state()
    perms = (state.get("permissions") or {}).get(repo) or {}
    level = perms.get(who, "write")
    if level == "404":
        sys.exit("gh: Not Found (HTTP 404)")
    if level == "500":
        sys.exit("gh: Internal Server Error (HTTP 500)")
    emit({"permission": level})

sys.exit(f"gh: Not Found (HTTP 404) for {path}")
"""


def _git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "tester",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "tester",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    for k in list(env):
        if k.startswith("GIT_") and k not in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
            env.pop(k, None)
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        check=True, capture_output=True, text=True, env=env,
    ).stdout.strip()


def _make_receipt(n: int, sha: str, *, verdict: str = "PROVED", defects: str = "- none", extra_top: str = "") -> str:
    return (
        f"<!-- jflow:receipt v1 n={n} sha={sha[:12]} -->\n"
        f"{extra_top}# check-{n} @ {sha[:12]}\n\n"
        f"| # | Verdict | Evidence |\n|---|---|---|\n| 1 | {verdict} | ok |\n\n"
        f"## Defects\n{defects}\n\n## Maybes\n- none\n"
    )


def _make_record(step: str, sha: str, model: str, *, vendor: str | None = None, n: int | None = None) -> str:
    rec: dict = {"v": 1, "step": step, "sha": sha, "model": model, "effort": "high", "at": "2026-12-21T20:00:00Z"}
    if vendor:
        rec["vendor"] = vendor
    if n is not None:
        rec["n"] = n
    return f"<!-- jflow:record v1 sha={sha[:12]} -->\n```json\n{json.dumps(rec)}\n```\n"


def _comment(cid: int, repo: str, issue_num: int, login: str, body: str, at: str = "2026-12-21T20:00:00Z") -> dict:
    return {
        "id": cid,
        "created_at": at,
        "user": {"login": login},
        "body": body,
        "issue_url": f"https://api.github.com/repos/{repo}/issues/{issue_num}",
    }


def _pr(
    repo: str,
    number: int,
    head_sha: str,
    *,
    title: str = "Change",
    state: str = "open",
    draft: bool = False,
    merged: bool = False,
    merged_at: str | None = None,
    labels: list[str] | None = None,
    ref: str | None = None,
    body: str = "",
) -> dict:
    return {
        "number": number,
        "title": title,
        "state": state,
        "draft": draft,
        "merged": merged,
        "merged_at": merged_at,
        "merge_commit_sha": head_sha if merged else None,
        "body": body,
        "html_url": f"https://github.com/{repo}/pull/{number}",
        "head": {"sha": head_sha, "ref": ref or f"jflow/{number}"},
        "base": {"ref": "main"},
        "labels": [{"name": lbl} for lbl in (labels or [])],
        "commits": 1,
        "user": {"login": "builder-bot"},
    }


def _check_run(name: str, *, status: str = "completed", conclusion: str | None = "success", cid: int = 1) -> dict:
    return {
        "id": cid,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "completed_at": "2026-12-21T20:05:00Z" if status == "completed" else None,
        "started_at": "2026-12-21T20:01:00Z",
        "html_url": f"https://github.com/org/demo/runs/{cid}",
    }


def _setup_env(tmp_path: Path, *, repo_review: dict | None = None, done_policy: dict | None = None):
    """Create a factory root, temp git repo checkout `org/demo`, and stub `gh` binary."""
    root = tmp_path / "factory"
    root.mkdir(parents=True)
    hq_cfg: dict = {
        "schema_version": 1,
        "name": "factory",
        "gate_label": "needs-human",
        "gate_column": "Escalated",
        "jev": False,
        "hosted_agents": False,
        "repos": ["org/demo"],
        "lanes": {"jflow": {"description": "code", "steps": ["spec", "build", "check", "done"]}},
        "default_lane": "jflow",
    }
    if repo_review is not None:
        hq_cfg["repo_review"] = repo_review
    (root / "hq.yml").write_text(yaml.safe_dump(hq_cfg, sort_keys=False), encoding="utf-8")

    repo_dir = tmp_path / "demo"
    repo_dir.mkdir()
    _git(repo_dir, "init", "-q", "-b", "main")
    _git(repo_dir, "remote", "add", "origin", "https://github.com/org/demo.git")
    (repo_dir / "README.md").write_text("demo\n", encoding="utf-8")
    if done_policy is not None:
        (repo_dir / ".jflow").mkdir()
        (repo_dir / ".jflow" / "config.json").write_text(
            json.dumps({"schema_version": 1, "done_policy": done_policy}),
            encoding="utf-8",
        )
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-qm", "init")
    base_sha = _git(repo_dir, "rev-parse", "HEAD")

    (root / ".hq").mkdir()
    (root / ".hq" / "repos.yml").write_text(f"org/demo: {repo_dir}\n", encoding="utf-8")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh_bin = bin_dir / "gh"
    gh_bin.write_text(STUB_GH_SOURCE, encoding="utf-8")
    gh_bin.chmod(gh_bin.stat().st_mode | stat.S_IEXEC)

    state_file = tmp_path / "gh_state.json"
    log_file = tmp_path / "gh_log.jsonl"
    state_file.write_text("{}", encoding="utf-8")
    log_file.write_text("", encoding="utf-8")

    def run_cli(*args: str, state: dict) -> tuple[subprocess.CompletedProcess, list[list[str]]]:
        state_file.write_text(json.dumps(state), encoding="utf-8")
        log_file.write_text("", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "HQ_ROOT" and not k.startswith("GIT_")}
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        env["STUB_GH_STATE"] = str(state_file)
        env["STUB_GH_LOG"] = str(log_file)
        proc = subprocess.run(
            [sys.executable, str(HQ), "--root", str(root), "review-state", *args],
            capture_output=True, text=True, env=env,
        )
        calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        return proc, calls

    return root, repo_dir, base_sha, run_cli


def _assert_zero_writes(calls: list[list[str]]) -> None:
    for call in calls:
        assert call and call[0] == "api", call
        for i, arg in enumerate(call):
            if arg in ("-X", "--method") and i + 1 < len(call):
                assert call[i + 1].upper() == "GET", call
            if arg == "-f" and i + 1 < len(call) and call[i + 1].startswith("query="):
                assert "mutation" not in call[i + 1].lower(), call


# ---------------------------------------------------------------- Proof 1: five states, read-only & redaction

@pytest.mark.parametrize(("case", "expected_state", "expected_release"), [
    ("merged", "merged", True),
    ("ready", "ready_for_review", False),
    ("draft", "in_progress", False),
    ("held", "blocked", False),
    ("unreachable", "unknown", False),
])
def test_proof_1_five_states_readonly(tmp_path, case, expected_state, expected_release):
    _, repo_dir, sha, run_cli = _setup_env(tmp_path)
    repo = "org/demo"
    if case == "unreachable":
        state = {"fail_all": f"network timeout with token {SECRET_TOKEN}"}
    else:
        pr_obj = _pr(
            repo, 10, sha,
            title=f"PR {case} {SECRET_TOKEN}",
            state="closed" if case == "merged" else "open",
            draft=(case == "draft"),
            merged=(case == "merged"),
            merged_at="2026-12-21T21:00:00Z" if case == "merged" else None,
            labels=["needs-human"] if case == "held" else [],
            body="Closes #10",
        )
        comments = []
        if case in ("merged", "ready", "held"):
            comments = [
                _comment(1, repo, 10, "alice", _make_record("build", sha, "claude-opus-5-5"), "2026-12-21T19:00:00Z"),
                _comment(2, repo, 10, "bob", _make_receipt(1, sha), "2026-12-21T19:30:00Z"),
                _comment(3, repo, 10, "bob", _make_record("check", sha, "gpt-6.1-sol", n=1), "2026-12-21T19:31:00Z"),
            ]
        state = {
            "pulls": {repo: [pr_obj]},
            "comments": {repo: comments},
            "check_runs": {repo: {sha: [_check_run("ci")]}},
            "statuses": {repo: {sha: []}},
            "reviews": {repo: {"10": []}},
        }

    proc, calls = run_cli("org/demo#10", "--json", state=state)
    assert proc.returncode == 0, proc.stderr
    assert SECRET_TOKEN not in proc.stdout
    data = json.loads(proc.stdout)
    assert data["schema_version"] == 1
    assert data["state"] == expected_state
    assert data["releases_dependents"] is expected_release
    for field in ("head", "receipt", "suites", "checks", "approvals", "holds", "board", "unverified"):
        assert field in data
    _assert_zero_writes(calls)
    assert _git(repo_dir, "status", "--porcelain") == ""


# ---------------------------------------------------------------- Proof 2: pagination & mid-read head change

def test_proof_2_pagination_and_head_drift(tmp_path):
    _, repo_dir, base_sha, run_cli = _setup_env(tmp_path, repo_review={"org/demo": {"exact_head": True}})
    repo = "org/demo"

    # Create a WORKLOG.md-only commit after base_sha.
    (repo_dir / "WORKLOG.md").write_text("entry\n", encoding="utf-8")
    _git(repo_dir, "add", "WORKLOG.md")
    _git(repo_dir, "commit", "-qm", "worklog update")
    worklog_sha = _git(repo_dir, "rev-parse", "HEAD")

    (repo_dir / "WORKLOG.md").write_text("entry 2\n", encoding="utf-8")
    _git(repo_dir, "add", "WORKLOG.md")
    _git(repo_dir, "commit", "-qm", "worklog update 2")
    worklog_sha2 = _git(repo_dir, "rev-parse", "HEAD")

    # Case A: clean current-head receipt sits on page 2 past 100 earlier comments.
    page1 = [_comment(i, repo, 20, "alice", f"note {i}", f"2026-12-21T10:{i // 60:02d}:{i % 60:02d}Z") for i in range(1, 101)]
    page2 = [
        _comment(101, repo, 20, "alice", _make_record("build", base_sha, "claude-opus-5-5"), "2026-12-21T19:00:00Z"),
        _comment(102, repo, 20, "bob", _make_receipt(1, base_sha), "2026-12-21T19:30:00Z"),
        _comment(103, repo, 20, "bob", _make_record("check", base_sha, "gpt-6.1-sol", n=1), "2026-12-21T19:31:00Z"),
    ]
    state_a = {
        "pulls": {repo: [_pr(repo, 20, base_sha)]},
        "comment_pages": {repo: {"20": [page1, page2]}},
        "check_runs": {repo: {base_sha: [_check_run("ci")]}},
        "statuses": {repo: {base_sha: []}},
    }
    proc, calls = run_cli("demo#20", "--json", state=state_a)
    assert proc.returncode == 0, proc.stderr
    data_a = json.loads(proc.stdout)
    assert data_a["state"] == "ready_for_review"
    assert data_a["receipt"]["n"] == 1 and data_a["receipt"]["matches_head"] is True
    _assert_zero_writes(calls)

    # Case B1: single mid-read head change to WORKLOG.md-only commit under exact_head: true.
    state_b1 = {
        "pulls": {repo: [_pr(repo, 20, base_sha)]},
        "pr_head_sequence": {f"{repo}#20": [base_sha, worklog_sha, worklog_sha]},
        "comment_pages": {repo: {"20": [page2]}},
        "check_runs": {repo: {base_sha: [_check_run("ci")], worklog_sha: [_check_run("ci")]}},
        "statuses": {repo: {base_sha: [], worklog_sha: []}},
    }
    proc, _ = run_cli("org/demo#20", "--json", state=state_b1)
    assert proc.returncode == 0
    data_b1 = json.loads(proc.stdout)
    assert data_b1["state"] != "ready_for_review"
    assert data_b1["head"]["sha"] == worklog_sha
    assert data_b1["head"]["changed_during_read"] is True
    assert data_b1["head"]["rechecks"] == 1
    assert data_b1["receipt"]["sha"] == base_sha[:12]
    assert data_b1["receipt"]["status"] == "stale"
    assert any(u["code"] == "stale_receipt" for u in data_b1["unverified"])

    # Case B2: repeated mid-read head changes (moves again during the recheck).
    state_b2 = {
        "pulls": {repo: [_pr(repo, 20, base_sha)]},
        "pr_head_sequence": {f"{repo}#20": [base_sha, worklog_sha, worklog_sha2]},
        "comment_pages": {repo: {"20": [page2]}},
        "check_runs": {repo: {base_sha: [_check_run("ci")], worklog_sha: [_check_run("ci")]}},
        "statuses": {repo: {base_sha: [], worklog_sha: []}},
    }
    proc, _ = run_cli("org/demo#20", "--json", state=state_b2)
    assert proc.returncode == 0
    data_b2 = json.loads(proc.stdout)
    assert data_b2["state"] != "ready_for_review"
    assert data_b2["head"]["sha"] == worklog_sha2
    assert data_b2["head"]["verified"] is False
    assert data_b2["head"]["changed_during_read"] is True
    assert data_b2["receipt"]["sha"] == base_sha[:12]
    assert any(u["code"] == "head_changed_during_read" for u in data_b2["unverified"])


# ---------------------------------------------------------------- Proof 3: done_policy, exact_head, bookkeeping & suites.json

def test_proof_3_done_policy_exact_head_and_suites(tmp_path):
    repo = "org/demo"

    # 1) exact_head: true in default branch done_policy blocks a post-check WORKLOG.md-only commit,
    #    even if the unmerged PR branch tries to loosen exact_head to false.
    _, repo_dir, checked_sha, run_cli = _setup_env(
        tmp_path / "exact",
        done_policy={"exact_head": True},
    )
    _git(repo_dir, "checkout", "-qb", "jflow/30")
    (repo_dir / ".jflow" / "config.json").write_text(json.dumps({"schema_version": 1, "done_policy": {"exact_head": False}}))
    (repo_dir / "WORKLOG.md").write_text("late note\n", encoding="utf-8")
    _git(repo_dir, "add", "WORKLOG.md")  # keep .jflow dirty/unmerged on PR branch
    _git(repo_dir, "commit", "-qm", "worklog only")
    head_sha = _git(repo_dir, "rev-parse", "HEAD")

    comments = [
        _comment(1, repo, 30, "alice", _make_record("build", checked_sha, "claude-opus-5-5")),
        _comment(2, repo, 30, "bob", _make_receipt(1, checked_sha)),
        _comment(3, repo, 30, "bob", _make_record("check", checked_sha, "gpt-6.1-sol", n=1)),
    ]
    base_state = {
        "pulls": {repo: [_pr(repo, 30, head_sha)]},
        "comments": {repo: comments},
        "check_runs": {repo: {head_sha: [_check_run("ci")]}},
        "statuses": {repo: {head_sha: []}},
    }
    proc, _ = run_cli("org/demo#30", "--json", state=base_state)
    data = json.loads(proc.stdout)
    assert data["policy"]["exact_head"] is True
    assert data["state"] == "blocked"
    assert data["receipt"]["status"] == "stale"

    # 2) exact_head: false allows WORKLOG.md-only commit when only bookkeeping_paths changed.
    _, repo_dir2, checked_sha2, run_cli2 = _setup_env(
        tmp_path / "bookkeeping",
        done_policy={"exact_head": False, "bookkeeping_paths": ["WORKLOG.md"]},
    )
    (repo_dir2 / "WORKLOG.md").write_text("late note\n", encoding="utf-8")
    _git(repo_dir2, "add", "WORKLOG.md")
    _git(repo_dir2, "commit", "-qm", "worklog only")
    head_sha2 = _git(repo_dir2, "rev-parse", "HEAD")
    comments2 = [
        _comment(1, repo, 31, "alice", _make_record("build", checked_sha2, "claude-opus-5-5")),
        _comment(2, repo, 31, "bob", _make_receipt(1, checked_sha2)),
        _comment(3, repo, 31, "bob", _make_record("check", checked_sha2, "gpt-6.1-sol", n=1)),
    ]
    state2 = {
        "pulls": {repo: [_pr(repo, 31, head_sha2)]},
        "comments": {repo: comments2},
        "check_runs": {repo: {head_sha2: [_check_run("ci")]}},
        "statuses": {repo: {head_sha2: []}},
    }
    proc, _ = run_cli2("org/demo#31", "--json", state=state2)
    data2 = json.loads(proc.stdout)
    assert data2["state"] == "ready_for_review"
    assert data2["receipt"]["bookkeeping_only"] is True
    assert data2["receipt"]["status"] == "valid_bookkeeping"

    # 3) required_suites: missing, stale-SHA, failed, and exact-head passing suites.json.
    _, repo_dir3, old_sha, run_cli3 = _setup_env(
        tmp_path / "suites",
        done_policy={"exact_head": True, "required_suites": [{"name": "unit", "command": "pytest -q"}]},
        repo_review={"org/demo": {"required_suites": [{"name": "lint"}]}},
    )
    (repo_dir3 / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo_dir3, "add", "app.py")
    _git(repo_dir3, "commit", "-qm", "add app")
    head_sha3 = _git(repo_dir3, "rev-parse", "HEAD")

    comments3 = [
        _comment(1, repo, 32, "alice", _make_record("build", head_sha3, "claude-opus-5-5")),
        _comment(2, repo, 32, "bob", _make_receipt(1, head_sha3)),
        _comment(3, repo, 32, "bob", _make_record("check", head_sha3, "gpt-6.1-sol", n=1)),
    ]
    state3 = {
        "pulls": {repo: [_pr(repo, 32, head_sha3)]},
        "comments": {repo: comments3},
        "check_runs": {repo: {head_sha3: [_check_run("ci")]}},
        "statuses": {repo: {head_sha3: []}},
    }
    suites_file = repo_dir3 / ".git" / "jflow" / "32" / "suites.json"

    # Missing suites.json
    d_miss = json.loads(run_cli3("org/demo#32", "--json", state=state3)[0].stdout)
    assert d_miss["state"] == "blocked"
    assert d_miss["suites"]["status"] == "missing"
    assert {u.get("name") for u in d_miss["unverified"]} >= {"unit", "lint"}

    # Stale-SHA suites.json
    suites_file.parent.mkdir(parents=True, exist_ok=True)
    suites_file.write_text(json.dumps({
        "v": 1, "sha": old_sha,
        "suites": {
            "unit": {"name": "unit", "command": "pytest -q", "status": "passed", "returncode": 0},
            "lint": {"name": "lint", "command": "ruff check .", "status": "passed", "returncode": 0},
        },
    }))
    d_stale = json.loads(run_cli3("org/demo#32", "--json", state=state3)[0].stdout)
    assert d_stale["state"] == "blocked"
    assert d_stale["suites"]["status"] == "stale"

    # Failed suite on current head
    suites_file.write_text(json.dumps({
        "v": 1, "sha": head_sha3,
        "suites": {
            "unit": {"name": "unit", "command": "pytest -q", "status": "failed", "returncode": 1},
            "lint": {"name": "lint", "command": "ruff check .", "status": "passed", "returncode": 0},
        },
    }))
    d_fail = json.loads(run_cli3("org/demo#32", "--json", state=state3)[0].stdout)
    assert d_fail["state"] == "blocked"
    assert d_fail["suites"]["status"] == "failed"
    assert any(u["code"] == "suite_failed" and u["name"] == "unit" for u in d_fail["unverified"])

    # Exact-head passing suites.json
    suites_file.write_text(json.dumps({
        "v": 1, "sha": head_sha3,
        "suites": {
            "unit": {"name": "unit", "command": "pytest -q", "status": "passed", "returncode": 0},
            "lint": {"name": "lint", "command": "ruff check .", "status": "passed", "returncode": 0},
        },
    }))
    d_pass = json.loads(run_cli3("org/demo#32", "--json", state=state3)[0].stdout)
    assert d_pass["state"] == "ready_for_review"
    assert d_pass["suites"]["status"] == "passed"
    # another factory's run is no evidence
    suites_file.with_name("hq-standalone.json").write_text('{"factory": "other/studio"}')
    assert json.loads(run_cli3("org/demo#32", "--json", state=state3)[0].stdout)["suites"]["status"] == "missing"


# ---------------------------------------------------------------- Proof 4: reviewer independence & writer trust

@pytest.mark.parametrize(("case", "expected_receipt_status", "expected_code"), [
    ("same_vendor", "non_independent", "non_independent_reviewer"),
    ("untrusted_author", "untrusted", "untrusted_receipt"),
    ("no_receipt", "missing", "missing_receipt"),
])
def test_proof_4_reviewer_independence_and_trust(tmp_path, case, expected_receipt_status, expected_code):
    _, _, sha, run_cli = _setup_env(tmp_path)
    repo = "org/demo"
    perms = {"alice": "write", "bob": "write", "stranger": "read"}
    if case == "same_vendor":
        comments = [
            _comment(1, repo, 40, "alice", _make_record("build", sha, "claude-opus-5-5")),
            _comment(2, repo, 40, "bob", _make_receipt(1, sha)),
            _comment(3, repo, 40, "bob", _make_record("check", sha, "claude-sonnet-4-5", n=1)),
        ]
    elif case == "untrusted_author":
        comments = [
            _comment(1, repo, 40, "alice", _make_record("build", sha, "claude-opus-5-5")),
            _comment(2, repo, 40, "stranger", _make_receipt(1, sha)),
            _comment(3, repo, 40, "stranger", _make_record("check", sha, "gpt-6.1-sol", n=1)),
        ]
    else:
        comments = [_comment(1, repo, 40, "alice", _make_record("build", sha, "claude-opus-5-5"))]

    state = {
        "pulls": {repo: [_pr(repo, 40, sha)]},
        "comments": {repo: comments},
        "permissions": {repo: perms},
        "check_runs": {repo: {sha: [_check_run("ci")]}},
        "statuses": {repo: {sha: []}},
    }
    data = json.loads(run_cli("org/demo#40", "--json", state=state)[0].stdout)
    assert data["state"] == "blocked"
    assert data["receipt"]["status"] == expected_receipt_status
    assert any(u["code"] == expected_code for u in data["unverified"])


# ---------------------------------------------------------------- Proof 5: CI checks & after_draft_checks

def test_proof_5_ci_checks_and_after_draft(tmp_path):
    _, _, sha, run_cli = _setup_env(
        tmp_path,
        repo_review={"org/demo": {"required_checks": ["ci"], "after_draft_checks": ["deploy-preview"]}},
    )
    repo = "org/demo"
    comments = [
        _comment(1, repo, 50, "alice", _make_record("build", sha, "claude-opus-5-5")),
        _comment(2, repo, 50, "bob", _make_receipt(1, sha)),
        _comment(3, repo, 50, "bob", _make_record("check", sha, "gpt-6.1-sol", n=1)),
    ]

    def run_case(*, draft: bool, runs: list[dict], statuses: list[dict] | None = None) -> dict:
        state = {
            "pulls": {repo: [_pr(repo, 50, sha, draft=draft)]},
            "comments": {repo: comments},
            "check_runs": {repo: {sha: runs}},
            "statuses": {repo: {sha: statuses or []}},
        }
        return json.loads(run_cli("org/demo#50", "--json", state=state)[0].stdout)

    # Draft PR before post-draft check runs
    d_draft = run_case(draft=True, runs=[_check_run("ci")])
    assert d_draft["state"] == "in_progress"
    assert "deploy-preview" in d_draft["checks"]["deferred"]
    assert any(c["name"] == "deploy-preview" and c["status"] == "deferred_until_ready" for c in d_draft["checks"]["required"])

    # Non-draft PR missing after-draft check
    d_missing = run_case(draft=False, runs=[_check_run("ci")])
    assert d_missing["state"] != "ready_for_review"
    assert "deploy-preview" in d_missing["checks"]["missing"]
    assert any(u["code"] == "check_missing" and u["name"] == "deploy-preview" for u in d_missing["unverified"])

    # Pending required check
    d_pending = run_case(draft=False, runs=[_check_run("ci", status="in_progress", conclusion=None), _check_run("deploy-preview")])
    assert d_pending["state"] != "ready_for_review"
    assert "ci" in d_pending["checks"]["pending"]
    assert any(u["code"] == "check_pending" and u["name"] == "ci" for u in d_pending["unverified"])

    # Failing required check
    d_fail = run_case(draft=False, runs=[_check_run("ci", status="completed", conclusion="failure"), _check_run("deploy-preview")])
    assert d_fail["state"] == "blocked"
    assert "ci" in d_fail["checks"]["failing"]
    assert any(u["code"] == "check_failed" and u["name"] == "ci" for u in d_fail["unverified"])

    # All checks passing (mix of check-run and commit status)
    d_ok = run_case(
        draft=False,
        runs=[_check_run("ci")],
        statuses=[{"id": 9, "context": "deploy-preview", "state": "success", "updated_at": "2026-12-21T20:05:00Z"}],
    )
    assert d_ok["state"] == "ready_for_review"
    assert d_ok["checks"]["status"] == "passed"


# ---------------------------------------------------------------- Proof 6: stale approvals, holds, board mismatch & fail-closed

def test_proof_6_approvals_holds_and_board(tmp_path):
    _, repo_dir, old_sha, run_cli = _setup_env(
        tmp_path,
        repo_review={"org/demo": {"exact_head": True, "board": "org/3"}},
    )
    (repo_dir / "file.py").write_text("y = 2\n", encoding="utf-8")
    _git(repo_dir, "add", "file.py")
    _git(repo_dir, "commit", "-qm", "second commit")
    head_sha = _git(repo_dir, "rev-parse", "HEAD")

    repo = "org/demo"
    proved_comments = [
        _comment(1, repo, 60, "alice", _make_record("build", head_sha, "claude-opus-5-5")),
        _comment(2, repo, 60, "bob", _make_receipt(1, head_sha)),
        _comment(3, repo, 60, "bob", _make_record("check", head_sha, "gpt-6.1-sol", n=1)),
    ]

    # 1) Stale approval + board card stuck in Ready for a proved review PR.
    state_mismatch = {
        "pulls": {repo: [_pr(repo, 60, head_sha)]},
        "comments": {repo: proved_comments},
        "check_runs": {repo: {head_sha: [_check_run("ci")]}},
        "statuses": {repo: {head_sha: []}},
        "reviews": {repo: {"60": [{"id": 1, "state": "APPROVED", "commit_id": old_sha, "submitted_at": "2026-12-21T18:00:00Z", "user": {"login": "owner"}}]}},
        "projects": {"org/3": {"items": [{
            "id": "PVTI_1",
            "fieldValueByName": {"name": "Ready"},
            "content": {"__typename": "PullRequest", "number": 60, "repository": {"nameWithOwner": repo}},
        }]}},
    }
    proc, calls = run_cli("org/demo#60", "--json", state=state_mismatch)
    d = json.loads(proc.stdout)
    assert d["state"] == "ready_for_review"
    assert d["approvals"]["stale"] and d["approvals"]["stale"][0]["approved_sha"] == old_sha
    assert d["approvals"]["stale"][0]["current_head"] == head_sha
    assert d["board"]["status"] == "mismatch" and d["board"]["discrepancies"]
    _assert_zero_writes(calls)

    # 2) Holds: needs-human, status:blocked, writer CHANGES_REQUESTED.
    state_holds = {
        **state_mismatch,
        "pulls": {repo: [_pr(repo, 60, head_sha, labels=["needs-human", "status:blocked"])]},
        "reviews": {repo: {"60": [{"id": 2, "state": "CHANGES_REQUESTED", "commit_id": head_sha, "submitted_at": "2026-12-21T20:10:00Z", "user": {"login": "owner"}}]}},
    }
    d_holds = json.loads(run_cli("org/demo#60", "--json", state=state_holds)[0].stdout)
    assert d_holds["state"] == "blocked"
    hold_kinds = {(h["kind"], h.get("label") or h.get("user")) for h in d_holds["holds"]}
    assert {("label", "needs-human"), ("label", "status:blocked"), ("changes_requested", "owner")} <= hold_kinds

    # 3) Stale-proof PR whose board card still says Review.
    stale_comments = [
        _comment(1, repo, 60, "alice", _make_record("build", old_sha, "claude-opus-5-5")),
        _comment(2, repo, 60, "bob", _make_receipt(1, old_sha)),
        _comment(3, repo, 60, "bob", _make_record("check", old_sha, "gpt-6.1-sol", n=1)),
    ]
    state_stale_board = {
        **state_mismatch,
        "comments": {repo: stale_comments},
        "reviews": {repo: {"60": []}},
        "projects": {"org/3": {"items": [{
            "id": "PVTI_1",
            "fieldValueByName": {"name": "Review"},
            "content": {"__typename": "PullRequest", "number": 60, "repository": {"nameWithOwner": repo}},
        }]}},
    }
    d_sb = json.loads(run_cli("org/demo#60", "--json", state=state_stale_board)[0].stdout)
    assert d_sb["state"] == "blocked"
    assert d_sb["board"]["status"] == "mismatch" and d_sb["board"]["discrepancies"]

    # 4) GraphQL 403 on configured board fails closed to unknown (never ready_for_review).
    state_gql_403 = {
        **state_mismatch,
        "graphql_error": "gh: Forbidden (HTTP 403) missing read:project",
    }
    d_403 = json.loads(run_cli("org/demo#60", "--json", state=state_gql_403)[0].stdout)
    assert d_403["state"] == "unknown"
    assert d_403["board"]["status"] == "unavailable"
    assert any(u["code"] == "board_unavailable" for u in d_403["unverified"])

    # 5) Same proved PR with NO board configured allows ready_for_review with board.status = not_configured,
    #    and explicit --board fails closed on GraphQL 403.
    _, _, sha_nob, run_cli_nob = _setup_env(tmp_path / "noboard")
    state_nob = {
        "pulls": {repo: [_pr(repo, 61, sha_nob)]},
        "comments": {repo: [
            _comment(1, repo, 61, "alice", _make_record("build", sha_nob, "claude-opus-5-5")),
            _comment(2, repo, 61, "bob", _make_receipt(1, sha_nob)),
            _comment(3, repo, 61, "bob", _make_record("check", sha_nob, "gpt-6.1-sol", n=1)),
        ]},
        "check_runs": {repo: {sha_nob: [_check_run("ci")]}},
        "statuses": {repo: {sha_nob: []}},
        "graphql_error": "gh: Forbidden (HTTP 403)",
    }
    d_nob = json.loads(run_cli_nob("org/demo#61", "--json", state=state_nob)[0].stdout)
    assert d_nob["state"] == "ready_for_review"
    assert d_nob["board"]["status"] == "not_configured"

    d_flag_403 = json.loads(run_cli_nob("org/demo#61", "--board", "org/9", "--json", state=state_nob)[0].stdout)
    assert d_flag_403["state"] == "unknown"
    assert d_flag_403["board"]["status"] == "unavailable"


# ---------------------------------------------------------------- Proof 7: only observed merge releases dependents

def test_proof_7_releases_dependents_merge_only(tmp_path):
    _, _, sha, run_cli = _setup_env(tmp_path)
    repo = "org/demo"
    comments = [
        _comment(1, repo, 70, "alice", _make_record("build", sha, "claude-opus-5-5")),
        _comment(2, repo, 70, "bob", _make_receipt(1, sha)),
        _comment(3, repo, 70, "bob", _make_record("check", sha, "gpt-6.1-sol", n=1)),
    ]
    base = {
        "comments": {repo: comments},
        "check_runs": {repo: {sha: [_check_run("ci")]}},
        "statuses": {repo: {sha: []}},
    }

    d_open = json.loads(run_cli("org/demo#70", "--json", state={**base, "pulls": {repo: [_pr(repo, 70, sha)]}})[0].stdout)
    assert d_open["state"] == "ready_for_review" and d_open["releases_dependents"] is False

    d_closed = json.loads(run_cli("org/demo#70", "--json", state={**base, "pulls": {repo: [_pr(repo, 70, sha, state="closed", merged=False)]}})[0].stdout)
    assert d_closed["state"] != "merged" and d_closed["releases_dependents"] is False

    d_merged = json.loads(run_cli("org/demo#70", "--json", state={**base, "pulls": {repo: [_pr(repo, 70, sha, state="closed", merged=True, merged_at="2026-12-21T22:00:00Z")]}})[0].stdout)
    assert d_merged["state"] == "merged" and d_merged["releases_dependents"] is True


# ---------------------------------------------------------------- Proof 8 & repo_review validation: CLI vs Web API parity

def test_proof_8_web_api_matches_cli_and_repo_review_config(web, tmp_path, monkeypatch):  # noqa: F811 - pytest fixture
    repo = "org/demo"
    sha_old = _git(web.checkout, "rev-parse", "HEAD")
    (web.checkout / "work.py").write_text("ok = True\n", encoding="utf-8")
    _git(web.checkout, "add", "work.py")
    _git(web.checkout, "commit", "-qm", "work")
    sha_head = _git(web.checkout, "rev-parse", "HEAD")

    # Configure repo_review in hq.yml and confirm hq check all accepts it.
    hq_path = web.root / "hq.yml"
    cfg = yaml.safe_load(hq_path.read_text(encoding="utf-8"))
    cfg["repo_review"] = {
        repo: {
            "exact_head": True,
            "required_checks": ["ci"],
            "board": "org/3",
        },
    }
    hq_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    assert hq.check_instance(web.root) == []

    # Invalid repo_review shapes are rejected.
    bad_cfg = {**cfg, "repo_review": {
        repo: {"exact_head": True, "bookkeeping_paths": ["WORKLOG.md"], "board": "bad-board"},
        "org/unconnected": {"exact_head": True},
    }}
    bad_errors = hq.review_state.check_repo_review(hq, bad_cfg)
    assert any("cannot set both exact_head: true" in e for e in bad_errors)
    assert any("board must be OWNER/NUMBER" in e for e in bad_errors)
    assert any("org/unconnected" in e for e in bad_errors)

    pulls = [
        _pr(repo, 80, sha_head, title="Ready PR"),
        _pr(repo, 81, sha_head, title="Stale proof PR"),
        _pr(repo, 82, sha_head, title="Blocked PR", labels=["needs-human"]),
        _pr(repo, 83, sha_head, title="Merged PR", state="closed", merged=True, merged_at="2026-12-21T22:00:00Z"),
    ]
    comments = [
        _comment(1, repo, 80, "alice", _make_record("build", sha_head, "claude-opus-5-5")),
        _comment(2, repo, 80, "bob", _make_receipt(1, sha_head)),
        _comment(3, repo, 80, "bob", _make_record("check", sha_head, "gpt-6.1-sol", n=1)),
        _comment(4, repo, 81, "alice", _make_record("build", sha_old, "claude-opus-5-5")),
        _comment(5, repo, 81, "bob", _make_receipt(1, sha_old)),
        _comment(6, repo, 81, "bob", _make_record("check", sha_old, "gpt-6.1-sol", n=1)),
        _comment(7, repo, 82, "alice", _make_record("build", sha_head, "claude-opus-5-5")),
        _comment(8, repo, 82, "bob", _make_receipt(1, sha_head)),
        _comment(9, repo, 82, "bob", _make_record("check", sha_head, "gpt-6.1-sol", n=1)),
        _comment(10, repo, 83, "alice", _make_record("build", sha_head, "claude-opus-5-5")),
        _comment(11, repo, 83, "bob", _make_receipt(1, sha_head)),
        _comment(12, repo, 83, "bob", _make_record("check", sha_head, "gpt-6.1-sol", n=1)),
    ]
    gh_state = {
        "pulls": {repo: pulls},
        "comments": {repo: comments},
        "reviews": {repo: {"80": [], "81": [], "82": [], "83": []}},
        "check_runs": {repo: {sha_head: [_check_run("ci")]}},
        "statuses": {repo: {sha_head: []}},
        "projects": {"org/3": {"items": [
            {"id": "I80", "fieldValueByName": {"name": "Ready"}, "content": {"__typename": "PullRequest", "number": 80, "repository": {"nameWithOwner": repo}}},
            {"id": "I81", "fieldValueByName": {"name": "Review"}, "content": {"__typename": "PullRequest", "number": 81, "repository": {"nameWithOwner": repo}}},
            {"id": "I82", "fieldValueByName": {"name": "Escalated"}, "content": {"__typename": "PullRequest", "number": 82, "repository": {"nameWithOwner": repo}}},
            {"id": "I83", "fieldValueByName": {"name": "Done"}, "content": {"__typename": "PullRequest", "number": 83, "repository": {"nameWithOwner": repo}}},
        ]}},
    }

    bin_dir = tmp_path / "stub-gh-bin"
    bin_dir.mkdir(parents=True)
    gh_bin = bin_dir / "gh"
    gh_bin.write_text(STUB_GH_SOURCE, encoding="utf-8")
    gh_bin.chmod(gh_bin.stat().st_mode | stat.S_IEXEC)
    state_file = tmp_path / "web_gh_state.json"
    log_file = tmp_path / "web_gh_log.jsonl"
    state_file.write_text(json.dumps(gh_state), encoding="utf-8")
    log_file.write_text("", encoding="utf-8")

    stub_env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "STUB_GH_STATE": str(state_file),
        "STUB_GH_LOG": str(log_file),
    }
    for k, v in stub_env.items():
        monkeypatch.setenv(k, v)
    web.start()
    fid = web.root.name

    cli_env = {k: v for k, v in os.environ.items() if k != "HQ_ROOT" and not k.startswith("GIT_")}
    cli_env.update(stub_env)

    for pr_num, expected in ((80, "ready_for_review"), (81, "blocked"), (82, "blocked"), (83, "merged")):
        proc = subprocess.run(
            [sys.executable, str(HQ), "--root", str(web.root), "review-state", f"{repo}#{pr_num}", "--json"],
            capture_output=True, text=True, env=cli_env, check=True,
        )
        cli_item = json.loads(proc.stdout)
        with urllib.request.urlopen(f"{web.url}/api/factories/{fid}/review-state?target={repo}%23{pr_num}", timeout=10) as r:
            web_item = json.loads(r.read())
        assert web_item == cli_item
        assert web_item["state"] == expected

    # Factory list endpoint matches CLI `hq review-state --json` field-for-field (except read_at).
    proc_all = subprocess.run(
        [sys.executable, str(HQ), "--root", str(web.root), "review-state", "--json"],
        capture_output=True, text=True, env=cli_env, check=True,
    )
    cli_list = json.loads(proc_all.stdout)
    with urllib.request.urlopen(f"{web.url}/api/factories/{fid}/review-state", timeout=10) as r:
        web_list = json.loads(r.read())
    assert "read_at" in web_list
    assert {k: v for k, v in web_list.items() if k != "read_at"} == cli_list
    calls = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    _assert_zero_writes(calls)


# ---------------------------------------------------------------- check-1 defect regressions

def test_fix_defect_1_late_head_drift_during_permission_lookup(tmp_path):
    _, repo_dir, checked_sha, run_cli = _setup_env(tmp_path, repo_review={"org/demo": {"exact_head": True}})
    (repo_dir / "WORKLOG.md").write_text("late push\n", encoding="utf-8")
    _git(repo_dir, "add", "WORKLOG.md")
    _git(repo_dir, "commit", "-qm", "worklog late push")
    late_sha = _git(repo_dir, "rev-parse", "HEAD")

    repo = "org/demo"
    state = {
        "pulls": {repo: [_pr(repo, 91, checked_sha)]},
        "comments": {repo: [
            _comment(1, repo, 91, "alice", _make_record("build", checked_sha, "claude-opus-5-5")),
            _comment(2, repo, 91, "bob", _make_receipt(1, checked_sha)),
            _comment(3, repo, 91, "bob", _make_record("check", checked_sha, "gpt-6.1-sol", n=1)),
        ]},
        "mutate_head_on_permission": {"repo": repo, "pr": 91, "new_sha": late_sha, "done": False},
        "check_runs": {repo: {checked_sha: [_check_run("ci")], late_sha: [_check_run("ci")]}},
        "statuses": {repo: {checked_sha: [], late_sha: []}},
    }
    data = json.loads(run_cli("org/demo#91", "--json", state=state)[0].stdout)
    assert data["state"] == "blocked"
    assert data["head"]["sha"] == late_sha
    assert data["head"]["changed_during_read"] is True
    assert data["head"]["rechecks"] == 1
    assert data["receipt"]["status"] == "stale"


def test_fix_defect_2_retarget_staging_keeps_default_branch_policy(tmp_path):
    _, repo_dir, _, run_cli = _setup_env(tmp_path, done_policy={"exact_head": True})
    _git(repo_dir, "checkout", "-qb", "staging")
    (repo_dir / ".jflow" / "config.json").write_text(
        json.dumps({"schema_version": 1, "done_policy": {"exact_head": False, "bookkeeping_paths": ["WORKLOG.md"]}}),
        encoding="utf-8",
    )
    _git(repo_dir, "add", ".jflow/config.json")
    _git(repo_dir, "commit", "-qm", "loosen policy on staging")
    checked_sha = _git(repo_dir, "rev-parse", "HEAD")

    (repo_dir / "WORKLOG.md").write_text("late note\n", encoding="utf-8")
    _git(repo_dir, "add", "WORKLOG.md")
    _git(repo_dir, "commit", "-qm", "worklog only")
    head_sha = _git(repo_dir, "rev-parse", "HEAD")

    repo = "org/demo"
    pr_obj = _pr(repo, 92, head_sha)
    pr_obj["base"] = {"ref": "staging", "repo": {"default_branch": "main"}}
    state = {
        "pulls": {repo: [pr_obj]},
        "comments": {repo: [
            _comment(1, repo, 92, "alice", _make_record("build", checked_sha, "claude-opus-5-5")),
            _comment(2, repo, 92, "bob", _make_receipt(1, checked_sha)),
            _comment(3, repo, 92, "bob", _make_record("check", checked_sha, "gpt-6.1-sol", n=1)),
        ]},
        "check_runs": {repo: {head_sha: [_check_run("ci")]}},
        "statuses": {repo: {head_sha: []}},
    }
    data = json.loads(run_cli("org/demo#92", "--json", state=state)[0].stdout)
    assert data["policy"]["exact_head"] is True
    assert data["policy"]["sources"]["default_branch"] == "main"
    assert data["state"] == "blocked"
    assert data["receipt"]["status"] == "stale"


def test_fix_defect_3_check_2_attribution_and_missing_builder(tmp_path):
    _, _, sha, run_cli = _setup_env(tmp_path)
    repo = "org/demo"

    # Case A: check-1 has openai record on sha, check-2 header names anthropic with no check-2 record.
    check2_receipt = (
        f"<!-- jflow:receipt v1 n=2 sha={sha[:12]} -->\n"
        f"# check-2 @ {sha[:12]} \u00b7 claude-opus-5-5 high\n\n"
        "| # | Verdict | Evidence |\n|---|---|---|\n| 1 | PROVED | ok |\n\n"
        "## Defects\n- none\n\n## Maybes\n- none\n"
    )
    state_a = {
        "pulls": {repo: [_pr(repo, 93, sha)]},
        "comments": {repo: [
            _comment(1, repo, 93, "alice", _make_record("build", sha, "claude-opus-5-5"), "2026-12-21T19:00:00Z"),
            _comment(2, repo, 93, "bob", _make_receipt(1, sha), "2026-12-21T19:10:00Z"),
            _comment(3, repo, 93, "bob", _make_record("check", sha, "gpt-6.1-sol", n=1), "2026-12-21T19:11:00Z"),
            _comment(4, repo, 93, "alice", check2_receipt, "2026-12-21T19:20:00Z"),
        ]},
        "check_runs": {repo: {sha: [_check_run("ci")]}},
        "statuses": {repo: {sha: []}},
    }
    da = json.loads(run_cli("org/demo#93", "--json", state=state_a)[0].stdout)
    assert da["state"] == "blocked"
    assert da["receipt"]["independent"] is False
    assert da["receipt"]["checker_vendor"] == "anthropic"
    assert any(u["code"] == "non_independent_reviewer" for u in da["unverified"])

    # Case B: check-1 has openai record but there is no trusted builder record.
    state_b = {
        "pulls": {repo: [_pr(repo, 94, sha)]},
        "comments": {repo: [
            _comment(1, repo, 94, "bob", _make_receipt(1, sha), "2026-12-21T19:10:00Z"),
            _comment(2, repo, 94, "bob", _make_record("check", sha, "gpt-6.1-sol", n=1), "2026-12-21T19:11:00Z"),
        ]},
        "check_runs": {repo: {sha: [_check_run("ci")]}},
        "statuses": {repo: {sha: []}},
    }
    db = json.loads(run_cli("org/demo#94", "--json", state=state_b)[0].stdout)
    assert db["state"] == "blocked"
    assert db["receipt"]["independent"] is False
    assert any(u["code"] == "non_independent_reviewer" for u in db["unverified"])


def test_fix_defect_4_linked_issue_http_500_fails_closed(tmp_path):
    _, _, sha, run_cli = _setup_env(tmp_path)
    repo = "org/demo"
    state = {
        "pulls": {repo: [_pr(repo, 95, sha, body="Closes #7")]},
        "issue_errors": {repo: {"7": "gh: Internal Server Error (HTTP 500)"}},
        "comments": {repo: [
            _comment(1, repo, 95, "alice", _make_record("build", sha, "claude-opus-5-5")),
            _comment(2, repo, 95, "bob", _make_receipt(1, sha)),
            _comment(3, repo, 95, "bob", _make_record("check", sha, "gpt-6.1-sol", n=1)),
        ]},
        "check_runs": {repo: {sha: [_check_run("ci")]}},
        "statuses": {repo: {sha: []}},
    }
    data = json.loads(run_cli("org/demo#95", "--json", state=state)[0].stdout)
    assert data["state"] == "unknown"
    assert any(u["code"] == "linked_issue_unavailable" for u in data["unverified"])

