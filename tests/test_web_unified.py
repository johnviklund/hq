"""hq web: one row per issue across Activity, Queue, Active sessions, and session headers (#251)."""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from hq_web import t3 as hq_t3
from t3_stub import T3_ON, Stub
from test_web import finished, wait_until, web  # noqa: F401 - web is a pytest fixture, used by name
from test_web_chat import chats  # noqa: F401 - chats is a pytest fixture, used by name
from test_web_scale import _seed_finished_runs

REPO = Path(__file__).resolve().parent.parent
GH_STUB = REPO / ".agents" / "skills" / "verify-hq" / "scripts" / "stubs" / "gh.py"


def _install_gh_stub(tmp_path: Path, monkeypatch, seed: dict) -> tuple[Path, Path, Path]:
    """Install verify-hq's offline gh stub on PATH, returning (seed_path, log_path, bin_gh_path)."""
    bin_dir = tmp_path / "gh-bin"
    bin_dir.mkdir(exist_ok=True)
    gh_bin = bin_dir / "gh"
    gh_bin.write_text(f"#!/bin/sh\nexec {sys.executable} {GH_STUB} \"$@\"\n", encoding="utf-8")
    gh_bin.chmod(0o755)
    seed_path = tmp_path / "gh-seed.json"
    log_path = tmp_path / "gh-log.jsonl"
    seed_path.write_text(json.dumps(seed), encoding="utf-8")
    monkeypatch.setenv("VERIFY_HQ_GH_SEED", str(seed_path))
    monkeypatch.setenv("VERIFY_HQ_GH_LOG", str(log_path))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return seed_path, log_path, gh_bin


def _gh_calls(log_path: Path) -> list[list[str]]:
    if not log_path.is_file():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _gh_issue(number: int, title: str, *, state: str = "open", labels: list[str] | None = None,
              repo: str = "org/demo") -> dict:
    return {
        "number": number,
        "title": title,
        "state": state,
        "labels": [{"name": n} for n in (labels or [])],
        "assignees": [{"login": "tester"}],
        "user": {"login": "tester"},
        "body": "",
        "comments": 0,
        "html_url": f"https://github.com/{repo}/issues/{number}",
    }


def _gh_pr(number: int, issue_number: int, *, state: str = "open", draft: bool = False,
           merged: bool = False, repo: str = "org/demo") -> dict:
    return {
        "number": number,
        "title": f"PR for #{issue_number}",
        "state": "closed" if merged else state,
        "draft": draft,
        "merged_at": "2026-12-05T12:00:00Z" if merged else None,
        "body": f"Closes #{issue_number}",
        "head": {"ref": f"jflow/{issue_number}"},
        "labels": [],
        "user": {"login": "tester"},
        "assignees": [],
        "requested_reviewers": [],
        "requested_teams": [],
        "html_url": f"https://github.com/{repo}/pull/{number}",
    }


def _add_worktree(checkout: Path, tmp_path: Path, repo: str, number: int) -> tuple[Path, Path]:
    """Create a real linked git worktree on branch jflow/<number> and return (worktree_dir, state_dir)."""
    wt = tmp_path / "state" / "hq" / "worktrees" / repo / str(number)
    wt.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(checkout), "worktree", "add", "-q", "-b", f"jflow/{number}", str(wt)], check=True)
    git_dir = Path(subprocess.run(["git", "-C", str(wt), "rev-parse", "--absolute-git-dir"],
                                  capture_output=True, text=True, check=True).stdout.strip())
    state_dir = git_dir / "jflow" / str(number)
    state_dir.mkdir(parents=True, exist_ok=True)
    return wt, state_dir


