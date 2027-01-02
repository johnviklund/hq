"""hq web: live conductor chats over ACP across local factories (#165)."""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
import yaml
from test_conduct import HQ, branch, target_repo
from test_org import git
from test_web import finished, link_strict_hq, types, wait_until, web  # noqa: F401 - web is a pytest fixture, used by name

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cli"))
import hq

from hq_web import cards, chat, serving

STUB = Path(__file__).resolve().parent / "acp_stub.py"
GH_STUB = """import json, os, sys, time
open(os.environ["STUB_GH_LOG"], "a").write(json.dumps(sys.argv[1:]) + "\\n")
time.sleep(float(os.environ.get("STUB_GH_PAUSE", "0")))
issues = json.load(open(os.environ["STUB_GH_ISSUES"]))
if sys.argv[1:3] == ["issue", "view"]:
    key = sys.argv[sys.argv.index("--repo") + 1] + "#" + sys.argv[3]
    if key not in issues:
        sys.exit("gh: not found")
    print(json.dumps(issues[key]))
    sys.exit(0)
path = sys.argv[-1].split("/")
if sys.argv[1] != "api" or len(path) != 5 or path[3] != "issues" or f"{path[1]}/{path[2]}#{path[4]}" not in issues:
    sys.exit("gh: not found")
print(json.dumps(issues[f"{path[1]}/{path[2]}#{path[4]}"]))
"""
READY = {"state": "open", "labels": [{"name": "ready-for-agent"}]}
SEAT = {
    "schema_version": 1,
    "seats": {
        "spec": {"role": "builder", "harness": "claude-code", "model": "m-spec", "vendor": "anthropic",
                 "effort": "high", "fallback": None},
        "build": {"role": "builder", "harness": "claude-code", "model": "m-spec", "vendor": "anthropic",
                  "effort": "high", "fallback": None},
        "check": {"role": "checker", "harness": "codex", "model": "m-check", "vendor": "openai",
                  "effort": "high", "fallback": None},
    },
}


def seed_roster(root: Path) -> None:
    """Write SEAT plus matching minimal agents/ and harnesses/ so check_roster passes on conductor launches."""
    (root / "agents").mkdir(exist_ok=True)
    (root / "agents" / "builder.yml").write_text("job: Builds\nskill: jflow\nsteps: [spec, build, done]\n")
    (root / "agents" / "checker.yml").write_text("job: Checks\nskill: jflow\nsteps: [check]\n")
    (root / "harnesses").mkdir(exist_ok=True)
    (root / "harnesses" / "claude-code.yml").write_text(
        "name: Claude Code\nwake: [session]\ncommand: claude -p\nruns_on: local\npays_from: sub\n"
        "models:\n  anthropic: [m-spec]\nsecrets: []\n")
    (root / "harnesses" / "codex.yml").write_text(
        "name: Codex\nwake: [session]\ncommand: codex exec\nruns_on: local\npays_from: sub\n"
        "models:\n  openai: [m-check]\nsecrets: []\n")
    (root / "roster.yml").write_text(yaml.safe_dump(SEAT))


def factory(work: Path, name: str, repo: str) -> Path:
    """A factory folder beside its repo's checkout, with a spec seat."""
    root = work / f"factory-{name}"
    root.mkdir(parents=True)
    (root / "hq.yml").write_text(yaml.safe_dump({"schema_version": 1, "name": name, "gate_label": "needs-human",
                                                 "gate_column": "Escalated", "jev": True, "hosted_agents": True,
                                                 "repos": [repo]}))
    seed_roster(root)
    if not (work / repo.split("/")[1]).exists():
        target_repo(work / repo.split("/")[1], repo)
    return root


