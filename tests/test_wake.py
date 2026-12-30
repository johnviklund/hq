"""`hq wake`: unattended lease reclaim, host launch, follow-ups, heartbeat, schedules and config validation."""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import hq
import pytest
import wake
import yaml

REPO = Path(__file__).resolve().parent.parent
HQ = Path(hq.__file__).resolve()

STUB_GH = """#!/usr/bin/env python3
import fcntl, json, os, sys
from urllib.parse import unquote

state_file = os.environ["STUB_GH_STATE"]
lock_file = state_file + ".lock"

def with_state(fn):
    with open(lock_file, "a+") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        with open(state_file, "r", encoding="utf-8") as f:
            st = json.load(f)
        res, code = fn(st)
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump(st, f)
        return res, code

args = sys.argv[1:]
if not args or args[0] != "api":
    print(f"unsupported gh command: {args}", file=sys.stderr)
    sys.exit(2)

method = None
paginate = False
slurp = False
fields = {}
path = None
i = 1
while i < len(args):
    a = args[i]
    if a == "-X":
        method = args[i + 1].upper()
        i += 2
    elif a == "--paginate":
        paginate = True
        i += 1
    elif a == "--slurp":
        slurp = True
        i += 1
    elif a == "--allow-escape-sequences":
        i += 1
    elif a in ("-f", "-F"):
        k, v = args[i + 1].split("=", 1)
        fields.setdefault(k, []).append(v)
        i += 2
    elif not a.startswith("-") and path is None:
        path = a.lstrip("/")
        i += 1
    else:
        i += 1

if method is None:
    method = "POST" if fields else "GET"

def handle(st):
    st.setdefault("calls", []).append({"method": method, "path": path, "fields": fields})
    if method != "GET":
        st.setdefault("writes", []).append({"method": method, "path": path, "fields": fields})

    if path == "user":
        return {"login": st.get("user", "wakebot")}, 0

    parts = path.split("/")
    if len(parts) < 3 or parts[0] != "repos":
        return {"message": f"not found: {path}"}, 1

    nwo = f"{parts[1]}/{parts[2]}"
    if nwo in st.get("fail_repos", []):
        print(f"HTTP 500 simulated failure for {nwo}", file=sys.stderr)
        return None, 1

    repo = st.setdefault("repos", {}).setdefault(nwo, {"issues": [], "pulls": [], "comments": [], "permissions": {}})

    # Repo metadata (default_branch)
    if len(parts) == 3 and method == "GET":
        return {"full_name": nwo, "default_branch": repo.get("default_branch", "main")}, 0

    # Commit lookup (default branch tip)
    if len(parts) == 5 and parts[3] == "commits" and method == "GET":
        ref = unquote(parts[4])
        tips = repo.get("commits") or {}
        sha = tips.get(ref) or repo.get("tip_sha") or ("1" * 40)
        return {"sha": sha}, 0

    # Collaborator permission lookup
    if len(parts) == 6 and parts[3] == "collaborators" and parts[5] == "permission":
        login = parts[4]
        perm = repo.get("permissions", {}).get(login)
        if perm is None:
            print("HTTP 404 Not Found", file=sys.stderr)
            return None, 1
        return {"permission": perm}, 0

    # List issues / create issue
    if len(parts) == 4 and parts[3] == "issues":
        if method == "GET":
            wanted = (fields.get("state") or ["open"])[0]
            out = [x for x in repo["issues"] if wanted == "all" or x.get("state", "open") == wanted]
            return ([out] if slurp else out), 0
        if method == "POST":
            num = st.get("next_issue", 100)
            st["next_issue"] = num + 1
            item = {
                "number": num,
                "title": (fields.get("title") or [""])[0],
                "body": (fields.get("body") or [""])[0],
                "state": "open",
                "labels": [],
                "assignees": [],
                "user": {"login": st.get("user", "wakebot")},
                "html_url": f"https://github.com/{nwo}/issues/{num}",
            }
            repo["issues"].append(item)
            return item, 0

    # List pulls / get pull
    if len(parts) == 4 and parts[3] == "pulls" and method == "GET":
        wanted = (fields.get("state") or ["open"])[0]
        out = [x for x in repo["pulls"] if wanted == "all" or x.get("state", "open") == wanted]
        return ([out] if slurp else out), 0

    if len(parts) == 5 and parts[3] == "pulls" and parts[4].isdigit() and method == "GET":
        num = int(parts[4])
        for p in repo["pulls"]:
            if p["number"] == num:
                return p, 0
        print("HTTP 404 Not Found", file=sys.stderr)
        return None, 1

    # Repo-wide issue comments
    if len(parts) == 5 and parts[3] == "issues" and parts[4] == "comments" and method == "GET":
        out = repo["comments"]
        return ([out] if slurp else out), 0

    # Patch comment by id
    if len(parts) == 6 and parts[3] == "issues" and parts[4] == "comments" and parts[5].isdigit() and method == "PATCH":
        cid = int(parts[5])
        for c in repo["comments"]:
            if c["id"] == cid:
                c["body"] = (fields.get("body") or [""])[0]
                return c, 0
        print("HTTP 404 Not Found", file=sys.stderr)
        return None, 1

    # Single issue GET / PATCH
    if len(parts) == 5 and parts[3] == "issues" and parts[4].isdigit():
        num = int(parts[4])
        # Optional live flip hook for Proof row 4
        flip_key = f"{nwo}#{num}"
        if method == "GET" and flip_key in st.get("flip_on_get", {}):
            extra_lbl = st["flip_on_get"].pop(flip_key)
            for item in repo["issues"]:
                if item["number"] == num:
                    if not any(l["name"] == extra_lbl for l in item["labels"]):
                        item["labels"].append({"name": extra_lbl})
        if method == "GET" and flip_key in st.get("inject_pr_on_get", {}):
            repo["pulls"].append(st["inject_pr_on_get"].pop(flip_key))
        if method == "GET" and flip_key in st.get("mutate_on_get", {}):
            mut = st["mutate_on_get"].pop(flip_key)
            for item in repo["issues"]:
                if item["number"] == num:
                    for lbl in mut.get("remove_labels", []):
                        item["labels"] = [l for l in item["labels"] if l["name"] != lbl]
                    for lbl in mut.get("add_labels", []):
                        if not any(l["name"] == lbl for l in item["labels"]):
                            item["labels"].append({"name": lbl})
                    if "state" in mut:
                        item["state"] = mut["state"]
            if "edit_spec_append" in mut:
                for c in reversed(repo["comments"]):
                    if c["issue_url"].endswith(f"/{num}") and c["body"].startswith("<!-- jflow:spec"):
                        c["body"] = c["body"] + mut["edit_spec_append"]
                        break
            if "move_tip" in mut:
                repo["tip_sha"] = mut["move_tip"]
            if "inject_pr" in mut:
                repo["pulls"].append(mut["inject_pr"])
            if "add_comment" in mut:
                repo["comments"].append(mut["add_comment"])
        for item in repo["issues"]:
            if item["number"] == num:
                if method == "GET":
                    return item, 0
                if method == "PATCH":
                    if "state" in fields:
                        item["state"] = fields["state"][0]
                    return item, 0
        for p in repo["pulls"]:
            if p["number"] == num and method == "GET":
                return dict(p, pull_request={"url": f"https://api.github.com/repos/{nwo}/pulls/{num}"}), 0
        print("HTTP 404 Not Found", file=sys.stderr)
        return None, 1

    # Single issue comments GET / POST
    if len(parts) == 6 and parts[3] == "issues" and parts[4].isdigit() and parts[5] == "comments":
        num = int(parts[4])
        if method == "GET":
            out = [c for c in repo["comments"] if c["issue_url"].endswith(f"/{num}")]
            return ([out] if slurp else out), 0
        if method == "POST":
            cid = st.get("next_comment", 1000)
            st["next_comment"] = cid + 1
            c = {
                "id": cid,
                "created_at": f"2026-12-07T20:00:{cid % 60:02d}Z",
                "body": (fields.get("body") or [""])[0],
                "user": {"login": st.get("user", "wakebot")},
                "issue_url": f"https://api.github.com/repos/{nwo}/issues/{num}",
            }
            repo["comments"].append(c)
            return c, 0

    # Add labels POST
    if len(parts) == 6 and parts[3] == "issues" and parts[4].isdigit() and parts[5] == "labels" and method == "POST":
        num = int(parts[4])
        to_add = fields.get("labels[]", [])
        for item in repo["issues"]:
            if item["number"] == num:
                have = {l["name"] for l in item["labels"]}
                for name in to_add:
                    if name not in have:
                        item["labels"].append({"name": name})
                return item["labels"], 0
        print("HTTP 404 Not Found", file=sys.stderr)
        return None, 1

    # Delete label
    if len(parts) == 7 and parts[3] == "issues" and parts[4].isdigit() and parts[5] == "labels" and method == "DELETE":
        num = int(parts[4])
        name = unquote(parts[6])
        for item in repo["issues"]:
            if item["number"] == num:
                before = len(item["labels"])
                item["labels"] = [l for l in item["labels"] if l["name"] != name]
                if len(item["labels"]) == before:
                    print("HTTP 404 Label does not exist", file=sys.stderr)
                    return None, 1
                return {}, 0
        print("HTTP 404 Not Found", file=sys.stderr)
        return None, 1

    print(f"unhandled gh api call: {method} {path}", file=sys.stderr)
    return None, 1

res, code = with_state(handle)
if code != 0:
    sys.exit(code)
print(json.dumps(res))
"""

