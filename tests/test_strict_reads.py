"""Config hq cannot read stops what depends on it (#368): the host registry, a lone alias of an HQ, a git repo, every
settings file, and `hq vault set` before and after its value is read. test_web_stop.py has hq web's part, and
test_strict_launch.py what starts a run or a dream. Every case holds on Python 3.9 and 3.14, whose pathlib differ: 3.9
raises on a denied folder, 3.14 calls it missing."""
import contextlib
import fcntl
import io
import json
import os
import shutil
import subprocess
import sys
import termios

import hq
import pytest
import test_conduct
import test_hosts
import yaml
from test_conduct import HQ, target_repo
from test_hosts import A_KEY, config, org_at, register, seen, set_key, studio, vault_calls, write
from test_org import git, host
from test_vault import confirm_local, hq_cmd, sha
from test_web import wait_until

ws, box = test_conduct.ws, test_hosts.box
pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
NEW = "hqv-replacement-marker"  # synthetic


@contextlib.contextmanager
def locked(path, only=0):
    """`path` with every permission removed but `only`, given back at the end so pytest can clean up."""
    mode = path.stat().st_mode
    path.chmod(only)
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

    # Something else in its place is not "no registry" either. A pipe with no writer must not be opened at all.
    file, folder = hq.factories_file(), hq.factories_file().parent
    file.unlink()
    for path, make, word in ((file, lambda: file.symlink_to(ws / "gone.yml"), "symlink to a missing file"),
                             (file, lambda: os.mkfifo(file), "not a regular file"),
                             (file, file.mkdir, "not a regular file"),
                             (folder, lambda: folder.write_text("x"), "is not a folder"),
                             (folder, lambda: folder.symlink_to(ws / "gone"), "symlink to a missing file")):
        if path is folder:
            folder.rmdir()
        make()
        r = subprocess.run([sys.executable, str(HQ), "context", "org/demo#1"], cwd=inst, capture_output=True, text=True,
                           timeout=30)
        stops(r, "factories.yml: cannot read", word)
        path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()
        folder.mkdir(exist_ok=True)


def test_an_empty_registry_list_counts_as_registered(box):  # row 1
    hq.factories_file().parent.mkdir(parents=True, exist_ok=True)
    for text, want in (("hqs: []", True), ("retired_scopes: []", True), ("chat_permissions: ask", False)):
        hq.factories_file().write_text(text + "\n")
        assert hq.hosts.registered(hq.org.read_host(hq)) is want
    for text in ("hqs: null", "retired_scopes: null", "hqs:", "hqs: {}", "retired_scopes: x"):
        hq.factories_file().write_text(text + "\n")
        with pytest.raises(hq.HqError, match="must be a list"):
            hq.org.read_host(hq)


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


def policy(name, change):
    """A break of the factory file that may turn off the vendor rule its HQ sets: its text, or what to do with it."""
    def fault(a, inst):
        edit(a / "org.yml", different_vendors=True)
        file = inst / name
        file.parent.mkdir(exist_ok=True)
        file.write_text(change if isinstance(change, str) else json.dumps({"different_vendors": False}))
        if not isinstance(change, str):
            change(file)
    return fault


def replaced(make):
    return lambda file: (file.unlink(), make(file))