@pytest.fixture
def chats(web, tmp_path, monkeypatch):  # noqa: F811 - the fixture, by name
    """hq web with a second factory, `two` connecting org/two, the stub ACP server as claude-agent-acp, and a stub
    gh that answers `gh api repos/R/issues/N` from `web.issues({"R#N": issue})`: org/two#42, org/demo#12 and #7 ready."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude-agent-acp").write_text(f"#!/bin/sh\nexec {sys.executable} {STUB} \"$@\"\n")
    (bin_dir / "claude-agent-acp").chmod(0o755)
    (bin_dir / "gh").write_text(f"#!{sys.executable}\n{GH_STUB}")
    (bin_dir / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STUB_ACP_LOG", str(tmp_path / "acp.jsonl"))
    monkeypatch.setenv("STUB_GH_LOG", str(tmp_path / "gh.jsonl"))
    monkeypatch.setenv("STUB_GH_ISSUES", str(tmp_path / "issues.json"))
    web.issues = lambda found: (tmp_path / "issues.json").write_text(json.dumps(found))
    web.issues({f"{repo}#{n}": READY for repo, n in [("org/two", 42), ("org/demo", 12), ("org/demo", 7)]})
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    seed_roster(web.root)
    web.two = factory(web.root.parent, "two", "org/two")
    web.acp = lambda: [json.loads(line) for line in (tmp_path / "acp.jsonl").read_text().splitlines()] \
        if (tmp_path / "acp.jsonl").exists() else []

    def chat_events(cid, until, timeout=15):
        got, req = [], urllib.request.Request(f"{web.url}/api/chats/{cid}/events")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            deadline = time.time() + timeout
            for raw in r:
                if raw.startswith(b"data: "):
                    got.append(json.loads(raw[6:]))
                    if until(got):
                        return got
                assert time.time() < deadline, got
        raise AssertionError(got)
    web.chat_events = chat_events
    return web


def snapshots(evs):
    return {e["messageId"]: e["content"] for e in evs if e["type"] == "ACTIVITY_SNAPSHOT"}


def buttons(content):
    return [c for m in content["messages"] if "updateComponents" in m
            for c in m["updateComponents"]["components"] if c["component"] == "Button"]


def test_factories_from_the_hq_and_flags(chats, tmp_path):  # #283 row 4
    import hq
    three = factory(tmp_path / "else", "three", "org/three")
    hq_dir = tmp_path / "hq-org"
    hq.org.init_org(hq, hq_dir, "acme", ["org/two-factory", "org/inst", "org/gone"])
    config = tmp_path / "config" / "hq"
    config.mkdir(parents=True)
    (config / "factories.yml").write_text(yaml.safe_dump({"hq": str(hq_dir), "paths": {
        "org/two-factory": str(chats.two), "org/inst": str(chats.root), "org/gone": str(tmp_path / "gone")}}))
    chats.start("--factory", str(three), "--factory", str(chats.two))
    found = chats.call("GET", "/api/state")[1]["factories"]
    assert [(f["name"], f["active"]) for f in found] == [("inst", True), ("two", False), ("three", False)]
    assert found[1]["root"] == str(chats.two) and found[2]["repos"] == ["org/three"]
    settings = chats.call("GET", "/api/settings")[1]
    assert [f["source"] for f in settings["factories"]] == ["--root", "org.yml", "--factory"]
    assert [x["entry"] for x in settings["skipped"]] == ["org/gone"]
    assert settings["hq"]["path"] == str(hq_dir) and settings["hq"]["name"] == "acme"
    chats.stop()
    bad = subprocess.run([sys.executable, str(HQ), "web", "--port", "0", "--no-open", "--factory", str(tmp_path)],
                         cwd=chats.root, capture_output=True, text=True, timeout=10)
    assert bad.returncode != 0 and "--factory" in bad.stderr and "serving" not in bad.stdout
    (config / "factories.yml").write_text(yaml.safe_dump({"factories": [str(chats.two)]}))
    old = subprocess.run([sys.executable, str(HQ), "web", "--port", "0", "--no-open"],
                         cwd=chats.root, capture_output=True, text=True, timeout=10)
    assert old.returncode != 0 and "serving" not in old.stdout
    assert "`factories:` is retired" in old.stderr and "org.yml" in old.stderr and "hq:" in old.stderr


@pytest.mark.parametrize("config, error", [  # #283 rows 4 and 5
    ({"chat_permissions": "ask"}, None),  # no HQ: the root alone
    ({"brains": {"host": "~/hq-brain"}}, "`brains:` is retired"),
    ({"factories": ["/x"]}, "`factories:` is retired"),
    ({"paths": ["bad"]}, "paths must map owner/name"),
    ({"hq": str(Path("/nowhere"))}, "not an HQ checkout"),
])
def test_discover_refuses_retired_and_bad_keys(tmp_path, monkeypatch, config, error):
    import hq
    root = tmp_path / "one"
    hq.init_instance(root, "one")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / "config" / "hq").mkdir(parents=True)
    (tmp_path / "config" / "hq" / "factories.yml").write_text(yaml.safe_dump(config))
    if error:
        with pytest.raises(hq.HqError, match=error):
            chat.discover(hq, root, [])
    else:
        assert [f["name"] for f in chat.discover(hq, root, [])] == ["one"]


def test_chat_streams_in_the_chosen_factory_and_starts_the_run(chats, monkeypatch):
    monkeypatch.setenv("STUB_ACP_REPLY", "Triage: {text}. Next is org/two#42, see\nhttps://github.com/org/demo/issues/5")
    chats.start("--factory", str(chats.two))
    two = chats.call("GET", "/api/state")[1]["factories"][1]["id"]
    code, c = chats.call("POST", "/api/chats", {"factory": two, "text": "what next?"})
    assert code == 201 and c["factory"] == two
    evs = chats.chat_events(c["id"], finished(1))
    assert types(evs)[:5] == ["RUN_STARTED", "TEXT_MESSAGE_START", "TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_END",
                              "TOOL_CALL_START"]
    assert {"TOOL_CALL_END", "TOOL_CALL_RESULT", "RUN_FINISHED"} <= set(types(evs))
    said = "".join(e["delta"] for e in evs if e["type"] == "TEXT_MESSAGE_CONTENT")
    assert said.startswith("what next?Triage: what next?")
    [(card_id, start)] = snapshots(evs).items()  # org/demo is not this factory's repo
    assert start["kind"] == "start" and buttons(start)[0]["action"]["event"]["context"] == \
        {"card": card_id, "target": "org/two#42"}
    assert chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "and then?"})[0] == 202
    evs = chats.chat_events(c["id"], finished(2))
    assert len(snapshots(evs)) == 1  # one Start run card per issue
    acp = chats.acp()
    assert {line["cwd"] for line in acp} == {str(chats.two)} and len({line["pid"] for line in acp}) == 1
    new = next(line for line in acp if line.get("method") == "session/new")
    assert new["params"]["_meta"]["claudeCode"]["options"] == {"model": "m-spec", "effort": "high"}

    code, t = chats.call("POST", "/api/threads", {"target": "org/two#42", "factory": two})
    assert code == 202 and t["id"] == "org/two#42" and t["factory"] == two
    chats.events("org/two#42", finished(1))
    worktree = chats.root.parent.parent / "state" / "hq" / "worktrees" / "org" / "two" / "42"
    assert branch(worktree) == "jflow/42"


def test_cancel_stops_the_turn_and_the_acp_server(chats):
    chats.start()
    c = chats.call("POST", "/api/chats", {"text": "first"})[1]
    chats.chat_events(c["id"], finished(1))
    chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "slow, please"})
    chats.chat_events(c["id"], lambda evs: types(evs).count("TOOL_CALL_START") == 2)
    assert chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "again"})[0] == 409
    assert chats.call("POST", f"/api/chats/{c['id']}/cancel", {})[0] == 202
    evs = chats.chat_events(c["id"], finished(2))
    assert evs[-1]["result"]["status"] == "cancelled" and evs[-1]["outcome"] == {"type": "cancelled"}
    assert types(evs).count("TOOL_CALL_START") == types(evs).count("TOOL_CALL_END")
    acp = chats.acp()
    assert any(line.get("method") == "session/cancel" for line in acp)
    time.sleep(0.5)
    assert not os.path.exists(f"/proc/{acp[0]['pid']}")
    assert chats.call("POST", f"/api/chats/{c['id']}/cancel", {})[0] == 409
    assert chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "hello"})[0] == 202  # a new server
    evs = chats.chat_events(c["id"], finished(3))
    assert len({line["pid"] for line in chats.acp()}) == 2
    # The new server reuses its tool call ids; each run's call is still its own on the page.
    started = [e["toolCallId"] for e in evs if e["type"] == "TOOL_CALL_START"]
    assert len(started) == len(set(started)) == 3
    assert [e["content"] for e in evs if e["type"] == "TOOL_CALL_RESULT"] == ["completed", "failed", "completed"]


def test_close_stops_the_acp_server_and_a_message_reopens_the_chat(chats):
    """Rows 4, 5 and 6 for direct ACP: 409 while a turn runs; closed, the ACP server is gone at once."""
    chats.start()
    c = chats.call("POST", "/api/chats", {"text": "slow, please"})[1]
    chats.chat_events(c["id"], lambda evs: "TOOL_CALL_START" in types(evs))
    assert chats.call("POST", f"/api/chats/{c['id']}/close", {})[0] == 409
    chats.call("POST", f"/api/chats/{c['id']}/cancel", {})
    chats.chat_events(c["id"], finished(1))
    assert chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "first"})[0] == 202
    chats.chat_events(c["id"], finished(2))
    pid = chats.acp()[-1]["pid"]
    assert os.path.exists(f"/proc/{pid}")
    code, body = chats.call("POST", f"/api/chats/{c['id']}/close", {})
    assert code == 202 and body["status"] == "closed" and not os.path.exists(f"/proc/{pid}")
    assert [x["status"] for x in chats.call("GET", "/api/state")[1]["chats"]] == ["closed"]
    assert chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "hello"})[0] == 202
    evs = chats.chat_events(c["id"], finished(3))
    assert evs[-1]["result"]["status"] == "idle" and chats.acp()[-1]["pid"] != pid


def test_seat_model_through_set_model(chats, monkeypatch):
    monkeypatch.setenv("STUB_ACP_MODELS", "1")
    chats.start()
    c = chats.call("POST", "/api/chats", {"text": "hi"})[1]
    chats.chat_events(c["id"], finished(1))
    [chosen] = [line["params"] for line in chats.acp() if line.get("method") == "session/set_model"]
    assert chosen["modelId"] == "m-spec"


def test_a_repo_that_moves_to_another_factory_leaves_its_sessions_behind(chats, tmp_path, monkeypatch):
    """inst has a live run and a chat on #7 and a chat on #12 when the repo moves to two, which then starts #12."""
    monkeypatch.setenv("STUB_GATE", str(gate := tmp_path / "gate"))
    gate.touch()
    chats.start("--factory", str(chats.two))
    path, seven, twelve = "/api/threads/org/demo/7", *(chats.call("POST", "/api/chats", {"factory": "inst", "issue": f"org/demo#{n}"})[1]["id"] for n in (7, 12))
    for c in (seven, twelve):
        chats.chat_events(c, finished(1))
    press = lambda c: chats.call("POST", f"/api/chats/{c}/start", {"card": next(iter(snapshots(chats.chat_events(c, finished(1)))))})[0]  # noqa: E731 - its Start run
    assert chats.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202
    get = lambda path: chats.call("GET", path)[1]  # noqa: E731 - asked often
    links = lambda path: [s["id"] for s in get(path)["linked_sessions"]]  # noqa: E731 - as get
    runs = lambda: {t["id"]: (t["factory"], t["status"]) for t in get("/api/state")["threads"]}  # noqa: E731 - as get
    wait_until(lambda: runs() == {"org/demo#7": ("inst", "running")})
    assert links(path) == [seven] and links(f"/api/chats/{seven}") == ["org/demo#7"]  # the control

    def move(*pairs):
        for root, old, new in pairs:
            (root / "hq.yml").write_text((root / "hq.yml").read_text().replace(old, new))

    def withheld():
        for query in ("", "?factory=two"):
            got = get(path + query)
            assert (got["factory"], got["status"], got["question"], got["linked_sessions"]) == ("two", "new", None, [])
            with urllib.request.urlopen(f"{chats.url}{path}/events{query}", timeout=10) as r:
                assert r.read() == b""
            for action, body in (("", {"target": "org/demo#7"}), ("/org/demo/7/answer", {"answer": "yes"}), ("/org/demo/7/cancel", {})):
                code, said = chats.call("POST", f"/api/threads{action}{query}", body)
                assert code == 409 and "id" not in said and "another factory" in said["error"], said
        assert chats.call("POST", "/api/chats", {"factory": "two", "issue": "org/demo#7"})[0] == 409

    with urllib.request.urlopen(f"{chats.url}{path}/events?factory=inst", timeout=15) as open_page:
        move((chats.root, "org/demo", "org/spare"), (chats.two, "org/two", "org/demo"))
        withheld()
        open_page.read()  # it ends, else this times out
    turns = len(chats.acp())
    assert [press(seven), press(twelve)] == [409, 409] and len(chats.acp()) == turns  # two has no run on #12 yet
    assert chats.call("POST", "/api/threads", {"target": "org/demo#12"})[1]["factory"] == "two"
    gate.unlink()
    wait_until(lambda: runs() == {"org/demo#12": ("two", "waiting")})
    withheld()
    assert links("/api/threads/org/demo/12") == links(f"/api/chats/{twelve}") == links(f"/api/chats/{seven}") == []
    rows = {i["id"]: (i["factory"], len(i.get("sessions", []))) for i in get("/api/activity")["items"]}
    assert rows == {"org/demo#12": ("two", 1), seven: ("inst", 0), twelve: ("inst", 0)}

    move((chats.two, "org/demo", "org/two"), (chats.root, "org/spare", "org/demo"))
    wait_until(lambda: runs() == {"org/demo#7": ("inst", "waiting")})  # it ended while it was withheld
    assert links(path) == [seven] and press(seven) == 202
    assert chats.call("POST", f"{path}/answer", {"answer": "yes"})[0] == 202


