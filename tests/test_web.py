"""hq web: the localhost conductor console's server (#159)."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from test_conduct import HQ, branch, instance, target_repo

# A conductor that speaks --events json and keeps its log where the real one does. Without --answer it runs one
# step and stops at a wait point; with --answer yes it runs one more and finishes; any other answer is refused.
# STUB_SLOW makes it hang in its step until SIGTERM, which it writes to STUB_SIGNALS.
STUB = r"""import datetime, json, os, signal, subprocess, sys, time
argv = sys.argv[1:]
repo, number = argv[argv.index("--repo") + 1], argv[0].rsplit("/", 1)[1]
answer = argv[argv.index("--answer") + 1] if "--answer" in argv else None
git_dir = subprocess.run(["git", "-C", repo, "rev-parse", "--absolute-git-dir"], capture_output=True,
                         text=True).stdout.strip()
os.makedirs(os.path.join(git_dir, "jflow", number), exist_ok=True)
clog = os.path.join(git_dir, "jflow", number, "conductor.jsonl")
def log(event, **f):
    with open(clog, "a") as out:
        out.write(json.dumps({"v": 1, "step": "conductor", "event": event, "at": "2026-12-01T00:00:00+00:00", **f}) + "\n")
def emit(event, step, **f):
    print(json.dumps({"v": 1, "event": event, "ts": "t", "step": step, "n": None, **f}), flush=True)
def stop(code, reason):
    log("stop", exit=code, reason=reason)
    print(reason, file=sys.stderr)
    sys.exit(code)
def term(signum, frame):
    with open(os.environ["STUB_SIGNALS"], "a") as out:
        out.write(f"SIGTERM {os.getpid()}\n")
    emit("cancel", "build", signal="SIGTERM")
    stop(143, "interrupted by SIGTERM")
signal.signal(signal.SIGTERM, term)
step = "build" if answer is None else "check"
if answer is not None:
    if answer.lower() not in ("yes", "y"):
        stop(2, "Not approved: the answer was not yes, so nothing was recorded.")
    log("answer", point="approach")
log("start", **{"for": step})
emit("step_start", step, cli="claude", model="m", effort="low")
emit("tool_start", step, tool_id="t1", title=f"Read {number}", kind="read")
if os.environ.get("STUB_SLOW"):
    with open(os.environ["STUB_SIGNALS"], "a") as out:
        out.write(f"PID {os.getpid()}\n")
    time.sleep(60)
time.sleep(float(os.environ.get("STUB_PAUSE", "0")))
emit("tool_end", step, tool_id="t1", status="completed")
emit("step_end", step, code=0)
log("end", exit=0, **{"for": step})
if answer is None:
    stop(2, f"The human decides: approve the approach for #{number}\nTo approve, rerun with --answer yes; conductor "
            "then posts a Yes: approach line to the pull request on GitHub.")
stop(0, "Nothing next: done.")
"""


@pytest.fixture
def web(tmp_path, monkeypatch):
    """A running `hq web` on a free port over an instance with org/demo connected; yields a client."""
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@t", "XDG_STATE_HOME": str(tmp_path / "state"),
                       "STUB_SIGNALS": str(tmp_path / "signals.log"), "USER": "tester",
                       "GH_TOKEN": "", "GH_HOST": "github.invalid"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("HQ_ROOT", raising=False)
    (tmp_path / "stub.py").write_text(STUB)
    inst = instance(tmp_path, repos=["org/demo"])
    demo = target_repo(tmp_path / "work" / "demo", "org/demo")
    servers = []

    class Client:
        root, checkout, signals = inst, demo, tmp_path / "signals.log"

        def start(self, *extra):
            proc = subprocess.Popen([sys.executable, str(HQ), "web", "--port", "0", "--no-open",
                                     "--conductor", str(tmp_path / "stub.py"), *extra],
                                    cwd=inst, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            servers.append(proc)
            line = proc.stdout.readline()
            assert "serving http://127.0.0.1:" in line, line + proc.stderr.read()
            self.proc, self.url = proc, line.split("serving ")[1].split()[0].rstrip("/")
            return self

        def stop(self):
            self.proc.terminate()
            self.proc.wait(10)

        def call(self, method, path, body=None, headers=None):
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(self.url + path, data=data, method=method, headers={
                "Content-Type": "application/json", **(headers or {})})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read() or b"null")
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"null")

        def events(self, thread, until, timeout=15):
            """The thread's SSE events, read until `until(events)` holds."""
            got, req = [], urllib.request.Request(f"{self.url}/api/threads/{thread.replace('#', '/')}/events")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                assert r.headers["Content-Type"] == "text/event-stream"
                deadline = time.time() + timeout
                for raw in r:
                    if raw.startswith(b"data: "):
                        got.append(json.loads(raw[6:]))
                        if until(got):
                            return got
                    assert time.time() < deadline, got
            raise AssertionError(got)

        def state(self, thread):
            return next(t for t in self.call("GET", "/api/state")[1]["threads"] if t["id"] == thread)

    yield Client()
    for proc in servers:
        proc.terminate()
        proc.wait(10)


