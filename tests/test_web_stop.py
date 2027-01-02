"""hq web stops as a whole while it cannot read something it serves, lists or depends on (#368, row 6), until #365. A
start fails with the cause. A running server answers 503 with a fixed reason, does nothing, and comes back by itself.
The page's side is `control ui hosts` of the verify-hq skill."""
import argparse
import contextlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

import hq
import pytest
import test_hosts_web
import test_web_t3
import yaml
from test_conduct import HQ
from test_hosts import org_at, studio
from test_hosts_web import OTHERS, effects, hq_views
from test_org import git, host
from test_strict_reads import edit, locked, start_web, stops
from test_vault import hq_cmd
from test_web import finished, wait_until

import hq_web
from hq_web.t3 import chat_id

web, hosted = test_hosts_web.web, test_hosts_web.hosted
bridge, _bridge_template = test_web_t3.bridge, test_web_t3._bridge_template
pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
RAW = "zq-raw-parser-marker"  # in broken files, so neither the file nor a parser's quote of it may reach a browser


# ---------------------------------------------------------------- faults: each is undone at the end of its `with`

@contextlib.contextmanager
def text(file, words):
    """`file` holding `words`, or not there for None."""
    good = file.read_bytes() if file.exists() else None
    file.parent.mkdir(exist_ok=True)
    file.unlink(missing_ok=True) if words is None else file.write_text(words)
    yield
    file.unlink(missing_ok=True) if good is None else file.write_bytes(good)


@contextlib.contextmanager
def gone(path, away):
    """`path` moved to `away`, out of the reach of a search beside the HQ."""
    path.rename(away)
    yield
    away.rename(path)


@contextlib.contextmanager
def loop(path, away):
    """A symlink to itself in `path`'s place."""
    with gone(path, away):
        path.symlink_to(path)
        yield
        path.unlink()


@contextlib.contextmanager
def out_of_reach(file, vault):
    """`file` as a symlink into a folder that hq may not open."""
    vault.mkdir()
    file.rename(vault / file.name)
    file.symlink_to(vault / file.name)
    with locked(vault):
        yield
    file.unlink()
    (vault / file.name).rename(file)
    vault.rmdir()


@contextlib.contextmanager
def both(*faults):
    with contextlib.ExitStack() as stack:
        for f in faults:
            stack.enter_context(f)
        yield


def changed(file, **keys):
    return text(file, yaml.safe_dump({**yaml.safe_load(file.read_text()), **keys}))


@contextlib.contextmanager
def stray_loop(w, name="stray"):
    link = w.ws / "work" / name
    link.symlink_to(link)
    yield
    link.unlink()


def mapped(w, path, repo="org-b/studio"):
    data = yaml.safe_load(hq.factories_file().read_text())
    return changed(hq.factories_file(), paths={**data["paths"], repo: str(path)})


REGISTRY = "The host registry, factories.yml, cannot be read or is not valid."
SELECTED = "The HQ that this host selects cannot be read or is not valid."
OTHER_HQ = "HQ {b} cannot be read, or is not as it was registered."
OTHER_FACTORY = "A factory of HQ {b} is missing on this host, or cannot be read."
TWICE = "{} is in more than one factory: inst, inst2. A repo belongs to one factory, so remove it"
CONFIG = "Factory {name}: its hq.yml is missing, cannot be read or is not valid."