def test_one_factory_at_several_paths_is_one_holder_of_its_repos(chats, tmp_path):
    for args in (("init", "-q"), ("remote", "add", "origin", "https://github.com/org/inst.git"), ("add", "."), ("commit", "-qm", "all"),
                 ("worktree", "add", "-q", "--detach", str(tmp_path / "linked"))):
        git(chats.root, *args)
    git(tmp_path, "clone", "-q", str(chats.root), "clone")
    git(tmp_path / "clone", "remote", "set-url", "origin", "https://github.com/org/inst.git")
    assert len(serving.check(hq, [chats.root, tmp_path / "linked", tmp_path / "clone", chats.two], None)["repos"]) == 4


def test_permission_card_waits_for_the_pick(chats):
    chats.start()
    c = chats.call("POST", "/api/chats", {"text": "needs permission", "permissions": "ask"})[1]
    evs = chats.chat_events(c["id"], lambda evs: snapshots(evs))
    [(card_id, card)] = snapshots(evs).items()
    assert card["kind"] == "permission" and card["state"] == "waiting"
    state_chat = chats.call("GET", "/api/state")[1]["chats"][0]
    assert state_chat["status"] == "waiting" and state_chat["question"] == "Permission: Edit spec.md"
    inbox_chats = chats.call("GET", "/api/inbox?everyone=1")[1]["chats"]
    assert [x["id"] for x in inbox_chats] == [c["id"]]
    assert [b["action"]["event"]["context"]["option"] for b in buttons(card)] == ["allow", "reject"]
    assert chats.call("POST", f"/api/chats/{c['id']}/permission", {"card": card_id, "option": "maybe"})[0] == 409
    code, answered = chats.call("POST", f"/api/chats/{c['id']}/permission", {"card": card_id, "option": "allow"})
    assert code == 202 and answered["status"] != "waiting" and answered["question"] is None
    evs = chats.chat_events(c["id"], finished(1))
    assert evs[-1]["result"]["status"] == "idle" and snapshots(evs)[card_id]["state"] == "answered"
    assert not buttons(snapshots(evs)[card_id])
    assert {"outcome": "selected", "optionId": "allow"} in [line.get("permission", {}).get("outcome") for line in
                                                           chats.acp()]
    # Cancel settles an open request as cancelled, clears waiting at once, and the agent hears it.
    chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "permission again"})
    chats.chat_events(c["id"], lambda evs: len(snapshots(evs)) == 2)
    assert chats.call("GET", "/api/state")[1]["chats"][0]["status"] == "waiting"
    code, cancelled = chats.call("POST", f"/api/chats/{c['id']}/cancel", {})
    assert code == 202 and cancelled["status"] != "waiting" and cancelled["question"] is None
    evs = chats.chat_events(c["id"], finished(2))
    assert list(snapshots(evs).values())[-1]["state"] == "cancelled"
    assert any(line.get("permission") == {"outcome": {"outcome": "cancelled"}} for line in chats.acp())