STUB_CONDUCTOR = """import json, os, sys, time
if "--help" in sys.argv:
    print("usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}] [--lane L] [--selection-policy P]")
    sys.exit(0)
log_path = os.environ["STUB_CONDUCTOR_LOG"]
with open(log_path, "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:]}) + "\\n")
started = os.environ.get("STUB_CONDUCTOR_STARTED")
if started:
    open(started, "w", encoding="utf-8").write("started")
wait_for = os.environ.get("STUB_CONDUCTOR_RELEASE")
if wait_for:
    deadline = time.time() + 15
    while not os.path.exists(wait_for) and time.time() < deadline:
        time.sleep(0.05)
sleep_s = float(os.environ.get("STUB_CONDUCTOR_SLEEP", "0"))
if sleep_s > 0:
    time.sleep(sleep_s)
sys.exit(int(os.environ.get("STUB_CONDUCTOR_EXIT", "0")))
"""


def make_issue(num: int, title: str, labels: list[str] | None = None, state: str = "open", body: str = "") -> dict:
    return {
        "number": num,
        "title": title,
        "body": body,
        "state": state,
        "labels": [{"name": lbl} for lbl in (labels or [])],
        "assignees": [],
        "user": {"login": "owner"},
        "html_url": f"https://github.com/org/demo/issues/{num}",
    }


def make_pr(num: int, title: str, labels: list[str] | None = None, draft: bool = False,
            head_repo: str | None = "org/demo", ref: str = "topic", body: str = "",
            state: str = "open", base_ref: str = "main", merged_at: str | None = None,
            merged: bool = False) -> dict:
    return {
        "number": num,
        "title": title,
        "body": body,
        "state": state,
        "draft": draft,
        "merged_at": merged_at,
        "merged": merged,
        "labels": [{"name": lbl} for lbl in (labels or [])],
        "head": {"ref": ref, "repo": {"full_name": head_repo} if head_repo is not None else None},
        "base": {"ref": base_ref},
        "user": {"login": "contributor"},
        "assignees": [],
    }


DEFAULT_TIP = "1111111111111111111111111111111111111111"
DEFAULT_PROOF = (
    "| # | Claim | Surface | Check | Pass signal | Kind | Base |\n"
    "|---|---|---|---|---|---|---|\n"
    "| 1 | Works as specified | `hq wake` | Run test | Passes | new | red |\n"
)


def make_spec_comments(
    cid_start: int,
    nwo: str,
    num: int,
    base_sha: str = DEFAULT_TIP,
    *,
    status: str = "ready",
    proof_table: str = DEFAULT_PROOF,
    spec_login: str = "wakebot",
    record_login: str | None = None,
    include_record: bool = True,
    tamper_spec: str = "",
    after: str | None = None,
    created_at: str = "2026-12-07T18:00:00Z",
    record_created_at: str = "2026-12-07T18:00:05Z",
) -> list[dict]:
    """Build GitHub-mode `jflow:spec` and matching `jflow:record` comments for tests."""
    after_line = f"After: {after}\n" if after else ""
    spec_body = (
        f"<!-- jflow:spec v1 sha={base_sha} -->\n"
        f"# issue-{num}\n"
        f"Status: {status}\n"
        f"Base: {base_sha}\n"
        f"{after_line}"
        f"Serves: test\n\n"
        f"## Problem\nTest problem.\n\n"
        f"## Goals\n1. Test goal.\n\n"
        f"## Non-goals\n- none\n\n"
        f"## Constraints\n- Gate: none\n\n"
        f"## Proof\n{proof_table}\n"
        f"## Human checks\n- none\n"
    )
    spec_sha256 = hashlib.sha256(spec_body.replace("\r\n", "\n").encode("utf-8")).hexdigest()
    comments = [
        make_comment(cid_start, nwo, num, spec_body + tamper_spec, login=spec_login, created_at=created_at),
    ]
    if include_record:
        rec = {
            "v": 1,
            "step": "spec",
            "at": record_created_at,
            "sha": base_sha,
            "model": "test-model",
            "effort": "high",
            "session": "fresh",
            "skill": "jflow@test",
            "spec_sha256": spec_sha256,
        }
        rec_body = f"<!-- jflow:record v1 sha={base_sha} -->\n```json\n{json.dumps(rec)}\n```\n"
        comments.append(
            make_comment(
                cid_start + 1, nwo, num, rec_body,
                login=spec_login if record_login is None else record_login,
                created_at=record_created_at,
            ),
        )
    return comments


def make_comment(cid: int, nwo: str, num: int, body: str, login: str = "wakebot",
                 created_at: str = "2026-12-07T19:00:00Z") -> dict:
    return {
        "id": cid,
        "created_at": created_at,
        "body": body,
        "user": {"login": login},
        "issue_url": f"https://api.github.com/repos/{nwo}/issues/{num}",
    }


