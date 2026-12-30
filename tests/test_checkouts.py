"""Never guess which repo a checkout belongs to (#375): one reading of a checkout's git data for every choice hq makes from
it, and a person's one confirmation of a checkout that no GitHub origin names, before the vault uses its folder's keys."""
import contextlib
import json
import os
import pty
import shutil
import subprocess
import sys
import threading
import time

import hq
import pytest
import test_conduct
import test_hosts
import test_strict_reads
import test_vault
import test_web
import yaml
from test_conduct import HQ, instance, target_repo
from test_hosts import org_at, register, studio, vault_calls
from test_org import git, host
from test_strict_reads import RUN_KEY, edit, locked, paused_set, refuses_all, stops
from test_vault import STUB, confirm_local, hq_cmd, sha, tool
from test_web import finished

from hq_engine import identity

ws, box, web, cli = test_conduct.ws, test_hosts.box, test_web.web, test_strict_reads.cli
keyed = test_strict_reads.keyed
pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
ASK = "hq vault confirm-local"
URL = "https://github.com/org/app.git"


def conf(repo, text, name="config", mode="a"):
    with (repo / ".git" / name).open(mode) as f:
        f.write(text)


def in_place(path, make):
    if os.path.lexists(path):
        path.unlink()
    make(path)


def dangling(path):
    path.symlink_to("gone")


def plain(path, *args):
    """A repo with one commit and no remote."""
    subprocess.run(["git", "init", "-q", "-b", "main", *args, str(path)], check=True)
    git(path, "commit", "-q", "--allow-empty", "-m", path.name)
    return path


# ---------------------------------------------------------------- one reading of git data

SPLIT = "[extensions]\n\tworktreeConfig = true\n"
INCLUDE = "[include]\n\tpath = extra.inc\n"
FAULTS = {
    **{f"config.worktree {how}": lambda r, make=make: (conf(r, SPLIT), make(r / ".git" / "config.worktree"))
       for how, make in (("a broken link", dangling), ("a pipe", os.mkfifo), ("locked", lambda p: p.touch(0)))},
    **{f"include.path {how}": lambda r, make=make: (conf(r, INCLUDE), make(r / ".git" / "extra.inc"))
       for how, make in (("missing", lambda p: None), ("a broken link", dangling), ("a pipe", os.mkfifo),
                         ("locked", lambda p: p.touch(0)))},
    "an include in an active includeIf missing": lambda r: (
        conf(r, '[includeIf "onbranch:main"]\n\tpath = when.inc\n'), conf(r, INCLUDE, "when.inc")),
    "an includeIf file a pipe": lambda r: (
        conf(r, '[includeIf "onbranch:main"]\n\tpath = when.inc\n'), os.mkfifo(r / ".git" / "when.inc")),
    "config a pipe": lambda r: in_place(r / ".git" / "config", os.mkfifo),
    "HEAD a pipe": lambda r: in_place(r / ".git" / "HEAD", os.mkfifo),
    ".git a pipe": lambda r: (shutil.rmtree(r / ".git"), os.mkfifo(r / ".git")),
    "the branch a broken link": lambda r: in_place(r / ".git/refs/heads/main", dangling),
    "the branch a pipe": lambda r: in_place(r / ".git/refs/heads/main", os.mkfifo),
    "the branch blank": lambda r: (r / ".git/refs/heads/main").write_text(""),
    "refs/heads a broken link": lambda r: (shutil.rmtree(r / ".git/refs/heads"), dangling(r / ".git/refs/heads")),
    "packed refs a broken link": lambda r: dangling(r / ".git" / "packed-refs"),
    "packed refs junk, HEAD detached": lambda r: (git(r, "checkout", "-q", "--detach"), (r / ".git/packed-refs").write_text("x\n")),
}


@pytest.mark.parametrize("name", FAULTS)
def test_a_repo_hq_cannot_identify_is_refused_and_never_waits(keyed, cli, name):  # rows 2, 4 and 5
    """git itself passes over most of these, or waits for ever, and hq then used the path's key."""
    box, inst = keyed
    store, began = (box / "store.json").read_bytes(), time.monotonic()
    FAULTS[name](inst)
    refuses_all(box, cli, inst, store)
    assert time.monotonic() - began < 9  # three commands


