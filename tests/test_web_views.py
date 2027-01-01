"""hq web's multi-factory console: the read-only factory views, the global Inbox and Settings, and one start per issue
across factories (#166)."""
import argparse
import json
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path

import hq
import pytest
import yaml
from conftest import write_index
from test_web import web  # noqa: F401 - web is a pytest fixture, used by name
from test_web_chat import factory

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cli"))
import hq_web
from hq_web import chat

REPO = Path(__file__).resolve().parent.parent
TOKEN = "ghp_" + "b2" * 20


def console(web_client, *extra: Path) -> hq_web.Console:
    a = argparse.Namespace(root=str(web_client.root), conductor=str(web_client.root.parent.parent / "stub.py"),
                           config=None, jflow=None, chat_permissions=None, gate_label=None, gate_column=None)
    skipped = []
    c = hq_web.Console(hq, a, chat.discover(hq, web_client.root.resolve(), [str(p) for p in extra], skipped))
    c.skipped = skipped
    return c


@pytest.fixture
def two(web, tmp_path, monkeypatch):  # noqa: F811 - the fixture, by name
    """Factory A, `inst`, with a roster, lanes, a workflow and decisions holding a secret, benchmarks, a scores index
    and its hq.yml brain; factory B, `two`, with .jflow/config.json only and no brain."""
    a = web.root
    cfg = yaml.safe_load((a / "hq.yml").read_text())
    cfg.update(brain=str(tmp_path / "brain"), jev=False, lanes={"jflow": {"description": "code", "steps": ["spec", "done"]}},
               default_lane="jflow")
    (a / "hq.yml").write_text(yaml.safe_dump(cfg))
    (a / "PRODUCT.md").write_text("# Inst\n\nA factory that ships the demo app.\n")
    for name in ("roster.yml", "agents", "harnesses", "benchmarks"):
        (shutil.copytree if (REPO / name).is_dir() else shutil.copy)(REPO / name, a / name)
    (a / ".github" / "workflows").mkdir(parents=True)
    (a / ".github" / "workflows" / "ci.yml").write_text(f"name: CI\non: [push, pull_request]\nenv:\n  token: {TOKEN}\n")
    (a / "scores").mkdir()
    (a / "scores" / "decisions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"v": 1, "at": "2026-11-01T00:00:00+00:00", "repo": "org/demo", "decision": "approve", "reason": "old"},
        {"v": 1, "at": "2026-11-02T00:00:00+00:00", "repo": "org/demo", "decision": "reject", "reason": f"leaked {TOKEN}"}]))
    run = dict.fromkeys(hq.RUN_COLUMNS) | {"grp": "org/demo", "repo": "org/demo", "slug": "s", "status": "done", "retrieval": "off",
                                          "healthy": 1, "builder_model": "m", "builder_effort": "medium",
                                          "sessions": 3, "checks": 1, "fix_rounds": 0, "corrections": 2}
    write_index(a, [run], [{"key": "org/demo", "short": "demo", "name": "org/demo"}])
    brain = tmp_path / "brain"
    (brain / "raw").mkdir(parents=True)
    (brain / "wiki" / "lessons").mkdir(parents=True)
    (brain / "wiki" / "lessons" / "small-diffs.md").write_text(
        "---\ntitle: Small diffs\nsummary: Big diffs hide defects.\ncreated: 2026-10-13\nstatus: promoted\n"
        "promoted-to: skills/jflow/SKILL.md\n---\n# Small diffs\n\nKeep diffs small.\n")
    monkeypatch.setenv("HQ_BRAIN", str(brain))  # B must not read it
    b = factory(a.parent, "two", "org/two")
    (b / "roster.yml").unlink()
    (b / ".jflow").mkdir()
    (b / ".jflow" / "config.json").write_text(json.dumps(
        {"schema_version": 1, "seats": {"build": {"model": "m-b", "vendor": "anthropic", "effort": "medium"}}}))
    shutil.copytree(brain, a.parent / "hq-brain")  # ../hq-brain beside B: B must not read it either
    web.two = b
    return web


def files(root: Path) -> dict:
    return {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file() and ".git" not in p.parts}


def test_every_view_reads_and_writes_nothing(two, tmp_path):
    c = console(two, two.two)
    assert [f["id"] for f in c.factories] == ["inst", "two"]
    before = files(tmp_path)
    for f in ("inst", "two"):
        for name in hq_web.views.VIEWS:
            if name != "queue":
                assert c.view(f, name, False, False)["factory"]["id"] == f
    assert files(tmp_path) == before
    assert not (two.two / ".hq").exists()
    with pytest.raises(hq_web.NotFound):
        c.view("inst", "nope", False, False)


