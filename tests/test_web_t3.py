"""hq web's optional T3 Code bridge over HTTP MCP (#176), against the stub in t3_stub.py."""
import argparse
import contextlib
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml
from t3_stub import ENV, Stub
from test_conduct import HQ, instance, offline_gh, target_repo
from test_web import finished, types
from test_web_chat import READY, SEAT, chats, snapshots, web  # noqa: F401 - chats and web are fixtures, used by name

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cli"))
import hq
import hq_web
from hq_web import cards, chat, t3

TOKEN = "t3tok-SECRETVALUE-123"
TEST_POLL = 0.05
TEST_IDLE_POLL = 0.1
TEST_LIST_POLL = 0.15
TEST_GONE = 0.05
TEST_KEEP_ALIVE = 1.0


def wait_until(predicate, timeout=10, step=0.02):
    deadline = time.time() + timeout
    while not predicate():
        assert time.time() < deadline
        time.sleep(step)


@pytest.fixture(scope="module")
def _bridge_template(tmp_path_factory):
    """Build the base factory instance and org/demo checkout once per module; `bridge` copies them per test."""
    base = tmp_path_factory.mktemp("t3_bridge_template")
    inst = instance(base, repos=["org/demo"])
    (inst / "roster.yml").write_text(yaml.safe_dump(SEAT))
    target_repo(base / "work" / "demo", "org/demo")
    return base


@pytest.fixture
def bridge(_bridge_template, tmp_path, monkeypatch):
    """In-process hq web server over HTTP/SSE with $HQ_T3_TOKEN set, fast test poll intervals, and a T3 Stub."""
    offline_bin = tmp_path / "offline-bin"
    offline_gh(offline_bin)
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@t", "XDG_STATE_HOME": str(tmp_path / "state"),
                       "XDG_CONFIG_HOME": str(tmp_path / "config"), "USER": "tester",
                       "GITHUB_REPOSITORY": "org/inst",
                       "GH_TOKEN": "", "HQ_T3_TOKEN": TOKEN,
                       "PATH": f"{offline_bin}{os.pathsep}{os.environ['PATH']}"}.items():
        monkeypatch.setenv(key, value)
    for key in ("HQ_ROOT", "HQ_T3_URL", "GH_HOST"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(t3, "CONVERSATIONS", True)  # off in hq web until #397
    monkeypatch.setattr(t3, "POLL", TEST_POLL)
    monkeypatch.setattr(t3, "IDLE_POLL", TEST_IDLE_POLL)
    monkeypatch.setattr(t3, "LIST_POLL", TEST_LIST_POLL)
    monkeypatch.setattr(hq_web, "GONE", TEST_GONE)
    monkeypatch.setattr(hq_web, "KEEP_ALIVE", TEST_KEEP_ALIVE)

    shutil.copytree(_bridge_template / "work", tmp_path / "work")
    inst, demo = tmp_path / "work" / "inst", tmp_path / "work" / "demo"
    issues_map = {f"{repo}#{n}": READY for repo, n in [("org/two", 42), ("org/demo", 12), ("org/demo", 7)]}

    def fake_cards_gh(*args):
        path = args[-1].split("/") if args else []
        key = f"{path[1]}/{path[2]}#{path[4]}" if len(path) == 5 and path[3] == "issues" else ""
        if args[:1] != ("api",) or key not in issues_map:
            raise subprocess.CalledProcessError(1, ["gh", *args], stderr="gh: not found")
        return issues_map[key]

    def fake_hq_gh(*args, parse_json=False):
        raise hq.HqError("gh: offline stub")

    monkeypatch.setattr(cards, "gh", fake_cards_gh)
    monkeypatch.setattr(hq, "gh", fake_hq_gh)
    stubs = []
    servers = []

    class Client:
        root, checkout, url = inst, demo, ""

        def issues(self, found):
            issues_map.clear()
            issues_map.update(found)

        def stub(self, **kw):
            stubs.append(Stub(TOKEN, **kw))
            return stubs[-1]

        def start(self, *extra):
            t3_url = extra[1] if len(extra) >= 2 and extra[0] == "--t3-url" else None
            a = argparse.Namespace(root=str(inst), port=0, no_open=True, conductor=None, config=None, jflow=None,
                                   factory=[], allow_host=[], chat_permissions=None, t3_url=t3_url)
            root = inst.resolve()
            perms = chat.default_permissions(hq, None)
            found = t3.settings(hq, t3_url, chat.read_factories_config(hq))
            skipped = []
            console = hq_web.Console(hq, a, chat.discover(hq, root, [], skipped), perms, found)
            console.load_threads(initial=True, wait=True)
            console.start_poller()
            server = hq_web.ThreadingHTTPServer((hq_web.HOST, 0), hq_web.Handler)
            server.daemon_threads = True
            server.console = console
            server.allowed_hosts = set()
            url = f"http://{hq_web.HOST}:{server.server_address[1]}"
            console.skipped, console.url, console.allowed_hosts = skipped, url + "/", set()
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            thread.start()
            servers.append((server, console, thread))
            self.url = url
            return self

        def stop(self):
            if not servers:
                return
            server, console, thread = servers.pop()
            server.shutdown()
            server.server_close()
            thread.join(5)
            console.stop_all()

        def call(self, method, path, body=None, headers=None):
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(self.url + path, data=data, method=method, headers={
                "Content-Type": "application/json", **(headers or {})})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read() or b"null")
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"null")

        def chat_events(self, cid, until, timeout=15):
            got, req = [], urllib.request.Request(f"{self.url}/api/chats/{cid}/events")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                deadline = time.time() + timeout
                for raw in r:
                    if raw.startswith(b"data: "):
                        got.append(json.loads(raw[6:]))
                        if until(got):
                            return got
                    assert time.time() < deadline, got
            raise AssertionError(got)

    client = Client()
    yield client
    while servers:
        client.stop()
    for s in stubs:
        s.close()


def factories_yml(block):
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "hq"
    config.mkdir(parents=True, exist_ok=True)
    (config / "factories.yml").write_text(yaml.safe_dump({"t3": block}))


def said(evs):
    return "".join(e["delta"] for e in evs if e["type"] == "TEXT_MESSAGE_CONTENT")


@pytest.mark.parametrize("sse", [False, True])
def test_chat_runs_as_one_t3_thread(bridge, sse):
    stub = bridge.stub(sse=sse)
    bridge.start("--t3-url", stub.url)
    code, c = bridge.call("POST", "/api/chats", {"text": "what next?", "permissions": "auto-read"})
    assert code == 201 and c["backend"] == "t3"
    evs = bridge.chat_events(c["id"], finished(1))
    assert types(evs)[:4] == ["RUN_STARTED", "TEXT_MESSAGE_START", "TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_END"]
    assert {"TOOL_CALL_START", "TOOL_CALL_END", "TOOL_CALL_RESULT"} <= set(types(evs))
    assert said(evs) == "what next?Turn 1: Next is org/demo#7."
    [start] = snapshots(evs).values()
    assert start["kind"] == "start" and "org/demo#7" in json.dumps(start)
    assert bridge.call("POST", f"/api/chats/{c['id']}/messages", {"text": "and then?"})[0] == 202
    evs = bridge.chat_events(c["id"], finished(2))
    assert said(evs).endswith("and then?Turn 2: Next is org/demo#7.") and len(snapshots(evs)) == 1
    assert evs[-1]["type"] == "RUN_FINISHED" and evs[-1]["result"]["status"] == "idle"
    assert stub.names().count("t3_thread_launch") == 1
    [launch] = stub.args("t3_thread_launch")
    tid = "t-1"
    assert [a["threadId"] for a in stub.args("t3_thread_send")] == [tid, tid]
    assert [a["message"] for a in stub.args("t3_thread_send")] == ["what next?", "and then?"]
    assert launch["projectId"] == stub.projects[-1]["projectId"] and stub.projects[-1]["workspaceRoot"] == \
        str(Path(bridge.root).resolve())
    assert launch["modelSelection"] == {"instanceId": "claudeAgent", "model": "m-spec",
                                        "options": [{"id": "effort", "value": "high"}]}
    assert launch["runtimeMode"] == "auto-accept-edits" and launch["workspaceStrategy"] == {"type": "root"}
    reads = stub.args("t3_thread_read")
    assert all(r["view"] == "activity" and r["maxCharsPerItem"] == t3.MAX_CHARS_PER_ITEM for r in reads)
    assert reads[0]["afterPosition"] == -1
    assert max(r["afterPosition"] for r in reads) > 0  # incremental
    state = bridge.call("GET", "/api/state")[1]
    summary = next(x for x in state["chats"] if x["id"] == c["id"])
    port = stub.url.split(":")[2].split("/")[0]
    assert summary["t3"] == {"threadId": tid, "url": f"http://127.0.0.1:{port}/threads/{ENV}/{tid}"}
    for mode, runtime in (("ask", "approval-required"), ("auto", "full-access"), (None, "full-access")):
        c2 = bridge.call("POST", "/api/chats", {"text": "hi", "permissions": mode})[1]
        bridge.chat_events(c2["id"], finished(1))
        assert stub.args("t3_thread_launch")[-1]["runtimeMode"] == runtime
    assert stub.names().count("t3_project_create") == 1  # the factory's project is found once, then cached