def git_init_repo(path: Path, nwo: str) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    for cmd in (["init", "-q", "-b", "main"], ["remote", "add", "origin", f"git@github.com:{nwo}.git"],
                ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git", "-C", str(path), *cmd], check=True, env=env)
    return path


class WakeEnv:
    def __init__(self, tmp_path: Path, repos: list[str], wake_cfg: dict | None = None):
        self.tmp = tmp_path
        self.bin_dir = tmp_path / "bin"
        self.bin_dir.mkdir()
        gh_path = self.bin_dir / "gh"
        gh_path.write_text(STUB_GH, encoding="utf-8")
        gh_path.chmod(gh_path.stat().st_mode | stat.S_IEXEC)

        self.conductor = tmp_path / "stub_conductor.py"
        self.conductor.write_text(STUB_CONDUCTOR, encoding="utf-8")
        self.conductor_log = tmp_path / "conductor.jsonl"

        self.state_file = tmp_path / "gh_state.json"
        self.write_gh_state({
            "user": "wakebot",
            "repos": {
                r: {
                    "default_branch": "main",
                    "tip_sha": DEFAULT_TIP,
                    "issues": [],
                    "pulls": [],
                    "comments": [],
                    "permissions": {"owner": "admin"},
                }
                for r in repos
            },
        })

        self.inst = tmp_path / "work" / "inst"
        self.inst.mkdir(parents=True)
        cfg = {
            "schema_version": 1,
            "name": "inst",
            "gate_label": "needs-human",
            "gate_column": "Escalated",
            "jev": True,
            "hosted_agents": True,
            "repos": repos,
            "lanes": hq.DEFAULT_LANES,
            "default_lane": "jflow",
        }
        if wake_cfg is not None:
            cfg["wake"] = wake_cfg
        (self.inst / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        self.checkouts: dict[str, Path] = {}
        short_counts: dict[str, int] = {}
        for r in repos:
            short = r.split("/", 1)[1]
            short_counts[short] = short_counts.get(short, 0) + 1
        repo_map: dict[str, str] = {}
        for r in repos:
            short = r.split("/", 1)[1]
            folder = r.replace("/", "_") if short_counts[short] > 1 else short
            self.checkouts[r] = git_init_repo(tmp_path / "work" / folder, r)
            if short_counts[short] > 1:
                repo_map[r] = str(self.checkouts[r])
        if repo_map:
            (self.inst / ".hq").mkdir(parents=True, exist_ok=True)
            (self.inst / ".hq" / "repos.yml").write_text(yaml.safe_dump(repo_map, sort_keys=False), encoding="utf-8")

    def write_gh_state(self, data: dict) -> None:
        self.state_file.write_text(json.dumps(data), encoding="utf-8")

    def read_gh_state(self) -> dict:
        # The stub holds this lock while replacing the JSON contents during lease renewal.
        with open(str(self.state_file) + ".lock", "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            return json.loads(self.state_file.read_text(encoding="utf-8"))

    def env(self, extra: dict | None = None) -> dict:
        env = {k: v for k, v in os.environ.items() if k not in ("HQ_ROOT", "JFLOW_CONFIG", "HQ_WAKE_RENEW_SECONDS")}
        env.update({
            "PATH": f"{self.bin_dir}:{os.environ.get('PATH', '')}",
            "STUB_GH_STATE": str(self.state_file),
            "STUB_CONDUCTOR_LOG": str(self.conductor_log),
            "HQ_CONDUCTOR": str(self.conductor),
            "XDG_STATE_HOME": str(self.tmp / "state"),
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
        })
        if extra:
            env.update(extra)
        return env

    def run(self, *args: str, extra_env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(HQ), "--root", str(self.inst), *args],
            capture_output=True, text=True, env=self.env(extra_env),
        )

    def popen(self, *args: str, extra_env: dict | None = None) -> subprocess.Popen:
        return subprocess.Popen(
            [sys.executable, str(HQ), "--root", str(self.inst), *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env(extra_env),
        )

    def conductor_calls(self) -> list[dict]:
        if not self.conductor_log.exists():
            return []
        return [json.loads(line) for line in self.conductor_log.read_text(encoding="utf-8").splitlines() if line.strip()]


# ---------------------------------------------------------------- Proof row 1

def test_reclaim_expired_leases_and_schedule_files(tmp_path):
    """Proof row 1: reclaim returns 1st expiry to ready-for-agent, escalates 3rd to needs-human, ignores untrusted."""
    w = WakeEnv(tmp_path, ["org/demo"])
    now = dt.datetime(2026, 12, 7, 22, 0, 0, tzinfo=dt.timezone.utc)
    expired = (now - dt.timedelta(minutes=5)).isoformat()
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(1, "First expiry", ["in-progress"]),
        make_issue(2, "Third expiry", ["in-progress"]),
        make_issue(3, "Untrusted lease comment", ["in-progress"]),
    ]
    st["repos"]["org/demo"]["comments"] = [
        make_comment(10, "org/demo", 1, wake.format_lease_comment({"v": 1, "state": "active", "reclaims": 0, "expires_at": expired})),
        make_comment(11, "org/demo", 2, wake.format_lease_comment({"v": 1, "state": "active", "reclaims": 2, "expires_at": expired})),
        make_comment(12, "org/demo", 3, wake.format_lease_comment({"v": 1, "state": "active", "reclaims": 0, "expires_at": expired}), login="stranger"),
    ]
    w.write_gh_state(st)

    res = w.run("wake", "--reclaim-only", "--force", "--now", now.isoformat(), "--json")
    assert res.returncode == 0, res.stderr + res.stdout
    out = json.loads(res.stdout)
    assert [(x["number"], x["reclaims"], x["label"]) for x in out["reclaimed"]] == [(1, 1, "ready-for-agent")]
    assert [(x["number"], x["reclaims"], x["state"], x["label"]) for x in out["escalated"]] == [(2, 3, "escalated", "needs-human")]

    after = w.read_gh_state()["repos"]["org/demo"]
    issues = {i["number"]: [lbl["name"] for lbl in i["labels"]] for i in after["issues"]}
    assert issues[1] == ["ready-for-agent"]
    assert issues[2] == ["needs-human"]
    assert issues[3] == ["in-progress"]  # untrusted comment ignored

    # In-place updates kept comment count at 3 with the original IDs.
    assert len(after["comments"]) == 3
    by_id = {c["id"]: c["body"] for c in after["comments"]}
    c1 = wake.parse_marker_comment(by_id[10], "lease")
    c2 = wake.parse_marker_comment(by_id[11], "lease")
    assert c1["reclaims"] == 1 and c1["state"] == "reclaimed"
    assert c2["reclaims"] == 3 and c2["state"] == "escalated"

    # Both schedule files exist and invoke `hq wake`.
    service = (REPO / "systemd" / "hq-wake.service").read_text(encoding="utf-8")
    timer = (REPO / "systemd" / "hq-wake.timer").read_text(encoding="utf-8")
    workflow = (REPO / ".github" / "workflows" / "wake.yml").read_text(encoding="utf-8")
    assert "ExecStart=hq wake" in service
    assert "OnUnitActiveSec=" in timer and "WantedBy=timers.target" in timer
    assert "hq.py wake --reclaim-only" in workflow


# ---------------------------------------------------------------- Proof row 2

def test_host_wake_claim_renew_capacity_and_release(tmp_path):
    """Proof row 2: claims top ready issue with in-place lease, renews during conduct, enforces max_active, releases."""
    w = WakeEnv(tmp_path, ["org/demo"])
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(10, "Top ready", ["ready-for-agent"]),
        make_issue(11, "Second ready", ["ready-for-agent"]),
    ]
    st["repos"]["org/demo"]["comments"] = [
        *make_spec_comments(100, "org/demo", 10),
        *make_spec_comments(110, "org/demo", 11),
    ]
    w.write_gh_state(st)

    started = tmp_path / "started"
    release = tmp_path / "release"
    proc = w.popen(
        "wake", "--force", "--lease-minutes", "1", "--renew-seconds", "0.15", "--json",
        extra_env={"STUB_CONDUCTOR_STARTED": str(started), "STUB_CONDUCTOR_RELEASE": str(release)},
    )
    deadline = time.time() + 10
    while not started.exists() and time.time() < deadline:
        time.sleep(0.05)
    assert started.exists(), "stub conductor never started"

    # Wait past at least one renewal tick while conductor is running.
    renew_deadline = time.time() + 5
    while time.time() < renew_deadline:
        comments = w.read_gh_state()["repos"]["org/demo"]["comments"]
        leases = [wake.parse_marker_comment(c["body"], "lease") for c in comments]
        if any(p and p.get("renewals", 0) >= 1 for p in leases):
            break
        time.sleep(0.05)

    # Second concurrent wake must see active lease and skip with at_capacity.
    second = w.run("wake", "--force", "--json")
    assert second.returncode == 0, second.stderr
    second_out = json.loads(second.stdout)
    assert second_out["status"] == "at_capacity"
    assert second_out["claimed"] is None
    assert any(s["reason"] == "at_capacity" for s in second_out["skipped"])

    # Let the first conductor exit cleanly.
    release.write_text("go", encoding="utf-8")
    stdout, stderr = proc.communicate(timeout=10)
    assert proc.returncode == 0, stderr + stdout
    first_out = json.loads(stdout)
    assert first_out["claimed"]["number"] == 10
    assert first_out["claimed"]["renewals"] >= 1
    assert len(w.conductor_calls()) == 1

    # One lease comment on #10 updated in place for renewal and release; in-progress removed.
    after = w.read_gh_state()["repos"]["org/demo"]
    lease_comments = [
        c for c in after["comments"]
        if c["issue_url"].endswith("/10") and wake.parse_marker_comment(c["body"], "lease")
    ]
    assert len(lease_comments) == 1
    final_lease = wake.parse_marker_comment(lease_comments[0]["body"], "lease")
    assert final_lease["state"] == "released" and final_lease["renewals"] >= 1
    issue10 = next(i for i in after["issues"] if i["number"] == 10)
    assert "in-progress" not in [lbl["name"] for lbl in issue10["labels"]]


# ---------------------------------------------------------------- Proof row 3

def test_disabled_default_and_dry_run_zero_writes(tmp_path):
    """Proof row 3: disabled by default with zero writes; --dry-run previews reclaim and claim with zero writes."""
    w = WakeEnv(tmp_path, ["org/demo"])
    now = dt.datetime(2026, 12, 7, 22, 0, 0, tzinfo=dt.timezone.utc)
    expired = (now - dt.timedelta(minutes=5)).isoformat()
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(1, "Expired", ["in-progress"]),
        make_issue(2, "Ready work", ["ready-for-agent"]),
    ]
    st["repos"]["org/demo"]["comments"] = [
        make_comment(10, "org/demo", 1, wake.format_lease_comment({"v": 1, "state": "active", "reclaims": 0, "expires_at": expired})),
        *make_spec_comments(20, "org/demo", 2),
    ]
    w.write_gh_state(st)

    disabled = w.run("wake", "--json")
    assert disabled.returncode == 0, disabled.stderr
    assert json.loads(disabled.stdout)["status"] == "disabled"
    assert w.read_gh_state().get("writes", []) == []
    assert not (w.inst / ".hq" / "wake-state.json").exists()

    dry = w.run("wake", "--dry-run", "--force", "--now", now.isoformat(), "--json")
    assert dry.returncode == 0, dry.stderr
    dry_out = json.loads(dry.stdout)
    assert dry_out["reclaimed"][0]["number"] == 1 and dry_out["reclaimed"][0]["planned"] is True
    assert dry_out["claimed"]["number"] == 2 and dry_out["claimed"]["planned"] is True
    assert w.read_gh_state().get("writes", []) == []
    assert not (w.inst / ".hq" / "wake-state.json").exists()
    assert w.conductor_calls() == []


# ---------------------------------------------------------------- Proof row 4