def _write_run(state_dir: Path, lines: list[dict], *, lock_live: bool = False):
    (state_dir / "conductor.jsonl").write_text(
        "\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8"
    )
    if lock_live:
        fd = os.open(state_dir / "conductor.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
        os.ftruncate(fd, 0)
        os.pwrite(fd, (json.dumps({"v": 1, "pid": os.getpid(), "started_at": "2026-12-06T12:00:00+00:00"}) + "\n").encode(), 0)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    return None


def test_unified_stages_and_queue_enrichment(chats, tmp_path, monkeypatch):  # noqa: F811 - the fixture, by name
    """Proof row 1: six issues spanning Spec, Building, Checking, Waiting on you, In review, and Merged
    each appear once in /api/activity and open issues once in Queue with GitHub title, unified stage,
    all linked sessions, pull request URL, and worktree path."""
    seed = {
        "login": "tester",
        "issues": {
            "org/demo": [
                _gh_issue(1, "Design unified activity", labels=["next"]),
                _gh_issue(2, "Build unified API", labels=["ready-for-agent"]),
                _gh_issue(3, "Verify check runner", labels=["ready-for-agent"]),
                _gh_issue(4, "Approve migration plan", labels=["ready-for-agent"]),
                _gh_issue(5, "Polish queue links", labels=["status:review"]),
                _gh_issue(6, "Ship historical merge", state="closed"),
                _gh_issue(7, "Drop obsolete command", state="closed"),
                _gh_issue(8, "Recover crashed run", labels=["ready-for-agent"]),
            ],
        },
        "pulls": {
            "org/demo": [
                _gh_pr(105, 5, state="open", draft=False),
                _gh_pr(106, 6, state="closed", merged=True),
            ],
        },
    }
    _install_gh_stub(tmp_path, monkeypatch, seed)

    token = "t3tok-unified"
    monkeypatch.setenv("HQ_T3_TOKEN", token)
    monkeypatch.setattr("test_web.HQ", T3_ON)
    stub = Stub(token)
    open_fds = []
    try:
        pid = stub.seed_project(str(chats.root.resolve()), "inst")
        # #1: open T3 spec chat -> Spec
        stub.seed_thread(pid, "t-spec-1", title="Spec #1", status="idle", settled=False,
                         updated_at="2026-12-06T10:01:00Z", issues=[{"repo": "org/demo", "number": 1}])
        # #5: open T3 spec chat + finished run + ready PR -> In review
        stub.seed_thread(pid, "t-spec-5", title="Spec #5", status="idle", settled=False,
                         updated_at="2026-12-06T10:05:00Z", issues=[{"repo": "org/demo", "number": 5}])
        # #6: settled T3 chat + finished run + merged PR -> Merged
        stub.seed_thread(pid, "t-spec-6", title="Spec #6", status="idle", settled=True,
                         settled_at="2026-12-06T10:06:00Z", updated_at="2026-12-06T10:06:00Z",
                         issues=[{"repo": "org/demo", "number": 6}])

        wt2, s2 = _add_worktree(chats.checkout, tmp_path, "org/demo", 2)
        open_fds.append(_write_run(s2, [
            {"v": 1, "step": "conductor", "event": "start", "for": "build", "at": "2026-12-06T10:02:00+00:00"},
        ], lock_live=True))
        _, s3 = _add_worktree(chats.checkout, tmp_path, "org/demo", 3)
        open_fds.append(_write_run(s3, [
            {"v": 1, "step": "conductor", "event": "start", "for": "check", "at": "2026-12-06T10:03:00+00:00"},
        ], lock_live=True))
        _, s4 = _add_worktree(chats.checkout, tmp_path, "org/demo", 4)
        _write_run(s4, [
            {"v": 1, "step": "conductor", "event": "start", "for": "build", "at": "2026-12-06T10:04:00+00:00"},
            {"v": 1, "step": "conductor", "event": "stop", "exit": 2,
             "reason": "The human decides: approve #4", "at": "2026-12-06T10:04:30+00:00"},
        ])
        wt5, s5 = _add_worktree(chats.checkout, tmp_path, "org/demo", 5)
        _write_run(s5, [
            {"v": 1, "step": "conductor", "event": "start", "for": "build", "at": "2026-12-06T10:05:10+00:00"},
            {"v": 1, "step": "conductor", "event": "stop", "exit": 0, "reason": "Done #5",
             "at": "2026-12-06T10:05:20+00:00"},
        ])
        _, s6 = _add_worktree(chats.checkout, tmp_path, "org/demo", 6)
        _write_run(s6, [
            {"v": 1, "step": "conductor", "event": "stop", "exit": 0, "reason": "Done #6",
             "at": "2026-12-06T10:06:10+00:00"},
        ])
        _, s7 = _add_worktree(chats.checkout, tmp_path, "org/demo", 7)
        _write_run(s7, [
            {"v": 1, "step": "conductor", "event": "stop", "exit": 0, "reason": "Done #7",
             "at": "2026-12-06T10:07:00+00:00"},
        ])
        _, s8 = _add_worktree(chats.checkout, tmp_path, "org/demo", 8)
        _write_run(s8, [
            {"v": 1, "step": "conductor", "event": "stop", "exit": 1, "reason": "Failed #8",
             "at": "2026-12-06T10:08:00+00:00"},
        ])

        chats.start("--t3-url", stub.url)
        wait_until(lambda: chats.call("GET", "/api/activity")[1]["total"] == 8, timeout=8.0)

        code, act = chats.call("GET", "/api/activity?limit=50")
        assert code == 200 and act["warnings"] == []
        by_id = {i["id"]: i for i in act["items"]}
        assert len(by_id) == 8
        expected = {
            "org/demo#1": ("Design unified activity", "spec", "Spec"),
            "org/demo#2": ("Build unified API", "building", "Building"),
            "org/demo#3": ("Verify check runner", "checking", "Checking"),
            "org/demo#4": ("Approve migration plan", "waiting", "Waiting on you"),
            "org/demo#5": ("Polish queue links", "review", "In review"),
            "org/demo#6": ("Ship historical merge", "merged", "Merged"),
            "org/demo#7": ("Drop obsolete command", "closed", "Closed"),
            "org/demo#8": ("Recover crashed run", "stopped", "Stopped"),
        }
        for key, (title, stage, label) in expected.items():
            row = by_id[key]
            assert (row["title"], row["stage"], row["stage_label"]) == (title, stage, label), key

        # Issue #5 collapses both its spec chat and finished run, links PR #105 and worktree.
        row5 = by_id["org/demo#5"]
        assert {s["id"] for s in row5["sessions"]} == {"org/demo#5", hq_t3.chat_id("t-spec-5")}
        assert row5["pull_request"]["number"] == 105
        assert row5["pull_request"]["url"] == "https://github.com/org/demo/pull/105"
        assert row5["worktree"]["path"] == str(wt5)
        assert by_id["org/demo#2"]["worktree"]["path"] == str(wt2)
        # Issue #6 collapses run + settled T3 chat and links merged PR #106.
        row6 = by_id["org/demo#6"]
        assert {s["id"] for s in row6["sessions"]} == {"org/demo#6", hq_t3.chat_id("t-spec-6")}
        assert row6["pull_request"]["merged"] is True and row6["pull_request"]["number"] == 106

        # Queue lists each open issue once (PR #105 folded into #5) with unified stage, sessions, PR and worktree.
        code, q = chats.call("GET", "/api/factories/inst/queue")
        assert code == 200
        q_by_id = {f"{i['repo']}#{i['number']}": i for i in q["items"] if i["kind"] == "issue"}
        assert all(i["kind"] == "issue" for i in q["items"])
        assert q_by_id["org/demo#1"]["stage_label"] == "Spec"
        assert q_by_id["org/demo#2"]["stage_label"] == "Building"
        assert q_by_id["org/demo#3"]["stage_label"] == "Checking"
        assert q_by_id["org/demo#4"]["stage_label"] == "Waiting on you"
        assert q_by_id["org/demo#5"]["stage_label"] == "In review"
        assert {s["id"] for s in q_by_id["org/demo#5"]["sessions"]} == {"org/demo#5", hq_t3.chat_id("t-spec-5")}
        assert q_by_id["org/demo#5"]["pull_requests"][0]["url"] == "https://github.com/org/demo/pull/105"
        assert q_by_id["org/demo#5"]["worktree"]["path"] == str(wt5)
    finally:
        for fd in open_fds:
            if fd is not None:
                os.close(fd)
        stub.close()


def test_multi_session_click_priority_and_header_links(chats, tmp_path, monkeypatch):  # noqa: F811 - the fixture, by name
    """Proof row 2: multi-session click priority across all four combinations plus linked_sessions
    exposed on /api/threads/<owner>/<repo>/<N> and /api/chats/<id> for session header switchers."""
    seed = {
        "login": "tester",
        "issues": {
            "org/demo": [
                _gh_issue(11, "Case 1 finished run plus newer idle chat", labels=["ready-for-agent"]),
                _gh_issue(12, "Case 2 running chat plus running run", labels=["ready-for-agent"]),
                _gh_issue(13, "Case 3 waiting chat plus finished run", labels=["ready-for-agent"]),
                _gh_issue(14, "Case 4 waiting run plus open chat", labels=["ready-for-agent"]),
            ],
        },
        "pulls": {},
    }
    _install_gh_stub(tmp_path, monkeypatch, seed)
    token = "t3tok-priority"
    monkeypatch.setenv("HQ_T3_TOKEN", token)
    monkeypatch.setattr("test_web.HQ", T3_ON)
    stub = Stub(token)
    open_fds = []
    try:
        pid = stub.seed_project(str(chats.root.resolve()), "inst")
        # Case 1: finished run (10:00) + newer idle spec chat (10:05) -> spec chat wins.
        _, s11 = _add_worktree(chats.checkout, tmp_path, "org/demo", 11)
        _write_run(s11, [{"v": 1, "step": "conductor", "event": "stop", "exit": 0, "reason": "Done",
                          "at": "2026-12-06T10:00:00+00:00"}])
        stub.seed_thread(pid, "t-case-1", title="Spec #11", status="idle", settled=False,
                         updated_at="2026-12-06T10:05:00Z", issues=[{"repo": "org/demo", "number": 11}])

        # Case 2: running chat + running conductor run -> conductor run wins.
        _, s12 = _add_worktree(chats.checkout, tmp_path, "org/demo", 12)
        open_fds.append(_write_run(s12, [{"v": 1, "step": "conductor", "event": "start", "for": "build",
                                          "at": "2026-12-06T10:01:00+00:00"}], lock_live=True))
        stub.seed_thread(pid, "t-case-2", title="Spec #12", status="running", run="r-2", script=["hold"],
                         settled=False, updated_at="2026-12-06T10:06:00Z",
                         issues=[{"repo": "org/demo", "number": 12}])

        # Case 3: waiting chat (pending approval) + finished run -> waiting chat wins.
        _, s13 = _add_worktree(chats.checkout, tmp_path, "org/demo", 13)
        _write_run(s13, [{"v": 1, "step": "conductor", "event": "stop", "exit": 0, "reason": "Done",
                          "at": "2026-12-06T10:08:00+00:00"}])
        stub.seed_thread(
            pid, "t-case-3", title="Spec #13", status="running", run="r-3", pending=1, script=["hold"],
            settled=False, updated_at="2026-12-06T10:02:00Z", issues=[{"repo": "org/demo", "number": 13}],
            items=[{"type": "approval_request", "status": "in_progress", "itemId": "ap-1", "text": "Allow shell command"}],
        )

        # Case 4: waiting conductor run + open idle chat -> waiting conductor run wins.
        _, s14 = _add_worktree(chats.checkout, tmp_path, "org/demo", 14)
        _write_run(s14, [{"v": 1, "step": "conductor", "event": "stop", "exit": 2,
                          "reason": "The human decides: approve #14", "at": "2026-12-06T10:03:00+00:00"}])
        stub.seed_thread(pid, "t-case-4", title="Spec #14", status="idle", settled=False,
                         updated_at="2026-12-06T10:09:00Z", issues=[{"repo": "org/demo", "number": 14}])

        chats.start("--t3-url", stub.url)
        cid1, cid2, cid3, cid4 = (hq_t3.chat_id(f"t-case-{i}") for i in range(1, 5))
        # Wait until T3 poller discovers all 4 threads and reads the waiting approval on #13.
        def ready():
            by_id = {c["id"]: c for c in chats.call("GET", "/api/state")[1]["chats"]}
            return {cid1, cid2, cid3, cid4} <= set(by_id) and by_id[cid3]["status"] == "waiting"

        wait_until(ready, timeout=10.0)

        act = {i["id"]: i for i in chats.call("GET", "/api/activity")[1]["items"]}
        assert act["org/demo#11"]["primary_session"]["id"] == cid1
        assert [s["id"] for s in act["org/demo#11"]["sessions"]] == [cid1, "org/demo#11"]
        assert act["org/demo#12"]["primary_session"]["id"] == "org/demo#12"
        assert [s["id"] for s in act["org/demo#12"]["sessions"]] == ["org/demo#12", cid2]
        assert act["org/demo#13"]["primary_session"]["id"] == cid3
        assert [s["id"] for s in act["org/demo#13"]["sessions"]] == [cid3, "org/demo#13"]
        assert act["org/demo#14"]["primary_session"]["id"] == "org/demo#14"
        assert [s["id"] for s in act["org/demo#14"]["sessions"]] == ["org/demo#14", cid4]

        # Session header switcher metadata on GET /api/threads/<owner>/<repo>/<N> and GET /api/chats/<id>.
        code, t_meta = chats.call("GET", "/api/threads/org/demo/11")
        assert code == 200 and [s["id"] for s in t_meta["linked_sessions"]] == [cid1]
        code, c_meta = chats.call("GET", f"/api/chats/{cid1}")
        assert code == 200 and [s["id"] for s in c_meta["linked_sessions"]] == ["org/demo#11"]
    finally:
        for fd in open_fds:
            if fd is not None:
                os.close(fd)
        stub.close()


def test_activity_github_metadata_cache_refresh_search_and_fallback(chats, tmp_path, monkeypatch):  # noqa: F811 - the fixture, by name
    """Proof row 3: 30 finished runs (15 merged PRs + 15 closed unmerged issues); /api/state makes 0 gh calls;
    first /api/activity populates titles and Merged vs Closed in <30 gh calls; second call makes 0 new gh calls;
    ?refresh=1 refetches; title search matches a closed issue; failing gh + ?refresh=1 returns HTTP 200 with
    owner/repo#N fallback rows and a warning."""
    issues = []
    pulls = []
    for n in range(1, 31):
        kind = "Merged feature" if n <= 15 else "Closed experiment"
        issues.append(_gh_issue(n, f"{kind} alpha-{n:02d}", state="closed"))
        if n <= 15:
            pulls.append(_gh_pr(200 + n, n, state="closed", merged=True))
    _seed_finished_runs(chats.checkout, 30, base_time=datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc))
    _, log_path, gh_bin = _install_gh_stub(tmp_path, monkeypatch, {
        "login": "tester",
        "issues": {"org/demo": issues},
        "pulls": {"org/demo": pulls},
    })
    chats.start()

    # 1. Poll /api/state 5 times -> 0 gh calls.
    for _ in range(5):
        code, state = chats.call("GET", "/api/state")
        assert code == 200 and len(state["threads"]) == 20
    assert _gh_calls(log_path) == []

    # 2. First GET /api/activity -> fewer gh calls than issues (4 < 30), populates titles and Merged vs Closed.
    code, act1 = chats.call("GET", "/api/activity?limit=50")
    assert code == 200 and act1["warnings"] == [] and act1["total"] == 30
    calls_after_first = len(_gh_calls(log_path))
    assert 0 < calls_after_first < 30, calls_after_first
    by_id = {i["id"]: i for i in act1["items"]}
    for n in range(1, 16):
        assert by_id[f"org/demo#{n}"]["title"] == f"Merged feature alpha-{n:02d}"
        assert by_id[f"org/demo#{n}"]["stage"] == "merged"
        assert by_id[f"org/demo#{n}"]["stage_label"] == "Merged"
    for n in range(16, 31):
        assert by_id[f"org/demo#{n}"]["title"] == f"Closed experiment alpha-{n:02d}"
        assert by_id[f"org/demo#{n}"]["stage"] == "closed"
        assert by_id[f"org/demo#{n}"]["stage_label"] == "Closed"

    # 3. Second GET /api/activity -> 0 new gh calls.
    code, act2 = chats.call("GET", "/api/activity?limit=50")
    assert code == 200 and act2["total"] == 30
    assert len(_gh_calls(log_path)) == calls_after_first

    # 4. GET /api/activity?refresh=1 -> refetches.
    code, act3 = chats.call("GET", "/api/activity?refresh=1&limit=50")
    assert code == 200 and act3["warnings"] == []
    calls_after_refresh = len(_gh_calls(log_path))
    assert calls_after_refresh > calls_after_first

    # 5. Search by a closed issue's GitHub title matches from cache.
    code, found = chats.call("GET", f"/api/activity?q={urllib.parse.quote('Closed experiment alpha-22')}")
    assert code == 200 and [i["id"] for i in found["items"]] == ["org/demo#22"]
    assert len(_gh_calls(log_path)) == calls_after_refresh

    # 6. Make stub gh exit 1 and call GET /api/activity?refresh=1 -> HTTP 200, fallback owner/repo#N, warning.
    gh_bin.write_text("#!/bin/sh\necho 'gh: upstream outage' >&2\nexit 1\n", encoding="utf-8")
    gh_bin.chmod(0o755)
    code, fallback = chats.call("GET", "/api/activity?refresh=1&limit=50")
    assert code == 200 and fallback["total"] == 30
    assert len(fallback["warnings"]) == 1 and "org/demo" in fallback["warnings"][0]
    assert all(i["title"] == i["id"] and i["github_title"] is None for i in fallback["items"])


