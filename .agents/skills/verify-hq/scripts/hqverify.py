"""verify-hq's lifecycle, standard library only: seed a scratch hq instance, start `hq web` and headless Chromium on
their own ports, check them, stop exactly what was started, and mask secrets in everything printed or saved.

An instance lives in a short scratch folder, `<short tmp>/hqv-XXXXXX/`, recorded in
`.verify-evidence/.instances/<id>.json`. `down` removes both and never touches an evidence folder."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
SKILL = SCRIPTS.parent
REPO = SKILL.parents[2]
EVIDENCE = Path(os.environ.get("VERIFY_HQ_EVIDENCE") or REPO / ".verify-evidence")  # instance records, default --out
REGISTRY = EVIDENCE / ".instances"
HQ = REPO / "cli" / "hq.py"
DIST = REPO / "cli" / "hq_web" / "dist" / "index.html"
SHORT = 40  # longest scratch base: Chromium's socket path under it must stay below the 108-byte Unix limit
WAIT = 30  # seconds `up` waits for each process to be ready
SECRET_NAME = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|PRIVATE_KEY|CREDENTIALS?)$", re.I)
SECRET_TEXT = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|sk-[A-Za-z0-9_-]{20,}|xox[abp]-[\w-]{10,}|"
                         r"(?<=Bearer )[^\s\"']+|(?<=token=)[^\s&\"']+)")
DUMMY_T3_TOKEN = "verify-hq-dummy-t3-token"
READY = [{"name": "ready-for-agent"}]


class Fail(Exception):
    """A failure the CLI reports as {"ok": false, "error": ...}, saying what to do instead."""


# ---------------------------------------------------------------- secrets

def secrets() -> list[str]:
    values = {v for k, v in os.environ.items() if SECRET_NAME.search(k) and len(v) >= 4}
    return sorted(values | {DUMMY_T3_TOKEN}, key=len, reverse=True)


def mask(text: str) -> str:
    for value in secrets():
        text = text.replace(value, "***")
    return SECRET_TEXT.sub("***", text)


def mask_data(data):
    """Mask each string before any JSON encoding, so an escaped quote or backslash cannot hide a secret."""
    if isinstance(data, dict):
        return {mask_data(k): mask_data(v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [mask_data(v) for v in data]
    return mask(data) if isinstance(data, str) else data


def emit(data: dict) -> int:
    print(json.dumps(mask_data(data), indent=2))
    return 0 if data.get("ok") else 1


# ---------------------------------------------------------------- places and processes

def short_tmp() -> Path:
    """A writable base folder short enough for Chromium's sockets: $VERIFY_HQ_TMP, $TMPDIR when short, /tmp,
    /dev/shm, then $XDG_RUNTIME_DIR."""
    for base in (os.environ.get("VERIFY_HQ_TMP"), os.environ.get("TMPDIR"), "/tmp", "/dev/shm",
                 os.environ.get("XDG_RUNTIME_DIR")):
        if base and len(base) <= SHORT and os.path.isdir(base) and os.access(base, os.W_OK | os.X_OK):
            return Path(base)
    raise Fail("no short writable temp folder: set VERIFY_HQ_TMP to a writable folder of at most "
               f"{SHORT} characters")


def browser_path(given: str | None) -> str:
    for candidate in (given, os.environ.get("VERIFY_HQ_BROWSER"), "/usr/bin/chromium",
                      shutil.which("chromium"), shutil.which("chromium-browser"), shutil.which("google-chrome")):
        if candidate and os.access(candidate, os.X_OK):
            return candidate
    raise Fail("no Chromium found: install chromium, or pass --browser PATH or set VERIFY_HQ_BROWSER")


def server_python() -> list[str]:
    """The Python that runs `hq web`: this one when it has PyYAML, else uv with PyYAML."""
    if importlib.util.find_spec("yaml"):  # hq.py imports it
        return [sys.executable]
    return ["uv", "run", "-q", "--isolated", "--no-project", "--with", "pyyaml", "python"]


def port_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def stat(pid: str) -> tuple[str, int] | None:
    """A process's state letter and process group, or None once it is gone."""
    try:
        state, _, pgrp = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[:3]
        return state, int(pgrp)
    except (OSError, IndexError, ValueError):
        return None


