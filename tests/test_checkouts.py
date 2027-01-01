"""Never guess which repo a checkout belongs to (#375): one reading of a checkout's git data for every choice hq makes from
it, and a person's one confirmation of a checkout that no GitHub origin names, before the vault uses its folder's keys."""
import contextlib
import errno
import json
import os
import pty
import shutil
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import hq
import pytest
import test_conduct
import test_hosts
import test_strict_reads
import test_vault
import test_web
import yaml
from conftest import copy_roster
from test_conduct import HQ, REPO, instance, target_repo
from test_hosts import org_at, register, studio, vault_calls
from test_org import git, host
from test_strict_reads import RUN_KEY, edit, locked, paused_set, refuses_all, stops
from test_vault import STUB, confirm_local, hq_cmd, sha, tool
from test_web import finished

from hq_engine import identity
from hq_web import views

ws, box, web, cli = test_conduct.ws, test_hosts.box, test_web.web, test_strict_reads.cli
keyed = test_strict_reads.keyed
pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
ASK = "hq vault confirm-local"
URL = "https://github.com/org/app.git"


def conf(repo, text, name="config", mode="a"):
    with (repo / ".git" / name).open(mode) as f:
        f.write(text)


def include(name, branch=None):
    """A config section that includes a file, always or only on one branch."""
    return "[include" + (f'If "onbranch:{branch}"' if branch else "") + f"]\n\tpath = {name}\n"


def in_place(path, make):
    path.unlink(missing_ok=True)
    make(path)


def dangling(path):
    path.symlink_to("gone")


def held(box):
    """Every confirmation as it is on disk: the rows, and each checkout's token with its file's inode."""
    files = [hq.checkouts.state_file(hq), *box.rglob("*hq-local-checkout")]
    return {f: (f.read_bytes(), f.stat().st_ino) for f in files if f.exists()}


def fails(m, owner, name, code, when=lambda *args: True):
    """`owner.name` raises the OSError `code` for each call that `when` picks, and still works for the others."""
    real = getattr(owner, name)

    def call(*args, **kw):
        if when(*args):
            raise OSError(code, os.strerror(code))
        return real(*args, **kw)
    m.setattr(owner, name, call)
    return contextlib.nullcontext()


@pytest.fixture
def quick(cli):
    """`cli`, where no command may wait: each one ends within 3 seconds."""
    def call(cwd, *args, stdin=None):
        began = time.monotonic()
        r = cli(cwd, *args, stdin=stdin)
        assert time.monotonic() - began < 3, args
        return r
    return call


# ---------------------------------------------------------------- one reading of git data

SPLIT = "[extensions]\n\tworktreeConfig = true\n"
PACKED = (("refs/heads", dangling), ("refs/heads", os.mkfifo), ("refs/heads/a", dangling), ("refs/heads/a/b", os.mkdir))


def packed(r, name, make):
    """The branch a/b, whose commit git reads from the packed refs, with something wrong where its own file would be."""
    git(r, "checkout", "-q", "-b", "a/b")
    git(r, "pack-refs", "--all")
    (r / ".git/refs/heads/a").mkdir(exist_ok=True)
    assert identity.inspect(r).born  # the loose file may be absent
    shutil.rmtree(r / ".git" / name, ignore_errors=True)
    make(r / ".git" / name)


FAULTS = {
    **{f"config.worktree {how}": lambda r, make=make: (conf(r, SPLIT), make(r / ".git" / "config.worktree"))
       for how, make in (("a broken link", dangling), ("a pipe", os.mkfifo), ("locked", lambda p: p.touch(0)))},
    **{f"include.path {how}": lambda r, make=make: (conf(r, include("extra.inc")), make(r / ".git" / "extra.inc"))
       for how, make in (("missing", lambda p: None), ("a broken link", dangling), ("a pipe", os.mkfifo),
                         ("locked", lambda p: p.touch(0)))},
    "an include in an active includeIf missing": lambda r: (conf(r, include("when.inc", "main")), conf(r, include("gone"), "when.inc")),
    "an includeIf file a pipe": lambda r: (conf(r, include("when.inc", "x")), os.mkfifo(r / ".git" / "when.inc")),
    "a pipe above a mistake in an active includeIf": lambda r: (
        conf(r, include("when.inc", "main")), conf(r, include("p.inc") + "[junk\n", "when.inc"), os.mkfifo(r / ".git" / "p.inc")),
    **{f"{n} a pipe": lambda r, n=n: in_place(r / ".git" / n, os.mkfifo) for n in ("config", "HEAD", "refs/heads/main")},
    ".git a pipe": lambda r: (shutil.rmtree(r / ".git"), os.mkfifo(r / ".git")),
    "the branch a broken link": lambda r: in_place(r / ".git/refs/heads/main", dangling),
    "the branch blank": lambda r: (r / ".git/refs/heads/main").write_text(""),
    **{f"{n} {make.__name__}, the commit packed": lambda r, n=n, make=make: packed(r, n, make) for n, make in PACKED},
    "packed refs a broken link": lambda r: dangling(r / ".git" / "packed-refs"),
    "packed refs junk, HEAD detached": lambda r: (git(r, "checkout", "-q", "--detach"), (r / ".git/packed-refs").write_text("x\n")),
}