def test_config_reads_env_tokens_only_and_redacts_them(bridge):
    stub = bridge.stub()
    factories_yml({"url": stub.url, "open_mode": "desktop"})
    bridge.start()
    for path in ("/api/settings", "/api/state"):
        code, body = bridge.call("GET", path)
        assert code == 200 and TOKEN not in json.dumps(body) and "SECRETVALUE" not in json.dumps(body)
        assert body["chat_backend"]["backend"] == "t3" and body["chat_backend"]["open_mode"] == "desktop"
        assert body["chat_backend"]["endpoint"] == stub.url.split("/")[2]
    bridge.stop()
    for block, flag, why in (({"url": stub.url, "token": TOKEN}, [], "inline token"),
                             ({}, ["--t3-url", stub.url.replace("http://", f"http://u:{TOKEN}@")], "credentials"),
                             ({"url": stub.url, "open_mode": "tab"}, [], "open_mode")):
        factories_yml(block)
        bad = subprocess.run([sys.executable, str(HQ), "web", "--port", "0", "--no-open", *flag], cwd=bridge.root,
                             capture_output=True, text=True, timeout=10)
        assert bad.returncode != 0 and "serving" not in bad.stdout and TOKEN not in bad.stderr, (why, bad.stderr)
    factories_yml({})
    unauthorized = bridge.stub(mode="401")
    bridge.start("--t3-url", unauthorized.url)
    code, body = bridge.call("POST", "/api/chats", {"text": "hello"})
    assert code == 502 and "HTTP 401" in body["error"] and "[redacted]" in body["error"]
    assert TOKEN not in json.dumps(body) and "SECRETVALUE" not in json.dumps(body)
    assert bridge.call("GET", "/api/state")[1]["chats"] == []


def test_cancel_interrupts_the_t3_thread_and_the_next_turn_reuses_it(bridge):
    stub = bridge.stub(mode="slow")
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": "slow, please"})[1]
    bridge.chat_events(c["id"], lambda evs: "TOOL_CALL_START" in types(evs))
    assert bridge.call("POST", f"/api/chats/{c['id']}/cancel", {})[0] == 202
    evs = bridge.chat_events(c["id"], finished(1))
    assert evs[-1]["result"]["status"] == "cancelled" and evs[-1]["outcome"] == {"type": "cancelled"}
    assert types(evs).count("TOOL_CALL_START") == types(evs).count("TOOL_CALL_END")
    assert {a["threadId"] for a in stub.args("t3_thread_interrupt")} == {"t-1"}  # the turn may send it too
    stub.mode = "reply"
    assert bridge.call("POST", f"/api/chats/{c['id']}/messages", {"text": "again"})[0] == 202
    evs = bridge.chat_events(c["id"], finished(2))
    assert evs[-1]["result"]["status"] == "idle" and said(evs).endswith("Turn 2: Next is org/demo#7.")
    assert [a["threadId"] for a in stub.args("t3_thread_send")] == ["t-1", "t-1"]
    assert stub.names().count("t3_thread_launch") == 1


def test_errors_end_with_guidance(bridge):
    down = bridge.stub(mode="502")
    bridge.start("--t3-url", down.url)
    code, body = bridge.call("POST", "/api/chats", {"text": "hello"})
    assert code == 502 and "HTTP 502" in body["error"] and "upstream T3 server is down" in body["error"]
    assert bridge.call("GET", "/api/state")[1]["chats"] == []


def notices(evs):
    return [e for e in evs if e["type"] == "CUSTOM" and e["name"] == "t3.waiting"]


@pytest.mark.parametrize("mode, asked", [("approval", "Run mcp_t3-code_read_issue"),
                                         ("waiting", "Which branch?")])
def test_a_t3_pause_shows_one_notice_and_streams_on_once_answered(bridge, mode, asked):
    """Live T3 Code pauses with status running and pendingRequestCount; older builds say status waiting (#191)."""
    stub = bridge.stub(mode=mode)
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": "hello", "permissions": "ask"})[1]
    bridge.chat_events(c["id"], lambda evs: notices(evs))
    reads = len(stub.args("t3_thread_read"))
    wait_until(lambda: len(stub.args("t3_thread_read")) >= reads + 3)  # it keeps polling while T3 Code waits
    waiting_chat = bridge.call("GET", "/api/state")[1]["chats"][0]
    assert waiting_chat["status"] == "waiting" and asked in (waiting_chat["question"] or "")
    inbox_chats = bridge.call("GET", "/api/inbox?everyone=1")[1]["chats"]
    assert [x["id"] for x in inbox_chats] == [c["id"]]
    stub.answer()
    evs = bridge.chat_events(c["id"], finished(1))
    [notice] = notices(evs)
    assert any(e["type"] == "CUSTOM" and e["name"] == "t3.resumed" for e in evs)
    assert notice["value"]["url"].endswith(f"/threads/{ENV}/t-1") and "Open in T3 Code" in notice["value"]["text"]
    assert asked in notice["value"]["text"]
    assert [e["toolCallName"] for e in evs if e["type"] == "TOOL_CALL_START"] == ["git status"]
    assert said(evs).endswith("Turn 1: Next is org/demo#7.") and evs[-1]["result"]["status"] == "idle"
    settled_chat = bridge.call("GET", "/api/state")[1]["chats"][0]
    assert settled_chat["status"] == "idle" and settled_chat["question"] is None


def test_a_background_wait_is_not_a_pause_and_the_turn_streams_on(bridge):
    """T3 Code says status waiting, with no run, while the agent waits on its own background command: the chat stays
    running with no t3.waiting notice and no question, and the reply from the run that resumes ends the same turn."""
    stub = bridge.stub()
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": "needs background"})[1]
    wait_until(lambda: stub.threads["t-1"].get("background"))
    in_background = bridge.call("GET", "/api/state")[1]["chats"][0]
    assert in_background["status"] == "running" and in_background["question"] is None
    evs = bridge.chat_events(c["id"], finished(1))
    assert not notices(evs) and not any(e["type"] == "CUSTOM" and e["name"] == "t3.resumed" for e in evs)
    assert said(evs).endswith("Turn 1: Next is org/demo#7.") and evs[-1]["result"]["status"] == "idle"
    assert sum(e["type"] == "RUN_STARTED" for e in evs) == 1


def test_cancel_while_t3_waits_interrupts_the_thread(bridge):
    stub = bridge.stub(mode="approval")
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": "hello", "permissions": "ask"})[1]
    bridge.chat_events(c["id"], lambda evs: notices(evs))
    code, cancelled = bridge.call("POST", f"/api/chats/{c['id']}/cancel", {})
    assert code == 202 and cancelled["status"] != "waiting" and cancelled["question"] is None
    evs = bridge.chat_events(c["id"], finished(1))
    assert evs[-1]["result"]["status"] == "cancelled" and len(notices(evs)) == 1
    assert [a["threadId"] for a in stub.args("t3_thread_interrupt")][:1] == ["t-1"]