def test_live_recheck_conductor_lock_and_refused_targets(tmp_path):
    """Proof row 4: respects active conductor.lock, skips issue flipped to needs-human on re-check, refuses fork/draft PR."""
    w = WakeEnv(tmp_path, ["org/demo"])
    now = dt.datetime(2026, 12, 7, 22, 0, 0, tzinfo=dt.timezone.utc)
    expired = (now - dt.timedelta(minutes=10)).isoformat()
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(1, "Locked expired", ["in-progress"]),
        make_issue(2, "Flips to needs-human", ["ready-for-agent"]),
    ]
    st["repos"]["org/demo"]["pulls"] = [
        make_pr(3, "Fork PR", ["ready-for-agent"], head_repo="outsider/demo"),
        make_pr(4, "Draft PR", ["ready-for-agent"], draft=True, head_repo="org/demo"),
    ]
    st["repos"]["org/demo"]["comments"] = [
        make_comment(10, "org/demo", 1, wake.format_lease_comment({"v": 1, "state": "active", "reclaims": 0, "expires_at": expired})),
        *make_spec_comments(20, "org/demo", 2),
    ]
    st["flip_on_get"] = {"org/demo#2": "needs-human"}
    w.write_gh_state(st)

    # Hold a real exclusive flock on org/demo#1's conductor.lock.
    lock_path = w.checkouts["org/demo"] / ".git" / "jflow" / "1" / "conductor.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Allow max_active=2 so issue #2 is actually re-checked even while #1 is locked.
        cfg = yaml.safe_load((w.inst / "hq.yml").read_text(encoding="utf-8"))
        cfg["wake"] = {"enabled": True, "max_active": 2}
        (w.inst / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

        res = w.run("wake", "--now", now.isoformat(), "--json")
        assert res.returncode == 0, res.stderr + res.stdout
        out = json.loads(res.stdout)
        assert out["reclaimed"] == [] and out["escalated"] == []
        assert any(s["number"] == 1 and s["reason"] == "conductor_lock_active" for s in out["skipped"])
        refused = {(r["number"], r["reason"]) for r in out["refused"]}
        assert (2, "needs_human") in refused
        assert (3, "fork_pr") in refused
        assert (4, "draft_pr") in refused
        assert out["claimed"] is None
        assert w.conductor_calls() == []
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


# ---------------------------------------------------------------- Proof row 5

def test_followup_set_list_cancel_priority_and_gating(tmp_path):
    """Proof row 5: follow-up updates in place, wakes due open ahead of Ready, keeps future pending, cancels gated/closed."""
    w = WakeEnv(tmp_path, ["org/demo"])
    now = dt.datetime(2026, 12, 7, 22, 0, 0, tzinfo=dt.timezone.utc)
    past = (now - dt.timedelta(minutes=10)).isoformat()
    future = (now + dt.timedelta(hours=2)).isoformat()
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(5, "Ordinary ready", ["ready-for-agent"]),
        make_issue(10, "Due open followup", ["ready-for-agent"]),
        make_issue(11, "Future followup", []),
        make_issue(12, "Gated followup", ["needs-human"]),
        make_issue(13, "Closed followup", [], state="closed"),
    ]
    st["repos"]["org/demo"]["comments"] = [
        *make_spec_comments(50, "org/demo", 5),
        *make_spec_comments(60, "org/demo", 10),
    ]
    w.write_gh_state(st)

    # Set follow-ups, updating #10 twice to confirm one comment in place.
    assert w.run("wake", "followup", "set", "org/demo#10", "--at", past, "--reason", "first").returncode == 0
    r10 = w.run("wake", "followup", "set", "org/demo#10", "--at", past, "--reason", "check order", "--json")
    assert r10.returncode == 0, r10.stderr
    assert w.run("wake", "followup", "set", "org/demo#11", "--at", future, "--reason", "later").returncode == 0
    assert w.run("wake", "followup", "set", "org/demo#12", "--at", past, "--reason", "blocked").returncode == 0
    assert w.run("wake", "followup", "set", "org/demo#13", "--at", past, "--reason", "done already").returncode == 0

    listed = w.run("wake", "followup", "list", "--now", now.isoformat(), "--json")
    assert listed.returncode == 0, listed.stderr
    assert len(json.loads(listed.stdout)["followups"]) == 4

    res = w.run("wake", "--force", "--now", now.isoformat(), "--json")
    assert res.returncode == 0, res.stderr + res.stdout
    out = json.loads(res.stdout)
    assert out["claimed"]["number"] == 10 and out["claimed"]["source"] == "followup"
    cancelled = {(c["number"], c["reason"]) for c in out["followups_cancelled"]}
    assert (12, "needs-human") in cancelled and (13, "closed") in cancelled

    comments = w.read_gh_state()["repos"]["org/demo"]["comments"]
    fu_by_issue = {}
    for c in comments:
        parsed = wake.parse_marker_comment(c["body"], "followup")
        if parsed:
            num = int(c["issue_url"].rsplit("/", 1)[1])
            fu_by_issue.setdefault(num, []).append(parsed)
    assert len(fu_by_issue[10]) == 1 and fu_by_issue[10][0]["state"] == "done"
    assert len(fu_by_issue[11]) == 1 and fu_by_issue[11][0]["state"] == "pending"
    assert len(fu_by_issue[12]) == 1 and fu_by_issue[12][0]["state"] == "cancelled"
    assert len(fu_by_issue[13]) == 1 and fu_by_issue[13][0]["state"] == "cancelled"

    # Explicit cancel updates #11 in place.
    cancel_res = w.run("wake", "followup", "cancel", "org/demo#11", "--reason", "no longer needed", "--json")
    assert cancel_res.returncode == 0, cancel_res.stderr
    assert json.loads(cancel_res.stdout)["state"] == "cancelled"


# ---------------------------------------------------------------- Proof row 6

def test_heartbeat_overdue_paused_recovery_and_status(tmp_path):
    """Proof row 6: overdue & 5-failure pause reopen heartbeat with needs-human; clean wake recovers & status is healthy."""
    w = WakeEnv(tmp_path, ["org/demo"], wake_cfg={"enabled": True})
    now = dt.datetime(2026, 12, 7, 22, 0, 0, tzinfo=dt.timezone.utc)
    old = (now - dt.timedelta(minutes=90)).isoformat()

    # Seed an overdue closed heartbeat issue.
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [make_issue(50, "hq-wake-heartbeat", [], state="closed")]
    st["repos"]["org/demo"]["comments"] = [
        make_comment(500, "org/demo", 50, wake.format_heartbeat_comment({
            "v": 1, "status": "healthy", "last_wake_at": old, "consecutive_failures": 0, "paused": False,
        })),
    ]
    w.write_gh_state(st)

    overdue = w.run("wake", "--reclaim-only", "--force", "--now", now.isoformat(), "--json")
    assert overdue.returncode != 0
    hb_issue = next(i for i in w.read_gh_state()["repos"]["org/demo"]["issues"] if i["number"] == 50)
    assert hb_issue["state"] == "open"
    assert "needs-human" in [lbl["name"] for lbl in hb_issue["labels"]]

    # Clean host wake recovers it.
    recover = w.run("wake", "--force", "--now", now.isoformat(), "--json")
    assert recover.returncode == 0, recover.stderr + recover.stdout
    hb_issue = next(i for i in w.read_gh_state()["repos"]["org/demo"]["issues"] if i["number"] == 50)
    assert hb_issue["state"] == "closed"
    assert "needs-human" not in [lbl["name"] for lbl in hb_issue["labels"]]
    local = json.loads((w.inst / ".hq" / "wake-state.json").read_text(encoding="utf-8"))
    assert local["consecutive_failures"] == 0 and local["paused"] is False

    status = w.run("wake", "status", "--now", now.isoformat(), "--json")
    assert status.returncode == 0, status.stderr
    assert json.loads(status.stdout)["heartbeat"]["status"] == "healthy"

    # Now seed 5 consecutive failures.
    (w.inst / ".hq" / "wake-state.json").write_text(json.dumps({
        "v": 1, "last_wake_at": now.isoformat(), "consecutive_failures": 5, "paused": True,
    }), encoding="utf-8")
    st = w.read_gh_state()
    st["repos"]["org/demo"]["comments"][0]["body"] = wake.format_heartbeat_comment({
        "v": 1, "status": "paused", "last_wake_at": now.isoformat(), "consecutive_failures": 5, "paused": True,
    })
    w.write_gh_state(st)

    # Non-forced host wake pauses with non-zero exit.
    paused_host = w.run("wake", "--now", now.isoformat(), "--json")
    assert paused_host.returncode != 0
    assert json.loads(paused_host.stdout)["status"] == "paused"

    # --reclaim-only reopens heartbeat with needs-human and exits non-zero.
    paused_reclaim = w.run("wake", "--reclaim-only", "--force", "--now", now.isoformat(), "--json")
    assert paused_reclaim.returncode != 0
    hb_issue = next(i for i in w.read_gh_state()["repos"]["org/demo"]["issues"] if i["number"] == 50)
    assert hb_issue["state"] == "open"
    assert "needs-human" in [lbl["name"] for lbl in hb_issue["labels"]]

    # Clean forced host wake resets failures to 0, removes needs-human, closes heartbeat.
    recover2 = w.run("wake", "--force", "--now", now.isoformat(), "--json")
    assert recover2.returncode == 0, recover2.stderr + recover2.stdout
    hb_issue = next(i for i in w.read_gh_state()["repos"]["org/demo"]["issues"] if i["number"] == 50)
    assert hb_issue["state"] == "closed"
    assert "needs-human" not in [lbl["name"] for lbl in hb_issue["labels"]]
    local = json.loads((w.inst / ".hq" / "wake-state.json").read_text(encoding="utf-8"))
    assert local["consecutive_failures"] == 0 and local["paused"] is False

    status_txt = w.run("wake", "status", "--now", now.isoformat())
    assert status_txt.returncode == 0 and "heartbeat: healthy" in status_txt.stdout


# ---------------------------------------------------------------- Proof row 7

def test_repo_read_failure_reported_while_readable_repo_runs(tmp_path):
    """Proof row 7: failing repo named in JSON and stderr with non-zero exit while readable repo still reclaims."""
    w = WakeEnv(tmp_path, ["org/broken", "org/good"])
    now = dt.datetime(2026, 12, 7, 22, 0, 0, tzinfo=dt.timezone.utc)
    expired = (now - dt.timedelta(minutes=5)).isoformat()
    st = w.read_gh_state()
    st["fail_repos"] = ["org/broken"]
    st["repos"]["org/good"]["issues"] = [make_issue(7, "Expired in good", ["in-progress"])]
    st["repos"]["org/good"]["comments"] = [
        make_comment(70, "org/good", 7, wake.format_lease_comment({"v": 1, "state": "active", "reclaims": 0, "expires_at": expired})),
    ]
    w.write_gh_state(st)

    res = w.run("wake", "--reclaim-only", "--force", "--now", now.isoformat(), "--json")
    assert res.returncode != 0
    assert "org/broken" in res.stderr
    out = json.loads(res.stdout)
    assert any("org/broken" in e for e in out["errors"])
    assert [(x["repo"], x["number"], x["reclaims"]) for x in out["reclaimed"]] == [("org/good", 7, 1)]