def test_worktree_links_live_presence_and_removal(chats, tmp_path, monkeypatch):  # noqa: F811 - the fixture, by name
    """Proof row 4 (API side): worktree path shows on Activity and Queue while the jflow/<N> worktree exists
    on disk and disappears immediately after `git worktree remove`, even within Queue's 60s GitHub cache."""
    _install_gh_stub(tmp_path, monkeypatch, {
        "login": "tester",
        "issues": {"org/demo": [_gh_issue(21, "Live worktree test", labels=["ready-for-agent"])]},
        "pulls": {},
    })
    wt, state_dir = _add_worktree(chats.checkout, tmp_path, "org/demo", 21)
    _write_run(state_dir, [{"v": 1, "step": "conductor", "event": "stop", "exit": 0, "reason": "Done",
                            "at": "2026-12-06T10:00:00+00:00"}])
    chats.start()

    act = chats.call("GET", "/api/activity")[1]
    assert act["items"][0]["worktree"] == {"path": str(wt)}
    q = chats.call("GET", "/api/factories/inst/queue")[1]
    assert q["items"][0]["worktree"] == {"path": str(wt)}

    subprocess.run(["git", "-C", str(chats.checkout), "worktree", "remove", "--force", str(wt)], check=True)
    # Without ?refresh=1, both Activity and Queue immediately reflect the removed worktree.
    act_after = chats.call("GET", "/api/activity")[1]
    assert act_after["items"][0]["worktree"] is None
    q_after = chats.call("GET", "/api/factories/inst/queue")[1]
    assert q_after["items"][0]["worktree"] is None


