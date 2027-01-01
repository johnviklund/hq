"""A launch that fails puts back all it changed, and one launch of an issue runs at a time on this host (#386)."""
import errno
import json
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

import hq
import pytest
import test_checkouts
import test_conduct
import test_strict_reads
import test_web
import yaml
from test_checkouts import URL, fails, held
from test_conduct import HQ, conduct, instance, stub_calls, target_repo
from test_hosts import studio
from test_org import git
from test_strict_reads import edit, locked, stops
from test_vault import confirm_local
from test_wake import WakeEnv, make_issue, make_spec_comments
from test_web import find_state_file, finished, types, wait_until

ws, box, cli, local = test_conduct.ws, test_checkouts.box, test_strict_reads.cli, test_checkouts.local
web = test_web.web
pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root writes every file")


def kept(ws):
    """Every file a launch may change, by name, so a leftover backup or temporary file counts too: bytes and inode."""
    folders = [ws / "state/hq/vault", ws / "state/hq/policy", *ws.glob("work/*/.git/worktrees/*/jflow")]
    return {str(f): (f.read_bytes(), f.stat().st_ino) for folder in folders for f in folder.rglob("*") if f.is_file()}


def no_process(m, meanwhile=lambda: None):
    """Conductor cannot start, once `meanwhile` has run; every other process can."""
    return fails(m, subprocess, "Popen", errno.ENOMEM, lambda args, *rest: "--events" in args and not meanwhile())


RUN, GRANTS, CEILINGS, ROWS = "work/demo/.git/worktrees/*/jflow/1", "state/hq/vault/runs", "state/hq/policy/runs", "state/hq/vault"
FAULTS = {**{f"{f} unwritable": lambda ws, m, f=f: locked(next(ws.glob(f)), 0o500) for f in (RUN, GRANTS, CEILINGS, ROWS)},
          # The folder's own fsync, which comes after the new file took the old one's place.
          **{f"{f} not synced": lambda ws, m, f=f: fails(m, os, "fsync", errno.EIO, lambda fd: os.path.samestat(
              os.fstat(fd), next(ws.glob(f)).stat())) for f in (RUN, GRANTS, CEILINGS, ROWS)},
          "an earlier grant unreadable": lambda ws, m: locked(next(ws.glob(f"{GRANTS}/*.json")), 0),
          "no process": lambda ws, m: no_process(m),
          "no process, and no second look at a backup": lambda ws, m: (  # so hq must know which ones it made
              fails(m, os, "lstat", errno.EIO, lambda path, *rest: str(path).endswith(".undo")), no_process(m))[1]}


@pytest.fixture
def waiting(local, cli, monkeypatch):
    """org/demo#1 waits for an answer and still has the grant of a launch that was killed. Since then its factory, which was
    confirmed as a local checkout, got a GitHub origin and a stricter data rule. Another confirmed checkout is beside it."""
    box, _, app = local
    (box / "stub.py").write_text(test_conduct.STUB.replace("[--lane L]", "[--policy F] [--lane L]"))
    monkeypatch.setenv("STUB_EXIT", "2")

    def launch(number=1):
        return cli(app, "conduct", f"org/demo#{number}", "--conductor", str(box / "stub.py"))
    assert launch().returncode == 2
    hq.vault.start_run(hq, box / "state/hq/worktrees/org/demo/1",
                       hq.vault.plan(hq, app, hq.org.enforce(hq, app), "org/demo"), hq.hosts.Undo())
    for name in ("other", "third"):
        git(studio(box, name, f"org/{name}"), "remote", "remove", "origin")
    confirm_local(box / "work/other")
    git(app, "remote", "add", "origin", URL)
    edit(app / "hq.yml", jev=False)
    return box, app, launch


