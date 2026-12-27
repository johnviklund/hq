"""Config hq cannot read stops what depends on it (#368): the host registry, a lone alias of an HQ, `hq vault set` before
and after its value is read, and each factory hq web serves. Every case holds on Python 3.9 and 3.14, whose pathlib
differ: 3.9 raises on a denied folder, 3.14 calls it missing."""
import contextlib
import fcntl
import json
import os
import subprocess
import sys
import termios

import hq
import pytest
import test_conduct
import test_hosts
import test_hosts_web
import test_web
import yaml
from test_conduct import HQ, target_repo
from test_hosts import A_KEY, config, org_at, register, seen, set_key, studio, vault_calls, write
from test_hosts_web import effects
from test_org import git, host
from test_vault import hq_cmd, sha
from test_web import finished, wait_until

ws, box, web, hosted = test_conduct.ws, test_hosts.box, test_web.web, test_hosts_web.hosted
pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
NEW = "hqv-replacement-marker"  # synthetic


@contextlib.contextmanager
def locked(path):
    """`path` with every permission removed, given back at the end so pytest can clean up."""
    mode = path.stat().st_mode
    path.chmod(0)
    try:
        yield
    finally:
        path.chmod(mode)


def edit(file, **changes):
    """Change keys of a YAML file; None removes one."""
    data = {**yaml.safe_load(file.read_text()), **changes}
    file.write_text(yaml.safe_dump({k: v for k, v in data.items() if v is not None}, sort_keys=False))


def stops(r, *words):
    """An intentional refusal: a non-zero exit that names the cause, with no traceback and no value."""
    out = r.stdout + r.stderr
    assert r.returncode not in (0, None) and "Traceback" not in out and NEW not in out, out
    assert all(w in out for w in words), out


