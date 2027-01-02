"""hq web: bounded /api/state snapshot, ETag/304, paged /api/activity and old-session replay (#235)."""
from __future__ import annotations

import json
import statistics
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import TYPE_CHECKING

import hq
import hq_web
from hq_web import chat as hq_chat
from hq_web import t3 as hq_t3
from t3_stub import T3_ON, Stub
from test_web import finished, start_external, wait_until, web  # noqa: F401 - web is a pytest fixture, used by name
from test_web_chat import chats  # noqa: F401 - chats is a pytest fixture, used by name

if TYPE_CHECKING:
    from pathlib import Path


def _seed_finished_runs(checkout: Path, count: int, *, base_time: datetime | None = None,
                        status_for=None, reason_for=None, skip: set[int] | None = None) -> None:
    """Create `count` synthetic conductor worktree state dirs (#1 oldest .. #count newest)."""
    start = base_time or datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
    wt_root = checkout / ".git" / "worktrees"
    wt_root.mkdir(parents=True, exist_ok=True)
    for n in range(1, count + 1):
        if skip and n in skip:
            continue
        at = (start + timedelta(minutes=n)).isoformat(timespec="seconds")
        wt_dir = wt_root / f"wt-{n}"
        # Git prunes duplicate gitdir targets, even when the shared target exists.
        dummy_git = checkout.parent / f".wt-dummy-{checkout.name}" / str(n) / ".git"
        dummy_git.parent.mkdir(parents=True, exist_ok=True)
        dummy_git.write_text(f"gitdir: {wt_dir}\n", encoding="utf-8")
        state_dir = wt_dir / "jflow" / str(n)
        state_dir.mkdir(parents=True, exist_ok=True)
        (wt_dir / "gitdir").write_text(str(dummy_git) + "\n", encoding="utf-8")
        exit_code = status_for(n) if status_for else 0
        reason = reason_for(n) if reason_for else f"Finished #{n}."
        lines = [
            {"v": 1, "step": "conductor", "event": "start", "for": "build", "at": at},
            {"v": 1, "step": "conductor", "event": "end", "for": "build", "exit": 0, "at": at},
            {"v": 1, "step": "conductor", "event": "stop", "exit": exit_code, "reason": reason, "at": at},
        ]
        (state_dir / "conductor.jsonl").write_text(
            "\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8"
        )
        (state_dir / "conductor.lock").write_text(json.dumps({"pid": 1, "started_at": at}) + "\n", encoding="utf-8")


