"""hq web's optional T3 Code bridge over HTTP MCP (#176), against the stub in t3_stub.py."""
import json
import os
import subprocess
import urllib.error
import urllib.request
import sys
from pathlib import Path

import pytest
import yaml
from t3_stub import ENV, Stub
from test_conduct import HQ
from test_web import finished, types, web  # noqa: F401 - web is a pytest fixture, used by name
from test_web_chat import chats, snapshots  # noqa: F401 - chats is a pytest fixture, used by name

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cli"))
import hq
from hq_web import t3

TOKEN = "t3tok-SECRETVALUE-123"


@pytest.fixture
def bridge(chats, monkeypatch):  # noqa: F811 - the fixture, by name
    """hq web's chats fixture with $HQ_T3_TOKEN set and a stub to aim --t3-url at."""
    monkeypatch.setenv("HQ_T3_TOKEN", TOKEN)
    monkeypatch.delenv("HQ_T3_URL", raising=False)
    stubs = []

    def stub(**kw):
        stubs.append(Stub(TOKEN, **kw))
        return stubs[-1]
    chats.stub = stub
    yield chats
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
    for mode, runtime in (("ask", "approval-required"), ("auto", "full-access")):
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
    c = bridge.call("POST", "/api/chats", {"text": "hello"})[1]
    evs = bridge.chat_events(c["id"], lambda evs: "RUN_ERROR" in types(evs))
    assert "HTTP 401" in evs[-1]["message"] and "[redacted]" in evs[-1]["message"]
    assert TOKEN not in json.dumps(evs) and "SECRETVALUE" not in json.dumps(evs)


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


def test_errors_and_waiting_turns_end_with_guidance(bridge):
    down = bridge.stub(mode="502")
    bridge.start("--t3-url", down.url)
    c = bridge.call("POST", "/api/chats", {"text": "hello"})[1]
    evs = bridge.chat_events(c["id"], lambda evs: "RUN_ERROR" in types(evs))
    assert "HTTP 502" in evs[-1]["message"] and "upstream T3 server is down" in evs[-1]["message"]
    bridge.stop()
    waiting = bridge.stub(mode="waiting")
    bridge.start("--t3-url", waiting.url)
    c = bridge.call("POST", "/api/chats", {"text": "hello"})[1]
    evs = bridge.chat_events(c["id"], finished(1))
    [notice] = [e for e in evs if e["type"] == "CUSTOM" and e["name"] == "t3.waiting"]
    assert notice["value"]["url"].endswith(f"/threads/{ENV}/t-1") and "Open in T3 Code" in notice["value"]["text"]
    assert evs[-1]["result"]["status"] == "idle"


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
    import threading
    stub = bridge.stub()
    stub.launch_delay = 1.0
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