# ---------------------------------------------------------------- Proof row 8

def test_wake_workflow_guards_and_token_skip():
    """Proof row 8: workflow triggers on schedule/dispatch/issues/PR, excludes bots/self/forks, skips without token."""
    text = (REPO / ".github" / "workflows" / "wake.yml").read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    triggers = wf[True]
    assert "schedule" in triggers and "workflow_dispatch" in triggers
    assert "issues" in triggers and "pull_request" in triggers
    assert "pull_request_target" not in triggers

    job = wf["jobs"]["wake"]
    cond = job["if"]
    assert "Bot" in cond and "[bot]" in cond
    assert "HQ_WAKE_ACTOR" in cond and "hq-wake-heartbeat" in cond
    assert "head.repo.full_name == github.repository" in cond

    steps = job["steps"]
    assert any(s.get("if") == "env.GH_TOKEN == ''" for s in steps)
    checkout = next(s for s in steps if s.get("uses", "").startswith("actions/checkout"))
    assert checkout["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    run_step = next(s for s in steps if "wake --reclaim-only" in s.get("run", ""))
    assert run_step["if"] == "env.GH_TOKEN != ''"


# ---------------------------------------------------------------- Proof rows 9 & 10

@pytest.mark.parametrize(("wake_block", "want_ok"), [
    ({"enabled": False, "lease_minutes": 30, "max_active": 1, "max_reclaims": 3,
      "missed_after_minutes": 60, "max_consecutive_failures": 5}, True),
    ({"enabled": True}, True),
    ("not-a-map", False),
    ({"unknown_key": 1}, False),
    ({"enabled": "yes"}, False),
    ({"lease_minutes": 0}, False),
    ({"max_active": True}, False),
    ({"max_reclaims": -1}, False),
    ({"missed_after_minutes": "60"}, False),
    ({"max_consecutive_failures": 0}, False),
])
def test_check_all_validates_wake_config(tmp_path, wake_block, want_ok):
    """Proof row 9: hq check all validates hq.yml wake keys and types."""
    dest = tmp_path / "inst"
    init = subprocess.run([sys.executable, str(HQ), "init", str(dest)], capture_output=True, text=True)
    assert init.returncode == 0, init.stderr
    cfg = yaml.safe_load((dest / "hq.yml").read_text(encoding="utf-8"))
    assert "wake" not in cfg  # disabled by default in hq init
    cfg["wake"] = wake_block
    (dest / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

    res = subprocess.run([sys.executable, str(HQ), "--root", str(dest), "check", "all"], capture_output=True, text=True)
    if want_ok:
        assert res.returncode == 0 and "all check passed" in res.stdout, res.stdout + res.stderr
    else:
        assert res.returncode == 1 and "hq.yml:" in res.stdout, res.stdout + res.stderr


# ---------------------------------------------------------------- check-1 defect regressions

def test_repo_filter_respects_factory_wide_max_active(tmp_path):
    """Defect 1: active lease in org/other caps --repo org/demo when max_active=1."""
    w = WakeEnv(tmp_path, ["org/demo", "org/other"])
    now = dt.datetime(2026, 12, 7, 22, 0, 0, tzinfo=dt.timezone.utc)
    future = (now + dt.timedelta(minutes=20)).isoformat()
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [make_issue(1, "Ready in demo", ["ready-for-agent"])]
    st["repos"]["org/other"]["issues"] = [make_issue(2, "Active in other", ["in-progress"])]
    st["repos"]["org/other"]["comments"] = [
        make_comment(20, "org/other", 2, wake.format_lease_comment({
            "v": 1, "state": "active", "reclaims": 0, "expires_at": future,
        })),
    ]
    w.write_gh_state(st)

    res = w.run("wake", "--repo", "org/demo", "--force", "--now", now.isoformat(), "--json")
    assert res.returncode == 0, res.stderr + res.stdout
    out = json.loads(res.stdout)
    assert out["status"] == "at_capacity"
    assert out["claimed"] is None
    assert w.conductor_calls() == []


def test_concurrent_wakes_serialize_claim_and_heartbeat(tmp_path):
    """Defect 2: simultaneous wakes serialize admission so only one claims #1 and creates one lease & heartbeat."""
    w = WakeEnv(tmp_path, ["org/demo"])
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [make_issue(1, "Contended ready", ["ready-for-agent"])]
    st["repos"]["org/demo"]["comments"] = make_spec_comments(10, "org/demo", 1)
    w.write_gh_state(st)

    procs = [w.popen("wake", "--force", "--json", extra_env={"STUB_CONDUCTOR_SLEEP": "0.5"}) for _ in range(2)]
    outputs = []
    for proc in procs:
        stdout, stderr = proc.communicate(timeout=15)
        assert proc.returncode == 0, stderr + stdout
        outputs.append(json.loads(stdout))

    statuses = sorted(o["status"] for o in outputs)
    assert statuses == ["at_capacity", "ran"], outputs
    assert len(w.conductor_calls()) == 1
    after = w.read_gh_state()["repos"]["org/demo"]
    lease_comments = [c for c in after["comments"] if wake.parse_marker_comment(c["body"], "lease")]
    assert len(lease_comments) == 1
    hb_issues = [i for i in after["issues"] if i["title"] == wake.HEARTBEAT_TITLE]
    assert len(hb_issues) == 1


def test_followup_dry_run_makes_zero_writes(tmp_path):
    """Defect 3: `wake --dry-run followup set|cancel` and `followup set|cancel --dry-run` make zero GitHub writes."""
    w = WakeEnv(tmp_path, ["org/demo"])
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [make_issue(1, "Needs followup", [])]
    w.write_gh_state(st)

    for args in (
        ("wake", "--dry-run", "followup", "set", "org/demo#1", "--at", "+1h", "--json"),
        ("wake", "followup", "set", "--dry-run", "org/demo#1", "--at", "+1h", "--json"),
    ):
        res = w.run(*args)
        assert res.returncode == 0, res.stderr
        out = json.loads(res.stdout)
        assert out["dry_run"] is True and out["planned"] is True and out["state"] == "pending"
    assert w.read_gh_state().get("writes", []) == []

    # Create one real followup, then verify cancel --dry-run leaves it pending with no new write.
    assert w.run("wake", "followup", "set", "org/demo#1", "--at", "+1h", "--json").returncode == 0
    writes_after_set = len(w.read_gh_state().get("writes", []))
    cancel_dry = w.run("wake", "--dry-run", "followup", "cancel", "org/demo#1", "--json")
    assert cancel_dry.returncode == 0, cancel_dry.stderr
    assert json.loads(cancel_dry.stdout)["planned"] is True
    assert len(w.read_gh_state().get("writes", [])) == writes_after_set
    comment_body = w.read_gh_state()["repos"]["org/demo"]["comments"][0]["body"]
    assert wake.parse_marker_comment(comment_body, "followup")["state"] == "pending"


def test_draft_pr_refused_on_due_followup_and_live_recheck(tmp_path):
    """Defect 4: linked draft PRs are refused on due follow-ups and when opened after the initial scan."""
    w = WakeEnv(tmp_path, ["org/demo"])
    now = dt.datetime(2026, 12, 7, 22, 0, 0, tzinfo=dt.timezone.utc)
    past = (now - dt.timedelta(minutes=10)).isoformat()
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(1, "Due followup with draft PR", []),
        make_issue(2, "Ready issue with late draft PR", ["ready-for-agent"]),
    ]
    st["repos"]["org/demo"]["pulls"] = [
        make_pr(10, "Draft for #1", draft=True, ref="jflow/1", body="Closes #1"),
    ]
    st["repos"]["org/demo"]["comments"] = [
        make_comment(100, "org/demo", 1, wake.format_followup_comment({
            "v": 1, "state": "pending", "due_at": past, "reason": "check",
        })),
        *make_spec_comments(200, "org/demo", 2),
    ]
    st["inject_pr_on_get"] = {
        "org/demo#2": make_pr(11, "Late draft for #2", draft=True, ref="jflow/2", body="Closes #2"),
    }
    w.write_gh_state(st)

    res = w.run("wake", "--force", "--now", now.isoformat(), "--json")
    assert res.returncode == 0, res.stderr + res.stdout
    out = json.loads(res.stdout)
    assert out["claimed"] is None
    assert w.conductor_calls() == []
    refused = {(r["number"], r["reason"]) for r in out["refused"]}
    assert (1, "draft_pr") in refused
    assert (2, "draft_pr") in refused
    fu_body = w.read_gh_state()["repos"]["org/demo"]["comments"][0]["body"]
    assert wake.parse_marker_comment(fu_body, "followup")["state"] == "pending"


# ---------------------------------------------------------------- check-2 defect regressions

def test_unfiltered_wake_blocks_launch_when_any_repo_unreadable(tmp_path):
    """Check-2 defect 1: an unreadable connected repo leaves factory capacity unknown and blocks host launch."""
    w = WakeEnv(tmp_path, ["org/demo", "org/other"])
    now = dt.datetime(2026, 12, 7, 22, 0, 0, tzinfo=dt.timezone.utc)
    st = w.read_gh_state()
    st["fail_repos"] = ["org/other"]
    st["repos"]["org/demo"]["issues"] = [make_issue(1, "Ready in demo", ["ready-for-agent"])]
    w.write_gh_state(st)

    res = w.run("wake", "--force", "--now", now.isoformat(), "--json")
    assert res.returncode != 0
    out = json.loads(res.stdout)
    assert out["claimed"] is None
    assert any(s["reason"] == "capacity_unknown" for s in out["skipped"])
    assert any("org/other" in e for e in out["errors"])
    assert w.conductor_calls() == []


def test_concurrent_at_capacity_wakes_create_one_heartbeat_issue(tmp_path):
    """Check-2 defect 2: simultaneous at-capacity wakes share a single hq-wake-heartbeat issue and comment."""
    w = WakeEnv(tmp_path, ["org/demo"])
    now = dt.datetime(2026, 12, 7, 22, 0, 0, tzinfo=dt.timezone.utc)
    future = (now + dt.timedelta(minutes=20)).isoformat()
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [make_issue(1, "Already running", ["in-progress"])]
    st["repos"]["org/demo"]["comments"] = [
        make_comment(10, "org/demo", 1, wake.format_lease_comment({
            "v": 1, "state": "active", "reclaims": 0, "expires_at": future,
        })),
    ]
    w.write_gh_state(st)

    procs = [w.popen("wake", "--force", "--now", now.isoformat(), "--json") for _ in range(3)]
    outputs = []
    for proc in procs:
        stdout, stderr = proc.communicate(timeout=15)
        assert proc.returncode == 0, stderr + stdout
        outputs.append(json.loads(stdout))

    assert [o["status"] for o in outputs] == ["at_capacity", "at_capacity", "at_capacity"]
    after = w.read_gh_state()["repos"]["org/demo"]
    hb_issues = [i for i in after["issues"] if i["title"] == wake.HEARTBEAT_TITLE]
    assert len(hb_issues) == 1 and hb_issues[0]["state"] == "closed"
    hb_comments = [c for c in after["comments"] if wake.parse_marker_comment(c["body"], "heartbeat")]
    assert len(hb_comments) == 1


# ---------------------------------------------------------------- #310 approved-dispatch Proof rows 1-4

def test_approved_dispatch_dry_run_and_single_start(tmp_path):
    """#310 Proof row 1: dry-run explains status:todo refusal with zero writes; two live ticks start approved item once."""
    w = WakeEnv(tmp_path, ["org/demo"])
    now = dt.datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(1, "Merged prerequisite", [], state="closed"),
        make_issue(2, "Approved with merged After", ["ready-for-agent"], body="- **After:** #1\n"),
        make_issue(3, "Todo only", ["status:todo"]),
    ]
    st["repos"]["org/demo"]["pulls"] = [
        make_pr(10, "Closes prereq", ref="jflow/1", body="Closes #1",
                state="closed", base_ref="main", merged_at="2026-12-19T10:00:00Z", merged=True),
    ]
    st["repos"]["org/demo"]["comments"] = [
        *make_spec_comments(20, "org/demo", 2),
        *make_spec_comments(30, "org/demo", 3),
    ]
    w.write_gh_state(st)

    # Dry-run JSON & text both explain refusal and make zero writes.
    dry_json = w.run("wake", "--dry-run", "--force", "--now", now.isoformat(), "--json")
    assert dry_json.returncode == 0, dry_json.stderr + dry_json.stdout
    dj = json.loads(dry_json.stdout)
    assert dj["claimed"] == {"repo": "org/demo", "number": 2, "source": "ready", "planned": True}
    refused = {r["number"]: r for r in dj["refused"]}
    assert 3 in refused and refused[3]["reason"] == "missing_intent"
    assert "status:todo" in refused[3]["detail"]

    dry_txt = w.run("wake", "--dry-run", "--force", "--now", now.isoformat())
    assert dry_txt.returncode == 0, dry_txt.stderr + dry_txt.stdout
    assert "would claim org/demo#2" in dry_txt.stdout
    assert "refused org/demo#3 (missing_intent:" in dry_txt.stdout
    assert w.read_gh_state().get("writes", []) == []
    assert not (w.inst / ".hq" / "wake-state.json").exists()
    assert w.conductor_calls() == []

    # Tick 1 starts #2 once.
    t1 = w.run("wake", "--force", "--now", now.isoformat(), "--json")
    assert t1.returncode == 0, t1.stderr + t1.stdout
    o1 = json.loads(t1.stdout)
    assert o1["claimed"]["number"] == 2
    assert any(r["number"] == 3 and r["reason"] == "missing_intent" for r in o1["refused"])
    assert len(w.conductor_calls()) == 1

    # Tick 2 starts nothing (no duplicate start of #2, and #3 still refused).
    t2 = w.run("wake", "--force", "--now", (now + dt.timedelta(minutes=5)).isoformat(), "--json")
    assert t2.returncode == 0, t2.stderr + t2.stdout
    o2 = json.loads(t2.stdout)
    assert o2["claimed"] is None
    assert any(r["number"] == 3 and r["reason"] == "missing_intent" for r in o2["refused"])
    assert len(w.conductor_calls()) == 1