def test_setup_and_settings_read_roster_lanes_repos_and_workflows(two):
    c = console(two, two.two)
    a, b = (c.view(f, "setup", False, False) for f in ("inst", "two"))
    roster = yaml.safe_load((REPO / "roster.yml").read_text())
    assert a["agents"]["source"] == "roster.yml"
    assert a["agents"]["seats"]["check"][0]["model"] == roster["seats"]["check"]["model"]
    assert a["agents"]["seats"]["build"][1]["harness"] == roster["seats"]["build"]["fallback"]["harness"]
    assert set(a["agents"]["roles"]) == {p.stem for p in (REPO / "agents").glob("*.yml")}
    assert a["agents"]["secrets"] == roster["secrets"] and a["agents"]["tools"] == roster["tools"]
    assert a["lanes"] == {"source": "hq.yml", "lanes": {"jflow": {"description": "code", "steps": ["spec", "done"]}},
                          "default_lane": "jflow"}
    assert b["agents"] == {"source": ".jflow/config.json",
                           "seats": {"build": [{"model": "m-b", "vendor": "anthropic", "effort": "medium"}]}}
    assert b["lanes"]["source"].startswith("engine defaults")
    s = c.view("inst", "settings", False, False)
    assert s["repos"] == [{"repo": "org/demo", "checkout": str(two.checkout.resolve()), "error": None}]
    assert "env_paths" not in s["switches"] and "repos" not in s["switches"]  # #285 row 8
    [flow] = s["workflows"]
    assert (flow["file"], flow["name"], flow["triggers"]) == ("ci.yml", "CI", ["push", "pull_request"])
    assert TOKEN not in json.dumps(s) and "[redacted]" in flow["yaml"]


def test_quality_matches_the_cli_and_b_is_empty(two, capsys):
    c = console(two, two.two)
    q = c.view("inst", "quality", False, False)
    assert hq.main(["--root", str(two.root), "scores", "scorecard"]) == 0
    page = (two.root / "docs" / "scorecard.md").read_text()
    for t in q["scorecard"]["tables"]:
        assert "\n".join(hq.md_table(t["headers"], t["rows"])) in page
    titles = [t["title"] for t in q["scorecard"]["tables"]]
    assert titles[:4] == ["Seats", "Repos", "Retrieval", "Runs"]
    # #218: the one finished run looked nothing up, so on stays with no runs and nulls the page shows as dashes
    retrieval = q["scorecard"]["tables"][2]["rows"]
    assert retrieval == [["on", 0, None, None, None], ["off", 1, 2.0, retrieval[1][3], retrieval[1][4]]]
    assert q["scorecard"]["median_sessions"] == "3"
    bench = q["benchmarks"]
    assert bench["gate"] == "pass" and hq.check_benchmarks(two.root) == []
    by_arm = {(x["result"], x["arm"]): x for x in bench["arms"]}
    assert by_arm[("2026-11-08", "sol-high")]["verdict"] == "pass"
    assert all(x["verdict"] == ("fail" if x["reason"] else "pass") for x in bench["arms"])
    card = q["scorecard"]
    assert [(r["repo"], r["slug"], r["corrections"]) for r in card["runs"]] == [("org/demo", "s", 2)]
    assert card["health"]["all"]["corrections_per_change"] == 2 and card["health"]["all"]["sessions"] == 3
    assert card["health"]["recent"]["runs"] == 0  # a run with no start date counts in all time only
    empty = c.view("two", "quality", False, False)
    assert "missing" in empty["scorecard"] and "missing" in empty["benchmarks"]
    assert not (two.two / ".hq").exists()
    overview = c.view("inst", "overview", False, False)
    assert (overview["purpose"], overview["benchmarks"], overview["median_sessions"], overview["corrections_per_change"]) \
        == ("A factory that ships the demo app.", "pass", "3", 2)


def test_quality_health_compares_the_last_30_days_with_the_30_before():
    def run(day, **kw):
        return {"start_at": f"{day}T09:00:00+00:00", "status": "done", "sweep": "swept", "escaped": 0,
                "sessions": 4, "fix_rounds": 1, "hours_spec_to_end": 2.0, "corrections": 2} | kw

    rows = [run("2026-12-01", corrections=1, sessions=3), run("2026-11-02", corrections=0, sweep="open"),
            run("2026-11-20", status="failed", corrections=None, sweep="due"),
            run("2026-11-01", corrections=3, escaped=1), run("2026-10-01", corrections=9),
            run("2026-12-02", status="failed", corrections=None, sessions=99), run("not a date")]
    h = hq_web.views.health(rows, hq.dt.date(2026, 12, 1))
    assert (h["days"], h["until"]) == (30, "2026-12-01")
    # 2026-11-01 is exactly 30 days back, so it belongs to the earlier window; 2026-12-02 is after the index's date.
    assert h["recent"] == {"runs": 3, "done": 2, "corrections_per_change": 0.5, "sessions": 3.5, "fix_rounds": 1,
                           "hours": 2.0, "escaped": 0, "unswept": 2, "active_minutes": None, "cost": None}
    assert h["earlier"] == {"runs": 1, "done": 1, "corrections_per_change": 3, "sessions": 4, "fix_rounds": 1,
                            "hours": 2.0, "escaped": 1, "unswept": 0, "active_minutes": None, "cost": None}
    assert h["all"]["runs"] == 7 and h["all"]["done"] == 5 and h["all"]["corrections_per_change"] == 3