@pytest.mark.parametrize("name", FAULTS)
def test_a_failed_launch_leaves_a_waiting_run_as_it_was(waiting, monkeypatch, name):  # row 1
    box, app, launch = waiting
    before = kept(box), held(box)
    assert {f.rsplit("/", 1)[1].split("-")[0] for f in before[0]} > {"ceiling", "policy", "hq", "release", "checkouts.json"}
    with monkeypatch.context() as m, FAULTS[name](box, m):
        stops(launch(), "hq: ")
    assert (kept(box), held(box)) == before and len(stub_calls(box)) == 1
    r = launch()
    assert r.returncode == 2 and len(stub_calls(box)) == 2, r.stderr
    after = kept(box)
    assert [r["path"] for r in hq.checkouts.rows(hq)] == [str(box / "work/other")]
    assert not (app / ".git/hq-local-checkout").exists() and not list((box / GRANTS).iterdir())
    assert set(after) < set(before[0]) and all(after[f] != before[0][f] for f in after if "/ceiling-" in f or "/policy-" in f)


def test_a_failed_first_launch_leaves_nothing_and_loses_no_other_confirmation(waiting, monkeypatch):  # row 1
    box, app, launch = waiting
    before, rows = kept(box), hq.checkouts.rows(hq)
    [refs] = [json.loads(f.read_text())["checkouts"] for f in (box / GRANTS).iterdir()]
    others = []

    def meanwhile():  # another checkout's confirmation, and the check of a run that this one's binds: both wait
        others.extend((pool.submit(confirm_local, box / "work/third"), pool.submit(hq.checkouts.still, hq, refs)))
        assert not wait(others, 0.3, FIRST_COMPLETED).done
    with ThreadPoolExecutor() as pool, monkeypatch.context() as m, no_process(m, meanwhile):
        stops(launch(2), "cannot start conductor: Cannot allocate memory")
    assert others[1].result() == []
    assert hq.checkouts.rows(hq)[:-1] == rows and hq.checkouts.rows(hq)[-1]["path"] == str(box / "work/third")
    after, state = kept(box), str(hq.checkouts.state_file(hq))
    assert {**after, state: 0} == {**before, state: 0} and (app / ".git/hq-local-checkout").exists()
    assert launch(2).returncode == 2


def test_a_failed_launch_brings_back_no_confirmation_that_another_launch_ended(waiting, monkeypatch):  # F-374071cab1b3
    """Launch A has saved the rows without the checkout's when launch B, of another issue, comes to end the same one."""
    box, app, launch = waiting
    b = []

    def b_comes():
        assert str(app) not in [r["path"] for r in hq.checkouts.rows(hq)]
        grants = set((box / GRANTS).iterdir())
        b.append(pool.submit(conduct, box, app, "org/demo#1"))
        wait_until(lambda: b[0].done() or set((box / GRANTS).iterdir()) - grants, 20)  # B's grant is its last step before it
        wait(b, 1)
    with ThreadPoolExecutor() as pool, monkeypatch.context() as m, no_process(m, b_comes):
        stops(launch(2), "cannot start conductor")
    assert b[0].result().returncode == 2 and len(stub_calls(box)) == 2
    git(app, "remote", "remove", "origin")
    stops(launch(), "hq vault confirm-local")
    assert [r["path"] for r in hq.checkouts.rows(hq)] == [str(box / "work/other")]


def test_hq_could_not_put_back_says_where_the_earlier_content_is(tmp_path, monkeypatch):  # row 1
    file = tmp_path / "a.json"
    file.write_text("old")
    with pytest.raises(hq.HqError, match=r"stop; hq could not put back .*its earlier content is in (.*undo)") as e, \
            hq.hosts.undoing("start") as undo:
        undo.keep(file)
        hq.hosts.write_text(file, "new")
        fails(monkeypatch, os, "replace", errno.EIO)
        raise hq.HqError("stop")
    [backup] = tmp_path.glob("*.undo")
    assert str(backup) in str(e.value) and backup.read_text() == "old"


