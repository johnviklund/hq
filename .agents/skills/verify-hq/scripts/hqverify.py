"""verify-hq's lifecycle, standard library only: seed a scratch hq instance, start `hq web` and headless Chromium on
their own ports, check them, stop exactly what was started, and mask secrets in everything printed or saved.

An instance lives in a short scratch folder, `<short tmp>/hqv-XXXXXX/`, recorded in
`.verify-evidence/.instances/<id>.json`. `down` removes both and never touches an evidence folder."""
from __future__ import annotations

import contextlib
import email.parser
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
import tarfile
import tempfile
import time
import zipfile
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


class Blocked(Fail):
    """A blocked check (missing Python, uv/pip, or build/runtime dependencies): ok is false and blocked is true."""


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
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as r:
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


def factory(root: Path, name: str, repo: str, purpose: str, env: dict, hq: str | None = None, *,
            jev: bool = True, hosted_agents: bool = True, repo_rules: dict | None = None):
    root.mkdir(parents=True)
    rr_block = ""
    if repo_rules:
        rr_block = "repo_rules:\n" + "".join(
            f"  {r}:\n" + "".join(f"    {k}: {'true' if v else 'false'}\n" for k, v in vals.items())
            for r, vals in repo_rules.items()
        )
    (root / "hq.yml").write_text(
        f"schema_version: 1\nname: {name}\ngate_label: needs-human\ngate_column: Escalated\n"
        f"jev: {'true' if jev else 'false'}\nhosted_agents: {'true' if hosted_agents else 'false'}\n"
        + rr_block
        + (f"hq: {hq}\n" if hq else "")
        + f"owners: [tester]\nrepos:\n- {repo}\nlanes:\n  jflow:\n    description: code changes\n"
        "    steps: [spec, build, check, done]\ndefault_lane: jflow\n"
    )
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
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", f"git@github.com:acme/{name}.git"],
                 ["add", "."], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(root), *args], check=True, env=env)


def hq_org(path: Path, env: dict):
    """The HQ acme/hq that runs both factories, with one steering doc and one vault entry name (#283)."""
    path.mkdir(parents=True)
    (path / "org.yml").write_text(
        "schema_version: 1\nname: acme\nfactories: [acme/inst, acme/two]\njev: true\nhosted_agents: true\n"
        "different_vendors: true\nzero_human_merge: false\nowners: [tester]\ndocs: [BRAND.md]\nvault: [STRIPE_KEY]\n")
    (path / "BRAND.md").write_text("# Brand voice\n\nPlain words, no hype.\n")
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", "git@github.com:acme/hq.git"],
                 ["add", "."], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(path), *args], check=True, env=env)


def seed(scratch: Path, env: dict):
    """Two factories, `inst` (org/demo) and `two` (org/two), under the HQ acme/hq, which factories.yml points at;
    their checkouts, the stub bin folder and gh seed. inst declares `hq: acme/hq`; two is only listed in org.yml."""
    work = scratch / "work"
    factory(work / "inst", "inst", "org/demo", "A factory that ships the demo app.", env, hq="acme/hq",
            jev=True, hosted_agents=True)
    factory(work / "factory-two", "two", "org/two", "A second factory for the two app.", env,
            jev=True, hosted_agents=True, repo_rules={"org/two": {"jev": False}})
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
                "--jflow", str(SCRIPTS / "stubs" / "jflow.py"),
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


# ---------------------------------------------------------------- install check