def test_spec_in_chat_opens_a_chat_for_the_issue(chats):
    chats.start()
    code, c = chats.call("POST", "/api/chats", {"issue": "org/demo#12"})
    assert code == 201 and c["issue"] == "org/demo#12" and c["factory"] == "inst"
    evs = chats.chat_events(c["id"], finished(1))
    assert next(e["delta"] for e in evs if e["type"] == "TEXT_MESSAGE_CONTENT") == \
        "jflow spec https://github.com/org/demo/issues/12"
    [start] = snapshots(evs).values()
    assert buttons(start)[0]["action"]["event"]["context"]["target"] == "org/demo#12"
    spec = cards.card(2, "Write the spec first: jflow spec #12. no spec.md.")
    [button] = [x for x in cards.messages("card_x", {"id": "card_x", **spec, "target": "org/demo#12"})[1]
                ["updateComponents"]["components"] if x["component"] == "Button"]
    assert button["action"]["event"] == {"name": "spec_chat", "context": {"target": "org/demo#12"}}


def test_chats_live_in_memory_behind_the_same_guards(chats):
    before = {p for p in chats.root.parent.rglob("*") if ".git" not in p.parts}
    chats.start("--factory", str(chats.two))
    one = chats.call("POST", "/api/chats", {"text": "first factory"})[1]
    two = chats.call("POST", "/api/chats", {"factory": "two", "text": "second factory"})[1]
    for c, text in ((one, "first factory"), (two, "second factory")):
        evs = chats.chat_events(c["id"], finished(1))  # a reload replays the same history
        said = "".join(e["delta"] for e in evs if e["type"] == "TEXT_MESSAGE_CONTENT")
        assert said == f"{text}You said: {text}"
    listed = chats.call("GET", "/api/state")[1]["chats"]
    assert {c["id"] for c in listed} == {one["id"], two["id"]}
    for c in listed:  # when the session opened and last moved, as UTC ISO 8601
        assert c["started_at"].endswith("+00:00") and c["started_at"] <= c["updated_at"]
    assert {p for p in chats.root.parent.rglob("*") if ".git" not in p.parts} == before
    assert chats.call("POST", "/api/chats", {"text": "x"}, {"Origin": "http://evil.example"})[0] == 403
    assert chats.call("GET", f"/api/chats/{one['id']}/events", headers={"Host": "evil.example"})[0] == 403
    req = urllib.request.Request(f"{chats.url}/api/chats/{one['id']}/messages", data=b"text=x", method="POST",
                                 headers={"Content-Type": "text/plain"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    assert e.value.code == 415
    assert chats.call("POST", "/api/chats/chat_000000000000/messages", {"text": "x"})[0] == 404
    pid = chats.acp()[0]["pid"]
    chats.stop()
    assert not os.path.exists(f"/proc/{pid}")


def test_issue_refs_are_explicit_and_line_level():
    repos = ["org/demo", "org/two"]
    text = "see org/two#42 and https://github.com/org/demo/issues/7\nnot other/x#1, #9 or org/two#42 again"
    assert chat.issue_refs(text, repos) == [("org/two", 42), ("org/demo", 7)]
    assert chat.issue_refs("next: #9", ["org/demo"]) == [("org/demo", 9)]


def test_permission_modes_defaults_and_live_switch(chats, tmp_path):
    config = tmp_path / "config" / "hq"
    config.mkdir(parents=True)
    (config / "factories.yml").write_text(yaml.safe_dump({"chat_permissions": "auto-read"}))
    chats.start()
    state = chats.call("GET", "/api/state")[1]
    assert state["default_permissions"] == "auto-read"
    assert state["factories"][0]["seat"] == {"harness": "claude-code", "model": "m-spec", "vendor": "anthropic",
                                             "effort": "high"}
    # auto-read approves read permissions automatically, with no blocking card, and asks on edits.
    c = chats.call("POST", "/api/chats", {"text": "read-permission check"})[1]
    assert c["permissions"] == "auto-read" and c["seat"]["model"] == "m-spec"
    evs = chats.chat_events(c["id"], finished(1))
    assert not snapshots(evs)
    assert any(e["type"] == "CUSTOM" and e["name"] == "chat.permission" for e in evs)
    # An edit still waits on a permission card; switching the chat to auto approves it immediately.
    chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "needs permission"})
    evs = chats.chat_events(c["id"], lambda evs: snapshots(evs))
    [(card_id, card)] = snapshots(evs).items()
    assert card["kind"] == "permission" and card["state"] == "waiting"
    assert chats.call("GET", "/api/state")[1]["chats"][0]["status"] == "waiting"
    assert chats.call("POST", f"/api/chats/{c['id']}/permissions", {"mode": "bogus"})[0] == 400
    code, updated = chats.call("POST", f"/api/chats/{c['id']}/permissions", {"mode": "auto"})
    assert code == 202 and updated["permissions"] == "auto" and updated["status"] != "waiting" and updated["question"] is None
    evs = chats.chat_events(c["id"], finished(2))
    assert snapshots(evs)[card_id]["state"] == "answered"
    # A subsequent edit auto-approves with no new card.
    chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "needs permission again"})
    evs = chats.chat_events(c["id"], finished(3))
    assert len(snapshots(evs)) == 1