def test_a_launch_by_wake_is_undone_too(tmp_path):  # row 1
    w = WakeEnv(tmp_path, ["org/demo"], {"enabled": True})
    state = w.read_gh_state()
    state["repos"]["org/demo"].update(issues=[make_issue(1, "Go", ["ready-for-agent"])], comments=make_spec_comments(20, "org/demo", 1))
    w.write_gh_state(state)
    (tmp_path / GRANTS).mkdir(parents=True)
    with locked(tmp_path / GRANTS, 0o500):
        r = w.run("wake", "--json")
    assert r.returncode == 1 and "Permission denied" in r.stderr and "Traceback" not in r.stderr, r.stderr
    assert kept(tmp_path) == {} and w.conductor_calls() == []
    w.write_gh_state(state)
    r = w.run("wake", "--json")
    assert r.returncode == 0 and len(w.conductor_calls()) == 1, r.stderr


# ---------------------------------------------------------------- one launch at a time

@pytest.fixture
def clones(web, monkeypatch):
    """The web fixture's factory, a second one that spells the repo Org/Demo, and a second clone of that repo. The stub
    conductor waits at `gate`."""
    ws = web.root.parent.parent
    clone, gate, two = target_repo(ws / "far/work/clone", "Org/Demo"), ws / "gate", instance(ws / "far", repos=["Org/Demo", "org/side"])
    side = target_repo(ws / "far/work/side", "org/side")
    (two / ".hq").mkdir()
    (two / ".hq/repos.yml").write_text(yaml.safe_dump({"Org/Demo": str(clone), "org/side": str(side)}))
    gate.touch()
    monkeypatch.setenv("STUB_GATE", str(gate))
    started = []

    def start(root, target):
        repo = {"demo": clone if root == two else web.checkout, "side": side}[target.split("#")[0].split("/")[1].lower()]
        proc = subprocess.Popen([sys.executable, str(HQ), "conduct", target, "--conductor", str(ws / "stub.py")], cwd=root,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        started.append(proc)
        events = f".git/worktrees/*/jflow/{target.split('#')[1]}/conductor-events.jsonl"
        wait_until(lambda: any("tool_start" in f.read_text() for f in repo.glob(events)) or proc.poll() is not None, 20)
        assert proc.poll() is None, proc.stderr.read()
        return proc
    yield ws, two, clone, gate, start
    gate.unlink(missing_ok=True)
    for proc in started:
        proc.communicate(timeout=20)


def test_only_one_launch_of_an_issue_runs_on_this_host(web, clones):  # row 2
    ws, two, clone, gate, start = clones
    web.start()
    first = start(web.root, "org/demo#1")
    winner = kept(ws)
    assert any("/vault/runs/" in f for f in winner)

    def refused():
        """From the same clone, from another clone of the same factory, by another factory and name, and by hq web."""
        before = kept(ws)
        assert winner.items() <= before.items()
        for root, mapped in ((web.root, None), (web.root, clone), (two, None)):
            if mapped:
                (root / ".hq").mkdir(exist_ok=True)
                (root / ".hq/repos.yml").write_text(f"org/demo: {mapped}\n")
            began = time.monotonic()
            stops(conduct(ws, root, "demo#1"), "is already running")
            assert time.monotonic() - began < 5
        code, body = web.call("POST", "/api/threads", {"target": "org/demo#1"})  # from the second clone
        assert code == 409 and "already running" in body["error"] and body["id"] == "org/demo#1"
        (web.root / ".hq/repos.yml").unlink()
        assert kept(ws) == before
    refused()
    assert not list(clone.glob(".git/worktrees/*"))
    others = [start(two, "Org/Demo#2"), start(two, "org/side#1")]  # another issue, and another repo's same number
    first.send_signal(signal.SIGKILL)
    first.wait()
    refused()  # conductor lives on, and holds the lock
    conductor = json.loads(find_state_file(web.checkout, 1, "conductor.lock").read_text())["pid"]
    gate.unlink()
    wait_until(lambda: not os.path.exists(f"/proc/{conductor}"), 20)
    assert [p.wait(20) for p in others] == [2, 2]
    stops(conduct(ws, two, "Org/Demo#1"), "exists but is not the jflow/1 worktree")  # the first clone's run waits there
    with locked(ws / "state/hq/worktrees/org", 0o300):  # hq cannot look for it
        stops(conduct(ws, two, "Org/Demo#1"), "cannot start Org/Demo#1", "Permission denied")
    assert not list(clone.glob(".git/worktrees/1"))
    assert conduct(ws, web.root, "demo#1").returncode == 2


def test_cancel_frees_the_issue_and_a_lock_hq_cannot_take_refuses(web, clones):  # row 2
    ws, two, clone, gate, _ = clones
    web.start()
    assert web.call("POST", "/api/threads", {"target": "org/demo#3"})[0] == 202
    wait_until(lambda: find_state_file(web.checkout, 3, "conductor.jsonl"), 20)
    stops(conduct(ws, two, "Org/Demo#3"), "is already running")
    assert web.call("POST", "/api/threads/org/demo/3/cancel", {})[0] == 202
    web.events("org/demo#3", finished(1))
    gate.unlink()
    lock = ws / "state/hq/jflow-locks/org/demo"
    assert (lock / "3.lock").read_bytes() == b""
    (lock / "4.lock").mkdir()
    before = kept(ws)
    stops(conduct(ws, two, "Org/Demo#4"), "cannot take the launch lock", "Is a directory")
    code, body = web.call("POST", "/api/threads", {"target": "org/demo#4"})
    assert code == 400 and "cannot take the launch lock" in body["error"] and kept(ws) == before
    assert not list(clone.glob(".git/worktrees/*"))
    assert conduct(ws, web.root, "demo#3").returncode == 2


# ---------------------------------------------------------------- hq web

NO_PROCESS = """import errno, os, subprocess, sys
sys.path[:0] = {path!r}
import hq, pytest, test_checkouts
test_checkouts.fails(pytest.MonkeyPatch(), subprocess, "Popen", errno.ENOMEM,
                     lambda args, *rest: "--events" in args and os.path.exists({flag!r}))
sys.exit(hq.main())
"""


def test_hq_web_shows_no_run_that_did_not_start(web, monkeypatch):  # row 3
    ws = web.root.parent.parent
    flag, grants = ws / "no-process", ws / GRANTS
    (ws / "hq-web.py").write_text(NO_PROCESS.format(path=[str(HQ.parent), os.path.dirname(__file__)], flag=str(flag)))
    monkeypatch.setattr(test_web, "HQ", ws / "hq-web.py")
    grants.mkdir(parents=True)
    web.start()
    for n, (path, body) in enumerate((("/api/threads", {"target": "org/demo#5"}),
                                      ("/api/threads/org/demo/5/answer", {"answer": "yes", "reason": ""}))):
        before = kept(ws)
        with locked(grants, 0o500):
            code, said = web.call("POST", path, body)
        assert code == 400 and "Permission denied" in said["error"] and kept(ws) == before
        flag.touch()
        code, said = web.call("POST", path, body)
        flag.unlink()
        assert (code, said) == (400, {"error": "cannot start conductor: Cannot allocate memory"}) and kept(ws) == before
        shown = [(t["status"], t["active"]) for t in web.call("GET", "/api/state")[1]["threads"] if t["id"] == "org/demo#5"]
        assert shown == [("waiting", False)] * n
        assert web.call("POST", path, body)[0] == 202
        evs = web.events("org/demo#5", finished(n + 1))
        assert types(evs).count("RUN_STARTED") == n + 1  # the page's whole history: neither failure is in it
        assert [e["delta"] for e in evs if e["type"] == "TEXT_MESSAGE_CONTENT"].count("yes") == n
    log = (web.root / "scores/decisions.jsonl").read_text().splitlines()
    assert web.state("org/demo#5")["status"] == "finished" and [json.loads(x)["decision"] for x in log] == ["approve"]