def test_closed_history_past_300_items_resolves_merged_pr_and_titles(chats, tmp_path, monkeypatch):  # noqa: F811 - the fixture, by name
    """check-1 defect 1: historical runs behind 300+ newer closed issues and PRs paginate past page 3
    and resolve both their Merged PR link and all older issue titles."""
    issues = [_gh_issue(n, f"Newer closed {n}", state="closed") for n in range(1000, 1300)] + [
        _gh_issue(n, f"Old issue {n}", state="closed") for n in range(1, 16)
    ]
    pulls = [_gh_pr(n + 2000, n, merged=True) for n in range(1000, 1300)] + [
        _gh_pr(101, 1, merged=True),
    ]
    _, log_path, gh_bin = _install_gh_stub(tmp_path, monkeypatch, {
        "login": "tester",
        "issues": {"org/demo": issues},
        "pulls": {"org/demo": pulls},
    })
    # Honor page/per_page slicing on closed lists, matching GitHub's REST API.
    paginated = GH_STUB.read_text(encoding="utf-8").replace(
        '    print(json.dumps([value] if "--slurp" in args else value))',
        '    if isinstance(value, list) and fields.get("state") == "closed":\n'
        '        size = int(fields.get("per_page", 100))\n'
        '        page = int(fields.get("page", 1))\n'
        '        value = value[(page - 1) * size:page * size]\n'
        '    print(json.dumps([value] if "--slurp" in args else value))',
    )
    gh_bin.write_text(f"#!{sys.executable}\n{paginated}", encoding="utf-8")
    gh_bin.chmod(0o755)
    _seed_finished_runs(chats.checkout, 15, base_time=datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc))
    chats.start()

    code, act = chats.call("GET", "/api/activity?limit=50")
    assert code == 200 and act["warnings"] == []
    by_id = {i["id"]: i for i in act["items"]}
    assert by_id["org/demo#1"]["title"] == "Old issue 1"
    assert by_id["org/demo#1"]["stage"] == "merged"
    assert by_id["org/demo#1"]["pull_request"]["number"] == 101
    for n in range(2, 16):
        assert by_id[f"org/demo#{n}"]["title"] == f"Old issue {n}"
        assert by_id[f"org/demo#{n}"]["stage"] == "closed"
    calls_first = len(_gh_calls(log_path))
    assert chats.call("GET", "/api/activity?limit=50")[0] == 200
    assert len(_gh_calls(log_path)) == calls_first