def gone_common(r):
    conf(r, SPLIT)
    git(r, "config", "--worktree", "core.x", "y")
    (r / ".git" / "config.worktree").unlink()


def moved_origin(r):
    git(r, "config", "--unset", "remote.origin.url")
    conf(r, f'[remote "origin"]\n\turl = {URL}\n', "o.inc")


WORKS = {
    "config.worktree absent": gone_common,
    "origin from an active includeIf": lambda r: (moved_origin(r), conf(r, '[includeIf "onbranch:main"]\n\tpath = o.inc\n')),
    "origin from a nested include": lambda r: (moved_origin(r), conf(r, "[include]\n\tpath = a.inc\n"),
                                               conf(r, "[include]\n\tpath = o.inc\n", "a.inc")),
    "an includeIf that does not apply": lambda r: (
        conf(r, '[includeIf "onbranch:x"]\n\tpath = x.inc\n'), conf(r, '[include]\n\tpath = gone\n[remote "origin"]\n\turl = x\n', "x.inc")),
    "an includeIf file absent": lambda r: conf(r, '[includeIf "onbranch:main"]\n\tpath = gone.inc\n'),
    "a global include absent": lambda r: git(r, "config", "--global", "include.path", "gone.inc"),
    "insteadOf": lambda r: (git(r, "config", "remote.origin.url", "gh:org/app"),
                            git(r, "config", "url.https://github.com/.insteadOf", "gh:")),
    "a second URL": lambda r: git(r, "remote", "set-url", "--add", "origin", "https://github.com/org/second"),
    "a trailing slash": lambda r: git(r, "remote", "set-url", "origin", URL + "/"),
    "lock files": lambda r: [(r / ".git" / f"{n}.lock").touch(0) for n in ("config", "HEAD", "index", "packed-refs")],
    "gc": lambda r: git(r, "gc", "-q"),
    "a detached HEAD": lambda r: git(r, "checkout", "-q", "--detach"),
    "an orphan branch, packed refs": lambda r: (git(r, "pack-refs", "--all"), git(r, "checkout", "-q", "--orphan", "a/new")),
}


@pytest.mark.parametrize("name", WORKS)
def test_everyday_git_data_gives_the_origin_git_uses(tmp_path, monkeypatch, name):  # rows 2 and 6
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "global"))
    repo = target_repo(tmp_path / "app", "org/app")
    WORKS[name](repo)
    git(repo, "worktree", "add", "-q", "--detach", str(tmp_path / "wt"), *(["main"] if "orphan" in name else []))
    found = identity.inspect(repo)
    assert (found.kind, found.repo, hq.git_origin(repo), found.born) == ("origin", "org/app", "org/app", "orphan" not in name)
    if "includeIf" not in name:  # an onbranch: condition gives each worktree its own answer
        assert (identity.inspect(tmp_path / "wt").main, hq.git_origin(tmp_path / "wt")) == (repo, "org/app")


@pytest.mark.parametrize("args", [("--object-format=sha256",), ("--ref-format=reftable",)])
def test_other_repo_formats_are_read_as_strictly(tmp_path, args):  # row 6
    if subprocess.run(["git", "init", "-q", *args, str(tmp_path / "probe")], capture_output=True).returncode:
        pytest.skip("this git has no such format")
    repo = tmp_path / "app"
    subprocess.run(["git", "init", "-q", "-b", "main", *args, str(repo)], check=True)
    git(repo, "remote", "add", "origin", URL)
    assert (identity.inspect(repo).born, hq.git_origin(repo)) == (False, "org/app")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "one")
    assert identity.inspect(repo).born
    shutil.rmtree(repo / ".git" / "objects")
    (repo / ".git" / "objects").mkdir()
    with pytest.raises(identity.Broken):
        identity.inspect(repo)


@pytest.mark.parametrize("args", [("--depth", "1"), ("--filter=blob:none",)])
def test_partial_clones_work_until_their_commit_is_gone(tmp_path, args):  # row 6
    source = target_repo(tmp_path / "source", "org/app")
    git(source, "config", "uploadpack.allowFilter", "true")
    subprocess.run(["git", "clone", "-q", *args, f"file://{source}", str(tmp_path / "app")], check=True)
    git(tmp_path / "app", "remote", "set-url", "origin", URL)
    assert hq.git_origin(tmp_path / "app") == "org/app"
    for pack in (tmp_path / "app/.git/objects/pack").glob("*"):
        pack.unlink()
    with pytest.raises(identity.Broken):  # and no fetch brings it back
        identity.inspect(tmp_path / "app")