def lock_head(repo, rev="HEAD"):
    """A commit object, HEAD's own by default, which `git rev-parse --git-dir` never opens."""
    sha = git(repo, "rev-parse", rev).strip()
    (repo / ".git" / "objects" / sha[:2] / sha[2:]).chmod(0)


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
    "a locked roster.yml": (policy("roster.yml", lambda f: f.chmod(0)), "roster.yml: cannot read"),
    "a locked jflow config": (policy(".jflow/config.json", lambda f: f.chmod(0)), "config.json: cannot read"),
    "a git repo git cannot read": (lambda a, inst: (a / ".git" / "config").chmod(0), "git cannot read the repo"),
    # Present, though `Path.is_file` calls each of them absent.
    "a dangling roster.yml": (policy("roster.yml", replaced(lambda f: f.symlink_to("gone"))), "roster.yml: it is a symlink"),
    "a folder at roster.yml": (policy("roster.yml", replaced(lambda f: f.mkdir())), "roster.yml: it is not a regular file"),
    "a locked .jflow": (policy(".jflow/config.json", lambda f: f.parent.chmod(0)), "config.json: Permission denied"),
    "a file at .jflow": (lambda a, inst: (edit(a / "org.yml", different_vendors=True), (inst / ".jflow").write_text("")),
                         "config.json: a folder above it is not a folder"),
    # Read, but not a setting.
    "a date YAML cannot build": (lambda a, inst: (inst / "hq.yml").write_text("name: 2026-02-31\n"), "hq.yml: cannot read"),
    "that date in roster.yml": (policy("roster.yml", "note: 2026-02-31\n"), "roster.yml: cannot read"),
    "that date in the jflow config": (policy(".jflow/config.json", "note: 2026-02-31\n"), "config.json: cannot read"),
    "a null roster.yml": (policy("roster.yml", "null\n"), "roster.yml: must be a map"),
    "a null jflow config": (policy(".jflow/config.json", "null\n"), "config.json: must be a map"),
    "a quoted vendor rule": (policy("roster.yml", 'different_vendors: "false"\n'), "must be true or false"),
    "a number as vendor rule": (policy(".jflow/config.json", '{"different_vendors": 0}'), "must be true or false"),
    "a YAML jflow config": (policy(".jflow/config.json", "different_vendors: true\n"), "config.json: cannot read"),
    "a locked HQ commit": (lambda a, inst: lock_head(a), "git cannot read the repo"),
    "a locked factory commit": (lambda a, inst: lock_head(inst), "git cannot read the repo"),
    "a locked first commit": (lambda a, inst: (git(inst, "commit", "-q", "--allow-empty", "-m", "two"),
                                               lock_head(inst, "HEAD~1")), "git cannot read the first commit"),
    "a missing org.yml": (lambda a, inst: (a / "org.yml").unlink(), "org.yml"),
    "a repeated key": (lambda a, inst: (inst / "hq.yml").write_text("jev: false\njev: true\n"), "repeats a key"),
}
# Valid config that names another owner. It is wrong only against what hq saw before it asked.
MOVES = {
    "the grant moved to the factory": lambda a, inst: (edit(a / "org.yml", vault=[]), edit(inst / "hq.yml", vault=["HQ_KEY"])),
    "another HQ remote": lambda a, inst: git(a, "remote", "set-url", "origin", "https://github.com/org/other.git"),
    "another factory remote": lambda a, inst: (edit(a / "org.yml", factories=["org/inst", "org/other"]), git(
        inst, "remote", "set-url", "origin", "https://github.com/org/other.git")),
    "a rewritten HQ history": lambda a, inst: (git(a, "checkout", "-q", "--orphan", "new"), git(a, "commit", "-qm", "new")),
    "a rewritten factory history": lambda a, inst: (git(inst, "checkout", "-q", "--orphan", "new"),
                                                    git(inst, "commit", "-qm", "new")),
    "a second factory remote": lambda a, inst: git(inst, "remote", "add", "fork", "https://github.com/org/fork.git"),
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
    if name == "a locked .jflow":
        (inst / ".jflow").chmod(0o755)
    assert vault_calls(ws) == [] and (ws / "store.json").read_bytes() == before


@pytest.mark.parametrize("text", [None, "", "# different_vendors: false\n"])
def test_an_absent_or_blank_policy_file_keeps_its_default(org_a, text):  # row 3
    """And a host whose HQ sets no vendor rule never opens the file."""
    _ws, a, inst = org_a
    for name in ("roster.yml", ".jflow/config.json"):
        (inst / name).parent.mkdir(exist_ok=True)
        if text is not None:
            (inst / name).write_text(text)
    edit(a / "org.yml", different_vendors=True)
    set_key(inst, "HQ_KEY", A_KEY)
    if text and text.startswith("#"):  # JSON has no comments, and no roster.yml takes its place now
        (inst / "roster.yml").unlink()
        stops(hq_cmd("vault", "set", "HQ_KEY", cwd=inst, stdin=A_KEY + "\n"), ".jflow/config.json", "cannot read")
    edit(a / "org.yml", different_vendors=False)
    (inst / "roster.yml").write_text("different_vendors: [")
    set_key(inst, "HQ_KEY", A_KEY)


def test_vault_set_rechecks_the_vendor_file_only_while_it_counts(org_a):  # rows 3 and 8
    """The HQ's rules at the end of the wait decide. The rule may be dropped, or a roster.yml may take over from the
    jflow config, but the one file the rule still needs may not go."""
    ws, a, inst = org_a
    config, roster = inst / ".jflow" / "config.json", inst / "roster.yml"
    vault_calls(ws)

    def fresh(name):
        edit(a / "org.yml", different_vendors=True)
        config.parent.mkdir(exist_ok=True)
        for file in (config, roster):
            file.unlink(missing_ok=True)
        file = inst / name
        file.write_text(json.dumps({"different_vendors": True}))
        return file

    relax = {"rule off": lambda f: edit(a / "org.yml", different_vendors=False),
             "rule off, file gone": lambda f: (f.unlink(), edit(a / "org.yml", different_vendors=False)),
             "rule off, file locked": lambda f: (f.chmod(0), edit(a / "org.yml", different_vendors=False)),
             "roster takes over": lambda f: (f.unlink(), roster.write_text("different_vendors: true\n"))}
    for name, change in relax.items():
        file = fresh(".jflow/config.json")
        r = paused_set(inst, lambda file=file, change=change: change(file))
        assert r.returncode == 0 and [c[0] for c in vault_calls(ws)] == ["store"], (name, r.stderr)
    set_key(inst, "HQ_KEY", A_KEY)
    before = (ws / "store.json").read_bytes()
    vault_calls(ws)
    for name in ("roster.yml", ".jflow/config.json"):
        stops(paused_set(inst, fresh(name).unlink), f"{name} is gone")
    fresh("roster.yml")
    config.write_text(json.dumps({"different_vendors": True}))
    stops(paused_set(inst, roster.unlink), "roster.yml is gone")  # though the jflow config now applies
    assert vault_calls(ws) == [] and (ws / "store.json").read_bytes() == before
    fresh("roster.yml")
    with locked(config.parent):  # shadowed, so never opened
        set_key(inst, "HQ_KEY", A_KEY)


def test_vault_set_refuses_when_its_hq_yml_is_gone(org_a):  # row 3
    """A linked worktree reads the main checkout's hq.yml too, so losing that one drops its rules."""
    ws, _a, inst = org_a
    git(inst, "worktree", "add", "-q", str(ws / "linked"))
    before = (ws / "store.json").read_bytes()
    vault_calls(ws)
    stops(paused_set(ws / "linked", (inst / "hq.yml").unlink), "hq.yml is gone")
    assert vault_calls(ws) == [] and (ws / "store.json").read_bytes() == before


def test_a_factory_git_cannot_read_is_not_standalone(org_a):  # row 1
    """Its HQ knows it by its origin alone here, so a failed read of that must stop hq."""
    _ws, a, inst = org_a
    for repo in (inst, a):  # nor is the HQ's own repo one without a remote
        with locked(repo / ".git" / "config"):
            stops(hq_cmd("context", "org/demo#1", cwd=inst), f"git cannot read the repo at {repo}")
    assert f"hq: {a}\n" in hq_cmd("context", "org/demo#1", cwd=inst).stdout


def test_a_remote_hq_does_not_know_keeps_its_scope(box):  # row 7
    """Only a registered HQ needs a confirmed remote: a standalone factory on another host works as before."""
    inst = studio(box, "inst", "org/inst", vault=["F_KEY"])
    git(inst, "remote", "set-url", "origin", "https://git.example.com/org/inst.git")
    confirm_local(inst)
    set_key(inst, "F_KEY", A_KEY)
    assert seen(box, inst, "F_KEY") == {"F_KEY": sha(A_KEY)}


def test_a_broken_hq_yml_never_hands_over_to_the_factory_above(org_a):  # row 3
    ws, _a, inst = org_a
    inner = inst / "inner"
    inner.mkdir()
    (inner / "hq.yml").symlink_to(ws / "gone.yml")
    stops(hq_cmd("context", "org/demo#1", cwd=inner), "hq.yml", "symlink to a missing file")


@pytest.mark.parametrize("data", [{"org/demo": 5}, {"org/demo": " "}, {"org/demo": "../demo", "Org/Demo": "../other"}])
def test_a_map_of_checkouts_names_each_repo_once_with_a_path(org_a, data):  # row 3
    _, _, inst = org_a
    (inst / ".hq").mkdir(exist_ok=True)
    (inst / ".hq" / "repos.yml").write_text(yaml.safe_dump(data))
    stops(hq_cmd("context", "org/demo#1", cwd=inst), "repos.yml: must map each owner/repo once to a local path")


def test_hq_instance_passes_over_a_sibling_it_cannot_read(org_a):  # finding F3
    ws, _a, inst = org_a
    denied = ws / "work" / "aaa"
    denied.mkdir()
    with locked(denied):
        r = hq_cmd("instance", "--repo", str(ws / "work" / "demo"), cwd=ws)
    assert (r.returncode, r.stdout) == (0, f"{inst}\n"), r.stderr


@pytest.mark.parametrize("name", ["roster.yml", ".jflow/config.json"])
def test_readiness_reports_a_policy_file_it_cannot_read(org_a, name):  # finding E
    _ws, a, inst = org_a
    for change in ("{broken", "[]", lambda f: f.chmod(0), replaced(lambda f: f.mkdir())):
        policy(name, change)(a, inst)
        r = hq_cmd("check", "readiness", "--json", cwd=inst)
        [check] = [c for c in json.loads(r.stdout)["checks"] if c["id"] == "hq_policy"]
        assert r.returncode == 1 and check["status"] == "fail" and name in check["message"], check
        (inst / name).rmdir() if (inst / name).is_dir() else (inst / name).unlink()


@pytest.mark.parametrize("url", ["https://github.com/synthetic/changed.git", "https://github.com/synthetic/changed.git/",
                                 "file:///srv/changed.git", f"https://user:{NEW}@git.example.com/changed.git"])
def test_vault_set_refuses_a_registered_hqs_unconfirmed_remote(box, url):  # row 2
    a = org_at(box, "hq-a", ["synthetic/app"])
    app = studio(box, "app", "synthetic/app")
    register(box, a)
    set_key(app, "HQ_KEY", A_KEY)
    before = (box / "store.json").read_bytes()
    vault_calls(box)
    word = "GitHub remote is not the registered one" if "github.com" in url else "nobody confirmed"
    stops(paused_set(app, lambda: git(a, "remote", "add", "origin", url)), word, "hq org update")
    stops(hq_cmd("vault", "set", "HQ_KEY", cwd=app, stdin=NEW), word, "hq org update")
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


def self_link(path):
    path.symlink_to(path)


OTHER_HQ = {
    "its checkout is a loop": lambda b, other: (b.rename(b.parent.parent / "gone"), self_link(b)),
    "its org.yml is locked": lambda b, other: (b / "org.yml").chmod(0),
    "its doc is a loop": lambda b, other: ((b / "BRAND.md").unlink(), self_link(b / "BRAND.md")),
    "its factory is a loop": lambda b, other: (other.rename(b.parent.parent / "gone"), self_link(other)),
}


@pytest.mark.parametrize("name", OTHER_HQ)
def test_another_hqs_fault_stops_only_a_factory_it_may_own(org_a, name):  # row 1
    """A factory that a readable HQ lists goes on, past a locked folder beside it too."""
    ws, a, inst = org_a
    b, other = org_at(ws, "hq-b", ["org-b/studio"]), studio(ws, "studio", "org-b/studio")
    lone = studio(ws, "lone", "org/lone", repos=["org/demo"])
    register(ws, b)
    write({**config(), "paths": {"org-b/studio": str(other)}})
    (ws / "work" / "aaa").mkdir()
    OTHER_HQ[name](b, other)
    with locked(ws / "work" / "aaa"):
        r = hq_cmd("context", "org/demo#1", cwd=inst)
        assert r.returncode == 0 and f"hq: {a}\n" in r.stdout, r.stderr
        r = hq_cmd("instance", "--repo", str(ws / "work" / "demo"), cwd=ws, env={"HQ_ROOT": str(inst)})
        assert r.returncode in (0, 1) and "Traceback" not in r.stderr, r.stderr
        r = hq_cmd("context", "org/demo#1", cwd=lone)
    if name == "its factory is a loop":  # its HQ can be read, and does not list this one
        assert r.returncode == 0 and "hq: (none)\n" in r.stdout, r.stderr
    else:
        stops(r, "cannot be read" if "locked" in name else "HQ")
        assert "hq: (none)" not in r.stdout


# ---------------------------------------------------------------- the shared readers

MARK = "hqv-file-content-marker"  # in every broken file; no message may repeat it
REPLACED = {"locked": lambda f: (f.write_text(f"name: {MARK}\n"), f.chmod(0)), "dangling": lambda f: f.symlink_to("gone"),
            "a folder": lambda f: f.mkdir(), "a pipe": lambda f: os.mkfifo(f)}
BROKEN_YAML = {"malformed": f"{MARK}: [", "not UTF-8": b"name: \xff\xfe", "an impossible date": f"{MARK}: 2026-02-31",
               "a repeated key": f"{MARK}: 1\n{MARK}: 2", "a repeated nested key": f"x:\n  {MARK}: 1\n  {MARK}: 2",
               "a repeated key in a list": f"x: [{{{MARK}: 1, {MARK}: 2}}]", "a list": f"- {MARK}", "null": "null",
               "text": MARK, "a duplicate anchor": f"a: &{MARK} 1\nb: &{MARK} 2\nc: *x{MARK}"}
BROKEN_JSON = {"malformed": f"{{{MARK}", "not UTF-8": b'{"a": "\xff"}', "YAML": f"{MARK}: 1", "a list": f'["{MARK}"]',
               "null": "null", "a repeated key": f'{{"{MARK}": 1, "{MARK}": 2}}',
               "a repeated nested key": f'{{"x": [{{"{MARK}": 1, "{MARK}": 2}}]}}',
               **{word: f'{{"{MARK}": {word}}}' for word in ("NaN", "Infinity", "-Infinity")}}
READERS = {
    "factories.yml": (BROKEN_YAML, lambda f: hq.org.read_host(hq)),
    "hq.yml": (BROKEN_YAML, lambda f: hq.load_instance(f.parent)),
    "org.yml": (BROKEN_YAML, lambda f: hq.org.load_org(hq, f.parent)),
    "roster.yml": (BROKEN_YAML, lambda f: hq.load_valid_roster(f.parent)),
    "roster.yml, its vendor rule": (BROKEN_YAML, lambda f: hq.org.vendors_off(hq, f.parent)),
    ".hq/repos.yml": (BROKEN_YAML, lambda f: hq.find_checkout(f.parent.parent, "org/demo")),
    ".jflow/config.json": (BROKEN_JSON, lambda f: hq.org.vendors_off(hq, f.parent.parent)),
    ".jflow/config.json, its seats": (BROKEN_JSON, lambda f: hq.check_seats(f.parent.parent)),
    ".jflow/config.json, a launch": (BROKEN_JSON, lambda f: hq.policy.check_worktree_config(hq, f.parent.parent)),
}


@pytest.mark.parametrize("reader", READERS)
def test_every_settings_reader_stops_on_every_broken_file(tmp_path, monkeypatch, reader):  # row 3
    """One reader per format, so the full matrix runs here once; the commands each get one case of their own."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    broken, read = READERS[reader]
    name = reader.split(",")[0]
    file = hq.factories_file() if name == "factories.yml" else tmp_path / "x" / name
    file.parent.mkdir(parents=True, exist_ok=True)
    for fault, change in {**broken, **REPLACED}.items():
        if callable(change):
            change(file)
        else:
            file.write_bytes(change if isinstance(change, bytes) else change.encode())
        try:
            with pytest.raises((hq.HqError, PermissionError, hq.policy.PolicyDenied)) as caught:
                read(file)
            told = hq.denied(caught.value) if isinstance(caught.value, OSError) else str(caught.value)
            assert file.name in told and MARK not in told and "\n  " not in told, (fault, told)
        finally:
            file.rmdir() if file.is_dir() else file.unlink()
    if name in ("hq.yml", "factories.yml", "roster.yml", ".jflow/config.json"):
        for text in ("", "\n", "# a comment\n"):
            file.write_text(text)
            if name == "hq.yml" or (name == ".jflow/config.json" and text.startswith("#")):
                with pytest.raises((hq.HqError, PermissionError, hq.policy.PolicyDenied)):  # required; JSON has no comments
                    read(file)
            else:
                read(file) if reader not in ("roster.yml",) else None


def test_a_merge_may_override_a_key_and_a_map_may_not_repeat_one(tmp_path):  # row 3
    """The check looks at each map as written. What `<<` brings in is not a repeat, and one anchor may merge twice."""
    file = tmp_path / "hq.yml"
    for text, want in (("<<: {jev: false}\njev: true\n", {"jev": True}),
                       ("jev: true\n<<: {jev: false}\n", {"jev": True}),
                       ("dream: &d {x: 1}\nwake: {<<: *d, y: 1}\npeople: {<<: *d, x: 2}\n",
                        {"dream": {"x": 1}, "wake": {"x": 1, "y": 1}, "people": {"x": 2}})):
        file.write_text(text)
        assert hq.load_instance(tmp_path) == want
    for text in ("<<: {jev: false, jev: true}\n", "jev: true\n'jev': false\n", "<<: {a: 1}\n<<: {b: 1}\n"):
        file.write_text(text)
        with pytest.raises(hq.Unreadable, match="repeats a key"):
            hq.load_instance(tmp_path)


BAD_RULES = {
    "owners": [None, [], "bob", ["bob", "BOB"], ["not a login"]], "repos": [None, "org/a", ["acme/shared/"], ["org/a", "ORG/A"]],
    "hq": [None, "org", 3], "jev": [None, "yes", 0], "hosted_agents": [None, "false", 1], "vault": [None, {}, ["bad-name"]],
    "repo_vaults": [None, [], {"org/other": ["A"]}], "repo_rules": [[], {"org/other": {"jev": False}}, {"org/a": {"jev": "no"}}],
    "repo_review": [[], {"org/a": {"exact_head": "yes"}}], "brain": [None, "", "  ", 3],
}


@pytest.mark.parametrize("key", BAD_RULES)
def test_a_rule_that_is_not_valid_stops_every_reader_of_hq_yml(tmp_path, key):  # row 3
    for value in BAD_RULES[key]:
        (tmp_path / "hq.yml").write_text(yaml.safe_dump({"repos": ["org/a"], key: value}))
        with pytest.raises(hq.Unreadable, match=key):
            hq.load_instance(tmp_path)


def test_a_null_repo_rule_and_a_retired_key_keep_working(org_a):  # row 3
    _ws, _a, inst = org_a
    with (inst / "hq.yml").open("a") as f:
        f.write("repo_rules: null\nrepo_review: null\nkind: old\n")
    r = hq_cmd("gate", "--event", "unlabeled", "--label", "needs-human", "--actor", "bob", "--owner", "alice", cwd=inst)
    assert r.returncode == 0 and json.loads(r.stdout)["action"] == "restore", r.stdout + r.stderr
    stops(hq_cmd("check", "all", cwd=inst), "kind is no longer used")


def test_a_blank_gate_label_is_an_error_not_an_approval(org_a):  # row 3
    """No issue carries a blank label, so taking the real one off would look allowed."""
    _ws, _a, inst = org_a
    for change in ({"gate_label": "  "}, {"gate_label": 3}, {"gate_column": ""}):
        edit(inst / "hq.yml", **{"gate_label": "needs-human", "gate_column": "Escalated", **change})
        r = hq_cmd("gate", "--event", "unlabeled", "--label", "needs-human", "--actor", "bob", "--owner", "alice", cwd=inst)
        stops(r, f"{next(iter(change))} must be non-empty text")
        assert r.stdout == ""


@pytest.mark.parametrize("fault", ["dangling", "a folder", "a pipe", "malformed"])
def test_reports_name_a_broken_hq_yml_and_go_on(org_a, fault):  # row 3
    _ws, a, inst = org_a
    file = inst / "hq.yml"
    file.unlink()
    if fault == "malformed":
        file.write_text(BROKEN_YAML[fault])
    else:
        REPLACED[fault](file)
    r = hq_cmd("check", "readiness", "--json", cwd=inst)
    checks = {c["id"]: c for c in json.loads(r.stdout)["checks"]}
    assert r.returncode == 1 and checks["factory_config"]["status"] == "fail" and "hq.yml" in checks["factory_config"]["message"]
    r = hq_cmd("check", "all", cwd=inst)
    stops(r, "hq.yml: cannot read")
    assert r.stdout and MARK not in r.stdout + r.stderr
    (a / "org.yml").unlink()
    if fault == "malformed":
        (a / "org.yml").write_text(BROKEN_YAML[fault])
    else:
        REPLACED[fault](a / "org.yml")
    r = hq_cmd("org", "check", str(a), cwd=inst)
    stops(r, "org.yml: cannot read")
    assert r.stdout


# ---------------------------------------------------------------- git and paths

class NoStdin(io.StringIO):
    """`hq vault set` must refuse before it asks for a value."""

    def isatty(self):
        raise AssertionError("hq read stdin")


@pytest.fixture
def cli(monkeypatch, capfd):
    """hq in this process, so a matrix of commands stays quick; an exception hq does not handle fails the test."""
    def call(cwd, *args, stdin=None):
        monkeypatch.chdir(cwd)
        monkeypatch.setattr(sys, "stdin", NoStdin() if stdin is None else io.TextIOWrapper(io.BytesIO(stdin.encode())))
        try:
            code = hq.main(list(args))
        except SystemExit as e:
            code = e.code
        return subprocess.CompletedProcess(args, code, *capfd.readouterr())
    return call


RUN_KEY = ("vault", "run", "F_KEY", "--", sys.executable, "tool.py")


@pytest.fixture(params=["listed", "standalone"])
def keyed(request, box, cli):
    """A factory with F_KEY stored under its origin scope and, as another value, under its path scope."""
    a = org_at(box, "hq-a", ["org/app"], "org/hq")
    inst = studio(box, "app", "org/app" if request.param == "listed" else "org/alone", vault=["F_KEY"],
                  repos=["org/demo"])
    target_repo(box / "work" / "demo", "org/demo")
    host(box, hq=str(a))
    (inst / ".git").rename(box / "aside")
    confirm_local(inst)
    assert cli(inst, "vault", "set", "F_KEY", stdin="by-path").returncode == 0
    (box / "aside").rename(inst / ".git")
    assert cli(inst, "vault", "set", "F_KEY", stdin="by-origin").returncode == 0
    assert seen(box, inst, "F_KEY") == {"F_KEY": sha("by-origin")}
    vault_calls(box)
    return box, inst


def ref(repo):
    return repo / ".git" / "refs" / "heads" / "main"


def loose(repo, oid):
    """The file of one loose object."""
    return repo / ".git" / "objects" / oid[:2] / oid[2:]


GIT_BREAKS = {
    "no HEAD": lambda r: (r / ".git" / "HEAD").unlink(),
    "a locked HEAD": lambda r: (r / ".git" / "HEAD").chmod(0),
    "a dangling config": lambda r: ((r / ".git" / "config").unlink(), (r / ".git" / "config").symlink_to("gone")),
    "a locked config": lambda r: (r / ".git" / "config").chmod(0),
    "no config": lambda r: (r / ".git" / "config").unlink(),
    "a locked ref": lambda r: ref(r).chmod(0),
    "a junk ref": lambda r: ref(r).write_text("junk\n"),
    "a locked folder of refs": lambda r: ref(r).parent.chmod(0),
    "locked packed refs": lambda r: (git(r, "pack-refs", "--all"), (r / ".git" / "packed-refs").chmod(0)),
    "a locked commit": lambda r: lock_head(r),
    "a missing commit": lambda r: loose(r, git(r, "rev-parse", "HEAD").strip()).unlink(),
    "an empty .git": lambda r: (shutil.rmtree(r / ".git"), (r / ".git").mkdir()),
    "a dangling .git": lambda r: (shutil.rmtree(r / ".git"), (r / ".git").symlink_to("gone")),
    "a junk .git file": lambda r: (shutil.rmtree(r / ".git"), (r / ".git").write_text("junk\n")),
    "a broken repo inside another": lambda r: (git(r.parent, "init", "-q"), git(
        r.parent, "remote", "add", "origin", "https://github.com/org/app.git"), (r / ".git" / "HEAD").unlink()),
}


def refuses_all(box, cli, cwd, store):
    for args in (("context", "demo#1"), RUN_KEY, ("vault", "set", "F_KEY")):
        r = cli(cwd, *args)
        stops(r, "git cannot read the repo")
        assert "hq: (none)" not in r.stdout
    assert vault_calls(box) == [] and not (box / "tool.jsonl").exists() and (box / "store.json").read_bytes() == store


@pytest.mark.parametrize("name", GIT_BREAKS)
def test_damaged_git_data_never_reads_as_no_git(keyed, cli, name):  # row 1
    box, inst = keyed
    store = (box / "store.json").read_bytes()
    try:
        GIT_BREAKS[name](inst)
        refuses_all(box, cli, inst, store)
    finally:
        for path in (inst / ".git" / "refs" / "heads",):
            path.chmod(0o755) if path.exists() else None


@pytest.mark.parametrize("name", ["no HEAD", "a dangling config", "a locked commit"])
def test_a_linked_checkout_and_a_shallow_clone_are_read_as_strictly(keyed, cli, name):  # row 1
    box, inst = keyed
    store = (box / "store.json").read_bytes()
    git(inst, "worktree", "add", "-q", str(box / "linked"))
    GIT_BREAKS[name](inst)
    refuses_all(box, cli, box / "linked", store)
    if name == "a locked commit":
        for path in (inst / ".git" / "objects").glob("*/*"):
            path.chmod(0o644)
        url = git(inst, "remote", "get-url", "origin").strip()
        git(box, "clone", "-q", "--depth", "1", f"file://{inst}", str(box / "work" / "shallow"))
        shallow = box / "work" / "shallow"
        git(shallow, "remote", "set-url", "origin", url)
        r = cli(shallow, *RUN_KEY)
        assert (r.returncode, vault_calls(box) != []) == (0, True), r.stderr
        (box / "tool.jsonl").unlink()
        for pack in (shallow / ".git" / "objects" / "pack").glob("*.pack"):
            pack.chmod(0)
        refuses_all(box, cli, shallow, store)


def test_a_folder_an_unborn_branch_and_a_repo_without_origin_keep_their_scopes(keyed, cli):  # row 1
    box, inst = keyed

    def got():
        assert cli(inst, *RUN_KEY).returncode == 0
        log = box / "tool.jsonl"
        value = json.loads(log.read_text())["seen"]["F_KEY"]
        log.unlink()
        assert cli(inst, "context", "demo#1").returncode == 0
        return {sha("by-path"): "path", sha("by-origin"): "origin"}[value]

    git(inst, "checkout", "-q", "--orphan", "empty")
    assert got() == "origin"
    git(inst, "checkout", "-qf", "main")
    git(inst, "remote", "remove", "origin")
    for change in (lambda: None, lambda: shutil.rmtree(inst / ".git")):  # each a local checkout of its own kind (#375)
        change()
        stops(cli(inst, *RUN_KEY), "hq vault confirm-local")
        confirm_local(inst)
        assert got() == "path"


def test_a_folder_mapped_to_two_repos_stops_and_one_repo_keeps_its_scope(box, cli):  # row 1
    """Its first name would otherwise decide its HQ and its vault scope, so the order of the file would."""
    a = org_at(box, "hq-a", ["org/app"], "org/hq")
    app = studio(box, "app", "org/app", vault=["F_KEY"], repos=["org/demo"])
    target_repo(box / "work" / "demo", "org/demo")
    shutil.rmtree(app / ".git")
    (box / "alias").symlink_to(app)

    def paths(*pairs):
        hq.factories_file().parent.mkdir(parents=True, exist_ok=True)
        hq.factories_file().write_text(f"hq: {a}\npaths:\n" + "".join(f"  {k}: {v}\n" for k, v in pairs))

    paths(("org/app", app))
    confirm_local(app)
    assert cli(app, "vault", "set", "F_KEY", stdin="mapped").returncode == 0
    store = (box / "store.json").read_bytes()
    vault_calls(box)
    one, two, again = ("org/app", app), ("org/other", app), ("org/other", box / "alias")
    for pairs, word in (((one, two), "to more than one repo"), ((two, one), "to more than one repo"),
                        ((one, again), "to more than one repo"), ((again, one), "to more than one repo"),
                        ((one, ("ORG/App", box / "elsewhere")), "two different folders"),
                        ((("ORG/App", box / "elsewhere"), one), "two different folders")):
        paths(*pairs)
        for args in (RUN_KEY, ("vault", "set", "F_KEY"), ("context", "demo#1")):
            stops(cli(app, *args), word)
    paths(one, two)
    [row] = json.loads(cli(box, "org", "list", "--json").stdout)["organizations"][0]["factories"]
    assert (row["status"], row["reason"]) == ("conflict", "mapped_twice")
    assert vault_calls(box) == [] and (box / "store.json").read_bytes() == store
    for pairs in ((one,), (one, ("ORG/App", box / "alias"))):
        paths(*pairs)
        assert cli(app, *RUN_KEY).returncode == 0
    paths(("org/other", box / "elsewhere"))  # the folder is standalone now, which nobody confirmed, and its scope is empty
    stops(cli(app, *RUN_KEY), "`paths:` names it otherwise", "hq vault confirm-local")
    confirm_local(app)
    stops(cli(app, *RUN_KEY), "has no value for factory")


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