def start_web(cwd, *args):
    """`hq web`'s exit when it refuses to start, None when it serves."""
    proc = subprocess.Popen([sys.executable, str(HQ), "web", "--port", "0", "--no-open", *args], cwd=cwd,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if "serving http" in proc.stdout.readline():
        proc.terminate()
        proc.communicate(timeout=10)
        return None
    out, err = proc.communicate(timeout=10)
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


@pytest.fixture
def org_a(box):
    """HQ A, on `hq:` alone, lists org/inst and names HQ_KEY, which holds A_KEY. inst connects org/demo."""
    a = org_at(box, "hq-a", ["org/inst"], "org/hq", jev=True)
    inst = studio(box, "inst", "org/inst", "inst", repos=["org/demo"])
    target_repo(box / "work" / "demo", "org/demo")
    host(box, hq=str(a))
    set_key(inst, "HQ_KEY", A_KEY)
    return box, a, inst


def test_an_unreadable_registry_stops_every_command_until_it_can_be_read(org_a):  # row 1
    ws, a, inst = org_a
    before = (ws / "store.json").read_bytes()
    vault_calls(ws)
    with locked(hq.factories_file().parent):
        for r in (hq_cmd("context", "org/demo#1", cwd=inst), hq_cmd("vault", "set", "HQ_KEY", cwd=inst, stdin=NEW),
                  start_web(inst)):
            stops(r, "factories.yml: cannot read")
            assert "hq: (none)" not in r.stdout
    assert vault_calls(ws) == [] and (ws / "store.json").read_bytes() == before
    assert f"hq: {a}\n" in hq_cmd("context", "org/demo#1", cwd=inst).stdout and start_web(inst) is None
    set_key(inst, "HQ_KEY", A_KEY)
    assert (ws / "store.json").read_bytes() == before

    hq.factories_file().unlink()
    hq.factories_file().symlink_to(ws / "gone.yml")
    stops(hq_cmd("context", "org/demo#1", cwd=inst), "symlink to a missing file")


def test_an_empty_registry_list_counts_as_registered(box):  # row 1
    for text, want in (("hqs: []", True), ("retired_scopes: []", True), ("chat_permissions: ask", False)):
        hq.factories_file().parent.mkdir(parents=True, exist_ok=True)
        hq.factories_file().write_text(text + "\n")
        assert hq.hosts.registered(hq.org.read_host(hq)) is want


def paused_set(cwd, change):
    """`hq vault set HQ_KEY` with `change` made once hq has taken the first half of the value off the pipe."""
    out, into = os.pipe()
    proc = subprocess.Popen([sys.executable, str(HQ), "vault", "set", "HQ_KEY"], cwd=cwd, stdin=out,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        os.write(into, NEW[:8].encode())
        wait_until(lambda: proc.poll() is not None
                   or not int.from_bytes(fcntl.ioctl(out, termios.FIONREAD, b"\0" * 4), sys.byteorder))
        assert proc.poll() is None, proc.stderr.read()
        change()
        os.write(into, NEW[8:].encode())
    finally:
        os.close(into)
        os.close(out)
    stdout, stderr = proc.communicate(timeout=20)
    return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)


def unread_policy(a, inst, name):
    """A factory file that turns off the vendor rule its HQ sets, then loses read access."""
    edit(a / "org.yml", different_vendors=True)
    file = inst / name
    file.parent.mkdir(exist_ok=True)
    file.write_text(json.dumps({"different_vendors": False}))
    file.chmod(0)


# What breaks the ownership of HQ_KEY, and a word the refusal must hold. Each runs before the value is asked for and
# again while hq waits for it.
BREAKS = {
    "broken YAML": (lambda a, inst: (inst / "hq.yml").write_text("repos: ["), "hq.yml"),
    "invalid UTF-8": (lambda a, inst: (inst / "hq.yml").write_bytes(b"name: \xff\xfe"), "hq.yml"),
    "not a map": (lambda a, inst: (inst / "hq.yml").write_text("- a\n"), "must be a map"),
    "a rule of another type": (lambda a, inst: edit(inst / "hq.yml", jev="yes"), "jev must be true or false"),
    "a duplicate, then locked": (lambda a, inst: (edit(inst / "hq.yml", vault=["HQ_KEY"]), (inst / "hq.yml").chmod(0)),
                                 "hq.yml: Permission denied"),
    "a readable duplicate": (lambda a, inst: edit(inst / "hq.yml", vault=["HQ_KEY"]), "ambiguous"),
    "a locked org.yml": (lambda a, inst: (a / "org.yml").chmod(0), "org.yml: cannot read"),
    "a locked roster.yml": (lambda a, inst: unread_policy(a, inst, "roster.yml"), "roster.yml: cannot read"),
    "a locked jflow config": (lambda a, inst: unread_policy(a, inst, ".jflow/config.json"),
                              "config.json: cannot read"),
    "a git repo git cannot read": (lambda a, inst: (a / ".git" / "config").chmod(0), "git cannot read the repo"),
}
# Valid config that names another owner. It is wrong only against what hq saw before it asked.
MOVES = {
    "the grant moved to the factory": lambda a, inst: (edit(a / "org.yml", vault=[]), edit(inst / "hq.yml", vault=["HQ_KEY"])),
    "another HQ remote": lambda a, inst: git(a, "remote", "set-url", "origin", "https://github.com/org/other.git"),
    "another factory remote": lambda a, inst: (edit(a / "org.yml", factories=["org/inst", "org/other"]), git(
        inst, "remote", "set-url", "origin", "https://github.com/org/other.git")),
    "a rewritten HQ history": lambda a, inst: (git(a, "checkout", "-q", "--orphan", "new"), git(a, "commit", "-qm", "new")),
}


@pytest.mark.parametrize("name", [*BREAKS, *MOVES])
def test_vault_set_stores_only_while_the_ownership_it_checked_holds(org_a, name):  # row 3
    ws, a, inst = org_a
    before = (ws / "store.json").read_bytes()
    vault_calls(ws)
    change, word = BREAKS.get(name) or (MOVES[name], "changed while hq read its value")
    stops(paused_set(inst, lambda: change(a, inst)), word)
    if name in BREAKS:  # still broken: a new command stops before it asks, though its stdin never ends
        proc = subprocess.Popen([sys.executable, str(HQ), "vault", "set", "HQ_KEY"], cwd=inst, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        proc.wait(timeout=20)
        stops(subprocess.CompletedProcess(proc.args, proc.returncode, proc.stdout.read(), proc.stderr.read()), word)
        proc.stdin.close()
    assert vault_calls(ws) == [] and (ws / "store.json").read_bytes() == before


def test_vault_set_refuses_a_registered_hqs_unconfirmed_remote(box):  # row 2
    a = org_at(box, "hq-a", ["synthetic/app"])
    app = studio(box, "app", "synthetic/app")
    register(box, a)
    set_key(app, "HQ_KEY", A_KEY)
    before = (box / "store.json").read_bytes()
    vault_calls(box)
    r = paused_set(app, lambda: git(a, "remote", "add", "origin", "https://github.com/synthetic/changed.git"))
    stops(r, "GitHub remote is not the registered one", "hq org update")
    assert vault_calls(box) == [] and (box / "store.json").read_bytes() == before


@pytest.mark.parametrize("alias", ["symlink", "worktree"])
def test_a_lone_alias_of_an_hq_stops_the_factories_it_may_own(org_a, alias):  # row 4
    ws, a, inst = org_a
    b = org_at(ws, "hq-b", ["org-b/studio"], jev=False)
    other = studio(ws, "studio", "org-b/studio", repos=["org-b/demo"], jev=True)
    lone = studio(ws, "lone", "org/lone", repos=["org/demo"])
    target_repo(ws / "work" / "b-demo", "org-b/demo")
    register(ws, b)
    [entry] = config()["hqs"]
    if alias == "symlink":
        moved = ws / "moved"
        b.rename(moved)
        b.symlink_to(moved)
        name, main = b, moved
    else:
        name, main = ws / "linked", b
        git(b, "worktree", "add", "-q", str(name))
    aka = {**entry, "path": str(name)}
    write({**config(), "hqs": [aka]})
    for r in (hq_cmd("context", "org-b/demo#1", cwd=other), hq_cmd("check", "all", cwd=other)):
        stops(r, str(name), "symlink" if alias == "symlink" else "linked worktree")
        assert "hq: (none)" not in r.stdout
    write({**config(), "hqs": [{**aka, "id": "aka"}, {**entry, "path": str(main)}]})
    assert "hq: (none)\n" in hq_cmd("context", "org/demo#1", cwd=lone).stdout
    assert f"hq: {a}\n" in hq_cmd("context", "org/demo#1", cwd=inst).stdout
    stops(hq_cmd("check", "all", cwd=other), "jev: true, but HQ")


def loop(path):
    """A path that is a symlink to itself, in place of what was there."""
    if path.is_dir():
        path.rename(path.with_name(f"{path.name}-was"))
    elif path.exists():
        path.unlink()
    path.symlink_to(path)


# Each broken path of the other HQ or beside the served factory: how it breaks, and whether hq web may refuse to start.
# "both": it must refuse on every Python. "raises": it must refuse where pathlib raises. "aaa": it serves everywhere,
# and the other HQ's runs stay hidden. "exposed": it serves everywhere, as it did before, and #365 hides those runs.
FAULTS = {
    "org.yml": ("both", lambda w: w.org_b / "org.yml"),
    "the HQ checkout": ("raises", lambda w: w.org_b),
    "a loop at the HQ": ("raises", lambda w: loop(w.org_b)),
    "a loop at its doc": ("raises", lambda w: loop(w.org_b / "GUIDE.md")),
    "a loop at its factory": ("raises", lambda w: loop(w.studio)),
    "a sibling": ("aaa", lambda w: w.ws / "work" / "aaa"),
    "no factory checkout": ("exposed", lambda w: w.studio.rename(w.ws / "away")),
    "no HQ checkout": ("exposed", lambda w: w.org_b.rename(w.ws / "away")),
}


@pytest.fixture
def faulty(hosted):
    """hosted, with an unrelated sibling before org/demo, Studio mapped by path, a doc in its HQ, and its two runs in
    acme/shared: #12 waits and #13 is live."""
    w = hosted
    aaa = target_repo(w.ws / "work" / "aaa", "zz/unrelated")
    (w.org_b / "GUIDE.md").write_text("# Guide\n")
    edit(w.org_b / "org.yml", docs=["GUIDE.md"])
    write({**config(), "paths": {**config()["paths"], "org-b/studio": str(w.studio)}})
    stub = ["--conductor", str(w.ws / "stub.py")]
    assert hq_cmd("conduct", "acme/shared#12", *stub, cwd=w.studio).returncode == 2
    w.signals.write_text("")
    live = subprocess.Popen([sys.executable, str(HQ), "conduct", "acme/shared#13", *stub], cwd=w.studio,
                            start_new_session=True, env={**os.environ, "STUB_SLOW": "1"}, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    wait_until(lambda: "PID" in w.signals.read_text())
    git(w.root, "init", "-q", "-b", "main")
    git(w.root, "remote", "add", "origin", "https://github.com/org/inst.git")
    yield w
    aaa.chmod(0o755)
    live.terminate()
    live.wait(10)


def serves_a(w):
    """The served factory starts its own issue by a bare name and reaches its first stop."""
    code, got = w.call("POST", "/api/threads", {"target": "org/demo#42"})
    assert code == 202, got
    w.events("org/demo#42", finished(1))


def hides_b(w):
    """The other HQ's two runs show nothing and nothing here can reach them."""
    before = effects(w)
    shown = {t["id"] for t in w.call("GET", "/api/state")[1]["threads"]}
    for n, action, body in ((12, "answer", {"answer": "yes"}), (13, "cancel", {})):
        thread = w.call("GET", f"/api/threads/acme/shared/{n}?factory=inst")[1]
        assert thread["status"] == "new" and f"acme/shared#{n}" not in shown
        assert not any(thread.get(k) for k in ("question", "started_at", "updated_at")), thread
        assert w.call("POST", f"/api/threads/acme/shared/{n}/{action}", {**body, "factory": "inst"})[0] == 409
    assert effects(w) == before


@pytest.mark.parametrize("fault", FAULTS)
def test_a_broken_path_of_another_hq_never_opens_its_runs(faulty, fault):  # row 5
    w, (kind, broken) = faulty, FAULTS[fault]
    path = broken(w)
    with locked(path) if path and path.exists() and kind != "exposed" else contextlib.nullcontext():
        r = hq_cmd("context", "org/demo#1", cwd=w.root)
        assert r.returncode == 0 and f"hq: {w.ws / 'work' / 'hq-a'}\n" in r.stdout, r.stderr
        # Where this Python's pathlib raises: a denied folder before 3.14, a loop before 3.13.
        raises = sys.version_info < ((3, 13) if "loop" in fault else (3, 14))
        if kind == "both" or (kind == "raises" and raises):
            stops(start_web(w.root), "hq web cannot tell which repos HQ")
            return
        w.start()
        serves_a(w)
        if kind == "aaa":
            hides_b(w)
        w.stop()


def test_a_factory_that_may_be_a_denied_sibling_is_not_taken_for_missing(faulty):  # row 5
    w = faulty
    write({**config(), "paths": {"org/inst": str(w.root)}})
    w.start()
    hides_b(w)
    w.stop()
    with locked(w.studio):
        if sys.version_info < (3, 14):
            stops(start_web(w.root), "hq web cannot tell which repos HQ")
        else:
            w.start()
            serves_a(w)
            w.stop()


@pytest.mark.parametrize("how", ["malformed", "locked"])
def test_one_broken_factory_leaves_the_others_working(web, tmp_path, monkeypatch, how):  # row 3
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("GITHUB_REPOSITORY")
    two = studio(tmp_path, "inst2", "org/inst2", "inst2", repos=["org/two"], jev=True, hosted_agents=True)
    target_repo(tmp_path / "work" / "two", "org/two")
    a = org_at(tmp_path, "hq-a", ["org/inst", "org/inst2"], "org/hq", jev=True, hosted_agents=True, zero_human_merge=True)
    host(tmp_path, hq=str(a), paths={"org/inst": str(web.root)})
    file, good = two / "hq.yml", (two / "hq.yml").read_text()

    def fault():
        file.write_text("repos: [") if how == "malformed" else file.chmod(0)

    def only_inst(number):
        code, got = web.call("GET", "/api/factories/inst2/overview")
        assert code == 404 and "inst2" in got["error"], got
        code, got = web.call("POST", "/api/threads", {"target": "org/two#1", "factory": "inst2"})
        assert code == 400 and "inst2" in got["error"], got
        assert web.call("GET", "/api/factories/inst/overview")[0] == 200
        code, got = web.call("POST", "/api/threads", {"target": f"org/demo#{number}", "factory": "inst"})
        assert code == 202, got
        web.events(f"org/demo#{number}", finished(1))
        assert any("inst2" in x["entry"] and "hq.yml" in x["warning"]
                   for x in web.call("GET", "/api/settings")[1]["skipped"])

    fault()
    web.start()  # broken before the start: skipped
    only_inst(1)
    web.stop()
    file.chmod(0o644)
    file.write_text(good)
    web.start()
    code, got = web.call("POST", "/api/threads", {"target": "org/two#7", "factory": "inst2"})
    assert code == 202, got
    web.events("org/two#7", finished(1))
    fault()  # broken while served: blocked, then back with its run once fixed
    only_inst(2)
    assert not any(t["id"] == "org/two#7" for t in web.call("GET", "/api/state")[1]["threads"])
    file.chmod(0o644)
    file.write_text(good)
    assert web.call("GET", "/api/factories/inst2/overview")[0] == 200
    assert web.state("org/two#7")["status"] == "waiting"
    web.stop()

    (web.root / "hq.yml").chmod(0)
    stops(start_web(web.root), "hq.yml: Permission denied")


# ---------------------------------------------------------------- what main already refused must stay refused

BRAIN_STUB = "import os, sys\nopen(os.environ['BRAIN_LOG'], 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"


@pytest.mark.parametrize("readable", [True, False])
def test_an_unreadable_hq_yml_stops_every_command_that_reads_it(org_a, monkeypatch, readable):  # row 6
    """Each command works on a readable hq.yml, then does nothing at all once it is locked. gate and decisions would
    fall back to approvals the file's owners exclude, and vault would miss a duplicate name or a broken HQ rule."""
    ws, a, inst = org_a
    (ws / "brain.py").write_text(BRAIN_STUB)
    (ws / "body.md").write_text("/approve\n")
    monkeypatch.setenv("BRAIN_LOG", str(ws / "brain.log"))
    comments = [[{"id": 5, "body": "/approve", "user": {"login": "bob"}, "created_at": "2026-12-01T00:00:00Z",
                  "issue_url": "https://api.github.com/repos/bob/demo/issues/1"}]]
    (ws / "bin" / "gh").write_text(
        f"#!{sys.executable}\nimport json, sys\na = sys.argv[1:]\n"
        "if len(a) > 1 and a[1].startswith('repos/') and a[1].count('/') == 2:\n"
        "    print(json.dumps({'visibility': 'public', 'private': False, 'default_branch': 'main', 'owner': {'login': 'bob'}}))\n"
        f"else:\n    print({json.dumps(json.dumps(comments))})\n")
    file = inst / "hq.yml"
    edit(file, owners=["alice"])
    edit(a / "org.yml", owners=["alice"])
    (inst / "brain" / "raw").mkdir(parents=True)
    script = ["--brain-script", str(ws / "brain.py")]
    commands = {
        "vault set": ["vault", "set", "HQ_KEY"],
        "vault run": ["vault", "run", "HQ_KEY", "--", sys.executable, "tool.py"],
        "gate": ["gate", "--event", "comment", "--actor", "bob", "--owner", "bob", "--labels", "needs-human",
                 "--body-file", str(ws / "body.md")],
        "decisions": ["decisions", "sync", "bob/demo"],
        "brain init": ["brain", *script, "init", "other"],
        "dream": ["brain", *script, "dream", "--mock"],
        "dream all": ["brain", *script, "dream", "--all-factories", "--mock", "--dry-run"],
    }

    def run(name):
        return hq_cmd(*commands[name], cwd=inst, stdin=A_KEY if name == "vault set" else None)

    def files():
        return sorted(str(p) for p in inst.rglob("*") if ".git" not in p.parts)

    if readable:
        assert seen(ws, inst, "HQ_KEY") == {"HQ_KEY": sha(A_KEY)}
        gate = run("gate")
        assert gate.returncode == 0 and json.loads(gate.stdout)["action"] == "refuse", gate.stdout + gate.stderr
        r = run("decisions")
        assert r.returncode == 0 and "added 0 decisions" in r.stdout, r.stdout + r.stderr
        edit(file, owners=["bob"])  # the approval the locked file must not let through
        assert "would add bob/demo#1 /approve" in hq_cmd(*commands["decisions"], "--dry-run", cwd=inst).stdout
        edit(file, owners=["alice"])
        made = run("brain init")
        assert made.returncode == 0, made.stderr
        edit(file, brain="brain")
        for name in ("dream", "dream all"):
            r = run(name)
            assert r.returncode == 0, r.stderr
        assert len((ws / "brain.log").read_text().splitlines()) == 2
        edit(file, jev=True)
        edit(a / "org.yml", jev=False)
        for name in ("vault set", "vault run"):
            stops(run(name), "jev: true, but HQ")
        return
    edit(file, vault=["HQ_KEY"], brain="brain")
    before, stored = files(), (ws / "store.json").read_bytes()
    vault_calls(ws)
    stops(run("vault run"), "ambiguous")
    with locked(file):
        for name in commands:
            r = run(name)
            stops(r, "hq.yml: Permission denied")
            assert "approve" not in r.stdout and "skipping" not in r.stderr, name
    assert files() == before and (ws / "store.json").read_bytes() == stored
    assert vault_calls(ws) == [] and not (ws / "tool.jsonl").exists() and not (ws / "brain.log").exists()


@pytest.mark.parametrize("standalone", [False, True])
def test_a_host_without_a_registry_works_as_before(box, standalone):  # row 7
    """A run keeps the names it was given at launch even when they leave the config while it runs."""
    inst = studio(box, "inst", "org/inst", "inst", repos=["org/demo"], vault=["F_KEY"], jev=True, hosted_agents=True)
    demo = target_repo(box / "work" / "demo", "org/demo")
    (demo / "tool.py").write_text((inst / "tool.py").read_text())
    git(demo, "add", ".")
    git(demo, "commit", "-qm", "tool")
    host(box, **({} if standalone else {"hq": str(org_at(box, "hq-a", ["org/inst"], "org/hq", jev=True, hosted_agents=True))}))
    before = hq.factories_file().read_bytes()
    ctx = hq_cmd("context", "org/demo#1", cwd=inst)
    assert ctx.returncode == 0 and ("hq: (none)" in ctx.stdout) is standalone, ctx.stderr
    set_key(inst, "F_KEY", A_KEY)
    assert seen(box, inst, "F_KEY") == {"F_KEY": sha(A_KEY)}
    (box / "waits.py").write_text(
        "import os, subprocess, sys, time\n"
        "if '--help' in sys.argv:\n"
        "    sys.exit(print('usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]'))\n"
        f"open({str(box / 'up')!r}, 'w').close()\n"
        f"while not os.path.exists({str(box / 'go')!r}):\n    time.sleep(0.05)\n"
        f"sys.exit(subprocess.run([sys.executable, {str(HQ)!r}, 'vault', 'run', 'F_KEY', '--', sys.executable, 'tool.py'],\n"
        "                        cwd=sys.argv[sys.argv.index('--repo') + 1]).returncode)\n")
    proc = subprocess.Popen([sys.executable, str(HQ), "conduct", "org/demo#1", "--conductor", str(box / "waits.py")],
                            cwd=inst, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    wait_until(lambda: (box / "up").exists() or proc.poll() is not None)
    edit(inst / "hq.yml", vault=None)
    (box / "go").touch()
    out, err = proc.communicate(timeout=30)
    assert proc.returncode == 0, out + err
    assert json.loads((box / "tool.jsonl").read_text())["seen"] == {"F_KEY": sha(A_KEY)}
    assert hq.factories_file().read_bytes() == before