def test_state_snapshot_stays_under_15kb_after_activity_caches_multibyte_titles(chats, tmp_path, monkeypatch):  # noqa: F811 - the fixture, by name
    """check-1 defect 2: caching 103-char UTF-8 titles for finished runs in Activity never pushes /api/state
    over its 15 KB cap, while active sessions still receive their cached GitHub titles."""
    import urllib.request

    _seed_finished_runs(chats.checkout, 500, base_time=datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc), skip={501})
    _, s501 = _add_worktree(chats.checkout, tmp_path, "org/demo", 501)
    _write_run(s501, [{"v": 1, "step": "conductor", "event": "stop", "exit": 2,
                       "reason": "The human decides: approve #501", "at": "2026-12-06T12:00:00+00:00"}])
    issues = [_gh_issue(n, "中文标题" * 25 + str(n), state="closed") for n in range(481, 501)] + [
        _gh_issue(501, "Active multibyte 标题", labels=["ready-for-agent"]),
    ]
    _install_gh_stub(tmp_path, monkeypatch, {"login": "tester", "issues": {"org/demo": issues}, "pulls": {}})
    chats.start()

    code, act = chats.call("GET", "/api/activity?refresh=1&limit=50")
    assert code == 200 and act["warnings"] == []
    by_id = {i["id"]: i for i in act["items"]}
    assert by_id["org/demo#500"]["title"] == "中文标题" * 25 + "500"

    with urllib.request.urlopen(chats.url + "/api/state", timeout=10) as r:
        raw = r.read()
    assert len(raw) <= 15 * 1024, len(raw)
    state = json.loads(raw)
    # Finished runs' titles stay out of /api/state, while the active waiting run keeps its title for the sidebar.
    assert "org/demo#500" not in state["issue_titles"]
    assert state["issue_titles"].get("org/demo#501") == "Active multibyte 标题"