# What breaks, by the part of hq web that reads it: (the fault, the browser's reason, what the terminal names).
FAULTS = {
    "the registry and the HQs": {
        "registry folder locked": (lambda w: locked(hq.factories_file().parent), REGISTRY, "factories.yml"),
        "registry not YAML": (lambda w: text(hq.factories_file(), f"{RAW}: ["), REGISTRY, "factories.yml"),
        "our org.yml": (lambda w: text(w.org_a / "org.yml", f"{RAW}: ["), SELECTED, "hq-a/org.yml"),
        "their org.yml locked": (lambda w: locked(w.org_b / "org.yml"), OTHER_HQ, "hq-b/org.yml"),
        "their org.yml has no real date": (lambda w: text(w.org_b / "org.yml", (w.org_b / "org.yml").read_text().replace(
            "name: hq-b", "name: 2026-02-31")), OTHER_HQ, "hq-b"),
        "their org.yml repeats a key": (lambda w: text(w.org_b / "org.yml", (w.org_b / "org.yml").read_text()
                                                       + f"docs: [{RAW}.md]\n"), OTHER_HQ, "hq-b"),
        "their org.yml out of reach": (lambda w: out_of_reach(w.org_b / "org.yml", w.ws / "deep"), OTHER_HQ, "hq-b/org.yml"),
        "their doc is a loop": (lambda w: loop(w.org_b / "docs" / "BRAND.md", w.ws / "away"), OTHER_HQ, "docs/BRAND.md"),
        "their doc locked": (lambda w: locked(w.org_b / "docs" / "BRAND.md"), OTHER_HQ, "docs/BRAND.md cannot be read"),
        "their doc folder locked": (lambda w: locked(w.org_b / "docs"), OTHER_HQ, "docs/BRAND.md"),
        "their checkout is gone": (lambda w: gone(w.org_b, w.ws / "away"), OTHER_HQ, "hq-b"),
        "their checkout is a loop": (lambda w: loop(w.org_b, w.ws / "away"), OTHER_HQ, "hq-b"),
    },
    "their factory": {
        "missing": (lambda w: gone(w.studio, w.ws / "away"), OTHER_FACTORY, "org-b/studio"),
        "missing, with a locked sibling": (lambda w: both(gone(w.studio, w.ws / "away"), locked(w.sibling)),
                                           OTHER_FACTORY, "org-b/studio"),
        "missing, and ours locked": (lambda w: both(gone(w.studio, w.ws / "away"), locked(w.two / "hq.yml")),
                                     OTHER_FACTORY, "org-b/studio"),
        "another was never cloned": (lambda w: both(changed(w.org_b / "org.yml", factories=["org-b/studio", "org-b/new"]),
                                                    stray_loop(w)), OTHER_FACTORY, "org-b/new"),
        "hq.yml out of reach": (lambda w: out_of_reach(w.studio / "hq.yml", w.ws / "deep"), OTHER_FACTORY, "studio/hq.yml"),
        "hq.yml repeats repos": (lambda w: text(w.studio / "hq.yml", (w.studio / "hq.yml").read_text()
                                                + f"repos: [{RAW}/app]\n"), OTHER_FACTORY, "studio/hq.yml"),
        "hq.yml has a bad repo": (lambda w: changed(w.studio / "hq.yml", repos=["acme/shared/", "hqs/repo"]),
                                  OTHER_FACTORY, "studio/hq.yml"),
        "hq.yml not YAML": (lambda w: text(w.studio / "hq.yml", f"{RAW}: ["), OTHER_FACTORY, "studio/hq.yml"),
        "mapped to a loop": (lambda w: both(gone(w.studio, w.ws / "away"), mapped(w, w.ws / "work" / "round"),
                                            stray_loop(w, "round")), OTHER_FACTORY, "work/round"),
    },
    "our factories": {
        "inst broken beside inst2": (lambda w: text(w.root / "hq.yml", f"{RAW}: ["), CONFIG.format(name="inst"), "inst/hq.yml"),
        "inst2 connects inst's repo": (lambda w: changed(w.two / "hq.yml", repos=["Org/Demo"]), TWICE.format("org/demo"), "inst2/hq.yml"),
        "inst2 connects inst itself": (lambda w: changed(w.two / "hq.yml", repos=["org/inst"]), TWICE.format("org/inst"), "inst2/hq.yml"),
        "inst2 hq.yml locked": (lambda w: locked(w.two / "hq.yml"), "Factory inst2: ", "inst2/hq.yml"),
        "inst2 lost its hq.yml": (lambda w: text(w.two / "hq.yml", None), "Factory inst2: ", "inst2"),
        "inst2 is gone": (lambda w: gone(w.two, w.ws / "away"), "Factory inst2: ", "inst2"),
        "inst2 is a loop": (lambda w: loop(w.two, w.ws / "away"), "Factory inst2: ", "inst2"),
        "inst2 looks like a legacy checkout": (lambda w: both(
            text(w.two / "hq.yml", None), text(w.two / "routing.yml", "x: 1"), text(w.two / "learnings" / "a.md", "")),
            "Factory inst2: ", "inst2"),
        "inst2 mapped, its git config locked": (lambda w: both(mapped(w, w.two, "org/inst2"), locked(w.two / ".git" / "config")),
                                                "Factory inst2: ", "inst2"),
        "inst2 git config locked": (lambda w: locked(w.two / ".git" / "config"), "Factory inst2: ", "inst2"),
        ".hq/repos.yml": (lambda w: text(w.root / ".hq" / "repos.yml", f"{RAW}: ["),
                          "Factory inst: its .hq/repos.yml cannot be read or is not valid.", "inst/.hq/repos.yml"),
        ".hq locked": (lambda w: locked(w.two / ".hq"),
                       "Factory inst2: its .hq/repos.yml cannot be read or is not valid.", "inst2/.hq/repos.yml"),
        "roster.yml": (lambda w: text(w.root / "roster.yml", f"{RAW}: ["),
                       "Factory inst: its roster.yml or .jflow/config.json cannot be read or is not valid.", "inst/roster.yml"),
        "a seat that is no map": (lambda w: text(w.root / "roster.yml", "seats: {build: me}"),
                                  "Factory inst: its roster.yml or .jflow/config.json cannot be read or is not valid.",
                                  "inst/roster.yml"),
        ".jflow/config.json": (lambda w: text(w.root / ".jflow" / "config.json", f'{{"{RAW}": NaN}}'),
                               "Factory inst: its roster.yml or .jflow/config.json cannot be read or is not valid.",
                               "inst/.jflow/config.json"),
    },
}
# At start, a listed factory that is not here is skipped.
ONLY_LIVE = {"inst2 lost its hq.yml", "inst2 is gone", "inst2 looks like a legacy checkout"}