def _raw_get(url: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, method="GET", headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()


def test_state_snapshot_cap_and_500_run_poll_latency(web):  # noqa: F811 - the fixture, by name
    """Proof row 1: at 500 finished runs, /api/state stays capped (<=20 finished, <=15 KB, <=25 ms),
    conditional If-None-Match returns 304/0 bytes in <=10 ms, and one poll cycle finishes in <=50 ms."""
    _seed_finished_runs(web.checkout, 500)

    # Measure one background poll cycle directly on Console with 500 finished worktrees.
    args = SimpleNamespace(conductor=None, jflow=None, config=None, chat_permissions=None, t3_url=None)
    console = hq_web.Console(hq, args, hq_chat.discover(hq, web.root, []))
    console.load_threads(initial=True, wait=True)
    poll_times = []
    for _ in range(5):
        t0 = time.perf_counter()
        console.load_threads(wait=False)
        poll_times.append((time.perf_counter() - t0) * 1000)
    assert statistics.median(poll_times) <= 50.0, poll_times

    web.start()
    # Warm up initial snapshot, then measure 5 fresh 200 polls and 5 conditional 304 polls.
    code, hdrs, body = _raw_get(web.url + "/api/state")
    assert code == 200 and hdrs.get("etag")
    etag = hdrs["etag"]
    state = json.loads(body)
    assert len(state["threads"]) == 20
    assert {t["number"] for t in state["threads"]} == set(range(481, 501))
    assert len(body) <= 15 * 1024, len(body)

    fresh_ms = []
    for _ in range(5):
        t0 = time.perf_counter()
        c, h, b = _raw_get(web.url + "/api/state")
        fresh_ms.append((time.perf_counter() - t0) * 1000)
        assert c == 200 and h.get("etag") == etag and len(b) <= 15 * 1024
    assert statistics.median(fresh_ms) <= 25.0, fresh_ms

    cond_ms = []
    for _ in range(5):
        t0 = time.perf_counter()
        c, h, b = _raw_get(web.url + "/api/state", {"If-None-Match": etag})
        cond_ms.append((time.perf_counter() - t0) * 1000)
        assert c == 304 and b == b"" and h.get("etag") == etag
    assert statistics.median(cond_ms) <= 10.0, cond_ms


def test_state_etag_304_and_invalidation(chats):  # noqa: F811 - the fixture, by name
    """Proof row 2: idle /api/state polls return 304 with 0 bytes; changing default permissions or
    starting a run immediately yields a new ETag and 200."""
    chats.start()
    code, hdrs, body = _raw_get(chats.url + "/api/state")
    assert code == 200
    etag1 = hdrs.get("etag")
    assert etag1 and len(body) > 0

    for inm in (etag1, f"W/{etag1}", f'"other", {etag1}'):
        c, h, b = _raw_get(chats.url + "/api/state", {"If-None-Match": inm})
        assert c == 304 and b == b"" and h.get("etag") == etag1

    code, _ = chats.call("POST", "/api/settings/permissions", {"mode": "ask"})
    assert code == 200
    code, hdrs, body = _raw_get(chats.url + "/api/state", {"If-None-Match": etag1})
    assert code == 200
    etag2 = hdrs.get("etag")
    assert etag2 and etag2 != etag1
    assert json.loads(body)["default_permissions"] == "ask"

    code, _ = chats.call("POST", "/api/threads", {"target": "org/demo#7"})
    assert code == 202
    chats.events("org/demo#7", finished(1))
    code, hdrs, body = _raw_get(chats.url + "/api/state", {"If-None-Match": etag2})
    assert code == 200
    etag3 = hdrs.get("etag")
    assert etag3 and etag3 != etag2
    threads = json.loads(body)["threads"]
    assert any(t["id"] == "org/demo#7" and t["status"] == "waiting" for t in threads)


def test_500_finished_runs_external_resume_and_open_chat_in_state_and_inbox(chats, tmp_path):  # noqa: F811 - the fixture, by name
    """Proof row 3: with 500 finished runs on disk, an external lock-holding conductor on #1 that
    stops exit 2 and an open live chat both appear in /api/state alongside <=20 finished threads,
    and #1 appears in /api/inbox."""
    base = datetime(2026, 11, 1, 0, 0, 0, tzinfo=timezone.utc)
    # Give #1 a real jflow/1 worktree so `hq conduct org/demo#1` resumes the exact same worktree and log.
    wt1 = tmp_path / "state" / "hq" / "worktrees" / "org" / "demo" / "1"
    wt1.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(chats.checkout), "worktree", "add", "-q", "-b", "jflow/1", str(wt1)], check=True)
    at1 = (base + timedelta(minutes=1)).isoformat(timespec="seconds")
    state1 = chats.checkout / ".git" / "worktrees" / "1" / "jflow" / "1"
    state1.mkdir(parents=True, exist_ok=True)
    (state1 / "conductor.jsonl").write_text("\n".join(json.dumps(line) for line in [
        {"v": 1, "step": "conductor", "event": "start", "for": "build", "at": at1},
        {"v": 1, "step": "conductor", "event": "end", "for": "build", "exit": 0, "at": at1},
        {"v": 1, "step": "conductor", "event": "stop", "exit": 0, "reason": "Finished #1.", "at": at1},
    ]) + "\n", encoding="utf-8")
    _seed_finished_runs(chats.checkout, 500, base_time=base, skip={1})
    chats.start()

    initial = chats.call("GET", "/api/state")[1]
    assert all(t["id"] != "org/demo#1" for t in initial["threads"])

    code, open_chat = chats.call("POST", "/api/chats", {"text": "keep open"})
    assert code == 201
    chats.chat_events(open_chat["id"], finished(1))

    ext = start_external(chats, tmp_path, "org/demo#1")
    try:
        assert ext.wait(10) == 2
    finally:
        if ext.poll() is None:
            ext.kill()
            ext.wait(5)

    def find_waiting():
        s = chats.call("GET", "/api/state")[1]
        return s if any(t["id"] == "org/demo#1" and t["status"] == "waiting" for t in s["threads"]) else None

    state = wait_until(find_waiting, timeout=5.0)
    finished_threads = [t for t in state["threads"] if t["status"] == "finished"]
    assert len(finished_threads) <= 20
    assert any(t["id"] == "org/demo#1" and t["status"] == "waiting" for t in state["threads"])
    assert any(c["id"] == open_chat["id"] and c["status"] == "idle" for c in state["chats"])

    inbox = chats.call("GET", "/api/inbox?everyone=1")[1]
    assert any(r["id"] == "org/demo#1" and r["status"] == "waiting" for r in inbox["runs"])