def test_quality_api_prices_runs_at_read_time(two):
    """/api/factories/<id>/quality: active minutes and cost in tables, health and runs, unknown where usage is missing,
    repriced from prices.yml without a re-index (#216)."""
    tokens = dict(input=1_000_000, cached_input=0, cache_write_input=0, output=100_000)  # $6 on m
    step = dict.fromkeys(hq.STEP_USAGE_COLUMNS[1:]) | dict(model="m", **tokens, active_seconds=90)
    run = dict.fromkeys(hq.RUN_COLUMNS) | {"grp": "org/demo", "repo": "org/demo", "status": "done", "retrieval": "off",
                                          "healthy": 1, "builder_model": "m", "checker_model": "m"}
    write_index(two.root, [run | {"slug": "full", "steps": [step | {"step": "spec", "active_seconds": None},
                                                                  step | {"step": "build"}, step | {"step": "check"}]},
                               run | {"slug": "none", "steps": [step | {"step": "build"}, step | {"step": "check", "input": None, "active_seconds": None}]}],
                    [{"key": "org/demo", "short": "demo", "name": "org/demo"}])
    (two.root / "prices.yml").write_text(yaml.safe_dump({"schema_version": 1, "currency": "USD", "as_of": "2026-12-05",
                                                         "unit": "per_million_tokens", "models": {"m": {
                                                             "input": 4, "cached_input": 0.4, "output": 20}}}))
    two.start()
    code, q = two.call("GET", "/api/factories/inst/quality")
    card = q["scorecard"]
    assert code == 200
    assert [(r["slug"], r["active_minutes"], r["cost"]) for r in card["runs"]] == [("full", 3, 12), ("none", None, None)]
    assert (card["health"]["all"]["active_minutes"], card["health"]["all"]["cost"]) == (3, 12)
    tables = {t["title"]: t for t in card["tables"]}
    assert [r[-2:] for r in tables["Runs"]["rows"]] == [[3, 12], ["unknown", "unknown"]]
    seats = {r[0]: r[-2:] for r in tables["Seats"]["rows"]}
    assert seats == {"builder": [3, 12], "checker": [1.5, 6]}
    (two.root / "prices.yml").write_text((two.root / "prices.yml").read_text().replace("input: 4", "input: 8"))
    assert two.call("GET", "/api/factories/inst/quality")[1]["scorecard"]["runs"][0]["cost"] == 20


def test_improvement_keeps_each_factory_to_its_own_brain(two):
    c = console(two, two.two)
    a, b = (c.view(f, "improvement", False, False) for f in ("inst", "two"))
    assert [p["title"] for p in a["lessons"]["lessons"]] == ["Small diffs"]
    page = a["lessons"]["lessons"][0]
    assert (page["summary"], page["created"], page["status"], page["promoted_to"]) == (
        "Big diffs hide defects.", "2026-10-13", "promoted", "skills/jflow/SKILL.md")
    assert page["text"] == "Keep diffs small."  # the title heading is dropped: the view shows it above the text
    assert [r["reason"] for r in a["decisions"]["records"]] == ["leaked [redacted]", "old"]
    assert b["lessons"]["brain"] is None and b["lessons"]["lessons"] == []
    assert "Small diffs" not in json.dumps(b) and TOKEN not in json.dumps([a, b])


def gh_world(monkeypatch, fail="org/two", calls=None):
    issues = {"org/demo": [
        {"number": 1, "title": "Mine", "labels": [{"name": "needs-human"}], "assignees": [{"login": "solo"}],
         "user": {"login": "x"}, "html_url": "u1", "comments": 0},
        {"number": 2, "title": "Theirs", "labels": [{"name": "needs-human"}], "assignees": [{"login": "other"}],
         "user": {"login": "x"}, "html_url": "u2", "comments": 0},
        {"number": 3, "title": "Later", "labels": [], "assignees": [],
         "user": {"login": "x"}, "html_url": "u3", "comments": 0}]}
    pulls = {"org/demo": [{"number": 5, "title": "Ready PR", "draft": False, "body": "", "labels": [],
                           "head": {"ref": "t"}, "user": {"login": "solo"}, "assignees": [],
                           "requested_reviewers": [], "requested_teams": [], "html_url": "u5"}]}

    def gh_paged(path, *fields):
        if calls is not None:
            calls.append(path)
        parts = path.split("/")
        nwo = "/".join(parts[1:3])
        if nwo == fail:
            raise hq.HqError(f"gh api repos/{nwo} failed: HTTP 502 {TOKEN}")
        if path.endswith("/comments"):
            return []
        return (issues if parts[3] == "issues" else pulls).get(nwo, [])

    monkeypatch.setattr(hq, "gh_paged", gh_paged)
    monkeypatch.setattr(hq, "gh", lambda *args, parse_json=False: {"login": "solo"})


