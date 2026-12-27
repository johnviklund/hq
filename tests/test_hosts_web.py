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
from test_vault import FAKE_SECRET_TOOL, hq_cmd
from test_web import finished, wait_until

import hq_web
from hq_web.serving import ANY, judge
from hq_web.t3 import chat_id

web = test_web.web  # the running hq web fixture: factory `inst`, a stub conductor and an offline gh
bridge, _bridge_template = test_web_t3.bridge, test_web_t3._bridge_template  # hq web in process, with a T3 Code stub

OTHERS, OURS = "zq-other-org-marker", "zq-our-org-marker"
GH = """import json, os, sys
a = sys.argv[1:]
with open(os.environ["STUB_GH_LOG"], "a") as out:
    out.write(json.dumps(a) + "\\n")
seed = os.environ["STUB_GH_LOG"] + ".seed"  # {endpoint: answer}, from seed_gh
seeded = json.load(open(seed)) if os.path.exists(seed) else {}
path = next((x.split("?")[0] for x in a if x.startswith("repos/")), None)
if path in seeded:
    print(json.dumps([seeded[path]] if "--slurp" in a else seeded[path]))
elif a[:1] == ["api"] and len(a) > 1 and a[1].startswith("repos/") and a[1].count("/") == 2:
    print(json.dumps({"visibility": "public", "private": False, "default_branch": "main"}))
elif a[:2] == ["issue", "view"]:
    print(json.dumps({"labels": []}))
elif a[:1] == ["api"] and any(x.endswith(("/issues", "/pulls")) for x in a):
    print("[[]]" if "--slurp" in a else "[]")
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
    running = []

    def live(target, cwd):
        """A run started from the CLI that holds its lock until the test ends."""
        running.append(subprocess.Popen(
            [sys.executable, str(HQ), "conduct", target, *stub], cwd=cwd, start_new_session=True,
            env={**os.environ, "STUB_SLOW": "1"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        wait_until(lambda: "\n".join(lines(web.signals)).count("PID") == len(running))

    live("hqs/repo#10", other)
    web.live, web.ws, web.studio, web.org_b, web.entry = live, tmp_path, other, path, entry
    web.fid = next(f["id"] for o in listing(tmp_path) if o["id"] == entry["id"] for f in o["factories"])
    (tmp_path / "gh.jsonl").unlink()  # from here on, every call is hq web's
    yield web
    for proc in running:
        proc.terminate()
    for proc in running:
        proc.wait(10)


def lines(path):
    return path.read_text().splitlines() if path.exists() else []


def seed_gh(web, repo, **found):
    """What the stub gh answers for a repo's list endpoints, such as issues=[...]; `tester` may write to it."""
    file = web.ws / "gh.jsonl.seed"
    seeded = json.loads(file.read_text()) if file.exists() else {}
    seeded[f"repos/{repo}/collaborators/tester/permission"] = {"permission": "write"}
    file.write_text(json.dumps({**seeded, **{f"repos/{repo}/{k}": v for k, v in found.items()}}))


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
        with urllib.request.urlopen(web.url + path, timeout=1 if "/events" in path else 20) as r:
            text = b""
            try:
                while chunk := r.read1(65536):
                    text += chunk
            except OSError:  # Python 3.9 raises socket.timeout, which is no TimeoutError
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
            assert code == 404 and OURS not in text, path
        stream.read()  # the open stream ends too, else this times out
    state = web.call("GET", "/api/state")[1]
    assert state["factories"] == state["threads"] == [] and web.call("GET", "/api/activity")[1]["total"] == 0
    assert "hqs entry" in web.call("GET", "/api/settings")[1]["hq"]["warning"]
    code, got = web.call("POST", "/api/threads", {"target": "org/demo#8"})
    assert code == 400 and "hqs entry" in got["error"]
    file.write_text(yaml.safe_dump(good))
    assert OURS in raw(web, "/api/factories/inst/overview")[1] and web.state("org/demo#7")["status"] == "waiting"