def group(pgid: int) -> list[int]:
    """The live processes in a process group `up` created: the server may run under uv, its child holds the port.
    A zombie has exited, and only its parent's wait remains, so it does not count."""
    found = [(int(p), stat(p)) for p in os.listdir("/proc") if p.isdigit()]
    return [pid for pid, st in found if st and st[1] == pgid and st[0] != "Z"]


def sockets(pid: int) -> set[str]:
    try:
        return {os.readlink(f"/proc/{pid}/fd/{fd}") for fd in os.listdir(f"/proc/{pid}/fd")}
    except OSError:
        return set()


def listening(pgid: int, port: int) -> bool:
    """The port is in LISTEN state through a socket a process of this group holds (Linux /proc)."""
    inodes = set()
    for path in ("/proc/net/tcp", "/proc/net/tcp6"):
        lines = Path(path).read_text().splitlines()[1:] if os.path.exists(path) else []
        for line in lines:
            cols = line.split()
            if cols[3] == "0A" and int(cols[1].rsplit(":", 1)[1], 16) == port:
                inodes.add(cols[9])
    held = set().union(*(sockets(pid) for pid in group(pgid))) if pgid else set()
    return any(f"socket:[{i}]" in held for i in inodes)


def stop_group(pgid: int | None, grace: float = 10) -> bool:
    """SIGTERM a process group `up` created, then SIGKILL what is left after `grace` seconds. True when it ran."""
    if not pgid or not group(pgid):
        return False
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGTERM)
    deadline = time.time() + grace
    while group(pgid) and time.time() < deadline:
        time.sleep(0.1)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGKILL)
    deadline = time.time() + 5
    while group(pgid) and time.time() < deadline:
        time.sleep(0.1)
    return True


def revision() -> dict:
    head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dist = hashlib.sha256(DIST.read_bytes()).hexdigest()[:12] if DIST.is_file() else None
    return {"head": head, "dist": dist}


def get(url: str, timeout: float = 5) -> tuple[int, bytes]:
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except OSError:
        return 0, b""


# ---------------------------------------------------------------- seed

def issue(repo: str, number: int, title: str, labels=(), assignees=(), state: str = "open") -> dict:
    return {"number": number, "title": title, "state": state, "labels": [{"name": n} for n in labels],
            "assignees": [{"login": a} for a in assignees], "user": {"login": "tester"}, "body": "",
            "html_url": f"https://github.com/{repo}/issues/{number}"}


SEED_ISSUES = {
    "org/demo": [issue("org/demo", 7, "Add a health endpoint", ["ready-for-agent"]),
                 issue("org/demo", 8, "Tidy the README", ["ready-for-agent"]),
                 issue("org/demo", 10, "Cache the feed", ["ready-for-agent"]),
                 issue("org/demo", 11, "Investigate the flaky test"),
                 issue("org/demo", 30, "Decide the release date", ["needs-human"], ["tester"]),
                 issue("org/demo", 51, "Deploy to staging", ["ready-for-agent"]),
                 issue("org/demo", 61, "Write the onboarding guide", ["ready-for-agent"]),
                 issue("org/demo", 91, "Migrate the database", ["ready-for-agent"]),
                 issue("org/demo", 92, "Rotate the logs", state="closed")],
    "org/two": [issue("org/two", 42, "Ship the second factory's first task", ["ready-for-agent"]),
                issue("org/two", 43, "Review the release notes", ["status:review"], ["tester"])],
}


def git_repo(path: Path, repo: str, env: dict):
    path.mkdir(parents=True)
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", f"git@github.com:{repo}.git"]):
        subprocess.run(["git", "-C", str(path), *args], check=True, env=env)
    (path / "AGENTS.md").write_text(f"# {repo}\n")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", str(path), "commit", "-qm", "init"], check=True, env=env)