def test_only_github_names_a_github_repo():  # row 2
    for url in (URL, "git@github.com:org/app", "ssh://git@github.com:22/org/app.git", "https://me:pw@github.com/Org/App/"):
        assert identity.github(url).casefold() == "org/app"
    for url in ("https://git.example.com/github.com/org/app.git", "https://notgithub.com/org/app", "/srv/github.com/org/app",
                "https://git.example.com/x@github.com:org/app", "origin", None):
        assert identity.github(url) is None


def test_a_worktree_with_another_origin_than_its_main_checkout_is_refused(keyed, cli):  # row 2
    box, inst = keyed
    store, wt = (box / "store.json").read_bytes(), box / "linked"
    url = git(inst, "remote", "get-url", "origin").strip()
    git(inst, "worktree", "add", "-q", str(wt))
    git(inst, "config", "extensions.worktreeConfig", "true")
    git(inst, "config", "--unset", "remote.origin.url")  # so no URL is common to both
    git(inst, "config", "--worktree", "remote.origin.url", url)
    git(wt, "config", "--worktree", "remote.origin.url", url)
    git(wt, "config", "--worktree", "--add", "remote.origin.url", "https://github.com/org/second.git")
    assert cli(wt, *RUN_KEY).returncode == 0
    (box / "tool.jsonl").unlink()
    vault_calls(box)
    git(wt, "config", "--worktree", "--replace-all", "remote.origin.url", "https://github.com/org/other.git")
    refuses_all(box, cli, wt, store)
    # The main checkout's own part of the split config lost: hq inspects it, and gives it no key of its folder.
    (inst / ".git" / "config.worktree").unlink()
    assert cli(inst, "context", "demo#1").returncode == 0
    stops(cli(inst, *RUN_KEY), "no origin remote", ASK)
    assert vault_calls(box) == [] and (box / "store.json").read_bytes() == store


@pytest.mark.parametrize("mapped", [False, True])
def test_a_broken_checkout_never_passes_for_the_repo_around_it(box, cli, mapped):  # row 5
    inst = studio(box, "inst", "org/inst", "inst", repos=["org/demo"])
    demo = target_repo(box / "work" / "demo", "org/other")
    git(box / "work", "init", "-q", "-b", "main")
    git(box / "work", "remote", "add", "origin", "https://github.com/org/demo.git")
    if mapped:
        (inst / ".hq").mkdir()
        (inst / ".hq" / "repos.yml").write_text("org/demo: ../demo\n")
    (demo / ".git" / "HEAD").rename(box / "HEAD")
    for args in (("context", "org/demo#1"), ("instance", "--repo", str(demo))):
        stops(cli(inst, *args), "demo", "HEAD is missing")
    in_place(demo / ".git" / "config", os.mkfifo)
    (box / "HEAD").rename(demo / ".git" / "HEAD")
    began = time.monotonic()
    for args in (("context", "org/demo#1"), ("instance", "--repo", str(demo)), ("seats", "check"), ("org", "list")):
        cli(inst, *args)
    stops(cli(inst, "context", "org/demo#1"), "demo", "not a regular file")
    assert time.monotonic() - began < 10
    shutil.rmtree(demo)
    target_repo(demo, "org/demo")
    git(demo, "remote", "set-url", "origin", "https://github.com/org/demo/")
    (box / "work" / "aaa").mkdir()
    with locked(box / "work" / "aaa"):
        r = cli(inst, "context", "org/demo#1")
    assert r.returncode == 0 and f"checkout: {demo}\n" in r.stdout, r.stderr