def test_cli_chat_permissions_overrides_config(chats, tmp_path):
    config = tmp_path / "config" / "hq"
    config.mkdir(parents=True)
    (config / "factories.yml").write_text(yaml.safe_dump({"chat_permissions": "ask"}))
    chats.start("--chat-permissions", "auto")
    assert chats.call("GET", "/api/state")[1]["default_permissions"] == "auto"
    c = chats.call("POST", "/api/chats", {"text": "needs permission"})[1]
    assert c["permissions"] == "auto"
    evs = chats.chat_events(c["id"], finished(1))
    assert not snapshots(evs)
    assert {"outcome": "selected", "optionId": "allow"} in [line.get("permission", {}).get("outcome")
                                                           for line in chats.acp()]


def starts(evs):
    return [buttons(s)[0]["action"]["event"]["context"]["target"] for s in snapshots(evs).values()
            if s["kind"] == "start"]


GATE = {"org/demo#10": READY, "org/demo#11": {"state": "open", "labels": [{"name": "todo"}]},
        "org/demo#12": {"state": "closed", "labels": [{"name": "ready-for-agent"}]},
        "org/demo#13": {"state": "open", "labels": ["ready-for-agent"], "pull_request": {"url": "x"}}}


def test_start_run_only_for_open_ready_issues(chats, monkeypatch):
    monkeypatch.setenv("STUB_ACP_REPLY", "Open: #10, #11, #12 and #13.")
    chats.issues(GATE)
    chats.start()
    c = chats.call("POST", "/api/chats", {"text": "which?"})[1]
    assert starts(chats.chat_events(c["id"], finished(1))) == ["org/demo#10"]


def test_spec_in_chat_waits_for_ready_for_agent(chats, tmp_path):
    chats.issues({"org/demo#12": {"state": "open", "labels": []}})
    chats.start()
    c = chats.call("POST", "/api/chats", {"issue": "org/demo#12"})[1]
    assert starts(chats.chat_events(c["id"], finished(1))) == []
    chats.issues({"org/demo#12": READY})
    chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "spec is posted"})
    assert starts(chats.chat_events(c["id"], finished(2))) == ["org/demo#12"]
    chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "org/demo#12 again"})
    assert starts(chats.chat_events(c["id"], finished(3))) == ["org/demo#12"]
    asked = [json.loads(line)[-1] for line in (tmp_path / "gh.jsonl").read_text().splitlines()]
    assert asked == ["repos/org/demo/issues/12"] * 2  # never asked again once offered