def factory(root: Path, name: str, repo: str, purpose: str, env: dict, hq: str | None = None):
    root.mkdir(parents=True)
    (root / "hq.yml").write_text(f"schema_version: 1\nname: {name}\ngate_label: needs-human\ngate_column: Escalated\n"
                                 + (f"hq: {hq}\n" if hq else "") +
                                 f"owners: [tester]\nrepos:\n- {repo}\nlanes:\n  jflow:\n    description: code changes\n"
                                 "    steps: [spec, build, check, done]\ndefault_lane: jflow\n")
    (root / "agents").mkdir()
    (root / "agents" / "builder.yml").write_text("job: Builds\nskill: jflow\nsteps: [spec, build, done]\n")
    (root / "agents" / "checker.yml").write_text("job: Checks\nskill: jflow\nsteps: [check]\n")
    (root / "harnesses").mkdir()
    (root / "harnesses" / "claude-code.yml").write_text(
        "name: Claude Code\nwake: [session]\ncommand: claude -p\nruns_on: local\npays_from: sub\n"
        "models:\n  anthropic: [m-spec]\nsecrets: []\n")
    (root / "harnesses" / "codex.yml").write_text(
        "name: Codex\nwake: [session]\ncommand: codex exec\nruns_on: local\npays_from: sub\n"
        "models:\n  openai: [m-check]\nsecrets: []\n")
    (root / "roster.yml").write_text(
        "schema_version: 1\nseats:\n"
        "  spec:\n    role: builder\n    harness: claude-code\n    model: m-spec\n    vendor: anthropic\n"
        "    effort: high\n    fallback: null\n"
        "  build:\n    role: builder\n    harness: claude-code\n    model: m-spec\n    vendor: anthropic\n"
        "    effort: high\n    fallback: null\n"
        "  check:\n    role: checker\n    harness: codex\n    model: m-check\n    vendor: openai\n"
        "    effort: high\n    fallback: null\n")
    (root / "AGENTS.md").write_text(f"# {name}\n")
    (root / "PRODUCT.md").write_text(f"# {name}\n\n{purpose}\n")
    (root / "scores").mkdir()
    (root / "scores" / "decisions.jsonl").write_text(json.dumps(
        {"v": 1, "id": "seed:1", "at": "2026-11-01T00:00:00+00:00", "repo": repo, "target": "#1", "kind": "gate",
         "decision": "approve", "reason": "seeded decision", "actor": "tester", "context": {}, "source": "seed"}) + "\n")
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "CODEOWNERS").write_text(
        "/hq.yml       @tester\n/roster.yml   @tester\n/routing.yml  @tester\n/.github/     @tester\n")
    (root / ".github" / "workflows" / "ci.yml").write_text(f"name: {name} CI\non: [push, pull_request]\n")
    for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(root), *args], check=True, env=env)


def hq_org(path: Path, env: dict):
    """The HQ acme/hq that runs both factories, with one steering doc and one vault entry name (#283)."""
    path.mkdir(parents=True)
    (path / "org.yml").write_text(
        "schema_version: 1\nname: acme\nfactories: [acme/inst, acme/two]\njev: false\nhosted_agents: false\n"
        "different_vendors: true\nzero_human_merge: false\nowners: [tester]\ndocs: [BRAND.md]\nvault: [STRIPE_KEY]\n")
    (path / "BRAND.md").write_text("# Brand voice\n\nPlain words, no hype.\n")
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", "git@github.com:acme/hq.git"],
                 ["add", "."], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(path), *args], check=True, env=env)


