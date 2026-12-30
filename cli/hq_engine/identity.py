"""Which repo a checkout is (#375): the one reading behind every choice of a checkout, an HQ's rules or a credential.

`inspect` gives one of two answers. Either the checkout is readable, and is a GitHub repo, a repo with another remote or
none, or a plain folder. Or `Broken` is raised, and nothing may take the folder for one without a repo or a remote.

git reads its own config here, so includes, `insteadOf` and per-worktree settings count as git counts them. But git
passes over a missing `include.path`, a dangling `config.worktree` and a branch file that is a broken link, looks in the
folder above when `.git` is damaged, and waits for ever on a pipe. So hq looks at those files itself before git runs."""
from __future__ import annotations

import os
import re
import stat
import subprocess
from dataclasses import dataclass, field, replace
from pathlib import Path

try:
    from .settings import HqError
except ImportError:  # brain.py run as a script put this folder on sys.path
    from settings import HqError

GIT_WAIT = 30  # seconds for one git call
SMALL = 1 << 20  # bytes hq reads of a file; git looks for the includes of a larger config
ORIGIN, NO_GIT, NO_ORIGIN, OTHER_ORIGIN = "origin", "no_git", "no_origin", "other_origin"
UNBORN = b"ref: refs/heads/.invalid"  # what HEAD's file holds in a repo that keeps its branches in tables
INCLUDE_RE = re.compile(r"include(if\..*)?\.path\n")  # an entry of `git config --null` that names a file
# Only a URL whose host is github.com, or GitHub's own for SSH through a firewall. A folder of that name in another host's
# path is another repo.
GITHUB_RE = re.compile(r"^(?:(?:https?|git|(?:git\+)?ssh|ssh\+git)://(?:[^/]*@)?(?:www\.)?github\.com(?::\d*)?/+"
                       r"|(?:(?:git\+)?ssh|ssh\+git)://(?:[^/]*@)?ssh\.github\.com(?::443)?/+"
                       r"|(?:[^/@:]+@)?(?:ssh\.)?github\.com:/*)([\w.-]+/[\w.-]+?)(?:\.git)?/*$", re.IGNORECASE)


class Broken(HqError):
    """A checkout whose repo hq cannot tell. `cause` says why in a few words, with no remote in it."""

    def __init__(self, path: Path, cause: str):
        super().__init__(f"git cannot read the repo at {path}, so hq cannot tell whose it is: {cause}; run "
                         f"`git -C {path} status` to see more")
        self.path, self.cause = path, cause


@dataclass(frozen=True)
class Identity:
    path: Path  # the checkout that was asked for
    main: Path  # its main checkout, the same folder unless it is a linked worktree
    kind: str
    name: str | None = None  # a GitHub origin's owner/name as written
    url: str | None = field(default=None, repr=False)  # the fetch URL git selects; it may hold a credential: never print it
    born: bool = False  # HEAD names a commit; `glance` does not look
    holder: Path | None = field(default=None, repr=False, compare=False)  # the file that holds that commit's id, if one must

    @property
    def repo(self) -> str | None:
        return self.name.casefold() if self.name else None

    @property
    def linked(self) -> bool:
        return self.main != self.path


# ---------------------------------------------------------------- the files

def _label(file: Path) -> str:
    return "/".join(file.parts[file.parts.index(".git"):]) if ".git" in file.parts else str(file)


def _read(top: Path, file: Path) -> bytes:
    """A regular file's bytes. Never waits on a pipe, and any other fault is Broken."""
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise Broken(top, f"{_label(file)} is {'a link to nothing' if os.path.islink(file) else 'missing'}") from None
    except OSError as e:
        raise Broken(top, f"{_label(file)}: {e.strerror}") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Broken(top, f"{_label(file)} is not a regular file")
        with os.fdopen(os.dup(fd), "rb") as f:
            return f.read(SMALL)
    except OSError as e:
        raise Broken(top, f"{_label(file)}: {e.strerror}") from None
    finally:
        os.close(fd)


def _there(top: Path, file: Path) -> bool:
    """Whether something has this name, a broken link included. A folder hq may not search is Broken, not an absence."""
    try:
        os.lstat(file)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as e:
        raise Broken(top, f"{_label(file)}: {e.strerror}") from None
    return True


def _pointer(top: Path, file: Path, base: Path, prefix: bytes = b"") -> Path:
    text = _read(top, file).rstrip(b"\r\n")
    if not text.startswith(prefix) or len(text) == len(prefix) or b"\0" in text:
        raise Broken(top, f"{_label(file)} does not name a git folder")
    return Path(os.path.realpath(base / os.fsdecode(text[len(prefix):])))