def finished(n):
    return lambda evs: sum(e["type"] == "RUN_FINISHED" for e in evs) >= n


def types(evs):
    return [e["type"] for e in evs]


def test_start_watch_and_answer_a_wait_point(web):
    web.start()
    code, body = web.call("POST", "/api/threads", {"target": "org/demo#42"})
    assert code == 202 and body["id"] == "org/demo#42"
    evs = web.events("org/demo#42", finished(1))
    assert types(evs)[:5] == ["RUN_STARTED", "STEP_STARTED", "CUSTOM", "TOOL_CALL_START", "TOOL_CALL_END"]
    assert {"TOOL_CALL_RESULT", "STEP_FINISHED", "TEXT_MESSAGE_CONTENT"} <= set(types(evs))
    assert evs[-1]["result"]["status"] == "waiting" and evs[-1]["result"]["wait_point"]
    assert "approve the approach for #42" in evs[-1]["result"]["question"]
    assert web.state("org/demo#42")["status"] == "waiting"

    code, body = web.call("POST", "/api/threads/org/demo/42/answer", {"answer": "yes", "reason": ""})
    assert code == 202
    evs = web.events("org/demo#42", finished(2))
    second = evs[types(evs).index("RUN_FINISHED") + 1:]
    assert second[0]["type"] == "RUN_STARTED" and second[0]["threadId"] == "org/demo#42"
    assert next(e["delta"] for e in second if e["type"] == "TEXT_MESSAGE_CONTENT") == "yes"
    assert second[-1]["result"]["status"] == "finished"
    worktree = web.root.parent.parent / "state" / "hq" / "worktrees" / "org" / "demo" / "42"
    assert branch(worktree) == "jflow/42"
    [record] = [json.loads(line) for line in (web.root / "scores" / "decisions.jsonl").read_text().splitlines()]
    assert (record["decision"], record["actor"], record["source"], record["target"]) == \
        ("approve", "tester", "hq web", "#42")


def test_a_no_needs_a_reason_and_is_logged(web):
    web.start()
    web.call("POST", "/api/threads", {"target": "demo#7"})
    web.events("org/demo#7", finished(1))
    for answer in ("no", "  "):
        code, body = web.call("POST", "/api/threads/org/demo/7/answer", {"answer": answer, "reason": " "})
        assert code == 400, body
    assert not (web.root / "scores" / "decisions.jsonl").exists()
    assert web.state("org/demo#7")["status"] == "waiting" and not web.state("org/demo#7")["active"]
    code, _ = web.call("POST", "/api/threads/org/demo/7/answer", {"answer": "no", "reason": "the approach is too big"})
    assert code == 202
    evs = web.events("org/demo#7", finished(2))
    assert evs[-1]["result"]["status"] == "waiting" and not evs[-1]["result"]["wait_point"]
    [record] = [json.loads(line) for line in (web.root / "scores" / "decisions.jsonl").read_text().splitlines()]
    assert (record["decision"], record["reason"], record["context"]["answer"]) == \
        ("reject", "the approach is too big", "no")


def test_cancel_sends_sigterm_and_leaves_no_process(web, monkeypatch):
    monkeypatch.setenv("STUB_SLOW", "1")
    web.start()
    web.call("POST", "/api/threads", {"target": "org/demo#9"})
    web.events("org/demo#9", lambda evs: "TOOL_CALL_START" in types(evs))
    assert web.call("POST", "/api/threads/org/demo/9/answer", {"answer": "yes"})[0] == 409
    assert web.call("POST", "/api/threads/org/demo/9/cancel", {})[0] == 202
    evs = web.events("org/demo#9", finished(1))
    assert evs[-1]["result"]["status"] == "cancelled" and "STEP_FINISHED" in types(evs)
    log = web.signals.read_text().split()
    pid = int(log[log.index("PID") + 1])
    assert "SIGTERM" in log and not os.path.exists(f"/proc/{pid}")
    assert web.call("POST", "/api/threads/org/demo/9/cancel", {})[0] == 409



def test_stopping_the_server_stops_its_runs(web, monkeypatch):
    monkeypatch.setenv("STUB_SLOW", "1")
    web.start()
    web.call("POST", "/api/threads", {"target": "org/demo#11"})
    web.events("org/demo#11", lambda evs: "TOOL_CALL_START" in types(evs))
    web.stop()
    log = web.signals.read_text().split()
    pid = int(log[log.index("PID") + 1])
    assert "SIGTERM" in log and not os.path.exists(f"/proc/{pid}")