BLOCKED_MARKERS = (
    "failed to resolve requirements", "no solution found", "not found in the cache", "unsatisfiable",
    "network was disabled", "network access", "failed to fetch", "failed to download", "dns error",
    "could not find a version", "no matching distribution", "connection refused", "temporary failure in name",
    "read-only file system", "could not acquire lock", "offline", "no interpreter found", "no module named pip",
    "no solution found when resolving",
)
NET_MARKERS = (
    "failed to fetch", "failed to download", "dns error", "network", "connection refused",
    "temporary failure in name", "timed out", "could not resolve", "error sending request",
)
IMPORT_PROBE = """import json, os, shutil, sys
from pathlib import Path
import hq, org, yaml, markdown, hq_web, hq_templates
import hq_engine.brain as hq_brain
tpl_paths = [str(Path(p).resolve()) for p in list(hq_templates.__path__)]
tpl_dir = Path(tpl_paths[0]) if tpl_paths else None
web_dir = Path(hq_web.__file__).resolve().parent
print(json.dumps({
    "executable": str(Path(sys.executable).resolve()),
    "version": ".".join(map(str, sys.version_info[:3])),
    "hq_bin": str(Path(shutil.which("hq")).resolve()) if shutil.which("hq") else None,
    "hq": str(Path(hq.__file__).resolve()),
    "org": str(Path(org.__file__).resolve()),
    "hq_engine.brain": str(Path(hq_brain.__file__).resolve()),
    "hq_templates": tpl_paths[0] if tpl_paths else None,
    "hq_web": str(Path(hq_web.__file__).resolve()),
    "template_routing_exists": bool(tpl_dir and (tpl_dir / "routing.yml").is_file()),
    "web_dist_exists": (web_dir / "dist" / "index.html").is_file(),
    "hq_root_env": os.environ.get("HQ_ROOT"),
    "pythonpath_env": os.environ.get("PYTHONPATH"),
}))
"""


def install_tmp() -> Path:
    """A writable temp folder for `install`: honors VERIFY_HQ_TMP and TMPDIR of any length."""
    for base in (os.environ.get("VERIFY_HQ_TMP"), os.environ.get("TMPDIR"), "/tmp", "/dev/shm",
                 os.environ.get("XDG_RUNTIME_DIR")):
        if base and os.path.isdir(base) and os.access(base, os.W_OK | os.X_OK):
            return Path(base)
    raise Fail("no writable temp folder: set VERIFY_HQ_TMP or TMPDIR to a writable folder")


def _is_truthy(val: str | None) -> bool:
    return bool(val and val.strip().lower() not in ("0", "false", "no", "off", ""))


def _is_offline(env: dict) -> bool:
    return _is_truthy(env.get("UV_OFFLINE")) or _is_truthy(env.get("PIP_NO_INDEX"))


def _install_build_env(scratch_tmp: Path) -> dict:
    """Environment for phase 1 (wheel build and venv install): keeps uv/pip caches and downloads, strips secrets."""
    env = {k: v for k, v in os.environ.items()
           if not SECRET_NAME.search(k) and not k.startswith(("HQ_", "GH_", "GITHUB_")) and k != "PYTHONPATH"}
    env.update({"TMPDIR": str(scratch_tmp), "PYTHONDONTWRITEBYTECODE": "1", "GH_TOKEN": "", "GITHUB_TOKEN": ""})
    if env.get("UV_CACHE_DIR") and not env.get("PIP_CACHE_DIR"):
        env["PIP_CACHE_DIR"] = env["UV_CACHE_DIR"]
    if _is_truthy(env.get("UV_OFFLINE")) and not env.get("PIP_NO_INDEX"):
        env["PIP_NO_INDEX"] = "1"
    return env


def _install_check_env(venv_dir: Path, run_dir: Path) -> dict:
    """Environment for phase 2 (offline package checks): clears HQ_ROOT, PYTHONPATH, and GitHub credentials."""
    keep = ("LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "SYSTEMROOT", "LD_LIBRARY_PATH")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update({
        "PATH": f"{venv_dir / 'bin'}{os.pathsep}{run_dir / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
        "HOME": str(run_dir / "home"), "XDG_CONFIG_HOME": str(run_dir / "config"),
        "XDG_STATE_HOME": str(run_dir / "state"), "XDG_CACHE_HOME": str(run_dir / "cache"),
        "TMPDIR": str(run_dir / "tmp"), "VIRTUAL_ENV": str(venv_dir),
        "GH_TOKEN": "", "GITHUB_TOKEN": "", "GH_HOST": "github.invalid",
        "GH_CONFIG_DIR": str(run_dir / "config" / "gh"), "USER": "tester",
        "GIT_AUTHOR_NAME": "verify-hq", "GIT_AUTHOR_EMAIL": "verify-hq@example.invalid",
        "GIT_COMMITTER_NAME": "verify-hq", "GIT_COMMITTER_EMAIL": "verify-hq@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
        "NO_PROXY": "127.0.0.1,localhost", "HTTP_PROXY": "", "HTTPS_PROXY": "", "ALL_PROXY": "",
    })
    return env