def test_own_repo_and_instance_agree_with_the_other_lookups(box, cli):  # row 5
    inst = studio(box, "inst", "org/inst", "inst")
    (inst / "sub" / "dir").mkdir(parents=True)
    assert cli(box, "instance", "--repo", str(inst / "sub" / "dir")).stdout == f"{inst}\n"
    git(inst, "remote", "set-url", "origin", "https://github.com/Org/Inst/")
    assert hq.own_repo(inst) == hq.git_origin(inst) == "org/inst"
    (inst / ".git" / "HEAD").unlink()
    git(box / "work", "init", "-q")
    git(box / "work", "remote", "add", "origin", "https://github.com/org/inst.git")
    for look in (hq.own_repo, hq.git_origin):
        with pytest.raises(identity.Broken):
            look(inst)
    assert hq.sibling_origin(inst) is None


# ---------------------------------------------------------------- the confirmation

@pytest.fixture
def local(box, cli):
    """HQ org/hq over the mapped factory org/app, a Git repo without a remote whose F_KEY and F_KEY2 hold values."""
    a = org_at(box, "hq-a", ["org/app"], "org/hq", jev=True, hosted_agents=True)
    app = studio(box, "app", "org/app", vault=["F_KEY", "F_KEY2"], repos=["org/demo"], jev=True, hosted_agents=True)
    git(app, "remote", "remove", "origin")
    target_repo(box / "work" / "demo", "org/demo")
    host(box, hq=str(a), paths={"org/app": str(app)})
    confirm_local(app)
    for name in ("F_KEY", "F_KEY2"):
        assert cli(app, "vault", "set", name, stdin=f"value of {name}").returncode == 0
    vault_calls(box)
    return box, a, app


def used(box, cli, cwd, *names):
    r = cli(cwd, *tool(*names or ("F_KEY",)))
    assert r.returncode == 0, r.stderr
    log = box / "tool.jsonl"
    got = json.loads(log.read_text())["seen"]
    log.unlink()
    vault_calls(box)
    return got


def refused(box, cli, cwd, *words):
    """A lookup, a store and a grant all stop with the command that helps, and nothing is read, stored or granted."""
    before = (box / "store.json").read_bytes()
    for args in (RUN_KEY, ("vault", "set", "F_KEY"), ("conduct", "org/demo#1", "--conductor", str(box / "stub.py"))):
        stops(cli(cwd, *args), ASK, *words)
    assert vault_calls(box) == [] and (box / "store.json").read_bytes() == before and not (box / "tool.jsonl").exists()
    assert not (box / "stub.jsonl").exists() and not list(hq.vault.runs_dir(hq).glob("*"))
    assert not (box / "state/hq/worktrees").exists()


def test_one_confirmation_covers_each_name_and_worktree(local, cli):  # row 3
    box, _, app = local
    git(app, "worktree", "add", "-q", str(box / "linked"))
    names = "F_KEY", "F_KEY2"
    for cwd in (app, box / "linked"):
        assert used(box, cli, cwd, *names) == {"F_KEY": sha("value of F_KEY")}
    (row,) = hq.checkouts.rows(hq)
    marker = app / ".git" / "hq-local-checkout"
    assert marker.stat().st_mode & 0o777 == hq.checkouts.state_file(hq).stat().st_mode & 0o777 == 0o600
    assert marker.read_text().strip() not in json.dumps(row) and row["path"] == str(app)
    git(app, "commit", "-q", "--allow-empty", "-m", "two")
    git(app, "checkout", "-q", "-b", "other")
    git(app, "gc", "-q")
    away = box / "away"
    app.rename(away)
    away.rename(app)  # the same folder again
    assert used(box, cli, app)


def copied(app, aside):
    app.rename(aside)
    subprocess.run(["cp", "-a", str(aside), str(app)], check=True)


def replaced(app, aside):
    """Another repo with the same files and the same first commit, but no marker."""
    app.rename(aside)
    subprocess.run(["git", "clone", "-q", str(aside), str(app)], check=True)
    git(app, "remote", "remove", "origin")


def remap(app, aside, **changes):
    file = hq.factories_file()
    file.write_text(yaml.safe_dump({**yaml.safe_load(file.read_text()), **changes}))


ENDS = {
    "a copy in its place": (copied, "it is a copy"),
    "a clone in its place": (replaced, "gone or was replaced"),
    "its .git gone": (lambda app, aside: (app / ".git").rename(aside), "no Git repo"),
    "a remote added": (lambda app, _: git(app, "remote", "add", "origin", "https://bob:pw-zq@git.example.com/x.git?t=pw-zq"),
                       "unrecognized origin https://git.example.com/x.git,"),
    "its token readable by others": (lambda app, _: (app / ".git/hq-local-checkout").chmod(0o644), "no origin remote"),
}


