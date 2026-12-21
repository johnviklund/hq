"""A stand-in for conductor.py that `control up` hands to `hq web --conductor`: it speaks `--events json`, keeps its log
where the real one does (<git-dir>/jflow/<N>/conductor.jsonl) and writes the run's `.jflow/demo/` spec and receipts
into the worktree, so cards get Proof rows and verdicts. It calls no model and no GitHub.

The issue number picks the script:
  50-59  a human blocker: check-1 could not prove row 2; any answer runs a fix and finishes with every row PROVED
  60-69  no spec yet: "Write the spec first"
  90-99  slow: hangs in its build step until SIGTERM, writing its PID to $VERIFY_HQ_SIGNALS
  other  the approach wait point; `yes` runs check and finishes, any other answer stops as Not approved
"""
import datetime as dt
import fcntl
import json
import os
import signal
import subprocess
import sys
import time

argv = sys.argv[1:]
if "--help" in argv or "-h" in argv:
    print("usage: conductor.py [--repo REPO] [--config CONFIG] [--jflow JFLOW] [--answer ANSWER] "
          "[--events {plain,json}] [--lane LANE] [--selection-policy incumbent|challenger|fallback|manual]")
    sys.exit(0)
repo, number = argv[argv.index("--repo") + 1], int(argv[0].rsplit("/", 1)[1])
answer = argv[argv.index("--answer") + 1] if "--answer" in argv else None
pause = float(os.environ.get("VERIFY_HQ_STUB_PAUSE", "0.4"))
git_dir = subprocess.run(["git", "-C", repo, "rev-parse", "--absolute-git-dir"], capture_output=True,
                         text=True).stdout.strip()
def take_lock(path, slug, repo_dir):
    """Hold an exclusive flock on path per conductor#25; exit 1 if another conductor holds it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    turn = os.open(os.path.dirname(path), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        try:
            fcntl.flock(turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"another conductor is running on {slug}; it holds {path}", file=sys.stderr)
            sys.exit(1)
        payload = {"v": 1, "pid": os.getpid(), "slug": slug, "repo": repo_dir,
                   "started_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        os.ftruncate(fd, 0)
        os.pwrite(fd, (json.dumps(payload) + "\n").encode("utf-8"), 0)
        os.fsync(fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd, turn
    except BaseException:
        os.close(fd)
        os.close(turn)
        raise


LOCK = take_lock(os.path.join(git_dir, "jflow", str(number), "conductor.lock"), argv[0], repo)
clog = os.path.join(git_dir, "jflow", str(number), "conductor.jsonl")
run_dir = os.path.join(repo, ".jflow", "demo")
SPEC = """# demo
Status: ready

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | The health endpoint answers 200 | HTTP | curl /health | 200 | new | red |
| 2 | The staging deploy serves it | staging | curl staging/health | 200 | new | red |
"""
RECEIPT = """# check-{n} @ stub · verify-hq
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `curl /health` returned 200 |
| 2 | {row2} | {why} |

## Defects
- none

## Maybes
- none
"""
APPROVE = "To approve, rerun with --answer yes; conductor then posts a Yes: approach line to the pull request on GitHub."
ANSWER = "To answer, rerun with --answer TEXT; conductor then sends it to the builder session."


def log(event, **f):
    with open(clog, "a") as out:
        at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        out.write(json.dumps({"v": 1, "step": "conductor", "event": event, "at": at, **f}) + "\n")


def emit(event, step, **f):
    print(json.dumps({"v": 1, "event": event, "ts": "t", "step": step, "n": None, **f}), flush=True)


def stop(code, reason):
    log("stop", exit=code, reason=reason)
    print(reason, file=sys.stderr)
    sys.exit(code)


def term(signum, frame):
    with open(os.environ["VERIFY_HQ_SIGNALS"], "a") as out:
        out.write(f"SIGTERM {os.getpid()}\n")
    emit("cancel", "build", signal="SIGTERM")
    stop(143, "interrupted by SIGTERM")


def write(name, text):
    os.makedirs(os.path.join(run_dir, "receipts"), exist_ok=True)
    with open(os.path.join(run_dir, name), "w") as out:
        out.write(text)


def step(name, tool):
    log("start", **{"for": name})
    emit("step_start", name, cli="claude", model="stub-model", effort="low")
    time.sleep(pause)
    emit("tool_start", name, tool_id="t1", title=tool, kind="read")
    gate = os.environ.get("VERIFY_HQ_STUB_GATE")
    while gate and os.path.exists(gate):
        time.sleep(0.1)
    if 90 <= number < 100:
        with open(os.environ["VERIFY_HQ_SIGNALS"], "a") as out:
            out.write(f"PID {os.getpid()}\n")
        time.sleep(600)
    time.sleep(pause)
    emit("tool_end", name, tool_id="t1", status="completed")
    emit("step_end", name, code=0)
    log("end", exit=0, **{"for": name})


signal.signal(signal.SIGTERM, term)
if 60 <= number < 70:
    stop(2, f"Write the spec first: jflow spec #{number}. The issue has no spec comment yet.")
if 50 <= number < 60:
    if answer is None:
        write("spec.md", SPEC)
        step("check", f"Read {number}")
        write("receipts/check-1.md", RECEIPT.format(n=1, row2="BLOCKED", why="needs a staging key"))
        stop(2, "The human decides: ⏸️ Check-1 could not prove 1 row, and no fix can.\n\n"
                "- Row 2, BLOCKED: needs a staging key\n\n"
                "**➡️ A. Supply the key** (recommended): I add it and check again.\n\n"
                "**B. Accept row 2 unproved**: the run goes on without it.\n\nReply A or B.\n" + ANSWER)
    log("answer", point="blocked", words=answer)
    step("fix", f"Fix {number}")
    write("receipts/check-2.md", RECEIPT.format(n=2, row2="PROVED", why="`curl staging/health` returned 200"))
    stop(0, "Check results: check-2 proved every row. Nothing next: done.")
if answer is None:
    write("spec.md", SPEC)
    step("build", f"Read {number}")
    stop(2, f"The human decides: ⏸️ Approve the approach in notes.md for Ask first: issue #{number}.\n\n"
            "**➡️ A. Yes** (recommended): go on.\n\n**B. No**: stop.\n\nReply A or B.\n" + APPROVE)
if answer.lower() not in ("yes", "y"):  # as conductor: a refused answer is not logged as taken
    stop(2, "Not approved: the answer was not yes, so nothing was recorded.")
log("answer", point="approach", words=answer)
step("check", f"Check {number}")
write("receipts/check-1.md", RECEIPT.format(n=1, row2="PROVED", why="`curl staging/health` returned 200"))
stop(0, "Check results: check-1 proved every row. Nothing next: done.")
