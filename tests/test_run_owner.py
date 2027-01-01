"""Every run keeps its owner (#393): whose a run is, and that nothing else touches, shows or loses it."""
import contextlib
import json
import os
import shutil
import subprocess
import time
from types import SimpleNamespace

import hq
import pytest
import test_checkouts
import test_strict_reads
import test_wake
import test_web_chat
import test_web_t3
import test_worktrees
from test_conduct import STUB, conduct, instance, stub_calls, target_repo
from test_hosts import org_at, studio
from test_launch_undo import kept, no_process
from test_org import git, host
from test_strict_reads import edit, locked, stops
from test_web import finished, wait_until

ws, box, cli = test_checkouts.ws, test_checkouts.box, test_strict_reads.cli
web, chats, factory = test_web_chat.web, test_web_chat.chats, test_worktrees.factory
bridge, _bridge_template = test_web_t3.bridge, test_web_t3._bridge_template
pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
HQ_RECORD, ALONE, LOG = "hq-context.json", "hq-standalone.json", "conductor.jsonl"
LIVE, ARCHIVE = "worktrees/1/jflow/1", "jflow/1"
OTHER = {"factory": "secret-org/studio", "repo": "secret-org/hq", "path": "/secret/hq"}
STOP = json.dumps({"step": "conductor", "event": "stop", "exit": 0, "at": "2026-12-06T09:20:00+00:00"}) + "\n"


def put(common, files):
    for name, data in files.items():
        (common / name).parent.mkdir(parents=True, exist_ok=True)
        (common / name).write_text(data if isinstance(data, str) else json.dumps(data))
    for head in {name.split("/")[1] for name in files if name.startswith("worktrees/")}:
        if not (common / "worktrees" / head / "HEAD").exists():
            (common / "worktrees" / head / "HEAD").write_text(f"ref: refs/heads/jflow/{head}\n")


# ---------------------------------------------------------------- the one reader and its rule (row 1)