def test_board_labels_yield_consistent_stage_between_activity_and_queue(chats, tmp_path, monkeypatch):  # noqa: F811 - the fixture, by name
    """check-2 defect 1: issues labelled in-progress or status:doing with an idle linked spec chat resolve to
    Building in both /api/activity and /api/factories/<id>/queue, matching hq.board_fields."""
    _install_gh_stub(tmp_path, monkeypatch, {
        "login": "tester",
        "issues": {
            "org/demo": [
                _gh_issue(41, "In progress label", labels=["in-progress"]),
                _gh_issue(42, "Doing label", labels=["status:doing"]),
            ],
        },
        "pulls": {},
    })
    chats.start()
    for n in (41, 42):
        c = chats.call("POST", "/api/chats", {"factory": "inst", "issue": f"org/demo#{n}"})[1]
        chats.chat_events(c["id"], finished(1))

    act_by_id = {i["id"]: i for i in chats.call("GET", "/api/activity?refresh=1")[1]["items"]}
    q_by_id = {f"{i['repo']}#{i['number']}": i for i in chats.call("GET", "/api/factories/inst/queue?refresh=1")[1]["items"]}
    for key in ("org/demo#41", "org/demo#42"):
        assert q_by_id[key]["column"] == "In Progress"
        assert act_by_id[key]["stage"] == "building" and act_by_id[key]["stage_label"] == "Building"
        assert q_by_id[key]["stage"] == "building" and q_by_id[key]["stage_label"] == "Building"