@pytest.mark.parametrize("value, planned", [("0" * 5000 + "1", 2), ("0" * 5000, 1)], ids=["zeros-then-1", "zeros"])
def test_order_with_thousands_of_zeros_still_plans_the_right_issue(tmp_path, value, planned):
    w = WakeEnv(tmp_path, ["org/demo"])
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(1, "Second", ["ready-for-agent"], body="Order: 2\n"),
        make_issue(2, "Zeros", ["ready-for-agent"], body=f"Order: {value}\n"),
    ]
    st["repos"]["org/demo"]["comments"] = [
        *make_spec_comments(20, "org/demo", 1), *make_spec_comments(30, "org/demo", 2)]
    w.write_gh_state(st)
    dry = w.run("wake", "--dry-run", "--force", "--now", "2026-12-20T12:00:00+00:00", "--json")
    assert dry.returncode == 0, dry.stderr + dry.stdout
    assert json.loads(dry.stdout)["claimed"]["number"] == planned


def test_refuses_non_intent_gated_ideas_and_invalid_specs(tmp_path):
    """#310 Proof row 2: non-intent labels, gates, passed ideas, untrusted/edited specs, and empty Proof never start."""
    w = WakeEnv(tmp_path, ["org/demo"])
    now = dt.datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
    st = w.read_gh_state()
    empty_proof = "| # | Claim | Surface | Check | Pass signal | Kind | Base |\n|---|---|---|---|---|---|---|\n"
    st["repos"]["org/demo"]["issues"] = [
        make_issue(1, "Next only", ["next"]),
        make_issue(2, "Status todo", ["status:todo"]),
        make_issue(3, "Bare todo", ["todo"]),
        make_issue(4, "Needs human", ["ready-for-agent", "needs-human"]),
        make_issue(5, "Status blocked", ["ready-for-agent", "status:blocked"]),
        make_issue(6, "Failed gate", ["ready-for-agent", "gate:fail"]),
        make_issue(7, "Passed idea without ready", ["stage:idea", "gate:pass"]),
        make_issue(8, "Passed idea with ready", ["stage:idea", "gate:pass", "ready-for-agent"]),
        make_issue(9, "Untrusted spec", ["ready-for-agent"]),
        make_issue(10, "Untrusted record", ["ready-for-agent"]),
        make_issue(11, "Edited spec", ["ready-for-agent"]),
        make_issue(12, "Empty proof", ["ready-for-agent"]),
        make_issue(13, "Draft spec", ["ready-for-agent"]),
        make_issue(14, "Missing spec", ["ready-for-agent"]),
    ]
    st["repos"]["org/demo"]["comments"] = [
        *make_spec_comments(10, "org/demo", 1),
        *make_spec_comments(20, "org/demo", 2),
        *make_spec_comments(30, "org/demo", 3),
        *make_spec_comments(40, "org/demo", 4),
        *make_spec_comments(50, "org/demo", 5),
        *make_spec_comments(60, "org/demo", 6),
        *make_spec_comments(70, "org/demo", 7),
        *make_spec_comments(80, "org/demo", 8),
        *make_spec_comments(90, "org/demo", 9, spec_login="stranger"),
        *make_spec_comments(100, "org/demo", 10, spec_login="owner", record_login="stranger"),
        *make_spec_comments(110, "org/demo", 11, tamper_spec="\nEdited after approval.\n"),
        *make_spec_comments(120, "org/demo", 12, proof_table=empty_proof),
        *make_spec_comments(130, "org/demo", 13, status="draft"),
    ]
    w.write_gh_state(st)

    expected = {
        1: "missing_intent",
        2: "missing_intent",
        3: "missing_intent",
        4: "needs_human",
        5: "status_blocked",
        6: "gate_failed",
        7: "stage_idea",
        8: "stage_idea",
        9: "spec_untrusted",
        10: "spec_record_untrusted",
        11: "spec_edited",
        12: "spec_missing_proof",
        13: "spec_not_ready",
        14: "spec_missing",
    }

    dry = w.run("wake", "--dry-run", "--force", "--now", now.isoformat(), "--json")
    assert dry.returncode == 0, dry.stderr + dry.stdout
    dry_out = json.loads(dry.stdout)
    assert dry_out["claimed"] is None
    assert {r["number"]: r["reason"] for r in dry_out["refused"]} == expected
    assert all(r.get("detail") for r in dry_out["refused"])
    assert w.read_gh_state().get("writes", []) == []

    dry_txt = w.run("wake", "--dry-run", "--force", "--now", now.isoformat())
    assert dry_txt.returncode == 0, dry_txt.stderr + dry_txt.stdout
    for num, reason in expected.items():
        assert f"refused org/demo#{num} ({reason}:" in dry_txt.stdout

    live = w.run("wake", "--force", "--now", now.isoformat(), "--json")
    assert live.returncode == 0, live.stderr + live.stdout
    live_out = json.loads(live.stdout)
    assert live_out["claimed"] is None
    assert {r["number"]: r["reason"] for r in live_out["refused"]} == expected
    assert w.conductor_calls() == []