@pytest.mark.parametrize("name", ENDS)
def test_a_confirmation_ends_with_the_checkout_it_was_for(local, cli, name):  # row 3
    box, _, app = local
    change, words = ENDS[name]
    change(app, box / "aside")
    state = hq.checkouts.state_file(hq).read_bytes()
    r = cli(app, *RUN_KEY)
    stops(r, words)
    assert "pw-zq" not in r.stderr
    refused(box, cli, app, words)
    assert cli(app, "context", "org/demo#1").returncode == cli(app, "vault", "names").returncode == 0
    assert hq.checkouts.state_file(hq).read_bytes() == state  # inspection and refusals write nothing


def test_a_move_a_new_map_or_a_new_hq_ends_it_too(local, cli):  # row 3
    box, a, app = local
    b = org_at(box, "hq-b", ["org/app", "org/new"], "org/hq-b", jev=True, hosted_agents=True)
    remap(app, None, hq=str(b))
    refused(box, cli, app, "its HQ changed")
    remap(app, None, hq=str(b), paths={"org/new": str(app)})
    refused(box, cli, app, "`paths:` names it otherwise")
    app.rename(box / "work" / "moved")
    remap(app, None, hq=str(a), paths={"org/app": str(box / "work" / "moved")})
    refused(box, cli, box / "work" / "moved", "confirmed in another folder", str(box / "work" / "moved"))


def test_a_github_origin_ends_the_confirmation_for_good(local, cli):  # row 3
    box, _, app = local
    folder = hq.checkouts.state_file(hq).parent
    git(app, "remote", "add", "origin", URL)
    state = hq.checkouts.state_file(hq).read_bytes()
    assert cli(app, "context", "org/demo#1").returncode == 0 and hq.checkouts.state_file(hq).read_bytes() == state
    folder.chmod(0o500)  # the old confirmation cannot be taken away
    try:
        for args in (RUN_KEY, ("vault", "set", "F_KEY")):
            stops(cli(app, *args), "checkouts.json")
    finally:
        folder.chmod(0o700)
    assert vault_calls(box) == [] and len(hq.checkouts.rows(hq)) == 1
    aside = (app / ".git" / "hq-local-checkout").read_bytes()
    assert cli(app, "vault", "set", "F_KEY", stdin="by origin").returncode == 0
    assert used(box, cli, app) and hq.checkouts.rows(hq) == []
    git(app, "remote", "remove", "origin")
    (app / ".git" / "hq-local-checkout").write_bytes(aside)
    (app / ".git" / "hq-local-checkout").chmod(0o600)
    refused(box, cli, app, "no origin remote")


@pytest.mark.parametrize("make", [lambda f: f.write_text("{"), lambda f: f.write_text('{"checkouts": [{}]}'), dangling,
                                  os.mkfifo, lambda f: f.touch(0), lambda f: None])
def test_a_lost_or_damaged_state_file_confirms_nothing(local, cli, make):  # row 3
    box, _, app = local
    in_place(hq.checkouts.state_file(hq), make)
    stops(cli(app, *RUN_KEY), "confirm")
    other = studio(box, "other", "org/other", vault=["F_KEY"])  # which never needed it
    assert cli(other, "vault", "set", "F_KEY", stdin="x").returncode == 0
    assert [c[0] for c in vault_calls(box)] == ["store"]