def _uv_run(args: list[str], env: dict, *, cwd: Path | None = None, allow_offline_retry: bool = False,
            offline_state: dict | None = None) -> subprocess.CompletedProcess:
    use_off = bool(offline_state and offline_state.get("offline"))
    cmd = ["uv", *args, *(["--offline"] if use_off and "--offline" not in args else [])]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, env=env, stdin=subprocess.DEVNULL, timeout=300)
    if proc.returncode != 0 and allow_offline_retry and not use_off and not _is_offline(env) and "--offline" not in args:
        combined = (proc.stderr + "\n" + proc.stdout).lower()
        if any(m in combined for m in NET_MARKERS):
            proc = subprocess.run(["uv", *args, "--offline"], capture_output=True, text=True, cwd=cwd, env=env,
                                  stdin=subprocess.DEVNULL, timeout=300)
            if proc.returncode == 0 and offline_state is not None:
                offline_state["offline"] = True
    return proc


def _python_version(exe: str, env: dict) -> str:
    try:
        proc = subprocess.run([exe, "-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))"],
                              capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30)
    except OSError as e:
        raise Blocked(f"blocked: Python interpreter {exe} failed to start: {mask(str(e))}") from None
    if proc.returncode != 0 or not proc.stdout.strip():
        tail = mask((proc.stderr or proc.stdout).strip()[-400:])
        raise Blocked(f"blocked: Python interpreter {exe} failed version check: {tail}")
    return proc.stdout.strip().splitlines()[-1].strip()


def _resolve_python(spec: str, env: dict, use_uv: bool) -> dict:
    if "/" in spec or os.sep in spec or spec.startswith("."):
        path = Path(spec)
        if not (path.is_file() and os.access(path, os.X_OK)):
            raise Blocked(f"blocked: Python interpreter not found or not executable: {spec}")
        ver = _python_version(str(path), env)
        return {"spec": spec, "executable": str(path), "resolved": str(path.resolve()), "version": ver}
    if use_uv:
        proc = _uv_run(["python", "find", "--no-python-downloads", spec], env)
        if proc.returncode != 0 and not _is_offline(env) and env.get("UV_PYTHON_DOWNLOADS", "").lower() != "never":
            proc = _uv_run(["python", "find", spec], env)
        if proc.returncode != 0 or not proc.stdout.strip():
            tail = mask((proc.stderr or proc.stdout).strip()[-600:])
            raise Blocked(f"blocked: Python {spec} is unavailable: {tail}")
        exe = proc.stdout.strip().splitlines()[-1].strip()
        ver = _python_version(exe, env)
        return {"spec": spec, "executable": exe, "resolved": str(Path(exe).resolve()), "version": ver}
    cand = shutil.which(spec) or shutil.which(f"python{spec}")
    if not cand and spec == f"{sys.version_info[0]}.{sys.version_info[1]}":
        cand = sys.executable
    if not cand:
        raise Blocked(f"blocked: Python {spec} is unavailable on PATH (install Python {spec} or uv)")
    ver = _python_version(cand, env)
    if re.fullmatch(r"\d+\.\d+", spec) and not ver.startswith(f"{spec}."):
        raise Blocked(f"blocked: Python {spec} resolved to incompatible version {ver} at {cand}")
    return {"spec": spec, "executable": cand, "resolved": str(Path(cand).resolve()), "version": ver}