def test_live_recheck_mutations_before_claim(tmp_path):
    """#310 Proof row 3 (part 1): live pre-claim re-check catches revoked intent, edited spec, moved tip, review PR, active run."""
    w = WakeEnv(tmp_path, ["org/demo"], wake_cfg={"enabled": True, "max_active": 2})
    now = dt.datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
    future = (now + dt.timedelta(minutes=25)).isoformat()
    moved_tip = "2222222222222222222222222222222222222222"
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(1, "Revoked intent before claim", ["ready-for-agent"]),
        make_issue(2, "Edited spec before claim", ["ready-for-agent"]),
        make_issue(3, "Review PR opened before claim", ["ready-for-agent"]),
        make_issue(4, "Active run before claim", ["ready-for-agent"]),
        make_issue(5, "Tip moved before claim", ["ready-for-agent"]),
        make_issue(6, "Valid at new tip", ["ready-for-agent"]),
    ]
    st["repos"]["org/demo"]["comments"] = [
        *make_spec_comments(10, "org/demo", 1),
        *make_spec_comments(20, "org/demo", 2),
        *make_spec_comments(30, "org/demo", 3),
        *make_spec_comments(40, "org/demo", 4),
        *make_spec_comments(50, "org/demo", 5),
        *make_spec_comments(60, "org/demo", 6),
    ]
    st["mutate_on_get"] = {
        "org/demo#1": {"remove_labels": ["ready-for-agent"]},
        "org/demo#2": {"edit_spec_append": "\nTampered right before claim.\n"},
        "org/demo#3": {"inject_pr": make_pr(30, "Review PR for #3", ref="jflow/3", body="Closes #3")},
        "org/demo#4": {
            "add_labels": ["in-progress"],
            "add_comment": make_comment(400, "org/demo", 4, wake.format_lease_comment({
                "v": 1, "state": "active", "reclaims": 0, "expires_at": future,
            })),
        },
        "org/demo#5": {"move_tip": moved_tip},
    }
    w.write_gh_state(st)

    res = w.run("wake", "--now", now.isoformat(), "--json")
    assert res.returncode == 0, res.stderr + res.stdout
    out = json.loads(res.stdout)
    assert out["claimed"] is None
    refused = {r["number"]: r["reason"] for r in out["refused"]}
    assert refused[1] == "missing_intent"
    assert refused[2] == "spec_edited"
    assert refused[3] == "open_pr"
    assert refused[4] == "already_leased"
    assert refused[5] == "spec_stale_base"
    assert refused[6] == "spec_stale_base"
    assert w.conductor_calls() == []
    # Zero writes to issues 1..6 (only heartbeat write on #100 is allowed).
    issue_writes = [
        wr for wr in w.read_gh_state().get("writes", [])
        if any(wr["path"].endswith(f"/issues/{n}") or f"/issues/{n}/" in wr["path"] for n in range(1, 7))
    ]
    assert issue_writes == []


def test_due_followups_enforce_dispatch_gate_and_stay_pending(tmp_path):
    """#310 Proof row 3 (part 2): due follow-ups enforce full gate, stay pending on refusal, start valid item once."""
    w = WakeEnv(tmp_path, ["org/demo"], wake_cfg={"enabled": True, "max_active": 2})
    now = dt.datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
    past = (now - dt.timedelta(minutes=5)).isoformat()
    future = (now + dt.timedelta(minutes=25)).isoformat()
    old_tip = "9999999999999999999999999999999999999999"
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(1, "Followup revoked intent", []),
        make_issue(2, "Followup edited spec", ["ready-for-agent"]),
        make_issue(3, "Followup moved tip", ["ready-for-agent"]),
        make_issue(4, "Followup review PR", ["ready-for-agent"]),
        make_issue(5, "Followup active run", ["ready-for-agent", "in-progress"]),
        make_issue(6, "Valid due followup", ["ready-for-agent"]),
    ]
    st["repos"]["org/demo"]["pulls"] = [
        make_pr(40, "Open review PR for #4", ref="jflow/4", body="Closes #4"),
    ]
    st["repos"]["org/demo"]["comments"] = [
        *make_spec_comments(10, "org/demo", 1),
        *make_spec_comments(20, "org/demo", 2, tamper_spec="\nEdited.\n"),
        *make_spec_comments(30, "org/demo", 3, base_sha=old_tip),
        *make_spec_comments(40, "org/demo", 4),
        *make_spec_comments(50, "org/demo", 5),
        *make_spec_comments(60, "org/demo", 6),
        make_comment(55, "org/demo", 5, wake.format_lease_comment({
            "v": 1, "state": "active", "reclaims": 0, "expires_at": future,
        })),
        *[
            make_comment(200 + n, "org/demo", n, wake.format_followup_comment({
                "v": 1, "state": "pending", "due_at": past, "reason": f"due-{n}",
            }))
            for n in range(1, 7)
        ],
    ]
    w.write_gh_state(st)

    # Dry-run writes nothing, plans #6, refuses #1..#5.
    dry = w.run("wake", "--dry-run", "--now", now.isoformat(), "--json")
    assert dry.returncode == 0, dry.stderr + dry.stdout
    dj = json.loads(dry.stdout)
    assert dj["claimed"] == {"repo": "org/demo", "number": 6, "source": "followup", "planned": True}
    assert {r["number"]: r["reason"] for r in dj["refused"]} == {
        1: "missing_intent",
        2: "spec_edited",
        3: "spec_stale_base",
        4: "open_pr",
        5: "already_leased",
    }
    assert w.read_gh_state().get("writes", []) == []

    # Live tick 1 starts #6 once; refused follow-ups #1..#5 write nothing and stay pending.
    t1 = w.run("wake", "--now", now.isoformat(), "--json")
    assert t1.returncode == 0, t1.stderr + t1.stdout
    o1 = json.loads(t1.stdout)
    assert o1["claimed"]["number"] == 6 and o1["claimed"]["source"] == "followup"
    assert len(w.conductor_calls()) == 1

    after = w.read_gh_state()["repos"]["org/demo"]
    by_id = {c["id"]: c["body"] for c in after["comments"]}
    for n in range(1, 6):
        assert wake.parse_marker_comment(by_id[200 + n], "followup")["state"] == "pending"
    assert wake.parse_marker_comment(by_id[206], "followup")["state"] == "done"

    # Zero writes touched follow-up comments 201..205 or issues 1..5.
    writes = w.read_gh_state().get("writes", [])
    for n in range(1, 6):
        assert not any(
            wr["path"].endswith(f"/issues/{n}")
            or f"/issues/{n}/" in wr["path"]
            or wr["path"].endswith(f"/comments/{200 + n}")
            for wr in writes
        )

    # Live tick 2 starts nothing (no duplicate start of #6).
    t2 = w.run("wake", "--now", (now + dt.timedelta(minutes=2)).isoformat(), "--json")
    assert t2.returncode == 0, t2.stderr + t2.stdout
    assert json.loads(t2.stdout)["claimed"] is None
    assert len(w.conductor_calls()) == 1


