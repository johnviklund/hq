"""hq web on a host with several HQs (#357): it serves the default HQ's factories, and lists any other HQ's read-only
until #358, with no route, gh call, run, signal, vault lookup or T3 Code match reaching them."""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

import hq
import pytest
import test_web
import test_web_t3
import yaml
from test_conduct import HQ, target_repo
from test_hosts import SAFE, listing, org_at, register, studio
from test_org import git, host
from test_vault import FAKE_SECRET_TOOL, confirm_local, hq_cmd
from test_web import finished, wait_until

from hq_web.t3 import chat_id

web = test_web.web  # the running hq web fixture: factory `inst`, a stub conductor and an offline gh
bridge, _bridge_template = test_web_t3.bridge, test_web_t3._bridge_template  # hq web in process, with a T3 Code stub

OTHERS, OURS = "zq-other-org-marker", "zq-our-org-marker"
GH = """import json, os, sys
a = sys.argv[1:]
with open(os.environ["STUB_GH_LOG"], "a") as out:
    out.write(json.dumps(a) + "\\n")
if a[:1] == ["api"] and len(a) > 1 and a[1].startswith("repos/") and a[1].count("/") == 2:
    print(json.dumps({"visibility": "public", "private": False, "default_branch": "main"}))
elif a[:2] == ["issue", "view"]:
    print(json.dumps({"labels": []}))
else:
    sys.exit("gh: offline stub")
"""


def add_org(ws, folder, factories, repo=None, **org):
    """Another HQ, registered under `hqs:`, with its private names and docs marked."""
    path = org_at(ws, folder, factories, repo, vault=["OTHER_ORG_VAULT_NAME"], owners=[OTHERS], **org)
    return path, register(ws, path)