def seed(scratch: Path, env: dict):
    """Two factories, `inst` (org/demo) and `two` (org/two), under the HQ acme/hq, which factories.yml points at;
    their checkouts, the stub bin folder and gh seed. inst declares `hq: acme/hq`; two is only listed in org.yml."""
    work = scratch / "work"
    factory(work / "inst", "inst", "org/demo", "A factory that ships the demo app.", env, hq="acme/hq")
    factory(work / "factory-two", "two", "org/two", "A second factory for the two app.", env)
    hq_org(work / "hq-org", env)
    git_repo(work / "demo", "org/demo", env)
    git_repo(work / "two", "org/two", env)
    bin_dir = scratch / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(f"#!/bin/sh\nexec {sys.executable} {SCRIPTS / 'stubs' / 'gh.py'} \"$@\"\n")
    (bin_dir / "claude-agent-acp").write_text(f"#!/bin/sh\nexec {sys.executable} {REPO / 'tests' / 'acp_stub.py'} \"$@\"\n")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    (scratch / "gh-seed.json").write_text(json.dumps({"login": "tester", "issues": SEED_ISSUES}, indent=1))
    for d in ("state", "config", "home", "tmp", "logs"):
        (scratch / d).mkdir()
    (scratch / "config" / "hq").mkdir()
    (scratch / "config" / "hq" / "factories.yml").write_text(
        f"hq: {work / 'hq-org'}\npaths:\n  acme/inst: {work / 'inst'}\n  acme/two: {work / 'factory-two'}\n")


def child_env(scratch: Path, t3_token: str | None) -> dict:
    """The environment of everything `up` starts: no GitHub credentials, stubs first on PATH, scratch state."""
    env = {k: v for k, v in os.environ.items() if not SECRET_NAME.search(k) and not k.startswith(("HQ_", "GH_"))}
    env.update({
        "PATH": f"{scratch / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}", "TMPDIR": str(scratch / "tmp"),
        "XDG_STATE_HOME": str(scratch / "state"), "XDG_CONFIG_HOME": str(scratch / "config"),
        "GH_TOKEN": "", "GITHUB_TOKEN": "", "GH_HOST": "github.invalid", "GH_CONFIG_DIR": str(scratch / "config" / "gh"),
        "USER": "tester", "GIT_AUTHOR_NAME": "verify-hq", "GIT_AUTHOR_EMAIL": "verify-hq@example.invalid",
        "GIT_COMMITTER_NAME": "verify-hq", "GIT_COMMITTER_EMAIL": "verify-hq@example.invalid",
        "VERIFY_HQ_GH_SEED": str(scratch / "gh-seed.json"), "VERIFY_HQ_GH_LOG": str(scratch / "logs" / "gh.jsonl"),
        "VERIFY_HQ_SIGNALS": str(scratch / "logs" / "signals.log"), "STUB_ACP_LOG": str(scratch / "logs" / "acp.jsonl"),
        "VERIFY_HQ_T3_LOG": str(scratch / "logs" / "t3.jsonl"), "PYTHONDONTWRITEBYTECODE": "1"})
    if t3_token:
        env["HQ_T3_TOKEN"] = t3_token
    return env


def plan(port: int, browser: bool, t3: bool) -> dict:
    """What `up` would start, for --dry-run: nothing is created or spawned."""
    base = short_tmp()
    steps = [f"create {base}/hqv-XXXXXX with factories inst (org/demo) and two (org/two) under HQ acme/hq, git "
             "checkouts and stubs",
             f"start {' '.join(server_python())} {HQ} web --port {port} --no-open --conductor stubs/conductor.py "
             "--factory <scratch>/work/factory-two" + (" --t3-url <stub>" if t3 else "")]
    if t3:
        steps.insert(1, "start the T3 MCP stub (stubs/t3.py) on a free port")
    if browser:
        steps.append(f"start {browser_path(None)} --headless=new --remote-debugging-port=0 with TMPDIR under {base}")
    steps.append(f"record the instance in {REGISTRY}/<id>.json")
    return {"ok": True, "dry_run": True, "would": steps, "spawned": 0}


def wait_for(check, what: str, log: Path | None = None):
    deadline = time.time() + WAIT
    while time.time() < deadline:
        found = check()
        if found:
            return found
        time.sleep(0.1)
    tail = mask(log.read_text(errors="replace")[-1500:]) if log and log.is_file() else ""
    raise Fail(f"{what} was not ready after {WAIT}s; its log ends: {tail}")