def conduct(web, target, cwd):
    r = hq_cmd("conduct", target, "--conductor", str(web.ws / "stub.py"), cwd=cwd)
    assert r.returncode == 2, r.stderr


def run_dir(web, checkout, number):
    [found] = (web.ws / "work" / checkout / ".git" / "worktrees").glob(f"*/jflow/{number}")
    return found


def ids(web):
    return {t["id"] for t in web.call("GET", "/api/state")[1]["threads"]}


def test_another_hqs_run_stays_hidden_when_its_factory_or_hq_is_gone(hosted):  # #365 row 1
    web, shared = hosted, "/api/threads/acme/shared/"
    conduct(web, "acme/shared#12", web.studio)
    web.live("acme/shared#13", web.studio)
    log = run_dir(web, "shared", 12) / "conductor.jsonl"
    log.write_text(log.read_text().replace("approve the approach", OTHERS))

    def nothing_shows():
        before = effects(web)
        for number in (12, 13):
            got = web.call("GET", f"{shared}{number}?factory=inst")[1]
            assert (got["status"], got["question"], got["started_at"], got["updated_at"]) == ("new", None, None, None)
        for path in (f"{shared}12/events?factory=inst", "/api/state", "/api/activity", "/api/inbox?everyone=1",
                     "/api/factories/inst/queue"):
            code, text = raw(web, path)
            assert code == 200 and not [m for m in (OTHERS, "shared#12", "shared#13") if m in text], (path, text)
        assert web.call("GET", f"/api/activity?q={OTHERS}")[1]["total"] == 0
        for path, body in ((f"{shared}12/answer", {"answer": "yes"}), (f"{shared}13/cancel", {}), (f"{shared}12/t3", {}),
                           ("/api/threads", {"target": "acme/shared#12"})):
            for query in ("", "?factory=inst"):
                code, got = web.call("POST", path + query, body)
                assert code in (400, 404, 409) and OTHERS not in json.dumps(got), (path, code, got)
        after = effects(web)
        assert {k: after[k] for k in ("trees", "signals", "logs", "vault")} == \
            {k: before[k] for k in ("trees", "signals", "logs", "vault")}
        assert lines(web.root / "scores" / "decisions.jsonl") == []

    web.start()
    with urllib.request.urlopen(f"{web.url}{shared}12/events?factory=inst", timeout=20) as stream:
        effects_studio, away = web.studio, web.ws / "away"
        away.mkdir()
        web.studio.rename(away / "studio")
        web.studio = away / "studio"  # `effects` reads it there
        nothing_shows()
        web.stop()  # ends the stream, so it can be read whole
        assert OTHERS.encode() not in stream.read()
    web.start()
    nothing_shows()
    web.studio.rename(effects_studio)
    web.studio = effects_studio
    web.org_b.rename(away / "hq-b")
    nothing_shows()
    web.stop()
    web.start()
    nothing_shows()


def test_a_run_with_no_valid_record_is_nobodys(hosted):  # #365 row 3
    web = hosted
    for number in (14, 15, 16):
        conduct(web, f"org/demo#{number}", web.root)
    web.start()
    assert ids(web) == {"org/demo#14", "org/demo#15", "org/demo#16"}
    (run_dir(web, "demo", 14) / "hq-context.json").unlink()
    (run_dir(web, "demo", 15) / "hq-context.json").write_text("{")
    (run_dir(web, "demo", 16) / "hq-standalone.json").write_text('{"factory": "org/inst"}')  # two records
    for _ in range(2):
        before = effects(web)
        for number in (14, 15, 16):
            path = f"/api/threads/org/demo/{number}"
            got = web.call("GET", f"{path}?factory=inst")[1]
            assert (got["status"], got["question"]) == ("new", None)
            for action, body in (("answer", {"answer": "yes"}), ("cancel", {}), ("t3", {})):
                code, _ = web.call("POST", f"{path}/{action}?factory=inst", body)
                assert code == (400 if action == "t3" else 409), action  # no T3 Code is configured
            assert web.call("POST", "/api/threads", {"target": f"org/demo#{number}", "factory": "inst"})[0] == 409
        assert ids(web) == set() and effects(web) == before
        web.stop()
        web.start()
    # An issue with no run starts, in a repo that now needs its factory named.
    assert web.call("POST", "/api/threads", {"target": "org/demo#17"})[0] == 400
    assert web.call("POST", "/api/threads", {"target": "org/demo#17", "factory": "inst"})[0] == 202


