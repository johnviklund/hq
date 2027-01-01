"""Local checkouts and the vault (#375): a checkout without a GitHub origin keeps its credentials under its folder's path,
and a path says nothing about what is in the folder. So a person looks at it once and confirms it, with
`hq vault confirm-local`, before hq reads, stores or grants a value for it.

The confirmation is a random token in a file beside the checkout's data, and a row in hq's state folder that holds the
token's digest and what was confirmed. It holds only for that very file in that very folder: a copy, a restored backup, a
move or another remote ends it. A checkout that gets a GitHub origin loses its row just before that origin gives a value or
a grant, so taking the origin away again brings nothing back. Looking alone changes nothing. Only the vault asks. Everything else in hq works without a confirmation."""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shlex
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from hq_engine import identity

if TYPE_CHECKING:
    from types import ModuleType

STATE_FILE = "checkouts.json"
MARKER = "hq-local-checkout"
ROW = {"id": str, "token": str, "path": str, "kind": str, "remote": (str, type(None)), "map": (str, type(None)),
       "owner": (str, type(None)), "inodes": list, "at": str}
KINDS = {identity.NO_GIT: "a plain folder, no Git repo", identity.NO_ORIGIN: "a Git repo with no origin remote",
         identity.OTHER_ORIGIN: "a Git repo whose origin is not on GitHub"}
HQ_OWNER = "hq"  # the owner of a checkout that is an HQ and no factory
ENDS = ("moving, copying, replacing or restoring the folder, a new or changed origin remote, adding or removing its Git "
        "repo, another entry for it under `paths:`, or another HQ")


@dataclass(frozen=True)
class Subject:
    """A checkout and what else a confirmation holds it to: its name under `paths:` and the HQ that owns it."""
    found: identity.Identity
    map: str | None
    owner: str | None


def subject(h: ModuleType, path: Path, host: dict, explicit: str | None = None, hq: dict | bool | None = False) -> Subject:
    """`hq` is org.resolve's answer when the caller has it, False to ask."""
    found = identity.inspect(path)
    if not h.present(found.main / "hq.yml"):
        return Subject(found, None, HQ_OWNER)
    if hq is False:
        hq = h.org.resolve(h, found.main, explicit, host=host)
    owner = (hq["id"] or hq["repo"] or str(h.main_checkout(hq["path"]))) if hq else None
    return Subject(found, next(iter(h.org.mapped(h, found, host)), None), owner)


def printable(text: str) -> str:
    return "".join(c if c.isprintable() else "?" for c in text)


def shown_url(h: ModuleType, url: str) -> str:
    """A remote without its user, password and query. Whatever stands before the last @ may be a password."""
    scheme, sep, rest = url.partition("://")
    rest = re.split(r"[?#]", rest if sep else url)[0].rpartition("@")[2]
    return h.redact(printable(f"{scheme}://{rest}" if sep else rest))


def state(h: ModuleType, found: identity.Identity) -> str:
    return {identity.NO_GIT: "no Git repo", identity.NO_ORIGIN: "no origin remote"}.get(
        found.kind) or f"unrecognized origin {shown_url(h, found.url or '')}"


# ---------------------------------------------------------------- the token and the row

def state_file(h: ModuleType) -> Path:
    return h.state_home() / "vault" / STATE_FILE


@contextlib.contextmanager
def lock(h: ModuleType):
    """One writer of the rows at a time, across processes. A reader who takes it too sees no launch's undecided rows."""
    folder = state_file(h).parent
    try:
        fd = h.hosts.lock_folder(folder, 0o700)
    except OSError as e:
        raise h.HqError(f"cannot use hq's state folder {folder}: {e.strerror}") from None
    try:
        yield
    finally:
        os.close(fd)


def _own_file(file: Path) -> tuple[bytes, int] | None:
    """(bytes, inode) of a regular file that only this user can open; None when nothing has the name. Raises OSError or
    ValueError for anything else in its place."""
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise ValueError("it is not a file that only you can open")
        return f.read(), st.st_ino


def rows(h: ModuleType) -> list[dict]:
    """Every confirmation on this host. A state file that is there and cannot be used stops."""
    file = state_file(h)
    try:
        got = _own_file(file)
        data = json.loads(got[0]) if got else {"checkouts": []}
        found = data["checkouts"]
        if not isinstance(found, list) or not all(isinstance(r, dict) and all(isinstance(r.get(k), t) for k, t in ROW.items())
                                                  for r in found):
            raise ValueError("it does not hold what hq writes")
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
        why = e.strerror if isinstance(e, OSError) else "it is damaged or not a file that only you can open"
        raise h.HqError(f"{file}, which holds your confirmations of local checkouts, cannot be used: {why}. Repair it, or "
                        "move it away and confirm each local checkout again") from None
    return found