def up(port: int = 0, browser: bool = True, t3: bool | str = False, browser_bin: str | None = None) -> dict:
    """Seed a scratch instance and start its processes; on any failure stop what started and raise Fail. t3 is
    True for the T3 MCP stub with a token in $HQ_T3_TOKEN, "oauth" for the stub as an OAuth server and no token."""
    if port and not port_free(port):
        raise Fail(f"port {port} busy: run `control down` or pass --port 0 for a free one")
    chromium = browser_path(browser_bin) if browser else None
    scratch = Path(tempfile.mkdtemp(prefix="hqv-", dir=short_tmp()))
    inst = {"id": scratch.name, "scratch": str(scratch), "tmpdir": str(scratch / "tmp"), "pids": {},
            "revision": revision(), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    token = (os.environ.get("HQ_T3_TOKEN") or DUMMY_T3_TOKEN) if t3 is True else None
    env = child_env(scratch, token)
    if t3 == "oauth":  # the stub is its own OAuth server and hq web starts signed out
        env["VERIFY_HQ_T3_OAUTH"] = "1"
    try:
        seed(scratch, env)
        logs = scratch / "logs"
        args = [*server_python(), str(HQ), "web", "--port", str(port), "--no-open",
                "--conductor", str(SCRIPTS / "stubs" / "conductor.py"),
                "--factory", str(scratch / "work" / "factory-two")]
        if t3:
            t3_log = logs / "t3-stub.log"
            with open(t3_log, "w") as out:
                proc = subprocess.Popen([sys.executable, str(SCRIPTS / "stubs" / "t3.py")], env=env, stdout=out, stderr=out,
                                        stdin=subprocess.DEVNULL, start_new_session=True)
            inst["pids"]["t3"] = proc.pid
            inst["t3_url"] = wait_for(lambda: next((line.strip() for line in t3_log.read_text().splitlines()
                                                    if line.startswith("http")), None), "the T3 stub", t3_log)
            args += ["--t3-url", inst["t3_url"]]
        server_log = logs / "server.log"
        with open(server_log, "w") as out:
            proc = subprocess.Popen(args, cwd=scratch / "work" / "inst", env=env, stdout=out, stderr=out,
                                    stdin=subprocess.DEVNULL, start_new_session=True)
        inst["pids"]["server"] = proc.pid

        def serving():
            if proc.poll() is not None:
                raise Fail(f"hq web exited {proc.returncode}: {mask(server_log.read_text(errors='replace')[-1500:])}")
            m = re.search(r"serving (http://127\.0\.0\.1:(\d+))/", server_log.read_text(errors="replace"))
            return m and (m[1], int(m[2]))
        inst["url"], inst["port"] = wait_for(serving, "hq web", server_log)
        wait_for(lambda: get(inst["url"] + "/api/state")[0] == 200, "hq web's /api/state", server_log)
        if chromium:
            profile = scratch / "profile"
            chrome_env = dict(env, HOME=str(scratch / "home"))
            with open(logs / "chromium.log", "w") as out:
                proc = subprocess.Popen([chromium, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run",
                                         "--no-default-browser-check", "--disable-background-networking",
                                         "--disable-component-update", "--disable-sync", f"--user-data-dir={profile}",
                                         "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
                                         "--window-size=1440,900", "about:blank"],
                                        env=chrome_env, stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                                        start_new_session=True)
            inst["pids"]["chromium"] = proc.pid

            def devtools():
                if proc.poll() is not None:
                    raise Fail(f"Chromium exited {proc.returncode}; its log ends: "
                               f"{mask((logs / 'chromium.log').read_text(errors='replace')[-800:])}")
                port_file = profile / "DevToolsActivePort"
                text = port_file.read_text() if port_file.is_file() else ""
                return int(text.split()[0]) if text.strip() else None
            inst["cdp_port"] = wait_for(devtools, "Chromium's DevTools port", logs / "chromium.log")
            inst["cdp"] = f"http://127.0.0.1:{inst['cdp_port']}"
            wait_for(lambda: get(inst["cdp"] + "/json/version")[0] == 200, "Chromium's DevTools endpoint")
        inst["factories"] = {"inst": str(scratch / "work" / "inst"), "two": str(scratch / "work" / "factory-two")}
        REGISTRY.mkdir(parents=True, exist_ok=True)
        (REGISTRY / f"{inst['id']}.json").write_text(json.dumps(inst, indent=1))
        (scratch / "instance.json").write_text(json.dumps(inst, indent=1))
        return inst
    except BaseException:
        teardown(inst)
        raise


# ---------------------------------------------------------------- find, check and stop

def instances() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(REGISTRY.glob("*.json"))] if REGISTRY.is_dir() else []