def test_the_default_hq_works_on_when_another_hqs_factory_is_missing(hosted):  # #365 row 4
    web = hosted
    data = yaml.safe_load((web.org_b / "org.yml").read_text())
    (web.org_b / "org.yml").write_text(yaml.safe_dump({**data, "factories": ["org-b/studio", "org-b/never-cloned"]}))
    for n in (0, 100):
        for number in (5, 6):
            conduct(web, f"org/demo#{number + n}", web.root)
            conduct(web, f"acme/shared#{number + n}", web.root)
        web.live(f"org/demo#{8 + n}", web.root)
        web.live(f"acme/shared#{9 + n}", web.root)
        if n:
            conduct(web, "acme/shared#12", web.studio)
            web.studio.rename(web.ws / "studio-away")
            web.stop()
        web.start()
        assert {f"org/demo#{5 + n}", f"org/demo#{8 + n}", f"acme/shared#{5 + n}", f"acme/shared#{9 + n}"} <= ids(web)
        assert "acme/shared#12" not in ids(web)
        for repo, query, held in (("org/demo", "", 8), ("acme/shared", "?factory=inst", 9)):
            assert web.call("GET", f"/api/threads/{repo}/{5 + n}{query}")[1]["status"] == "waiting"
            for path, body in (("", {"target": f"{repo}#{7 + n}"}), (f"/{repo}/{5 + n}/answer", {"answer": "yes"}),
                               (f"/{repo}/{held + n}/cancel", {})):
                code, got = web.call("POST", f"/api/threads{path}{query}", body)
                assert code == 202, (repo, path, got)
        assert web.call("POST", "/api/threads", {"target": f"acme/shared#{8 + n}"})[0] == 400
        assert web.call("GET", "/api/factories/inst/queue")[0] == 200


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens every folder")
@pytest.mark.parametrize("found", ["beside", "paths"])
def test_an_unreadable_checkout_of_another_hq_stops_no_one_else(tmp_path, monkeypatch, found):  # #365 goal 3
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for key in ("GITHUB_REPOSITORY", "HQ_ORG"):
        monkeypatch.delenv(key, raising=False)
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@t")
    ours, other = studio(tmp_path, "mine", "org-a/mine"), studio(tmp_path, "studio", "org-b/studio", repos=["Acme/Shared"])
    paths = {"org-b/studio": str(other)} if found == "paths" else {}
    host(tmp_path, hq=str(org_at(tmp_path, "hq-a", ["org-a/mine"])), paths=paths)
    org_b, _ = add_org(tmp_path, "hq-b", ["org-b/studio", "org-b/never-cloned"])

    def shared(connects):
        got = judge(hq, [ours], None, connects)
        assert got["refused"] == {}
        return got["shared"]

    seen: dict = {}
    assert shared(seen) == {"acme/shared"}
    (other / "hq.yml").write_text("repos: [")
    assert shared(seen) == {"acme/shared"} and shared({}) == {ANY}
    broken, away = other / "hq.yml", other / "hq.yml.away"
    broken.rename(away)
    assert shared({}) == set()  # a checkout with no hq.yml connects nothing
    away.rename(broken)
    # A folder found only by its origin is unknown once hq may not open it; one that `paths:` maps is there, unread.
    for folder, unread in ((other, {ANY} if found == "paths" else set()), (org_b, set())):
        folder.chmod(0)
        try:
            assert shared(seen) == {"acme/shared"} and shared({}) == unread
        finally:
            folder.chmod(0o755)


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens every file")
def test_another_hqs_locked_files_never_stop_the_default_hq(hosted, monkeypatch):  # #365 finding F-1954a6cb5155 A
    web, b, far = hosted, hosted.ws / "b", hosted.ws / "far"
    # HQ B and its factory each move under a folder of their own, so that folder alone can be locked.
    (web.org_b / "docs").mkdir()
    (web.org_b / "docs" / "RULES.md").write_text("# Rules\n")
    org = web.org_b / "org.yml"
    org.write_text(yaml.safe_dump({**yaml.safe_load(org.read_text()), "docs": ["docs/RULES.md"]}))
    b.mkdir()
    far.mkdir()
    web.org_b, web.studio = web.org_b.rename(b / "hq-b"), web.studio.rename(far / "studio")
    file = hq.factories_file()
    data = yaml.safe_load(file.read_text())
    data["hqs"][0]["path"] = str(web.org_b)
    mapped = {**data, "paths": {**data["paths"], "org-b/studio": str(web.studio)}}
    conduct(web, "org/demo#5", web.root)
    file.write_text(yaml.safe_dump(mapped))
    web.start()
    assert [(f["status"], f["reason"]) for f in listing(web.ws)[1]["factories"]] == [("ok", None)]
    for number, (locked, mode, hosts, org_reason) in enumerate((
            (web.org_b / "org.yml", 0, mapped, "invalid_org"), (web.org_b / "docs", 0, mapped, "invalid_org"),
            (far, 0, mapped, None), (b, 0o111, data, None)), 20):
        file.write_text(yaml.safe_dump(hosts))
        before = locked.stat().st_mode
        locked.chmod(mode)
        try:
            assert ids(web) >= {"org/demo#5"}, locked
            assert OURS in raw(web, "/api/factories/inst/overview")[1]
            code, got = web.call("POST", "/api/threads", {"target": f"org/demo#{number}"})  # bare: nothing is shared
            assert code == 202, (locked, got)
            theirs = web.call("GET", "/api/settings")[1]["hqs"][1]
            assert theirs["reason"] == org_reason and [f["reason"] for f in theirs["factories"]] == \
                ([] if org_reason else ["missing_checkout"])
            assert judge(hq, [web.root], None, {})["shared"] == set()
            for args in (("context", "org/demo#5"), ("org", "list")):
                r = hq_cmd(*args, cwd=web.root)
                assert r.returncode == 0, (locked, args, r.stderr)
            assert "Traceback" not in hq_cmd("check", "all", cwd=web.root).stderr
            if org_reason:
                r = hq_cmd("org", "check", str(web.org_b), cwd=web.root)
                assert r.returncode == 1 and r.stdout.count("org.yml: ") == 1 and not r.stderr
        finally:
            locked.chmod(before)