# ---------------------------------------------------------------- a host with two HQs

@pytest.fixture
def two_hqs(hosted, monkeypatch):
    """`hosted`, whose HQ A also lists inst2, a factory never cloned and one with an empty folder. HQ B's Studio has two
    runs in acme/shared, which inst connects too: #12 waits and #13 is live. An unrelated locked folder sits beside them."""
    w = hosted
    w.org_a = w.ws / "work" / "hq-a"
    w.two = studio(w.ws, "inst2", "org/inst2", "inst2", hq="org/hq", jev=True)
    (w.two / ".hq").mkdir()
    edit(w.org_a / "org.yml", factories=["org/inst", "org/inst2", "org/never", "org/empty"])
    (w.ws / "empty").mkdir()
    edit(hq.factories_file(), paths={"org/inst": str(w.root), "org/empty": str(w.ws / "empty")})
    (w.org_b / "docs").mkdir()
    (w.org_b / "docs" / "BRAND.md").write_text(f"{OTHERS}\n")
    edit(w.org_b / "org.yml", docs=["docs/BRAND.md"])
    w.sibling = w.ws / "work" / "aaa"
    w.sibling.mkdir()
    stub = ["--conductor", str(w.ws / "stub.py")]
    r = hq_cmd("conduct", "acme/shared#12", *stub, cwd=w.studio, env={"STUB_TOOL_TITLE": OTHERS})
    assert r.returncode == 2, r.stderr
    w.gate = w.ws / "gate"
    monkeypatch.setenv("STUB_GATE", str(w.gate))
    with live_run(w, "acme/shared#13", stub):
        yield w