@pytest.mark.parametrize("name", FAULTS)
def test_a_repo_hq_cannot_identify_is_refused_and_never_waits(keyed, quick, name):  # rows 2, 4 and 5
    """git itself passes over most of these, or waits for ever, and hq then used the path's key."""
    box, inst = keyed
    store = (box / "store.json").read_bytes()
    FAULTS[name](inst)
    refuses_all(box, quick, inst, store)


def moved_origin(r, name="o.inc"):
    git(r, "config", "--unset", "remote.origin.url")
    conf(r, f'[remote "origin"]\n\turl = {URL}\n', name)


WORKS = {
    "config.worktree absent": lambda r: conf(r, SPLIT),
    "origin from an active includeIf": lambda r: (moved_origin(r), conf(r, include("o.inc", "main"))),
    "origin from a nested include": lambda r: (moved_origin(r), conf(r, include("a.inc")), conf(r, include("o.inc"), "a.inc")),
    "an includeIf that does not apply": lambda r: (
        conf(r, include("x.inc", "x")), conf(r, include("gone") + '[remote "origin"]\n\turl = x\n', "x.inc")),
    "an includeIf that does not apply, with a syntax error": lambda r: (
        conf(r, include("x.inc", "x")), conf(r, include("gone") + "[junk\n", "x.inc")),
    "an include through a link and ..": lambda r: (
        (r.parent / "far" / "sub").mkdir(parents=True), (r / ".git" / "link").symlink_to(r.parent / "far" / "sub"),
        moved_origin(r, "link/../o.inc"), conf(r, include("link/../o.inc"))),
    "an includeIf file absent": lambda r: conf(r, include("gone.inc", "main")),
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


@pytest.mark.parametrize("args", [("--object-format=sha256",), ("--ref-format=reftable",), ("--depth", "1"), ("--filter=blob:none",)])
def test_other_repo_formats_and_partial_clones_are_read_as_strictly(tmp_path, args):  # row 6
    repo = tmp_path / "app"
    if "-format" in args[0]:
        if subprocess.run(["git", "init", "-q", "-b", "main", *args, str(repo)], capture_output=True).returncode:
            pytest.skip("this git has no such format")
        git(repo, "remote", "add", "origin", URL)
        assert (identity.inspect(repo).born, hq.git_origin(repo)) == (False, "org/app")
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "one")
    else:
        source = target_repo(tmp_path / "source", "org/app")
        git(source, "config", "uploadpack.allowFilter", "true")
        subprocess.run(["git", "clone", "-q", *args, f"file://{source}", str(repo)], check=True)
        git(repo, "remote", "set-url", "origin", URL)
    for file in (repo / ".git" / "reftable").glob("*"):  # git waits on a pipe in place of either
        file.rename(tmp_path / "aside")
        os.mkfifo(file)
        with pytest.raises(identity.Broken, match="not a regular file"):
            identity.inspect(repo)
        (tmp_path / "aside").replace(file)
    assert (identity.inspect(repo).born, hq.git_origin(repo)) == (True, "org/app")
    shutil.rmtree(repo / ".git" / "objects")
    (repo / ".git" / "objects").mkdir()
    with pytest.raises(identity.Broken):  # and no fetch brings it back
        identity.inspect(repo)


def test_only_github_names_a_github_repo():  # row 2
    for url in (URL, "git@github.com:org/app", "ssh://git@github.com:22/org/app.git", "https://me:pw@github.com/Org/App/",
                "ssh+git://git@github.com/org/app", "ssh://git@ssh.github.com:443/org/app.git", "git+ssh://ssh.github.com/org/app",
                "git@ssh.github.com:org/app.git"):
        assert identity.github(url).casefold() == "org/app"
    for url in ("https://git.example.com/github.com/org/app.git", "https://notgithub.com/org/app", "/srv/github.com/org/app",
                "https://git.example.com/x@github.com:org/app", "https://ssh.github.com/org/app", "ssh://git@ssh.github.com:22/org/app",
                "git@xssh.github.com:org/app", "origin", None):
        assert identity.github(url) is None