def save(h: ModuleType, kept: list[dict]) -> None:
    """Under `lock` and an Undo that keeps the state file, which gives the earlier rows back when this or a later step fails."""
    h.hosts.write_text(state_file(h), json.dumps({"schema_version": 1, "checkouts": kept}, indent=2) + "\n")


def digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8", "surrogateescape")).hexdigest()


def token(file: Path) -> tuple[str, int] | None:
    """(the token in a checkout's file, the file's inode), None when hq cannot use the file."""
    try:
        got = _own_file(file)
        return (got[0].decode("ascii").strip(), got[1]) if got else None
    except (OSError, ValueError):
        return None


def place(main: Path) -> tuple[Path, tuple[str, int] | None, list[int]]:
    """(the file for a checkout's token, the token there, the inodes of the checkout's folder and of the file's). The file
    is in the git folder that all worktrees share, else in the plain folder itself. No device number: btrfs gives another one
    after each mount."""
    dirs = identity.layout(main)
    file = dirs[1] / MARKER if dirs else main / f".{MARKER}"
    return file, token(file), [os.stat(main).st_ino, os.stat(file.parent).st_ino]


def holds(row: dict, have: tuple[str, int] | None, folders: list[int]) -> bool:
    """Whether the row is about this very token file, in the checkout's own folder or Git folder. A copy has the token too,
    but another inode, and a hard-linked copy has the same file in other folders."""
    return bool(have) and [row["token"], *row["inodes"][2:]] == [digest(have[0]), have[1]] and any(
        a == b for a, b in zip(row["inodes"], folders))


def facts(sub: Subject, secret: str) -> dict:
    """What a row pins besides the files. The remote's digest is made with the token, so the row alone lets nobody test a
    guess of a password in it."""
    found = sub.found
    return {"path": str(found.main), "kind": found.kind, "remote": None if found.url is None else digest(secret, found.url),
            "map": sub.map, "owner": sub.owner}


def confirmation(h: ModuleType, sub: Subject) -> tuple[dict | None, str]:
    """(the row that confirms this checkout, ''), or (None, why it has none)."""
    known, (_, have, folders) = rows(h), place(sub.found.main)
    here = next((r for r in known if r["path"] == str(sub.found.main)), None)
    row = next((r for r in known if have and r["token"] == digest(have[0])), None)
    if row is None:
        return None, "; its confirmation file is gone or was replaced since you confirmed it" if here else ""
    want = facts(sub, have[0])
    changed = {"path": "it was confirmed in another folder", "kind": "it had another kind of repo when you confirmed it",
               "remote": "its remote changed since you confirmed it", "map": "`paths:` names it otherwise since you confirmed it",
               "owner": "its HQ changed since you confirmed it"}
    why = next((text for key, text in changed.items() if row[key] != want[key]), None)
    if not why and row["inodes"] != [*folders, have[1]]:
        why = "it is a copy, or was replaced since you confirmed it"
    return (None, f"; {why}") if why else (row, "")