@contextlib.contextmanager
def live_run(w, target, stub):
    """A run started outside hq web, live until the end however long that takes."""
    hold = w.ws / "studio-gate"
    hold.touch()
    proc = subprocess.Popen([sys.executable, str(HQ), "conduct", target, *stub], cwd=w.studio, start_new_session=True,
                            env={**os.environ, "STUB_GATE": str(hold)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_until(lambda: list(w.ws.glob("work/shared/.git/worktrees/*/jflow/13/conductor.jsonl")))
        yield
        assert proc.poll() is None  # no stop of hq web reached it
    finally:
        proc.terminate()
        proc.wait(10)


def ask(w, path, **headers):
    """Status, headers and text of a GET."""
    try:
        with urllib.request.urlopen(urllib.request.Request(w.url + path, headers=headers), timeout=10) as r:
            return r.status, r.headers, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read().decode()


def printed(w):
    """What the server has written to its terminal since the last call."""
    fd, out = w.proc.stderr.fileno(), b""
    os.set_blocking(fd, False)
    with contextlib.suppress(BlockingIOError):
        while chunk := os.read(fd, 65536):
            out += chunk
    return out.decode()


def healthy(w, last="running"):
    """HQ A's two factories are served, its two absent ones skipped, and HQ B's runs in acme/shared neither shown nor
    reachable."""
    code, state = w.call("GET", "/api/state")
    assert code == 200 and [f["id"] for f in state["factories"]] == ["inst", "inst2"]
    assert {t["id"]: t["status"] for t in state["threads"]} == {"org/demo#7": "waiting", "acme/shared#20": last}
    skipped = {x["entry"] for x in w.call("GET", "/api/settings")[1]["skipped"]}
    assert skipped == {"org/never", "org/empty"}
    for number in (12, 13):
        run = f"/api/threads/acme/shared/{number}"
        code, got = w.call("GET", f"{run}?factory=inst")
        assert code == 200 and got["status"] == "new" and OTHERS not in json.dumps(got)
        assert w.call("POST", f"{run}/answer?factory=inst", {"answer": "yes"})[0] == 409
        assert w.call("POST", f"{run}/cancel?factory=inst", {})[0] == 409


def untouched(w):
    """What no refused action may change: runs and their logs, the vault, settings, branches and signals."""
    trail = effects(w)
    assert not [c for c in trail.pop("gh") if "hqs/" in c or "org-b" in c]
    trail["logs"] = [x for x in trail["logs"] if "/jflow/10/" not in x[0]]  # `hosted` starts it, and it ends after a minute
    return trail, git(w.two, "for-each-ref")


GETS = ["/api/state", "/api/activity", "/api/issues", "/api/inbox", "/api/settings", "/api/t3/callback?code=x&state=y",
        *(f"/api/factories/inst/{view}" for view in (*hq_views(), "review-state")), "/api/threads/org/demo/7",
        "/api/threads/org/demo/7/events", "/api/threads/acme/shared/12?factory=inst", "/api/chats/chat_0a",
        "/api/chats/chat_0a/events"]
POSTS = [("/api/threads", {"target": "org/demo#8"}), ("/api/threads/org/demo/7/answer", {"answer": "yes"}),
         ("/api/threads/acme/shared/20/cancel", {}), ("/api/threads/org/demo/7/t3", {}),
         ("/api/chats", {"factory": "inst", "text": "hello"}),
         *((f"/api/chats/chat_0a/{do}", {"text": "x"})
           for do in ("messages", "cancel", "close", "start", "permissions", "permission")),
         ("/api/factories/inst2/config", {"edits": {"hq.yml": {"gate_label": "x"}}, "mode": "pr"}),
         ("/api/factories/inst2/proposals", {}), ("/api/factories/inst2/dreaming", {}), ("/api/factories/inst2/workflows", {}),
         ("/api/settings/permissions", {"mode": "ask"}), ("/api/t3/login", {}), ("/api/t3/logout", {})]


@pytest.mark.parametrize("part", FAULTS)
def test_any_fault_stops_all_of_hq_web_until_it_is_repaired(two_hqs, part):
    w = two_hqs
    w.start()
    assert w.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202
    w.events("org/demo#7", finished(1))
    w.gate.touch()  # from here on, a run stays live
    assert w.call("POST", "/api/threads", {"target": "acme/shared#20", "factory": "inst"})[0] == 202
    wait_until(lambda: len(list(w.ws.glob("work/shared/.git/worktrees/*/jflow/20/conductor.jsonl"))) == 1)
    healthy(w)
    before = untouched(w)
    printed(w)

    for n, (name, (fault, reason, detail)) in enumerate(FAULTS[part].items()):
        etag = ask(w, "/api/state")[1]["ETag"]
        stream = urllib.request.urlopen(f"{w.url}/api/threads/org/demo/7/events", timeout=10) if n == 0 else None
        with fault(w):
            # The first request after the change is a plain poll, which has the page's ETag.
            code, _, body = ask(w, "/api/state", **{"If-None-Match": etag})
            assert code == 503, (name, code)
            why = json.loads(body)
            assert why["code"] == "hq_web_stopped" and set(why) == {"code", "error"}, name
            assert why["error"].startswith(reason.format(b=w.entry["id"])), (name, why)
            assert not [x for x in (str(w.ws), RAW, OTHERS, "org.yml", "Error", "line ") if x in body], (name, why)
            if stream:
                with stream:
                    stream.read()  # it ends, else this times out
                for path in GETS:
                    assert ask(w, path, **{"If-None-Match": etag})[::2] == (503, body), path
                for path, sent in POSTS:
                    assert w.call("POST", path, sent) == (503, why), path
                assert ask(w, "/")[0] == 200 and "<title>" in ask(w, "/")[2]
                assert ask(w, "/api/state", Host="evil.example")[0] == 403
                assert w.call("POST", "/api/threads", {}, {"Origin": "http://evil.example"})[0] == 403
                assert w.call("POST", "/api/threads", {}, {"Content-Type": "text/plain"})[0] == 415
            else:
                assert w.call("POST", "/api/threads", {"target": "org/demo#8"}) == (503, why), name
        assert ask(w, "/api/state", **{"If-None-Match": etag})[0] in (200, 304), name
        told = printed(w)
        assert detail in told and "Traceback" not in told, (name, told)
    healthy(w)
    assert untouched(w) == before  # and SIGTERM reached no conductor, hq web's own nor Studio's
    w.stop()
    w.gate.unlink()

    for name, (fault, _, detail) in FAULTS[part].items():
        if name not in ONLY_LIVE:
            with fault(w):
                r = start_web(w.root, "--conductor", str(w.ws / "stub.py"))
                assert r, name
                stops(r, detail)
                assert not r.stdout, name
    w.start()
    healthy(w, "cancelled")


def test_an_unrelated_sibling_never_stops_hq_web(two_hqs):
    w = two_hqs
    with locked(w.sibling), stray_loop(w):
        w.start()
        assert [f["id"] for f in w.call("GET", "/api/state")[1]["factories"]] == ["inst", "inst2"]


def test_a_factory_flag_or_root_hq_cannot_read_stops_the_start(two_hqs):
    w = two_hqs
    (w.ws / "self").symlink_to(w.ws / "self")
    stops(start_web(w.root, "--factory", str(w.ws / "self")), "self")
    for bad in (w.ws / "self", w.ws / "nowhere", w.ws / "empty"):
        r = hq_cmd("--root", str(bad), "web", "--port", "0", "--no-open", cwd=w.ws)
        stops(r, bad.name)


def test_the_only_hq_breaking_stops_hq_web_too(web, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    a = org_at(tmp_path, "hq-a", ["org/inst", "org/inst2"], "org/hq", jev=True, hosted_agents=True)
    studio(tmp_path, "inst2", "org/inst2", "inst2", repos=["org/two"], jev=True)
    host(tmp_path, hq=str(a), paths={"org/inst": str(web.root)})
    web.start()
    assert [f["id"] for f in web.call("GET", "/api/state")[1]["factories"]] == ["inst", "inst2"]
    with text(a / "org.yml", f"{RAW}: ["):
        assert web.call("GET", "/api/state") == (503, {"error": SELECTED, "code": "hq_web_stopped"})
        stops(start_web(web.root), "hq-a/org.yml")
    assert web.call("GET", "/api/state")[0] == 200


def test_a_legacy_checkout_is_served_until_a_broken_hq_yml_appears(web, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    old = tmp_path / "work" / "old"
    (old / "learnings").mkdir(parents=True)
    (old / "routing.yml").write_text("routes: []\n")
    monkeypatch.setenv("HQ_ROOT", str(old))
    web.start()
    served = lambda: [f["id"] for f in web.call("GET", "/api/state")[1]["factories"]]  # noqa: E731 - read twice
    assert served() == ["old"]
    with text(old / "hq.yml", f"{RAW}: ["):
        assert web.call("GET", "/api/state") == (503, {"error": CONFIG.format(name="old"), "code": "hq_web_stopped"})
    assert served() == ["old"]
    with locked(old / "routing.yml"):
        assert web.call("GET", "/api/state") == (503, {
            "error": "Factory old: its routing.yml cannot be read or is not valid.", "code": "hq_web_stopped"})
        stops(start_web(old), "old/routing.yml", "Permission denied")
    assert served() == ["old"]
    with text(old / "routing.yml", None):  # no longer a legacy checkout, and no factory either
        assert web.call("GET", "/api/state")[0] == 503


def test_an_open_stream_checks_for_itself(bridge, monkeypatch):
    monkeypatch.setattr(hq_web, "POLL", 60)  # so no background loop does it
    monkeypatch.setattr(hq_web.t3, "LIST_POLL", 60)
    bridge.start("--t3-url", bridge.stub(mode="waiting").url)
    cid = bridge.call("POST", "/api/chats", {"text": "first"})[1]["id"]
    test_web_t3.wait_until(lambda: bridge.call("GET", f"/api/chats/{cid}")[1].get("status") == "waiting")
    with urllib.request.urlopen(f"{bridge.url}/api/chats/{cid}/events", timeout=5) as stream:
        assert stream.readline().startswith(b"data: ")
        time.sleep(3 * test_web_t3.TEST_GONE)
        with text(bridge.root / "hq.yml", f"{RAW}: ["):
            ends = time.monotonic() + 5
            while stream.readline():  # keep-alives, until it ends
                assert time.monotonic() < ends


def test_a_stop_ends_chat_streams_and_t3_code_reads(bridge):
    stub = bridge.stub(mode="waiting")
    pid = stub.seed_project(str(bridge.root.resolve()), "inst", "p-inst")
    stub.seed_thread(pid, "t-old", title="old thread", status="completed", settled=True, settled_at="2026-12-01T10:00:00Z",
                     turns=1)
    bridge.start("--t3-url", stub.url)
    cid, old = bridge.call("POST", "/api/chats", {"text": "first"})[1]["id"], f"/api/chats/{chat_id('t-old')}"
    test_web_t3.wait_until(lambda: bridge.call("GET", f"/api/chats/{cid}")[1].get("status") == "waiting")
    test_web_t3.wait_until(lambda: chat_id("t-old") in json.dumps(bridge.call("GET", "/api/activity")[1]))
    with urllib.request.urlopen(f"{bridge.url}/api/chats/{cid}/events", timeout=10) as stream, \
            text(bridge.root / "hq.yml", f"{RAW}: ["):
        assert bridge.call("GET", old)[0] == 503
        stream.read()  # it ends, else this times out
        time.sleep(3 * test_web_t3.TEST_LIST_POLL)  # a read under way may end
        reads = len(stub.calls)
        for _ in range(3):
            assert bridge.call("GET", old) == bridge.call("GET", f"/api/chats/{cid}") == (
                503, {"error": CONFIG.format(name="inst"), "code": "hq_web_stopped"})
            time.sleep(3 * test_web_t3.TEST_LIST_POLL)
        assert len(stub.calls) == reads
    assert bridge.call("GET", old)[0] == 200


def test_a_file_that_breaks_during_a_request_tells_the_browser_nothing_of_it(bridge, monkeypatch, capfd):
    """hq web found everything in order, and then the request itself reads a broken file."""
    bridge.start()
    good, breaks = (bridge.root / "hq.yml").read_text(), True

    def late(console, *_args):
        if breaks:
            (bridge.root / "hq.yml").write_text(f"{RAW}: [")
            return hq.load_instance(bridge.root)
        raise hq.Unreadable(13, "Permission denied", str(bridge.root / RAW))

    monkeypatch.setattr(hq_web.Console, "settings", late)
    monkeypatch.setattr(hq_web.Console, "set_default_permissions", late)
    why = {"error": CONFIG.format(name="inst"), "code": "hq_web_stopped"}
    asks = (("GET", "/api/settings"), ("POST", "/api/settings/permissions", {"mode": "ask"}))
    for ask_it in asks:
        assert bridge.call(*ask_it) == (503, why)
        (bridge.root / "hq.yml").write_text(good)
    breaks = False  # and one that serving.check does not read
    for ask_it in asks:
        code, got = bridge.call(*ask_it)
        assert code == 500 and "settings file cannot be read" in got["error"] and RAW not in json.dumps(got)
    told = capfd.readouterr().err
    assert str(bridge.root / RAW) in told and "Traceback" not in told


def test_a_fault_just_after_discovery_stops_the_start_too(bridge, monkeypatch):
    find = hq_web.chat.discover

    def then_break(*args):
        found = find(*args)
        (bridge.root / "hq.yml").write_text(f"{RAW}: [")
        return found

    monkeypatch.setattr(hq_web.chat, "discover", then_break)
    monkeypatch.setattr(hq_web, "ThreadingHTTPServer", lambda *_: pytest.fail("it serves"))
    a = argparse.Namespace(root=str(bridge.root), port=0, no_open=True, conductor=None, config=None, jflow=None, factory=[],
                           allow_host=[], chat_permissions=None, t3_url=None)
    with pytest.raises(hq.HqError, match="cannot start"):
        hq_web.serve(hq, a)