def layout(path: Path) -> tuple[Path, Path] | None:
    """(a checkout's own git folder, the one its worktrees share), from the files alone; None without `.git`."""
    dot = path / ".git"
    if not _there(path, dot):
        return None
    try:
        folder = stat.S_ISDIR(os.stat(dot).st_mode)
    except OSError as e:
        raise Broken(path, f".git is {'a link to nothing' if isinstance(e, FileNotFoundError) else e.strerror}") from None
    own = Path(os.path.realpath(dot)) if folder else _pointer(path, dot, path, b"gitdir: ")
    common = _pointer(path, own / "commondir", own) if _there(path, own / "commondir") else own
    return own, common


def main_of(path: Path) -> Path:
    """The main checkout of a linked worktree, else the path itself, also for a worktree of a bare repo or submodule."""
    dirs = layout(path)
    if dirs and dirs[0] != dirs[1] and dirs[1].name == ".git" and os.path.isdir(dirs[1]):
        return dirs[1].parent
    return path


def top_of(path: Path) -> Path | None:
    """The nearest folder at or above `path` with a `.git`, broken or not, so a damaged one never leads to the next repo up."""
    path = Path(os.path.realpath(path))
    return next((p for p in (path, *path.parents) if _there(p, p / ".git")), None)


def _check_branch(top: Path, own: Path, common: Path) -> Path | None:
    """The file that holds the id of HEAD's commit: HEAD itself, or its branch's own file. None when the branch has none, so
    it is packed, in a table or without commits. git takes a branch behind a broken folder for one of those, and waits on a
    pipe in any of these places, also when it reads no more than the remote."""
    if _there(top, common / "packed-refs"):
        _read(top, common / "packed-refs")
    bases = dict.fromkeys((own, common))
    for tables in (base / "reftable" for base in bases):
        if _there(top, tables / "tables.list"):
            for name in _read(top, tables / "tables.list").split():
                if _there(top, tables / os.fsdecode(name)):  # git may have merged it into another one meanwhile
                    _read(top, tables / os.fsdecode(name))
    holder = own / "HEAD"
    for _ in range(5):  # git follows no longer chain of names
        head = _read(top, holder)
        if head.strip() == UNBORN:
            return None
        ref = os.fsdecode(head[len(b"ref:"):].strip()) if head.startswith(b"ref:") else ""
        for up in (base / up for base in bases for up in reversed(Path(ref or "refs/heads/any").parents)):
            if _there(top, up) and not os.path.isdir(up):
                raise Broken(top, f"{_label(up)} is not a folder")
        if not ref:
            break
        holder = next((base / ref for base in bases if _there(top, base / ref)), None)
        if holder is None:
            break
    return holder


def check_files(path: Path) -> tuple[Path | None, set] | None:
    """Everything git opens to learn a checkout's remote and branch is a regular file hq may read. Returns (_check_branch's
    file, includes to look at again), None without `.git`. git is only started on a config file that holds an include."""
    dirs = layout(path)
    if dirs is None:
        return None
    own, common = dirs
    if own != common and _there(path, own / "gitdir"):
        _read(path, own / "gitdir")
    holder, later, seen = _check_branch(path, own, common), set(), set()

    def scan(file: Path, counts: bool) -> None:
        """`counts`: git surely reads this file, as it does not for the target of an includeIf that does not apply."""
        place = os.path.realpath(file), os.path.realpath(file.parent)  # what it includes is looked up from its folder
        if place in seen:
            return
        seen.add(place)
        text = _read(path, file)
        if len(text) < SMALL and b"include" not in text.lower():
            return
        # from outside the repo, since git reads the config of the one it stands in, and that one's includes
        code, out = run_git(path, "config", "--file", str(file), "--no-includes", "--type=path", "--null",
                            "--get-regexp", r"^include(if\..*)?\.path$", checked=True, cwd="/")
        if code not in (0, 1):
            if counts:
                raise Broken(path, f"{_label(file)} is not a valid config file")
            # when its condition applies git opens each include above the mistake first, and --list names those
            out = run_git(path, "config", "--file", str(file), "--no-includes", "--null", "--list", checked=True, cwd="/")[1]
        for entry in filter(INCLUDE_RE.match, out.split("\0")):
            key, _, value = entry.partition("\n")
            target = file.parent / os.path.expanduser(value)  # `..` after a link leads where git goes
            always = key.startswith("include.")
            if always and counts:
                scan(target, True)
            elif not _there(path, target):
                if always:
                    later.add((file, target))
            elif not os.path.isfile(target) or os.access(target, os.R_OK):
                scan(target, False)  # else git stops on it by itself when the condition applies

    scan(common / "config", True)
    if _there(path, own / "config.worktree"):
        scan(own / "config.worktree", True)
    return holder, later