def remember(h: ModuleType, sub: Subject) -> dict:
    """Confirm the checkout as it is now, under `lock`. Its earlier confirmation ends."""
    (file, old, folders), secret = place(sub.found.main), secrets.token_hex(32)
    kept = [r for r in rows(h) if r["path"] != str(sub.found.main) and not holds(r, old, folders)]
    with h.hosts.undoing(f"confirm {sub.found.main}") as undo:
        undo.keep(state_file(h), file)
        with h.hosts.replacing(file, f"{secret}\n".encode()) as inode:
            row = {"id": secrets.token_hex(8), "token": digest(secret), **facts(sub, secret), "inodes": [*folders, inode],
                   "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
            save(h, [*kept, row])
    return row


@contextlib.contextmanager
def retiring(h: ModuleType, refs: list[dict]):
    """End any confirmation that a checkout with a GitHub origin had without one, for good once the body has worked, or stop.
    When the body fails, the confirmation is as it was. `refs` is `verified`'s answer. This is the last step before a value
    is read or stored or a run starts, once nothing else can refuse it. No row can change from the first look to the end."""
    mains = {Path(r["path"]): r["repo"] for r in refs if r.get("repo")}
    places = {main: place(main) for main in mains}
    files = {f: both for main, (file, _, both) in places.items() for f in (file, main / f".{MARKER}")}  # the second from when it was a plain folder
    folders = [[str(main), both[0]] for main, (_, _, both) in places.items()]

    def ends(known: list[dict]) -> list[dict]:
        """The rows of these very folders and token files, never those of a folder that one is a copy of."""
        tokens = [(token(f), both) for f, both in files.items()]
        return [r for r in known if [r["path"], *r["inodes"][:1]] in folders or any(holds(r, *t) for t in tokens)]

    with contextlib.ExitStack() as held:
        gone = []
        try:
            if mains:
                held.enter_context(lock(h))
                gone = ends(rows(h))
        except h.HqError:
            if any(os.path.lexists(f) for f in files):
                raise  # else none of them ever was a confirmed checkout, so another one's trouble is not theirs
        if not gone:
            yield
            return
        for main, repo in mains.items():
            if identity.inspect(main).repo != repo:
                raise h.HqError(f"the origin of {main} changed while hq looked at it; run the command again")
        with h.hosts.undoing("end an earlier confirmation") as undo:
            undo.keep(state_file(h))
            save(h, [r for r in rows(h) if r not in gone])
            yield
        for file in files:
            with contextlib.suppress(OSError):  # its row is gone, so the file alone confirms nothing
                file.unlink()


def retire(h: ModuleType, refs: list[dict]) -> None:
    with retiring(h, refs):
        pass


# ---------------------------------------------------------------- what the vault asks

def ref(h: ModuleType, role: str, sub: Subject, explicit: str | None) -> dict:
    """How hq knows this checkout, for a run's record: no remote and no token. Stops when nobody confirmed a local one."""
    found = sub.found
    out = {"role": role, "kind": found.kind, "path": str(found.main)}
    if found.repo:
        return {**out, "repo": found.repo}
    row, why = confirmation(h, sub)
    if row is None:
        what, (chosen, _) = "HQ" if role == "hq" else "factory", h.org.host_hq(h, explicit, {})  # --hq or $HQ_ORG
        words = ["hq", "vault", "confirm-local", *(["--hq", str(chosen)] if chosen else []), str(found.main)]
        raise h.HqError(f"the {what} checkout at {printable(str(found.main))} has {state(h, found)}, so hq cannot tell whether it is the one "
                        f"its vault entries belong to{why}. Look at it, then confirm it once in a terminal: "
                        f"{' '.join(map(shlex.quote, words))}")
    return {**out, "binding": row["id"]}


def verified(h: ModuleType, root: Path, hq: dict | None, sc: dict, explicit: str | None = None) -> list[dict]:
    """The refs of each checkout whose folder or origin decides a scope: an HQ that is not registered, then the factory.
    `sc` is the vault scope worked out before; it must still be the one these checkouts give. Writes nothing."""
    host, out = h.org.read_host(h), []

    def add(role: str, sub: Subject, scope: str, name: str | None) -> None:
        out.append(ref(h, role, sub, explicit))
        if (sub.found.repo or name or str(sub.found.main)) != scope:
            raise h.HqError(f"the repo at {sub.found.main} changed while hq looked at it; run the command again")

    if hq and hq["id"]:
        out.append({"role": "hq", "kind": "registered", "id": hq["id"], "path": str(hq["path"])})
    elif hq:
        add("hq", subject(h, hq["path"], host, explicit), hq["scope"], None)
    sub = subject(h, root, host, explicit, hq)
    add("factory", sub, sc["factory"], sub.map if hq else None)
    return out


def still(h: ModuleType, refs: object) -> list[dict]:
    """A run keeps its access only while each confirmation it started with is the current one. Nothing is left to retire."""
    if not isinstance(refs, list) or not all(isinstance(r, dict) for r in refs):
        raise h.HqError("this run's vault record does not say which checkouts it was given for; start the run again")
    bound = [r for r in refs if r.get("binding")]
    if bound:
        with lock(h):  # a launch that is about to end one, or to give it back, has decided by then
            _current(h, bound)
    return []


def _current(h: ModuleType, bound: list[dict]) -> None:
    known = rows(h)
    for r in bound:
        row = next((x for x in known if x["id"] == r["binding"] and x["path"] == r.get("path")), None)
        main = Path(str(r.get("path")))
        try:
            _, have, folders = place(main)
            ok = bool(row) and holds(row, have, folders) and row["inodes"][:2] == folders
        except (OSError, identity.Broken):
            ok = False
        if not ok:
            raise h.HqError(f"the confirmation of the local checkout at {main}, which this run started with, has ended or was "
                            "replaced, so the run's vault access has ended; start the run again")


# ---------------------------------------------------------------- hq vault confirm-local

def _look(h: ModuleType, path: Path, explicit: str | None) -> tuple[Subject, dict]:
    """The checkout and all that the person is shown, so a second look tells whether any of it changed."""
    host = h.org.read_host(h)
    sub = subject(h, path, host, explicit)
    found, main = sub.found, sub.found.main
    if found.repo:
        raise h.HqError(f"{main} has the GitHub origin {found.repo}, which already says which repo it is; there is nothing to "
                        "confirm")
    if sub.owner == HQ_OWNER:
        if any(o["registered"] and h.main_checkout(o["path"]) == main for o in h.hosts.organizations(h, explicit, host)):
            raise h.HqError(f"{main} is a registered HQ, which keeps its vault scope through `hq org update`; there is nothing "
                            "to confirm")
        names, owner = h.org.load_org(h, main).get("vault") or [], "itself: it is an HQ that is not registered"
    else:
        cfg = h.load_instance(main)
        names = [*(cfg.get("vault") or []), *(n for v in (cfg.get("repo_vaults") or {}).values() for n in v)]
        owner = f"HQ {sub.owner}" if sub.owner else "no HQ: it is a standalone factory"
    head = "none"
    if found.kind != identity.NO_GIT:
        commit = h.hosts.git(found.path, "rev-parse", "--short", "HEAD") if found.born else None
        branch = h.hosts.git(found.path, "symbolic-ref", "--quiet", "--short", "HEAD")
        head = f"{f'branch {branch}' if branch else 'detached'}, {f'commit {commit}' if commit else 'no commits yet'}"
    shown = {"checkout": str(main), **({"worktree": str(found.path)} if found.linked else {}), "kind": KINDS[found.kind],
             "HEAD": head, "remote": "none" if found.url is None else shown_url(h, found.url),
             "paths: name": sub.map or "none", "owner": owner, "vault names": ", ".join(dict.fromkeys(names)) or "none"}
    return sub, {k: printable(v) for k, v in shown.items()}


def confirm_local(h: ModuleType, a) -> None:
    """Show a person what a local checkout is, and confirm it when they type its name. There is no way past the terminal."""
    if os.environ.get(h.vault.RUN_ENV) is not None:
        raise h.HqError("a run cannot confirm a checkout; a person does that in a terminal outside the run")
    given = a.dir or a.root
    if given:
        path = h.resolved(Path(given).expanduser())
    else:
        path = next((p for p in (Path.cwd(), *Path.cwd().parents) if h.present(p / "hq.yml") or h.present(p / h.org.ORG_FILE)),
                    Path.cwd())
    main = identity.inspect(path).main
    if not h.present(main / "hq.yml") and not h.present(main / h.org.ORG_FILE):
        raise h.HqError(f"{main} is neither a factory nor an HQ: it has no hq.yml and no {h.org.ORG_FILE}")
    sub, shown = _look(h, path, a.hq)
    before = shown, sub, place(main), os.stat(path).st_ino
    if not sys.stdin.isatty():
        raise h.HqError("hq vault confirm-local needs a person at a terminal, so it takes no piped answer")
    with lock(h):
        rows(h)  # whatever stops the confirmation stops it before the person types
        if not os.access(state_file(h).parent, os.W_OK | os.X_OK):
            raise h.HqError(f"cannot use hq's state folder {state_file(h).parent}: you may not write in it")
    phrase = f"confirm {printable(main.name)}"
    print("hq keeps this checkout's vault entries under its folder, since no GitHub origin says which repo it is.\n"
          + "".join(f"  {k}: {v}\n" for k, v in shown.items())
          + f"Confirm it only if this is the checkout those entries belong to. {ENDS[0].upper()}{ENDS[1:]} ends the "
            f"confirmation.\nType `{phrase}` to confirm: ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().strip() != phrase:
        raise h.HqError("that is not the phrase, so nothing was confirmed")
    with lock(h):
        sub, shown = _look(h, path, a.hq)
        if (shown, sub, place(main), os.stat(path).st_ino) != before:
            raise h.HqError(f"{main} changed while you looked at it, so nothing was confirmed; run the command again")
        remember(h, sub)
    print(f"hq: confirmed {printable(str(main))}", file=sys.stderr)