def evidence_dir(given: str | None) -> Path:
    """The evidence folder, created: outside every scratch folder, because `down` removes those whole."""
    out = (Path(given) if given else EVIDENCE / time.strftime("%Y%m%d-%H%M%S")).resolve()
    scratches = [Path(i["scratch"]).resolve() for i in instances()]
    with contextlib.suppress(Fail):
        scratches += [p.resolve() for p in short_tmp().glob("hqv-*")]
    inside = next((s for s in scratches if out == s or s in out.parents), None)
    if inside:
        raise Fail(f"--out {out} is inside the scratch folder {inside}, which `control down` removes: "
                   "pass a folder outside it, or leave --out out for .verify-evidence/")
    out.mkdir(parents=True, exist_ok=True)
    return out


def find(iid: str | None) -> dict:
    found = instances()
    if iid:
        match = [i for i in found if i["id"] == iid]
        if not match:
            raise Fail(f"no instance {iid}: `control status` lists the running ones")
        return match[0]
    if not found:
        raise Fail("no instance is up: run `control up` first")
    if len(found) > 1:
        raise Fail(f"{len(found)} instances are up: pass --id, one of {', '.join(i['id'] for i in found)}")
    return found[0]


def doctor(inst: dict) -> dict:
    """Read-only: each process alive, the port held by this run's server, the API answering and the build unchanged."""
    pids = inst["pids"]
    checks = [{"name": "server pid alive", "ok": alive(pids.get("server")), "detail": pids.get("server")},
              {"name": "port owned by this run's server", "ok": listening(pids.get("server") or 0, inst["port"]),
               "detail": inst["port"]}]
    code, body = get(inst["url"] + "/api/state")
    factories = [f["name"] for f in json.loads(body)["factories"]] if code == 200 else []
    checks.append({"name": "/api/state answers with both seeded factories", "ok": factories == ["inst", "two"],
                   "detail": factories or code})
    now, then = revision(), inst["revision"]
    checks.append({"name": "build revision unchanged since up", "ok": now == then,
                   "detail": {"at_up": then, "now": now}})
    if "chromium" in pids:
        checks.append({"name": "chromium pid alive", "ok": alive(pids["chromium"]), "detail": pids["chromium"]})
        checks.append({"name": "chromium DevTools answers", "ok": get(inst["cdp"] + "/json/version")[0] == 200,
                       "detail": inst["cdp"]})
    if "t3" in pids:
        checks.append({"name": "T3 stub pid alive", "ok": alive(pids["t3"]), "detail": inst.get("t3_url")})
    ok = all(c["ok"] for c in checks)
    out = {"ok": ok, "id": inst["id"], "url": inst["url"], "checks": checks}
    if not ok:
        out["next"] = ("restart: `control down --id ID` then `control up`" if now != then else
                       "run `control down --id ID` and `control up` again; see the scratch logs folder")
    return out


def teardown(inst: dict) -> dict:
    """Stop the processes this instance started, by the PIDs `up` recorded, and remove its scratch folder."""
    stopped = {}
    for name in ("chromium", "server", "t3"):
        pid = inst["pids"].get(name)
        if pid:
            stopped[name] = {"pid": pid, "was_running": stop_group(pid), "running_now": bool(group(pid))}
    scratch = Path(inst["scratch"])
    if scratch.name.startswith("hqv-") and scratch.is_dir():
        shutil.rmtree(scratch, ignore_errors=True)
    (REGISTRY / f"{inst['id']}.json").unlink(missing_ok=True)
    return {"ok": not any(s["running_now"] for s in stopped.values()), "id": inst["id"], "stopped": stopped,
            "scratch_removed": not scratch.exists()}