def test_inbox_joins_waiting_runs_and_queues_and_survives_a_failed_repo(two, monkeypatch):
    gh_world(monkeypatch)
    c = console(two, two.two)
    c.thread(c.factories[1], "org/two", 9, [{"step": "conductor", "event": "stop", "exit": 2, "reason": "approve?"}])
    mine = c.inbox(False, False)
    assert [r["id"] for r in mine["runs"]] == ["org/two#9"] and mine["runs"][0]["factory"] == "two"
    assert mine["person"] == "solo"
    assert [(i["factory"], i["kind"], i["number"]) for i in mine["items"]] == [("inst", "issue", 1), ("inst", "pr", 5)]
    assert len(mine["errors"]) == 1 and mine["errors"][0].startswith("two: org/two:") and TOKEN not in mine["errors"][0]
    everyone = c.inbox(True, False)
    assert [i["number"] for i in everyone["items"]] == [1, 2, 5] and everyone["person"] is None


def test_queue_is_the_ranked_feed_with_per_repo_errors(two, monkeypatch):
    calls = []
    gh_world(monkeypatch, fail="org/none", calls=calls)
    c = console(two, two.two)
    q = c.view("inst", "queue", False, False)
    assert q["columns"][0] == "Escalated" and q["errors"] == []
    assert [(i["column"], i["number"]) for i in q["items"]] == [("Escalated", 1), ("Escalated", 2), ("Review", 5)]
    before = len(calls)
    with_backlog = c.view("inst", "queue", True, False)
    assert [(i["column"], i["number"]) for i in with_backlog["items"]] == [
        ("Escalated", 1), ("Escalated", 2), ("Review", 5), ("Backlog", 3)]
    assert len(calls) == before  # toggling Feed/Backlog reuses the cached full feed
    gh_world(monkeypatch, fail="org/demo")
    assert c.view("inst", "queue", False, False) == q  # cached for FEED_TTL seconds
    broken = c.view("inst", "queue", True, True)
    assert broken["items"] == [] and broken["errors"][0].startswith("org/demo:") and TOKEN not in broken["errors"][0]