def test_a_failing_gh_skips_the_card_and_ends_the_turn(chats, monkeypatch):
    monkeypatch.setenv("STUB_ACP_REPLY", "Next is #10.")
    monkeypatch.setenv("STUB_GH_ISSUES", "/nonexistent/issues.json")  # the stub gh then exits non-zero
    chats.start()
    c = chats.call("POST", "/api/chats", {"text": "next?"})[1]
    evs = chats.chat_events(c["id"], finished(1))
    assert starts(evs) == [] and "RUN_ERROR" not in types(evs)
    assert evs[-1]["result"]["status"] == "idle"
    assert "".join(e["delta"] for e in evs if e["type"] == "TEXT_MESSAGE_CONTENT").endswith("Next is #10.")


def test_a_named_issue_gets_its_card_once_ready_on_a_later_turn(chats, monkeypatch):
    monkeypatch.setenv("STUB_ACP_REPLY", "Noted: {text}")
    chats.issues({"org/demo#11": {"state": "open", "labels": []}})
    chats.start()
    c = chats.call("POST", "/api/chats", {"text": "look at #11"})[1]
    assert starts(chats.chat_events(c["id"], finished(1))) == []
    chats.issues({"org/demo#11": READY})
    chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "anything else?"})
    assert starts(chats.chat_events(c["id"], finished(2))) == ["org/demo#11"]


def test_a_turn_that_ends_while_ownership_cannot_be_read_asks_github_later(chats, monkeypatch, tmp_path):  # #357
    monkeypatch.setenv("STUB_ACP_REPLY", "Noted: {text}" + " and so on" * 160)  # about two seconds
    chats.issues({"org/demo#10": READY})
    chats.start()
    c = chats.call("POST", "/api/chats", {"text": "look at #10"})[1]
    file = tmp_path / "config" / "hq" / "factories.yml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("hqs: [{id: unfinished}]")
    assert chats.call("GET", f"/api/chats/{c['id']}")[0] == 503
    time.sleep(4)
    assert not (tmp_path / "gh.jsonl").exists()
    file.unlink()
    evs = chats.chat_events(c["id"], finished(1), timeout=2)  # it ended meanwhile
    assert starts(evs) == [] and not (tmp_path / "gh.jsonl").exists()
    chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "and now?"})
    assert starts(chats.chat_events(c["id"], finished(2))) == ["org/demo#10"]


def test_cancel_during_the_github_lookup_cancels_the_turn(chats, monkeypatch, tmp_path):
    monkeypatch.setenv("STUB_ACP_REPLY", "Noted: {text}")
    monkeypatch.setenv("STUB_GH_PAUSE", "2")
    chats.issues({"org/demo#10": READY})
    chats.start()
    c = chats.call("POST", "/api/chats", {"text": "start #10"})[1]
    deadline = time.time() + 10
    while not (tmp_path / "gh.jsonl").exists():
        assert time.time() < deadline
        time.sleep(0.05)
    assert chats.call("POST", f"/api/chats/{c['id']}/cancel", {})[0] == 202
    evs = chats.chat_events(c["id"], finished(1))
    assert starts(evs) == [] and evs[-1]["result"]["status"] == "cancelled"
    chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "and now?"})
    assert starts(chats.chat_events(c["id"], finished(2))) == ["org/demo#10"]  # the reply names no issue


def in_runs(evs):
    """Every event sits inside a run, as the page's AG-UI client requires: it drops the stream on one between runs."""
    running = False
    for e in evs:
        if e["type"] == "RUN_STARTED":
            running = True
        elif not running:
            return False
        elif e["type"] in ("RUN_FINISHED", "RUN_ERROR"):
            running = False
    return True


def test_chat_start_rechecks_hq_labels_before_sending_conductor(chats, tmp_path, monkeypatch):
    link_strict_hq(chats, tmp_path, monkeypatch)
    (org := tmp_path / "hq-org" / "org.yml").write_text(org.read_text().replace("different_vendors: true", "different_vendors: false"))
    monkeypatch.setenv("STUB_ACP_REPLY", "Next is org/demo#7.")
    chats.start()
    cid = chats.call("POST", "/api/chats", {"text": "what next?"})[1]["id"]
    [card] = snapshots(chats.chat_events(cid, finished(1)))
    path = f"/api/chats/{cid}/start"
    for issues in ({"org/demo#7": {"labels": [{"name": "zero-human-merge"}]}}, {}):
        chats.issues(issues)
        code, result = chats.call("POST", path, {"card": card})
        assert code == 400 and "zero_human_merge: false" in result["error"]
        assert snapshots(chats.chat_events(cid, finished(1)))[card]["state"] == "waiting"
    chats.issues({"org/demo#7": READY})
    assert chats.call("POST", path, {"card": card})[0] == 202
    events = chats.chat_events(cid, finished(2))
    assert snapshots(events)[card]["state"] == "started"
    assert sum(e.get("delta") == "conductor https://github.com/org/demo/issues/7" for e in events) == 1
    assert chats.call("POST", path, {"card": card})[0] == 409