@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """HQ `a` with a commit, a copy of it, another HQ, one without a commit and a shallow clone, and two factories: `inst`
    with a GitHub origin and the folder `plain` without one."""
    d = tmp_path_factory.mktemp("world")
    for name in ("a", "b", "empty", "inst"):
        git(d, "init", "-q", "-b", "main", name)
    for name in ("a", "a", "b"):
        git(d / name, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", name)
    git(d, "clone", "-q", "a", "copy")
    git(d, "clone", "-q", "--depth", "1", f"file://{d}/a", "shallow")
    git(d / "inst", "remote", "add", "origin", "https://github.com/Acme/Inst.git")
    (d / "plain").mkdir()
    root = {name: hq.hosts.root_commit(d / name) for name in ("a", "b")}
    return SimpleNamespace(d=d, root=root, id={name: hq.hosts.org_id(None, root[name], d / name) for name in root})


def viewer(w, folder="a", repo=None, id=None):
    return {"id": id, "repo": repo, "path": w.d / folder, "factory": "acme/inst"}


def rec(w, **over):
    return {"factory": "acme/inst", "repo": None, "path": str(w.d / "a"), "hq_id": w.id["a"], **over}


LEGACY = {"hq_id": None}
GITHUB = {"repo": "acme/hq", "hq_id": None}
CASES = {  # the record, or the record for a standalone factory, who looks, and whose the run then is
    "GitHub HQ": (GITHUB, {"repo": "acme/hq"}, "owned"),
    "GitHub HQ, moved": (GITHUB, {"repo": "acme/hq", "folder": "copy"}, "owned"),
    "another GitHub HQ": (GITHUB, {"repo": "acme/other"}, "foreign"),
    "another factory": ({**GITHUB, "factory": "acme/studio"}, {"repo": "acme/hq"}, "foreign"),
    "registered HQ": ({"hq_id": "org-mine"}, {"id": "org-mine"}, "owned"),
    "another registered HQ": ({"hq_id": "org-theirs"}, {"id": "org-mine"}, "foreign"),
    "registered later, default id": ({}, {"id": "default"}, "owned"),
    "registered later, custom id": ({}, {"id": "org-mine"}, "owned"),
    "registered later, moved": ({}, {"id": "org-mine", "folder": "copy"}, "unknown"),
    "path-only HQ": ({}, {}, "owned"),
    "path-only HQ, moved or copied": ({}, {"folder": "copy"}, "unknown"),
    "reused folder": ({"hq_id": "org-of-before"}, {}, "foreign"),
    "HQ without a commit": ({"path": "empty", **LEGACY}, {"folder": "empty"}, "unknown"),
    "shallow HQ": ({"path": "shallow", **LEGACY}, {"folder": "shallow"}, "unknown"),
    "older record without hq_id": (LEGACY, {}, "unknown"),
    "another factory's older record": ({**LEGACY, "factory": "acme/studio"}, {}, "foreign"),
    "origin unknown": ({**GITHUB, "origin_unknown": True}, {"repo": "acme/hq"}, "unknown"),
    "another factory's, origin unknown": ({"factory": "acme/studio", "origin_unknown": True}, {}, "foreign"),
    "HQ run, standalone now": (GITHUB, "inst", "foreign"),
    "standalone run, HQ now": ("acme/inst", {"repo": "acme/hq"}, "foreign"),
    "standalone": ("acme/inst", "inst", "owned"),
    "another standalone": ("acme/studio", "inst", "foreign"),
    "standalone folder": ("plain", "plain", "unknown"),
    "another standalone folder": ("inst", "plain", "foreign"),
}


@pytest.mark.parametrize("where", [[LIVE], [ARCHIVE], [LIVE, ARCHIVE]], ids=["live", "pruned", "both"])
@pytest.mark.parametrize("name", CASES)
def test_whose_a_run_is(world, tmp_path, monkeypatch, name, where):
    record, who, status = CASES[name]
    monkeypatch.setattr(hq, "gh", lambda *a, **kw: pytest.fail("a GitHub call"))
    if isinstance(record, str):
        file, record = ALONE, {"factory": record if "/" in record else str(world.d / record).casefold()}
    else:
        file, record = HQ_RECORD, rec(world, **record)
        record["path"] = str(world.d / record["path"])
    root, me = (world.d / who, None) if isinstance(who, str) else (world.d / "inst", viewer(world, **who))
    registry = {"retired_scopes": []}
    if me and me["id"]:
        me["id"] = world.id["a"] if me["id"] == "default" else me["id"]
        registry = {"hqs": [{"id": me["id"], "root_commit": world.root["a"]}]}
    put(tmp_path / ".git", {f"{folder}/{file}": record for folder in where})
    before = [(tmp_path / ".git" / folder / file).read_bytes() for folder in where]
    for registered, h in ((False, {}), (True, registry)):
        if not registered and me and me["id"]:
            continue
        assert hq.org.run_owner_status(hq, tmp_path, 1, root, me, host=h) == status
        goes = status == "owned" or (status == "unknown" and not registered)
        with contextlib.nullcontext() if goes else pytest.raises(hq.org.NotOurs, match="jflow/1 run in") as e:
            hq.org.enforce_run_owner(hq, tmp_path, 1, root, me, host=h)
        assert goes or str(tmp_path / ".git" / where[0]) in str(e.value)
    assert [(tmp_path / ".git" / folder / file).read_bytes() for folder in where] == before


FAULTS = {
    "mode 000": lambda c: locked(c / LIVE / HQ_RECORD),
    "0111 parent": lambda c: locked(c / LIVE / "..", 0o111),
    "log mode 000": lambda c: locked(c / LIVE / LOG),
    "archive folder mode 000": lambda c: locked(c / ARCHIVE),
    "corrupt": lambda c: put(c, {f"{LIVE}/{HQ_RECORD}": "{"}),
    "no object": lambda c: put(c, {f"{LIVE}/{HQ_RECORD}": "[]"}),
    "wrong type": lambda c: put(c, {f"{LIVE}/{HQ_RECORD}": {"factory": 7, "path": "/x"}}),
    "link": lambda c: ((c / LIVE / HQ_RECORD).rename(c / "aside"), (c / LIVE / HQ_RECORD).symlink_to(c / "aside")),
    "linked folder": lambda c: ((c / LIVE).rename(c / "aside"), (c / LIVE).symlink_to(c / "aside")),
    "both files": lambda c: put(c, {f"{LIVE}/{ALONE}": {"factory": "acme/inst"}}),
    "live and archive disagree": lambda c: put(c, {f"{ARCHIVE}/{HQ_RECORD}": OTHER}),
    "live and archive name two folders": lambda c: put(c, {f"{ARCHIVE}/{HQ_RECORD}": {"factory": "acme/inst", **GITHUB, "path": "/b"}}),
    "standalone with an HQ": lambda c: (c / LIVE / HQ_RECORD).rename(c / LIVE / ALONE),
    "another run in its worktree": lambda c: put(c, {f"worktrees/1/jflow/2/{HQ_RECORD}": OTHER}),
}


@pytest.mark.parametrize("name", FAULTS)
def test_a_record_hq_cannot_trust_is_unreadable(world, tmp_path, name):
    common, me = tmp_path / ".git", viewer(world, repo="acme/hq")
    put(common, {f"{LIVE}/{HQ_RECORD}": rec(world, **GITHUB), f"{LIVE}/{LOG}": STOP, f"{ARCHIVE}/{LOG}": STOP,
                 f"worktrees/1/jflow/3/{HQ_RECORD}": rec(world, repo="acme/hq", path="/before")})
    status = lambda me=me: hq.org.run_owner_status(hq, tmp_path, 1, world.d / "inst", me, host={})  # noqa: E731 - asked often
    assert status() == "owned"  # also beside a run from when the HQ was in another folder
    fault = FAULTS[name](common)
    with fault if hasattr(fault, "__enter__") else contextlib.nullcontext():
        assert status() == "unreadable" and status(None) in ("unreadable", "foreign")
        with pytest.raises(hq.org.NotOurs):
            hq.org.enforce_run_owner(hq, tmp_path, 1, world.d / "inst", me, host={})


@pytest.mark.parametrize("files, started, visible", [
    ({}, False, True), ({f"{LIVE}/notes.txt": ""}, False, False), ({f"{LIVE}/release-compatibility.json": "{}"}, True, False),
    ({f"{LIVE}/{LOG}": STOP}, True, False), ({f"{ARCHIVE}/{LOG}": STOP}, True, True),
    ({f"{LIVE}/{LOG}": STOP, f"worktrees/1/jflow/2/{ALONE}": {"factory": "acme/inst"}}, True, False),
    ({f"{ARCHIVE}/{LOG}": STOP.replace("0,", "2,")}, True, False), ({f"{ARCHIVE}/outbox.jsonl": "{}"}, True, False)])
def test_a_run_without_a_record_is_unknown_and_only_finished_history_shows(world, tmp_path, files, started, visible):
    (tmp_path / ".git").mkdir()
    put(tmp_path / ".git", files)
    for h, goes in (({}, True), ({"retired_scopes": []}, not started)):
        me = hq.org.run_viewer(hq, world.d / "inst", None, h)
        run = hq.org.read_run(hq, tmp_path, 1, me)
        assert (run.status, run.started) == ("unknown", started)
        assert hq.org.run_visible(hq, run, me) is (visible or not h)
        with contextlib.nullcontext() if goes else pytest.raises(hq.org.NotOurs):
            hq.org.enforce_run_owner(hq, tmp_path, 1, world.d / "inst", None, host=h)


# ---------------------------------------------------------------- hq conduct and hq wake (row 2)

@pytest.fixture
def single(box, cli, monkeypatch):
    """Factory org/app under `hq:`, a path-only HQ, over org/demo, whose runs wait for an answer."""
    a = org_at(box, "hq-a", ["org/app"], jev=True, hosted_agents=True, vault=[])
    app = studio(box, "app", "org/app", repos=["org/demo"], jev=True, hosted_agents=True)
    demo = target_repo(box / "work/demo", "org/demo")
    host(box, hq=str(a))
    (box / "stub.py").write_text(STUB)
    monkeypatch.setenv("STUB_EXIT", "2")
    status = lambda n=1: hq.org.run_owner_status(hq, demo, n, app, hq.org.resolve(hq, app))  # noqa: E731 - a short name
    record = lambda n=1: next(demo.glob(f".git/worktrees/*/jflow/{n}/{HQ_RECORD}"))  # noqa: E731 - as status
    return SimpleNamespace(box=box, hq=a, app=app, demo=demo, status=status, record=record, launch=lambda n=1: cli(
        app, "conduct", f"org/demo#{n}", "--conductor", str(box / "stub.py")))


def test_a_run_goes_on_and_its_owner_stays_as_recorded(single):
    s, root = single, hq.hosts.root_commit(single.hq)
    assert s.launch().returncode == 2 and s.status() == "owned"
    first = json.loads(s.record().read_text())
    assert first["hq_id"] == hq.hosts.org_id(None, root, s.hq) and "origin_unknown" not in first
    edit(s.hq / "org.yml", owners=["bob"])
    assert s.launch().returncode == 2
    assert json.loads(s.record().read_text()) == {**first, "owners": ["bob"]}
    old = json.dumps({k: v for k, v in first.items() if k != "hq_id"})
    s.record().write_text(old)
    assert s.launch().returncode == 2 and s.record().read_text() == old and s.status() == "unknown"
    s.record().unlink()
    with pytest.MonkeyPatch.context() as m, no_process(m):
        stops(s.launch(), "cannot start conductor")
    assert not list(s.demo.rglob(HQ_RECORD))
    for _ in range(2):  # a run that no record named stays unknown, however often it goes on
        assert s.launch().returncode == 2 and s.status() == "unknown"
        assert json.loads(s.record().read_text())["origin_unknown"] is True
    assert len(stub_calls(s.box)) == 5


def test_hq_conduct_refuses_a_run_of_another_owner(single):
    s = single
    assert s.launch().returncode == 2
    good, folder = s.record().read_text(), str(s.record().parent)
    for record, words in (({**json.loads(good), **OTHER}, ("secret-org/studio", "secret-org/hq", folder)),
                          ({**json.loads(good), "hq_id": "org-of-before"}, ("belongs to", str(s.hq), folder)), ("{", (folder,))):
        put(s.record().parent, {HQ_RECORD: record})
        before = kept(s.box)
        stops(s.launch(), "hq leaves it as it is", *words)
        assert kept(s.box) == before
    s.record().write_text(good)
    with locked(s.record()):
        stops(s.launch(), HQ_RECORD, "Permission denied")
    host(s.box, hqs=[])  # a registry, and so a standalone factory
    stops(s.launch(), "belongs to")
    s.record().unlink()
    stops(s.launch(), "has no owner that hq can verify", folder)
    assert len(stub_calls(s.box)) == 1


@pytest.mark.parametrize("change", ["record", "HQ"])
@pytest.mark.parametrize("owner, name", [(hq.worktrees, "hold_conduct_lock"), (hq.checkouts, "retiring")])
def test_an_owner_that_changes_during_a_wait_stops_the_launch(single, monkeypatch, owner, name, change):
    s, real, theirs = single, getattr(owner, name), json.dumps(OTHER)
    assert s.launch().returncode == 2
    b = org_at(s.box, "hq-b", ["org/app"], jev=True, hosted_agents=True, vault=[])
    left, swap = (theirs, lambda: s.record().write_text(theirs)) if change == "record" else (s.record().read_text(), lambda: host(s.box, hq=str(b)))
    with monkeypatch.context() as m:
        m.setattr(owner, name, lambda *args, **kw: (swap(), real(*args, **kw))[1])
        stops(s.launch(), "jflow/1")
    assert s.record().read_text() == left and s.status() == "foreign" and len(stub_calls(s.box)) == 1


@pytest.mark.parametrize("bad", [OTHER, "{"])
def test_wake_leaves_another_owners_run_and_its_lease(tmp_path, bad):
    w = test_wake.WakeEnv(tmp_path, ["org/demo"], {"enabled": True})
    now = hq.wake.dt.datetime.now(hq.wake.dt.timezone.utc)
    lease = hq.wake.format_lease_comment({"v": 1, "state": "active", "reclaims": 0,
                                          "expires_at": (now - hq.wake.dt.timedelta(minutes=5)).isoformat()})
    state = w.read_gh_state()
    state["repos"]["org/demo"].update(
        issues=[test_wake.make_issue(1, "Go", ["ready-for-agent"]), test_wake.make_issue(2, "Expired", ["in-progress"])],
        comments=[*test_wake.make_spec_comments(20, "org/demo", 1), test_wake.make_comment(40, "org/demo", 2, lease)])
    w.write_gh_state(state)
    common = w.checkouts["org/demo"] / ".git"
    put(common, {f"jflow/{n}/{HQ_RECORD}": bad for n in (1, 2)})
    shown = lambda: [c for c in w.read_gh_state()["repos"]["org/demo"]["comments"] if c["id"] <= 40]  # noqa: E731 - asked often
    for args in (("--dry-run",), ()):
        out = json.loads(w.run("wake", "--json", *args).stdout)
        assert out["reclaimed"] == [] and "run_owner" in json.dumps(out["skipped"]) and "jflow/1" in json.dumps(out["refused"])
        assert shown() == state["repos"]["org/demo"]["comments"] and w.conductor_calls() == []
    shutil.rmtree(common / "jflow")
    out = json.loads(w.run("wake", "--json", extra_env={"HQ_WAKE_RENEW_SECONDS": "0.1"}).stdout)
    assert [x["number"] for x in out["reclaimed"]] == [2] and len(w.conductor_calls()) == 1
    leases = [hq.wake.parse_lease_comment(c["body"]) for c in w.read_gh_state()["repos"]["org/demo"]["comments"] if "jflow:lease" in c["body"]]
    assert "active" not in [x["state"] for x in leases if x]


# ---------------------------------------------------------------- hq web (row 3)

def refusals(web, *paths, said="whose owner hq cannot tell"):
    """Each action answers 409 and names nothing of the run's owner."""
    for path, body in paths:
        code, out = web.call("POST", path, body)
        assert code == 409 and said in out["error"] and "secret" not in json.dumps(out), (path, out)


def shown(web):
    return {t["id"]: t["status"] for t in web.call("GET", "/api/state")[1]["threads"]}


RUN = "/api/threads/org/demo/1"
ACTIONS = [("/api/threads", {"target": "org/demo#1"}), (f"{RUN}/answer", {"answer": "yes", "reason": ""}), (f"{RUN}/cancel", {})]


def test_hq_web_hides_and_refuses_a_run_of_another_owner(web, tmp_path):
    web.start()
    assert web.call("POST", *ACTIONS[0])[0] == 202
    web.events("org/demo#1", finished(1))
    assert shown(web) == {"org/demo#1": "waiting"}
    [record] = web.checkout.glob(f".git/worktrees/*/jflow/1/{ALONE}")
    good, late = record.read_text(), record.parent.parent / "2"  # a second run folder in the same worktree
    clone = target_repo(tmp_path / "far/demo", "org/demo")
    put(clone / ".git", {f"{LIVE}/{ALONE}": {"factory": "secret-org/studio"}, f"{LIVE}/{LOG}": STOP})

    def state():
        return [(s.st_ino, s.st_size, s.st_mtime_ns) for s in map(os.stat, (record, record.parent, record.parent.parent))]

    second = lambda: put(late, {ALONE: {"factory": "secret-org/studio"}})  # noqa: E731 - a key below
    remap = lambda: put(web.root, {".hq/repos.yml": f"org/demo: {clone}\n"})  # noqa: E731 - as second
    undo = {second: lambda: shutil.rmtree(late), remap: lambda: (web.root / ".hq/repos.yml").unlink()}
    for fault in (lambda: put(record.parent, {ALONE: {"factory": "secret-org/studio"}}), lambda: put(record.parent, {ALONE: "{"}),
                  lambda: locked(record), lambda: locked(record.parent.parent, 0o111), second, remap):
        with fault() or contextlib.nullcontext():
            before = state()
            wait_until(lambda: shown(web) == {})
            assert "org/demo#1" not in json.dumps(web.call("GET", "/api/inbox?everyone=1")[1])
            refusals(web, ACTIONS[0], ACTIONS[2])
            assert web.call("POST", *ACTIONS[1])[0] == 409 and state() == before
        undo.get(fault, lambda: record.write_text(good))()
        wait_until(lambda: shown(web) == {"org/demo#1": "waiting"})
    assert web.call("POST", *ACTIONS[1])[0] == 202
    web.events("org/demo#1", finished(2))


def test_a_registered_host_shows_only_finished_runs_without_an_owner(web):
    host(web.root.parent.parent, retired_scopes=[])
    put(web.checkout / ".git", {f"jflow/7/{LOG}": STOP, f"worktrees/8/jflow/8/{LOG}": STOP})
    web.start()
    assert shown(web) == {"org/demo#7": "finished"}
    refusals(web, *(("/api/threads", {"target": f"org/demo#{n}"}) for n in (7, 8)))
    assert web.call("POST", "/api/threads", {"target": "org/demo#9"})[0] == 202  # a new run


def test_cancel_signals_only_the_one_holder_of_the_lock(web):
    web.start()
    common, files = web.checkout / ".git", [f"{LIVE}/conductor.lock", "worktrees/x/jflow/1/conductor.lock"]
    held = [subprocess.Popen(["sleep", "60"]) for _ in files]
    try:
        put(common, {name: {"pid": p.pid, "started_at": "x"} for name, p in zip(files, held)})
        put(common, {f"{LIVE}/{LOG}": STOP})
        fds = [open(common / name) for name in files]  # noqa: SIM115 - closed one by one below
        for fd in fds:
            hq.hosts.fcntl.flock(fd, hq.hosts.fcntl.LOCK_EX)
        refusals(web, ACTIONS[2], said="changed meanwhile")
        fds[1].close()
        assert web.call("POST", *ACTIONS[2])[0] == 202
        assert held[0].wait(5) == -15 and held[1].poll() is None
        fds[0].close()
    finally:
        for p in held:
            p.kill()
            p.wait()


def test_open_in_t3_binds_its_thread_to_the_owner(bridge, monkeypatch):
    stub, common, path = bridge.stub(), bridge.checkout / ".git", ("/api/threads/org/demo/1/t3", {})
    stub.seed_thread(stub.seed_project(str(bridge.checkout), "demo", "p-demo"), "t-demo", title="demo thread")
    put(common, {f"worktrees/9/jflow/9/{LOG}": STOP})
    chats = lambda: [c["title"] for c in bridge.call("GET", "/api/state")[1]["chats"]]  # noqa: E731 - polled below
    with locked(common / "worktrees/9/jflow", 0o111):  # hq cannot tell whose run a thread in the checkout is of
        bridge.start("--t3-url", stub.url)
        time.sleep(5 * test_web_t3.TEST_LIST_POLL)
        assert chats() == []
    wait_until(lambda: chats() == ["demo thread"])
    first = bridge.call("POST", *path)
    assert first[0] == 200 and bridge.call("POST", *path)[1]["threadId"] == first[1]["threadId"]
    calls, real = len(stub.calls), hq.org.enforce_run_owner
    theirs = {f"{LIVE}/{ALONE}": {"factory": "secret-org/studio"}, f"{LIVE}/{LOG}": STOP}

    def swapped_during_the_wait(*args, **kw):  # the first look passes, and the one under the `opening` lock must not
        run = real(*args, **kw)
        put(common, theirs)
        return run
    with monkeypatch.context() as m:
        m.setattr(hq.org, "enforce_run_owner", swapped_during_the_wait)
        refusals(bridge, path)
    refusals(bridge, path)
    with locked(common / "worktrees/1/jflow", 0o111):
        refusals(bridge, path)
    assert {name for name, _ in stub.calls[calls:]}.isdisjoint({"t3_thread_launch", "link_issue", "t3_thread_send"})
    shutil.rmtree(common / "worktrees/1")
    assert bridge.call("POST", *path)[1]["threadId"] == first[1]["threadId"]


def test_a_chat_start_looks_again_after_its_github_wait(chats, tmp_path, monkeypatch):
    test_web_chat.link_strict_hq(chats, tmp_path, monkeypatch)
    edit(tmp_path / "hq-org/org.yml", different_vendors=False)
    monkeypatch.setenv("STUB_ACP_REPLY", "Next is org/demo#7.")
    chats.start()
    cid = chats.call("POST", "/api/chats", {"text": "what next?"})[1]["id"]
    [card] = test_web_chat.snapshots(chats.chat_events(cid, finished(1)))
    start, theirs = (f"/api/chats/{cid}/start", {"card": card}), {f"jflow/7/{HQ_RECORD}": OTHER}
    put(chats.checkout / ".git", theirs)
    refusals(chats, start)
    shutil.rmtree(chats.checkout / ".git/jflow")
    gh = tmp_path / "bin/gh"  # from here on the other factory's run starts while gh answers
    gh.write_text(gh.read_text().replace("issues = ", f"folder = {str(chats.checkout / '.git/jflow/7')!r}\nos.makedirs(folder)\n"
                                         f"open(folder + '/{HQ_RECORD}', 'w').write({json.dumps(OTHER)!r})\nissues = ", 1))
    refusals(chats, start)
    evs = chats.chat_events(cid, finished(1))
    assert test_web_chat.snapshots(evs)[card]["state"] == "waiting" and "conductor https" not in json.dumps(evs)


# ---------------------------------------------------------------- hq worktrees prune and worktree setup (row 4)

def test_prune_keeps_each_record_as_it_is_or_the_worktree(factory):
    inst, demo = factory["inst"], factory["demo"]
    git(inst, "init", "-q")
    git(inst, "remote", "add", "origin", "https://github.com/acme/inst.git")
    common, mine, old = demo / ".git", {"factory": "acme/inst"}, {"factory": "acme/inst", "origin_unknown": True}
    runs = {1: {ALONE: mine, LOG: STOP}, 2: {ALONE: mine}, 3: {ALONE: old, LOG: STOP}, 4: {LOG: STOP}, 5: {ALONE: mine, LOG: STOP},
            6: {ALONE: mine, LOG: STOP}, 7: {ALONE: mine, LOG: STOP}, 8: {ALONE: {"factory": "secret-org/studio"}, LOG: STOP},
            9: {ALONE: mine, LOG: STOP, f"../10/{ALONE}": mine, f"../10/{LOG}": STOP}}
    for n, files in runs.items():
        _, folder, _ = test_worktrees._add_jflow_worktree(demo, factory["state_home"], "org/demo", n, commit_file=f"{n}.txt",
                                                          merge_to_origin=True)
        put(folder, files)
    put(common, {f"jflow/5/{ALONE}": {"factory": "acme/studio"}, f"jflow/6/{LOG}": STOP, f"jflow/7/{LOG}": STOP})

    def status(n):
        return hq.org.run_owner_status(hq, demo, n, inst, None)
    with locked(common / "jflow/6/conductor.jsonl"), locked(common / "jflow/7", 0o500):
        before = {f: f.read_bytes() for n in (5, 7, 8) for f in common.glob(f"**/jflow/{n}/*")}
        planned = json.loads(test_worktrees._run_hq(inst, "worktrees", "prune", "--dry-run", "--json").stdout)
        out = json.loads(test_worktrees._run_hq(inst, "worktrees", "prune", "--json").stdout)
        assert {f: f.read_bytes() for f in before} == before
    assert [x["number"] for x in planned["planned"]] == [1, 2, 3, 4, 7, 9]
    assert [x["number"] for x in out["pruned"]] == [1, 2, 3, 4, 9] and [x["number"] for x in out["errors"]] == [7]
    why = {x["number"]: x for x in out["skipped"]}
    assert {n: x["reason"] for n, x in why.items()} == dict.fromkeys((5, 6, 8), "run_owner")
    assert str(common / "jflow/5") in json.dumps(why[5]) and str(common / "worktrees/5/jflow/5") in json.dumps(why[5])
    assert {n: status(n) for n in (1, 2, 3, 4, 5, 7, 9, 10)} == {
        1: "owned", 2: "owned", 3: "unknown", 4: "unknown", 5: "unreadable", 7: "owned", 9: "owned", 10: "owned"}
    assert json.loads((common / "jflow/3" / ALONE).read_text()) == old and not (common / "jflow/4" / ALONE).exists()
    assert (common / "jflow/10" / LOG).read_text() == STOP and not list(common.glob("jflow/*/.*"))


def test_setting_up_one_worktree_keeps_the_record_of_a_moved_one(ws):
    inst, demo = instance(ws, repos=["org/demo"]), target_repo(ws / "work/demo", "org/demo")
    assert conduct(ws, inst, "org/demo#1").returncode == 0
    place, before = ws / "state/hq/worktrees/org/demo/1", kept(ws)
    place.rename(ws / "moved")
    assert conduct(ws, inst, "org/demo#2").returncode == 0
    stops(conduct(ws, inst, "org/demo#1"), str(place), "worktree repair")
    now = kept(ws)
    assert {f: now.get(f) for f in before if "/worktrees/1/" in f} == {f: v for f, v in before.items() if "/worktrees/1/" in f}
    git(demo, "worktree", "repair", str(ws / "moved"))
    assert conduct(ws, inst, "org/demo#1").returncode == 0 and str(ws / "moved") in stub_calls(ws)[-1]["argv"]