def test_the_queue_reads_only_the_factorys_own_local_runs(tmp_path):  # #365 row 4
    demo = tmp_path / "demo"
    git(tmp_path, "init", "-q", "demo")
    for number, name in ((1, "org/inst"), (2, "org-b/studio")):
        folder = demo / ".git" / "jflow" / str(number)
        folder.mkdir(parents=True)
        (folder / "hq-context.json").write_text(json.dumps({"factory": name}))
        (folder / "conductor.jsonl").write_text(json.dumps({"step": "conductor", "event": "start", "for": "build"}) + "\n")
        local = demo / ".jflow" / f"run-{number}"
        local.mkdir(parents=True)
        (local / "hq-context.json").write_text(json.dumps({"factory": name}))
        (local / "run.jsonl").write_text(json.dumps({"v": 1, "step": "build"}) + "\n")
    assert [set(x) for x in hq.checkout_runs(demo)] == [{"run-1", "run-2"}, {1, 2}]
    assert [set(x) for x in hq.checkout_runs(demo, lambda d: hq.org.run_owner(d) == "org/inst")] == [{"run-1"}, {1}]


def test_the_queue_hides_file_runs_that_are_not_the_factorys(hosted):  # #365 findings F-7aa804bee6b7, F-bc73eb9ddc32
    web = hosted
    stop = json.dumps({"step": "conductor", "event": "stop", "exit": 2, "reason": OTHERS, "at": "2026-12-27T00:00:00Z"})
    for repo in ("demo", "shared"):  # Studio connects only acme/shared now, but it left a run in both checkouts
        for slug, file, text in (("ours", "hq-context.json", '{"factory": "org/inst"}'),
                                 ("foreign", "hq-context.json", '{"factory": "org-b/studio"}'),
                                 ("alone", "hq-standalone.json", '{"factory": "org-b/studio"}'),
                                 ("corrupt", "hq-context.json", "{"), ("unrecorded", None, None)):
            folder = web.ws / "work" / repo / ".jflow" / slug
            folder.mkdir(parents=True)
            (folder / "run.jsonl").write_text((stop.replace(OTHERS, OURS) if slug == "ours" else stop) + "\n")
            if file:
                (folder / file).write_text(text)

    def local_runs(query="?refresh=1"):
        code, text = raw(web, "/api/factories/inst/queue" + query)
        got = json.loads(text)
        assert code == 200 and got["errors"] == [], got
        return {(r["repo"], r["slug"]) for r in got["local_runs"]}, text

    web.start()
    runs, text = local_runs()
    assert runs == {("org/demo", "ours"), ("acme/shared", "ours")} and OURS in text and OTHERS not in text
    # A run that stops being the factory's leaves the next ordinary read too, which GitHub's cache answers.
    record = web.ws / "work" / "shared" / ".jflow" / "ours" / "hq-context.json"
    for change in (lambda: record.write_text("{"), lambda: record.write_text('{"factory": "org-b/studio"}'), record.unlink):
        change()
        assert local_runs("")[0] == {("org/demo", "ours")}
        record.write_text('{"factory": "org/inst"}')
        assert local_runs("")[0] == runs
    # A host with no registered HQs shows every run, as before.
    hosts = yaml.safe_load(hq.factories_file().read_text())
    hq.factories_file().write_text(yaml.safe_dump({k: v for k, v in hosts.items() if k != "hqs"}))
    assert {slug for repo, slug in local_runs()[0] if repo == "org/demo"} == \
        {"ours", "foreign", "alone", "corrupt", "unrecorded"}


