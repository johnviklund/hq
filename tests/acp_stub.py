"""A stub ACP server for hq web's chat tests: JSON-RPC 2.0 on stdin and stdout.

Each prompt runs one tool call and answers with STUB_ACP_REPLY, `{text}` standing for the prompt, by default
"You said: {text}". A prompt with "permission" in it asks session/request_permission first; one with "slow" hangs
until session/cancel. Every request, the server's cwd and pid, the permission outcome and the cancel go to
STUB_ACP_LOG as JSON lines. With STUB_ACP_MODELS, session/new offers models the old way, with no configOptions, and
session/set_model answers.
"""
import json
import os
import sys
import threading
import time

lock, replies, waiting = threading.Lock(), {}, {}
cancelled = threading.Event()


def log(**fields):
    with open(os.environ["STUB_ACP_LOG"], "a") as out:
        out.write(json.dumps({"pid": os.getpid(), "cwd": os.getcwd(), **fields}) + "\n")


def send(message):
    with lock:
        sys.stdout.write(json.dumps(dict(message, jsonrpc="2.0")) + "\n")
        sys.stdout.flush()


def update(session, **u):
    send({"method": "session/update", "params": {"sessionId": session, "update": u}})


def prompt(rid, params):
    session, text = params["sessionId"], params["prompt"][0]["text"]
    cancelled.clear()
    update(session, sessionUpdate="tool_call", toolCallId=f"t{rid}", title="Read hq.yml", kind="read",
           status="pending")
    if "permission" in text:
        answered = waiting[900 + rid] = threading.Event()
        kind = "read" if "read-permission" in text else "edit"
        title = "Read secret.md" if kind == "read" else "Edit spec.md"
        send({"id": 900 + rid, "method": "session/request_permission", "params": {
            "sessionId": session, "toolCall": {"toolCallId": f"t{rid}", "title": title, "kind": kind},
            "options": [{"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "reject", "name": "Reject", "kind": "reject_once"}]}})
        answered.wait()
        log(permission=replies.pop(900 + rid))
    if "slow" in text or cancelled.is_set():
        cancelled.wait(60)
        update(session, sessionUpdate="tool_call_update", toolCallId=f"t{rid}", status="failed")
        send({"id": rid, "result": {"stopReason": "cancelled"}})
        return
    update(session, sessionUpdate="tool_call_update", toolCallId=f"t{rid}", status="completed")
    reply = os.environ.get("STUB_ACP_REPLY", "You said: {text}").replace("{text}", text)
    for i in range(0, len(reply), 8):
        update(session, sessionUpdate="agent_message_chunk", content={"type": "text", "text": reply[i:i + 8]})
        time.sleep(0.01)
    send({"id": rid, "result": {"stopReason": "end_turn"}})


for raw in sys.stdin:
    msg = json.loads(raw)
    method, rid = msg.get("method"), msg.get("id")
    if method:
        extra = {"argv": sys.argv[1:], "env": dict(os.environ)} \
            if method == "initialize" and os.environ.get("STUB_ACP_LOG_ENV") else {}
        log(method=method, params=msg.get("params"), **extra)
    if method is None and rid in waiting:
        replies[rid] = msg.get("result")
        waiting.pop(rid).set()
    elif method == "initialize":
        send({"id": rid, "result": {"protocolVersion": 1, "agentCapabilities": {"loadSession": False}}})
    elif method == "session/new":
        models = {"models": {"currentModelId": "default-model", "availableModels": [
            {"modelId": "default-model"}, {"modelId": "m-spec"}]}} if os.environ.get("STUB_ACP_MODELS") else {}
        send({"id": rid, "result": {"sessionId": f"s{os.getpid()}", **models}})
    elif method == "session/set_model":
        send({"id": rid, "result": {}})
    elif method == "session/prompt":
        threading.Thread(target=prompt, args=(rid, msg["params"]), daemon=True).start()
    elif method == "session/cancel":
        cancelled.set()
    elif rid is not None:
        send({"id": rid, "error": {"code": -32601, "message": "Method not found"}})
log(exit=True)