def test_start_run_continues_conductor_in_the_same_chat(chats, monkeypatch):
    """#189: Start run is the chat's next turn on the same ACP session, never a separate run thread; a click while
    the chat answers is 409 and leaves the card waiting; a started card settles, refuses a repeat and is not offered
    again when the conductor's reply names its issue."""
    monkeypatch.setenv("STUB_ACP_REPLY", "Next is org/two#42.")
    chats.start("--factory", str(chats.two))
    two = chats.call("GET", "/api/state")[1]["factories"][1]["id"]
    c = chats.call("POST", "/api/chats", {"factory": two, "text": "what next?", "permissions": "ask"})[1]
    [card_id] = snapshots(chats.chat_events(c["id"], finished(1)))
    start = f"/api/chats/{c['id']}/start"
    chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "needs permission"})
    evs = chats.chat_events(c["id"], lambda evs: len(snapshots(evs)) == 2)
    perm = next(k for k, v in snapshots(evs).items() if v["kind"] == "permission")
    code, body = chats.call("POST", start, {"card": card_id})
    assert code == 409 and "already answering" in body["error"]
    chats.call("POST", f"/api/chats/{c['id']}/permission", {"card": perm, "option": "allow"})
    evs = chats.chat_events(c["id"], finished(2))
    assert snapshots(evs)[card_id]["state"] == "waiting" and len(buttons(snapshots(evs)[card_id])) == 1
    assert chats.call("POST", start, {"card": card_id})[0] == 202
    evs = chats.chat_events(c["id"], finished(3))
    said = [e["delta"] for e in evs if e["type"] == "TEXT_MESSAGE_CONTENT"]
    assert "conductor https://github.com/org/two/issues/42" in said and evs[-1]["result"]["status"] == "idle"
    prompts = [line["params"] for line in chats.acp() if line.get("method") == "session/prompt"]
    assert prompts[-1]["prompt"][0]["text"] == "conductor https://github.com/org/two/issues/42"
    assert len({p["sessionId"] for p in prompts}) == 1 and len({line["pid"] for line in chats.acp()}) == 1
    card = snapshots(evs)[card_id]
    assert [v["kind"] for v in snapshots(evs).values()] == ["start", "permission"]
    assert card["state"] == "started" and not buttons(card) and "Started" in json.dumps(card)
    assert in_runs(evs)
    assert chats.call("POST", start, {"card": card_id})[0] == 409
    assert chats.call("POST", start, {"card": "nope"})[0] == 409
    assert chats.call("GET", "/api/state")[1]["threads"] == []


def test_unset_chat_permissions_default_to_auto(chats):
    chats.start()
    assert chats.call("GET", "/api/state")[1]["default_permissions"] == "auto"
    assert chats.call("GET", "/api/settings")[1]["default_permissions"] == "auto"
    c = chats.call("POST", "/api/chats", {"text": "needs permission"})[1]
    assert c["permissions"] == "auto"
    assert not snapshots(chats.chat_events(c["id"], finished(1)))


@pytest.mark.parametrize("seed", [{"paths": {"org/x": "/nowhere"}, "t3": {"open_mode": "desktop"}}, None])
def test_settings_saves_the_default_chat_permissions(chats, tmp_path, seed):
    """Settings writes chat_permissions to factories.yml, keeps its other keys, and new chats use it at once (#191)."""
    file = tmp_path / "config" / "hq" / "factories.yml"
    if seed is not None:
        file.parent.mkdir(parents=True)
        file.write_text(yaml.safe_dump(seed))
    chats.start()
    code, body = chats.call("POST", "/api/settings/permissions", {"mode": "auto-read"})
    assert code == 200 and body["default_permissions"] == "auto-read"
    assert yaml.safe_load(file.read_text()) == {**(seed or {}), "chat_permissions": "auto-read"}
    assert [p.name for p in file.parent.iterdir()] == ["factories.yml"]  # no temporary file left behind
    assert chats.call("GET", "/api/state")[1]["default_permissions"] == "auto-read"
    assert chats.call("POST", "/api/chats", {"text": "hi"})[1]["permissions"] == "auto-read"
    assert chats.call("POST", "/api/chats", {"issue": "org/demo#7"})[1]["permissions"] == "auto-read"
    chats.stop()
    chats.start()
    assert chats.call("GET", "/api/settings")[1]["default_permissions"] == "auto-read"