# A run's record of another factory, none, and one that cannot be read.
NOT_OURS = ('{"factory": "org-b/studio"}', None, "{")


def record(folder, text):
    folder.mkdir(parents=True, exist_ok=True)
    if text is None:
        (folder / "hq-context.json").unlink(missing_ok=True)
    else:
        (folder / "hq-context.json").write_text(text)


def test_issues_and_review_state_leave_out_runs_that_are_not_the_factorys(hosted):  # #365 finding F-1954a6cb5155 E1, E3
    web, numbers = hosted, (14, 15, 16, 17)
    cfg = yaml.safe_load((web.root / "hq.yml").read_text())
    (web.root / "hq.yml").write_text(yaml.safe_dump(
        {**cfg, "repo_review": {"org/demo": {"required_suites": [{"name": "unit"}]}}}))
    for number, text in zip(numbers, ('{"factory": "org/inst"}', *NOT_OURS)):
        conduct(web, f"org/demo#{number}", web.root)
        folder = run_dir(web, "demo", number)
        record(folder, text)
        (folder / "suites.json").write_text(json.dumps({"v": 1, "sha": "a" * 40, "suites": {
            "unit": {"name": "unit", "command": "pytest", "status": "passed", "returncode": 0}}}))
    issue = {"title": "t", "state": "open", "labels": [], "comments": 0}
    pulls = [{**issue, "number": n + 10, "draft": True, "body": "", "head": {"sha": "a" * 40, "ref": f"jflow/{n}"},
              "base": {"ref": "main"}} for n in numbers]
    seed_gh(web, "org/demo", issues=[{**issue, "number": n} for n in numbers], pulls=pulls,
            **{f"pulls/{p['number']}": p for p in pulls})

    def shown():
        """The issues with a run, with a worktree and with suite results."""
        queue = web.call("GET", "/api/factories/inst/queue?backlog=1")[1]
        items = queue["items"]
        assert queue["errors"] == [] and {i["number"] for i in items if i["repo"] == "org/demo"} == {*numbers}
        reviews = web.call("GET", "/api/factories/inst/review-state?repo=org/demo")[1]["items"]
        assert len(reviews) == len(numbers)
        return [{i["number"] for i in items if i["run"]}, {i["number"] for i in items if i["worktree"]},
                {i["target"]["issue"] for i in reviews if i["suites"]["status"] == "passed"}]

    web.start()
    assert shown() == [{14}] * 3
    record(run_dir(web, "demo", 14), "{")  # the next ordinary read drops it, though GitHub's answers are cached
    assert shown() == [set()] * 3


