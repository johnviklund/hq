"""hq web automation controls: improve-agent proposals, dreaming PRs, wake config/status, and workflow toggles (#177)."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import hq
import pytest
import yaml
from conftest import copy_roster
from test_conduct import target_repo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cli"))
import hq_web
from hq_web import chat

REPO = Path(__file__).resolve().parent.parent
STUB_GH = REPO / ".agents" / "skills" / "verify-hq" / "scripts" / "stubs" / "gh.py"
TOKEN = "ghp_" + "a1b2c3d4e5" * 4
LANES = {"jflow": {"description": "code", "steps": ["spec", "build", "check", "done"], "effort": "medium"}}


def git(path: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    p = subprocess.run(
        ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        capture_output=True, text=True, check=True, env=env,
    )
    return p.stdout.strip()


@pytest.fixture
def env_web(tmp_path, monkeypatch):
    """Git-backed factory `inst` (org/inst) with org/demo, a brain checkout (org/hq-brain), workflows, and stub gh."""
    seed_path = tmp_path / "gh-seed.json"
    log_path = tmp_path / "gh.jsonl"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # Stub gh delegates to verify-hq's stub and also answers `gh pr create` for config PR tests.
    (bin_dir / "gh").write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "if sys.argv[1:3] == ['pr', 'create']:\n"
        "    with open(os.environ['VERIFY_HQ_GH_LOG'], 'a') as out:\n"
        "        out.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "    print('https://github.com/org/inst/pull/99')\n"
        "    sys.exit(0)\n"
        f"os.execv(sys.executable, [sys.executable, {str(STUB_GH)!r}, *sys.argv[1:]])\n"
    )
    (bin_dir / "gh").chmod(0o755)
    for k, v in {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "VERIFY_HQ_GH_SEED": str(seed_path),
        "VERIFY_HQ_GH_LOG": str(log_path),
        "USER": "tester",
        "GH_TOKEN": "",
        "GITHUB_TOKEN": "",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }.items():
        monkeypatch.setenv(k, v)
    for k in ("HQ_ROOT", "GH_HOST", "HQ_BRAIN"):
        monkeypatch.delenv(k, raising=False)

    work = tmp_path / "work"
    target_repo(work / "demo", "org/demo")
    brain = work / "hq-brain"
    (brain / "raw").mkdir(parents=True)
    (brain / "wiki" / "lessons").mkdir(parents=True)
    (brain / "wiki" / "lessons" / "keep-small.md").write_text("---\ntitle: Keep small\n---\n# Keep small\n\nBody.\n")
    git(brain, "init", "-q", "--object-format=sha1", "-b", "main")
    git(brain, "remote", "add", "origin", "git@github.com:org/hq-brain.git")
    git(brain, "add", ".")
    git(brain, "commit", "-qm", "init brain")

    root = work / "inst"
    root.mkdir()
    (root / "hq.yml").write_text(yaml.safe_dump({
        "schema_version": 1,
        "name": "inst",
        "gate_label": "needs-human",
        "gate_column": "Escalated",
        "brain": "../hq-brain",
        "repos": ["org/inst", "org/demo"],
        "default_lane": "jflow",
        "lanes": LANES,
    }, sort_keys=False))
    for name in ("agents", "harnesses", "benchmarks"):
        (shutil.copytree if (REPO / name).is_dir() else shutil.copy)(REPO / name, root / name)
    copy_roster(REPO / "roster.yml", root / "roster.yml")
    (root / ".jflow").mkdir()
    (root / ".jflow" / "config.json").write_text(
        json.dumps(hq.jflow_config(hq.load_roster(root), "org/inst", root), indent=2) + "\n"
    )
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "wake.yml").write_text(
        "name: Wake\non:\n  schedule:\n    - cron: '*/15 * * * *'\n  workflow_dispatch: {}\n"
    )
    (root / ".github" / "workflows" / "ci.yml").write_text("name: CI\non: [push, pull_request]\n")
    (root / "scores").mkdir()
    (root / "scores" / "decisions.jsonl").write_text(
        json.dumps(hq.decision_record("org/demo", "#1", "answer", "approve", "seeded", "tester", {}, "seed")) + "\n"
    )
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "--object-format=sha1", str(bare)], check=True)
    git(root, "init", "-q", "--object-format=sha1", "-b", "main")
    git(root, "remote", "add", "origin", "git@github.com:org/inst.git")
    git(root, "remote", "set-url", "--push", "origin", str(bare))
    git(root, "add", ".")
    git(root, "commit", "-qm", "init")
    assert hq.check_root(root, "all")[0] == []

    # Second factory without a brain or GitHub origin for degradation checks.
    plain = work / "plain"
    plain.mkdir()
    (plain / "hq.yml").write_text(yaml.safe_dump({
        "schema_version": 1, "name": "plain", "gate_label": "needs-human", "gate_column": "Escalated",
        "repos": ["org/plain"], "default_lane": "jflow", "lanes": LANES,
    }, sort_keys=False))
    (plain / ".github" / "workflows").mkdir(parents=True)
    (plain / ".github" / "workflows" / "ci.yml").write_text("name: Plain CI\non: [push]\n")

    seed_path.write_text(json.dumps({"login": "tester", "issues": {}, "pulls": {}, "comments": {}, "workflows": {}}))

    a = argparse.Namespace(root=str(root), conductor=None, config=None, jflow=None, chat_permissions=None,
                           gate_label=None, gate_column=None)
    c = hq_web.Console(hq, a, chat.discover(hq, root.resolve(), [str(plain)], []))
    server = ThreadingHTTPServer(("127.0.0.1", 0), hq_web.Handler)
    server.console, server.allowed_hosts = c, set()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    class Harness:
        def __init__(self):
            self.root = root
            self.plain = plain
            self.brain = brain
            self.seed_path = seed_path
            self.log_path = log_path
            self.console = c
            self.port = port

        def write_seed(self, data: dict):
            self.seed_path.write_text(json.dumps(data))

        def gh_calls(self) -> list[list[str]]:
            if not self.log_path.is_file():
                return []
            return [json.loads(line) for line in self.log_path.read_text().splitlines() if line.strip()]

        def clear_log(self):
            self.log_path.write_text("")

        def call(self, method: str, path: str, body: dict | None = None, headers: dict | None = None):
            data = json.dumps(body).encode() if body is not None else None
            hdrs = {"Content-Type": "application/json", **(headers or {})} if method == "POST" else (headers or {})
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=hdrs)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

    try:
        yield Harness()
    finally:
        server.shutdown()
        server.server_close()


def test_proposals_ready_merge_reject_close_and_cache(env_web):
    """Proof rows 1 & 2: inspect proposals, cache 60s + refresh, ready/merge, reject/close with reason and decision log."""
    props = [
        {"v": 1, "id": "improve/pool-1", "at": "2026-12-07T10:00:00+00:00", "key": "pool: m1", "category": "pool",
         "kind": "pr", "repo": "org/inst", "url": "https://github.com/org/inst/pull/12",
         "title": "add untried builder m1", "state": "open", "evidence": ["1 untried builder"]},
        {"v": 1, "id": "improve/pool-2", "at": "2026-12-07T11:00:00+00:00", "key": "pool: m2", "category": "pool",
         "kind": "pr", "repo": "org/inst", "url": "https://github.com/org/inst/pull/13",
         "title": "add untried builder m2", "state": "open", "evidence": ["1 untried builder"]},
        {"v": 1, "id": "issue:https://github.com/org/inst/issues/14", "at": "2026-12-07T12:00:00+00:00",
         "key": "research: x", "category": "issue", "kind": "issue", "repo": "org/inst",
         "url": "https://github.com/org/inst/issues/14", "title": "improve: check escaped defects",
         "state": "open", "evidence": ["run org/demo #1: 1 escaped"]},
    ]
    imp_file = env_web.root / "scores" / "improvements.jsonl"
    imp_raw = "".join(json.dumps(r) + "\n" for r in props)
    imp_file.write_text(imp_raw)

    env_web.write_seed({
        "login": "tester",
        "pulls": {"org/inst": [
            {"number": 12, "title": "add untried builder m1", "state": "open", "draft": True, "merged": False},
            {"number": 13, "title": "add untried builder m2", "state": "open", "draft": False, "merged": False},
        ]},
        "issues": {"org/inst": [{"number": 14, "title": "improve: check escaped defects", "state": "open"}]},
    })

    code, data = env_web.call("GET", "/api/factories/inst/improvement")
    assert code == 200
    by_num = {p["number"]: p for p in data["proposals"]["items"]}
    assert by_num[12]["live_state"] == "open" and by_num[12]["draft"] is True
    assert by_num[14]["live_state"] == "open" and by_num[14]["category"] == "issue"

    # Second load within 60s hits proposals/dreaming cache with zero extra listing calls (visibility still re-verifies).
    env_web.clear_log()
    code, _ = env_web.call("GET", "/api/factories/inst/improvement")
    non_vis = [c for c in env_web.gh_calls()
               if not (c[:1] == ["api"] and len(c) >= 2 and c[1].startswith("repos/") and c[1].count("/") == 2)]
    assert code == 200 and non_vis == []

    # Manual refresh bypasses cache.
    code, _ = env_web.call("GET", "/api/factories/inst/improvement?refresh=1")
    assert code == 200 and len(env_web.gh_calls()) > 0

    # Mark draft PR #12 ready, then merge it.
    env_web.clear_log()
    code, body = env_web.call("POST", "/api/factories/inst/proposals",
                              {"id": "improve/pool-1", "repo": "org/inst", "number": 12, "kind": "pr", "action": "ready"})
    assert code == 200 and body["ok"] is True
    assert ["pr", "ready", "12", "--repo", "org/inst"] in env_web.gh_calls()

    code, body = env_web.call("POST", "/api/factories/inst/proposals",
                              {"id": "improve/pool-1", "repo": "org/inst", "number": 12, "kind": "pr", "action": "merge"})
    assert code == 200 and body["ok"] is True
    assert ["pr", "merge", "12", "--repo", "org/inst", "--merge"] in env_web.gh_calls()

    # Blank reason on PR reject is refused with HTTP 400 and zero gh calls.
    env_web.clear_log()
    code, body = env_web.call("POST", "/api/factories/inst/proposals",
                              {"repo": "org/inst", "number": 13, "kind": "pr", "action": "reject", "reason": "   "})
    assert code == 400 and env_web.gh_calls() == []

    # Valid reject on PR #13 and close on issue #14 invoke gh close with comment and log redacted decisions.
    code, _ = env_web.call("POST", "/api/factories/inst/proposals",
                           {"repo": "org/inst", "number": 13, "kind": "pr", "action": "reject",
                            "reason": f"duplicate model {TOKEN}"})
    assert code == 200
    code, _ = env_web.call("POST", "/api/factories/inst/proposals",
                           {"repo": "org/inst", "number": 14, "kind": "issue", "action": "close",
                            "reason": "already tracked in #99"})
    assert code == 200
    calls = env_web.gh_calls()
    assert any(c[:4] == ["pr", "close", "13", "--repo"] and "--comment" in c for c in calls)
    assert any(c[:4] == ["issue", "close", "14", "--repo"] and "--comment" in c for c in calls)

    # scores/improvements.jsonl is untouched on disk; scores/decisions.jsonl holds redacted records and passes check.
    assert imp_file.read_text() == imp_raw
    dec_text = (env_web.root / "scores" / "decisions.jsonl").read_text()
    assert TOKEN not in dec_text and "[redacted]" in dec_text
    assert hq.check_decisions(env_web.root) == []
    dec_records = [json.loads(line) for line in dec_text.splitlines() if line.strip()]
    assert {(d["target"], d["decision"], d["kind"]) for d in dec_records[-2:]} == {
        ("#13", "reject", "proposal"), ("#14", "close", "proposal"),
    }

    # Reload reflects live merged / rejected / closed states.
    code, reloaded = env_web.call("GET", "/api/factories/inst/improvement")
    assert code == 200
    states = {p["number"]: p["live_state"] for p in reloaded["proposals"]["items"]}
    assert states == {12: "merged", 13: "rejected", 14: "closed"}


def test_dreaming_prs_actions_and_degradation(env_web):
    """Proof row 3: dream/* PRs from brain repo, PR actions, and clean degradation without brain or when gh fails."""
    env_web.write_seed({
        "login": "tester",
        "pulls": {
            "org/hq-brain": [
                {"number": 5, "title": "Dream: compile lessons", "state": "open", "draft": True,
                 "html_url": "https://github.com/org/hq-brain/pull/5", "head": {"ref": "dream/2026-12-08"},
                 "updated_at": "2026-12-08T08:00:00Z"},
                {"number": 6, "title": "Manual edit", "state": "open", "draft": False,
                 "html_url": "https://github.com/org/hq-brain/pull/6", "head": {"ref": "feature/notes"}},
            ],
        },
    })
    code, data = env_web.call("GET", "/api/factories/inst/improvement")
    assert code == 200
    assert data["dreaming"]["repo"] == "org/hq-brain"
    assert [p["number"] for p in data["dreaming"]["items"]] == [5]  # non-dream PR #6 excluded

    code, _ = env_web.call("POST", "/api/factories/inst/dreaming",
                           {"repo": "org/hq-brain", "number": 5, "action": "ready"})
    assert code == 200
    code, _ = env_web.call("POST", "/api/factories/inst/dreaming",
                           {"repo": "org/hq-brain", "number": 5, "action": "reject", "reason": "stale summary"})
    assert code == 200
    code, after = env_web.call("GET", "/api/factories/inst/improvement")
    assert code == 200 and after["dreaming"]["items"][0]["state"] == "closed"

    # Factory without a brain degrades cleanly while Decisions still load.
    code, plain = env_web.call("GET", "/api/factories/plain/improvement")
    assert code == 200 and plain["dreaming"]["repo"] is None and plain["dreaming"]["missing"]

    # Failing gh shows a redacted warning while Lessons still renders and Decisions fails closed on unknown visibility.
    env_web.write_seed({"login": "tester", "fail": f"network down with {TOKEN}"})
    code, offline = env_web.call("GET", "/api/factories/inst/improvement?refresh=1")
    assert code == 200
    assert offline["dreaming"]["errors"] and "***" in offline["dreaming"]["errors"][0]
    assert TOKEN not in json.dumps(offline)
    assert len(offline["lessons"]["lessons"]) == 1
    assert offline["decisions"]["records"] == [] and "private_error" in offline["decisions"]


def test_wake_config_validation_and_save_commit_and_pr(env_web):
    """Proof row 4: edit all six wake fields, reject invalid values before git, save as commit and as PR."""
    before = git(env_web.root, "rev-parse", "HEAD")
    code, bad = env_web.call("POST", "/api/factories/inst/config",
                             {"mode": "commit", "edits": {"hq.yml": {"wake": {"lease_minutes": 0}}}})
    assert code == 400 and any("wake.lease_minutes must be a positive integer" in e for e in bad["errors"])
    assert git(env_web.root, "rev-parse", "HEAD") == before

    wake_vals = {
        "enabled": True, "lease_minutes": 45, "max_active": 2,
        "max_reclaims": 4, "missed_after_minutes": 90, "max_consecutive_failures": 6,
    }
    code, ok = env_web.call("POST", "/api/factories/inst/config",
                            {"mode": "commit", "edits": {"hq.yml": {"wake": wake_vals}}})
    assert code == 200 and ok["mode"] == "commit"
    committed = yaml.safe_load(git(env_web.root, "show", "HEAD:hq.yml"))
    assert committed["wake"] == wake_vals
    assert hq.check_root(env_web.root, "all")[0] == []

    code, pr = env_web.call("POST", "/api/factories/inst/config",
                            {"mode": "pr", "edits": {"hq.yml": {"wake": {**wake_vals, "max_active": 3}}}})
    assert code == 200 and pr["mode"] == "pr" and pr["url"] == "https://github.com/org/inst/pull/99"


def test_wake_status_caching_refresh_and_offline_degradation(env_web):
    """Proof row 5: live wake status shows heartbeat/leases/follow-ups, caches 60s, refreshes on ?refresh=1, degrades offline."""
    hb_comment = hq.wake.format_heartbeat_comment({
        "status": "healthy", "last_wake_at": "2026-12-08T10:00:00+00:00", "consecutive_failures": 1, "paused": False,
    })
    lease_comment = hq.wake.format_lease_comment({
        "state": "active", "holder": "wake-host", "expires_at": "2099-01-01T00:00:00+00:00", "reclaims": 0,
    })
    fu_comment = hq.wake.format_followup_comment({
        "state": "pending", "due_at": "2099-01-01T00:00:00+00:00", "reason": "check deploy",
    })
    env_web.write_seed({
        "login": "tester",
        "issues": {
            "org/inst": [{"number": 1, "title": "hq-wake-heartbeat", "state": "open", "labels": []}],
            "org/demo": [
                {"number": 7, "title": "Active issue", "state": "open", "labels": [{"name": "in-progress"}]},
                {"number": 8, "title": "Followup issue", "state": "open", "labels": []},
            ],
        },
        "comments": {
            "org/inst": [{"id": 100, "issue_url": "https://api.github.com/repos/org/inst/issues/1",
                          "created_at": "2026-12-08T10:00:00Z", "user": {"login": "tester"}, "body": hb_comment}],
            "org/demo": [
                {"id": 101, "issue_url": "https://api.github.com/repos/org/demo/issues/7",
                 "created_at": "2026-12-08T10:01:00Z", "user": {"login": "tester"}, "body": lease_comment},
                {"id": 102, "issue_url": "https://api.github.com/repos/org/demo/issues/8",
                 "created_at": "2026-12-08T10:02:00Z", "user": {"login": "tester"}, "body": fu_comment},
            ],
        },
        "workflows": {"org/inst": []},
    })

    code, s = env_web.call("GET", "/api/factories/inst/settings")
    assert code == 200
    ws = s["wake_status"]
    assert ws["heartbeat"]["issue_number"] == 1
    assert ws["heartbeat"]["last_wake_at"] == "2026-12-08T10:00:00+00:00"
    assert ws["heartbeat"]["consecutive_failures"] == 1
    assert [(x["repo"], x["number"]) for x in ws["leases"]] == [("org/demo", 7)]
    assert [(x["repo"], x["number"], x["reason"]) for x in ws["followups"]] == [("org/demo", 8, "check deploy")]

    # Second load within 60s hits cache with zero extra gh calls.
    env_web.clear_log()
    code, _ = env_web.call("GET", "/api/factories/inst/settings")
    assert code == 200 and env_web.gh_calls() == []

    # Refresh performs a fresh scan.
    code, _ = env_web.call("GET", "/api/factories/inst/settings?refresh=1")
    assert code == 200 and len(env_web.gh_calls()) > 0

    # Offline failure shows redacted warning while hq.yml config stays editable.
    env_web.write_seed({"login": "tester", "fail": f"unreachable with {TOKEN}"})
    code, offline = env_web.call("GET", "/api/factories/inst/settings?refresh=1")
    assert code == 200
    assert offline["wake_status"]["errors"] and "***" in offline["wake_status"]["errors"][0]
    assert TOKEN not in json.dumps(offline)
    assert offline["switches"]["name"] == "inst" and "defaults" in offline["wake"]


def test_workflows_live_state_toggle_dispatch_and_fallback(env_web):
    """Proof row 6: live workflow state, toggle enable/disable, Run now for workflow_dispatch only, read-only fallback."""
    env_web.write_seed({
        "login": "tester",
        "workflows": {
            "org/inst": [
                {"id": 1, "name": "Wake", "path": ".github/workflows/wake.yml", "state": "active"},
                {"id": 2, "name": "CI", "path": ".github/workflows/ci.yml", "state": "active"},
            ],
        },
    })
    code, s = env_web.call("GET", "/api/factories/inst/settings")
    assert code == 200 and s["workflows_meta"]["writable"] is True
    by_file = {w["file"]: w for w in s["workflows"]}
    assert by_file["wake.yml"]["enabled"] is True and by_file["wake.yml"]["can_dispatch"] is True
    assert by_file["ci.yml"]["enabled"] is True and by_file["ci.yml"]["can_dispatch"] is False

    env_web.clear_log()
    assert env_web.call("POST", "/api/factories/inst/workflows", {"file": "wake.yml", "action": "disable"})[0] == 200
    assert env_web.call("POST", "/api/factories/inst/workflows", {"file": "wake.yml", "action": "enable"})[0] == 200
    assert env_web.call("POST", "/api/factories/inst/workflows", {"file": "wake.yml", "action": "run"})[0] == 200
    calls = env_web.gh_calls()
    assert ["workflow", "disable", "wake.yml", "--repo", "org/inst"] in calls
    assert ["workflow", "enable", "wake.yml", "--repo", "org/inst"] in calls
    assert ["workflow", "run", "wake.yml", "--repo", "org/inst"] in calls

    # Non-dispatch workflow refuses run with zero gh calls.
    env_web.clear_log()
    code, err = env_web.call("POST", "/api/factories/inst/workflows", {"file": "ci.yml", "action": "run"})
    assert code == 400 and "workflow_dispatch" in err["error"] and env_web.gh_calls() == []

    # Permission error degrades cleanly to read-only with redacted warning.
    env_web.write_seed({"login": "tester", "fail_commands": {"workflow list": f"HTTP 403 denied {TOKEN}"}})
    code, ro = env_web.call("GET", "/api/factories/inst/settings?refresh=1")
    assert code == 200 and ro["workflows_meta"]["writable"] is False
    assert "***" in ro["workflows_meta"]["warning"] and TOKEN not in json.dumps(ro)

    # Factory with no GitHub origin is read-only with zero gh calls.
    env_web.clear_log()
    code, plain = env_web.call("GET", "/api/factories/plain/settings")
    assert code == 200 and plain["workflows_meta"]["writable"] is False and "GitHub origin" in plain["workflows_meta"]["warning"]


def test_automation_write_scoping_origin_and_secret_redaction(env_web):
    """Proof row 7: out-of-scope targets and non-local Origins are refused with zero gh writes; gh tokens mask as ***."""
    env_web.write_seed({
        "login": "tester",
        "pulls": {"org/hq-brain": [{"number": 6, "title": "Not a dream PR", "state": "open", "head": {"ref": "main"}}]},
    })
    cases = [
        ("/api/factories/inst/proposals", {"repo": "other/repo", "number": 1, "kind": "pr", "action": "merge"}, None, {400, 404}),
        ("/api/factories/inst/proposals", {"repo": "org/inst", "number": 999, "kind": "pr", "action": "ready"}, None, {400, 404}),
        ("/api/factories/inst/dreaming", {"repo": "other/brain", "number": 5, "action": "merge"}, None, {400, 404}),
        ("/api/factories/inst/dreaming", {"repo": "org/hq-brain", "number": 6, "action": "merge"}, None, {400, 404}),
        ("/api/factories/inst/dreaming", {"repo": "org/hq-brain", "number": 999, "action": "merge"}, None, {400, 404}),
        ("/api/factories/inst/workflows", {"file": "../hq.yml", "action": "disable"}, None, {400, 404}),
        ("/api/factories/inst/workflows", {"file": "/etc/passwd", "action": "disable"}, None, {400, 404}),
        ("/api/factories/inst/workflows", {"file": "missing.yml", "action": "disable"}, None, {400, 404}),
        ("/api/factories/inst/workflows", {"file": "wake.yml", "action": "disable"}, {"Origin": "https://evil.example"}, {403}),
        ("/api/factories/inst/proposals", {"repo": "org/inst", "number": 12, "kind": "pr", "action": "ready"},
         {"Origin": "https://evil.example"}, {403}),
        ("/api/factories/inst/dreaming", {"repo": "org/hq-brain", "number": 5, "action": "ready"},
         {"Origin": "https://evil.example"}, {403}),
    ]
    for path, body, headers, want_codes in cases:
        env_web.clear_log()
        code, _ = env_web.call("POST", path, body, headers=headers)
        assert code in want_codes, (path, body, headers, code)
        writes = [c for c in env_web.gh_calls() if c and c[0] != "api"]
        assert writes == [], (path, body, writes)

    env_web.write_seed({"login": "tester", "fail_commands": {"workflow disable": f"HTTP 403 bad creds {TOKEN}"}})
    code, err = env_web.call("POST", "/api/factories/inst/workflows", {"file": "wake.yml", "action": "disable"})
    assert code == 400 and "***" in err["error"] and TOKEN not in err["error"]


def test_reopened_proposal_pr_and_issue_show_live_open_state(env_web):
    """Regression for check-1#1: rejected PRs and closed issues reopened on GitHub show live open state and accept actions."""
    props = [
        {"v": 1, "id": "improve/pool-merged", "at": "2026-12-06T10:00:00+00:00", "key": "pool: m0", "category": "pool",
         "kind": "pr", "repo": "org/inst", "url": "https://github.com/org/inst/pull/20",
         "title": "already merged PR", "state": "merged", "evidence": ["merged"]},
        {"v": 1, "id": "improve/pool-reopened", "at": "2026-12-07T10:00:00+00:00", "key": "pool: m1", "category": "pool",
         "kind": "pr", "repo": "org/inst", "url": "https://github.com/org/inst/pull/21",
         "title": "reopened proposal PR", "state": "rejected", "evidence": ["reopened"]},
        {"v": 1, "id": "issue:https://github.com/org/inst/issues/22", "at": "2026-12-07T11:00:00+00:00",
         "key": "research: reopened", "category": "issue", "kind": "issue", "repo": "org/inst",
         "url": "https://github.com/org/inst/issues/22", "title": "reopened proposal issue",
         "state": "closed", "evidence": ["reopened"]},
    ]
    (env_web.root / "scores" / "improvements.jsonl").write_text("".join(json.dumps(r) + "\n" for r in props))
    env_web.write_seed({
        "login": "tester",
        "pulls": {"org/inst": [
            {"number": 21, "title": "reopened proposal PR", "state": "open", "draft": True, "merged": False},
        ]},
        "issues": {"org/inst": [
            {"number": 22, "title": "reopened proposal issue", "state": "open"},
        ]},
    })

    code, data = env_web.call("GET", "/api/factories/inst/improvement?refresh=1")
    assert code == 200
    by_num = {p["number"]: p for p in data["proposals"]["items"]}
    assert by_num[20]["live_state"] == "merged"
    assert by_num[21]["live_state"] == "open" and by_num[21]["draft"] is True
    assert by_num[22]["live_state"] == "open"

    # Reopened proposals accept write actions cleanly.
    assert env_web.call("POST", "/api/factories/inst/proposals",
                        {"repo": "org/inst", "number": 21, "kind": "pr", "action": "ready"})[0] == 200
    assert env_web.call("POST", "/api/factories/inst/proposals",
                        {"repo": "org/inst", "number": 22, "kind": "issue", "action": "close",
                         "reason": "re-closing after check"})[0] == 200


def test_workflow_network_failure_returns_read_only_and_drops_cache(env_web):
    """Regression for check-1#2: network error on workflow write flags read_only and invalidates cached workflow state."""
    env_web.write_seed({
        "login": "tester",
        "workflows": {"org/inst": [
            {"id": 1, "name": "Wake", "path": ".github/workflows/wake.yml", "state": "active"},
        ]},
    })
    code, initial = env_web.call("GET", "/api/factories/inst/settings")
    assert code == 200 and initial["workflows_meta"]["writable"] is True

    # GitHub becomes unreachable after Settings loads.
    env_web.write_seed({"login": "tester", "fail": "Post https://api.github.com: dial tcp: connection refused"})
    code, err = env_web.call("POST", "/api/factories/inst/workflows", {"file": "wake.yml", "action": "disable"})
    assert code == 400 and err.get("read_only") is True and "connection refused" in err["error"]

    # Reloading Settings without ?refresh=1 re-checks GitHub and stays read-only.
    code, reloaded = env_web.call("GET", "/api/factories/inst/settings")
    assert code == 200 and reloaded["workflows_meta"]["writable"] is False
    assert "connection refused" in (reloaded["workflows_meta"]["warning"] or "")