def test_settings_refuses_bad_permission_writes(chats, tmp_path):
    file = tmp_path / "config" / "hq" / "factories.yml"
    chats.start()
    path = "/api/settings/permissions"
    assert chats.call("POST", path, {"mode": "bogus"})[0] == 400
    assert chats.call("POST", path, {"mode": "ask"}, {"Origin": "https://evil.example"})[0] == 403
    assert chats.call("POST", path, {"mode": "ask"}, {"Host": "evil.example"})[0] == 403
    req = urllib.request.Request(chats.url + path, data=b'{"mode": "ask"}', method="POST",
                                 headers={"Content-Type": "text/plain"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    assert e.value.code == 415 and not file.exists()
    file.parent.mkdir(parents=True)
    for bad in (b"- a list\n- not a mapping\n", b"factories: [unclosed\n", b"[]\n", b"false\n", b"0\n", b"''\n",
                b"null\n", b"~\n"):
        file.write_bytes(bad)
        code, body = chats.call("POST", path, {"mode": "ask"})
        assert code == 503 and "factories.yml" in body["error"] and file.read_bytes() == bad
        assert chats.call("GET", "/api/state") == (503, body)
    file.unlink()
    assert chats.call("GET", "/api/state")[1]["default_permissions"] == "auto"


AGY_INHERITED = {
    "SSH_CONNECTION": "10.0.0.1 12345 10.0.0.2 22",
    "GEMINI_HOME": "/tmp/fake-gemini",
    "ANTIGRAVITY_APP_DATA_DIR": "/tmp/fake-agy-data",
    "AGY_ACP_FORCE_FILE_STORAGE": "1",
    "SECURE_KEY_CONTAINER_BACKEND": "file",
}


def install_acp_stubs(bin_dir: Path, *names: str):
    for name in names:
        stub = bin_dir / name
        stub.write_text(f"#!/bin/sh\nexec {sys.executable} {STUB} \"$@\"\n")
        stub.chmod(0o755)


def test_agy_acp_strips_inherited_env(chats, tmp_path, monkeypatch):
    """Proof row 1: launch() and hq web strip the five SSH/Antigravity vars for agy acp without mutating os.environ."""
    for key, value in {**AGY_INHERITED, "KEEP_ME": "1", "STUB_ACP_LOG_ENV": "1"}.items():
        monkeypatch.setenv(key, value)
    args, meta, env = chat.launch({"command": ["agy", "acp", "--stdio"], "model": "m-spec", "effort": "high"})
    assert args == ["agy", "acp", "--stdio"] and meta is None
    assert AGY_INHERITED.keys().isdisjoint(env) and env["KEEP_ME"] == "1"
    assert {k: os.environ.get(k) for k in AGY_INHERITED} == AGY_INHERITED

    install_acp_stubs(tmp_path / "bin", "agy")
    (chats.root / "roster.yml").write_text(yaml.safe_dump({
        "schema_version": 1,
        "seats": {"spec": {"harness": "antigravity", "model": "m-spec", "vendor": "google", "effort": "high"}},
    }))
    chats.start("--factory", str(chats.two))
    c_agy = chats.call("POST", "/api/chats", {"text": "hello agy"})[1]
    assert chats.chat_events(c_agy["id"], finished(1))[-1]["result"]["status"] == "idle"
    c_other = chats.call("POST", "/api/chats", {"factory": "two", "text": "hello claude"})[1]
    assert chats.chat_events(c_other["id"], finished(1))[-1]["result"]["status"] == "idle"
    agy_init, claude_init = [line for line in chats.acp() if line.get("method") == "initialize"]
    assert agy_init["argv"] == ["acp", "--stdio"]
    assert AGY_INHERITED.keys().isdisjoint(agy_init["env"]) and agy_init["env"]["KEEP_ME"] == "1"
    assert {k: claude_init["env"].get(k) for k in AGY_INHERITED} == AGY_INHERITED


def test_google_jflow_config_and_reopen_strip_agy_env(chats, tmp_path, monkeypatch):
    """Proof row 2: .jflow/config.json with vendor: google and a restarted agy acp after Close strip all five vars."""
    for key, value in {**AGY_INHERITED, "KEEP_ME": "1", "STUB_ACP_LOG_ENV": "1"}.items():
        monkeypatch.setenv(key, value)
    install_acp_stubs(tmp_path / "bin", "agy")
    (chats.root / "roster.yml").unlink()
    (chats.root / ".jflow").mkdir(exist_ok=True)
    (chats.root / ".jflow" / "config.json").write_text(json.dumps({
        "schema_version": 1,
        "seats": {"spec": {"model": "m-spec", "vendor": "google", "effort": "high"}},
    }))
    chats.start()
    c = chats.call("POST", "/api/chats", {"text": "first turn"})[1]
    assert chats.chat_events(c["id"], finished(1))[-1]["result"]["status"] == "idle"
    assert chats.call("POST", f"/api/chats/{c['id']}/close", {})[0] == 202
    assert chats.call("POST", f"/api/chats/{c['id']}/messages", {"text": "second turn"})[0] == 202
    assert chats.chat_events(c["id"], finished(2))[-1]["result"]["status"] == "idle"
    inits = [line for line in chats.acp() if line.get("method") == "initialize"]
    assert len(inits) == 2 and inits[0]["pid"] != inits[1]["pid"]
    for init in inits:
        assert init["argv"] == ["acp", "--stdio"]
        assert AGY_INHERITED.keys().isdisjoint(init["env"]) and init["env"]["KEEP_ME"] == "1"


def test_non_agy_harnesses_keep_inherited_env_and_options(chats, tmp_path, monkeypatch):
    """Proof row 3: claude-agent-acp, codex-acp, and copilot keep all five vars and their launch options."""
    for key, value in {**AGY_INHERITED, "KEEP_ME": "1", "STUB_ACP_LOG_ENV": "1"}.items():
        monkeypatch.setenv(key, value)
    install_acp_stubs(tmp_path / "bin", "codex-acp", "copilot")
    (chats.two / "roster.yml").write_text(yaml.safe_dump({
        "schema_version": 1,
        "seats": {"spec": {"model": "m-spec", "vendor": "openai", "effort": "high"}},
    }))
    three = factory(chats.root.parent, "three", "org/three")
    (three / "roster.yml").write_text(yaml.safe_dump({
        "schema_version": 1,
        "seats": {"spec": {"harness": "copilot-cli", "model": "m-spec", "vendor": "github", "effort": "high"}},
    }))
    chats.start("--factory", str(chats.two), "--factory", str(three))
    for fid in ("inst", "two", "three"):
        c = chats.call("POST", "/api/chats", {"factory": fid, "text": f"hi {fid}"})[1]
        assert chats.chat_events(c["id"], finished(1))[-1]["result"]["status"] == "idle"
    acp = chats.acp()
    inits = [line for line in acp if line.get("method") == "initialize"]
    news = [line for line in acp if line.get("method") == "session/new"]
    assert len(inits) == 3 and len(news) == 3
    for init in inits:
        assert {k: init["env"].get(k) for k in AGY_INHERITED} == AGY_INHERITED
        assert init["env"]["KEEP_ME"] == "1"
    assert news[0]["params"]["_meta"]["claudeCode"]["options"] == {"model": "m-spec", "effort": "high"}
    assert json.loads(inits[1]["env"]["CODEX_CONFIG"]) == {"model": "m-spec", "model_reasoning_effort": "high"}
    assert inits[2]["argv"] == ["--acp", "--stdio"]