def test_a_stop_card_reads_only_the_factorys_own_file_runs(hosted):  # #365 finding F-1954a6cb5155 B
    web, cases = hosted, dict(zip((5, 6, 7, 8), (*NOT_OURS, '{"factory": "org/inst"}')))
    proof = "# s\n\n## Proof\n| # | Claim |\n|---|---|\n| 1 | {} |\n"
    seed_gh(web, "org/demo", pulls=[], **{f"issues/{n}/comments": [
        {"user": {"login": "tester"}, "body": "<!-- jflow:spec v1 -->\n" + proof.format("claim-on-github")}] for n in cases})
    for number, text in cases.items():
        conduct(web, f"org/demo#{number}", web.root)
        folder = web.ws / "state" / "hq" / "worktrees" / "org" / "demo" / str(number) / ".jflow" / "other"
        record(folder, text)
        (folder / "receipts").mkdir()
        (folder / "spec.md").write_text(proof.format("claim-in-file"))
        (folder / "receipts" / "check-1.md").write_text("# check-1\n\n## Defects\n- defect-in-file\n")
    web.start()
    for number in cases:
        text = raw(web, f"/api/threads/org/demo/{number}/events?factory=inst")[1]
        assert [m in text for m in ("claim-on-github", "claim-in-file", "defect-in-file")] == \
            ([False, True, True] if number == 8 else [True, False, False]), number


def test_wake_status_sees_only_the_factorys_own_lock(hosted):  # #365 finding F-1954a6cb5155 C
    web = hosted
    for number, cwd in ((13, web.studio), (14, web.root), (15, web.root), (16, web.root)):
        web.live(f"acme/shared#{number}", cwd)
    record(run_dir(web, "shared", 15), None)
    record(run_dir(web, "shared", 16), "{")
    lease = hq.wake.format_lease_comment({"state": "active", "holder": "h", "expires_at": "2099-01-01T00:00:00+00:00"})
    seed_gh(web, "acme/shared", issues=[{"number": n, "title": "t", "state": "open", "labels": [{"name": "in-progress"}]}
                                        for n in (13, 14, 15, 16)],
            **{"issues/comments": [{"id": n, "issue_url": f"x/{n}", "user": {"login": "tester"}, "body": lease}
                                   for n in (13, 14, 15, 16)]})
    web.start()
    leases = web.call("GET", "/api/factories/inst/settings")[1]["wake_status"]["leases"]
    assert {x["number"]: x["locked"] for x in leases} == {13: False, 14: True, 15: False, 16: False}