def test_a_worktree_with_another_origin_than_its_main_checkout_is_refused(keyed, cli):  # row 2
    box, inst = keyed
    store, wt, gitdir = (box / "store.json").read_bytes(), box / "linked", inst / ".git/worktrees/linked/gitdir"
    url = git(inst, "remote", "get-url", "origin").strip()
    git(inst, "worktree", "add", "-q", str(wt))
    git(inst, "config", "extensions.worktreeConfig", "true")
    git(inst, "config", "--unset", "remote.origin.url")  # so no URL is common to both
    git(inst, "config", "--worktree", "remote.origin.url", url)
    git(wt, "config", "--worktree", "remote.origin.url", url)
    git(wt, "config", "--worktree", "--add", "remote.origin.url", "https://github.com/org/second.git")
    assert used(box, cli, wt) == {"F_KEY": sha("by-origin")}
    git(wt, "config", "--worktree", "--replace-all", "remote.origin.url", "https://github.com/org/other.git")
    refuses_all(box, cli, wt, store)
    git(wt, "config", "--worktree", "remote.origin.url", url)
    in_place(gitdir, os.mkfifo)
    refuses_all(box, cli, wt, store)
    # The main checkout's own part of the split config lost: hq inspects it, and gives it no key of its folder.
    (inst / ".git" / "config.worktree").unlink()
    assert cli(inst, "context", "demo#1").returncode == 0
    stops(cli(inst, *RUN_KEY), "no origin remote", ASK)
    assert vault_calls(box) == [] and (box / "store.json").read_bytes() == store


@pytest.mark.parametrize("mapped", [False, True])
def test_a_broken_checkout_never_passes_for_the_repo_around_it(box, cli, mapped):  # row 5
    inst = studio(box, "inst", "org/inst", "inst", repos=["org/demo", "org/inst"])
    demo = target_repo(box / "work" / "demo", "org/other")
    git(box / "work", "init", "-q", "-b", "main")
    git(box / "work", "remote", "add", "origin", "https://github.com/org/demo.git")
    if mapped:
        (inst / ".hq").mkdir()
        (inst / ".hq" / "repos.yml").write_text("org/demo: ../demo\n")
    (demo / ".git" / "HEAD").rename(box / "HEAD")
    for args in (("context", "org/demo#1"), ("instance", "--repo", str(demo))):
        stops(cli(inst, *args), "demo", "HEAD is missing")
    shutil.rmtree(demo)
    target_repo(demo, "org/demo")
    git(demo, "remote", "set-url", "origin", "https://github.com/org/demo/")
    (box / "work" / "aaa").mkdir()
    with locked(box / "work" / "aaa"):
        r = cli(inst, "context", "org/demo#1")
    assert r.returncode == 0 and f"checkout: {demo}\n" in r.stdout, r.stderr
    (inst / "sub" / "dir").mkdir(parents=True)
    assert cli(box, "instance", "--repo", str(inst / "sub" / "dir")).stdout == f"{inst}\n"
    git(inst, "remote", "set-url", "origin", "https://github.com/Org/Inst/")
    assert hq.own_repo(inst) == hq.git_origin(inst) == "org/inst"
    (inst / ".git" / "HEAD").unlink()
    for look in (hq.own_repo, hq.git_origin):
        with pytest.raises(identity.Broken):
            look(inst)
    assert hq.sibling_origin(inst) is None


def test_no_command_waits_on_a_pipe_in_another_checkout(box, quick):  # row 5
    host(box, hq=str(org_at(box, "hq-a", ["org/inst", "org/other"], "org/hq")))
    inst, other = studio(box, "inst", "org/inst", "inst", repos=["org/demo", "org/inst"]), studio(box, "other", "org/other", "other")
    demo, wt = target_repo(box / "work" / "demo", "org/demo"), box / "linked"
    git(inst, "worktree", "add", "-q", str(wt))
    for directory in ("agents", "harnesses"):
        shutil.copytree(REPO / directory, wt / directory)
    copy_roster(REPO / "roster.yml", wt / "roster.yml")
    assert quick(wt, "seats", "sync").returncode == 0

    def looks(at):
        """What each command says from the factory's linked worktree, and how many factories `org list` cannot find."""
        out = []
        for args in (("context", "org/demo#1"), ("instance", "--repo", str(at)), ("check", "seats"), ("org", "list")):
            r = quick(wt, *args)
            out.append("pipe" if r.returncode and "not a regular file" in r.stdout + r.stderr else r.returncode)
        return [*out, r.stdout.count("missing_checkout")]

    assert looks(demo) == looks(wt) == [0, 0, 0, 0, 0]
    for repo, at, want in ((demo, demo, ["pipe", "pipe", 0, 0, 0]), (other, demo, [0, 0, 0, 0, 1]),
                           (inst, wt, ["pipe", "pipe", "pipe", 0, 1])):
        file = repo / ".git" / "config"
        file.rename(box / "aside")
        os.mkfifo(file)
        assert looks(at) == want, repo
        (box / "aside").replace(file)


# ---------------------------------------------------------------- the confirmation