def test_after_prerequisites_across_repos_hold_until_merged_at_exact_base(tmp_path):
    """#310 Proof row 4: missing, cyclic, ambiguous, closed-unmerged, and review-only After: hold until merged at exact Base:."""
    w = WakeEnv(tmp_path, ["org/app", "org/lib"], wake_cfg={"enabled": True})
    now = dt.datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
    tip_v1 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    tip_v2 = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    lib_tip = "cccccccccccccccccccccccccccccccccccccccc"
    st = w.read_gh_state()
    st["repos"]["org/app"]["tip_sha"] = tip_v1
    st["repos"]["org/lib"]["tip_sha"] = lib_tip

    st["repos"]["org/app"]["issues"] = [
        make_issue(1, "Missing prereq", ["ready-for-agent"], body="After: org/lib#999\n"),
        make_issue(2, "Cyclic cross-repo", ["ready-for-agent"], body="After: org/lib#20\n"),
        make_issue(3, "Ambiguous prereq", ["ready-for-agent"], body="After: some-unqualified-slug\n"),
        make_issue(4, "Closed unmerged prereq", ["ready-for-agent"], body="After: org/lib#30\n"),
        make_issue(5, "Review-only prereq", ["ready-for-agent"], body="After: org/lib#40\n"),
        make_issue(6, "Unblocks after merge and re-spec", ["ready-for-agent"], body="After: lib#50\n"),
    ]
    st["repos"]["org/app"]["comments"] = [
        *[c for n in range(1, 7) for c in make_spec_comments(n * 10, "org/app", n, base_sha=tip_v1)],
    ]
    st["repos"]["org/lib"]["issues"] = [
        make_issue(20, "Cycle partner", [], body="After: org/app#2\n"),
        make_issue(30, "Closed without merge", [], state="closed"),
        make_issue(40, "In review only", ["status:review"]),
        make_issue(50, "Will merge before tick 2", ["status:review"]),
    ]
    st["repos"]["org/lib"]["pulls"] = [
        make_pr(300, "Closed unmerged PR for #30", head_repo="org/lib", ref="jflow/30",
                body="Closes #30", state="closed", base_ref="main", merged_at=None, merged=False),
        make_pr(301, "Merged to non-default branch for #30", head_repo="org/lib", ref="jflow/30",
                body="Closes #30", state="closed", base_ref="develop",
                merged_at="2026-12-19T12:00:00Z", merged=True),
        make_pr(400, "Open review PR for #40", head_repo="org/lib", ref="jflow/40", body="Closes #40"),
        make_pr(500, "Open review PR for #50", head_repo="org/lib", ref="jflow/50", body="Closes #50"),
    ]
    w.write_gh_state(st)

    # Tick 1: starts nothing and explains every blocked prerequisite.
    t1 = w.run("wake", "--now", now.isoformat(), "--json")
    assert t1.returncode == 0, t1.stderr + t1.stdout
    o1 = json.loads(t1.stdout)
    assert o1["claimed"] is None
    assert w.conductor_calls() == []
    assert {(r["repo"], r["number"]): r["reason"] for r in o1["refused"]} == {
        ("org/app", 1): "prerequisite_missing",
        ("org/app", 2): "prerequisite_cycle",
        ("org/app", 3): "prerequisite_ambiguous",
        ("org/app", 4): "prerequisite_closed_unmerged",
        ("org/app", 5): "prerequisite_review_pr",
        ("org/app", 6): "prerequisite_review_pr",
    }

    # Merge org/lib#50 into org/lib default branch and advance org/app tip to tip_v2 without re-speccing yet.
    st = w.read_gh_state()
    for iss in st["repos"]["org/lib"]["issues"]:
        if iss["number"] == 50:
            iss["state"] = "closed"
    for pr in st["repos"]["org/lib"]["pulls"]:
        if pr["number"] == 500:
            pr["state"] = "closed"
            pr["merged_at"] = "2026-12-20T12:05:00Z"
            pr["merged"] = True
    st["repos"]["org/app"]["tip_sha"] = tip_v2
    w.write_gh_state(st)

    # Before re-spec at tip_v2, #6 is still held because Base: tip_v1 != tip_v2.
    stale = w.run("wake", "--dry-run", "--now", (now + dt.timedelta(minutes=6)).isoformat(), "--json")
    assert stale.returncode == 0, stale.stderr + stale.stdout
    so = json.loads(stale.stdout)
    assert so["claimed"] is None
    assert any(r["number"] == 6 and r["reason"] == "spec_stale_base" for r in so["refused"])

    # Re-spec org/app#1..#6 at tip_v2 so the blocked items are tested on prerequisites, and #6 is fully unblocked.
    st = w.read_gh_state()
    for n in range(1, 7):
        st["repos"]["org/app"]["comments"].extend(
            make_spec_comments(
                500 + n * 10, "org/app", n, base_sha=tip_v2,
                created_at="2026-12-20T12:07:00Z", record_created_at="2026-12-20T12:07:05Z",
            ),
        )
    w.write_gh_state(st)

    # Tick 2: starts ONLY org/app#6 once; all other blocked items remain refused.
    t2 = w.run("wake", "--now", (now + dt.timedelta(minutes=10)).isoformat(), "--json")
    assert t2.returncode == 0, t2.stderr + t2.stdout
    o2 = json.loads(t2.stdout)
    assert o2["claimed"]["repo"] == "org/app" and o2["claimed"]["number"] == 6
    assert len(w.conductor_calls()) == 1
    assert {(r["repo"], r["number"]): r["reason"] for r in o2["refused"]} == {
        ("org/app", 1): "prerequisite_missing",
        ("org/app", 2): "prerequisite_cycle",
        ("org/app", 3): "prerequisite_ambiguous",
        ("org/app", 4): "prerequisite_closed_unmerged",
        ("org/app", 5): "prerequisite_review_pr",
    }

    # Tick 3: #6 does not start a second time.
    t3 = w.run("wake", "--now", (now + dt.timedelta(minutes=15)).isoformat(), "--json")
    assert t3.returncode == 0, t3.stderr + t3.stdout
    assert json.loads(t3.stdout)["claimed"] is None
    assert len(w.conductor_calls()) == 1


def test_ambiguous_short_repo_name_in_after_prerequisite(tmp_path):
    """#310 Proof row 4 (extra): short repo name matching two connected repos is refused as ambiguous."""
    w = WakeEnv(tmp_path, ["org1/shared", "org2/shared"], wake_cfg={"enabled": True})
    now = dt.datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
    st = w.read_gh_state()
    st["repos"]["org1/shared"]["issues"] = [
        make_issue(1, "Ambiguous short repo", ["ready-for-agent"], body="After: shared#5\n"),
    ]
    st["repos"]["org1/shared"]["comments"] = make_spec_comments(10, "org1/shared", 1)
    w.write_gh_state(st)

    res = w.run("wake", "--dry-run", "--now", now.isoformat(), "--json")
    assert res.returncode == 0, res.stderr + res.stdout
    out = json.loads(res.stdout)
    assert out["claimed"] is None
    assert out["refused"][0]["reason"] == "prerequisite_ambiguous"
    assert "org1/shared" in out["refused"][0]["detail"] and "org2/shared" in out["refused"][0]["detail"]


def test_qualified_and_url_pr_links_enforced_for_open_prs_and_merged_after(tmp_path):
    """#310 check-1 regression: repo-qualified and URL PR links refuse open review PRs and unblock merged After:."""
    w = WakeEnv(tmp_path, ["org/demo"], wake_cfg={"enabled": True})
    now = dt.datetime(2026, 12, 20, 12, 0, 0, tzinfo=dt.timezone.utc)
    past = (now - dt.timedelta(minutes=5)).isoformat()
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"] = [
        make_issue(1, "Open qualified PR on feature branch", ["ready-for-agent"]),
        make_issue(2, "Open URL PR on due followup", ["ready-for-agent"]),
        make_issue(3, "Live recheck qualified PR", ["ready-for-agent"]),
        make_issue(4, "URL-merged prerequisite", [], state="closed"),
        make_issue(5, "Unblocked by URL-merged PR and unaffected by other-repo PR", ["ready-for-agent"], body="After: #4\n"),
    ]
    st["repos"]["org/demo"]["pulls"] = [
        make_pr(10, "Feature review PR for #1", ref="feature/export", body="Closes org/demo#1"),
        make_pr(20, "URL review PR for #2", ref="feature/url-link", body="Closes https://github.com/org/demo/issues/2"),
        make_pr(40, "Merged URL PR for #4", ref="feature/prereq-4",
                body="Closes https://github.com/org/demo/issues/4",
                state="closed", base_ref="main", merged_at="2026-12-20T11:00:00Z", merged=True),
        make_pr(50, "Unrelated cross-repo ref PR", ref="feature/other", body="Closes org/other#5"),
    ]
    st["repos"]["org/demo"]["comments"] = [
        *[c for n in (1, 2, 3, 5) for c in make_spec_comments(n * 10, "org/demo", n)],
        make_comment(202, "org/demo", 2, wake.format_followup_comment({
            "v": 1, "state": "pending", "due_at": past, "reason": "check-url-pr",
        })),
    ]
    st["mutate_on_get"] = {
        "org/demo#3": {
            "inject_pr": make_pr(30, "Late qualified review PR", ref="feature/late", body="Fixes: org/demo#3"),
        },
    }
    w.write_gh_state(st)

    # Dry-run refuses #1 and #2 (open_pr), plans #3 (before live mutation), zero writes.
    dry = w.run("wake", "--dry-run", "--now", now.isoformat(), "--json")
    assert dry.returncode == 0, dry.stderr + dry.stdout
    dj = json.loads(dry.stdout)
    assert dj["claimed"]["number"] == 3
    assert {r["number"]: r["reason"] for r in dj["refused"]} == {1: "open_pr", 2: "open_pr"}
    assert w.read_gh_state().get("writes", []) == []

    # Live tick refuses #1, #2 (followup stays pending), #3 (live recheck open_pr), and claims #5 once.
    live = w.run("wake", "--now", now.isoformat(), "--json")
    assert live.returncode == 0, live.stderr + live.stdout
    lo = json.loads(live.stdout)
    assert lo["claimed"]["number"] == 5
    assert {r["number"]: r["reason"] for r in lo["refused"]} == {1: "open_pr", 2: "open_pr", 3: "open_pr"}
    assert len(w.conductor_calls()) == 1

    # Due follow-up #2 remained pending with zero writes to #1, #2, #3.
    after = w.read_gh_state()["repos"]["org/demo"]
    by_id = {c["id"]: c["body"] for c in after["comments"]}
    assert wake.parse_marker_comment(by_id[202], "followup")["state"] == "pending"
    writes = w.read_gh_state().get("writes", [])
    for n in (1, 2, 3):
        assert not any(
            wr["path"].endswith(f"/issues/{n}") or f"/issues/{n}/" in wr["path"]
            for wr in writes
        )