def test_two_runs_stay_apart_and_survive_a_restart(web, monkeypatch):
    monkeypatch.setenv("STUB_PAUSE", "1")
    web.start()
    for n in (1, 2):
        web.call("POST", "/api/threads", {"target": f"org/demo#{n}"})
    one, two = (web.events(f"org/demo#{n}", finished(1)) for n in (1, 2))
    assert [e["toolCallName"] for e in one if e["type"] == "TOOL_CALL_START"] == ["Read 1"]
    assert [e["toolCallName"] for e in two if e["type"] == "TOOL_CALL_START"] == ["Read 2"]
    web.stop()
    web.start()
    assert web.state("org/demo#1")["status"] == "waiting" and "#1" in web.state("org/demo#1")["question"]
    # Replayed from conductor's log, a session's times are its log lines' `at`.
    assert (web.state("org/demo#1")["started_at"], web.state("org/demo#1")["updated_at"]) == \
        ("2026-12-01T00:00:00+00:00", "2026-12-01T00:00:00+00:00")
    again = web.events("org/demo#2", finished(1))
    assert types(again)[:2] == ["RUN_STARTED", "STEP_STARTED"] and "approve the approach for #2" in \
        again[-1]["result"]["question"]
    assert web.call("POST", "/api/threads/org/demo/2/answer", {"answer": "yes"})[0] == 202
    assert web.events("org/demo#2", finished(2))[-1]["result"]["status"] == "finished"


def test_binds_loopback_only_and_refuses_other_hosts(web):
    help_text = subprocess.run([sys.executable, str(HQ), "web", "--help"], capture_output=True, text=True).stdout
    assert "--port" in help_text and "--host" not in help_text
    bad = subprocess.run([sys.executable, str(HQ), "web", "--host", "0.0.0.0", "--no-open"], cwd=web.root,
                         capture_output=True, text=True, timeout=10)
    assert bad.returncode != 0
    web.start()
    port = int(web.url.rsplit(":", 1)[1])
    lan = socket.gethostbyname(socket.gethostname())
    if not lan.startswith("127."):
        with pytest.raises(OSError):
            socket.create_connection((lan, port), timeout=2)
    assert web.call("GET", "/api/state", headers={"Host": "evil.example"})[0] == 403
    assert web.call("POST", "/api/threads", {"target": "org/demo#3"}, {"Origin": "http://evil.example"})[0] == 403
    req = urllib.request.Request(web.url + "/api/threads", data=b"target=org/demo%233", method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    assert e.value.code == 415


def test_issue_errors_do_not_break_the_sidebar(web):
    web.start()
    code, body = web.call("GET", "/api/issues")
    assert code == 200 and body["items"] == [] and body["errors"][0].startswith("org/demo:")
    assert web.call("GET", "/api/state")[1]["repos"] == ["org/demo"]



def test_serves_the_built_page(web):
    web.start()
    with urllib.request.urlopen(web.url + "/", timeout=5) as r:
        page = r.read().decode()
        assert r.headers["Content-Type"].startswith("text/html") and '<div id="root">' in page
    script = page.split('src="', 1)[1].split('"', 1)[0]
    with urllib.request.urlopen(web.url + script, timeout=5) as r:
        assert r.headers["Content-Type"].startswith("text/javascript") and b"RUN_FINISHED" in r.read()
    with urllib.request.urlopen(web.url + "/no/such/route", timeout=5) as r:  # the page routes in the browser
        assert r.read().decode() == page


def test_allow_host_accepts_named_proxy_host_and_rejects_others(web):
    for bad in ("*", "https://mac.tail.ts.net", "mac.tail.ts.net/path", "mac.tail.ts.net:99999", ""):
        res = subprocess.run([sys.executable, str(HQ), "web", "--port", "0", "--no-open", "--allow-host", bad],
                             cwd=web.root, capture_output=True, text=True, timeout=10)
        assert res.returncode != 0 and "invalid --allow-host" in res.stderr

    web.start("--allow-host", "Mac-Mini.tail123.ts.net")
    assert web.call("GET", "/api/state", headers={"Host": "mac-mini.tail123.ts.net"})[0] == 200
    assert web.call("POST", "/api/threads", {"target": "org/demo#42"},
                    {"Host": "mac-mini.tail123.ts.net", "Origin": "https://mac-mini.tail123.ts.net"})[0] == 202
    assert web.call("GET", "/api/state", headers={"Host": "other.tail123.ts.net"})[0] == 403
    assert web.call("POST", "/api/threads", {"target": "org/demo#43"},
                    {"Host": "mac-mini.tail123.ts.net", "Origin": "https://evil.example"})[0] == 403