@pytest.fixture
def local(box, cli, monkeypatch):
    """HQ org/hq over the mapped factory org/app, a Git repo without a remote whose F_KEY and F_KEY2 hold values."""
    a = org_at(box, "hq-a", ["org/app"], "org/hq", jev=True, hosted_agents=True)
    app = studio(box, "app", "org/app", vault=["F_KEY", "F_KEY2"], repos=["org/demo"], jev=True, hosted_agents=True)
    git(app, "remote", "remove", "origin")
    target_repo(box / "work" / "demo", "org/demo")
    host(box, hq=str(a), paths={"org/app": str(app)})
    confirm_local(app)
    monkeypatch.setenv("TOOL_NAMES", '["HQ_KEY", "F_KEY", "F_KEY2", "R_KEY"]')
    for name in ("F_KEY", "F_KEY2"):
        assert cli(app, "vault", "set", name, stdin=f"value of {name}").returncode == 0
    vault_calls(box)
    return box, a, app


def used(box, cli, cwd, *names, flags=()):
    r = cli(cwd, *tool(*names or ("F_KEY",), flags=flags))
    assert r.returncode == 0, r.stderr
    return tool_got(box)


def tool_got(box):
    log = box / "tool.jsonl"
    got = json.loads(log.read_text())["seen"]
    log.unlink()
    vault_calls(box)
    return got


def refused(box, cli, cwd, *words):
    """A lookup, a store and a grant all stop with the command that helps, and nothing is read, stored, granted or ended."""
    before, confirmed = (box / "store.json").read_bytes(), held(box)
    for args in (RUN_KEY, ("vault", "set", "F_KEY"), ("conduct", "org/demo#1", "--conductor", str(box / "stub.py"))):
        r = cli(cwd, *args)
        stops(r, ASK, *words)
        assert "pw-zq" not in r.stderr
    assert vault_calls(box) == [] and (box / "store.json").read_bytes() == before and not (box / "tool.jsonl").exists()
    assert held(box) == confirmed and not (box / "stub.jsonl").exists() and not list(hq.vault.runs_dir(hq).glob("*"))
    assert not (box / "state/hq/worktrees").exists()


