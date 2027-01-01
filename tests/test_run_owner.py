"""Every run keeps its owner (#393): whose a run is, and that nothing else touches, shows or loses it."""
import contextlib
import errno
import json
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import hq
import pytest
import test_checkouts
import test_strict_reads
import test_wake
import test_web_chat
import test_web_t3
import test_worktrees
from test_checkouts import fails
from test_conduct import STUB, conduct, instance, stub_calls, target_repo
from test_hosts import org_at, studio
from test_launch_undo import kept, no_process
from test_org import git, host
from test_strict_reads import edit, locked, stops
from test_web import finished, wait_until

ws, box, cli, factory = test_checkouts.ws, test_checkouts.box, test_strict_reads.cli, test_worktrees.factory
web, chats, bridge, _bridge_template = test_web_chat.web, test_web_chat.chats, test_web_t3.bridge, test_web_t3._bridge_template
pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
HQ_RECORD, ALONE, LOG = "hq-context.json", "hq-standalone.json", "conductor.jsonl"
LIVE, ARCHIVE, THEIRS = "worktrees/1/jflow/1", "jflow/1", {"factory": "secret-org/studio"}
OTHER, LEGACY, GITHUB = {**THEIRS, "repo": "secret-org/hq", "path": "/secret/hq"}, {"hq_id": None}, {"repo": "acme/hq", "hq_id": None}
STOP = json.dumps({"step": "conductor", "event": "stop", "exit": 0, "at": "2026-12-06T09:20:00+00:00"}) + "\n"


def put(common, files):
    for name, data in files.items():
        (common / name).parent.mkdir(parents=True, exist_ok=True)
        (common / name).write_text(data if isinstance(data, str) else json.dumps(data))
        head = common.joinpath(*Path(name).parts[:2], "HEAD")
        if head.parent.parent == common / "worktrees" and not head.exists():
            head.write_text(f"ref: refs/heads/jflow/{head.parent.name}\n")


def piped(file):  # a pipe in its place, whose writer says nothing
    file.unlink()
    os.mkfifo(file)
    return open(os.open(file, os.O_RDWR | os.O_NONBLOCK), "rb", buffering=0)


def second_clone(box, root):  # the map that leads `root` to another clone of org/demo, where another factory has runs of the same numbers
    clone = target_repo(box / "far/demo", "org/demo")
    put(clone / ".git", {f"worktrees/{n}/jflow/{n}/{HQ_RECORD}": OTHER for n in (1, 2, 7)})
    return root / ".hq/repos.yml", f"org/demo: {clone}\n"