def _http_console(c: hq_web.Console):
    """Serve `c` over HTTP on a free localhost port in-process so tests can hit the real routes with monkeypatched hq."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), hq_web.Handler)
    server.daemon_threads = True
    server.console = c
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def get(path: str) -> dict:
        with urllib.request.urlopen(base + path, timeout=5) as r:
            return json.loads(r.read())

    return server, get


def test_inbox_shares_open_items_cache_with_queue(two, monkeypatch):
    calls = []
    gh_world(monkeypatch, fail="org/none", calls=calls)
    c = console(two, two.two)
    c.inbox(True, False)
    after_inbox = len(calls)
    assert after_inbox > 0
    q = c.view("inst", "queue", False, False)
    assert [(i["column"], i["number"]) for i in q["items"]] == [("Escalated", 1), ("Escalated", 2), ("Review", 5)]
    # Queue reused open_items cached by inbox (and skipped 0-comment issues), making zero extra GitHub calls.
    assert len(calls) == after_inbox


def test_expired_cache_waits_for_fresh_github_read(two, monkeypatch):
    gh_world(monkeypatch, fail="org/none")
    c = console(two, two.two)
    server, get = _http_console(c)
    try:
        for path in ("/api/factories/inst/queue", "/api/inbox?everyone=1", "/api/issues"):
            assert 1 in [i["number"] for i in get(path)["items"]]

        orig_open = hq.open_items

        def updated_open(repo):
            if repo == "org/demo":
                return ([{"number": 9, "title": "Fresh", "labels": [{"name": "needs-human"}], "assignees": [],
                          "user": {"login": "x"}, "html_url": "u9", "comments": 0}], [])
            return orig_open(repo)

        monkeypatch.setattr(hq, "open_items", updated_open)
        with c.cache_lock:
            for key in [k for k in c.cache if k[0] in ("feed", "queue", "issues")]:
                c.cache[key] = (0.0, c.cache[key][1])

        for path in ("/api/factories/inst/queue", "/api/inbox?everyone=1", "/api/issues"):
            nums = [i["number"] for i in get(path)["items"]]
            assert 9 in nums and 1 not in nums, path
    finally:
        server.shutdown()
        server.server_close()


def test_queue_and_inbox_report_read_at_timestamps(two, monkeypatch):
    gh_world(monkeypatch, fail="org/none")
    c = console(two, two.two)
    server, get = _http_console(c)
    try:
        q1 = get("/api/factories/inst/queue")["read_at"]
        i1 = get("/api/inbox?everyone=1")["read_at"]
        assert datetime.fromisoformat(q1) and datetime.fromisoformat(i1)
        # Warm hits within FEED_TTL keep the exact read timestamp.
        assert get("/api/factories/inst/queue")["read_at"] == q1
        assert get("/api/inbox?everyone=1")["read_at"] == i1
        # refresh=1 forces a fresh read with a newer timestamp.
        q2 = get("/api/factories/inst/queue?refresh=1")["read_at"]
        i2 = get("/api/inbox?everyone=1&refresh=1")["read_at"]
        assert datetime.fromisoformat(q2) > datetime.fromisoformat(q1)
        assert datetime.fromisoformat(i2) > datetime.fromisoformat(i1)
        # Multi-factory /api/inbox reports the oldest cached factory read.
        now = time.time()
        older, newer = now - 40.0, now - 10.0
        with c.cache_lock:
            c.cache[("queue", "inst")] = (older, c.cache[("queue", "inst")][1])
            c.cache[("queue", "two")] = (newer, c.cache[("queue", "two")][1])
        assert get("/api/inbox?everyone=1")["read_at"] == hq_web.iso_utc(older)
    finally:
        server.shutdown()
        server.server_close()


def test_concurrent_expired_cache_reads_share_one_github_fetch(two, monkeypatch):
    gh_world(monkeypatch, fail="org/none")
    c = console(two, two.two)
    c.view("inst", "queue", False, False)
    calls: list[str] = []
    calls_lock = threading.Lock()

    def slow_open(repo):
        with calls_lock:
            calls.append(repo)
        time.sleep(0.15)
        return ([{"number": 12, "title": "Coalesced", "labels": [{"name": "needs-human"}], "assignees": [],
                  "user": {"login": "x"}, "html_url": "u12", "comments": 0}], [])

    monkeypatch.setattr(hq, "open_items", slow_open)
    with c.cache_lock:
        c.cache.update({k: (0.0, v[1]) for k, v in c.cache.items() if k[0] == "feed"})

    barrier = threading.Barrier(3)
    results: list[list[int]] = []
    res_lock = threading.Lock()

    def worker():
        barrier.wait()
        q = c.view("inst", "queue", False, False)
        with res_lock:
            results.append([i["number"] for i in q["items"]])

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)

    assert results == [[12], [12], [12]]
    assert calls == ["org/demo"]


def test_expired_queue_and_inbox_share_open_items_sequentially_and_concurrently(two, monkeypatch):
    gh_world(monkeypatch, fail="org/none")
    c = console(two, two.two)
    c.view("inst", "queue", False, False)
    c.inbox(True, False)
    # Natural expiry of all cache entries: refreshing Inbox first warms shared open_items for Queue.
    with c.cache_lock:
        for k, (ts, v) in list(c.cache.items()):
            c.cache[k] = (ts - 61, v)
    c.inbox(True, False)
    calls: list[str] = []
    orig_open = hq.open_items

    def counted_open(repo):
        calls.append(repo)
        return orig_open(repo)

    monkeypatch.setattr(hq, "open_items", counted_open)
    c.view("inst", "queue", False, False)
    assert calls == []

    # Concurrent Queue and Inbox after natural expiry coalesce on shared open_items.
    with c.cache_lock:
        for k, (ts, v) in list(c.cache.items()):
            c.cache[k] = (ts - 61, v)
    calls_lock = threading.Lock()
    concurrent_calls: list[str] = []

    def slow_open(repo):
        with calls_lock:
            concurrent_calls.append(repo)
        time.sleep(0.15)
        return orig_open(repo)

    monkeypatch.setattr(hq, "open_items", slow_open)
    barrier = threading.Barrier(2)

    def run_queue():
        barrier.wait()
        c.view("inst", "queue", False, False)

    def run_inbox():
        barrier.wait()
        c.inbox(True, False)

    t1, t2 = threading.Thread(target=run_queue), threading.Thread(target=run_inbox)
    t1.start()
    t2.start()
    t1.join(10)
    t2.join(10)
    assert concurrent_calls.count("org/demo") == 1


def test_settings_lists_sources_skipped_entries_and_flags(two, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    hq.org.init_org(hq, tmp_path / "hq-org", "acme", ["org/two", "org/gone", "org/empty"])
    (tmp_path / "empty").mkdir()
    (tmp_path / "config" / "hq").mkdir(parents=True)
    (tmp_path / "config" / "hq" / "factories.yml").write_text(yaml.safe_dump({"hq": str(tmp_path / "hq-org"), "paths": {
        "org/two": str(two.two), "org/empty": str(tmp_path / "empty")}}))
    c = console(two)
    s = c.settings()
    assert [(f["id"], f["source"]) for f in s["factories"]] == [("inst", "--root"), ("two", "org.yml")]
    assert [x["entry"] for x in s["skipped"]] == ["org/gone", "org/empty"]
    assert "no local checkout" in s["skipped"][0]["warning"] and "no hq.yml" in s["skipped"][1]["warning"]
    assert s["overrides"]["--conductor"].endswith("stub.py") and s["overrides"]["--jflow"] is None


def test_two_factories_starting_one_issue_launch_once(web, monkeypatch):  # noqa: F811 - the fixture, by name
    monkeypatch.setenv("STUB_PAUSE", "1")
    both = factory(web.root.parent, "both", "org/demo")
    c = console(web, both)
    made, real = [], hq.jflow_worktree

    def slow(*args, **kw):
        made.append(args)
        time.sleep(0.5)  # setup is slow, so the second request comes while the first holds the thread
        return real(*args, **kw)
    monkeypatch.setattr(hq, "jflow_worktree", slow)
    results, gate = {}, threading.Barrier(2)

    def start(fid):
        gate.wait()
        try:
            results[fid] = c.run("org/demo#7", fid=fid).factory["id"]
        except hq_web.Busy as e:
            results[fid] = e
    workers = [threading.Thread(target=start, args=(f,)) for f in ("inst", "both")]
    for w in workers:
        w.start()
    for w in workers:
        w.join(10)
    won = [f for f, r in results.items() if isinstance(r, str)]
    assert len(won) == 1 and results[won[0]] == won[0] and len(made) == 1
    [lost] = [r for r in results.values() if isinstance(r, Exception)]
    assert "runs in the" in str(lost) or "already running" in str(lost)
    t = c.threads["org/demo#7"]
    deadline = time.time() + 15
    while t.proc is not None and time.time() < deadline:
        time.sleep(0.1)
    assert [e["type"] for e in t.events].count("RUN_STARTED") == 1 and t.factory["id"] == won[0]


def test_new_endpoints_answer_locally_only(two):
    two.start("--factory", str(two.two))
    paths = ["/api/inbox", "/api/settings", *[f"/api/factories/{f}/{v}" for f in ("inst", "two")
                                              for v in hq_web.views.VIEWS if v != "queue"]]
    for path in paths:
        assert two.call("GET", path)[0] == 200, path
        assert two.call("GET", path, headers={"Host": "evil.example"})[0] == 403, path
        assert two.call("GET", path, headers={"Origin": "http://evil.example"})[0] == 403, path
    assert two.call("GET", "/api/factories/nope/overview")[0] == 404
    state = two.call("GET", "/api/state")[1]
    assert [(f["id"], f["source"]) for f in state["factories"]] == [("inst", "--root"), ("two", "--factory")]


# ---- Settings' knowledge base: where the factory's brain resolves (#209), and its HQ (#283)

def brain_at(path: Path) -> Path:
    (path / "raw").mkdir(parents=True)
    return path


@pytest.fixture
def brains(tmp_path, monkeypatch):
    """A work folder holding ../hq-brain and $HQ_BRAIN, which no factory reads (#285), and another factory's brain."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    work = tmp_path / "work"
    brain_at(work / "hq-brain")
    monkeypatch.setenv("HQ_BRAIN", str(brain_at(tmp_path / "env-brain")))
    brain_at(tmp_path / "host-brain")
    return tmp_path


def at(work: Path, name: str, **cfg) -> Path:
    root = work / name
    root.mkdir(parents=True, exist_ok=True)
    (root / "hq.yml").write_text(yaml.safe_dump({"schema_version": 1, "name": name, **cfg}))
    return root


@pytest.mark.parametrize("cfg, env, want", [
    ({"brain": "../own-brain"}, True, ("work/own-brain", "hq.yml")),
    ({}, True, (None, None)),
], ids=["hq.yml", "unset"])
def test_settings_shows_where_the_factorys_own_brain_resolves(brains, monkeypatch, cfg, env, want):
    brain_at(brains / "work" / "own-brain")
    if not env:
        monkeypatch.delenv("HQ_BRAIN")
    own = hq_web.views.own_brain(hq, at(brains / "work", "f", **cfg))
    assert (own["path"], own["source"]) == ((str(brains / want[0]), want[1]) if want[0] else want)
    if not want[0]:  # names neither retired place's path
        assert "env-brain" not in json.dumps(own) and "hq-brain" not in json.dumps(own) and own["missing"]


def hq_org(tmp_path: Path, factories: list[str], **org) -> Path:
    """An HQ checkout with origin acme/hq, BRAND.md as a doc, and `org` over the strict defaults, set as the host's HQ."""
    path = tmp_path / "hq-org"
    hq.org.init_org(hq, path, "acme", factories)
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", "https://github.com/acme/hq.git"], check=True)
    (path / "BRAND.md").write_text("# Brand\n")
    data = {**yaml.safe_load((path / "org.yml").read_text()), "docs": ["BRAND.md"], "vault": ["STRIPE_KEY"], **org}
    (path / "org.yml").write_text(yaml.safe_dump(data, sort_keys=False))
    hq.factories_file().parent.mkdir(parents=True, exist_ok=True)
    hq.factories_file().write_text(yaml.safe_dump({"hq": str(path), "paths": {f: str(tmp_path / f.split("/")[1])
                                                                                for f in factories}}))
    return path


def test_factory_settings_show_the_hq_read_only_and_each_broken_rule(brains):  # #283 row 6
    work = brains / "work"
    alone = at(work, "alone")
    assert hq_web.views.factory_hq(hq, alone) == {"declared": None, "hq": None, "violations": [], "warning": None}
    linked = at(work, "linked", hq="acme/hq")
    got = hq_web.views.factory_hq(hq, linked)
    assert got["declared"] == "acme/hq" and got["hq"] is None and "no HQ checkout" in got["warning"]
    path = hq_org(brains, ["org/f"], owners=["alice"])
    f = at(brains, "f", hq="acme/hq", jev=True, owners=["bob"], gate_label="g", gate_column="c")
    got = hq_web.views.factory_hq(hq, f)
    assert got["hq"]["path"] == str(path) and got["hq"]["repo"] == "acme/hq" and got["hq"]["name"] == "acme"
    assert got["hq"]["policy"] == {"jev": False, "hosted_agents": False, "different_vendors": True,
                                   "zero_human_merge": False}
    assert got["hq"]["docs"] == {"BRAND.md": str(path / "BRAND.md")} and got["hq"]["vault"] == ["STRIPE_KEY"]
    assert any("jev: true" in v for v in got["violations"]) and any("bob" in v for v in got["violations"])
    settings = hq_web.views.settings(hq, f, wake_live={}, workflows_live={})
    assert settings["hq"] == got and "upstream_brains" not in settings and "upstream" not in settings["knowledge"]


def test_hq_web_flag_reaches_factory_settings_and_saves(brains, monkeypatch):  # check-1 defect 1
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(key, "t")
    path = hq_org(brains, ["org/f"])
    hq.factories_file().write_text("chat_permissions: ask\n")  # the HQ comes from hq web --hq alone
    f = at(brains, "f", hq="acme/hq", gate_label="g", gate_column="c", lanes=hq.DEFAULT_LANES, default_lane="jflow")
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", "https://github.com/org/f.git"],
                 ["add", "."], ["commit", "-qm", "f"]):
        subprocess.run(["git", "-C", str(f), *args], check=True, capture_output=True)
    assert hq_web.views.factory_hq(hq, f)["hq"] is None
    got = hq_web.views.settings(hq, f, wake_live={}, workflows_live={}, hq=str(path))["hq"]
    assert got["hq"]["path"] == str(path) and got["violations"] == [] and got["warning"] is None
    with pytest.raises(hq_web.config.Invalid, match="jev: true, but HQ acme/hq sets jev: false"):
        hq_web.config.save(hq, f, {"hq.yml": {"jev": True}}, "commit", str(path))
    assert "jev" not in yaml.safe_load((f / "hq.yml").read_text())