def test_activity_paging_filters_counts_redaction_and_host_guard(chats):  # noqa: F811 - the fixture, by name
    """Proof row 6 (#251): /api/activity pages 65 unified items across two factories (mixing multi-session issues,
    standalone historical runs, and unlinked closed chats) newest first with accurate search, factory, and stage
    filters, redacts token-shaped text and returns 403 on foreign Host and 400 on invalid params."""
    secret = "ghp_1234567890abcdefghijklmnopqrstuvwxyzABCD"
    two_checkout = chats.two.parent / "two"

    def status_for(n: int) -> int:
        if n == 1:
            return 2  # waiting with secret in stop reason
        if n in (2, 3):
            return 1  # failed -> stopped
        return 0  # finished -> review (fallback when GitHub has no closed/merged state)

    def reason_for(n: int) -> str:
        if n == 1:
            return f"The human decides: check secret {secret} on alpha-needle"
        return f"Done run {n}"

    # 33 issues in inst + 30 issues in two + 2 unlinked closed chats in two = 65 unified items.
    _seed_finished_runs(chats.checkout, 33, base_time=datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc),
                        status_for=status_for, reason_for=reason_for)
    _seed_finished_runs(two_checkout, 30, base_time=datetime(2026, 12, 2, 0, 0, tzinfo=timezone.utc))
    chats.start("--factory", str(chats.two))

    # Attach a linked spec chat to org/demo#5 so #5 collapses 2 sessions into 1 unified row (total stays 65).
    linked = chats.call("POST", "/api/chats", {"factory": "inst", "issue": "org/demo#5"})[1]
    chats.chat_events(linked["id"], finished(1))

    # Add 2 unlinked closed chats in factory two so unlinked closed chats stay visible alongside unified issues.
    closed_ids = []
    for idx in range(2):
        c = chats.call("POST", "/api/chats", {"factory": "two", "text": f"closed beta-needle {idx}"})[1]
        chats.chat_events(c["id"], finished(1))
        assert chats.call("POST", f"/api/chats/{c['id']}/close", {})[0] == 202
        closed_ids.append(c["id"])

    # Walk every page of /api/activity and check ordering, completeness and no duplicates/gaps.
    seen_items = []
    offset = 0
    while True:
        code, page = chats.call("GET", f"/api/activity?limit=20&offset={offset}")
        assert code == 200
        assert secret not in json.dumps(page)
        assert page["total"] == 65 and page["filtered_total"] == 65
        seen_items.extend(page["items"])
        if not page["has_more"]:
            assert page["next_offset"] is None
            break
        assert page["next_offset"] == offset + len(page["items"])
        offset = page["next_offset"]

    assert len(seen_items) == 65
    assert len({item["id"] for item in seen_items}) == 65
    times = [hq_web._parse_ts(item.get("updated_at")) for item in seen_items]
    assert times == sorted(times, reverse=True)
    # Multi-session org/demo#5 appears once with both sessions and stage Spec (newer idle chat).
    item_five = next(i for i in seen_items if i["id"] == "org/demo#5")
    assert item_five["kind"] == "issue" and len(item_five["sessions"]) == 2
    assert item_five["primary_session"]["id"] == linked["id"] and item_five["stage"] == "spec"
    assert set(closed_ids) <= {i["id"] for i in seen_items if i["kind"] == "chat"}

    # Redaction check on #1 and secret search oracle check.
    code, found_one = chats.call("GET", "/api/activity?q=alpha-needle")
    assert code == 200 and found_one["filtered_total"] == 1
    assert found_one["items"][0]["id"] == "org/demo#1"
    assert "[redacted]" in (found_one["items"][0]["question"] or "")
    assert secret not in json.dumps(found_one)
    assert chats.call("GET", f"/api/activity?q={urllib.parse.quote(secret)}")[1]["filtered_total"] == 0

    # Factory filter + stage filter + stage counts reflect factory and search (not stage).
    code, inst_stopped = chats.call("GET", "/api/activity?factory=inst&stage=stopped")
    assert code == 200 and inst_stopped["filtered_total"] == 2
    assert {i["id"] for i in inst_stopped["items"]} == {"org/demo#2", "org/demo#3"}
    assert inst_stopped["counts"] == {
        "all": 33, "spec": 1, "building": 0, "checking": 0, "waiting": 1,
        "review": 29, "merged": 0, "closed": 0, "stopped": 2,
    }

    code, two_closed = chats.call("GET", "/api/activity?factory=two&stage=closed")
    assert code == 200 and two_closed["filtered_total"] == 2
    assert set(closed_ids) == {i["id"] for i in two_closed["items"]}
    assert two_closed["counts"] == {
        "all": 32, "spec": 0, "building": 0, "checking": 0, "waiting": 0,
        "review": 30, "merged": 0, "closed": 2, "stopped": 0,
    }

    code, search_two = chats.call("GET", "/api/activity?factory=two&q=beta-needle")
    assert code == 200 and search_two["filtered_total"] == 2
    assert search_two["counts"]["all"] == 2 and search_two["counts"]["closed"] == 2

    # Issue ref search matches exact #1 (not #10..#19) and multi-match search stays strictly newest-first.
    code, exact_one = chats.call("GET", f"/api/activity?q={urllib.parse.quote('org/demo#1')}")
    assert code == 200 and [i["id"] for i in exact_one["items"]] == ["org/demo#1"]
    code, multi = chats.call("GET", "/api/activity?q=org/demo&limit=200")
    assert code == 200 and len(multi["items"]) == 33
    multi_times = [hq_web._parse_ts(i.get("updated_at")) for i in multi["items"]]
    assert multi_times == sorted(multi_times, reverse=True)

    # Foreign Host rejected with HTTP 403, invalid query params rejected with 400.
    assert chats.call("GET", "/api/activity", headers={"Host": "evil.example"})[0] == 403
    assert chats.call("GET", "/api/activity?offset=-1")[0] == 400
    assert chats.call("GET", "/api/activity?limit=0")[0] == 400
    assert chats.call("GET", "/api/activity?stage=bogus")[0] == 400
    assert chats.call("GET", "/api/activity?status=bogus")[0] == 400