def test_two_factories_on_one_repo_keep_their_sessions_apart(chats):  # noqa: F811 - the fixture, by name
    """Links, run details, events, Activity rows, searches and counts hold the sessions of one factory only (#393)."""
    (chats.two / "hq.yml").write_text((chats.two / "hq.yml").read_text().replace("org/two", "org/demo"))
    chats.start("--factory", str(chats.two))

    def get(path):
        return chats.call("GET", path)[1]

    def opened(factory, number, text, status):
        cid = chats.call("POST", "/api/chats", {"factory": factory, "issue": f"org/demo#{number}", "text": text, "permissions": "ask"})[1]["id"]
        wait_until(lambda: get(f"/api/chats/{cid}")["status"] == status)
        return cid

    def links(path):
        return [s["id"] for s in get(path)["linked_sessions"]]

    def rows(query=""):
        page = get(f"/api/activity?{query}")
        assert page["counts"]["all"] == len(page["items"])
        return {(i["factory"], i["id"]): (i["status"], [s["id"] for s in i["sessions"]]) for i in page["items"]}

    seven, twelve, run7, run12 = "org/demo#7", "org/demo#12", "/api/threads/org/demo/7", "/api/threads/org/demo/12"
    a7 = opened("inst", 7, "hello", "idle")
    assert get(f"{run7}?factory=two")["factory"] == "two" and links(f"{run7}?factory=two") == []
    with urllib.request.urlopen(f"{chats.url}{run7}/events?factory=inst", timeout=15) as early:  # open before the run starts
        assert chats.call("POST", "/api/threads", {"target": seven, "factory": "two"})[0] == 202
        chats.events(seven, finished(1))
        assert b"data:" not in early.read()
    asks, b12 = opened("inst", 12, "permission, please", "waiting"), opened("two", 12, "hello", "idle")
    idle12 = {("inst", twelve): ("waiting", [asks]), ("two", twelve): ("idle", [b12])}
    both7 = {("inst", seven): ("idle", [a7]), ("two", seven): ("waiting", [seven])}
    assert links(f"/api/chats/{a7}") == links(run7) == links(f"/api/chats/{asks}") == links(f"/api/chats/{b12}") == []
    assert rows() == {**both7, **idle12}

    theirs, ours = get(f"{run7}?factory=inst"), get(f"{run7}?factory=two")
    assert (theirs["factory"], theirs["status"], theirs["question"]) == ("inst", "new", None) and links(f"{run7}?factory=inst") == [a7]
    assert (ours["factory"], ours["status"]) == ("two", "waiting") and "approve the approach" in ours["question"]
    with urllib.request.urlopen(f"{chats.url}{run7}/events?factory=inst", timeout=15) as r:
        assert r.read() == b""
    assert "approve the approach" in json.dumps(chats.events(seven, finished(1)))
    for action, body in (("answer", {"answer": "yes"}), ("cancel", {})):
        assert chats.call("POST", f"{run7}/{action}", {**body, "factory": "inst"})[0] == 409

    assert chats.call("POST", "/api/threads", {"target": twelve, "factory": "two"})[0] == 202
    chats.events(twelve, finished(1))
    assert chats.call("POST", f"{run12}/answer", {"answer": "yes", "factory": "two"})[0] == 202
    chats.events(twelve, finished(2))
    assert links(run12) == [b12] and links(f"/api/chats/{b12}") == [twelve] and links(f"/api/chats/{asks}") == []
    done = {**both7, ("inst", twelve): ("waiting", [asks]), ("two", twelve): ("finished", [twelve, b12])}
    assert rows() == done and rows("factory=inst") == {k: v for k, v in done.items() if k[0] == "inst"}
    [mine] = [i for i in get("/api/activity?factory=two")["items"] if i["id"] == twelve]
    assert (mine["stage"], mine["question"], mine["updated_at"]) == ("review", None, get(run12)["updated_at"])
    question = get(f"/api/chats/{asks}")["question"]
    assert list(rows(f"q={urllib.parse.quote(question)}")) == [("inst", twelve)]
    assert rows(f"factory=two&q={urllib.parse.quote(question)}") == {} and get("/api/activity?factory=two")["counts"]["waiting"] == 1
    pages = [get(f"/api/activity?limit=1&offset={n}")["items"][0] for n in range(4)]
    assert {(i["factory"], i["id"]) for i in pages} == set(done)
