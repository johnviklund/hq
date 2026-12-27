"""A served factory whose hq.yml breaks is blocked everywhere hq web shows or touches its runs (#368), while the other
factories go on, in a repo they share too."""
import os
import subprocess
import sys

import hq
import pytest
import test_strict_reads
import test_web
import test_web_t3
import test_web_unified
from test_conduct import HQ, target_repo
from test_hosts import org_at, studio
from test_org import git, host
from test_strict_reads import edit, locked, run_bytes, start_web
from test_vault import hq_cmd
from test_web import finished, wait_until

from hq_web.t3 import chat_id

web = test_web.web
bridge, _bridge_template = test_web_t3.bridge, test_web_t3._bridge_template
pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
BREAKS = {
    "malformed": lambda f: f.write_text("repos: ["),
    "a bad owner": lambda f: edit(f, owners=["not a valid login!"]),
    "locked": lambda f: f.chmod(0),
}


@pytest.fixture
def pair(web, tmp_path, monkeypatch):
    """inst and inst2, both connecting org/common. inst2 has two runs there: #7 waits and #8 is live."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("GITHUB_REPOSITORY")
    issues = {"org/common": [test_web_unified._gh_issue(n, f"Issue {n}", labels=["ready-for-agent"],
                                                             repo="org/common") for n in (7, 8, 9)]}
    test_web_unified._install_gh_stub(tmp_path, monkeypatch, {"login": "tester", "issues": issues, "pulls": {}})
    edit(web.root / "hq.yml", repos=["org/demo", "org/common"])
    two = studio(tmp_path, "inst2", "org/inst2", "inst2", repos=["org/common"], jev=True, hosted_agents=True)
    target_repo(tmp_path / "work" / "common", "org/common")
    a = org_at(tmp_path, "hq-a", ["org/inst", "org/inst2"], "org/hq", jev=True, hosted_agents=True)
    host(tmp_path, hq=str(a), paths={"org/inst": str(web.root)})
    stub = ["--conductor", str(tmp_path / "stub.py")]
    assert hq_cmd("conduct", "org/common#7", *stub, cwd=two).returncode == 2
    web.signals.write_text("")
    live = subprocess.Popen([sys.executable, str(HQ), "conduct", "org/common#8", *stub], cwd=two, start_new_session=True,
                            env={**os.environ, "STUB_SLOW": "1"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_until(lambda: "PID" in web.signals.read_text())
    web.ws, web.studio, web.live = tmp_path, two, live
    yield web
    live.terminate()
    live.wait(10)


def shown(web):
    return {t["id"] for t in web.call("GET", "/api/state")[1]["threads"]}


def blocks_inst2(web):
    """No read shows inst2's runs, no action reaches them, and nothing changes on disk."""
    before = run_bytes(web)
    assert web.call("GET", "/api/factories/inst2/overview")[0] == 404
    assert web.call("GET", "/api/factories/inst/overview")[0] == 200
    for named in ("", "?factory=inst"):
        for n in (7, 8):
            for path in (f"/api/threads/org/common/{n}", f"/api/threads/org/common/{n}/events"):
                code, got = web.call("GET", path + named)
                assert code == 404 and "inst2" in got["error"] and "until its hq.yml is fixed" in got["error"], got
            for path, body in ((f"/api/threads/org/common/{n}/answer", {"answer": "yes"}),
                               (f"/api/threads/org/common/{n}/cancel", {}), ("/api/threads", {"target": f"org/common#{n}"}),
                               ("/api/chats", {"issue": f"org/common#{n}"})):
                code, got = web.call("POST", path + named, body)
                assert code == 400 and "inst2" in got["error"], (path, got)
    assert not shown(web) & {"org/common#7", "org/common#8"}
    for path in ("/api/activity", "/api/activity?q=common", "/api/inbox?everyone=1"):
        got = web.call("GET", path)[1]
        rows = [*got.get("items", []), *got.get("runs", [])]
        assert not [r for r in rows if r.get("id") in ("org/common#7", "org/common#8") and
                    (r.get("factory") or r.get("run") or r.get("worktree"))], (path, rows)
    queue = web.call("GET", "/api/factories/inst/queue?refresh=1")[1]
    assert not queue["errors"] and {i["number"]: (i["run"], i.get("worktree")) for i in queue["items"]
                                    if i["number"] in (7, 8)} == {7: (None, None), 8: (None, None)}
    assert run_bytes(web) == before and web.live.poll() is None


@pytest.mark.parametrize("how", BREAKS)
def test_a_blocked_factorys_runs_are_blocked_in_a_shared_repo(pair, how):  # finding D1
    web, file = pair, pair.studio / "hq.yml"
    good = file.read_text()
    web.start()
    assert {"org/common#7", "org/common#8"} <= shown(web)
    BREAKS[how](file)
    wait_until(lambda: not shown(web) & {"org/common#7", "org/common#8"})  # an ordinary read is enough to see it
    blocks_inst2(web)

    # inst's own run in the same repo works, start to answer.
    code, got = web.call("POST", "/api/threads", {"target": "org/common#9", "factory": "inst"})
    assert code == 202 and got["factory"] == "inst", got
    web.events("org/common#9", finished(1))
    assert web.call("POST", "/api/threads/org/common/9/answer", {"answer": "yes"})[0] == 202
    web.events("org/common#9", finished(2))

    # Broken before the start, inst2 is skipped, and its runs are no more open for that.
    web.stop()
    web.start()
    blocks_inst2(web)
    web.stop()

    file.chmod(0o644)
    file.write_text(good)
    web.start()
    BREAKS[how](file)
    assert web.call("GET", "/api/factories/inst2/overview")[0] == 404
    file.chmod(0o644)
    file.write_text(good)
    assert web.call("GET", "/api/factories/inst2/overview")[0] == 200
    assert web.state("org/common#7")["status"] == "waiting" and web.state("org/common#8")["active"]
    assert web.call("POST", "/api/threads/org/common/7/answer", {"answer": "yes"})[0] == 202