def test_global_settings_reads_the_hq_fresh(two, tmp_path, monkeypatch):  # #283 row 6
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    c = console(two)
    s = c.settings()
    assert "brains" not in s and s["hq"]["path"] is None and s["hq"]["warning"] is None
    path = hq_org(tmp_path, ["org/two", "org/nowhere"])
    s = c.settings()["hq"]
    assert (s["path"], s["source"], s["repo"], s["name"]) == (str(path), f"{hq.factories_file()} hq", "acme/hq", "acme")
    assert s["factories"] == [{"repo": "org/two", "checkout": None}, {"repo": "org/nowhere", "checkout": None}]
    assert s["docs"] == {"BRAND.md": str(path / "BRAND.md")} and s["vault"] == ["STRIPE_KEY"]
    (path / "org.yml").write_text("schema_version: 1\nbrain: x\n")
    s = c.settings()["hq"]
    assert s["path"] == str(path) and "an HQ has no brain" in s["warning"]
    bad = yaml.safe_load((path / "org.yml").read_text())
    bad.pop("brain", None)
    bad.update(name="acme", factories=["org/two"], jev=False, hosted_agents=False,
               different_vendors=True, zero_human_merge=False, vault=["bad-name", TOKEN])
    (path / "org.yml").write_text(yaml.safe_dump(bad, sort_keys=False))
    for got in (c.settings()["hq"], hq_web.views.factory_hq(hq, two.two)):
        assert got["warning"] and "UPPER_SNAKE" in got["warning"] and "[redacted]" in got["warning"]
        assert "bad-name" not in json.dumps(got) and TOKEN not in json.dumps(got)