def _wheel_metadata(wheel: Path) -> dict:
    with zipfile.ZipFile(wheel) as zf:
        meta_names = [n for n in zf.namelist() if n.endswith(".dist-info/METADATA")]
        if len(meta_names) != 1:
            raise Fail(f"wheel {wheel.name} has {len(meta_names)} METADATA files; expected 1")
        msg = email.parser.Parser().parsestr(zf.read(meta_names[0]).decode("utf-8", errors="replace"))
    req = (msg.get("Requires-Python") or "").strip()
    clauses = [c.strip().replace(" ", "") for c in req.split(",") if c.strip()]
    excludes_39 = any(c in ("!=3.9", "!=3.9.*", "<3.9", ">3.9") or c.startswith("<3.9.") for c in clauses)
    req_ok = ">=3.9" in clauses and not excludes_39
    return {"filename": wheel.name, "name": (msg.get("Name") or "").strip(),
            "version": (msg.get("Version") or "").strip(), "requires_python": req, "requires_python_ok": req_ok}


def _archive_and_build_wheel(scratch: Path, env: dict, use_uv: bool,
                             offline_state: dict | None = None) -> tuple[str, Path, dict]:
    head_p = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True,
                            stdin=subprocess.DEVNULL)
    if head_p.returncode != 0 or not head_p.stdout.strip():
        raise Fail(f"git rev-parse HEAD failed: {mask((head_p.stderr or head_p.stdout).strip())}")
    head = head_p.stdout.strip()
    tar_path = scratch / "head.tar"
    src_dir = scratch / "src"
    src_dir.mkdir()
    arch = subprocess.run(["git", "-C", str(REPO), "archive", "--format=tar", "-o", str(tar_path), "HEAD"],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if arch.returncode != 0:
        raise Fail(f"git archive HEAD failed: {mask((arch.stderr or arch.stdout).strip())}")
    with tarfile.open(tar_path, "r:") as tf:
        extra = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        tf.extractall(src_dir, **extra)
    dist_dir = scratch / "dist"
    dist_dir.mkdir()
    if use_uv:
        proc = _uv_run(["build", "--wheel", "--no-build-logs", "--no-create-gitignore", "--out-dir", str(dist_dir),
                        str(src_dir)], env, allow_offline_retry=True, offline_state=offline_state)
    else:
        cmd = [sys.executable, "-m", "pip", "wheel", "--no-deps", "--wheel-dir", str(dist_dir), str(src_dir)]
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=300)
    if proc.returncode != 0:
        combined = (proc.stderr or "") + "\n" + (proc.stdout or "")
        tail = mask(combined.strip()[-1000:])
        if any(m in combined.lower() for m in BLOCKED_MARKERS):
            raise Blocked(f"blocked: wheel build dependencies unavailable: {tail}")
        raise Fail(f"wheel build failed: {tail}")
    wheels = sorted(dist_dir.glob("*.whl"))
    if len(wheels) != 1:
        raise Fail(f"expected 1 wheel from HEAD archive, found {len(wheels)}: {[w.name for w in wheels]}")
    return head, wheels[0], _wheel_metadata(wheels[0])