def test_one_factorys_unreadable_checkout_map_stops_only_its_own_work(pair):
    web = pair
    (web.studio / ".hq").mkdir()
    (web.studio / ".hq" / "repos.yml").write_text("{}\n")
    with locked(web.studio / ".hq"):
        web.start()
        code, got = web.call("POST", "/api/threads", {"target": "org/common#9", "factory": "inst2"})
        assert code == 400 and "repos.yml: cannot read" in got["error"], got
        code, got = web.call("POST", "/api/threads", {"target": "org/common#9", "factory": "inst"})
        assert code == 202, got
        web.events("org/common#9", finished(1))


def test_a_value_yaml_cannot_build_never_drops_a_request(pair):  # finding B4
    web = pair
    web.start()
    (web.studio / "hq.yml").write_text("name: 2026-02-31\n")
    assert web.call("GET", "/api/factories/inst2/settings")[0] == 404
    assert [web.call("GET", p)[0] for p in ("/api/factories/inst/overview", "/api/factories/inst/settings", "/api/state",
                                           "/api/settings")] == [200] * 4


def test_a_legacy_checkout_is_still_served(web):  # finding D3
    """routing.yml and learnings/ make a factory from before hq.yml."""
    (web.root / "hq.yml").unlink()
    (web.root / "learnings").mkdir()
    (web.root / "routing.yml").write_text("agents: {a: {family: x}}\ntask_types: {t: {maker: a}}\n")
    web.start()
    [f] = web.call("GET", "/api/state")[1]["factories"]
    assert web.call("GET", f"/api/factories/{f['id']}/overview")[0] == 200
    (web.root / "hq.yml").write_text("repos: [")  # it has one now, so that one counts
    assert web.call("GET", f"/api/factories/{f['id']}/overview")[0] == 404


def test_a_save_that_cannot_read_hq_yml_opens_no_pull_request(web, tmp_path):  # finding D4
    remote = tmp_path / "remote.git"
    edit(web.root / "hq.yml", lanes=hq.DEFAULT_LANES, default_lane="jflow")
    git(tmp_path, "init", "-q", "--bare", str(remote))
    for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-qm", "inst"), ("remote", "add", "origin", str(remote))):
        git(web.root, *args)
    web.start()
    body = {"mode": "pr", "edits": {"hq.yml": {"gate_label": "ask-a-person"}}}
    (web.root / "hq.yml").chmod(0)
    code, got = web.call("POST", "/api/factories/inst/config", body)
    assert code == 400 and "hq.yml: Permission denied" in got["error"], got
    assert git(remote, "branch", "--list") == "" and "hq-config/" not in git(web.root, "branch", "--list")
    (web.root / "hq.yml").chmod(0o644)
    code, got = web.call("POST", "/api/factories/inst/config", body)  # the control: a readable file pushes a branch
    assert "hq-config/" in git(remote, "branch", "--list"), got


def test_hq_web_refuses_a_factory_flag_that_is_a_loop(web, tmp_path):  # finding F2
    (tmp_path / "self").symlink_to(tmp_path / "self")
    test_strict_reads.stops(start_web(web.root, "--factory", str(tmp_path / "self")), "not a factory")


def test_a_blocked_factorys_archived_t3_chats_are_neither_listed_nor_read(bridge, tmp_path, monkeypatch):  # finding D2
    monkeypatch.delenv("GITHUB_REPOSITORY")
    two = studio(tmp_path, "inst2", "org/inst2", "inst2", repos=["org/two"])
    host(tmp_path, hq=str(org_at(tmp_path, "hq-a", ["org/inst", "org/inst2"])), paths={"org/inst": str(bridge.root)})
    stub = bridge.stub()
    stub.list_page = 1
    pid = stub.seed_project(str(two.resolve()), "inst2", "p-two")
    for tid, day in (("t-old", 1), ("t-new", 5)):
        stub.seed_thread(pid, tid, title=f"{tid} thread", status="completed", settled=True,
                         settled_at=f"2026-12-0{day}T10:00:00Z", turns=1)
    bridge.start("--t3-url", stub.url)
    listed = lambda: {i["id"] for i in bridge.call("GET", "/api/activity")[1]["items"]}  # noqa: E731 - polled below
    old, new = chat_id("t-old"), chat_id("t-new")
    test_web_t3.wait_until(lambda: {old, new} <= listed())
    good = (two / "hq.yml").read_text()
    (two / "hq.yml").write_text("repos: [")
    test_web_t3.wait_until(lambda: new not in listed())
    reads = len(stub.args("t3_thread_read"))
    code, got = bridge.call("GET", f"/api/chats/{old}")
    assert code == 404 and "inst2" in got["error"] and old not in listed()
    assert len(stub.args("t3_thread_read")) == reads
    (two / "hq.yml").write_text(good)
    test_web_t3.wait_until(lambda: {old, new} <= listed())
    assert bridge.call("GET", f"/api/chats/{old}")[0] == 200
