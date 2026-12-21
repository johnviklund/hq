"""hq web: the localhost conductor console's server (#159)."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from test_conduct import HQ, branch, instance, target_repo

# A conductor that speaks --events json, holds conductor.lock per conductor#25, and keeps its log where the real one
# does. Without --answer it runs one step and stops at a wait point; with --answer yes it runs one more and finishes;
# any other answer is refused. STUB_SLOW hangs until SIGTERM; STUB_GATE waits while that file exists; STUB_SPEC writes
# a local .jflow/demo/spec.md so stop cards get Proof rows; STUB_VAULT runs one hq command in the worktree.
STUB = r"""import datetime, fcntl, json, os, signal, subprocess, sys, time
argv = sys.argv[1:]
if "--help" in argv:
    print("usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}] [--lane L] [--selection-policy P]")
    sys.exit(0)
repo, number = argv[argv.index("--repo") + 1], argv[0].rsplit("/", 1)[1]
answer = argv[argv.index("--answer") + 1] if "--answer" in argv else None
git_dir = subprocess.run(["git", "-C", repo, "rev-parse", "--absolute-git-dir"], capture_output=True,
                         text=True).stdout.strip()
state_dir = os.path.join(git_dir, "jflow", number)
os.makedirs(state_dir, exist_ok=True)
turn = os.open(state_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
lock_path = os.path.join(state_dir, "conductor.lock")
lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
try:
    fcntl.flock(turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    print(f"another conductor holds {lock_path}", file=sys.stderr)
    sys.exit(1)
payload = {"v": 1, "pid": os.getpid(), "slug": argv[0], "repo": repo,
           "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
os.ftruncate(lock_fd, 0)
os.pwrite(lock_fd, (json.dumps(payload) + "\n").encode("utf-8"), 0)
os.fsync(lock_fd)
fcntl.flock(lock_fd, fcntl.LOCK_EX)
prelog = os.environ.get("STUB_PRELOG_GATE")
while prelog and os.path.exists(prelog):
    time.sleep(0.05)
clog = os.path.join(state_dir, "conductor.jsonl")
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
if os.environ.get("STUB_SPEC"):
    run_dir = os.path.join(repo, ".jflow", "demo")
    os.makedirs(os.path.join(run_dir, "receipts"), exist_ok=True)
    with open(os.path.join(run_dir, "spec.md"), "w") as out:
        out.write("# demo\nStatus: ready\n\n## Proof\n| # | Claim | Surface | Check | Pass signal | Kind | Base |\n"
                  "|---|---|---|---|---|---|---|\n| 1 | The health endpoint answers 200 | HTTP | curl | 200 | new | red |\n")
step = "build" if answer is None else "check"
if answer is not None:
    if answer.lower() not in ("yes", "y"):
        stop(2, "Not approved: the answer was not yes, so nothing was recorded.")
    log("answer", point="approach", words=answer)
log("start", **{"for": step})
emit("step_start", step, cli="claude", model="m", effort="low")
if os.environ.get("STUB_SLOW"):
    with open(os.environ["STUB_SIGNALS"], "a") as out:
        out.write(f"PID {os.getpid()}\n")
emit("tool_start", step, tool_id="t1", title=os.environ.get("STUB_TOOL_TITLE") or f"Read {number}", kind="read")
if os.environ.get("STUB_VAULT"):  # an hq command the step runs in its worktree, such as `hq vault run` (#284)
    vault = subprocess.run([sys.executable, os.environ["STUB_HQ"], *json.loads(os.environ["STUB_VAULT"])], cwd=repo,
                           capture_output=True, text=True)
    print(vault.stdout + vault.stderr, file=sys.stderr)
gate = os.environ.get("STUB_GATE")
while gate and os.path.exists(gate):
    time.sleep(0.05)
if os.environ.get("STUB_SLOW"):
    time.sleep(60)
time.sleep(float(os.environ.get("STUB_PAUSE", "0")))
emit("tool_end", step, tool_id="t1", status=os.environ.get("STUB_TOOL_STATUS") or "completed")
emit("step_end", step, code=0)
log("end", exit=0, **{"for": step})
if answer is None:
    stop(2, f"The human decides: ⏸️ approve the approach for #{number}.\n\n**➡️ A. Yes** (recommended): go on.\n\n"
            "**B. No**: stop.\n\nReply A or B.\nTo approve, rerun with --answer yes; conductor then posts a Yes: "
            "approach line to the pull request on GitHub.")
stop(0, "Nothing next: done.")
"""


@pytest.fixture
def web(tmp_path, monkeypatch):
    """A running `hq web` on a free port over an instance with org/demo connected; yields a client."""
    offline_bin = tmp_path / "offline-bin"
    offline_bin.mkdir()
    (offline_bin / "gh").write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "a = sys.argv[1:]\n"
        "if a[:1] == ['api'] and len(a) >= 2 and a[1].startswith('repos/') and a[1].count('/') == 2:\n"
        "    print(json.dumps({'visibility': 'public', 'private': False, 'default_branch': 'main'}))\n"
        "    sys.exit(0)\n"
        "sys.exit('gh: offline stub')\n"
    )
    (offline_bin / "gh").chmod(0o755)
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@t", "XDG_STATE_HOME": str(tmp_path / "state"),
                       "STUB_SIGNALS": str(tmp_path / "signals.log"), "USER": "tester",
                       "GITHUB_REPOSITORY": "org/inst",
                       "GH_TOKEN": "", "PATH": f"{offline_bin}{os.pathsep}{os.environ['PATH']}"}.items():
        monkeypatch.setenv(key, value)
    for key in ("HQ_ROOT", "GH_HOST"):
        monkeypatch.delenv(key, raising=False)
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


def wait_until(fn, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = fn()
        if val:
            return val
        time.sleep(0.1)
    raise AssertionError("timed out waiting for condition")


def lock_held(path: Path) -> bool:
    if not path.is_file():
        return False
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def start_external(web, tmp_path, target: str, *extra_args, env=None) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, str(HQ), "conduct", target, "--conductor", str(tmp_path / "stub.py"), *extra_args],
        cwd=web.root, env={**os.environ, **(env or {})}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )


def find_state_file(checkout: Path, number: int, name: str) -> Path | None:
    return next((checkout / ".git").glob(f"worktrees/*/jflow/{number}/{name}"), None)


def test_external_run_updates_state_inbox_and_open_sse_without_duplicates(web, tmp_path):
    web.start()
    gate = tmp_path / "ext-52.gate"
    gate.write_text("hold")
    ext = start_external(web, tmp_path, "org/demo#52", env={"STUB_GATE": str(gate), "STUB_SPEC": "1"})
    try:
        running = wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#52" and t["status"] == "running" and t["active"]), None))
        assert running["status"] == "running" and running["active"]

        evs: list[dict] = []
        done_reading = threading.Event()

        def read_sse():
            req = urllib.request.Request(f"{web.url}/api/threads/org/demo/52/events")
            with urllib.request.urlopen(req, timeout=15) as r:
                for raw in r:
                    if raw.startswith(b"data: "):
                        evs.append(json.loads(raw[6:]))
                        if sum(e["type"] == "RUN_FINISHED" for e in evs) >= 2:
                            done_reading.set()
                            return

        reader = threading.Thread(target=read_sse, daemon=True)
        reader.start()
        wait_until(lambda: any(e["type"] == "STEP_STARTED" and e["stepName"] == "build" for e in evs))

        gate.unlink()
        assert ext.wait(10) == 2

        waiting = wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#52" and t["status"] == "waiting" and not t["active"]), None))
        assert "approve the approach for #52" in (waiting["question"] or "")
        inbox = web.call("GET", "/api/inbox?everyone=1")[1]
        assert any(r["id"] == "org/demo#52" for r in inbox["runs"])
        wait_until(lambda: sum(e["type"] == "RUN_FINISHED" for e in evs) == 1)
        snaps = [e for e in evs if e["type"] == "ACTIVITY_SNAPSHOT"]
        assert len(snaps) == 1 and "row_1" in json.dumps(snaps[0])

        ext2 = start_external(web, tmp_path, "org/demo#52", "--answer", "yes", env={"STUB_SPEC": "1"})
        try:
            assert ext2.wait(10) == 0
        finally:
            if ext2.poll() is None:
                ext2.kill()
                ext2.wait(5)

        wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#52" and t["status"] == "finished" and not t["active"]), None))
        assert done_reading.wait(5), evs
        reader.join(5)
        steps = [e["stepName"] for e in evs if e["type"] == "STEP_STARTED"]
        assert steps == ["build", "check"]
        finished_statuses = [e["result"]["status"] for e in evs if e["type"] == "RUN_FINISHED"]
        assert finished_statuses == ["waiting", "finished"]
        # Valid AG-UI run boundaries throughout the open SSE stream.
        in_run = False
        for e in evs:
            assert in_run or e["type"] == "RUN_STARTED", e["type"]
            in_run = e["type"] not in ("RUN_FINISHED", "RUN_ERROR")
    finally:
        gate.unlink(missing_ok=True)
        if ext.poll() is None:
            ext.kill()
            ext.wait(5)


def test_external_lock_refuses_start_and_answer_with_409(web, tmp_path):
    web.start()
    ext = start_external(web, tmp_path, "org/demo#53", env={"STUB_SLOW": "1"})
    try:
        wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#53" and t["status"] == "running" and t["active"]), None))
        clog = wait_until(lambda: find_state_file(web.checkout, 53, "conductor.jsonl"))
        before_lines = clog.read_text().splitlines()
        before_signals = web.signals.read_text().splitlines()

        assert web.call("POST", "/api/threads", {"target": "org/demo#53"})[0] == 409
        assert web.call("POST", "/api/threads/org/demo/53/answer", {"answer": "yes", "reason": ""})[0] == 409

        time.sleep(0.3)
        assert clog.read_text().splitlines() == before_lines
        assert web.signals.read_text().splitlines() == before_signals
        state = web.state("org/demo#53")
        assert state["status"] == "running" and state["active"]
    finally:
        lock = find_state_file(web.checkout, 53, "conductor.lock")
        if lock and lock.is_file():
            with contextlib.suppress(ProcessLookupError):
                os.kill(json.loads(lock.read_text())["pid"], signal.SIGKILL)
        if ext.poll() is None:
            ext.kill()
            ext.wait(5)


def test_cancel_stops_external_conductor_by_single_pid_not_process_group(web, tmp_path):
    web.start()
    # Create the jflow/54 worktree first, then start a parent helper sharing its process group with the conductor.
    worktree = web.root.parent.parent / "state" / "hq" / "worktrees" / "org" / "demo" / "54"
    worktree.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(web.checkout), "worktree", "add", "-q", "-b", "jflow/54", str(worktree)], check=True)
    result_file = tmp_path / "child-exit.txt"
    helper_code = (
        "import os, subprocess, sys, time\n"
        f"p = subprocess.Popen([sys.executable, {str(tmp_path / 'stub.py')!r}, "
        f"'https://github.com/org/demo/issues/54', '--repo', {str(worktree)!r}])\n"
        "code = p.wait()\n"
        f"open({str(result_file)!r}, 'w').write(str(code))\n"
        "time.sleep(60)\n"
    )
    parent = subprocess.Popen(
        [sys.executable, "-c", helper_code], start_new_session=True,
        env={**os.environ, "STUB_SLOW": "1"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#54" and t["status"] == "running" and t["active"]), None))
        code, _ = web.call("POST", "/api/threads/org/demo/54/cancel", {})
        assert code == 202
        exit_code = wait_until(lambda: result_file.read_text().strip() if result_file.is_file() else "")
        assert int(exit_code) == 143
        cancelled = wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#54" and t["status"] == "cancelled" and not t["active"]), None))
        assert cancelled["status"] == "cancelled" and not cancelled["active"]
        assert parent.poll() is None, "parent sharing process group must stay alive"
    finally:
        if parent.poll() is None:
            os.killpg(parent.pid, signal.SIGKILL)
            parent.wait(5)


def test_stopping_hq_web_stops_own_runs_but_leaves_external_runs_alive(web, tmp_path, monkeypatch):
    monkeypatch.setenv("STUB_SLOW", "1")
    web.start()
    assert web.call("POST", "/api/threads", {"target": "org/demo#55"})[0] == 202
    ext = start_external(web, tmp_path, "org/demo#56", env={"STUB_SLOW": "1"})
    ext_pid = None
    try:
        wait_until(lambda: all(
            any(t["id"] == tid and t["status"] == "running" and t["active"]
                for t in web.call("GET", "/api/state")[1]["threads"])
            for tid in ("org/demo#55", "org/demo#56")))
        own_lock = wait_until(lambda: find_state_file(web.checkout, 55, "conductor.lock"))
        ext_lock = wait_until(lambda: find_state_file(web.checkout, 56, "conductor.lock"))
        own_pid = json.loads(own_lock.read_text())["pid"]
        ext_pid = json.loads(ext_lock.read_text())["pid"]

        web.stop()
        assert not os.path.exists(f"/proc/{own_pid}") and not lock_held(own_lock)
        assert os.path.exists(f"/proc/{ext_pid}") and lock_held(ext_lock) and ext.poll() is None
    finally:
        if ext_pid:
            with contextlib.suppress(ProcessLookupError):
                os.kill(ext_pid, signal.SIGKILL)
        if ext.poll() is None:
            ext.kill()
            ext.wait(5)


def test_sigkilled_external_conductor_becomes_stopped_with_updated_copy(web, tmp_path):
    web.start()
    ext = start_external(web, tmp_path, "org/demo#57", env={"STUB_SLOW": "1"})
    try:
        wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#57" and t["status"] == "running" and t["active"]), None))
        evs: list[dict] = []
        closed = threading.Event()

        def read_sse():
            req = urllib.request.Request(f"{web.url}/api/threads/org/demo/57/events")
            with urllib.request.urlopen(req, timeout=15) as r:
                for raw in r:
                    if raw.startswith(b"data: "):
                        evs.append(json.loads(raw[6:]))
                        if evs[-1]["type"] == "RUN_ERROR":
                            closed.set()
                            return

        reader = threading.Thread(target=read_sse, daemon=True)
        reader.start()
        wait_until(lambda: any(e["type"] == "STEP_STARTED" for e in evs))

        lock = wait_until(lambda: find_state_file(web.checkout, 57, "conductor.lock"))
        os.kill(json.loads(lock.read_text())["pid"], signal.SIGKILL)
        ext.wait(10)

        stale = wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#57" and t["status"] == "stale" and not t["active"]), None))
        assert stale["status"] == "stale" and not stale["active"]
        assert closed.wait(5), evs
        reader.join(5)
        err = evs[-1]
        assert err["type"] == "RUN_ERROR" and err["metadata"]["status"] == "stale"
        assert "may still run in a terminal" not in err["message"]
        dist_js = "".join(p.read_text("utf-8") for p in (HQ.parent / "hq_web" / "dist" / "assets").glob("*.js"))
        assert "may still run in a terminal" not in dist_js
        assert 'stale:"Stale"' not in dist_js and 'stale: "Stale"' not in dist_js
    finally:
        if ext.poll() is None:
            ext.kill()
            ext.wait(5)


def test_restart_during_resumed_external_run_stays_running(web, tmp_path):
    """Starting hq web while a resumed external run holds conductor.lock after an earlier stop keeps it running."""
    first = start_external(web, tmp_path, "org/demo#58")
    assert first.wait(10) == 2
    resumed = start_external(web, tmp_path, "org/demo#58", "--answer", "yes", env={"STUB_SLOW": "1"})
    lock = None
    try:
        lock = wait_until(lambda: find_state_file(web.checkout, 58, "conductor.lock"))
        wait_until(lambda: web.signals.is_file() and "PID " in web.signals.read_text())
        assert lock_held(lock)
        web.start()
        state = web.state("org/demo#58")
        assert state["status"] == "running" and state["active"]
        time.sleep(0.8)  # stays running across background polls too
        state = web.state("org/demo#58")
        assert state["status"] == "running" and state["active"]
    finally:
        if lock and lock.is_file():
            with contextlib.suppress(ProcessLookupError):
                os.kill(json.loads(lock.read_text())["pid"], signal.SIGKILL)
        if resumed.poll() is None:
            resumed.kill()
            resumed.wait(5)


def test_resume_between_polls_during_preflight_shows_running(web, tmp_path):
    """When an external run stops and a new run takes conductor.lock before writing its first log line, it shows running."""
    web.start()
    first_gate = tmp_path / "first-59.gate"
    resume_gate = tmp_path / "resume-59.gate"
    first_gate.write_text("hold")
    resume_gate.write_text("hold")
    first = start_external(web, tmp_path, "org/demo#59", env={"STUB_GATE": str(first_gate)})
    resumed = None
    lock = None
    try:
        wait_until(lambda: any(t["id"] == "org/demo#59" and t["status"] == "running" and t["active"]
                               for t in web.call("GET", "/api/state")[1]["threads"]))
        os.kill(web.proc.pid, signal.SIGSTOP)
        first_gate.unlink()
        assert first.wait(10) == 2
        lock = wait_until(lambda: find_state_file(web.checkout, 59, "conductor.lock"))
        old_pid = json.loads(lock.read_text())["pid"]
        resumed = start_external(web, tmp_path, "org/demo#59", "--answer", "yes",
                                 env={"STUB_PRELOG_GATE": str(resume_gate)})
        wait_until(lambda: lock_held(lock) and json.loads(lock.read_text())["pid"] != old_pid)
        os.kill(web.proc.pid, signal.SIGCONT)

        state = wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#59" and t["status"] == "running" and t["active"]), None))
        assert state["status"] == "running" and state["active"]
        resume_gate.unlink()
        assert resumed.wait(10) == 0
        done = wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#59" and t["status"] == "finished" and not t["active"]), None))
        assert done["status"] == "finished" and not done["active"]
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(web.proc.pid, signal.SIGCONT)
        first_gate.unlink(missing_ok=True)
        resume_gate.unlink(missing_ok=True)
        if lock and lock.is_file():
            with contextlib.suppress(ProcessLookupError):
                os.kill(json.loads(lock.read_text())["pid"], signal.SIGKILL)
        for proc in (first, resumed):
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait(5)


def test_unstarted_thread_events_stay_out_of_state_until_started(web):
    """Proof row 2: viewing an unstarted issue's SSE stream adds no phantom 'new' thread to /api/state or overview."""
    web.start()
    opened = threading.Event()
    evs: list[dict] = []

    def read_sse():
        req = urllib.request.Request(f"{web.url}/api/threads/org/demo/30/events")
        with urllib.request.urlopen(req, timeout=15) as r:
            assert r.headers["Content-Type"] == "text/event-stream"
            opened.set()
            for raw in r:
                if raw.startswith(b"data: "):
                    evs.append(json.loads(raw[6:]))
                    if evs[-1]["type"] == "RUN_FINISHED":
                        return

    reader = threading.Thread(target=read_sse, daemon=True)
    reader.start()
    assert opened.wait(5)
    assert web.call("GET", "/api/state")[1]["threads"] == []
    assert web.call("GET", "/api/factories/inst/overview")[1]["runs"] == {"running": 0, "waiting": 0}
    assert web.call("GET", "/api/threads/unknown/repo/99/events")[0] == 404

    code, body = web.call("POST", "/api/threads", {"target": "org/demo#30"})
    assert code == 202 and body["id"] == "org/demo#30"
    reader.join(10)
    assert not reader.is_alive() and evs[0]["type"] == "RUN_STARTED" and evs[-1]["type"] == "RUN_FINISHED"
    assert web.state("org/demo#30")["status"] == "waiting"


def test_already_running_409_returns_canonical_id_and_wrong_factory_does_not(web, tmp_path, monkeypatch):
    """Proof row 6: 409 for an already-running short repo#N or URL returns canonical id; wrong-factory 409 does not."""
    monkeypatch.setenv("STUB_SLOW", "1")
    two = tmp_path / "work" / "two"
    two.mkdir(parents=True)
    (two / "hq.yml").write_text("schema_version: 1\nname: two\ngate_label: needs-human\ngate_column: Escalated\n"
                                "jev: true\nhosted_agents: true\nrepos:\n  - org/demo\n")
    (two / ".hq").mkdir(exist_ok=True)
    (two / ".hq" / "repos.yml").write_text(f"org/demo: {web.checkout}\n")
    web.start("--factory", str(two))
    assert web.call("POST", "/api/threads", {"target": "org/demo#91"})[0] == 202
    web.events("org/demo#91", lambda evs: "TOOL_CALL_START" in types(evs))

    for target in ("demo#91", "https://github.com/org/demo/issues/91"):
        code, body = web.call("POST", "/api/threads", {"target": target, "factory": "inst"})
        assert code == 409 and body.get("id") == "org/demo#91" and "already running" in body["error"], body

    code, body = web.call("POST", "/api/threads", {"target": "org/demo#91", "factory": "two"})
    assert code == 409 and "id" not in body and "already running" not in body["error"], body


def test_external_conduct_streams_live_tools_and_redacts_sse(web, tmp_path):  # #227 rows 3 & 6
    web.start()
    secret = "ghp_1234567890abcdefghijklmnopqrstuvwxyzABCD"
    gate = tmp_path / "ext-10.gate"
    gate.write_text("hold")
    ext = start_external(
        web, tmp_path, "org/demo#10",
        env={"STUB_GATE": str(gate), "STUB_SPEC": "1", "STUB_TOOL_TITLE": f"Read 10 {secret}"},
    )
    try:
        evs: list[dict] = []
        done = threading.Event()

        def read_sse():
            req = urllib.request.Request(f"{web.url}/api/threads/org/demo/10/events")
            with urllib.request.urlopen(req, timeout=15) as r:
                for raw in r:
                    if raw.startswith(b"data: "):
                        evs.append(json.loads(raw[6:]))
                        if evs[-1]["type"] == "RUN_FINISHED":
                            done.set()
                            return

        reader = threading.Thread(target=read_sse, daemon=True)
        reader.start()
        wait_until(lambda: any(e["type"] == "TOOL_CALL_START" for e in evs))
        assert [e["stepName"] for e in evs if e["type"] == "STEP_STARTED"] == ["build"]
        tool_starts = [e for e in evs if e["type"] == "TOOL_CALL_START"]
        assert len(tool_starts) == 1 and tool_starts[0]["toolCallName"] == "Read 10 [redacted]"
        assert secret not in json.dumps(evs)
        ev_file = find_state_file(web.checkout, 10, "conductor-events.jsonl")
        assert ev_file is not None and secret not in ev_file.read_text(encoding="utf-8")

        gate.unlink()
        assert ext.wait(10) == 2
        assert done.wait(10), evs
        reader.join(5)
        assert [e["stepName"] for e in evs if e["type"] == "STEP_STARTED"] == ["build"]
        assert any(e["type"] == "TOOL_CALL_END" for e in evs)
        assert any(e["type"] == "ACTIVITY_SNAPSHOT" for e in evs)
        assert evs[-1]["type"] == "RUN_FINISHED" and evs[-1]["result"]["status"] == "waiting"
        assert not ev_file.exists()
    finally:
        gate.unlink(missing_ok=True)
        if ext.poll() is None:
            ext.kill()
            ext.wait(5)


def test_sigkilled_external_conduct_stops_live_progress_and_next_run_overwrites(web, tmp_path):  # #227 row 5
    web.start()
    gate1 = tmp_path / "ext-91-a.gate"
    gate2 = tmp_path / "ext-91-b.gate"
    gate1.write_text("hold")
    ext1 = start_external(web, tmp_path, "org/demo#91", env={"STUB_GATE": str(gate1)})
    ext2 = None
    try:
        evs = web.events("org/demo#91", lambda xs: any(
            e["type"] == "TOOL_CALL_START" and e["toolCallName"] == "Read 91" for e in xs
        ))
        assert any(e["type"] == "TOOL_CALL_START" and e["toolCallName"] == "Read 91" for e in evs)
        lock = wait_until(lambda: find_state_file(web.checkout, 91, "conductor.lock"))
        ev_file = wait_until(lambda: find_state_file(web.checkout, 91, "conductor-events.jsonl"))
        first_ino = ev_file.stat().st_ino
        child_pid = json.loads(lock.read_text(encoding="utf-8"))["pid"]

        # SIGKILL both hq conduct and its child so the ephemeral file stays behind on disk.
        os.kill(ext1.pid, signal.SIGKILL)
        with contextlib.suppress(ProcessLookupError):
            os.kill(child_pid, signal.SIGKILL)
        ext1.wait(5)
        assert ev_file.is_file()

        stale = wait_until(lambda: next(
            (t for t in web.call("GET", "/api/state")[1]["threads"]
             if t["id"] == "org/demo#91" and t["status"] == "stale" and not t["active"]), None))
        assert stale["status"] == "stale"
        after_kill = web.events("org/demo#91", lambda xs: any(e["type"] == "RUN_ERROR" for e in xs))
        assert types(after_kill).count("TOOL_CALL_START") == types(after_kill).count("TOOL_CALL_END")
        assert after_kill[-1]["type"] == "RUN_ERROR" and after_kill[-1]["metadata"]["status"] == "stale"

        # Next run replaces the leftover file on a new inode and streams live again.
        gate2.write_text("hold")
        ext2 = start_external(web, tmp_path, "org/demo#91", env={"STUB_GATE": str(gate2)})
        wait_until(lambda: ev_file.is_file() and ev_file.stat().st_ino != first_ino)
        live_again = web.events("org/demo#91", lambda xs: sum(
            e["type"] == "TOOL_CALL_START" and e["toolCallName"] == "Read 91" for e in xs
        ) >= 2)
        assert sum(e["type"] == "TOOL_CALL_START" and e["toolCallName"] == "Read 91" for e in live_again) == 2
        gate2.unlink()
        assert ext2.wait(10) == 2
        assert not ev_file.exists()
    finally:
        gate1.unlink(missing_ok=True)
        gate2.unlink(missing_ok=True)
        for proc in (ext1, ext2):
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait(5)


def test_external_conduct_preserves_failed_tool_result_after_fast_exit(web, tmp_path):  # #227 check-1#1
    web.start()
    gate = tmp_path / "ext-12.gate"
    gate.write_text("hold")
    ext = start_external(
        web, tmp_path, "org/demo#12",
        env={"STUB_GATE": str(gate), "STUB_SPEC": "1", "STUB_TOOL_STATUS": "failed"},
    )
    try:
        evs: list[dict] = []
        done = threading.Event()

        def read_sse():
            req = urllib.request.Request(f"{web.url}/api/threads/org/demo/12/events")
            with urllib.request.urlopen(req, timeout=15) as r:
                for raw in r:
                    if raw.startswith(b"data: "):
                        evs.append(json.loads(raw[6:]))
                        if evs[-1]["type"] == "RUN_FINISHED":
                            done.set()
                            return

        reader = threading.Thread(target=read_sse, daemon=True)
        reader.start()
        wait_until(lambda: any(e["type"] == "TOOL_CALL_START" and e["toolCallName"] == "Read 12" for e in evs))
        ev_file = wait_until(lambda: find_state_file(web.checkout, 12, "conductor-events.jsonl"))

        gate.unlink()
        assert ext.wait(10) == 2
        assert not ev_file.exists()
        assert done.wait(10), evs
        reader.join(5)
        results = [e["content"] for e in evs if e["type"] == "TOOL_CALL_RESULT"]
        assert results == ["failed"], evs
        assert [e["stepName"] for e in evs if e["type"] == "STEP_STARTED"] == ["build"]
        assert evs[-1]["type"] == "RUN_FINISHED" and evs[-1]["result"]["status"] == "waiting"
    finally:
        gate.unlink(missing_ok=True)
        if ext.poll() is None:
            ext.kill()
            ext.wait(5)


def link_strict_hq(web, tmp_path, monkeypatch):
    import hq
    import yaml
    hq_dir = tmp_path / "hq-org"
    hq.org.init_org(hq, hq_dir, "acme", ["org/inst"])  # strict defaults: zero_human_merge: false
    org_data = yaml.safe_load((hq_dir / "org.yml").read_text())
    org_data.update(jev=True, hosted_agents=True)
    (hq_dir / "org.yml").write_text(yaml.safe_dump(org_data, sort_keys=False))
    subprocess.run(["git", "-C", str(hq_dir), "remote", "add", "origin", "https://github.com/acme/hq.git"], check=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / "config" / "hq").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "hq" / "factories.yml").write_text(json.dumps({"hq": str(hq_dir),
                                                                          "paths": {"org/inst": str(web.root)}}))


def test_a_strict_hq_refuses_labelled_work_on_start_and_answer(web, tmp_path, monkeypatch):  # #291 rows 3, 4 and 6
    link_strict_hq(web, tmp_path, monkeypatch)
    labels = tmp_path / "labels.json"  # issue number to its labels, read on every gh call
    labels.write_text(json.dumps({"5": ["zero-human-merge"]}))
    (tmp_path / "gh-bin").mkdir()
    (tmp_path / "gh-bin" / "gh").write_text(
        f"#!{sys.executable}\nimport json, sys\nif sys.argv[1:3] != ['issue', 'view']:\n    sys.exit('gh: offline stub')\n"
        f"names = json.load(open({str(labels)!r})).get(sys.argv[3], [])\n"
        "print(json.dumps({'labels': [{'name': n} for n in names]}))\n")
    (tmp_path / "gh-bin" / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'gh-bin'}{os.pathsep}{os.environ['PATH']}")
    worktrees = tmp_path / "state" / "hq" / "worktrees" / "org" / "demo"
    web.start()

    code, body = web.call("POST", "/api/threads", {"target": "org/demo#5"})
    assert code == 400 and "org/demo#5 has the zero-human-merge label, but HQ acme/hq sets zero_human_merge: false" \
        in body["error"], body
    assert not (worktrees / "5").exists()

    assert web.call("POST", "/api/threads", {"target": "org/demo#6"})[0] == 202  # ordinary work still starts
    web.events("org/demo#6", finished(1))
    labels.write_text(json.dumps({"6": ["zero-human-merge"]}))
    code, body = web.call("POST", "/api/threads/org/demo/6/answer", {"answer": "yes"})
    assert code == 400 and "org/demo#6 has the zero-human-merge label" in body["error"], body
    assert web.state("org/demo#6")["status"] == "waiting" and not (web.root / "scores" / "decisions.jsonl").exists()
    git_dir = subprocess.run(["git", "-C", str(worktrees / "6"), "rev-parse", "--absolute-git-dir"],
                             capture_output=True, text=True, check=True).stdout.strip()
    clog = Path(git_dir) / "jflow" / "6" / "conductor.jsonl"
    assert [json.loads(line)["event"] for line in clog.read_text().splitlines()] == ["start", "end", "stop"]  # no answer