def _create_and_install_venv(venv_dir: Path, wheel: Path, py_info: dict, env: dict, use_uv: bool,
                             offline_state: dict | None = None) -> tuple[Path, Path]:
    if use_uv:
        p1 = _uv_run(["venv", "--no-project", "--no-python-downloads", "--python", py_info["executable"],
                      str(venv_dir)], env)
        if p1.returncode != 0:
            tail = mask((p1.stderr or p1.stdout).strip()[-600:])
            raise Blocked(f"blocked: failed to create venv for Python {py_info['version']}: {tail}")
        venv_py = venv_dir / "bin" / "python"
        p2 = _uv_run(["pip", "install", "--python", str(venv_py), "--link-mode=copy", str(wheel)], env,
                     allow_offline_retry=True, offline_state=offline_state)
    else:
        p1 = subprocess.run([py_info["executable"], "-m", "venv", str(venv_dir)], capture_output=True, text=True,
                            env=env, stdin=subprocess.DEVNULL, timeout=120)
        if p1.returncode != 0:
            tail = mask((p1.stderr or p1.stdout).strip()[-600:])
            raise Blocked(f"blocked: failed to create venv for Python {py_info['version']}: {tail}")
        venv_py = venv_dir / "bin" / "python"
        p2 = subprocess.run([str(venv_py), "-m", "pip", "install", str(wheel)], capture_output=True, text=True,
                            env=env, stdin=subprocess.DEVNULL, timeout=300)
    if p2.returncode != 0:
        combined = (p2.stderr or "") + "\n" + (p2.stdout or "")
        tail = mask(combined.strip()[-1000:])
        if any(m in combined.lower() for m in BLOCKED_MARKERS):
            raise Blocked(f"blocked: runtime dependencies unavailable for Python {py_info['version']}: {tail}")
        raise Fail(f"wheel install failed for Python {py_info['version']}: {tail}")
    hq_bin = venv_dir / "bin" / "hq"
    if not hq_bin.is_file():
        raise Fail(f"installed venv missing hq console script: {hq_bin}")
    return venv_py, hq_bin