def test_issue_run_opens_one_t3_thread_on_its_worktree(bridge):
    stub = bridge.stub()
    bridge.start("--t3-url", stub.url)
    worktree = Path(bridge.root).parent / "wt-42"
    subprocess.run(["git", "-C", str(bridge.checkout), "worktree", "add", "-q", "-b", "jflow/42", str(worktree)],
                   check=True)
    path = "/api/threads/org/demo/42/t3"
    assert bridge.call("POST", path, {}, headers={"Origin": "https://evil.example"})[0] == 403
    req = urllib.request.Request(bridge.url + path, data=b"x=1", method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 415
    first, again = bridge.call("POST", path, {}), bridge.call("POST", path, {})
    assert first[0] == again[0] == 200 and first[1]["threadId"] == again[1]["threadId"] and again[1]["reused"]
    [launch] = stub.args("t3_thread_launch")
    assert launch["workspaceStrategy"] == {"type": "existing_worktree", "worktreePath": str(worktree.resolve())}
    assert "draft" not in launch and "message" not in launch and launch["runtimeMode"] == "approval-required"
    assert stub.args("link_issue") == [{"threadId": first[1]["threadId"], "url": "https://github.com/org/demo/issues/42"}]
    assert not stub.args("t3_thread_send")  # idle thread, no turn
    assert first[1]["url"].endswith(f"/threads/{ENV}/{first[1]['threadId']}")
    other = bridge.call("POST", "/api/threads/org/demo/43/t3", {})[1]
    assert stub.args("t3_thread_launch")[-1]["workspaceStrategy"] == {"type": "root"} and other["workspace"] == "root"


@pytest.mark.parametrize("block, want", [
    ({}, "http://127.0.0.1:9/threads/E/T"),
    ({"web_url": "https://t3.example/app/", "thread_url_template": "/t/{threadId}?env={environmentId}"},
     "https://t3.example/app/t/T?env=E"),
    ({"open_mode": "desktop"}, "t3-thread://v2/E/T"),
])
def test_open_links(monkeypatch, block, want):
    monkeypatch.setenv("HQ_T3_TOKEN", TOKEN)
    monkeypatch.delenv("HQ_T3_URL", raising=False)
    b = t3.Bridge(t3.settings(hq, "http://127.0.0.1:9/mcp", {"t3": dict(block, environment_id="E")}), hq.redact)
    assert b.link("T") == want


def test_a_permission_change_after_launch_is_rejected_with_guidance(bridge):
    stub = bridge.stub()
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": "hi", "permissions": "auto"})[1]
    bridge.chat_events(c["id"], finished(1))
    code, body = bridge.call("POST", f"/api/chats/{c['id']}/permissions", {"mode": "ask"})
    assert code == 409 and "T3 Code" in body["error"]
    assert not stub.args("t3_thread_configure")


def test_long_replies_and_paginated_projects_work(bridge):
    long_reply = "A" * 700 + " end"
    stub = bridge.stub(reply=long_reply)
    stub.projects.append({"projectId": "p-existing", "workspaceRoot": str(Path(bridge.root).resolve()), "title": "inst"})
    stub.projects_page = 1
    stub.text_cap = 250  # forces textTruncated + nextTextOffset continuation
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": "hi"})[1]
    evs = bridge.chat_events(c["id"], finished(1))
    assert said(evs) == f"hiTurn 1: {long_reply}"
    assert not stub.args("t3_project_create")  # found on page 2
    assert any(a.get("textOffset") for a in stub.args("t3_thread_read"))


@pytest.mark.parametrize("harness, want_id", [
    ("claude-code", "effort"),
    ("codex", "reasoningEffort"),
    ("antigravity", "thought_level"),
    ("copilot-cli", None),
])
def test_provider_effort_option_ids(bridge, harness, want_id):
    stub = bridge.stub()
    b = t3.Bridge(t3.settings(hq, stub.url, {"t3": {"environment_id": ENV}}), hq.redact)
    b.launch(bridge.root, "t", {"harness": harness, "model": "m", "effort": "high"}, "full-access")
    sel = stub.args("t3_thread_launch")[-1]["modelSelection"]
    if want_id:
        assert sel["options"] == [{"id": want_id, "value": "high"}]
    else:
        assert "options" not in sel


def test_a_token_in_t3_activity_never_reaches_the_page(bridge, monkeypatch):
    long = "L" * 128  # the reply's first, open read ends 110 characters into it (check-2 defect 1)
    monkeypatch.setenv("HQ_T3_TOKEN", long)
    stub = Stub(long, reply=f"{long}{'t' * 100}")
    try:
        bridge.start("--t3-url", stub.url)
        c = bridge.call("POST", "/api/chats", {"text": "hi"})[1]
        evs = bridge.chat_events(c["id"], finished(1))
    finally:
        stub.close()
    assert "LLLL" not in json.dumps(evs)
    assert said(evs) == f"hiTurn 1: [redacted]{'t' * 100}"


def test_every_page_is_read_before_the_turn_ends(bridge):
    stub = bridge.stub()
    stub.page = 1
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": "hi"})[1]
    evs = bridge.chat_events(c["id"], finished(1))
    assert said(evs) == "hiTurn 1: Next is org/demo#7." and len(snapshots(evs)) == 1


def test_two_quick_opens_launch_one_thread(bridge):
    stub = bridge.stub()
    stub.launch_delay = 0.25
    bridge.start("--t3-url", stub.url)
    got = []
    clicks = [threading.Thread(target=lambda: got.append(bridge.call("POST", "/api/threads/org/demo/42/t3", {})))
              for _ in range(2)]
    for t in clicks:
        t.start()
    for t in clicks:
        t.join(15)
    assert [code for code, _ in got] == [200, 200] and len({body["threadId"] for _, body in got}) == 1
    assert stub.names().count("t3_thread_launch") == 1


def test_stopping_hq_web_interrupts_a_running_t3_turn(bridge):
    stub = bridge.stub(mode="slow")
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": "slow, please"})[1]
    bridge.chat_events(c["id"], lambda evs: "TOOL_CALL_START" in types(evs))
    bridge.stop()
    assert {a["threadId"] for a in stub.args("t3_thread_interrupt")} == {"t-1"}  # the turn may send it too


def test_t3_chat_gets_start_run_only_for_ready_issues(bridge):
    from test_web_chat import GATE, starts
    bridge.issues(GATE)
    stub = bridge.stub(reply="Open: #10, #11, #12 and #13.")
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": "which?"})[1]
    assert starts(bridge.chat_events(c["id"], finished(1))) == ["org/demo#10"]


def test_t3_start_run_sends_conductor_on_the_same_thread(bridge):
    """#189: Start run in a T3 chat is the next t3_thread_send on the chat's thread; 409 while a turn runs."""
    from test_web_chat import buttons, in_runs
    stub = bridge.stub()
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": "what next?"})[1]
    [card_id] = snapshots(bridge.chat_events(c["id"], finished(1)))
    start = f"/api/chats/{c['id']}/start"
    stub.mode = "slow"
    bridge.call("POST", f"/api/chats/{c['id']}/messages", {"text": "slow, please"})
    assert bridge.call("POST", start, {"card": card_id})[0] == 409
    bridge.call("POST", f"/api/chats/{c['id']}/cancel", {})
    evs = bridge.chat_events(c["id"], finished(2))
    assert snapshots(evs)[card_id]["state"] == "waiting" and buttons(snapshots(evs)[card_id])
    stub.mode = "reply"
    assert bridge.call("POST", start, {"card": card_id})[0] == 202
    evs = bridge.chat_events(c["id"], finished(3))
    assert said(evs).endswith("conductor https://github.com/org/demo/issues/7Turn 3: Next is org/demo#7.")
    assert [a["message"] for a in stub.args("t3_thread_send")][-1] == "conductor https://github.com/org/demo/issues/7"
    assert {a["threadId"] for a in stub.args("t3_thread_send")} == {"t-1"}
    assert stub.names().count("t3_thread_launch") == 1
    assert len(snapshots(evs)) == 1 and snapshots(evs)[card_id]["state"] == "started"
    assert not buttons(snapshots(evs)[card_id])
    assert in_runs(evs) and bridge.call("POST", start, {"card": card_id})[0] == 409
    assert bridge.call("GET", "/api/state")[1]["threads"] == []


# ---------------------------------------------------------------- OAuth sign-in (#181)

def auth_entries():
    file = Path(os.environ["XDG_CONFIG_HOME"]) / "hq" / "t3-auth.json"
    return json.loads(file.read_text()) if file.exists() else {}


def secrets_of(stub):
    """Every token the OAuth stub has issued, for leak checks."""
    return list(stub.access) + list(stub.refresh_tokens) + [f["token"] for f in stub.revoked]


def consent(authorize_url):
    """The browser's part: open the authorize URL, which consents at once and redirects to the callback."""
    with urllib.request.urlopen(authorize_url, timeout=10) as r:
        return r.status, r.read().decode()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


def callback_of(authorize_url):
    """The redirect the authorization server sends, without following it."""
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.build_opener(NoRedirect).open(authorize_url, timeout=10)
    return e.value.headers["Location"]


def test_cli_login_and_logout_store_and_revoke_tokens_outside_git(bridge, monkeypatch):
    monkeypatch.delenv("HQ_T3_TOKEN")
    stub = bridge.stub(oauth=True)
    login = subprocess.Popen([sys.executable, str(HQ), "t3", "login", "--url", stub.url, "--no-open"], cwd=bridge.root,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    url = next(line for line in login.stdout if line.startswith("http"))
    assert consent(url.strip())[0] == 200
    out, err = login.communicate(timeout=15)
    assert login.returncode == 0, err
    file = Path(os.environ["XDG_CONFIG_HOME"]) / "hq" / "t3-auth.json"
    assert file.stat().st_mode & 0o777 == 0o600
    [entry] = auth_entries().values()
    assert list(auth_entries()) == [stub.url] and entry["access_token"] in stub.access
    assert not any(s in out + err + url for s in secrets_of(stub))
    assert subprocess.run(["git", "status", "--porcelain"], cwd=bridge.root, capture_output=True, text=True).stdout == ""
    out = subprocess.run([sys.executable, str(HQ), "t3", "logout", "--url", stub.url], cwd=bridge.root,
                         capture_output=True, text=True, timeout=15)
    assert out.returncode == 0 and "revoked" in out.stdout, out.stderr
    assert {f["token_type_hint"] for f in stub.revoked} == {"access_token", "refresh_token"}
    assert auth_entries() == {} and not stub.access


def test_hq_web_signs_in_from_settings_refreshes_and_signs_out(bridge, monkeypatch):
    monkeypatch.delenv("HQ_T3_TOKEN")
    stub = bridge.stub(oauth=True)
    bridge.start("--t3-url", stub.url)
    auth = bridge.call("GET", "/api/settings")[1]["chat_backend"]["auth"]
    assert auth["signed_in"] is False and auth["source"] is None
    code, err = bridge.call("POST", "/api/chats", {"text": "hello"})
    assert code == 502 and "hq t3 login" in err["error"]
    assert bridge.call("GET", "/api/state")[1]["chats"] == []
    # Sign in the way Settings does: the page opens authorize_url, T3 Code sends the browser back to hq web.
    code, body = bridge.call("POST", "/api/t3/login", {})
    assert code == 200
    status, page = consent(body["authorize_url"])
    assert status == 200 and "signed in" in page
    auth = bridge.call("GET", "/api/settings")[1]["chat_backend"]["auth"]
    assert auth["signed_in"] is True and auth["source"] == "oauth"
    c = bridge.call("POST", "/api/chats", {"text": "what next?"})[1]
    assert said(bridge.chat_events(c["id"], finished(1))).endswith("Turn 1: Next is org/demo#7.")
    assert bridge.call("POST", "/api/threads/org/demo/42/t3", {})[0] == 200
    first = auth_entries()[stub.url]["access_token"]
    stub.expire()  # T3 Code answers 401 to the stored token: one refresh, then the retry works
    assert bridge.call("POST", "/api/threads/org/demo/43/t3", {})[0] == 200
    assert bridge.call("POST", f"/api/chats/{c['id']}/messages", {"text": "and then?"})[0] == 202
    assert said(bridge.chat_events(c["id"], finished(2))).endswith("Turn 2: Next is org/demo#7.")
    second = auth_entries()[stub.url]
    assert second["access_token"] != first and second["access_token"] in stub.access
    entries = auth_entries()  # an expired token is refreshed before it is sent
    entries[stub.url]["expires_at"] = 1
    (Path(os.environ["XDG_CONFIG_HOME"]) / "hq" / "t3-auth.json").write_text(json.dumps(entries))
    refreshes = len(stub.token_requests)
    assert bridge.call("POST", f"/api/chats/{c['id']}/messages", {"text": "more"})[0] == 202
    assert bridge.chat_events(c["id"], finished(3))[-1]["result"]["status"] == "idle"
    assert len(stub.token_requests) == refreshes + 1 and auth_entries()[stub.url]["expires_at"] > 1
    entries = auth_entries()  # no refresh token: the turn ends naming the way back in
    del entries[stub.url]["refresh_token"]
    (Path(os.environ["XDG_CONFIG_HOME"]) / "hq" / "t3-auth.json").write_text(json.dumps(entries))
    stub.expire()
    assert bridge.call("POST", f"/api/chats/{c['id']}/messages", {"text": "again"})[0] == 202
    evs = bridge.chat_events(c["id"], lambda evs: "RUN_ERROR" in types(evs))
    assert "HTTP 401" in evs[-1]["message"] and "hq t3 login" in evs[-1]["message"]
    code, out = bridge.call("POST", "/api/t3/logout", {})
    assert code == 200 and out["revoked"] and out["chat_backend"]["auth"]["signed_in"] is False
    assert stub.revoked and stub.url not in auth_entries()
    seen = json.dumps([evs, bridge.call("GET", "/api/settings"), bridge.call("GET", "/api/state"), out, body])
    assert not any(s in seen for s in [*secrets_of(stub), first, second["access_token"], second["refresh_token"]])


def test_sign_in_rejects_a_wrong_state_or_issuer_and_cross_site_requests(bridge, monkeypatch):
    monkeypatch.delenv("HQ_T3_TOKEN")
    stub = bridge.stub(oauth=True)
    bridge.start("--t3-url", stub.url)
    for path in ("/api/t3/login", "/api/t3/logout"):
        assert bridge.call("POST", path, {}, headers={"Origin": "https://evil.example"})[0] == 403
        req = urllib.request.Request(bridge.url + path, data=b"x=1", method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=10)
        assert e.value.code == 415
    back = callback_of(bridge.call("POST", "/api/t3/login", {})[1]["authorize_url"])
    for bad in (back.replace("state=", "state=x"), back.replace("iss=", "iss=x"),
                back.replace("iss=", "other=")):  # the server says it sends iss, so a missing one fails too
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(bad, timeout=10)
        assert e.value.code == 400 and "ignored" in e.value.read().decode()
    assert auth_entries() == {}
    with urllib.request.urlopen(back, timeout=10) as r:  # the untouched redirect still signs in
        assert r.status == 200
    assert auth_entries()[stub.url]["access_token"] in stub.access


@pytest.mark.parametrize("mode, why", [("never", "did not start the turn within"),
                                       ("failed", "failed the thread before the turn started")])
def test_a_turn_that_never_starts_ends_with_run_error(bridge, monkeypatch, mode, why):
    monkeypatch.setattr(t3, "STARTUP", 0.15)
    monkeypatch.setattr(t3, "POLL", TEST_POLL)
    stub = bridge.stub(mode=mode)
    b = t3.Bridge(t3.settings(hq, stub.url, {"t3": {"environment_id": ENV}}), hq.redact)
    c = t3.T3Chat(b, {"id": "inst", "root": Path(bridge.root)}, [], {"harness": "claude-code", "model": "m"}, None,
                  "t", "ask")
    c.send("hello")
    done = threading.Event()
    threading.Thread(target=lambda: (c.cond.acquire(), c.cond.wait_for(lambda: c.run_id is None, 10),
                                     c.cond.release(), done.set()), daemon=True).start()
    assert done.wait(10)
    assert c.events[-1]["type"] == "RUN_ERROR" and why in c.events[-1]["message"] and c.status != "running"


def test_the_default_startup_timeout_is_30_seconds():
    assert t3.STARTUP == 30


def test_production_poll_and_sse_defaults_are_unchanged():
    assert (t3.POLL, t3.IDLE_POLL, t3.LIST_POLL, t3.STARTUP, hq_web.KEEP_ALIVE, hq_web.GONE) == (0.4, 2, 3, 30, 15, 0.5)


def test_credentials_entry_reload_is_thread_safe(tmp_path, monkeypatch):
    from hq_web import t3_auth

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("HQ_T3_TOKEN", raising=False)
    url = "http://127.0.0.1:9/mcp"
    creds = t3_auth.Credentials(url, "HQ_T3_TOKEN")
    assert creds.status()["signed_in"] is False
    t3_auth.save({url: {"access_token": "tok-1"}})

    entered, release = threading.Event(), threading.Event()
    real_load = t3_auth.load

    def slow_load():
        entered.set()
        release.wait(5)
        return real_load()

    monkeypatch.setattr(t3_auth, "load", slow_load)
    first = threading.Thread(target=creds.entry, daemon=True)
    first.start()
    assert entered.wait(5)
    got = []
    second = threading.Thread(target=lambda: got.append(creds.status()), daemon=True)
    second.start()
    time.sleep(0.05)
    release.set()
    first.join(5)
    second.join(5)
    assert got == [creds.status()] and got[0]["signed_in"] is True and got[0]["source"] == "oauth"


def test_cancel_during_t3_watcher_poll_still_interrupts(bridge):
    stub = bridge.stub(mode="slow")
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    tid = stub.seed_thread(pid, "t-race", title="Race thread", status="idle")
    b = t3.Bridge(t3.settings(hq, stub.url, {"t3": {"environment_id": ENV}}), hq.redact)
    c = t3.T3Chat(b, {"id": "inst", "root": Path(bridge.root)}, [], {"harness": "claude-code", "model": "m"},
                  None, "t", "ask", thread_id=tid, project_id=pid)
    real_poll = c.poll
    polls = 0

    def cancel_mid_poll(watcher=False):
        nonlocal polls
        res = real_poll(watcher=watcher)
        polls += 1
        if watcher and c.synced and polls >= 1:
            c.cancel()
        return res

    c.poll = cancel_mid_poll
    stub.say("slow, please", tid)
    c.viewer(1)
    try:
        wait_until(lambda: any(e["type"] == "RUN_FINISHED" for e in c.events))
    finally:
        c.stop()
    assert c.events[-1]["result"]["status"] == "cancelled"
    assert [a["threadId"] for a in stub.args("t3_thread_interrupt")] == [tid]


@pytest.mark.parametrize("token", ["K" * 407, "Zq"])  # check-1 defect 1: cut before redaction, or too short to remember
def test_a_401_echoing_a_long_or_short_token_leaks_none_of_it(bridge, monkeypatch, token):
    monkeypatch.setenv("HQ_T3_TOKEN", token)
    stub = Stub(token, mode="401")
    try:
        bridge.start("--t3-url", stub.url)
        code, body = bridge.call("POST", "/api/chats", {"text": "hello"})
    finally:
        stub.close()
    assert code == 502 and "HTTP 401" in body["error"] and token[:8] not in body["error"]


def test_logout_never_repeats_a_token_a_revocation_error_echoes(bridge, monkeypatch):  # check-1 defect 2
    from hq_web import t3_auth
    from urllib.parse import parse_qs, urlsplit
    monkeypatch.delenv("HQ_T3_TOKEN")
    stub = bridge.stub(oauth=True)
    login = t3_auth.Login(stub.url, "http://127.0.0.1:9/callback")
    stub.clients[login.client["client_id"]]["redirect_uris"].append("http://127.0.0.1:9/callback")
    entry = login.finish(parse_qs(urlsplit(callback_of(login.authorize_url)).query))
    stub.revoke_echo = True
    out = subprocess.run([sys.executable, str(HQ), "t3", "logout", "--url", stub.url], cwd=bridge.root,
                         capture_output=True, text=True, timeout=15)
    assert out.returncode == 0 and "HTTP 401" in out.stderr and auth_entries() == {}
    assert entry["refresh_token"] not in out.stdout + out.stderr and entry["access_token"] not in out.stdout + out.stderr


# ---------------------------------------------------------------- two-way sync with T3 Code (#192)

class Watch:
    """A page watching a chat: its SSE stream, read on a thread, from the first event until close()."""

    def __init__(self, client, cid):
        parts = urlsplit(client.url)
        self.conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=30)
        self.conn.request("GET", f"/api/chats/{cid}/events")
        self.resp = self.conn.getresponse()
        assert self.resp.status == 200, self.resp.status
        self.events = []
        self._thread = threading.Thread(target=self.read, daemon=True)
        self._thread.start()

    def read(self):
        with contextlib.suppress(OSError, ValueError):
            for raw in self.resp:
                if raw.startswith(b"data: "):
                    self.events.append(json.loads(raw[6:]))

    def until(self, check, timeout=15):
        deadline = time.time() + timeout
        while not check(self.events):
            assert time.time() < deadline, self.events
            time.sleep(0.02)
        return self.events

    def close(self):
        sock = getattr(getattr(self.resp.fp, "raw", None), "_sock", None) or self.conn.sock
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
            with contextlib.suppress(OSError):
                sock.close()
        self._thread.join(2)
        with contextlib.suppress(OSError):
            self.resp.close()
        with contextlib.suppress(OSError):
            self.conn.close()


def bubbles(evs):
    """(role, text) of each message, in order."""
    roles, texts = {}, {}
    for e in evs:
        if e["type"] == "TEXT_MESSAGE_START":
            roles[e["messageId"]], texts[e["messageId"]] = e["role"], ""
        elif e["type"] == "TEXT_MESSAGE_CONTENT":
            texts[e["messageId"]] += e["delta"]
    return [(roles[m], texts[m]) for m in roles]


def idle_chat(bridge, stub, text="what next?"):
    bridge.start("--t3-url", stub.url)
    c = bridge.call("POST", "/api/chats", {"text": text})[1]
    bridge.chat_events(c["id"], finished(1))
    return c["id"]


def test_a_turn_sent_in_t3_code_streams_into_the_watching_chat_once(bridge):
    """Rows 1 and 3: hq web's own message shows once, the same text typed in T3 Code later shows again."""
    from test_web_chat import in_runs
    stub = bridge.stub()
    cid = idle_chat(bridge, stub, "yes")
    page = Watch(bridge, cid)
    stub.say("yes")
    page.until(finished(2))
    stub.say("hello from T3")
    evs = page.until(finished(3))
    page.close()
    assert bubbles(evs) == [("user", "yes"), ("assistant", "Turn 1: Next is org/demo#7."),
                            ("user", "yes"), ("assistant", "Turn 2: Next is org/demo#7."),
                            ("user", "hello from T3"), ("assistant", "Turn 3: Next is org/demo#7.")]
    assert in_runs(evs) and len(snapshots(evs)) == 1 and evs[-1]["result"]["status"] == "idle"
    assert stub.names().count("t3_thread_send") == 1  # the other two were typed in T3 Code


def test_a_pause_in_a_t3_code_turn_shows_one_notice_and_keeps_polling_unwatched(bridge):
    """Row 2: turn 1 names no ready issue; T3 Code's own turn pauses, then streams on once answered."""
    from test_web_chat import in_runs, starts
    stub = bridge.stub(reply="Nothing is ready.")
    cid = idle_chat(bridge, stub)
    stub.reply = "Next is org/demo#7."
    page = Watch(bridge, cid)
    stub.say("needs approval")
    page.until(lambda evs: notices(evs))
    reads = len(stub.args("t3_thread_read"))
    page.close()
    wait_until(lambda: len(stub.args("t3_thread_read")) >= reads + 3)  # it keeps polling while paused and unwatched
    assert bridge.call("GET", "/api/state")[1]["chats"][0]["status"] == "waiting"
    stub.answer()
    evs = bridge.chat_events(cid, finished(2))
    [notice] = notices(evs)
    assert "Run mcp_t3-code_read_issue" in notice["value"]["text"]
    assert in_runs(evs) and evs[-1]["result"]["status"] == "idle"
    second = evs[[i for i, e in enumerate(evs) if e["type"] == "RUN_STARTED"][1]:]
    assert [e["toolCallName"] for e in second if e["type"] == "TOOL_CALL_START"] == ["git status"]
    assert said(second) == "needs approvalTurn 2: Next is org/demo#7."
    assert starts(second) == ["org/demo#7"]


def status_of(bridge, cid):
    return next(c["status"] for c in bridge.call("GET", "/api/state")[1]["chats"] if c["id"] == cid)


def becomes(bridge, cid, want, timeout=10):
    """Wait, with no page watching, until /api/state shows the chat in status want."""
    deadline = time.time() + timeout
    while status_of(bridge, cid) != want:
        assert time.time() < deadline, (cid, status_of(bridge, cid), want)
        time.sleep(0.02)


def unwatched_pair(bridge, stub):
    """Two idle T3 chats, t-1 and t-2, with their pages gone."""
    first = idle_chat(bridge, stub)
    second = bridge.call("POST", "/api/chats", {"text": "and you?"})[1]["id"]
    bridge.chat_events(second, finished(1))
    time.sleep(3 * TEST_GONE)  # the pages have gone
    return first, second


def test_unwatched_t3_chats_list_each_cycle_and_follow_t3_code(bridge):
    """Rows 1, 2, 3 and 6: one t3_thread_list per cycle and no read while idle; a turn, a pause, a settle and a new
    turn in T3 Code all reach /api/state within 10 s with no page open."""
    stub = bridge.stub()
    first, second = unwatched_pair(bridge, stub)
    lists, reads = stub.names().count("t3_thread_list"), len(stub.args("t3_thread_read"))
    wait_until(lambda: stub.names().count("t3_thread_list") >= lists + 2)
    assert len(stub.args("t3_thread_read")) == reads
    assert all(a.get("projectId") for a in stub.args("t3_thread_list"))
    stub.mode = "slow"
    stub.say("slow, please", "t-2")
    becomes(bridge, second, "running")
    stub.mode = "reply"
    stub.say("needs approval", "t-1")  # status running with pendingRequestCount 1, as live T3 Code pauses
    becomes(bridge, first, "waiting")
    stub.answer()
    becomes(bridge, first, "idle")
    stub.settle("t-1")
    becomes(bridge, first, "closed")
    assert status_of(bridge, second) == "running"
    stub.say("back again", "t-1")
    becomes(bridge, first, "idle")
    evs = bridge.chat_events(first, finished(3))
    assert bubbles(evs)[-2:] == [("user", "back again"), ("assistant", "Turn 3: Next is org/demo#7.")]


def test_a_turn_settled_before_the_next_list_stays_closed(bridge):
    """check-1 defect 1: the settle covers the run it ended, so its unseen run id does not open the chat again."""
    stub = bridge.stub()
    cid = idle_chat(bridge, stub)
    time.sleep(3 * TEST_GONE)  # the page has gone
    stub.say("quick one", done=True)
    stub.settle("t-1")
    becomes(bridge, cid, "closed")
    lists = stub.names().count("t3_thread_list")
    wait_until(lambda: stub.names().count("t3_thread_list") >= lists + 2)
    assert status_of(bridge, cid) == "closed"
    page = Watch(bridge, cid)  # check-2 defect 1: reading that settled turn's history leaves it closed
    evs = page.until(finished(2))
    lists = stub.names().count("t3_thread_list")
    wait_until(lambda: stub.names().count("t3_thread_list") >= lists + 2)
    page.close()
    assert bubbles(evs)[-2:] == [("user", "quick one"), ("assistant", "Turn 2: Next is org/demo#7.")]
    assert status_of(bridge, cid) == "closed"


def test_a_t3_code_turn_on_a_watched_closed_chat_opens_it(bridge):
    """check-1 defect 2: the watcher, not the list, sees the turn first while a page shows the closed chat."""
    stub = bridge.stub()
    cid = idle_chat(bridge, stub)
    stub.settle("t-1")
    becomes(bridge, cid, "closed")
    page = Watch(bridge, cid)
    stub.mode = "slow"
    stub.say("slow, please")
    page.until(lambda evs: types(evs).count("RUN_STARTED") == 2)
    becomes(bridge, cid, "running")
    page.close()


def test_a_thread_past_the_first_list_page_is_still_followed(bridge):
    """check-1 defect 3: newer threads push a tracked one onto page two; the next cycle reads that page."""
    stub = bridge.stub()
    cid = idle_chat(bridge, stub)
    time.sleep(3 * TEST_GONE)  # the page has gone
    stub.list_page = 2
    for n in range(2, 6):  # four newer threads, launched in T3 Code itself
        stub.threads[f"t-{n}"] = dict(stub.threads["t-1"], items=[], turns=0, settled=False, settledAt=None)
    stub.settle("t-1")
    becomes(bridge, cid, "closed", timeout=15)
    assert any(a.get("cursor") for a in stub.args("t3_thread_list"))


def test_close_settles_the_t3_thread_or_fails_and_a_message_reopens_it(bridge):
    """Rows 4, 6 and 7."""
    stub = bridge.stub()
    first, second = unwatched_pair(bridge, stub)
    path = f"/api/chats/{first}/close"
    assert bridge.call("POST", path, {}, headers={"Origin": "https://evil.example"})[0] == 403
    req = urllib.request.Request(bridge.url + path, data=b"x=1", method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 415
    stub.fail_organize = True
    code, body = bridge.call("POST", path, {})
    assert code == 502 and "HTTP 502" in body["error"] and status_of(bridge, first) == "idle"
    stub.fail_organize = False
    assert bridge.call("POST", path, {})[0] == 202 and status_of(bridge, first) == "closed"
    assert stub.args("t3_thread_organize")[-1] == {"environmentId": ENV, "threadId": "t-1", "action": "settle"}
    lists = stub.names().count("t3_thread_list")
    wait_until(lambda: stub.names().count("t3_thread_list") >= lists + 2)  # the settle T3 Code now lists keeps it closed
    assert status_of(bridge, first) == "closed"
    assert bridge.call("POST", f"/api/chats/{first}/messages", {"text": "once more"})[0] == 202
    evs = bridge.chat_events(first, finished(2))
    assert said(evs).endswith("once moreTurn 2: Next is org/demo#7.")
    lists = stub.names().count("t3_thread_list")
    wait_until(lambda: stub.names().count("t3_thread_list") >= lists + 2)  # the old settle does not close it again
    assert status_of(bridge, first) == "idle"
    stub.mode = "slow"
    assert bridge.call("POST", f"/api/chats/{second}/messages", {"text": "slow, please"})[0] == 202
    becomes(bridge, second, "running")
    assert bridge.call("POST", f"/api/chats/{second}/close", {})[0] == 409
    assert status_of(bridge, second) == "running" and not stub.args("t3_thread_interrupt")
    stub.mode = "401"  # list polls refused, echoing the token
    refused = stub.refused
    wait_until(lambda: stub.refused >= refused + 2)
    stub.mode = "reply"
    stub.settle("t-1")
    becomes(bridge, first, "closed")
    state = json.dumps(bridge.call("GET", "/api/state")[1])
    evs = bridge.chat_events(first, finished(2))
    assert "RUN_ERROR" not in types(evs) and TOKEN not in state + json.dumps(evs)


def test_a_running_t3_code_turn_makes_the_chat_busy_and_cancel_interrupts_it(bridge):
    """Row 5."""
    stub = bridge.stub()
    cid = idle_chat(bridge, stub)
    [card] = snapshots(bridge.chat_events(cid, finished(1)))
    page = Watch(bridge, cid)
    stub.mode = "slow"
    stub.say("slow, please")
    page.until(lambda evs: types(evs).count("RUN_STARTED") == 2)
    assert bridge.call("GET", "/api/state")[1]["chats"][0]["status"] == "running"
    assert bridge.call("POST", f"/api/chats/{cid}/messages", {"text": "hi"})[0] == 409
    assert bridge.call("POST", f"/api/chats/{cid}/start", {"card": card})[0] == 409
    assert bridge.call("POST", f"/api/chats/{cid}/cancel", {})[0] == 202
    evs = page.until(finished(2))
    page.close()
    assert evs[-1]["result"]["status"] == "cancelled" and snapshots(evs)[card]["state"] == "waiting"
    assert [a["threadId"] for a in stub.args("t3_thread_interrupt")] == ["t-1"]


def test_idle_read_errors_stay_quiet_and_a_failed_t3_code_turn_ends_in_run_error(bridge):
    """Row 6."""
    stub = bridge.stub()
    cid = idle_chat(bridge, stub)
    page = Watch(bridge, cid)
    stub.mode = "401"
    wait_until(lambda: stub.refused >= 2)  # two idle reads refused, echoing the token
    stub.mode = "reply"
    time.sleep(2 * TEST_IDLE_POLL)
    assert "RUN_ERROR" not in types(page.events) and TOKEN not in json.dumps(page.events)
    stub.say("fail turn")
    evs = page.until(lambda evs: "RUN_ERROR" in types(evs))
    page.close()
    assert types(evs).count("RUN_ERROR") == 1 and "turn failed" in evs[-1]["message"]
    assert "SECRETVALUE" not in json.dumps(evs) and "Turn 2: [redacted] broke" in said(evs)


def test_stopping_hq_web_leaves_a_t3_code_turn_running(bridge):
    """Row 7; test_stopping_hq_web_interrupts_a_running_t3_turn covers hq web's own turn."""
    stub = bridge.stub()
    cid = idle_chat(bridge, stub)
    page = Watch(bridge, cid)
    stub.mode = "slow"
    stub.say("slow, please")
    page.until(lambda evs: types(evs).count("RUN_STARTED") == 2)
    bridge.stop()
    page.close()
    assert not stub.args("t3_thread_interrupt") and stub.threads["t-1"]["status"] == "running"


def test_long_user_messages_arrive_whole_once_and_redacted(bridge):
    """check-1 defect 1: T3 Code cuts a user_message at maxCharsPerItem too."""
    stub = bridge.stub()
    long = "x" * (t3.MAX_CHARS_PER_ITEM + 4)
    cid = idle_chat(bridge, stub, long)
    page = Watch(bridge, cid)
    stub.say(long)
    page.until(finished(2))
    stub.say("A" * (t3.MAX_CHARS_PER_ITEM - 12) + TOKEN)
    evs = page.until(finished(3))
    page.close()
    users = [text for role, text in bubbles(evs) if role == "user"]
    assert users[:2] == [long, long] and len(users) == 3
    assert users[2].endswith("A[redacted]") and "t3tok" not in json.dumps(evs)


# ---------------------------------------------------------------- T3 session persistence and discovery (#232)

def wait_for_chat(bridge, cid, predicate=None, timeout=10):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        items = bridge.call("GET", "/api/state")[1]["chats"]
        found = next((c for c in items if c["id"] == cid), None)
        last = found
        if found is not None and (predicate is None or predicate(found)):
            return found
        time.sleep(0.03)
    raise AssertionError((cid, last))


def test_restart_keeps_t3_chat_id_replays_history_and_continues_on_same_thread(bridge):
    """Proof row 1: deterministic chat id survives restart, replays Turn 1, and sends Turn 2 on the same thread."""
    from test_web_chat import in_runs
    stub = bridge.stub()
    bridge.start("--t3-url", stub.url)
    code, c = bridge.call("POST", "/api/chats", {"text": "what next?"})
    assert code == 201 and c["id"] == t3.chat_id("t-1") and c["backend"] == "t3"
    bridge.chat_events(c["id"], finished(1))
    bridge.stop()

    bridge.start("--t3-url", stub.url)
    found = wait_for_chat(bridge, c["id"])
    assert found["backend"] == "t3" and found["t3"]["threadId"] == "t-1"
    evs = bridge.chat_events(c["id"], finished(1))
    assert in_runs(evs) and bubbles(evs) == [("user", "what next?"), ("assistant", "Turn 1: Next is org/demo#7.")]
    assert bridge.call("POST", f"/api/chats/{c['id']}/messages", {"text": "follow up"})[0] == 202
    evs2 = bridge.chat_events(c["id"], finished(2))
    assert bubbles(evs2)[-2:] == [("user", "follow up"), ("assistant", "Turn 2: Next is org/demo#7.")]
    assert [a["threadId"] for a in stub.args("t3_thread_send")] == ["t-1", "t-1"]
    assert stub.names().count("t3_thread_launch") == 1


def test_discovered_t3_thread_uses_primary_linked_issue_and_ignores_spillover(bridge):
    """Proof row 2: a T3-started factory thread shows with its primary linked issue, replays history and takes replies."""
    stub = bridge.stub()
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    stub.seed_thread(
        pid, "t-ext", title="Spec session in T3", status="completed", turns=1,
        issues=[{"url": "https://github.com/org/demo/issues/7"}, {"url": "https://github.com/org/demo/issues/99"}],
        items=[
            {"type": "user_message", "status": "completed", "itemId": "u1", "text": "Let us spec #7"},
            {"type": "assistant_message", "status": "completed", "itemId": "a1", "text": "Here is the spec draft."},
        ],
    )
    bridge.start("--t3-url", stub.url)
    cid = t3.chat_id("t-ext")
    found = wait_for_chat(bridge, cid)
    assert found["factory"] == "inst" and found["issue"] == "org/demo#7" and found["status"] == "idle"
    evs = bridge.chat_events(cid, finished(1))
    assert bubbles(evs) == [("user", "Let us spec #7"), ("assistant", "Here is the spec draft.")]
    assert bridge.call("POST", f"/api/chats/{cid}/messages", {"text": "looks good"})[0] == 202
    evs2 = bridge.chat_events(cid, finished(2))
    assert bubbles(evs2)[-2:] == [("user", "looks good"), ("assistant", "Turn 2: Next is org/demo#7.")]
    assert [a["threadId"] for a in stub.args("t3_thread_send")] == ["t-ext"]
    assert stub.names().count("t3_thread_launch") == 0


def test_discovery_includes_connected_repos_and_excludes_subagents_and_unrelated_projects(bridge):
    """Proof row 3: include factory root + connected repo projects; exclude subagents and /elsewhere; 404 on demand."""
    stub = bridge.stub()
    p_root = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    p_repo = stub.seed_project(str(Path(bridge.checkout).resolve()), "demo", "p-demo")
    stub.seed_thread(p_root, "t-root", title="Factory root thread", status="idle")
    stub.seed_thread(p_repo, "t-repo", title="Connected repo thread", status="idle")
    stub.seed_thread(p_root, "t-sub", title="Subagent thread", parent_thread_id="t-root", status="idle")
    stub.seed_thread("p-other", "t-other", title="Unrelated project thread", status="idle")
    bridge.start("--t3-url", stub.url)
    wait_for_chat(bridge, t3.chat_id("t-root"))
    wait_for_chat(bridge, t3.chat_id("t-repo"))
    listed = {c["id"]: c for c in bridge.call("GET", "/api/state")[1]["chats"]}
    assert set(listed) == {t3.chat_id("t-root"), t3.chat_id("t-repo")}
    assert all(c["factory"] == "inst" for c in listed.values())
    for forbidden in ("t-sub", "t-other"):
        code, _ = bridge.call("GET", f"/api/chats/{t3.chat_id(forbidden)}/events")
        assert code == 404


def test_issue_resolution_fallbacks_and_spec_chat_calls_link_issue(bridge):
    """Proof row 4: PR jflow/<N> fallback, title fallback, and link_issue on hq web spec chat launch."""
    stub = bridge.stub()
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    stub.seed_thread(pid, "t-pr", title="Working on branch", status="idle",
                     pull_request={"repo": "org/demo", "branch": "jflow/8", "url": "https://github.com/org/demo/pull/55"})
    stub.seed_thread(pid, "t-title", title="Spec org/demo#10", status="idle")
    bridge.start("--t3-url", stub.url)
    code, created = bridge.call("POST", "/api/chats", {"issue": "org/demo#7"})
    assert code == 201 and created["issue"] == "org/demo#7"
    bridge.chat_events(created["id"], finished(1))
    pr_chat = wait_for_chat(bridge, t3.chat_id("t-pr"))
    title_chat = wait_for_chat(bridge, t3.chat_id("t-title"))
    assert pr_chat["issue"] == "org/demo#8"
    assert title_chat["issue"] == "org/demo#10"
    assert {"threadId": created["t3"]["threadId"], "url": "https://github.com/org/demo/issues/7"} in \
        stub.args("link_issue")


@pytest.mark.parametrize("title, factory_repos, project_repos, want", [
    ("Check https://github.com/org/a/issues/14 today", ["org/a", "org/b"], ["org/a", "org/b"], ("org/a", 14)),
    ("Spec org/b#22", ["org/a", "org/b"], ["org/a", "org/b"], ("org/b", 22)),
    ("Fix #9", ["org/a"], ["org/a"], ("org/a", 9)),
    ("Issue 11 cleanup", ["org/a", "org/b"], ["org/b"], ("org/b", 11)),
    ("Fix #9", ["org/a", "org/b"], ["org/a", "org/b"], None),
    ("Issue 11 cleanup", ["org/a", "org/b"], ["org/a", "org/b"], None),
    ("Other other/repo#5", ["org/a"], ["org/a"], None),
])
def test_title_issue_fallback_scope_rules(title, factory_repos, project_repos, want):
    assert t3.title_issue(title, factory_repos, project_repos) == want


def test_older_settled_thread_opens_on_demand_stays_closed_and_reopens_on_message(bridge):
    """Proof row 5: settled thread past list_page is omitted initially, opens on demand staying closed, reopens on send."""
    from test_web_chat import in_runs
    stub = bridge.stub()
    stub.list_page = 2
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    stub.seed_thread(
        pid, "t-old", title="Older settled thread", status="completed", settled=True,
        settled_at="2026-12-01T10:00:00Z", turns=1,
        items=[
            {"type": "user_message", "status": "completed", "itemId": "u1", "text": "Old question"},
            {"type": "assistant_message", "status": "completed", "itemId": "a1", "text": "Old answer"},
        ],
    )
    stub.seed_thread(pid, "t-mid", title="Mid settled", status="completed", settled=True, settled_at="2026-12-05T10:00:00Z")
    stub.seed_thread(pid, "t-new", title="New settled", status="completed", settled=True, settled_at="2026-12-06T10:00:00Z")
    bridge.start("--t3-url", stub.url)
    wait_for_chat(bridge, t3.chat_id("t-new"))
    wait_for_chat(bridge, t3.chat_id("t-mid"))
    old_id = t3.chat_id("t-old")
    assert old_id not in {c["id"] for c in bridge.call("GET", "/api/state")[1]["chats"]}

    evs = bridge.chat_events(old_id, finished(1))
    assert in_runs(evs) and bubbles(evs) == [("user", "Old question"), ("assistant", "Old answer")]
    old_summary = wait_for_chat(bridge, old_id)
    assert old_summary["status"] == "closed"

    assert bridge.call("POST", f"/api/chats/{old_id}/messages", {"text": "reopen it"})[0] == 202
    evs2 = bridge.chat_events(old_id, finished(2))
    assert bubbles(evs2)[-2:] == [("user", "reopen it"), ("assistant", "Turn 2: Next is org/demo#7.")]
    assert [a["threadId"] for a in stub.args("t3_thread_send")] == ["t-old"]
    assert wait_for_chat(bridge, old_id, lambda c: c["status"] == "idle")["status"] == "idle"


def test_idle_discovered_threads_stay_read_free_while_paused_surfaces_in_inbox(bridge):
    """Proof row 6: 0 t3_thread_read and <=1 list_thread_issues on idle threads; paused thread reaches Inbox unwatched."""
    stub = bridge.stub()
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    stub.seed_thread(pid, "t-idle-1", title="Idle one", status="completed", turns=1)
    stub.seed_thread(pid, "t-idle-2", title="Idle two", status="idle", turns=0)
    stub.seed_thread(
        pid, "t-paused", title="Paused thread", status="running", run="run-1", turns=1, pending=1,
        items=[
            {"type": "user_message", "status": "completed", "itemId": "u1", "text": "Run check"},
            {"type": "approval_request", "status": "in_progress", "itemId": "r1", "title": None,
             "text": "Run mcp_t3-code_read_issue"},
        ],
        script=["hold"],
    )
    bridge.start("--t3-url", stub.url)
    idle1, idle2, paused = t3.chat_id("t-idle-1"), t3.chat_id("t-idle-2"), t3.chat_id("t-paused")
    wait_for_chat(bridge, idle1)
    wait_for_chat(bridge, idle2)
    paused_state = wait_for_chat(bridge, paused, lambda c: c["status"] == "waiting")
    assert "Run mcp_t3-code_read_issue" in (paused_state["question"] or "")
    inbox = bridge.call("GET", "/api/inbox?everyone=1")[1]
    assert any(c["id"] == paused and "Run mcp_t3-code_read_issue" in (c.get("question") or "") for c in inbox["chats"])

    def counts(tid):
        reads = sum(1 for a in stub.args("t3_thread_read") if a.get("threadId") == tid)
        issues = sum(1 for a in stub.args("list_thread_issues") if a.get("threadId") == tid)
        return reads, issues

    assert counts("t-idle-1")[0] == 0 and counts("t-idle-1")[1] <= 1
    assert counts("t-idle-2")[0] == 0 and counts("t-idle-2")[1] <= 1
    lists = stub.names().count("t3_thread_list")
    wait_until(lambda: stub.names().count("t3_thread_list") >= lists + 3)
    bridge.call("GET", "/api/state")
    bridge.call("GET", "/api/inbox?everyone=1")
    assert counts("t-idle-1")[0] == 0 and counts("t-idle-1")[1] <= 1
    assert counts("t-idle-2")[0] == 0 and counts("t-idle-2")[1] <= 1


def test_signed_out_and_401_start_cleanly_502_on_create_and_discover_after_oauth(bridge, monkeypatch):
    """Proof row 7: serve cleanly signed out and on 401; POST /api/chats -> 502 with no orphan; discover after OAuth."""
    monkeypatch.delenv("HQ_T3_TOKEN")
    stub = bridge.stub(oauth=True)
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    stub.seed_thread(pid, "t-seed", title="Seeded factory thread", status="idle")
    bridge.start("--t3-url", stub.url)

    code, state = bridge.call("GET", "/api/state")
    assert code == 200 and state["chats"] == []
    code, err = bridge.call("POST", "/api/chats", {"text": "hello"})
    assert code == 502 and "hq t3 login" in err["error"]
    assert bridge.call("GET", "/api/state")[1]["chats"] == []

    code, login = bridge.call("POST", "/api/t3/login", {})
    assert code == 200 and consent(login["authorize_url"])[0] == 200
    found = wait_for_chat(bridge, t3.chat_id("t-seed"))
    assert found["title"] == "Seeded factory thread" and found["factory"] == "inst"
    bridge.stop()

    monkeypatch.setenv("HQ_T3_TOKEN", TOKEN)
    bad = bridge.stub(mode="401")
    bridge.start("--t3-url", bad.url)
    code, err = bridge.call("POST", "/api/chats", {"text": "hello"})
    assert code == 502 and "HTTP 401" in err["error"]
    assert TOKEN not in json.dumps(err) and "SECRETVALUE" not in json.dumps(err)
    assert bridge.call("GET", "/api/state")[1]["chats"] == []


def test_shutdown_interrupts_only_hq_web_turns_and_rediscovers_t3_turn_alive(bridge):
    """Proof row 8: stopping hq web interrupts only its own turns; T3-started turn keeps running and rediscovers."""
    stub = bridge.stub(mode="slow")
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    stub.seed_thread(
        pid, "t-ext", title="T3 started slow turn", status="running", run="run-1", turns=1,
        items=[
            {"type": "user_message", "status": "completed", "itemId": "u1", "text": "Run long job"},
            {"type": "command_execution", "status": "in_progress", "itemId": "c1", "title": "sleep 600"},
        ],
        script=[[]] * 10000,
    )
    bridge.start("--t3-url", stub.url)
    ext_id = t3.chat_id("t-ext")
    wait_for_chat(bridge, ext_id, lambda c: c["status"] == "running")

    code, local = bridge.call("POST", "/api/chats", {"text": "hq web slow turn"})
    assert code == 201
    local_tid = local["t3"]["threadId"]
    bridge.chat_events(local["id"], lambda evs: "TOOL_CALL_START" in types(evs))
    bridge.stop()

    interrupted = {a["threadId"] for a in stub.args("t3_thread_interrupt")}
    assert interrupted == {local_tid} and "t-ext" not in interrupted
    assert stub.threads["t-ext"]["status"] == "running"

    bridge.start("--t3-url", stub.url)
    wait_for_chat(bridge, ext_id, lambda c: c["status"] == "running")
    page = Watch(bridge, ext_id)
    stub.finish_turn("t-ext", "Completed after restart.")
    evs = page.until(finished(1))
    page.close()
    assert "Completed after restart." in said(evs)
    assert wait_for_chat(bridge, ext_id, lambda c: c["status"] == "idle")["status"] == "idle"


def test_failed_discovered_thread_replay_preserves_failed_and_emits_run_error(bridge):
    """check-1 defect 1: opening a discovered failed thread with history keeps status failed and ends with RUN_ERROR."""
    stub = bridge.stub()
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    stub.seed_thread(
        pid, "t-failed", title="Failed T3 job", status="failed", turns=1,
        items=[
            {"type": "user_message", "status": "completed", "itemId": "u1", "text": "Run a job"},
            {"type": "command_execution", "status": "failed", "itemId": "c1", "title": "job failed"},
        ],
    )
    bridge.start("--t3-url", stub.url)
    cid = t3.chat_id("t-failed")
    assert wait_for_chat(bridge, cid)["status"] == "failed"
    evs = bridge.chat_events(cid, lambda es: any(e["type"] in ("RUN_FINISHED", "RUN_ERROR") for e in es))
    assert evs[-1]["type"] == "RUN_ERROR"
    assert wait_for_chat(bridge, cid)["status"] == "failed"


def test_omitted_older_settled_thread_resumed_in_t3_surfaces_waiting(bridge):
    """check-1 defect 2: resuming an omitted older settled thread in T3 is discovered on deeper list pages."""
    stub = bridge.stub()
    stub.list_page = 2
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    stub.seed_thread(pid, "t-old", title="Old settled spec", status="completed", settled=True, turns=1)
    stub.seed_thread(pid, "t-mid", title="Middle settled spec", status="completed", settled=True)
    stub.seed_thread(pid, "t-new", title="Newest settled spec", status="completed", settled=True)
    bridge.start("--t3-url", stub.url)
    wait_for_chat(bridge, t3.chat_id("t-new"))
    wait_for_chat(bridge, t3.chat_id("t-mid"))
    old_id = t3.chat_id("t-old")
    assert old_id not in {c["id"] for c in bridge.call("GET", "/api/state")[1]["chats"]}

    stub.say("needs approval", "t-old")
    found = wait_for_chat(bridge, old_id, lambda c: c["status"] == "waiting", timeout=10)
    assert "Run mcp_t3-code_read_issue" in (found.get("question") or "")
    inbox = bridge.call("GET", "/api/inbox?everyone=1")[1]["chats"]
    assert any(c["id"] == old_id for c in inbox)


def test_deep_tracked_idle_thread_pauses_within_ten_seconds(bridge):
    """check-2 defect 1: pausing the oldest of 12 idle threads with list_page=2 surfaces in Inbox within 10 s."""
    stub = bridge.stub()
    stub.list_page = 2
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    for n in range(12):
        stub.seed_thread(pid, f"t-deep-{n}", title=f"Idle thread {n}", status="idle")
    bridge.start("--t3-url", stub.url)
    cid = t3.chat_id("t-deep-0")
    wait_for_chat(bridge, cid)
    wait_for_chat(bridge, t3.chat_id("t-deep-11"))
    stub.say("needs approval", "t-deep-0")
    found = wait_for_chat(bridge, cid, lambda c: c["status"] == "waiting", timeout=10)
    assert "Run mcp_t3-code_read_issue" in (found.get("question") or "")
    inbox = bridge.call("GET", "/api/inbox?everyone=1")[1]["chats"]
    assert any(c["id"] == cid for c in inbox)


def test_open_in_t3_reuses_issue_thread_across_restarts_without_local_file(bridge):
    """Proof row 5: Open in T3 Code reuses jflow/N owner/repo#N across restarts, settled and paginated, with no file."""
    stub = bridge.stub()
    stub.list_page = 1
    repo_pid = stub.seed_project(str(Path(bridge.checkout).resolve()), "demo", "p-demo")
    spec_tid = stub.seed_thread(repo_pid, "t-spec", title="Spec org/demo#42", status="idle")
    sub_tid = stub.seed_thread(repo_pid, "t-sub", title="jflow/42 org/demo#42", parent_thread_id="t-spec",
                               status="idle")

    def snapshot_files() -> set[str]:
        out: set[str] = set()
        for base in (Path(bridge.root), Path(bridge.checkout) / ".git"):
            out |= {str(p.relative_to(base.parent)) for p in base.rglob("*") if p.is_file()}
        return out

    before = snapshot_files()
    bridge.start("--t3-url", stub.url)
    code1, first = bridge.call("POST", "/api/threads/org/demo/42/t3", {})
    assert code1 == 200 and not first["reused"]
    assert first["threadId"] not in (spec_tid, sub_tid)
    assert bridge.call("GET", "/api/state")[1]["threads"] == []
    assert snapshot_files() == before

    stub.settle(first["threadId"])
    bridge.stop()
    bridge.start("--t3-url", stub.url)
    code2, second = bridge.call("POST", "/api/threads/org/demo/42/t3", {})
    assert code2 == 200 and second["threadId"] == first["threadId"] and second["reused"] is True
    assert stub.names().count("t3_thread_launch") == 1
    assert snapshot_files() == before


def test_transient_t3_outage_returns_502_not_404_on_chat_events(bridge):
    """check-1 defect 1: upstream 503 during on-demand T3 chat open returns 502 so clients retry, while missing is 404."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    stub = bridge.stub()
    pid = stub.seed_project(str(Path(bridge.root).resolve()), "inst", "p-inst")
    stub.seed_thread(
        pid, "t-survivor", title="Existing persistent session", status="completed", turns=1,
        items=[{"type": "assistant_message", "itemId": "a1", "text": "Saved reply", "status": "completed"}],
    )
    healthy = [False]

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if not healthy[0]:
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b"Temporary T3 outage")
                return
            req = urllib.request.Request(stub.url, data=data, headers=dict(self.headers))
            try:
                resp = urllib.request.urlopen(req, timeout=10)
            except urllib.error.HTTPError as e:
                resp = e
            with resp as r:
                self.send_response(r.status)
                for k, v in r.headers.items():
                    if k.lower() not in ("server", "date", "transfer-encoding"):
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(r.read())

    proxy = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=proxy.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        bridge.start("--t3-url", f"http://127.0.0.1:{proxy.server_port}/mcp")
        cid = t3.chat_id("t-survivor")
        code, body = bridge.call("GET", f"/api/chats/{cid}/events")
        assert code == 502 and "503" in body["error"], (code, body)

        healthy[0] = True
        assert bridge.call("GET", f"/api/chats/{t3.chat_id('missing')}/events")[0] == 404
        evs = bridge.chat_events(cid, finished(1))
        assert said(evs) == "Saved reply"
    finally:
        proxy.shutdown()
        proxy.server_close()


def test_t3_chat_matches_live_external_conduct_by_thread_id_and_issue_fallback(bridge, tmp_path):  # #227 rows 1 & 2
    from test_web import STUB as CONDUCTOR_STUB
    from test_web_chat import seed_roster

    seed_roster(bridge.root)
    stub = bridge.stub()
    bridge.start("--t3-url", stub.url)
    conductor = tmp_path / "conductor-stub.py"
    conductor.write_text(CONDUCTOR_STUB, encoding="utf-8")

    # 1) Unlinked T3 chat matches external hq conduct via T3CODE_THREAD_ID.
    code, unlinked = bridge.call("POST", "/api/chats", {"text": "run demo 10"})
    assert code == 201 and unlinked["issue"] is None
    bridge.chat_events(unlinked["id"], finished(1))
    tid1 = unlinked["t3"]["threadId"]

    gate10 = tmp_path / "gate-10"
    gate10.write_text("hold")
    ext10 = subprocess.Popen(
        [sys.executable, str(HQ), "conduct", "org/demo#10", "--conductor", str(conductor)],
        cwd=bridge.root, env={**os.environ, "STUB_GATE": str(gate10), "T3CODE_THREAD_ID": tid1},
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    gate7 = tmp_path / "gate-7"
    ext7 = None
    ext10b = None
    try:
        wait_until(lambda: any(
            t["id"] == "org/demo#10" and t["active"] and t.get("t3_thread_id") == tid1
            for t in bridge.call("GET", "/api/state")[1]["threads"]
        ))
        code, detail = bridge.call("GET", f"/api/chats/{unlinked['id']}")
        assert code == 200 and detail["conductor_run"]["id"] == "org/demo#10" and detail["conductor_run"]["active"]
        gate10.unlink()
        assert ext10.wait(10) == 2
        wait_until(lambda: bridge.call("GET", f"/api/chats/{unlinked['id']}")[1]["conductor_run"] is None)

        # 2) Linked T3 chat falls back to owner/repo#N, and prefers T3CODE_THREAD_ID when both are active.
        code, linked = bridge.call("POST", "/api/chats", {"issue": "org/demo#7"})
        assert code == 201 and linked["issue"] == "org/demo#7"
        bridge.chat_events(linked["id"], finished(1))
        tid2 = linked["t3"]["threadId"]

        gate7.write_text("hold")
        ext7 = subprocess.Popen(
            [sys.executable, str(HQ), "conduct", "org/demo#7", "--conductor", str(conductor)],
            cwd=bridge.root, env={**os.environ, "STUB_GATE": str(gate7)},
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        )
        wait_until(lambda: (bridge.call("GET", f"/api/chats/{linked['id']}")[1].get("conductor_run") or {}).get("id") == "org/demo#7")

        gate10.write_text("hold")
        ext10b = subprocess.Popen(
            [sys.executable, str(HQ), "conduct", "org/demo#10", "--answer", "yes", "--conductor", str(conductor)],
            cwd=bridge.root, env={**os.environ, "STUB_GATE": str(gate10), "T3CODE_THREAD_ID": tid2},
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        )
        wait_until(lambda: (bridge.call("GET", f"/api/chats/{linked['id']}")[1].get("conductor_run") or {}).get("id") == "org/demo#10")
        gate10.unlink()
        gate7.unlink()
        assert ext10b.wait(10) == 0 and ext7.wait(10) == 2
    finally:
        gate10.unlink(missing_ok=True)
        gate7.unlink(missing_ok=True)
        for proc in (ext10, ext7, ext10b):
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait(5)


# ---------------------------------------------------------------- hq web as shipped: conversations are off (#397)

@pytest.fixture
def heard(monkeypatch):
    """A T3 Code stub hq web could sign in to, and every connection it gets."""
    monkeypatch.setenv("HQ_T3_TOKEN", TOKEN)
    monkeypatch.delenv("HQ_T3_URL", raising=False)
    stub, got = Stub(TOKEN), []
    monkeypatch.setattr(stub.server, "verify_request", lambda *args: got.append(args) or True)
    yield stub, got
    stub.close()


def test_t3_code_hears_nothing_while_conversations_are_off(chats, heard):  # noqa: F811 - the fixture, by name
    stub, got = heard
    chats.start("--t3-url", stub.url)
    began = time.time()
    assert t3.OFF in chats.proc.stdout.readline()
    off = {"backend": "off", "notice": t3.OFF}
    assert chats.call("GET", "/api/state")[1]["chat_backend"] == chats.call("GET", "/api/settings")[1]["chat_backend"] == off
    old = f"/api/chats/{t3.chat_id('t-1')}"
    posts = [f"{old}/{x}" for x in ("messages", "cancel", "close", "permission", "permissions", "start")]
    for method, path, body, want in (
            ("POST", "/api/chats", {"text": "what next?"}, 400), ("POST", "/api/chats", {"issue": "org/demo#7"}, 400),
            ("POST", "/api/threads/org/demo/7/t3", {}, 400), ("POST", "/api/t3/login", {}, 400), ("POST", "/api/t3/logout", {}, 400),
            ("GET", old, None, 404), ("GET", f"{old}/events", None, 404), *(("POST", path, {"text": "go"}, 404) for path in posts)):
        code, out = chats.call(method, path, body)
        assert (code, out["error"]) == (want, t3.OFF), path
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f"{chats.url}/api/t3/callback?code=c&state=s", timeout=10)
    assert e.value.code == 400 and t3.OFF in e.value.read().decode()
    time.sleep(max(0, began + 2.5 * t3.LIST_POLL - time.time()))
    assert chats.call("GET", "/api/state")[1]["chats"] == []
    chats.stop()
    assert got == [] and chats.acp() == []
    socket.create_connection(stub.server.server_address, 10).close()
    wait_until(lambda: len(got) == 1)  # it does hear a connection


@pytest.mark.parametrize("configured", [True, False])
def test_runs_and_queue_work_with_t3_code_configured_or_not(chats, heard, configured):  # noqa: F811 - the fixture, by name
    chats.start(*(("--t3-url", heard[0].url) if configured else ()))
    assert chats.call("POST", "/api/threads", {"target": "org/demo#42"})[0] == 202
    assert chats.events("org/demo#42", finished(1))[-1]["result"]["status"] == "waiting"
    code, queue = chats.call("GET", "/api/factories/inst/queue?backlog=1")
    assert code == 200 and "Ready" in queue["columns"] and heard[1] == []