def test_cancel_leaves_a_run_that_is_not_the_factorys_alone(hosted, monkeypatch):  # #365 finding F-1954a6cb5155 E6
    web = hosted
    web.live("org/demo#8", web.root)
    monkeypatch.setenv("STUB_SLOW", "1")
    web.start()
    assert web.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202  # hq web's own child, with a Timeline
    wait_until(lambda: "\n".join(lines(web.signals)).count("PID") == 3)
    for number in (7, 8):
        folder, path = run_dir(web, "demo", number), f"/api/threads/org/demo/{number}/cancel?factory=inst"
        good = (folder / "hq-context.json").read_text()
        for text, why in zip(NOT_OURS, ("another factory", "no valid record", "no valid record")):
            record(folder, text)
            code, got = web.call("POST", path, {})
            assert code == 409 and why in got["error"], (number, text, got)
        assert not [x for x in lines(web.signals) if x.startswith("SIGTERM")]
        record(folder, good)
    assert web.call("POST", path, {})[0] == 202
    wait_until(lambda: [x for x in lines(web.signals) if x.startswith("SIGTERM")])


def two_hqs(bridge, tmp_path):
    """The in-process hq web's factory under the default HQ, and Studio under HQ B; both connect acme/shared."""
    cfg = yaml.safe_load((bridge.root / "hq.yml").read_text())
    (bridge.root / "hq.yml").write_text(yaml.safe_dump({**cfg, "repos": ["org/demo", "acme/shared"]}))
    git(bridge.root, "init", "-q", "-b", "main")
    git(bridge.root, "remote", "add", "origin", "https://github.com/org/inst.git")
    other = studio(tmp_path, "studio", "org-b/studio", repos=["acme/shared"])
    host(tmp_path, hq=str(org_at(tmp_path, "hq-a", ["org/inst"], jev=True, hosted_agents=True, zero_human_merge=True)))
    add_org(tmp_path, "hq-b", ["org-b/studio"])
    return other


def test_start_run_and_the_worktree_refuse_a_run_that_is_not_the_factorys(bridge, tmp_path, monkeypatch):
    # #365 finding F-1954a6cb5155 E4, E5
    monkeypatch.delenv("GITHUB_REPOSITORY")
    two_hqs(bridge, tmp_path)
    stub = bridge.stub()
    bridge.start("--t3-url", stub.url)
    cid = bridge.call("POST", "/api/chats", {"text": "what next?"})[1]["id"]
    [card] = test_web_t3.snapshots(bridge.chat_events(cid, finished(1)))
    folder = bridge.checkout / ".git" / "jflow" / "7"
    assert bridge.console.worktree(bridge.root, "org/demo", 7) is not None
    for text, why in zip(NOT_OURS, ("another factory", "no valid record", "no valid record")):
        record(folder, text)
        (folder / "conductor.jsonl").touch()
        code, got = bridge.call("POST", f"/api/chats/{cid}/start", {"card": card})
        assert code == 409 and why in got["error"], got
        assert test_web_t3.snapshots(bridge.chat_events(cid, finished(1)))[card]["state"] == "waiting"
        assert bridge.console.worktree(bridge.root, "org/demo", 7) is None
    assert not [a for a in stub.args("t3_thread_send") if a["message"].startswith("conductor")]