def test_an_unregistered_local_hq_is_confirmed_once_for_all_its_factories(box, cli):  # row 3
    """Its folder is part of every scope below it, though it names no entry itself."""
    a = org_at(box, "hq-a", ["org/app", "org/plain"], vault=[], jev=True, hosted_agents=True)
    app = studio(box, "app", "org/app", vault=["F_KEY"], repos=["org/demo"], repo_vaults={"org/demo": ["R_KEY"]})
    target_repo(box / "work" / "demo", "org/demo")
    mapped = studio(box, "plain", "org/plain", vault=["F_KEY"], repos=["org/demo"])
    shutil.rmtree(mapped / ".git")
    host(box, hq=str(a), paths={"org/plain": str(mapped)})
    (box / "store.json").write_text("{}")
    refused(box, cli, app, f"the HQ checkout at {a}", f"{ASK} {a}")
    confirm_local(a)
    for args in (("vault", "set", "F_KEY"), ("vault", "set", "R_KEY", "--repo", "org/demo")):
        assert cli(app, *args, stdin="v").returncode == 0
    r = cli(app, "vault", "run", "--repo", "org/demo", "F_KEY", "R_KEY", "--", sys.executable, "tool.py")
    assert r.returncode == 0 and json.loads((box / "tool.jsonl").read_text())["seen"] == {"F_KEY": sha("v"), "R_KEY": sha("v")}
    (box / "tool.jsonl").unlink()
    vault_calls(box)
    refused(box, cli, mapped, f"the factory checkout at {mapped}", "no Git repo")
    confirm_local(mapped)
    assert cli(mapped, "vault", "set", "F_KEY", stdin="p").returncode == 0 and used(box, cli, mapped) == {"F_KEY": sha("p")}
    shutil.rmtree(hq.checkouts.state_file(hq).parent)
    register(box, a, "--id", hq.hosts.organizations(hq)[0]["id"], "--confirm-scope", str(a))
    assert used(box, cli, app) == {"F_KEY": sha("v")}  # a registered HQ keeps its scope by its own rules


def test_confirmations_made_at_once_are_all_kept(tmp_path, box):  # row 3
    places = [studio(box, f"f{i}", f"org/f{i}") for i in range(6)]
    for path in places:
        shutil.rmtree(path / ".git")
    threads = [threading.Thread(target=confirm_local, args=(p,)) for p in places]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert {r["path"] for r in hq.checkouts.rows(hq)} == set(map(str, places))
    assert all(hq.checkouts.confirmation(hq, hq.checkouts.subject(hq, p, {}))[0] for p in places)


def ask(cwd, answer, *args, change=None, env=None):
    """`hq vault confirm-local` at a terminal of its own: what it shows, then `answer`, with `change` made in between."""
    ours, theirs = pty.openpty()
    proc = subprocess.Popen([sys.executable, str(HQ), "vault", "confirm-local", *map(str, args)], cwd=cwd, stdin=theirs,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, **(env or {})})
    os.close(theirs)
    shown = ""
    try:
        while (c := proc.stderr.read(1)):
            shown += c
            if shown.endswith("to confirm: "):
                if change:
                    change()
                os.write(ours, f"{answer}\n".encode())
        proc.wait(timeout=20)
    finally:
        os.close(ours)
        proc.kill()
        proc.stdout.close()
        proc.stderr.close()
    return subprocess.CompletedProcess(proc.args, proc.returncode, "", shown)


def test_a_person_confirms_at_a_terminal_and_nothing_else_does(box, cli, monkeypatch):  # row 3
    app = studio(box, "app", "org/app", vault=["F_KEY"], repo_vaults={"org/app": ["R_KEY"]})
    stops(ask(app, "confirm app"), "GitHub origin org/app", "nothing to confirm")
    git(app, "remote", "set-url", "origin", "https://bob:pw-zq@git.example.com/org/app.git")
    git(app, "worktree", "add", "-q", str(box / "linked"))
    file = app / ".git" / "hq-local-checkout"

    def nothing():
        return not file.exists() and not hq.checkouts.state_file(hq).exists()

    stops(cli(app, "vault", "confirm-local", stdin="confirm app\n"), "a person at a terminal")
    stops(ask(app, "confirm app", env={"HQ_VAULT_RUN": "0" * 32}), "a run cannot confirm")
    for answer in ("yes", "confirm", "confirm linked", ""):
        stops(ask(app, answer), "nothing was confirmed")
    changes = [lambda: git(app, "remote", "set-url", "origin", "https://git.example.com/other.git"),
               lambda: git(app, "commit", "-q", "--allow-empty", "-m", "two"),
               lambda: edit(app / "hq.yml", vault=["F_KEY", "MORE"]), lambda: copied(app, box / "aside")]
    for change in changes:
        stops(ask(app, "confirm app", change=change), "changed while you looked")
        assert nothing()
    git(app, "remote", "set-url", "origin", "https://bob:pw-zq@git.example.com/org/app.git")
    (app / ".git" / "HEAD").rename(box / "HEAD")
    stops(ask(app, "confirm app"), "HEAD is missing")
    (box / "HEAD").rename(app / ".git" / "HEAD")
    stops(ask(box, "confirm x", box / "work"), "neither a factory nor an HQ")
    assert nothing()
    r = ask(box, "confirm app", box / "linked")
    assert r.returncode == 0 and "pw-zq" not in r.stderr, r.stderr
    for words in (f"checkout: {app}\n", f"worktree: {box / 'linked'}\n", "https://git.example.com/org/app.git\n", "branch linked, commit ",
                  "paths: name: none", "standalone", "F_KEY, MORE, R_KEY", "ends the confirmation"):
        assert words in r.stderr, r.stderr
    assert cli(app, "vault", "set", "F_KEY", stdin="v").returncode == 0 and used(box, cli, app) == {"F_KEY": sha("v")}
    everything = b"".join(p.read_bytes() for p in (box / "state").rglob("*") if p.is_file())
    assert b"pw-zq" not in everything and file.read_bytes().strip() not in everything