def test_old_sessions_outside_state_cap_load_metadata_and_history_acp_and_t3(chats, monkeypatch):  # noqa: F811 - the fixture, by name
    """Proof row 5: old finished runs and closed chats outside /api/state's 20-item recent cap
    expose their full timeline and real header metadata in both direct ACP and T3 mode."""
    # Direct ACP mode: 25 finished runs + 25 closed chats -> #1 and oldest closed chat sit outside /api/state.
    _seed_finished_runs(chats.checkout, 25)
    chats.start()
    chat_ids = []
    for i in range(1, 26):
        code, c = chats.call("POST", "/api/chats", {"text": f"ACP old chat {i}"})
        assert code == 201
        chats.chat_events(c["id"], finished(1))
        assert chats.call("POST", f"/api/chats/{c['id']}/close", {})[0] == 202
        chat_ids.append(c["id"])
        # Ensure distinct updated_at order for the oldest chat vs the 20 newest.
        if i == 1:
            time.sleep(1.1)

    oldest_acp = chat_ids[0]
    state = chats.call("GET", "/api/state")[1]
    assert all(t["id"] != "org/demo#1" for t in state["threads"])
    assert all(c["id"] != oldest_acp for c in state["chats"])

    code, t_meta = chats.call("GET", "/api/threads/org/demo/1")
    assert code == 200 and t_meta["id"] == "org/demo#1" and t_meta["status"] == "finished" and t_meta["factory"] == "inst"
    evs = chats.events("org/demo#1", finished(1))
    assert evs[-1]["result"]["status"] == "finished"

    code, c_meta = chats.call("GET", f"/api/chats/{oldest_acp}")
    assert code == 200 and c_meta["id"] == oldest_acp
    assert c_meta["title"] == "ACP old chat 1" and c_meta["factory"] == "inst" and c_meta["status"] == "closed"
    assert c_meta["permissions"] == "auto" and c_meta["seat"]["model"] == "m-spec"
    c_evs = chats.chat_events(oldest_acp, finished(1))
    assert "ACP old chat 1" in "".join(e.get("delta", "") for e in c_evs if e["type"] == "TEXT_MESSAGE_CONTENT")
    chats.stop()

    # T3 mode: 25 settled threads -> oldest sits outside /api/state's cap and still loads metadata + history.
    token = "t3tok-scale-test"
    monkeypatch.setenv("HQ_T3_TOKEN", token)
    monkeypatch.setattr("test_web.HQ", T3_ON)
    stub = Stub(token)
    try:
        pid = stub.seed_project(str(chats.root.resolve()), "inst")
        base = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
        for i in range(1, 26):
            ts = (base + timedelta(minutes=i)).isoformat(timespec="seconds").replace("+00:00", "Z")
            stub.seed_thread(
                pid, f"t-old-{i}", title=f"T3 old chat {i}", status="idle", settled=True, settled_at=ts,
                created_at=ts, updated_at=ts, turns=1,
                items=[
                    {"type": "user_message", "status": "completed", "itemId": f"u-{i}", "text": f"Hello {i}"},
                    {"type": "assistant_message", "status": "completed", "itemId": f"a-{i}", "text": f"Reply {i}"},
                ],
            )
        chats.start("--t3-url", stub.url)
        oldest_t3 = hq_t3.chat_id("t-old-1")
        wait_until(lambda: chats.call("GET", "/api/activity")[1]["total"] >= 50, timeout=5.0)
        state = chats.call("GET", "/api/state")[1]
        assert len([c for c in state["chats"] if c["status"] == "closed"]) == 20
        assert all(c["id"] != oldest_t3 for c in state["chats"])

        code, meta = chats.call("GET", f"/api/chats/{oldest_t3}")
        assert code == 200 and meta["title"] == "T3 old chat 1" and meta["factory"] == "inst"
        assert meta["status"] == "closed" and meta["backend"] == "t3" and meta["t3"]["threadId"] == "t-old-1"
        c_evs = chats.chat_events(oldest_t3, finished(1))
        said = "".join(e.get("delta", "") for e in c_evs if e["type"] == "TEXT_MESSAGE_CONTENT")
        assert "Hello 1" in said and "Reply 1" in said
    finally:
        stub.close()