def test_launch_touches_nothing_of_a_run_another_factory_started_meanwhile(bridge, tmp_path, monkeypatch):
    # #365 finding F-1954a6cb5155 D
    monkeypatch.delenv("GITHUB_REPOSITORY")
    two_hqs(bridge, tmp_path)
    (bridge.root / "roster.yml").unlink()
    bridge.start()
    console, folder, prepared = bridge.console, bridge.checkout / ".git" / "jflow" / "7", []

    def prepare(*args, **kw):
        """The other factory's run starts while this one prepares: the conduct lock is shared, so it can."""
        prepared.append(args)
        record(folder, NOT_OURS[0])
        return {"worktree": bridge.checkout, "conductor": "c", "jflow": "j", "extra": [], "env": {}}

    monkeypatch.setattr(hq.compat, "prepare_launch", prepare)
    t = console.thread(console.factory("inst"), "org/demo", 7)
    for calls in (1, 1):  # it starts during the first launch, and is there before the second
        with pytest.raises(hq_web.Busy, match="another factory"):
            console.launch(t, bridge.root, "org/demo", 7, None, "")
        assert len(prepared) == calls and [p.name for p in folder.iterdir()] == ["hq-context.json"]
        assert (folder / "hq-context.json").read_text() == NOT_OURS[0]


def test_a_standalone_factory_keeps_its_runs_in_a_shared_repo(hosted):  # check-1 defect 2
    web = hosted
    data = yaml.safe_load(hq.factories_file().read_text())
    hq.factories_file().write_text(yaml.safe_dump({"hqs": data["hqs"]}))
    cfg = yaml.safe_load((web.root / "hq.yml").read_text())
    (web.root / "hq.yml").write_text(yaml.safe_dump({k: v for k, v in cfg.items() if k != "hq"}))
    web.start()
    assert web.call("POST", "/api/threads", {"target": "acme/shared#7", "factory": "inst"})[0] == 202
    wait_until(lambda: any(t["status"] == "waiting" for t in web.call("GET", "/api/state")[1]["threads"]))
    web.stop()
    for number, cwd in ((8, web.root), (12, web.studio)):
        r = hq_cmd("conduct", f"acme/shared#{number}", "--conductor", str(web.ws / "stub.py"), cwd=cwd)
        assert r.returncode == 2, r.stderr
    (web.studio / "hq.yml").write_text("repos: [")  # a broken edit there does not open the shared repo
    web.start()
    shown = {t["id"]: t["status"] for t in web.call("GET", "/api/state")[1]["threads"]}
    assert shown == {"acme/shared#7": "waiting", "acme/shared#8": "waiting"}


def test_t3_threads_of_another_hqs_factory_never_attach(bridge, tmp_path, monkeypatch):  # row 5
    monkeypatch.delenv("GITHUB_REPOSITORY")
    work = tmp_path / "work"
    target_repo(work / "shared", "acme/shared")
    other = two_hqs(bridge, tmp_path)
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
    # The factory goes away and hq web restarts: the run it left in the shared checkout still withholds the repo.
    left = work / "shared" / ".git" / "jflow" / "12"
    left.mkdir(parents=True)
    (left / "hq-context.json").write_text('{"factory": "org-b/studio"}')
    other.rename(tmp_path / "studio-away")
    bridge.start("--t3-url", stub.url)
    test_web_t3.wait_until(lambda: bridge.call("GET", "/api/state")[1]["chats"])
    time.sleep(3 * test_web_t3.TEST_LIST_POLL)
    assert [c["title"] for c in bridge.call("GET", "/api/state")[1]["chats"]] == ["demo thread"]
    assert bridge.call("POST", "/api/threads/acme/shared/12/t3?factory=inst", {})[0] == 409
    assert "t3_thread_launch" not in [name for name, _ in stub.calls]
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
    assert bridge.call("GET", f"/api/chats/{cid}")[0] == 404
    time.sleep(3 * test_web_t3.TEST_POLL)  # a read under way may end
    before = [name for name, _ in stub.calls]
    time.sleep(10 * test_web_t3.TEST_POLL)
    assert {name for name, _ in stub.calls[len(before):]} <= {"t3_project_list"}
    file.unlink()
    stub.answer()
    test_web_t3.wait_until(lambda: status() == "idle")
    assert "Next is org/demo#7." in json.dumps(bridge.chat_events(cid, finished(1 + (started_in == "T3 Code"))))