# ---------------------------------------------------------------- one operation, one checkout

def test_vault_set_refuses_when_its_repo_or_only_commit_goes_away(box):  # row 4
    app = box / "work" / "app"
    app.mkdir(parents=True)
    (app / "hq.yml").write_text(yaml.safe_dump({"schema_version": 1, "name": "app", "vault": ["HQ_KEY"]}))
    git(app, "init", "-q", "-b", "main")
    confirm_local(app)
    assert paused_set(app, lambda: None).returncode == 0
    store = (box / "store.json").read_bytes()
    vault_calls(box)
    stops(paused_set(app, lambda: (app / ".git").rename(box / "aside")), "no Git repo", ASK)
    (box / "aside").rename(app / ".git")
    git(app, "add", ".")
    git(app, "commit", "-qm", "one")
    git(app, "commit", "-q", "--allow-empty", "-m", "two")
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{app}", str(box / "work" / "shallow")], check=True)
    shallow = box / "work" / "shallow"
    git(shallow, "remote", "set-url", "origin", URL)
    stops(paused_set(shallow, (shallow / ".git/refs/heads/main").unlink), "changed while hq read its value")
    assert vault_calls(box) == [] and (box / "store.json").read_bytes() == store


def launch(box, app, *commands, code=0, **env):
    (box / "vault-stub.py").write_text(STUB)
    r = hq_cmd("conduct", "org/demo#1", "--conductor", str(box / "vault-stub.py"), cwd=app,
               env={"STUB_VAULT": json.dumps(commands), "STUB_HQ": str(HQ), **env})
    assert r.returncode == code, r.stderr
    log = box / "stub.jsonl"
    return (json.loads(log.read_text().splitlines()[-1]) if log.exists() else None), r


def test_a_run_uses_only_what_it_was_given_until_its_confirmation_ends(local, monkeypatch):  # rows 1 and 3
    box, _, app = local
    demo = box / "work" / "demo"
    shutil.copy(app / "tool.py", demo)
    git(demo, "add", ".")
    git(demo, "commit", "-qm", "tool")
    out, _ = launch(box, app, tool("F_KEY"))
    assert out["results"][0]["code"] == 0, out
    assert json.loads((box / "tool.jsonl").read_text())["seen"] == {"F_KEY": sha("value of F_KEY")}
    (box / "tool.jsonl").unlink()
    run = hq.vault.start_run(hq, app, hq.org.enforce(hq, app), "org/demo", demo)
    [record] = [json.loads(p.read_text()) for p in hq.vault.runs_dir(hq).glob("*.json")]
    assert [(r["role"], r["kind"], r.get("repo")) for r in record["checkouts"]] == [("hq", "origin", "org/hq"),
                                                                                    ("factory", "no_origin", None)]
    assert record["checkouts"][1]["binding"] == hq.checkouts.rows(hq)[0]["id"]
    assert (app / ".git/hq-local-checkout").read_text().strip() not in json.dumps(record) and "github.com" not in json.dumps(record)
    elsewhere = studio(box, "elsewhere", "org/elsewhere", vault=["F_KEY"])
    assert hq_cmd(*tool("F_KEY"), cwd=elsewhere, env=run).returncode == 0  # the folder it stands in decides nothing
    assert json.loads((box / "tool.jsonl").read_text())["seen"] == {"F_KEY": sha("value of F_KEY")}
    vault_calls(box)
    confirm_local(app)  # the newer one replaces it
    stops(hq_cmd(*tool("F_KEY"), cwd=demo, env=run), "has ended or was replaced")
    assert vault_calls(box) == []