def test_settings_shows_each_persons_preference_page_by_brain_layer(brains):
    work = brains / "work"
    for brain, handle in ((work / "own", "ann"), (brains / "host-brain", "bo")):
        (brain_at(brain) if not (brain / "raw").is_dir() else brain).joinpath("wiki", "people").mkdir(
            parents=True, exist_ok=True)
        (brain / "wiki" / "people" / f"{handle}.md").write_text("# Preferences\n")
    root = at(work, "f", brain="../own",
              people={"Ann-1": "ann", "bo": "bo", "cy": "cy", "dee": "../ann"})
    # dee's handle fails `hq check all`, so Settings could not load; people() alone still looks nowhere for it
    got = {p["login"]: (p["handle"], [(x["layer"], x["path"]) for x in p["pages"]])
           for p in hq_web.views.people(hq, hq.load_instance(root), hq_web.views.knowledge(hq, root))}
    assert got == {
        "Ann-1": ("ann", [("factory", str(work / "own" / "wiki" / "people" / "ann.md"))]),
        "bo": ("bo", []),  # another factory's brain holds bo.md, and no factory reads it (#283)
        "cy": ("cy", []), "dee": ("../ann", [])}


def test_improvement_reads_local_brain_submodule_ignores_decoys_and_shows_missing_message(tmp_path, monkeypatch):  # #299 row 3
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(key, value)
    work = tmp_path / "work"
    decoy = work / "hq-brain"
    (decoy / "raw").mkdir(parents=True)
    (decoy / "wiki" / "lessons").mkdir(parents=True)
    (decoy / "wiki" / "lessons" / "2026-12-09-decoy.md").write_text(
        "---\ntitle: Decoy lesson\nsummary: Wrong brain.\ncreated: 2026-12-09\n---\n# Decoy lesson\n\nIgnore me.\n")
    monkeypatch.setenv("HQ_BRAIN", str(decoy))

    src = tmp_path / "brain-src"
    (src / "raw").mkdir(parents=True)
    (src / "raw" / ".gitkeep").write_text("")
    (src / "wiki" / "lessons").mkdir(parents=True)
    (src / "wiki" / "lessons" / "2026-12-10-submodule-lesson.md").write_text(
        "---\ntitle: Submodule lesson\nsummary: Configured brain only.\ncreated: 2026-12-10\n"
        "status: promoted\npromoted-to: skills/jflow/SKILL.md\n---\n# Submodule lesson\n\n"
        "Read only the configured submodule brain.\n")
    bare = tmp_path / "brain.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-qm", "brain"],
                 ["push", "-q", str(bare), "main"]):
        subprocess.run(["git", "-C", str(src), *args], check=True)

    fac = at(work, "fac", brain="brain", gate_label="g", gate_column="c")
    for args in (["init", "-q", "-b", "main"],
                 ["-c", "protocol.file.allow=always", "submodule", "add", "-q", str(bare), "brain"],
                 ["add", "."], ["commit", "-qm", "fac"]):
        subprocess.run(["git", "-C", str(fac), *args], check=True)
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(fac), "worktree", "add", "-q", str(wt)], check=True)
    assert not any((wt / "brain").iterdir())  # worktree resolves the main checkout's submodule

    empty_gh = {"items": [], "errors": []}
    for target in (fac, wt):
        imp = hq_web.views.improvement(hq, target, proposals_data=empty_gh,
                                       dreaming_data={"repo": None, **empty_gh})
        got = imp["lessons"]
        assert got["brain"] == str((fac / "brain").resolve())
        assert got["lessons"] == [{
            "name": "2026-12-10-submodule-lesson",
            "title": "Submodule lesson",
            "text": "Read only the configured submodule brain.",
            "summary": "Configured brain only.",
            "created": "2026-12-10",
            "status": "promoted",
            "promoted_to": "skills/jflow/SKILL.md",
        }]
        assert "decoy" not in json.dumps(imp).lower()

    cfg = yaml.safe_load((fac / "hq.yml").read_text())
    cfg.pop("brain")
    (fac / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False))
    missing = hq_web.views.lessons(hq, fac)
    assert missing == {"brain": None, "lessons": [],
                       "missing": "No brain for this factory: set `brain` in its hq.yml."}