def test_one_confirmation_covers_each_name_and_worktree(local, cli):  # row 3
    box, _, app = local
    git(app, "worktree", "add", "-q", str(box / "linked"))
    for cwd in (app, box / "linked"):
        assert used(box, cli, cwd, "F_KEY", "F_KEY2") == {n: sha(f"value of {n}") for n in ("F_KEY", "F_KEY2")}
    (row,) = hq.checkouts.rows(hq)
    marker = app / ".git" / "hq-local-checkout"
    assert marker.stat().st_mode & 0o777 == hq.checkouts.state_file(hq).stat().st_mode & 0o777 == 0o600
    assert marker.read_text().strip() not in json.dumps(row) and row["path"] == str(app)
    git(app, "commit", "-q", "--allow-empty", "-m", "two")
    git(app, "checkout", "-q", "-b", "other")
    git(app, "gc", "-q")
    git(app, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")  # without a URL it is no remote
    app.rename(box / "away").rename(app)  # the same folder again
    assert used(box, cli, app)


def copied(app, aside):
    app.rename(aside)
    subprocess.run(["cp", "-a", str(aside), str(app)], check=True)


ENDS = {
    "a copy in its place": (copied, "it is a copy"),
    "a clone in its place": (lambda app, aside: (app.rename(aside), git(aside.parent, "clone", "-q", str(aside), str(app)),
                                                 git(app, "remote", "remove", "origin")), "gone or was replaced"),
    "its .git gone": (lambda app, aside: (app / ".git").rename(aside), "no Git repo"),
    **{f"a remote with the URL {url!r}": (lambda app, _, url=url: git(app, "config", "remote.origin.url", url),
                                          f"unrecognized origin {words}")
       for url, words in (("https://bob:pw-zq@git.example.com/x.git?t=pw-zq", "https://git.example.com/x.git,"),
                          ("origin", "origin,"), ("", ""))},
    "a remote rewritten to origin": (lambda app, _: (git(app, "config", "remote.origin.url", "gh:x"),
                                                     git(app, "config", "url.origin.insteadOf", "gh:x")), "unrecognized origin origin,"),
    "its token readable by others": (lambda app, _: (app / ".git/hq-local-checkout").chmod(0o644), "no origin remote"),
}


@pytest.mark.parametrize("change, words", ENDS.values(), ids=ENDS)
def test_a_confirmation_ends_with_the_checkout_it_was_for(local, cli, change, words):  # row 3
    box, _, app = local
    change(app, box / "aside")
    refused(box, cli, app, words)
    assert cli(app, "context", "org/demo#1").returncode == cli(app, "vault", "names").returncode == 0


def test_a_move_a_new_map_or_a_new_hq_ends_it_too(local, cli, monkeypatch):  # row 3
    box, _, app = local
    b = org_at(box, "hq b", ["org/app", "org/new"], "org/hq-b", jev=True, hosted_agents=True)
    by_flag = cli(app, "vault", "run", "--hq", str(b), "F_KEY", "--", sys.executable, "tool.py")
    monkeypatch.setenv("HQ_ORG", str(b))
    for r in (by_flag, cli(app, *RUN_KEY)):  # the command that helps names the HQ that was chosen
        stops(r, "its HQ changed", f"in a terminal: {ASK} --hq '{b}' {app}\n")
    monkeypatch.delenv("HQ_ORG")
    assert ask(box, "confirm app", "--hq", b, app).returncode == 0
    assert cli(app, "vault", "set", "--hq", str(b), "F_KEY", stdin="b").returncode == 0
    vault_calls(box)
    refused(box, cli, app, "its HQ changed", f"{ASK} {app}")
    host(box, hq=str(b), paths={"org/new": str(app)})
    refused(box, cli, app, "`paths:` names it otherwise")
    moved = app.rename(box / "work" / "moved")
    host(box, hq=str(b), paths={"org/app": str(moved)})
    refused(box, cli, moved, "confirmed in another folder", str(moved))


def test_only_a_value_or_grant_by_github_origin_ends_the_confirmation(local, cli, monkeypatch):  # row 3
    box, _, app = local
    folder, marker = hq.checkouts.state_file(hq).parent, app / ".git" / "hq-local-checkout"
    git(app, "remote", "add", "origin", URL)
    confirmed = held(box)
    assert cli(app, "context", "org/demo#1").returncode == cli(app, "vault", "names").returncode == 0
    stops(cli(app, "vault", "set", "F_KEY", stdin=""), "no value for F_KEY")
    with monkeypatch.context() as m:
        m.setattr(hq.vault, "BACKEND", "no-such-tool")
        for r in (cli(app, *RUN_KEY), cli(app, "vault", "set", "F_KEY")):
            stops(r, "not installed")
    with locked(folder, 0o500):  # the old confirmation cannot be taken away
        for r in (cli(app, *RUN_KEY), cli(app, "vault", "set", "F_KEY", stdin="x")):
            stops(r, str(folder))
        git(app, "remote", "remove", "origin")
        unasked(app, str(folder))
    assert vault_calls(box) == [] and held(box) == confirmed
    git(app, "remote", "add", "origin", URL)
    assert cli(app, "vault", "set", "F_KEY", stdin="by origin").returncode == 0
    assert hq.checkouts.rows(hq) == [] and not marker.exists()  # before a lookup, which ends it as well
    assert used(box, cli, app)
    git(app, "remote", "remove", "origin")
    marker.write_bytes(confirmed[marker][0])
    marker.chmod(0o600)
    refused(box, cli, app, "no origin remote")


def test_a_copy_with_a_github_origin_leaves_the_original_confirmed(local, cli):  # row 3
    box, _, app = local
    confirmed = held(box)
    copied(app, box / "aside")  # the copy is where the original was
    subprocess.run(["cp", "-a", str(app), str(box / "work" / "elsewhere")], check=True)
    for copy in (app, box / "work" / "elsewhere"):
        git(copy, "remote", "add", "origin", URL)
        assert cli(copy, "vault", "set", "F_KEY2", stdin="by a copy").returncode == 0 and used(box, cli, copy)
    shutil.rmtree(app)
    (box / "aside").rename(app)
    assert used(box, cli, app) and confirmed.items() <= held(box).items()


def test_a_hard_linked_copy_ends_only_its_own_confirmation(local, cli):  # #386 row 4
    """`cp -al` gives the copy the original's very token file. Neither an origin nor a confirmation there ends the original's."""
    box, _, app = local
    copy, confirmed = box / "work" / "linked-copy", held(box)
    subprocess.run(["cp", "-al", str(app), str(copy)], check=True)
    (copy / ".git/config").unlink()  # git replaces this file, never writes through the link
    shutil.copy(app / ".git/config", copy / ".git/config")
    confirm_local(copy)
    assert {r["path"] for r in hq.checkouts.rows(hq)} == {str(app), str(copy)} and used(box, cli, app)
    (copy / ".git/hq-local-checkout").unlink()
    os.link(app / ".git/hq-local-checkout", copy / ".git/hq-local-checkout")
    git(copy, "remote", "add", "origin", URL)
    assert cli(copy, "vault", "set", "F_KEY2", stdin="by a copy").returncode == 0
    [row] = hq.checkouts.rows(hq)
    marker = app / ".git/hq-local-checkout"
    assert row["path"] == str(app) and held(box)[marker] == confirmed[marker] and used(box, cli, app)


def test_a_plain_folder_that_becomes_a_github_repo_ends_its_own(local, cli):  # #386 row 4
    box, _, app = local
    (app / ".git").rename(box / "aside")
    confirm_local(app)
    marker = app / ".hq-local-checkout"
    assert marker.exists()
    (box / "aside").rename(app / ".git")
    git(app, "remote", "add", "origin", URL)
    assert cli(app, "vault", "set", "F_KEY", stdin="by origin").returncode == 0
    assert hq.checkouts.rows(hq) == [] and not marker.exists()


def test_a_folder_that_does_not_sync_changes_no_confirmation(local, cli, monkeypatch):  # #386 row 4
    """The new state file is in place when its folder's fsync fails, so hq says no change only once it put the old one back."""
    box, _, app = local
    confirmed, store = held(box), (box / "store.json").read_bytes()
    with monkeypatch.context() as m, fails(m, os, "fsync", errno.EIO, lambda fd: stat.S_ISDIR(os.fstat(fd).st_mode)):
        with pytest.raises(hq.HqError, match="Input/output error; hq kept the earlier state"):
            confirm_local(app)
        assert held(box) == confirmed and used(box, cli, app)
        git(app, "remote", "add", "origin", URL)
        for r in (cli(app, "vault", "set", "F_KEY", stdin="x"), cli(app, *RUN_KEY)):
            stops(r, "cannot end an earlier confirmation", "Input/output error; hq kept the earlier state")
        assert held(box) == confirmed and (box / "store.json").read_bytes() == store and vault_calls(box) == []
    assert used(box, cli, app) and hq.checkouts.rows(hq) == []


@pytest.mark.parametrize("make", [lambda f: f.write_text("{"), lambda f: f.write_text('{"checkouts": [{}]}'), dangling,
                                  os.mkfifo, lambda f: f.touch(0), lambda f: None])
def test_a_lost_or_damaged_state_file_confirms_nothing(local, cli, make):  # row 3
    box, _, app = local
    in_place(hq.checkouts.state_file(hq), make)
    stops(cli(app, *RUN_KEY), "confirm")
    if os.path.lexists(hq.checkouts.state_file(hq)):  # a person is told before they type
        unasked(app, "cannot be used")
    other = studio(box, "other", "org/other", vault=["F_KEY"])  # which never needed it
    assert cli(other, "vault", "set", "F_KEY", stdin="x").returncode == 0
    assert [c[0] for c in vault_calls(box)] == ["store"]


def test_an_unregistered_local_hq_is_confirmed_once_for_all_its_factories(box, cli):  # row 3
    """Its folder is part of every scope below it, though it names no entry itself."""
    a = org_at(box, "hq-a", ["org/app", "org/plain"], vault=[], jev=True, hosted_agents=True)
    app = studio(box, "app", "org/app", vault=["F_KEY"], repos=["org/demo"], repo_vaults={"org/demo": ["R_KEY"]})
    target_repo(box / "work" / "demo", "org/demo")
    mapped = studio(box, "plain", "org/plain", vault=["F_KEY"], repos=["org/demo"], jev=True, hosted_agents=True)
    shutil.rmtree(mapped / ".git")
    host(box, hq=str(a), paths={"org/plain": str(mapped)})
    (box / "store.json").write_text("{}")
    refused(box, cli, app, f"the HQ checkout at {a}", f"{ASK} {a}")
    confirm_local(a)
    for args in (("vault", "set", "F_KEY"), ("vault", "set", "R_KEY", "--repo", "org/demo")):
        assert cli(app, *args, stdin="v").returncode == 0
    assert used(box, cli, app, "F_KEY", "R_KEY", flags=("--repo", "org/demo")) == {"F_KEY": sha("v"), "R_KEY": sha("v")}
    refused(box, cli, mapped, f"the factory checkout at {mapped}", "no Git repo")
    confirm_local(mapped)
    assert cli(mapped, "vault", "set", "F_KEY", stdin="p").returncode == 0 and used(box, cli, mapped) == {"F_KEY": sha("p")}
    assert "F_KEY\tfactory\torg/plain" in launch(box, mapped, ("vault", "names"))[0]["results"][0]["stdout"]
    shutil.rmtree(hq.checkouts.state_file(hq).parent)
    register(box, a, "--id", hq.hosts.organizations(hq)[0]["id"], "--confirm-scope", str(a))
    assert used(box, cli, app) == {"F_KEY": sha("v")}  # a registered HQ keeps its scope by its own rules


def test_a_branch_of_a_local_hq_adds_no_vault_name(box, cli):  # row 3
    """The HQ is named by its linked worktree. Its names come from the folder that is its scope, for every command."""
    a = org_at(box, "hq-a", ["org/app"], jev=True, hosted_agents=True)
    app = studio(box, "app", "org/app", repos=["org/demo"], jev=True, hosted_agents=True)
    target_repo(box / "work" / "demo", "org/demo")
    git(a, "worktree", "add", "-q", str(box / "hq-w"))
    edit(box / "hq-w" / "org.yml", vault=["HQ_KEY", "MORE"])
    host(box, hq=str(box / "hq-w"))
    r = ask(box, "confirm hq-a", box / "hq-w")
    assert r.returncode == 0 and "vault names: HQ_KEY\n" in r.stderr, r.stderr
    assert cli(app, "vault", "set", "HQ_KEY", stdin="v").returncode == 0 and used(box, cli, app, "HQ_KEY") == {"HQ_KEY": sha("v")}
    for args in (("vault", "set", "MORE"), tool("MORE")):
        stops(cli(app, *args), "MORE is not")
    names = ("vault", "names", "--json")
    for text in (cli(app, *names).stdout, launch(box, app, names)[0]["results"][0]["stdout"]):
        assert [e["name"] for e in json.loads(text)["entries"]] == views.host_hq(hq)["vault"] == ["HQ_KEY"]
    git(a, "remote", "add", "origin", "https://github.com/org/hq.git")  # an HQ with a name of its own is read as before
    assert "MORE" in cli(app, "vault", "names").stdout and "MORE" in views.host_hq(hq)["vault"]


def test_confirmations_made_at_once_are_all_kept(tmp_path, box):  # row 3
    places = [studio(box, f"f{i}", f"org/f{i}") for i in range(6)]
    for path in places:
        shutil.rmtree(path / ".git")
    with ThreadPoolExecutor(len(places)) as pool:
        list(pool.map(confirm_local, places))
    assert all(hq.checkouts.confirmation(hq, hq.checkouts.subject(hq, p, {}))[0] for p in places)


def ask(cwd, answer, *args, change=lambda: None, env=None):
    """`hq vault confirm-local` at a terminal of its own: what it shows, then `answer`, with `change` made in between."""
    ours, theirs = pty.openpty()
    with subprocess.Popen([sys.executable, str(HQ), "vault", "confirm-local", *map(str, args)], cwd=cwd, stdin=theirs,
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env={**os.environ, **(env or {})}) as proc, \
            os.fdopen(ours, "wb", 0) as keys:  # closed first, which ends a command that still waits
        os.close(theirs)
        shown = ""
        while (c := proc.stderr.read(1)):
            shown += c
            if shown.endswith("to confirm: "):
                change()
                keys.write(f"{answer}\n".encode())
    return subprocess.CompletedProcess(proc.args, proc.returncode, "", shown)


def unasked(app, word):
    r = ask(app, f"confirm {app.name}")
    stops(r, word)
    assert "to confirm:" not in r.stderr


def test_a_person_confirms_at_a_terminal_and_nothing_else_does(box, cli, monkeypatch):  # row 3
    app = studio(box, "app", "org/app", vault=["F_KEY"], repo_vaults={"org/app": ["R_KEY"]})
    stops(ask(app, "confirm app"), "GitHub origin org/app", "nothing to confirm")
    git(app, "remote", "set-url", "origin", "https://git.example.com/other.git")
    git(app, "worktree", "add", "-q", str(box / "linked"))
    stops(cli(app, "vault", "confirm-local", stdin="confirm app\n"), "a person at a terminal")
    stops(ask(app, "confirm app", env={"HQ_VAULT_RUN": "0" * 32}), "a run cannot confirm")
    for answer in ("yes", "confirm", "confirm linked", ""):
        stops(ask(app, answer), "nothing was confirmed")
    changes = [lambda: git(app, "remote", "set-url", "origin", "https://bob:pw-zq@git.example.com/org/app.git"),
               lambda: git(app, "commit", "-q", "--allow-empty", "-m", "two"),
               lambda: edit(app / "hq.yml", vault=["F_KEY", "MORE"]), lambda: copied(app, box / "aside")]
    for change in changes:
        stops(ask(app, "confirm app", change=change), "changed while you looked")
        assert held(box) == {}
    (app / ".git" / "HEAD").rename(box / "HEAD")
    stops(ask(app, "confirm app"), "HEAD is missing")
    (box / "HEAD").rename(app / ".git" / "HEAD")
    stops(ask(box, "confirm x", box / "work"), "neither a factory nor an HQ")
    assert held(box) == {}
    r = ask(box, "confirm app", box / "linked")
    assert r.returncode == 0 and "pw-zq" not in r.stderr, r.stderr
    for words in (f"checkout: {app}\n", f"worktree: {box / 'linked'}\n", "https://git.example.com/org/app.git\n", "branch linked, commit ",
                  "paths: name: none", "standalone", "F_KEY, MORE, R_KEY", "ends the confirmation"):
        assert words in r.stderr, r.stderr
    assert cli(app, "vault", "set", "F_KEY", stdin="v").returncode == 0 and used(box, cli, app) == {"F_KEY": sha("v")}
    everything = b"".join(p.read_bytes() for p in (box / "state").rglob("*") if p.is_file())
    assert b"pw-zq" not in everything and (app / ".git/hq-local-checkout").read_bytes().strip() not in everything


# ---------------------------------------------------------------- one operation, one checkout

def test_vault_set_refuses_when_its_repo_or_only_commit_goes_away(box):  # row 4
    app = box / "work" / "app"
    app.mkdir(parents=True)
    (app / "hq.yml").write_text(yaml.safe_dump({"schema_version": 1, "name": "app", "vault": ["HQ_KEY"]}))
    git(app, "init", "-q", "-b", "main")
    confirm_local(app)
    assert paused_set(app, lambda: None).returncode == 0
    store, confirmed = (box / "store.json").read_bytes(), held(box)
    vault_calls(box)
    stops(paused_set(app, lambda: (app / ".git").rename(box / "aside")), "no Git repo", ASK)
    (box / "aside").rename(app / ".git")
    assert held(box) == confirmed
    git(app, "add", ".")
    git(app, "commit", "-qm", "one")
    git(app, "commit", "-q", "--allow-empty", "-m", "two")
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{app}", str(box / "work" / "shallow")], check=True)
    shallow = box / "work" / "shallow"
    git(shallow, "remote", "set-url", "origin", URL)
    stops(paused_set(shallow, (shallow / ".git/refs/heads/main").unlink), "changed while hq read its value")
    assert vault_calls(box) == [] and (box / "store.json").read_bytes() == store


def launch(box, app, *commands):
    (box / "vault-stub.py").write_text(STUB)
    r = hq_cmd("conduct", "org/demo#1", "--conductor", str(box / "vault-stub.py"), cwd=app,
               env={"STUB_VAULT": json.dumps(commands), "STUB_HQ": str(HQ)})
    assert r.returncode == 0, r.stderr
    return json.loads((box / "stub.jsonl").read_text().splitlines()[-1]), r


def test_a_run_uses_only_what_it_was_given_until_its_confirmation_ends(local, monkeypatch):  # rows 1 and 3
    box, _, app = local
    demo = box / "work" / "demo"
    shutil.copy(app / "tool.py", demo)
    git(demo, "add", ".")
    git(demo, "commit", "-qm", "tool")
    out, _ = launch(box, app, tool("F_KEY"))
    assert out["results"][0]["code"] == 0, out
    assert tool_got(box) == {"F_KEY": sha("value of F_KEY")}
    run = hq.vault.start_run(hq, demo, hq.vault.plan(hq, app, hq.org.enforce(hq, app), "org/demo"), hq.hosts.Undo())
    [record] = [json.loads(p.read_text()) for p in hq.vault.runs_dir(hq).glob("*.json")]
    assert [(r["role"], r["kind"], r.get("repo")) for r in record["checkouts"]] == [("hq", "origin", "org/hq"),
                                                                                    ("factory", "no_origin", None)]
    assert record["checkouts"][1]["binding"] == hq.checkouts.rows(hq)[0]["id"]
    assert (app / ".git/hq-local-checkout").read_text().strip() not in json.dumps(record) and "github.com" not in json.dumps(record)
    elsewhere = studio(box, "elsewhere", "org/elsewhere", vault=["F_KEY"])
    assert hq_cmd(*tool("F_KEY"), cwd=elsewhere, env=run).returncode == 0  # the folder it stands in decides nothing
    assert tool_got(box) == {"F_KEY": sha("value of F_KEY")}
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
    assert hq_cmd(*args, cwd=app).returncode == 0
    (box / "stub.jsonl").unlink()  # a control: without a change the run starts
    [context] = (box / "work/demo/.git").glob("worktrees/*/jflow/1/hq-context.json")
    before, confirmed = context.read_bytes(), sorted(held(box).values())
    for code, word in ((f"import subprocess; subprocess.run(['git', '-C', {str(app)!r}, 'remote', 'add', 'origin', {URL!r}])",
                          "changed while hq got the run ready"),
                         (f"os.path.exists({str(app / '.git')!r}) and os.rename({str(app / '.git')!r}, {str(box / 'aside')!r})", ASK)):
        change.write_text(code)
        stops(hq_cmd(*args, cwd=app), word)
        assert not (box / "stub.jsonl").exists() and context.read_bytes() == before and not list(hq.vault.runs_dir(hq).glob("*"))
        assert sorted(held(box).values()) == confirmed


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
    monkeypatch.setenv("PATH", str(ws / "bin"), prepend=os.pathsep)
    monkeypatch.setenv("FAKE_VAULT_STORE", str(ws / "store.json"))
    monkeypatch.setenv("FAKE_VAULT_CALLS", str(ws / "calls.jsonl"))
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
    assert vault_calls(ws) == []