def test_a_change_while_a_run_is_made_ready_stops_it(local, monkeypatch):  # row 1
    """The conductor's --help probe comes between the first check and the launch, so the change is made there."""
    box, _, app = local
    (box / "probe.py").write_text("import os, sys\nif '--help' in sys.argv:\n    exec(open(__file__ + '.change').read())\n"
                                  "    print('usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]')\n"
                                  "    sys.exit(0)\nopen(os.environ['STUB_LOG'], 'a').write('{}\\n')\n")
    args = ("conduct", "org/demo#1", "--conductor", str(box / "probe.py"))
    change = box / "probe.py.change"
    change.write_text("")
    r = hq_cmd(*args, cwd=app)
    assert r.returncode == 0, r.stderr
    (box / "stub.jsonl").unlink()
    [context] = (box / "work/demo/.git").glob("worktrees/*/jflow/1/hq-context.json")
    before = context.read_bytes()
    for code, word in ((f"import subprocess; subprocess.run(['git', '-C', {str(app)!r}, 'remote', 'add', 'origin', {URL!r}])",
                          "changed while hq got the run ready"),
                         (f"os.path.exists({str(app / '.git')!r}) and os.rename({str(app / '.git')!r}, {str(box / 'aside')!r})", ASK)):
        change.write_text(code)
        stops(hq_cmd(*args, cwd=app), word)
        assert not (box / "stub.jsonl").exists() and context.read_bytes() == before and not list(hq.vault.runs_dir(hq).glob("*"))


def test_nothing_but_the_vault_asks_for_a_confirmation(ws, cli):  # row 6
    inst = instance(ws, repos=["org/demo"])  # a plain folder, which grants no name
    target_repo(ws / "work" / "demo", "org/demo")
    for args in (("context", "org/demo#1"), ("vault", "names"), ("policy", "org/demo#1"),
                 ("conduct", "org/demo#1", "--conductor", str(ws / "stub.py"))):
        r = cli(inst, *args)
        assert r.returncode == 0 and "confirm" not in r.stdout + r.stderr, r.stderr
    assert not hq.checkouts.state_file(hq).exists() and not list(inst.rglob("*hq-local-checkout"))


def test_hq_web_serves_an_unconfirmed_factory_and_starts_it_once_confirmed(web, monkeypatch):  # row 1
    ws = web.root.parent.parent
    (ws / "bin").mkdir()
    test_vault.fake_bin(ws / "bin")
    for key, value in {"PATH": f"{ws / 'bin'}{os.pathsep}{os.environ['PATH']}", "FAKE_VAULT_STORE": ws / "store.json",
                       "FAKE_VAULT_CALLS": ws / "calls.jsonl"}.items():
        monkeypatch.setenv(key, str(value))
    edit(web.root / "hq.yml", vault=["DEPLOY_KEY"])
    web.start()
    assert web.call("GET", "/api/state")[0] == 200
    code, body = web.call("POST", "/api/threads", {"target": "org/demo#42"})[:2]
    assert code == 400 and f"{ASK} {web.root}" in body["error"]
    assert not list((ws / "work/demo/.git").glob("worktrees/*")) and vault_calls(ws) == []
    row = confirm_local(web.root)
    assert web.call("POST", "/api/threads", {"target": "org/demo#42"})[0] == 202
    web.events("org/demo#42", finished(1))
    hq.checkouts.save(hq, [r for r in hq.checkouts.rows(hq) if r["id"] != row["id"]])
    code, body = web.call("POST", "/api/threads/org/demo/42/answer", {"answer": "yes", "reason": ""})[:2]
    assert code == 400 and ASK in body["error"] and web.call("GET", "/api/state")[0] == 200
    with contextlib.suppress(FileNotFoundError):
        assert vault_calls(ws) == []
