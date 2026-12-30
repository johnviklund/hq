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
from dataclasses import dataclass, field
from pathlib import Path

try:
    from .settings import HqError
except ImportError:  # brain.py run as a script put this folder on sys.path
    from settings import HqError

GIT_WAIT = 30  # seconds for one git call
SMALL = 1 << 20  # bytes hq reads of a file; git looks for the includes of a larger config
ORIGIN, NO_GIT, NO_ORIGIN, OTHER_ORIGIN = "origin", "no_git", "no_origin", "other_origin"
# Only a URL whose host is github.com. A folder of that name in another host's path is another repo.
GITHUB_RE = re.compile(r"^(?:(?:https?|git|(?:git\+)?ssh)://(?:[^/]*@)?(?:www\.)?github\.com(?::\d*)?/+"
                       r"|(?:[^/@:]+@)?github\.com:/*)([\w.-]+/[\w.-]+?)(?:\.git)?/*$", re.IGNORECASE)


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
    store: Path | None = None  # what belongs to this checkout alone: the git folder its worktrees share, else the folder
    born: bool = False  # HEAD names a commit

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


def _check_branch(top: Path, own: Path, common: Path, head: bytes) -> None:
    """git opens the packed refs and the branch that HEAD names for the remote's sake too."""
    if _there(top, common / "packed-refs"):
        _read(top, common / "packed-refs")
    for _ in range(5):  # git follows no longer chain of names
        ref = os.fsdecode(head[len(b"ref:"):].strip()) if head.startswith(b"ref:") else ""
        file = next((base / ref for base in (own, common) if ref and _there(top, base / ref)), None)
        if file is None or os.path.isdir(file):
            return
        head = _read(top, file)


def check_files(path: Path) -> tuple[Path, Path, bytes, set] | None:
    """Everything git opens to learn a checkout's remote is a regular file hq may read. Returns (own git folder, shared one,
    HEAD, includes to look at again), None without `.git`. git is only started on a config file that holds an include."""
    dirs = layout(path)
    if dirs is None:
        return None
    own, common = dirs
    head, later, seen = _read(path, own / "HEAD"), set(), set()
    _check_branch(path, own, common, head)

    def scan(file: Path, counts: bool) -> None:
        """`counts`: git surely reads this file, as it does not for the target of an includeIf that does not apply."""
        if file in seen:
            return
        seen.add(file)
        text = _read(path, file)
        if len(text) < SMALL and b"include" not in text.lower():
            return
        # from outside the repo, since git reads the config of the one it stands in, and that one's includes
        code, out = run_git(path, "config", "--file", str(file), "--no-includes", "--type=path", "--null",
                            "--get-regexp", r"^include(if\..*)?\.path$", checked=True, cwd="/")
        if code not in (0, 1):
            raise Broken(path, f"{_label(file)} is not a valid config file")
        for entry in filter(None, out.split("\0")):
            key, _, value = entry.partition("\n")
            target = Path(os.path.normpath(file.parent / value))
            if key.startswith("include."):
                if counts:
                    scan(target, True)
                    continue
                if not _there(path, target):
                    later.add((file, target))
                    continue
            try:
                if _there(path, target):
                    scan(target, False)
            except Broken:
                if os.path.exists(target) and not os.access(target, os.R_OK) and os.path.isfile(target):
                    continue  # git stops on it by itself when the condition applies
                raise

    scan(common / "config", True)
    if _there(path, own / "config.worktree"):
        scan(own / "config.worktree", True)
    return own, common, head, later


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


def _listed(path: Path) -> list[tuple[str, str]]:
    """(the file it comes from, key) for each setting git uses here."""
    code, out = run_git(path, "config", "--list", "--null", "--name-only", "--show-origin", "--includes", checked=True)
    if code:
        raise Broken(path, "git cannot read its config")
    parts = out.rstrip("\0").split("\0") if out else []
    return list(zip(parts[::2], parts[1::2]))


def _remote(path: Path, later: set) -> str | None:
    """The fetch URL git selects for origin, None when there is no origin."""
    keys = None
    if later:  # what an includeIf brings in counts only when git read it
        keys = _listed(path)
        used = {os.path.realpath(path / o[len("file:"):]) for o, _ in keys if o.startswith("file:")}
        for file, target in sorted(later):
            if os.path.realpath(file) in used:
                raise Broken(path, f"{_label(target)}, which include.path names, is missing")
    code, url = run_git(path, "remote", "get-url", "origin", checked=True)
    if code == 0 and url and url != "origin":  # a remote without a URL gives its own name
        return url
    if any(key.startswith("remote.origin.") for _, key in (_listed(path) if keys is None else keys)) and code:
        raise Broken(path, "git cannot read its origin remote")
    return None


def _born(path: Path, own: Path, common: Path, head: bytes) -> bool:
    """Whether HEAD names a commit git can read. Without one, the branch must be truly absent: git also calls it absent when
    its file or a folder above it is broken."""
    symbolic = head.startswith(b"ref:") or os.path.islink(own / "HEAD")
    if run_git(path, "cat-file", "commit", "HEAD", checked=True)[0] == 0:
        if not symbolic and run_git(path, "for-each-ref", "--format=%(refname)", checked=True)[0]:
            raise Broken(path, "git cannot read its branches")
        return True
    code, ref = run_git(path, "symbolic-ref", "--quiet", "HEAD", checked=True)
    if code or run_git(path, "rev-parse", "--verify", "--quiet", "HEAD", checked=True)[0] != 1:
        raise Broken(path, "git cannot read the commit that HEAD names")
    if not os.path.isdir(common / "reftable"):
        for base in dict.fromkeys((own, common)):
            for up in reversed((base / ref).relative_to(base).parents):
                if _there(path, base / up) and not os.path.isdir(base / up):
                    raise Broken(path, f"{_label(base / up)} is not a folder")
            if _there(path, base / ref):
                raise Broken(path, f"{_label(base / ref)} is there, but names no commit that git can read")
    if run_git(path, "for-each-ref", "--format=%(refname)", checked=True)[0]:
        raise Broken(path, "git cannot read its branches")
    return False


def origin_url(path: Path) -> str | None:
    """The remote alone, for a look at many folders: `inspect` the one that is chosen."""
    found = check_files(path)
    return _remote(path, found[3]) if found else None


def github(url: str | None) -> str | None:
    """The owner/name of a GitHub URL, as written."""
    m = GITHUB_RE.match(url or "")
    return m[1] if m else None


def inspect(path: Path) -> Identity:
    """What the checkout at `path` is, or Broken. A linked worktree must have its main checkout's origin."""
    path = Path(os.path.realpath(path))
    found = check_files(path)
    if found is None:
        try:
            os.listdir(path)
        except OSError as e:
            raise Broken(path, f"the folder: {e.strerror}") from None
        return Identity(path, path, NO_GIT, store=path)
    own, common, head, later = found
    url = _remote(path, later)
    name = github(url)
    kind = ORIGIN if name else OTHER_ORIGIN if url else NO_ORIGIN
    here = Identity(path, main_of(path), kind, name, url, common, _born(path, own, common, head))
    if here.linked:
        try:
            main = inspect(here.main)
        except Broken as e:
            raise Broken(path, f"its main checkout at {here.main}: {e.cause}") from None
        if (main.kind, main.repo) != (kind, here.repo) or (kind == OTHER_ORIGIN and main.url != url):
            raise Broken(path, f"this linked worktree and its main checkout at {here.main} have different origin remotes")
    return here