@pytest.fixture
def hosted(web, tmp_path, monkeypatch):
    """`hq:` runs inst, which connects org/demo and acme/shared. HQ B, in `hqs:`, runs Studio, which connects
    acme/shared and hqs/repo, and holds marked data and two runs started from the CLI: hqs/repo#9 waits, #10 is live."""
    bins = tmp_path / "offline-bin"
    (bins / "gh").write_text(f"#!{sys.executable}\n{GH}")
    (bins / "secret-tool").write_text(f"#!{sys.executable}\n{FAKE_SECRET_TOOL}")
    (bins / "secret-tool").chmod(0o755)
    for key, value in {"XDG_CONFIG_HOME": tmp_path / "config", "STUB_GH_LOG": tmp_path / "gh.jsonl",
                       "FAKE_VAULT_STORE": tmp_path / "store.json", "FAKE_VAULT_CALLS": tmp_path / "calls.jsonl"}.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.delenv("GITHUB_REPOSITORY")
    monkeypatch.delenv("HQ_ORG", raising=False)
    cfg = yaml.safe_load((web.root / "hq.yml").read_text())
    (web.root / "hq.yml").write_text(yaml.safe_dump({**cfg, "repos": ["org/demo", "acme/shared"], "hq": "org/hq"}))
    (web.root / "PRODUCT.md").write_text(f"# inst\n\n{OURS}\n")
    ours = org_at(tmp_path, "hq-a", ["org/inst"], "org/hq", jev=True, hosted_agents=True)
    host(tmp_path, hq=str(ours), paths={"org/inst": str(web.root)})
    confirm_local(web.root)  # a folder without a Git repo, whose runs may select HQ_KEY
    for name, repo in (("shared", "acme/shared"), ("repo", "hqs/repo")):
        target_repo(tmp_path / "work" / name, repo)
    other = studio(tmp_path, "studio", "org-b/studio", repos=["acme/shared", "hqs/repo"], gate_label=OTHERS, jev=True, hosted_agents=True,
                   vault=["OTHER_FACTORY_VAULT_NAME"], brain="brain")
    for file in ("PRODUCT.md", "brain/wiki/page.md", "benchmarks/run.json"):
        (other / file).parent.mkdir(parents=True, exist_ok=True)
        (other / file).write_text(f"# {OTHERS}\n\n{OTHERS}\n")
    (other / "brain" / "raw").mkdir()
    path, entry = add_org(tmp_path, "hq-b", ["org-b/studio"], jev=True, hosted_agents=True)
    stub = ["--conductor", str(tmp_path / "stub.py")]
    waits = hq_cmd("conduct", "hqs/repo#9", *stub, cwd=other, env={"STUB_TOOL_TITLE": OTHERS})
    assert waits.returncode == 2, waits.stderr
    live = subprocess.Popen([sys.executable, str(HQ), "conduct", "hqs/repo#10", *stub], cwd=other, start_new_session=True,
                            env={**os.environ, "STUB_SLOW": "1"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wait_until(lambda: web.signals.exists() and "PID" in web.signals.read_text())
    web.ws, web.studio, web.org_b, web.entry = tmp_path, other, path, entry
    web.fid = next(f["id"] for o in listing(tmp_path) if o["id"] == entry["id"] for f in o["factories"])
    (tmp_path / "gh.jsonl").unlink()  # from here on, every call is hq web's
    yield web
    live.terminate()
    live.wait(10)


def lines(path):
    return path.read_text().splitlines() if path.exists() else []


def effects(web):
    """Everything an action could leave behind."""
    trees = sorted(str(p) for p in (web.ws / "state" / "hq" / "worktrees").glob("*/*/*"))
    return {"gh": [c for c in lines(web.ws / "gh.jsonl") if "hqs/" in c or "org-b" in c or "shared" in c], "trees": trees,
            "vault": lines(web.ws / "calls.jsonl"), "signals": lines(web.signals),
            "decisions": [p for f in (web.root, web.studio) for p in lines(f / "scores" / "decisions.jsonl")],
            "config": [(f / "hq.yml").read_bytes() for f in (web.root, web.studio)],
            "logs": sorted((str(p), p.stat().st_size) for p in web.ws.glob("work/*/.git/worktrees/*/jflow/*/*.jsonl"))}


def test_no_action_reaches_another_hqs_factory(hosted):  # row 5
    web = hosted
    # hq web itself: --root in another HQ's factory stops before it serves, unless --hq names that HQ.
    r = hq_cmd("--root", str(web.studio), "web", "--port", "0", "--no-open", cwd=web.ws)
    assert r.returncode != 0 and "does not serve" in r.stderr and "serving http" not in r.stdout

    web.start("--factory", str(web.studio))
    before = effects(web)
    fid, run = web.fid, "/api/threads/hqs/repo/"
    for named in ({}, {"factory": fid}, {"factory": "studio"}):
        for path, body in [("/api/threads", {"target": "hqs/repo#11"}), ("/api/threads", {"target": "acme/shared#7"}),
                           ("/api/chats", {"issue": "hqs/repo#11"}), (f"{run}9/answer", {"answer": "yes"}),
                           ("/api/threads", {"target": "hqs/repo#9"}), (f"{run}10/cancel", {}), (f"{run}9/t3", {}),
                           ("/api/threads/acme/shared/7/t3", {}), ("/api/threads/acme/shared/7/answer", {"answer": "yes"}),
                           ("/api/threads/acme/shared/7/cancel", {})]:
            code, got = web.call("POST", path, {**body, **named})
            assert code in (400, 403, 404, 409) and OTHERS not in json.dumps(got), (path, named, code, got)
    assert web.call("POST", "/api/chats", {"factory": fid, "text": "hello"})[0] in (400, 404)
    for kind in ("config", "proposals", "dreaming", "workflows"):
        for name in (fid, "studio"):
            code, _ = web.call("POST", f"/api/factories/{name}/{kind}", {"edits": [], "action": "run", "enabled": True})
            assert code in (400, 403, 404), (kind, code)
    assert effects(web) == before

    # The verified factory works as before: named in the shared repo, bare in its own, from the web and the CLI.
    code, got = web.call("POST", "/api/threads", {"target": "acme/shared#7", "factory": "inst"})
    assert code == 202 and got["factory"] == "inst", got
    wait_until(lambda: any(t["id"] == "acme/shared#7" and t["status"] == "waiting"
                           for t in web.call("GET", "/api/state")[1]["threads"]))
    assert web.call("GET", "/api/threads/acme/shared/7")[0] == 404
    assert web.call("GET", "/api/threads/acme/shared/7?factory=inst")[1]["status"] == "waiting"
    assert web.call("POST", "/api/threads/acme/shared/7/answer?factory=inst", {"answer": "yes"})[0] == 202
    assert web.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202
    web.events("org/demo#7", finished(1))
    assert web.call("POST", "/api/threads/org/demo/7/answer", {"answer": "yes"})[0] == 202
    r = hq_cmd("conduct", "acme/shared#8", "--conductor", str(web.ws / "stub.py"), cwd=web.root)
    assert r.returncode == 2, r.stderr

    # Studio's own run in the shared repo stays hidden, and nothing here can continue it.
    r = hq_cmd("conduct", "acme/shared#12", "--conductor", str(web.ws / "stub.py"), cwd=web.studio)
    assert r.returncode == 2, r.stderr
    before = effects(web)
    code, got = web.call("POST", "/api/threads", {"target": "acme/shared#12", "factory": "inst"})
    assert code == 409 and "another factory" in got["error"] and effects(web) == before
    shown = {t["id"] for t in web.call("GET", "/api/state")[1]["threads"]}
    assert "acme/shared#7" in shown and not shown & {"acme/shared#12", "hqs/repo#9", "hqs/repo#10"}


def test_a_factory_two_hqs_claim_starts_nothing(hosted):  # row 5
    web = hosted
    add_org(web.ws, "hq-c", ["org-c/app"])
    data = yaml.safe_load((web.ws / "work" / "hq-c" / "org.yml").read_text())
    (web.ws / "work" / "hq-c" / "org.yml").write_text(yaml.safe_dump({**data, "factories": ["org-b/studio"]}))
    before = effects(web)
    r = hq_cmd("conduct", "hqs/repo#13", "--conductor", str(web.ws / "stub.py"), cwd=web.studio)
    assert r.returncode == 1 and "more than one HQ" in r.stderr and effects(web) == before


def raw(web, path):
    """Status and the first bytes: an event stream never ends, so a second of it is enough to look for a marker."""
    try:
        with urllib.request.urlopen(web.url + path, timeout=1 if path.endswith("/events") else 20) as r:
            text = b""
            try:
                while chunk := r.read1(65536):
                    text += chunk
            except TimeoutError:
                pass
            return r.status, text.decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_no_read_shows_another_hqs_data(hosted):  # row 6
    web = hosted
    web.start("--factory", str(web.studio))
    for name in (web.fid, "studio", "studio-2"):
        for view in (*hq_views(), "review-state"):
            code, text = raw(web, f"/api/factories/{name}/{view}")
            assert code == 404 and OTHERS not in text, (name, view, code)
        for path in ("/api/threads/hqs/repo/9", "/api/threads/hqs/repo/9/events", "/api/threads/hqs/repo/10"):
            for query in ("", f"?factory={name}"):
                assert raw(web, path + query)[0] == 404
        assert raw(web, f"/api/activity?factory={name}")[0] == 404
    assert raw(web, "/api/chats/chat_0a")[0] == raw(web, "/api/chats/chat_0a/events")[0] == 404
    for path in ("/api/state", "/api/activity", f"/api/activity?q={OTHERS}", "/api/activity?q=hqs", "/api/issues",
                 "/api/inbox", "/api/inbox?everyone=1", "/api/settings",
                 *(f"/api/factories/inst/{v}" for v in hq_views())):
        code, text = raw(web, path)
        assert code == 200, (path, text)
        seen = text.replace(f"q={OTHERS}", "")
        assert not [m for m in (OTHERS, "OTHER_ORG_VAULT", "OTHER_FACTORY_VAULT", "hqs/repo") if m in seen], path
    assert OURS in raw(web, "/api/factories/inst/overview")[1]
    assert json.loads(raw(web, f"/api/activity?q={OTHERS}")[1])["total"] == 0
    assert not [c for c in lines(web.ws / "gh.jsonl") if "hqs/repo" in c or "org-b/" in c]

    settings = web.call("GET", "/api/settings")[1]
    ours, theirs = settings["hqs"]
    assert ours["default"] and not theirs["default"] and {*theirs} == SAFE
    assert theirs["factories"] == [{"id": web.fid, "name": "Studio", "repo": "org-b/studio", "path": str(web.studio),
                                    "status": "ok", "reason": None}]
    assert [f["id"] for f in web.call("GET", "/api/state")[1]["factories"]] == ["inst"]
    assert [x["entry"] for x in settings["skipped"]] == ["org-b/studio"]


def hq_views():
    from hq_web.views import VIEWS
    return VIEWS


def test_ids_stay_put_and_a_short_name_never_moves_to_another_factory(web, tmp_path, monkeypatch):  # rows 1 and 6
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("GITHUB_REPOSITORY")
    ours = studio(tmp_path, "mine", "org-a/studio")
    monkeypatch.setenv("HQ_ROOT", str(ours))
    a = org_at(tmp_path, "hq-a", ["org-a/studio"])
    host(tmp_path, hq=str(a))
    register(tmp_path, a, "--id", listing(tmp_path)[0]["id"], "--confirm-scope", str(a))
    for name in ("b", "c"):
        studio(tmp_path, f"studio-{name}", f"org-{name}/studio")
        add_org(tmp_path, f"hq-{name}", [f"org-{name}/studio"])

    def start():
        web.start()
        return {o["id"]: [f["id"] for f in o["factories"]] for o in web.call("GET", "/api/settings")[1]["hqs"]}

    first = start()
    assert first == {o["id"]: [f["id"] for f in o["factories"]] for o in listing(tmp_path)} and len(first) == 3
    assert [f["id"] for f in web.call("GET", "/api/state")[1]["factories"]] == ["studio"]
    canonical = first[next(iter(first))][0]
    assert raw(web, "/api/factories/studio/setup")[0] == raw(web, f"/api/factories/{canonical}/setup")[0] == 200
    assert raw(web, "/api/factories/studio-2/setup")[0] == 404

    # While it runs: unregistering an HQ and taking the default one out of `hq:` both take effect at once.
    gone = next(o for o in listing(tmp_path) if o["path"].endswith("hq-b"))["id"]
    assert hq_cmd("org", "unregister", gone, cwd=tmp_path).returncode == 0
    file = hq.factories_file()
    data = yaml.safe_load(file.read_text())
    file.write_text(yaml.safe_dump({**{k: v for k, v in data.items() if k != "hq"}, "hqs": data["hqs"][::-1]}))
    assert raw(web, "/api/factories/studio/setup")[0] == raw(web, f"/api/factories/{canonical}/setup")[0] == 404
    assert web.call("GET", "/api/state")[1]["factories"] == []
    left = {o["id"]: [f["id"] for f in o["factories"]] for o in web.call("GET", "/api/settings")[1]["hqs"]}
    assert left == {k: v for k, v in first.items() if k != gone}
    assert raw(web, f"/api/factories/{first[gone][0]}/setup")[0] == 404


def test_reads_stop_while_ownership_cannot_be_read(hosted):  # check-1 defect 1
    web = hosted
    web.start()
    assert web.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202
    web.events("org/demo#7", finished(1))
    file = hq.factories_file()
    good = yaml.safe_load(file.read_text())
    broken = yaml.safe_dump({**good, "hq": str(web.org_b), "hqs": [*good["hqs"], {"id": "unfinished"}]})
    with urllib.request.urlopen(f"{web.url}/api/threads/org/demo/7/events", timeout=10) as stream:
        assert stream.readline().startswith(b"data: ")
        file.write_text(broken)
        for path in ("/api/factories/inst/overview", "/api/threads/org/demo/7", "/api/threads/org/demo/7/events",
                     "/api/issues"):
            code, text = raw(web, path)
            assert code == 503 and OURS not in text, path
        stream.read()  # the open stream ends too, else this times out
    why = {"error": "The host registry, factories.yml, cannot be read or is not valid.", "code": "hq_web_stopped"}
    for path in ("/api/state", "/api/activity", "/api/settings"):
        assert web.call("GET", path) == (503, why), path
    assert web.call("POST", "/api/threads", {"target": "org/demo#8"}) == (503, why)
    file.write_text(yaml.safe_dump(good))
    assert OURS in raw(web, "/api/factories/inst/overview")[1] and web.state("org/demo#7")["status"] == "waiting"


def test_a_standalone_factory_keeps_its_runs_in_a_shared_repo(hosted):  # check-1 defect 2
    web = hosted
    data = yaml.safe_load(hq.factories_file().read_text())
    hq.factories_file().write_text(yaml.safe_dump({"hqs": data["hqs"], "paths": data["paths"]}))  # the name its runs record
    cfg = yaml.safe_load((web.root / "hq.yml").read_text())
    (web.root / "hq.yml").write_text(yaml.safe_dump({k: v for k, v in cfg.items() if k != "hq"}))
    web.start()
    assert web.call("POST", "/api/threads", {"target": "acme/shared#7", "factory": "inst"})[0] == 202
    wait_until(lambda: any(t["status"] == "waiting" for t in web.call("GET", "/api/state")[1]["threads"]))
    web.stop()
    for number, cwd in ((8, web.root), (12, web.studio)):
        r = hq_cmd("conduct", f"acme/shared#{number}", "--conductor", str(web.ws / "stub.py"), cwd=cwd)
        assert r.returncode == 2, r.stderr
    good = (web.studio / "hq.yml").read_text()
    (web.studio / "hq.yml").write_text("repos: [")  # a broken edit there does not open the shared repo (until #365)
    r = hq_cmd("web", "--port", "0", "--no-open", cwd=web.root)
    assert r.returncode == 1 and "studio/hq.yml" in r.stderr and "Traceback" not in r.stderr and not r.stdout
    (web.studio / "hq.yml").write_text(good)
    web.start()
    shown = {t["id"]: t["status"] for t in web.call("GET", "/api/state")[1]["threads"]}
    assert shown == {"acme/shared#7": "waiting", "acme/shared#8": "waiting"}


def test_t3_threads_of_another_hqs_factory_never_attach(bridge, tmp_path, monkeypatch):  # row 5
    monkeypatch.delenv("GITHUB_REPOSITORY")
    work = tmp_path / "work"
    cfg = yaml.safe_load((bridge.root / "hq.yml").read_text())
    (bridge.root / "hq.yml").write_text(yaml.safe_dump({**cfg, "repos": ["org/demo", "acme/shared"]}))
    target_repo(work / "shared", "acme/shared")
    git(bridge.root, "init", "-q", "-b", "main")
    git(bridge.root, "remote", "add", "origin", "https://github.com/org/inst.git")
    other = studio(tmp_path, "studio", "org-b/studio", repos=["acme/shared"])
    host(tmp_path, hq=str(org_at(tmp_path, "hq-a", ["org/inst"], jev=True, hosted_agents=True)))
    add_org(tmp_path, "hq-b", ["org-b/studio"])
    stub = bridge.stub()
    for name, path in {"studio": other, "shared": work / "shared", "demo": bridge.checkout}.items():
        stub.seed_thread(stub.seed_project(str(path), name, f"p-{name}"), f"t-{name}", title=f"{name} thread")
    bridge.start("--t3-url", stub.url)
    test_web_t3.wait_until(lambda: bridge.call("GET", "/api/state")[1]["chats"])
    time.sleep(3 * test_web_t3.TEST_LIST_POLL)
    chats = bridge.call("GET", "/api/state")[1]["chats"]
    assert [c["title"] for c in chats] == ["demo thread"], chats
    for name in ("studio", "shared"):
        assert bridge.call("GET", f"/api/chats/{chat_id(f't-{name}')}")[0] == 404
    assert not [args for _, args in stub.calls if "t-studio" in str(args) or "t-shared" in str(args)]


@pytest.mark.parametrize("started_in", ["hq web", "T3 Code"])
def test_t3_reads_wait_while_ownership_cannot_be_read(bridge, started_in):  # check-2 defect 1
    stub = bridge.stub(mode="waiting")
    bridge.start("--t3-url", stub.url)
    cid = bridge.call("POST", "/api/chats", {"text": "first"})[1]["id"]
    status = lambda: bridge.call("GET", f"/api/chats/{cid}")[1].get("status")  # noqa: E731 - polled below
    asks = lambda: status() == stub.threads["t-1"]["status"] == "waiting"  # noqa: E731 - as status
    test_web_t3.wait_until(asks)
    if started_in == "T3 Code":  # then the chat's watcher follows the turn, not the turn's own thread
        stub.answer()
        test_web_t3.wait_until(lambda: status() == "idle")
        stub.say("second")
        test_web_t3.wait_until(asks)
    file = hq.factories_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("hqs: [{id: unfinished}]")
    assert bridge.call("GET", f"/api/chats/{cid}")[0] == 503
    time.sleep(3 * test_web_t3.TEST_POLL)  # a read under way may end
    before = [name for name, _ in stub.calls]
    time.sleep(10 * test_web_t3.TEST_POLL)
    assert {name for name, _ in stub.calls[len(before):]} <= {"t3_project_list"}
    file.unlink()
    stub.answer()
    test_web_t3.wait_until(lambda: status() == "idle")
    assert "Next is org/demo#7." in json.dumps(bridge.chat_events(cid, finished(1 + (started_in == "T3 Code"))))