def _check_installed_env(venv_dir: Path, venv_py: Path, hq_bin: Path, run_dir: Path, wheel_version: str,
                         active_pgids: list[int]) -> dict:
    for sub in ("work", "home", "config", "state", "cache", "tmp", "logs", "bin"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    (run_dir / "config" / "gh").mkdir(parents=True, exist_ok=True)
    gh_stub = run_dir / "bin" / "gh"
    gh_stub.write_text("#!/bin/sh\necho 'offline: gh is disabled during verify-hq install check' >&2\nexit 1\n")
    gh_stub.chmod(0o755)
    work_dir = run_dir / "work"
    env = _install_check_env(venv_dir, run_dir)
    repo_root = REPO.resolve()
    venv_root = venv_dir.resolve()
    checks: dict[str, dict] = {}

    def run_cmd(cmd: list[str], cwd: Path = work_dir) -> subprocess.CompletedProcess:
        return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, env=env,
                              stdin=subprocess.DEVNULL, timeout=120)

    def fail_detail(proc: subprocess.CompletedProcess) -> dict:
        return {"ok": False, "returncode": proc.returncode,
                "stdout": proc.stdout.strip()[-400:], "stderr": proc.stderr.strip()[-400:]}

    # 1. Venv imports and module path isolation
    probe = run_cmd([str(venv_py), "-c", IMPORT_PROBE])
    imports_info: dict = {}
    if probe.returncode != 0:
        checks["venv_imports"] = fail_detail(probe)
    else:
        imports_info = json.loads(probe.stdout)
        mod_keys = ("hq", "org", "hq_engine.brain", "hq_templates", "hq_web", "hq_bin")
        paths = [Path(imports_info[k]) for k in mod_keys if imports_info.get(k)]
        all_in_venv = len(paths) == len(mod_keys) and all(venv_root in p.parents for p in paths)
        none_in_checkout = all(repo_root not in p.parents and p != repo_root for p in paths)
        imports_info["all_in_venv"] = all_in_venv
        imports_info["none_in_checkout"] = none_in_checkout
        ok_imp = (all_in_venv and none_in_checkout and imports_info.get("template_routing_exists")
                  and imports_info.get("web_dist_exists") and imports_info.get("hq_root_env") is None
                  and imports_info.get("pythonpath_env") is None)
        checks["venv_imports"] = {"ok": bool(ok_imp)}
        if not ok_imp:
            checks["venv_imports"]["detail"] = imports_info

    # 2. --version
    p = run_cmd([str(hq_bin), "--version"])
    want_ver = f"hq {wheel_version}"
    checks["version"] = ({"ok": True, "output": p.stdout.strip()} if p.returncode == 0 and p.stdout.strip() == want_ver
                         else {**fail_detail(p), "expected": want_ver})

    # 3. init
    inst_dir = work_dir / "inst"
    p = run_cmd([str(hq_bin), "init", str(inst_dir)])
    init_ok = (p.returncode == 0 and (inst_dir / "hq.yml").is_file()
               and (inst_dir / "routing.yml").is_file() and (inst_dir / "rubrics" / "code.md").is_file())
    checks["init"] = {"ok": True} if init_ok else fail_detail(p)

    # 4. check all
    p = run_cmd([str(hq_bin), "--root", str(inst_dir), "check", "all"])
    checks["check_all"] = ({"ok": True} if p.returncode == 0 and "all check passed" in p.stdout else fail_detail(p))

    # 5. route --list
    p = run_cmd([str(hq_bin), "--root", str(inst_dir), "route", "--list"])
    checks["route_list"] = ({"ok": True} if p.returncode == 0 and "code" in p.stdout else fail_detail(p))

    # 6. board --labels status:review,needs-human -> Escalated
    p = run_cmd([str(hq_bin), "--root", str(inst_dir), "board", "--labels", "status:review,needs-human"])
    try:
        board_status = json.loads(p.stdout).get("Status") if p.returncode == 0 else None
    except ValueError:
        board_status = None
    checks["board_escalated"] = ({"ok": True, "status": board_status}
                                 if p.returncode == 0 and board_status == "Escalated" else fail_detail(p))

    # 7. brain init
    p = run_cmd([str(hq_bin), "--root", str(inst_dir), "brain", "init"])
    checks["brain_init"] = ({"ok": True} if p.returncode == 0 and (inst_dir / "brain").is_dir() else fail_detail(p))

    # 8. brain check
    p = run_cmd([str(hq_bin), "--root", str(inst_dir), "brain", "check"])
    checks["brain_check"] = {"ok": True} if p.returncode == 0 else fail_detail(p)

    # 9. org init
    org_dir = work_dir / "hq-org"
    p = run_cmd([str(hq_bin), "org", "init", str(org_dir), "--name", "acme"])
    checks["org_init"] = ({"ok": True} if p.returncode == 0 and (org_dir / "org.yml").is_file() else fail_detail(p))

    # 10. org check
    p = run_cmd([str(hq_bin), "org", "check", str(org_dir)])
    checks["org_check"] = ({"ok": True} if p.returncode == 0 and "org check passed" in p.stdout else fail_detail(p))

    # 11. hq web / and /api/state
    web_log = run_dir / "logs" / "web.log"
    web_proc = None
    web_stopped = True
    try:
        with open(web_log, "w") as out:
            web_proc = subprocess.Popen([str(hq_bin), "--root", str(inst_dir), "web", "--port", "0", "--no-open"],
                                        cwd=inst_dir, env=env, stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                                        start_new_session=True)
        active_pgids.append(web_proc.pid)

        def serving():
            if web_proc.poll() is not None:
                raise Fail(f"hq web exited {web_proc.returncode}: {mask(web_log.read_text(errors='replace')[-1000:])}")
            m = re.search(r"serving (http://127\.0\.0\.1:(\d+))/", web_log.read_text(errors="replace"))
            return m and m[1]

        url = wait_for(serving, "installed hq web", web_log)
        root_code, root_body = get(url + "/")
        api_code, api_body = get(url + "/api/state")
        factories = []
        if api_code == 200:
            with contextlib.suppress(ValueError, KeyError, TypeError):
                factories = [f["name"] for f in json.loads(api_body).get("factories", [])]
        web_ok = (root_code == 200 and b"<html" in root_body.lower() and api_code == 200 and "inst" in factories)
        checks["hq_web"] = {"ok": web_ok, "root_status": root_code, "api_state_status": api_code,
                            "factories": factories}
        if not web_ok:
            checks["hq_web"]["log_tail"] = web_log.read_text(errors="replace")[-600:]
    except Fail as e:
        checks["hq_web"] = {"ok": False, "error": str(e)}
    finally:
        if web_proc is not None:
            stop_group(web_proc.pid)
            with contextlib.suppress(subprocess.TimeoutExpired):
                web_proc.wait(timeout=5)
            web_stopped = not group(web_proc.pid)
            if web_proc.pid in active_pgids and web_stopped:
                active_pgids.remove(web_proc.pid)

    return {"ok": all(c["ok"] for c in checks.values()), "imports": imports_info, "checks": checks,
            "web_stopped": web_stopped}