def test_t3_settled_threads_past_first_list_page_stay_in_activity(chats, monkeypatch):  # noqa: F811 - the fixture, by name
    """check-1 defect 2: 130 settled T3 threads across 2 list pages all appear in /api/activity
    totals, pages and search, while staying read-free until opened on demand."""
    token = "t3tok-history-130"
    monkeypatch.setenv("HQ_T3_TOKEN", token)
    monkeypatch.setattr("test_web.HQ", T3_ON)
    stub = Stub(token)
    try:
        pid = stub.seed_project(str(chats.two.resolve()), "two")
        base = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
        for i in range(130):
            ts = (base + timedelta(minutes=i)).isoformat(timespec="seconds").replace("+00:00", "Z")
            stub.seed_thread(
                pid, f"history-{i:03d}", title=f"T3 historical {i}", status="idle",
                settled=True, settled_at=ts, created_at=ts, updated_at=ts, turns=1,
                issues=[{"repo": "org/two", "number": 42}] if i == 0 else [],
                items=[
                    {"type": "user_message", "status": "completed", "itemId": f"u-{i}", "text": f"Ask {i}"},
                    {"type": "assistant_message", "status": "completed", "itemId": f"a-{i}", "text": f"Ans {i}"},
                ],
            )
        chats.start("--factory", str(chats.two), "--t3-url", stub.url)
        wait_until(lambda: chats.call("GET", "/api/activity")[1]["total"] == 130, timeout=8.0)

        # All 130 appear in Activity newest-first across pages with zero t3_thread_read calls.
        code, page = chats.call("GET", "/api/activity?limit=200")
        assert code == 200 and page["total"] == 130 and len(page["items"]) == 130
        times = [hq_web._parse_ts(i.get("updated_at")) for i in page["items"]]
        assert times == sorted(times, reverse=True)
        assert stub.names().count("t3_thread_read") == 0

        # Oldest page-2 thread preserves its linked issue in Activity before opening, stays absent from /api/state,
        # and opens on demand with full history.
        oldest = hq_t3.chat_id("history-000")
        assert all(c["id"] != oldest for c in chats.call("GET", "/api/state")[1]["chats"])
        found_issue = chats.call("GET", f"/api/activity?q={urllib.parse.quote('org/two#42')}")[1]
        assert [i["id"] for i in found_issue["items"]] == ["org/two#42"]
        assert found_issue["items"][0]["kind"] == "issue"
        assert found_issue["items"][0]["issue"] == "org/two#42"
        assert found_issue["items"][0]["primary_session"]["id"] == oldest
        found = chats.call("GET", "/api/activity?q=T3%20historical%200")[1]
        assert any(i["id"] == "org/two#42" and i["primary_session"]["id"] == oldest for i in found["items"])
        code, meta = chats.call("GET", f"/api/chats/{oldest}")
        assert code == 200 and meta["title"] == "T3 historical 0" and meta["status"] == "closed"
        assert meta["issue"] == "org/two#42"
        evs = chats.chat_events(oldest, finished(1))
        assert "Ans 0" in "".join(e.get("delta", "") for e in evs if e["type"] == "TEXT_MESSAGE_CONTENT")
    finally:
        stub.close()