@contextlib.contextmanager
def meanwhile(tool, when, file, text):  # `file` appears once hq calls `tool` with the argument `when`
    words, write = tool.read_text(), f"os.makedirs({str(file.parent)!r}, exist_ok=True); open({str(file)!r}, 'w').write({text!r})"
    tool.write_text(words.replace("\n", f"\nimport os, sys\nif {when!r} in sys.argv: {write}\n", 1))
    yield
    tool.write_text(words)
    file.unlink()


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """HQ `a`, a copy of it, another HQ, one without a commit, a shallow clone, and the factories `inst`, on GitHub, and `plain`."""
    d = tmp_path_factory.mktemp("world")
    for name in ("a", "b", "empty", "inst"):
        git(d, "init", "-q", "-b", "main", name)
    for name in ("a", "a", "b"):
        git(d / name, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", name)
    git(d, "clone", "-q", "a", "copy")
    git(d, "clone", "-q", "--depth", "1", f"file://{d}/a", "shallow")
    git(d / "inst", "remote", "add", "origin", "https://github.com/Acme/Inst.git")
    (d / "plain").mkdir()
    w = SimpleNamespace(d=d, root=(root := {name: hq.hosts.root_commit(d / name) for name in ("a", "b")}), id={name: hq.hosts.org_id(None, root[name], d / name) for name in root})
    w.viewer = lambda folder="a", repo=None, id=None: {"id": w.id["a"] if id == "default" else id, "repo": repo, "path": d / folder, "factory": "acme/inst"}
    w.rec = lambda path="a", **over: {"factory": "acme/inst", "repo": None, "path": str(d / path), "hq_id": w.id["a"], **over}
    return w


CASES = {  # the record, or the record for a standalone factory, who looks, and whose the run then is
    "GitHub HQ": (GITHUB, {"repo": "acme/hq"}, "owned"), "GitHub HQ, moved": (GITHUB, {"repo": "acme/hq", "folder": "copy"}, "owned"),
    "another GitHub HQ": (GITHUB, {"repo": "acme/other"}, "foreign"), "another factory": ({**GITHUB, "factory": "acme/studio"}, {"repo": "acme/hq"}, "foreign"),
    "registered HQ": ({"hq_id": "org-mine"}, {"id": "org-mine"}, "owned"), "another registered HQ": ({"hq_id": "org-theirs"}, {"id": "org-mine"}, "foreign"),
    "registered later, default id": ({}, {"id": "default"}, "owned"), "registered later, custom id": ({}, {"id": "org-mine"}, "owned"),
    "registered later, moved": ({}, {"id": "org-mine", "folder": "copy"}, "unknown"), "path-only HQ": ({}, {}, "owned"),
    "path-only HQ, moved or copied": ({}, {"folder": "copy"}, "unknown"), "reused folder": ({"hq_id": "org-of-before"}, {}, "foreign"),
    "HQ without a commit": ({"path": "empty", **LEGACY}, {"folder": "empty"}, "unknown"), "shallow HQ": ({"path": "shallow", **LEGACY}, {"folder": "shallow"}, "unknown"),
    "nulls": ({"origin_unknown": None}, {}, "owned"), "older record without hq_id": (LEGACY, {}, "unknown"),
    "another factory's older record": ({**LEGACY, "factory": "acme/studio"}, {}, "foreign"), "origin unknown": ({**GITHUB, "origin_unknown": True}, {"repo": "acme/hq"}, "unknown"),
    "another factory's, origin unknown": ({"factory": "acme/studio", "origin_unknown": True}, {}, "foreign"), "HQ run, standalone now": (GITHUB, "inst", "foreign"),
    "standalone run, HQ now": ("acme/inst", {"repo": "acme/hq"}, "foreign"), "standalone": ("acme/inst", "inst", "owned"), "another standalone": ("acme/studio", "inst", "foreign"),
    "standalone folder": ("plain", "plain", "unknown"), "another standalone folder": ("inst", "plain", "foreign"),
}


@pytest.mark.parametrize("where", [[LIVE], [ARCHIVE], [LIVE, ARCHIVE]], ids=["live", "pruned", "both"])
@pytest.mark.parametrize("name", CASES)
def test_whose_a_run_is(world, tmp_path, monkeypatch, name, where):
    record, who, status = CASES[name]
    monkeypatch.setattr(hq, "gh", lambda *a, **kw: pytest.fail("a GitHub call"))
    file, record = (HQ_RECORD, world.rec(**record)) if isinstance(record, dict) else (
        ALONE, {"factory": record if "/" in record else str(world.d / record).casefold()})
    root, me = (world.d / who, None) if isinstance(who, str) else (world.d / "inst", world.viewer(**who))
    put(tmp_path / ".git", {f"{folder}/{file}": record for folder in where})
    before = [(tmp_path / ".git" / folder / file).read_bytes() for folder in where]
    for h in [{"hqs": [{"id": me["id"], "root_commit": world.root["a"]}]}] if me and me["id"] else [{}, {"retired_scopes": []}]:
        assert hq.org.run_owner_status(hq, tmp_path, 1, root, me, host=h) == status
        goes = status == "owned" or (status == "unknown" and not h)
        with contextlib.nullcontext() if goes else pytest.raises(hq.org.NotOurs, match="jflow/1 run in") as e:
            hq.org.enforce_run_owner(hq, tmp_path, 1, root, me, host=h)
        assert goes or str(tmp_path / ".git" / where[0]) in str(e.value)
    assert [(tmp_path / ".git" / folder / file).read_bytes() for folder in where] == before


FAULTS = {
    "mode 000": lambda c: locked(c / LIVE / HQ_RECORD), "0111 parent": lambda c: locked(c / LIVE / "..", 0o111), "log mode 000": lambda c: locked(c / LIVE / LOG),
    "archive folder mode 000": lambda c: locked(c / ARCHIVE), "corrupt": lambda c: put(c, {f"{LIVE}/{HQ_RECORD}": "{"}), "no object": lambda c: put(c, {f"{LIVE}/{HQ_RECORD}": "[]"}),
    **{f"{key}: {bad}": lambda c, key=key, bad=bad: put(c, {f"{LIVE}/{HQ_RECORD}": {**json.loads((c / LIVE / HQ_RECORD).read_text()), key: bad}})
    for key, bad in (("factory", 7), ("repo", False), ("hq_id", []), ("origin_unknown", {}), ("origin_unknown", 0))},
    "pipe": lambda c: piped(c / LIVE / HQ_RECORD), "log pipe": lambda c: piped(c / LIVE / LOG),
    "link": lambda c: ((c / LIVE / HQ_RECORD).rename(c / "aside"), (c / LIVE / HQ_RECORD).symlink_to(c / "aside")),
    "linked folder": lambda c: ((c / LIVE).rename(c / "aside"), (c / LIVE).symlink_to(c / "aside")), "both files": lambda c: put(c, {f"{LIVE}/{ALONE}": {"factory": "acme/inst"}}),
    "live and archive disagree": lambda c: put(c, {f"{ARCHIVE}/{HQ_RECORD}": OTHER}),
    "live and archive name two folders": lambda c: put(c, {f"{ARCHIVE}/{HQ_RECORD}": {"factory": "acme/inst", **GITHUB, "path": "/b"}}),
    "standalone with an HQ": lambda c: (c / LIVE / HQ_RECORD).rename(c / LIVE / ALONE), "another run in its worktree": lambda c: put(c, {f"worktrees/1/jflow/2/{HQ_RECORD}": OTHER}),
}


@pytest.mark.parametrize("name", FAULTS)
def test_a_record_hq_cannot_trust_is_unreadable(world, tmp_path, name):
    common, me = tmp_path / ".git", world.viewer(repo="acme/hq")
    put(common, {f"{LIVE}/{HQ_RECORD}": world.rec(**GITHUB), f"{LIVE}/{LOG}": STOP, f"{ARCHIVE}/{LOG}": STOP,
                 f"worktrees/1/jflow/3/{HQ_RECORD}": world.rec(repo="acme/hq", path="/before"), "worktrees/9/HEAD": ""})
    status = lambda me=me: hq.org.run_owner_status(hq, tmp_path, 1, world.d / "inst", me, host={})  # noqa: E731 - asked often
    with locked(common / "worktrees/9/HEAD"):  # a worktree without a run says nothing about this one
        assert status() == "owned"  # also beside a run from when the HQ was in another folder
    fault = FAULTS[name](common)
    with fault if hasattr(fault, "__enter__") else contextlib.nullcontext():
        assert status() == "unreadable" and status(None) in ("unreadable", "foreign")
        with pytest.raises(hq.org.NotOurs):
            hq.org.enforce_run_owner(hq, tmp_path, 1, world.d / "inst", me, host={})


@pytest.mark.parametrize("files, started, visible", [
    ({}, False, True), ({f"{LIVE}/notes.txt": ""}, False, False), ({f"{LIVE}/release-compatibility.json": "{}"}, True, False), ({f"{LIVE}/{LOG}": STOP}, True, False),
    ({f"{ARCHIVE}/{LOG}": STOP}, True, True), ({f"{LIVE}/{LOG}": STOP, f"worktrees/1/jflow/2/{ALONE}": {"factory": "acme/inst"}}, True, False),
    ({f"{ARCHIVE}/{LOG}": STOP.replace("0,", "2,")}, True, False), ({f"{ARCHIVE}/outbox.jsonl": "{}"}, True, False)])
def test_a_run_without_a_record_is_unknown_and_only_finished_history_shows(world, tmp_path, monkeypatch, files, started, visible):
    monkeypatch.setattr(hq, "read_jsonl", lambda path, read=hq.read_jsonl: pytest.fail("a live log was read") if "worktrees" in path.parts else read(path))
    put(tmp_path / ".git", {"HEAD": "", **files})
    for h, goes in (({}, True), ({"retired_scopes": []}, not started)):
        run = hq.org.read_run(hq, tmp_path, 1, me := hq.org.run_viewer(hq, world.d / "inst", None, h))
        assert (run.status, bool(run.started)) == ("unknown", started)
        assert hq.org.run_shown(hq, run, me)[0] is (visible or not h)
        with contextlib.nullcontext() if goes else pytest.raises(hq.org.NotOurs):
            hq.org.enforce_run_owner(hq, tmp_path, 1, world.d / "inst", None, host=h)


@pytest.fixture
def single(box, cli, monkeypatch):
    """Factory org/app under `hq:`, a path-only HQ, over org/demo, whose runs wait for an answer."""
    a = org_at(box, "hq-a", ["org/app"], jev=True, hosted_agents=True, vault=[])
    app = studio(box, "app", "org/app", repos=["org/demo"], jev=True, hosted_agents=True)
    demo, clone = target_repo(box / "work/demo", "org/demo"), second_clone(box, app)
    host(box, hq=str(a))
    (box / "stub.py").write_text(STUB)
    monkeypatch.setenv("STUB_EXIT", "2")
    status = lambda n=1: hq.org.run_owner_status(hq, demo, n, app, hq.org.resolve(hq, app))  # noqa: E731 - a short name
    record = lambda n=1: next(demo.glob(f".git/worktrees/*/jflow/{n}/{HQ_RECORD}"))  # noqa: E731 - as status
    return SimpleNamespace(box=box, hq=a, app=app, demo=demo, clone=clone, status=status, record=record, launch=lambda n=1: cli(
        app, "conduct", f"org/demo#{n}", "--conductor", str(box / "stub.py")))


def test_only_its_owner_goes_on_with_a_run_and_the_record_stays(single):
    s, root = single, hq.hosts.root_commit(single.hq)
    assert s.launch().returncode == 2 and s.status() == "owned"
    good, folder = s.record().read_text(), str(s.record().parent)
    for record, words in ((OTHER, ("secret-org/studio", "secret-org/hq", folder)), ("{", (folder,))):
        put(s.record().parent, {HQ_RECORD: record})
        before = kept(s.box)
        stops(s.launch(), "hq leaves it as it is", *words)
        assert kept(s.box) == before
    s.record().write_text(good)
    with locked(s.record()):
        stops(s.launch(), HQ_RECORD, "Permission denied")
    first = json.loads(good)
    assert first["hq_id"] == hq.hosts.org_id(None, root, s.hq) and "origin_unknown" not in first
    edit(s.hq / "org.yml", owners=["bob"])
    assert s.launch().returncode == 2
    assert json.loads(s.record().read_text()) == {**first, "owners": ["bob"]}
    s.record().write_text(old := json.dumps({k: v for k, v in first.items() if k != "hq_id"}))
    assert s.launch().returncode == 2 and s.record().read_text() == old and s.status() == "unknown"
    s.record().unlink()
    with pytest.MonkeyPatch.context() as m, no_process(m):
        stops(s.launch(), "cannot start conductor")
    assert not list(s.demo.rglob(HQ_RECORD))
    for _ in range(2):  # a run that no record named stays unknown, however often it goes on
        assert s.launch().returncode == 2 and s.status() == "unknown"
        assert json.loads(s.record().read_text())["origin_unknown"] is True
    assert len(stub_calls(s.box)) == 5


WAITS = {"record": lambda s: put(s.record().parent, {HQ_RECORD: OTHER}), "HQ": lambda s: host(s.box, hq=str(s.box / "work/hq-b")),
         "registry": lambda s: host(s.box, hq=str(s.hq), retired_scopes=[]), "clone": lambda s: put(s.app, dict([s.clone]))}


@pytest.mark.parametrize("change", WAITS)
@pytest.mark.parametrize("owner, name", [(hq.worktrees, "hold_conduct_lock"), (hq.checkouts, "retiring")])
def test_what_changes_during_a_wait_stops_the_launch(single, monkeypatch, owner, name, change):
    s, real, left = single, getattr(owner, name), []
    records = lambda: {f: f.read_text() for f in s.box.rglob(HQ_RECORD)}  # noqa: E731 - read twice
    org_at(s.box, "hq-b", ["org/app"], jev=True, hosted_agents=True, vault=[])
    assert s.launch().returncode == 2
    if change == "registry":  # which an unrecorded run may not go on with
        s.record().unlink()
    with monkeypatch.context() as m:
        m.setattr(owner, name, lambda *args, **kw: (WAITS[change](s), left.append(records()), real(*args, **kw))[2])
        stops(s.launch(), "jflow/1")
    assert records() == left[-1] and len(stub_calls(s.box)) == 1


@pytest.mark.parametrize("registry", [{}, {"retired_scopes": []}])
def test_a_first_launch_tells_its_own_pins_from_a_log_that_appears(single, monkeypatch, registry):
    s, real = single, hq.checkouts.retiring
    host(s.box, hq=str(s.hq), **registry)
    with monkeypatch.context() as m:
        m.setattr(hq.checkouts, "retiring", lambda *args: (put(s.demo / ".git", {f"jflow/2/{LOG}": STOP}), real(*args))[1])
        stops(s.launch(2), "jflow/2")
    assert s.status(2) == "unknown" and (s.demo / f".git/jflow/2/{LOG}").read_text() == STOP and not list(s.demo.rglob("*.json"))
    assert (s.launch(2).returncode == 2) is not bool(registry) and s.status(2) == "unknown"
    assert s.launch(3).returncode == 2 and s.status(3) == "owned" and "origin_unknown" not in s.record(3).read_text()


def test_wake_leaves_another_owners_run_and_its_lease(tmp_path):
    w = test_wake.WakeEnv(tmp_path, ["org/demo"], {"enabled": True})
    lease = hq.wake.format_lease_comment({"v": 1, "state": "active", "reclaims": 0, "expires_at": "2026-12-06T09:20:00+00:00"})
    state = w.read_gh_state()
    state["repos"]["org/demo"].update(
        issues=[test_wake.make_issue(1, "Go", ["ready-for-agent"]), test_wake.make_issue(2, "Expired", ["in-progress"])],
        comments=[*test_wake.make_spec_comments(20, "org/demo", 1), test_wake.make_comment(40, "org/demo", 2, lease)])
    w.write_gh_state(state)
    github = lambda: [x for key in ("issues", "comments") for x in w.read_gh_state()["repos"]["org/demo"][key]  # noqa: E731 - asked often
                      if x.get("issue_url", f"/{x.get('number')}")[-2:] in ("/1", "/2")]
    before, common, clone = github(), w.checkouts["org/demo"] / ".git", second_clone(tmp_path, w.inst)
    wake = lambda *args, **env: json.loads(w.run("wake", "--json", *args, extra_env=env).stdout)  # noqa: E731 - asked often
    put(common, {f"jflow/1/{HQ_RECORD}": OTHER, f"jflow/2/{HQ_RECORD}": "{"})
    for out in (wake("--dry-run"), wake()):
        assert out["reclaimed"] == [] and "run_owner" in json.dumps(out["skipped"]) and "jflow/1" in json.dumps(out["refused"])
    shutil.rmtree(common / "jflow/1")
    with meanwhile(w.conductor, "--help", *clone):  # the repo is mapped to another clone during the preflight
        assert f"was {common.parent}" in json.dumps(wake()["refused"])
    assert github() == before and w.conductor_calls() == []
    assert wake(HQ_WAKE_RENEW_SECONDS="0.1", STUB_CONDUCTOR_SLEEP="1")["reclaimed"] == [] and len(w.conductor_calls()) == 1
    now = github()
    [mine] = filter(None, (hq.wake.parse_marker_comment(c.get("body"), "lease") for c in now if c.get("issue_url", "").endswith("/1")))
    assert mine["state"] == "released" and mine["renewals"] >= 1 and [c["body"] for c in now if c.get("id") == 40] == [lease]
    shutil.rmtree(common / "jflow/2")
    with meanwhile(w.bin_dir / "gh", "repos/org/demo/issues/2", *clone):  # and while GitHub answers about the lease
        assert f"was {common.parent}" in json.dumps(wake()["skipped"])
    assert github() == now and [x["number"] for x in wake()["reclaimed"]] == [2]


def refusals(web, *paths, said="cannot be read"):  # each action answers 409 and names nothing of the run's owner
    for path, body in paths:
        code, out = web.call("POST", path, body)
        assert code == 409 and said in out["error"] and "secret" not in json.dumps(out), (path, out)


shown = lambda web: {t["id"]: t["status"] for t in web.call("GET", "/api/state")[1]["threads"]}  # noqa: E731 - polled
ACTIONS = [("/api/threads", {"target": "org/demo#1"}), *((f"/api/threads/org/demo/1/{x}", {"answer": "yes", "reason": ""}) for x in ("answer", "cancel"))]


@pytest.mark.parametrize("status, action, end", [("waiting", ACTIONS[1], "finished"), ("running", ACTIONS[2], "cancelled")])
def test_hq_web_hides_and_refuses_a_run_of_another_owner(web, tmp_path, monkeypatch, status, action, end):
    if status == "running":  # until Cancel, on a host with registered HQs, where a run needs its record
        monkeypatch.setenv("STUB_SLOW", "1")
        host(web.root.parent.parent, retired_scopes=[], paths={"acme/inst": str(web.root)})
    web.start()
    assert web.call("POST", *ACTIONS[0])[0] == 202
    web.events("org/demo#1", finished(1) if status == "waiting" else lambda evs: "TOOL_CALL_START" in str(evs))
    [record] = web.checkout.glob(f".git/worktrees/*/jflow/1/{ALONE}")
    good, late, clone = record.read_text(), record.parent.parent / "2", second_clone(tmp_path, web.root)
    empty = f"org/demo: {target_repo(tmp_path / 'empty/demo', 'org/demo')}\n"  # a clone without runs
    remapped = lambda: put(web.root, {clone[0]: empty, record: THEIRS})  # noqa: E731 - the old checkout still has the child
    state = lambda: [(x.st_ino, x.st_size, x.st_mtime_ns) for x in map(os.stat, filter(os.path.exists, (record, record.parent, late.parent)))]  # noqa: E731 - read twice
    back = lambda: record.write_text(good)  # noqa: E731 - after four of the faults
    for fault, undo in ((lambda: put(record.parent, {ALONE: THEIRS}), back), (lambda: put(record.parent, {ALONE: "{"}), back),
                        (lambda: locked(record), back), (lambda: locked(record.parent.parent, 0o111), back),
                        (lambda: put(late, {ALONE: THEIRS}), lambda: shutil.rmtree(late)), (lambda: put(web.root, dict([clone])), clone[0].unlink),
                        *([(record.unlink, back), (remapped, lambda: (back(), clone[0].unlink()))] if status == "running" else [])):
        with fault() or contextlib.nullcontext():
            before = state()
            wait_until(lambda: shown(web) == {})
            assert "org/demo#1" not in json.dumps(web.call("GET", "/api/inbox?everyone=1")[1])
            assert web.call("GET", "/api/threads/org/demo/1")[1]["status"] == "new"  # as for an issue without a run
            refusals(web, ACTIONS[0], ACTIONS[2])
            assert web.call("POST", *ACTIONS[1])[0] == 409 and state() == before
        undo()
        wait_until(lambda: shown(web) == {"org/demo#1": status})
    if status == "running":  # its own run shows and stops, wherever the repo is mapped to
        put(web.root, {clone[0]: empty})
        time.sleep(1)
    assert shown(web) == {"org/demo#1": status} and web.call("POST", *action)[0] == 202
    wait_until(lambda: shown(web) == {"org/demo#1": end})
    clone[0].unlink(missing_ok=True)
    files = kept(tmp_path)
    with meanwhile(tmp_path / "stub.py", "--help", *clone):  # after the look under the launch lock
        refusals(web, ("/api/threads", {"target": "org/demo#2"}))
        assert kept(tmp_path) == files
    assert web.call("POST", "/api/threads", {"target": "org/demo#2"})[0] == 202


def test_cancel_signals_only_the_one_holder_of_the_lock(web):
    web.start()
    locks, sleep = [web.checkout / f".git/worktrees/{x}/jflow/1/conductor.lock" for x in (1, "x")], ["sleep", "20"]
    with subprocess.Popen(sleep) as holder, subprocess.Popen(sleep) as other:
        for lock, process in zip(locks, (holder, other)):
            put(lock.parent, {lock.name: {"pid": process.pid, "started_at": "x"}, LOG: STOP})
        with open(locks[0]) as one:
            hq.hosts.fcntl.flock(one, hq.hosts.fcntl.LOCK_EX)
            with open(locks[1]) as two:
                hq.hosts.fcntl.flock(two, hq.hosts.fcntl.LOCK_EX)
                refusals(web, ACTIONS[2], said="changed meanwhile")
            assert web.call("POST", *ACTIONS[2])[0] == 202 and holder.wait(5) == -15 and other.poll() is None
        other.kill()


def test_open_in_t3_binds_its_thread_to_the_owner(bridge, tmp_path, monkeypatch):
    stub, common, path = bridge.stub(), bridge.checkout / ".git", ("/api/threads/org/demo/1/t3", {})
    stub.seed_project(str(bridge.checkout), "demo", "p-demo")
    for name in ("Our org/demo#3", "Old org/demo#9", "New org/demo#7"):  # listed newest first, one a page, and only the first page loads a settled one
        stub.seed_thread("p-demo", name[:3], title=name, settled=name[:3] == "Old")
    monkeypatch.setattr(test_web_t3.t3, "LIST_LIMIT", 1)
    activity = lambda: json.dumps(bridge.call("GET", "/api/activity")[1])  # noqa: E731 - asked twice
    # with registered HQs, an unrecorded run hides too, until it is finished history
    put(common, {f"worktrees/9/jflow/9/{LOG}": STOP, f"jflow/7/{ALONE}": THEIRS, f"jflow/6/{LOG}": STOP})
    host(bridge.root.parent.parent, retired_scopes=[], paths={"acme/inst": str(bridge.root)})
    chats = lambda: [c["title"] for c in bridge.call("GET", "/api/state")[1]["chats"]]  # noqa: E731 - polled below
    with locked(common / "worktrees/9/jflow", 0o111):  # hq cannot tell whose run a thread in the checkout is of
        bridge.start("--t3-url", stub.url)
        time.sleep(5 * test_web_t3.TEST_LIST_POLL)
        assert chats() == []
    wait_until(lambda: chats() == ["Our org/demo#3"] and shown(bridge) == {"org/demo#6": "finished"})
    refusals(bridge, *(("/api/threads", {"target": f"org/demo#{n}"}) for n in (6, 9)))
    assert not any(name in activity() for name in ("org/demo#7", "org/demo#9")) and bridge.call("GET", f"/api/chats/{test_web_t3.t3.chat_id('New')}")[0] == 404
    assert [shutil.rmtree(common / run) for run in ("jflow/7", "worktrees/9")]
    wait_until(lambda: len(chats()) == 2 and all(name in activity() for name in ("Old org/demo#9", "New org/demo#7")))
    first = bridge.call("POST", *path)
    assert first[0] == 200 and bridge.call("POST", *path)[1]["threadId"] == first[1]["threadId"]
    calls, real = len(stub.calls), hq.org.enforce_run_owner
    with monkeypatch.context() as m:  # the first look passes, and the one under the `opening` lock must not
        m.setattr(hq.org, "enforce_run_owner", lambda *args, **kw: (real(*args, **kw), put(common, {f"{LIVE}/{ALONE}": THEIRS, f"{LIVE}/{LOG}": STOP}))[0])
        refusals(bridge, path)
    refusals(bridge, path)
    with locked(common / "worktrees/1/jflow", 0o111):
        refusals(bridge, path)
    assert {name for name, _ in stub.calls[calls:]}.isdisjoint({"t3_thread_launch", "link_issue", "t3_thread_send"})
    shutil.rmtree(common / "worktrees/1")
    assert bridge.call("POST", *path)[1]["threadId"] == first[1]["threadId"]
    git(bridge.checkout, "worktree", "add", "-q", "-b", "jflow/1", str(folder := tmp_path / "one"))
    second = bridge.call("POST", *path)[1]  # a run's worktree gets a thread of its own, not the one at the repo's root
    assert second["workspace"] == str(folder) == stub.threads[second["threadId"]]["worktreePath"]
    bridge.checkout.rename(tmp_path / "gone")
    code, out = bridge.call("POST", *path)
    assert code == 400 and "clone" in out["error"]


def test_a_chat_start_looks_again_after_its_github_wait(chats, tmp_path, monkeypatch):
    test_web_chat.link_strict_hq(chats, tmp_path, monkeypatch)
    edit(tmp_path / "hq-org/org.yml", different_vendors=False)
    monkeypatch.setenv("STUB_ACP_REPLY", "Next is org/demo#7.")
    chats.start()
    cid = chats.call("POST", "/api/chats", {"text": "what next?"})[1]["id"]
    [card] = test_web_chat.snapshots(chats.chat_events(cid, finished(1)))
    start, theirs = (f"/api/chats/{cid}/start", {"card": card}), chats.checkout / ".git/jflow/7" / HQ_RECORD
    for file, text, code in ((chats.root / ".hq/repos.yml", "org/demo: /nowhere\n", 400), (theirs, json.dumps(OTHER), 409)):
        put(file.parent, {file.name: text})  # a broken map is no missing checkout
        assert chats.call("POST", *start)[0] == code
        file.unlink()
    with meanwhile(tmp_path / "bin/gh", "labels", theirs, json.dumps(OTHER)):
        refusals(chats, start)
    evs = chats.chat_events(cid, finished(1))
    assert test_web_chat.snapshots(evs)[card]["state"] == "waiting" and "conductor https" not in json.dumps(evs)


def test_prune_keeps_each_record_as_it_is_or_the_worktree(factory, cli, monkeypatch):
    inst, demo, lock = factory["inst"], factory["demo"], hq.worktrees.hold_conduct_lock
    prune = lambda *args: json.loads(cli(inst, "worktrees", "prune", "--json", *args).stdout)  # noqa: E731 - asked often
    git(inst, "init", "-q")
    git(inst, "remote", "add", "origin", "https://github.com/acme/inst.git")
    common, mine, old = demo / ".git", {"factory": "acme/inst"}, {"factory": "acme/inst", "origin_unknown": True}
    runs = {**{n: {ALONE: mine, LOG: STOP} for n in (1, 5, 6, 7, 12, 13)}, 2: {ALONE: mine}, 3: {ALONE: old, LOG: STOP}, 4: {LOG: STOP},
            8: {ALONE: THEIRS, LOG: STOP}, 9: {ALONE: mine, LOG: STOP, f"../10/{ALONE}": mine, f"../10/{LOG}": STOP},
            11: {"release-compatibility.json": "{}"}}
    for n, files in sorted(runs.items()):
        _, folder, _ = test_worktrees._add_jflow_worktree(demo, factory["state_home"], "org/demo", n, commit_file=f"{n}.txt",
                                                          merge_to_origin=True)
        put(folder, files)
    put(common, {f"jflow/5/{ALONE}": {"factory": "acme/studio"}, f"jflow/6/{LOG}": STOP, f"jflow/7/{LOG}": STOP, f"jflow/13/{LOG}": STOP})
    with locked(common / "jflow/6/conductor.jsonl"), locked(common / "jflow/7", 0o500), monkeypatch.context() as m:
        fails(m, Path, "read_text", errno.EIO, lambda path, *_: path in (common / "worktrees/12/jflow/12" / LOG, common / "jflow/13" / LOG))
        before = {f: f.read_bytes() for n in (5, 7, 8, 11, 12, 13) for f in common.glob(f"**/jflow/{n}/*")}
        planned, out = prune("--dry-run"), prune()
        assert {f: f.read_bytes() for f in before} == before
    assert [x["number"] for x in planned["planned"]] == [1, 2, 3, 4, 7, 9, 12, 13]
    assert [x["number"] for x in out["pruned"]] == [1, 2, 3, 4, 9] and [x["number"] for x in out["errors"]] == [7, 12, 13]
    assert all(str(common / f"worktrees/{x['number']}/jflow") in x["error"] and str(common / "jflow") in x["error"] for x in out["errors"])
    why = {x["number"]: x for x in out["skipped"]}
    assert {n: x["reason"] for n, x in why.items()} == {x["number"]: x["reason"] for x in planned["skipped"]} == dict.fromkeys((5, 6, 8, 11), "run_owner")
    assert str(common / "jflow/5") in json.dumps(why[5]) and str(common / "worktrees/5/jflow/5") in json.dumps(why[5])
    assert {n: hq.org.run_owner_status(hq, demo, n, inst, None) for n in (1, 2, 3, 4, 5, 7, 9, 10, 11)} == {
        1: "owned", 2: "owned", 3: "unknown", 4: "unknown", 5: "unreadable", 7: "owned", 9: "owned", 10: "owned", 11: "unknown"}
    assert json.loads((common / "jflow/3" / ALONE).read_text()) == old and not (common / "jflow/4" / ALONE).exists()
    assert (common / "jflow/10" / LOG).read_text() == STOP and not list(common.glob("jflow/*/.*"))
    for mode in (0o111, 0):
        with locked(common / "worktrees/7/jflow", mode):
            out = prune("--dry-run")
            assert out["planned"] == [] and len(out["skipped"]) + len(out["errors"]) == 7
    (file, text), ours = second_clone(inst.parent, inst), (inst / ".hq/repos.yml").read_text()
    with monkeypatch.context() as m:
        m.setattr(hq.worktrees, "hold_conduct_lock", lambda *args: (file.write_text(text), lock(*args))[1])
        assert prune()["pruned"] == [] and (common / "worktrees/7/jflow/7" / LOG).exists()
    file.write_text(ours)
    assert [x["number"] for x in prune()["pruned"]] == [6, 7, 12, 13]


def test_setting_up_one_worktree_keeps_the_record_of_a_moved_one(ws):
    inst, demo = instance(ws, repos=["org/demo"]), target_repo(ws / "work/demo", "org/demo")
    assert conduct(ws, inst, "org/demo#1").returncode == 0
    place, before = ws / "state/hq/worktrees/org/demo/1", kept(ws)
    place.rename(ws / "moved")
    assert conduct(ws, inst, "org/demo#2").returncode == 0
    stops(conduct(ws, inst, "org/demo#1"), str(place), "worktree repair")
    assert kept(ws).items() >= {f: v for f, v in before.items() if "/worktrees/1/" in f}.items()
    git(demo, "worktree", "repair", str(ws / "moved"))
    assert conduct(ws, inst, "org/demo#1").returncode == 0 and str(ws / "moved") in stub_calls(ws)[-1]["argv"]


WAITING = STOP.replace("0,", '2, "reason": "The human decides: private words",')
OPEN_T3, NEW_CHAT = ("POST", "/api/threads/org/demo/1/t3"), ("POST", "/api/chats", {"issue": "org/demo#1", "text": "go"})
SAID = {"type": "assistant_message", "status": "completed", "itemId": "said", "text": "private words"}
EFFECTS = ("t3_project_create", "t3_thread_launch", "link_issue", "t3_thread_send")


@pytest.fixture
def held(bridge, tmp_path, monkeypatch):
    """hq web with a waiting run of org/demo#1 in its worktree, an issue list, and T3 Code. `theirs()` gives the run away."""
    folder, stub = tmp_path / "state/hq/worktrees/org/demo/1", bridge.stub()
    git(bridge.checkout, "worktree", "add", "-q", "-b", "jflow/1", str(folder))
    host(tmp_path, paths={"acme/inst": str(bridge.root)})
    mine, record = {"factory": "acme/inst"}, bridge.checkout / ".git/worktrees/1/jflow/1" / ALONE
    put(record.parent, {ALONE: mine, LOG: WAITING})
    monkeypatch.setattr(test_web_t3.t3, "LIST_LIMIT", 1)  # an older settled thread is past the first page
    monkeypatch.setattr(hq, "open_items", lambda repo: ([{"number": 1, "title": "one", "labels": []}], []))
    monkeypatch.setattr(hq, "open_github_records", lambda *args, **kw: {})
    return SimpleNamespace(web=bridge, stub=stub, folder=folder, record=record, theirs=lambda: put(record.parent, {ALONE: THEIRS}), ours=lambda: put(record.parent, {ALONE: mine}))


@pytest.mark.parametrize("wait, ask", [
    *((name, ask) for name in EFFECTS[:3] for ask in (OPEN_T3, NEW_CHAT)),
    *(("open_items", ("GET", f"/api/{x}&refresh=1")) for x in ("activity?q=", "inbox?everyone=1", "factories/inst/queue?backlog=1"))])
def test_a_run_that_changes_hands_while_hq_web_waits_is_not_shown_or_used(held, monkeypatch, wait, ask):
    s, (owner, real) = held, (hq, hq.open_items) if wait == "open_items" else (held.stub, getattr(held.stub, wait))
    s.web.start("--t3-url", s.stub.url)
    with monkeypatch.context() as m:
        m.setattr(owner, wait, lambda *args: (s.theirs(), real(*args))[1])
        code, out = s.web.call(*ask)
    assert code == (200 if ask[0] == "GET" else 409), out
    assert not any(x in json.dumps(out) for x in ("private words", str(s.folder))), out
    done = EFFECTS[:EFFECTS.index(wait) + 1] if wait in EFFECTS else ()
    assert [x for x in s.stub.names() if x in EFFECTS] == list(done)
    s.ours()  # and now a new chat registers its project while an older listing, without it, is still to answer
    monkeypatch.setattr(test_web_t3.t3.Bridge, "register_project", lambda b, *args, register=test_web_t3.t3.Bridge.register_project: (vars(b).update(_list_projects=lambda: (register(b, *args), [])[1]), b.refresh_projects(b.console), vars(b).pop("_list_projects")))
    code, out = s.web.call(*ask)
    assert (code == 201 and s.web.call("GET", f"/api/chats/{out['id']}")[0] == 200) or (code == 200 and any(x in json.dumps(out) for x in ("private words", str(s.folder)))), out


def test_what_hq_web_keeps_of_a_run_goes_with_its_owner(held, tmp_path, monkeypatch):
    s, web, stub, chat_id, logs = held, held.web, held.stub, test_web_t3.t3.chat_id, []
    stub.seed_project(str(web.checkout), "demo", "p-demo")
    for tid, title, folder in ("old", "org/demo#1", None), ("open", "Unnamed", str(s.folder)), ("other", "org/demo#5", None), ("late", "Plain", None):  # listed newest first, one a page
        stub.seed_thread("p-demo", tid, title=title, settled=tid == "old", worktree_path=folder, run=folder and "r1", items=[SAID])
    web.start("--t3-url", stub.url)
    queue = lambda: json.dumps(web.call("GET", "/api/factories/inst/queue?backlog=1")[1])  # noqa: E731 - asked often
    chats = lambda: [x["id"] for item in web.call("GET", "/api/activity")[1]["items"] for x in item.get("sessions", []) if x["kind"] == "chat"]  # noqa: E731 - as queue
    wait_until(lambda: sorted(chats()) == sorted(map(chat_id, ("old", "open", "other"))))
    assert "private words" in queue() and shown(web) == {"org/demo#1": "waiting"}
    reads = lambda tid: [a["threadId"] for a in stub.args("t3_thread_read")].count(tid)  # noqa: E731 - asked often
    wait_until(lambda: reads("open"))  # its turn goes on in T3 Code
    codes = lambda: [web.call("GET", f"/api/chats/{chat_id(x)}")[0] for x in ("old", "open", "late", "other")]  # noqa: E731 - polled
    empty = target_repo(tmp_path / "far/demo", "org/demo")
    put(s.folder, {".jflow/one/spec.md": "## Proof\n| 1 | secret claim |\n"})
    monkeypatch.setattr(hq, "read_jsonl", lambda path, read=hq.read_jsonl: (logs.append(path), read(path))[1])
    s.theirs()
    wait_until(lambda: shown(web) == {})
    logs.clear()
    assert "private words" not in queue() and logs.count(s.record.parent / LOG) == 0
    for mapped in (None, empty):  # also once the repo is mapped to a clone without a run
        s.ours()
        assert "private words" in queue()
        s.theirs()
        stub.threads["late"].update(title="org/demo#1", updatedAt="2027-01-01T00:00:00Z")  # this one names the issue only now
        put(web.root, {".hq/repos.yml": f"org/demo: {mapped}\n"} if mapped else {})
        assert "private words" not in queue() and chats() == [chat_id("other")]
        wait_until(lambda: shown(web) == {} and codes() == [404, 404, 404, 200])
        assert web.call("POST", f"/api/chats/{chat_id('open')}/messages", {"text": "go"})[0] == 404
        before = reads("open")
        time.sleep(5 * test_web_t3.TEST_POLL)
        assert reads("open") == before and not reads("old") and "t3_thread_send" not in stub.names()
    put(empty / ".git", {f"jflow/1/{ALONE}": {"factory": "acme/inst"}, f"jflow/1/{LOG}": WAITING})
    wait_until(lambda: shown(web) == {"org/demo#1": "waiting"})  # the factory's own run there, without a word from the other checkout's
    with urllib.request.urlopen(f"{web.url}/api/threads/org/demo/1/events", timeout=10) as r:
        card = next(line for line in r if b"ACTIVITY_SNAPSHOT" in line)
    assert b"private words" in card and b"secret" not in card and chats() == [chat_id("other")]


def test_a_chat_shows_only_while_its_worktree_and_its_linked_issue_allow_it(held, monkeypatch):
    web, stub, common, links = held.web, held.stub, held.web.checkout / ".git", ({"issues": ["org/demo#8"]}, {"pull_request": {"url": "https://github.com/org/demo/pull/9", "headRefName": "jflow/8"}})
    plain = [stub.seed_thread(stub.seed_project(str(web.checkout)), settled=old) for old in (True, False)]  # listed last, without an issue or a worktree
    resolve, left = test_web_t3.t3.Bridge.resolve_issue, [*plain]  # while hq web first asks for the issue of each of those, a refresh loses the project
    monkeypatch.setattr(test_web_t3.t3.Bridge, "resolve_issue", lambda b, tid, *args: (tid in left and (left.remove(tid), vars(b).update(matched_projects={})), resolve(b, tid, *args))[1])
    put(web.root, {".hq/repos.yml": f"org/demo: {git(web.checkout, 'remote', 'remove', 'origin') or web.checkout}\n"})  # the map alone says which repo it is
    ids = [test_web_t3.t3.chat_id(stub.seed_thread(stub.seed_project(str(web.checkout)), settled=old, worktree_path=str(held.folder), items=[SAID], **link)) for old in (True, False) for link in links]
    give, edit_all = lambda n, owner: lambda: put(common, {f"jflow/{n}/{ALONE}": owner}), lambda **new: lambda: [t.update(new) for tid, t in stub.threads.items() if tid not in plain]
    prune = lambda: (web.stop(), held.record.parent.rename(common / "jflow/1"), git(web.checkout, "worktree", "remove", "--force", str(held.folder)), web.start("--t3-url", stub.url))  # noqa: E731 - a step below
    for change, code in ((lambda: (held.theirs(), web.start("--t3-url", stub.url)), 404), (lambda: git(held.folder, "switch", "-qc", "x"), 404), (held.ours, 200), (give(8, THEIRS), 404), (give(8, {"factory": "acme/inst"}), 200),
                         (prune, 200), (give(1, THEIRS), 404), (edit_all(worktreePath="/gone/1"), 200), (edit_all(issues=["org/demo#1"], updatedAt="2027-01-01T00:00:00Z"), 404)):
        calls, _ = len(stub.calls), change()
        wait_until(lambda want=(code, "org/demo#8" if code == 200 else None): {(at, c.get("issue")) for at, c in (web.call("GET", f"/api/chats/{x}") for x in ids)} == {want} and all(web.call("GET", f"/api/chats/{test_web_t3.t3.chat_id(x)}")[0] == 200 for x in plain))
        before = calls and len(stub.calls)  # every read since hq web's first start; later, one that was allowed may still end
        assert all(any(x in json.dumps(web.call("GET", f"/api/{page}")[1]) for x in ids) is (code == 200) for page in ("state", "activity"))
        assert code == 404 or "private words" in json.dumps(web.chat_events(ids[0], finished(1)))
        assert code == 200 or {web.call("POST", f"/api/chats/{x}/{act}", {"text": "go"})[0] for x in ids for act in ("messages", "cancel", "close")} <= {404, 409}
        assert code == 200 or {"t3_thread_read", "t3_thread_interrupt", "t3_thread_organize", *EFFECTS}.isdisjoint(name for name, args in stub.calls[before:] if args.get("threadId") not in plain)