def install_plan(pythons: list[str] | None = None) -> dict:
    """What `install` would do, for --dry-run: creates and spawns nothing."""
    targets = list(pythons) if pythons else [sys.executable, "3.9"]
    base = install_tmp()
    steps = [
        f"archive git HEAD of {REPO} into a temporary folder under {base}/hqv-install-XXXXXX",
        "build one wheel from the HEAD archive and verify Requires-Python >=3.9 metadata",
        f"create a fresh venv per Python ({', '.join(targets)}) and install the built wheel",
        "run offline checks outside the checkout with HQ_ROOT, PYTHONPATH and GitHub credentials cleared: "
        "venv imports, --version, init, check all, route --list, board --labels status:review,needs-human, "
        "brain init/check, org init/check, and hq web / and /api/state",
        "stop hq web and remove the temporary folder",
    ]
    return {"ok": True, "dry_run": True, "spawned": 0, "pythons": targets, "would": steps}


def install_check(pythons: list[str] | None = None) -> dict:
    """Archive HEAD, build one wheel, install it in fresh venvs, run offline package checks, and clean up."""
    use_uv = shutil.which("uv") is not None
    scratch = Path(tempfile.mkdtemp(prefix="hqv-install-", dir=install_tmp()))
    active_pgids: list[int] = []
    try:
        scratch_tmp = scratch / "tmp"
        scratch_tmp.mkdir()
        build_env = _install_build_env(scratch_tmp)
        raw_specs = [(s, s) for s in pythons] if pythons else [("host", sys.executable), ("3.9", "3.9")]
        targets: list[dict] = []
        by_resolved: dict[str, dict] = {}
        for role, spec in raw_specs:
            info = _resolve_python(spec, build_env, use_uv)
            if not pythons and info["resolved"] in by_resolved:
                by_resolved[info["resolved"]]["roles"].append(role)
            else:
                entry = {**info, "roles": [role]}
                targets.append(entry)
                by_resolved[info["resolved"]] = entry
        offline_state = {"offline": _is_offline(build_env)}
        head, wheel, wheel_meta = _archive_and_build_wheel(scratch, build_env, use_uv, offline_state)
        envs_out = []
        all_web_stopped = True
        for idx, target in enumerate(targets, 1):
            venv_dir = scratch / f"venv-{idx}"
            run_dir = scratch / f"run-{idx}"
            venv_py, hq_bin = _create_and_install_venv(venv_dir, wheel, target, build_env, use_uv, offline_state)
            res = _check_installed_env(venv_dir, venv_py, hq_bin, run_dir, wheel_meta["version"], active_pgids)
            all_web_stopped = all_web_stopped and res["web_stopped"]
            envs_out.append({
                "spec": target["spec"], "roles": target["roles"], "executable": target["executable"],
                "version": target["version"], "ok": res["ok"], "imports": res["imports"], "checks": res["checks"],
            })
    finally:
        for pgid in active_pgids:
            stop_group(pgid)
        still_running = any(group(pgid) for pgid in active_pgids)
        if scratch.name.startswith("hqv-install-") and scratch.is_dir():
            shutil.rmtree(scratch, ignore_errors=True)
        scratch_removed = not scratch.exists()

    ok = (wheel_meta["requires_python_ok"] and all(e["ok"] for e in envs_out)
          and scratch_removed and not still_running and all_web_stopped)
    return {
        "ok": ok,
        "head": head,
        "wheel": wheel_meta,
        "offline_env": {"hq_root_cleared": True, "pythonpath_cleared": True,
                        "github_credentials_cleared": True, "outside_checkout": True},
        "environments": envs_out,
        "cleanup": {"scratch_removed": scratch_removed, "web_stopped": all_web_stopped and not still_running},
    }