# ---------------------------------------------------------------- git

def run_git(path: Path, *args: str, checked: bool = False, cwd: str | None = None) -> tuple[int, str]:
    """git's exit code and output in `path`, 128 for a checkout whose files hq would not hand to git. A caller's GIT_DIR and
    replace refs cannot change the answer, nor can a repo in a folder above, nor does a missing object start a fetch."""
    if not checked:
        try:
            check_files(path)
        except Broken:
            return 128, ""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")}
    env.update(GIT_CEILING_DIRECTORIES=os.path.dirname(os.path.realpath(path)), GIT_NO_LAZY_FETCH="1")
    try:
        out = subprocess.run(["git", "--no-replace-objects", "-C", cwd or str(path), *args], capture_output=True, env=env,
                             timeout=GIT_WAIT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        if checked:
            raise Broken(path, f"git gave no answer in {GIT_WAIT} seconds") from None
        return 128, ""
    return out.returncode, out.stdout.decode("utf-8", "surrogateescape").strip("\n")


def _remote(path: Path, later: set) -> str | None:
    """The fetch URL git selects for origin, None when git's settings give origin none. git itself then answers `origin`, as
    it does for an empty URL and for one that says so."""
    code, out = run_git(path, "config", "--list", "--null", "--show-origin", "--includes", checked=True)
    if code:
        raise Broken(path, "git cannot read its config")
    parts = out.split("\0")
    used = {os.path.realpath(path / o[len("file:"):]) for o in parts[:-1:2] if o.startswith("file:")}
    for file, target in sorted(later):  # what an includeIf brings in counts only when git read it
        if os.path.realpath(file) in used:
            raise Broken(path, f"{_label(target)}, which include.path names, is missing")
    settings = [entry.partition("\n")[::2] for entry in parts[1::2]]
    urls = [value for key, value in settings if key == "remote.origin.url"]
    if not urls or (len(urls) == 1 and urls[0] and not any(key.endswith(".insteadof") for key, _ in settings)):
        return urls[0] if urls else None
    code, url = run_git(path, "ls-remote", "--get-url", "origin", checked=True)  # reads the settings alone
    if code:
        raise Broken(path, "git cannot read its origin remote")
    return url


def _born(path: Path, holder: Path | None) -> bool:
    """Whether HEAD names a commit git can read. Without one, the branch must be truly absent."""
    if run_git(path, "cat-file", "commit", "HEAD", checked=True)[0] == 0:
        if holder and holder.name == "HEAD" and run_git(path, "for-each-ref", "--format=%(refname)", checked=True)[0]:
            raise Broken(path, "git cannot read its branches")
        return True
    if holder:
        raise Broken(path, f"{_label(holder)} is there, but names no commit that git can read")
    if run_git(path, "symbolic-ref", "--quiet", "HEAD", checked=True)[0] or \
            run_git(path, "rev-parse", "--verify", "--quiet", "HEAD", checked=True)[0] != 1:
        raise Broken(path, "git cannot read the commit that HEAD names")
    if run_git(path, "for-each-ref", "--format=%(refname)", checked=True)[0]:
        raise Broken(path, "git cannot read its branches")
    return False


def github(url: str | None) -> str | None:
    """The owner/name of a GitHub URL, as written."""
    m = GITHUB_RE.match(url or "")
    return m[1] if m else None


def glance(path: Path) -> Identity:
    """The checkout's files and remote alone, for a look at many folders: give it to `inspect` for the one that is chosen."""
    path = Path(os.path.realpath(path))
    found = check_files(path)
    if found is None:
        try:
            os.listdir(path)
        except OSError as e:
            raise Broken(path, f"the folder: {e.strerror}") from None
        return Identity(path, path, NO_GIT)
    url = _remote(path, found[1])
    name = github(url)
    return Identity(path, main_of(path), ORIGIN if name else NO_ORIGIN if url is None else OTHER_ORIGIN, name, url,
                    holder=found[0])


def inspect(path: Path, seen: Identity | None = None) -> Identity:
    """What the checkout at `path` is, or Broken. A linked worktree must have its main checkout's origin. `seen` is what
    `glance` just gave for it."""
    here = seen or glance(path)
    if here.kind == NO_GIT:
        return here
    here = replace(here, born=_born(here.path, here.holder))
    if here.linked:
        try:
            main = inspect(here.main)
        except Broken as e:
            raise Broken(here.path, f"its main checkout at {here.main}: {e.cause}") from None
        if (main.kind, main.repo) != (here.kind, here.repo) or (here.kind == OTHER_ORIGIN and main.url != here.url):
            raise Broken(here.path, f"this linked worktree and its main checkout at {here.main} have different origin remotes")
    return here
