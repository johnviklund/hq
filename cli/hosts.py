"""The host's HQ registry: the `hqs:` list and `retired_scopes:` ledger in ~/.config/hq/factories.yml (#357).

Each `hqs:` entry pins one HQ checkout to an anchor, its GitHub `repo` and its `root_commit`, and names the
`vault_scope` its credentials live under. Every read checks the anchors again: an entry whose checkout moved, holds
another repo, or collides with another entry is `unavailable` or `conflict`, and only that entry stops working.
Membership stays in each HQ's own org.yml. Reads never write. Only `hq org register`, `update` and `unregister` do,
and a move, a new remote or an existing credential scope needs the owner to name the HQ's id and scope.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import secrets
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from hq_engine import identity, settings

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

OK, UNAVAILABLE, CONFLICT = "ok", "unavailable", "conflict"
ALIASES = ("symlink_alias", "worktree_alias")  # a second name for one checkout: it claims nothing of its own

# Why an organization or factory is not ok, in words that hold no org.yml or hq.yml content.
REASONS = {
    "missing_checkout": "no local checkout",
    "invalid_org": "its org.yml is missing or invalid; run `hq org check` on the checkout",
    "path_reused": "its path now holds another repo",
    "broken_git": "git cannot read its checkout",
    "remote_changed": "its GitHub remote is not the registered one",
    "root_changed": "its history has another root commit than the registered one",
    "second_clone": "another entry points at a second clone of the same HQ",
    "copied_root": "another entry points at a copy with the same root commit",
    "symlink_alias": "its path is a symlink, not the checkout itself",
    "worktree_alias": "its path is a linked worktree, not the main checkout",
    "repo_claimed": "another entry claims the same GitHub repo",
    "scope_claimed": "another entry claims the same vault scope",
    "id_claimed": "another entry has the same id",
    "scope_retired": "its id or vault scope belongs to an HQ that was unregistered",
    "invalid_factory": "the checkout has no valid hq.yml",
    "origin_mismatch": "the checkout belongs to another repo",
    "claimed_twice": "more than one HQ lists this factory",
    "mapped_twice": "factories.yml `paths:` gives its folder to more than one repo",
}


class OrgError(Exception):
    """A refused `hq org` command: a stable reason, what happened, and the next step."""

    def __init__(self, reason: str, message: str, next_step: str, **extra):
        super().__init__(message)
        self.reason, self.next_step, self.extra = reason, next_step, extra


# ---------------------------------------------------------------- factories.yml


def lock_folder(folder: Path, mode: int = 0o777) -> int:
    """The folder's own descriptor once no other process holds its lock, so no lock file is left. Closing it lets go."""
    folder.mkdir(parents=True, exist_ok=True, mode=mode)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


@contextlib.contextmanager
def host_lock(h: ModuleType):
    """One writer of factories.yml at a time, across processes."""
    fd = lock_folder(h.factories_file().parent)
    try:
        yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def replacing(file: Path, data: bytes, mode: int = 0o600):
    """Put a new file in `file`'s place in one step, when the body ends without an error. The body gets its inode."""
    tmp = file.with_name(f".{file.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, mode), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            inode = os.fstat(f.fileno()).st_ino
        yield inode
        os.replace(tmp, file)
        fd = os.open(file.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def write_text(file: Path, text: str, mode: int = 0o600) -> Path:
    file.parent.mkdir(parents=True, exist_ok=True)
    with replacing(file, text.encode(), mode):
        pass
    return file


class Undo:
    """What a step's files were before it. A file it keeps may then only be replaced or unlinked, never written in place,
    since the backup is a second name of the same file. Nothing is undone when hq itself is killed."""

    def __init__(self):
        self.kept, self.over = [], False

    def keep(self, *files: Path) -> None:
        for file in files:
            backup = file.with_name(f".{file.name}.{uuid.uuid4().hex[:8]}.undo")
            with contextlib.suppress(FileNotFoundError):
                os.link(file, backup, follow_symlinks=False)
            self.kept.append((file, backup if os.path.lexists(backup) else None))

    def done(self) -> None:
        """The step has worked: from here nothing is put back."""
        self.over = True
        for _, backup in self.kept:
            with contextlib.suppress(OSError):
                backup and backup.unlink()


def put_back(file: Path, backup: Path | None) -> str | None:
    """Why hq could not, None when it did."""
    try:
        if backup:
            os.replace(backup, file)
        (backup or file).unlink(missing_ok=True)  # rename leaves both names when they are still the same file
    except OSError as e:
        return f"{file} ({e.strerror}{f', its earlier content is in {backup}' if backup else ''})"
    return None


@contextlib.contextmanager
def undoing(what: str):
    """An Undo for the body. When the body fails before `done`, its files come back and an OSError becomes one line."""
    undo = Undo()
    try:
        yield undo
    except BaseException as e:
        if undo.over:
            raise
        left = [why for kept in reversed(undo.kept) if (why := put_back(*kept))]
        plain = isinstance(e, OSError) and not isinstance(e, settings.Unreadable)
        if not left and not plain:
            raise
        raise settings.HqError((f"cannot {what}: {settings.denied(e)}" if plain else str(e)) + "; hq "
                               + (f"could not put back {', '.join(left)}" if left else "kept the earlier state")) from None
    undo.done()


def write_host(h: ModuleType, data: dict) -> None:
    """Replace factories.yml in one step, under `host_lock`. YAML comments are lost."""
    text = h.yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    with replacing(h.factories_file().resolve(), text.encode(), 0o666):  # a symlinked file keeps its link
        pass


def registered(host: dict) -> bool:
    """False for a host that never used the registry: every rule here is then off. An empty list counts as used."""
    return "hqs" in host or "retired_scopes" in host


# ---------------------------------------------------------------- git anchors

def run_git(path: Path, *args: str) -> tuple[int, str]:
    """identity.run_git, whose limits hold for every git call here, with its output as text that can be shown."""
    code, out = identity.run_git(path, *args)
    return code, out.encode("utf-8", "surrogateescape").decode("utf-8", "replace").strip()


def git(path: Path, *args: str) -> str | None:
    """run_git's output, None when git fails."""
    code, out = run_git(path, *args)
    return out if code == 0 else None


def check_git(h: ModuleType, path: Path) -> bool:
    """Whether the folder is a git repo, which only a folder without `.git` is not. One hq cannot identify stops: it looks
    like a repo with no remote, and hq would then drop its HQ's rules or use another vault scope."""
    return identity.inspect(path).kind != identity.NO_GIT


def anchors(h: ModuleType, path: Path) -> tuple:
    """Everything git says a checkout is: its folder, kind, GitHub repo, whether it has a commit, raw remote settings and
    root commit. A failed read stops, and is never taken for no remote or no commit. A branch that loses its only commit
    between two looks is told apart in a shallow clone too, whose root commit hq does not know. The remotes may hold a
    credential, so never print them."""
    found = identity.inspect(path)
    if found.kind == identity.NO_GIT:
        return str(path), found.kind, None, False, None, None
    root = root_commit(path)
    remotes = git(path, "config", "--null", "--get-regexp", r"^(remote|url)\.")  # None: there are none
    if found.born and root is None and git(path, "rev-parse", "--is-shallow-repository") != "true":
        raise h.HqError(f"git cannot read the first commit of the repo at {path}, so hq cannot tell whose it is; run "
                        f"`git -C {path} fsck` to see why")
    return str(path), found.kind, found.repo, found.born, remotes, root


def root_commit(path: Path) -> str | None:
    """The first-parent root of HEAD, None without a commit. A shallow clone's oldest commit is not its root."""
    if git(path, "rev-parse", "--is-shallow-repository") != "false":
        return None
    return git(path, "rev-list", "--first-parent", "--max-parents=0", "HEAD") or None


def holds(path: Path, entry: dict) -> bool:
    """True unless the folder is surely not the registered checkout, so a move never leaves a live original behind."""
    if not (path / ".git").exists():
        return False
    root = root_commit(path)
    return root is None or root == entry["root_commit"] or git(path, "cat-file", "-e", entry["root_commit"]) is not None


def digest(kind: str, *parts: str) -> str:
    return hashlib.sha256("\n".join([kind, *parts]).encode()).hexdigest()[:12]


def org_id(repo: str | None, root: str | None, path: Path) -> str:
    """An HQ's id from its remote, else its root commit, else, before its first commit, its path."""
    return "org-" + (digest("repo", repo.casefold()) if repo else digest("root", root) if root
                     else digest("path", str(path)))


def factory_id(org: str | None, repo: str | None, path: Path | None = None) -> str:
    """A factory's canonical id: its repo's name and a hash of its organization and repo, so neither its display
    name, its order nor a missing checkout changes it. A standalone factory without a remote hashes its path."""
    name = re.sub(r"[^a-z0-9_-]+", "-", (repo.split("/")[1] if repo else path.name).casefold()).strip("-") or "factory"
    return f"{name}-{digest('factory', org or '', repo.casefold() if repo else str(path))}"


# ---------------------------------------------------------------- the inventory

def written_path(h: ModuleType, entry: dict) -> Path:
    """An entry's path as the owner wrote it, with no symlink followed."""
    return Path(os.path.abspath(h.factories_file().parent / settings.expand(entry["path"], entry["id"])))


def anchor(h: ModuleType, entry: dict, path: Path) -> str | None:
    """Why the checkout at a registered path is not the one its owner registered, or None."""
    if not os.path.exists(path / ".git"):
        return "path_reused" if os.path.exists(path / h.org.ORG_FILE) else "missing_checkout"
    try:
        repo, pinned = h.git_origin(path), (entry.get("repo") or "").casefold() or None
    except identity.Broken:
        return "broken_git"
    if root_commit(path) != entry["root_commit"]:
        rewritten = (pinned and repo == pinned) or git(path, "cat-file", "-e", entry["root_commit"]) is not None
        return "root_changed" if rewritten else "path_reused"
    if written_path(h, entry) != path:
        return "symlink_alias"
    if h.main_checkout(path) != path:
        return "worktree_alias"
    return "remote_changed" if repo != pinned else None


def selected(h: ModuleType, explicit: str | None, host: dict) -> tuple[Path | None, str | None]:
    """org.host_hq's choice, but a missing `hq:` checkout is returned, not raised: it is one unavailable HQ among
    several. A missing --hq or $HQ_ORG still stops."""
    if explicit or os.environ.get("HQ_ORG") or not host.get("hq"):
        return h.org.host_hq(h, explicit, host)
    return settings.host_path(host["hq"]), f"{h.factories_file()} hq"


def organizations(h: ModuleType, explicit: str | None = None, host: dict | None = None) -> list[dict]:
    """Every organization this host knows, the default first: the `hqs:` entries, and the HQ that --hq, $HQ_ORG or
    `hq:` selects when it is not one of them. Each has a status and reason, its org.yml when it can be read, and its
    factories. The order of `hqs:` decides nothing."""
    host = h.org.read_host(h) if host is None else host
    chosen, source = selected(h, explicit, host)
    chosen_main = h.main_checkout(chosen) if chosen else None
    orgs = []
    for entry in host.get("hqs") or []:
        path = settings.host_path(entry["path"])
        why = anchor(h, entry, path)
        orgs.append({"id": entry["id"], "repo": (entry.get("repo") or "").casefold() or None, "path": path,
                     "at": written_path(h, entry), "root_commit": entry["root_commit"], "default": False,
                     "vault_scope": entry["vault_scope"], "registered": True, "reason": why,
                     "source": f"{h.factories_file()} hqs"})
    # The selected HQ is its own entry when it has one, an alias only when nothing better names the same checkout.
    same = sorted((o for o in orgs if chosen_main in (o["path"], h.main_checkout(o["path"]))),
                  key=lambda o: o["reason"] in ALIASES)
    if same:
        same[0].update(default=True, source=source)
    elif chosen:
        why = None if os.path.isfile(chosen / h.org.ORG_FILE) else "missing_checkout"
        repo = root = None
        if not why:
            try:
                repo, root = h.git_origin(chosen), root_commit(chosen) if os.path.exists(chosen / ".git") else None
            except identity.Broken:
                why = "broken_git"
        orgs.append({"id": org_id(repo, root, chosen), "repo": repo, "path": chosen, "at": chosen, "root_commit": root,
                     "vault_scope": repo or str(chosen_main), "registered": False, "default": True, "source": source,
                     "reason": why})
    claims(orgs, host.get("retired_scopes") or [])
    for o in orgs:
        o["org"] = None
        if o["reason"] not in ("missing_checkout", "path_reused", "broken_git", *ALIASES):
            org, errors = settings.read_org(o["path"])
            if errors:
                o["reason"] = o["reason"] or "invalid_org"
            else:
                o["org"] = org
        o["status"] = OK if not o["reason"] else UNAVAILABLE if o["reason"] in (
            "missing_checkout", "invalid_org", "broken_git") else CONFLICT
        o["name"] = o["org"]["name"] if o["org"] else (o["repo"] or o["path"].name)
    return sorted(orgs, key=lambda o: (not o["default"], o["id"], str(o["path"])))


def claims(orgs: list[dict], retired: list[dict]) -> None:
    """Give each organization whose claim collides a reason. Two registrations that collide both stop. An HQ that is
    only selected, never registered, yields to the registered one."""
    real = [o for o in orgs if o["reason"] not in ALIASES]
    gone_ids, gone_scopes = {r["id"] for r in retired}, {r["scope"].casefold() for r in retired}
    found: dict[int, str] = {}
    for o in real:
        rivals = [x for x in real if x is not o and (x["registered"] or not o["registered"])]

        def same(key: str, o=o, rivals=rivals) -> bool:
            return bool(o[key]) and any(x[key] and x[key].casefold() == o[key].casefold() for x in rivals)

        clone = any(x["root_commit"] and x["root_commit"] == o["root_commit"] and x["repo"] == o["repo"] for x in rivals)
        if clone:
            found[id(o)] = "second_clone" if o["repo"] else "copied_root"
        elif same("root_commit"):
            found[id(o)] = "copied_root"
        elif same("repo"):
            found[id(o)] = "repo_claimed"
        elif same("vault_scope") or (not o["registered"] and any(
                x["vault_scope"].casefold() == o["vault_scope"].casefold() for x in orgs if x is not o)):
            found[id(o)] = "scope_claimed"
        elif same("id"):
            found[id(o)] = "id_claimed"
        elif o["id"] in gone_ids or o["vault_scope"].casefold() in gone_scopes:
            found[id(o)] = "scope_retired"
    for o in real:
        o["reason"] = o["reason"] or found.get(id(o))


def listed(o: dict) -> list[str]:
    return [f.casefold() for f in o["org"]["factories"]] if o["org"] else []


def factory_error(h: ModuleType, path: Path) -> str | None:
    """Why a folder is not a factory, or None: a factory has a valid hq.yml that hq can read."""
    if not os.path.lexists(path / "hq.yml"):
        return f"{path} has no hq.yml that hq can read"
    try:
        errors = h.check_instance(path)
    except OSError as e:
        return h.denied(e)
    return f"{path}/hq.yml: {errors[0]}" if errors else None


def factories(h: ModuleType, orgs: list[dict], o: dict, host: dict) -> list[dict]:
    """Each factory an organization's org.yml lists, with its canonical id, checkout, status and reason."""
    out, beside = [], {}
    for repo in sorted(listed(o)):
        path = h.org.factory_checkout(h, o["path"], repo, host, beside)
        name, status, reason = repo.split("/")[1], OK, None
        broken, seen = factory_error(h, path) if path else None, None
        with contextlib.suppress(identity.Broken):
            seen = path and identity.inspect(path)
        if path is None:
            status, reason = UNAVAILABLE, "missing_checkout"
        elif seen is None:
            status, reason = UNAVAILABLE, "broken_git"
        elif len(h.org.mapped(h, seen, host)) > 1:
            status, reason = CONFLICT, "mapped_twice"
        elif h.org.named(h, seen, host) != repo:
            status, reason = CONFLICT, "origin_mismatch"
        elif broken:
            status, reason = UNAVAILABLE, "invalid_factory"
        else:
            name = str(h.load_instance(path)["name"])
        if o["status"] != OK:
            status, reason = o["status"], o["reason"]
        elif sum(repo in listed(x) for x in orgs) > 1:
            status, reason = CONFLICT, "claimed_twice"
        out.append({"id": factory_id(o["id"], repo), "name": name, "repo": repo, "path": path, "status": status,
                    "reason": reason})
    return out


def inventory(h: ModuleType, orgs: list[dict], host: dict) -> list[dict]:
    """The read-only host inventory: only the fields that hq web may show for any organization (#357). It holds no
    org.yml policy, owners, docs or vault names, and nothing from a factory but its name."""
    return [{"id": o["id"], "name": o["name"], "repo": o["repo"], "path": str(o["at"]), "default": o["default"],
             "status": o["status"], "reason": o["reason"],
             "factories": [{**f, "path": str(f["path"]) if f["path"] else None}
                           for f in factories(h, orgs, o, host)]} for o in orgs]


# ---------------------------------------------------------------- who owns a factory

def spare(h: ModuleType, o: dict, orgs: list[dict]) -> bool:
    """Whether an entry is an alias that hides nothing: the checkout it names is listed too and could be read. Alone, an
    alias may hide a claim."""
    return o["reason"] in ALIASES and h.main_checkout(o["path"]) in {x["path"] for x in orgs if x["org"] is not None}


def owner(h: ModuleType, repo: str | None, declared: str | None, orgs: list[dict], pinned: bool) -> dict | None:
    """The one organization whose rules apply to the factory `repo`, or None for a standalone factory. Raises when two
    organizations claim it, its organization cannot be verified, or --hq or $HQ_ORG (`pinned`) names another one."""
    chosen = next((o for o in orgs if o["default"]), None)
    mine = [o for o in orgs if repo and repo in listed(o)]
    who = repo or "this factory"
    if len(mine) > 1:
        raise h.HqError(f"{who} is listed by more than one HQ: {', '.join(sorted(label(o) for o in mine))}; keep it in "
                        "one org.yml (`hq org list` shows both)")
    if pinned and chosen["reason"]:
        raise h.HqError(refusal(chosen))
    if mine:
        found = mine[0]
        if found["reason"]:
            raise h.HqError(refusal(found))
        if pinned and found is not chosen:
            raise h.HqError(f"{who} belongs to HQ {label(found)}, not {label(chosen)}, which {chosen['source']} names")
        return found
    unread = [o for o in orgs if o["org"] is None and not spare(h, o, orgs)]
    if unread:
        raise h.HqError(f"no HQ on this host lists {who}, but {', '.join(sorted(label(o) for o in unread))} cannot be "
                        f"read, so hq cannot tell whether it does: {refusal(unread[0])}")
    if chosen and chosen["reason"]:
        raise h.HqError(refusal(chosen))
    if declared:
        named = next((o for o in orgs if o["repo"] == declared.casefold() and o["reason"] not in ALIASES), chosen)
        if named and named["reason"]:
            raise h.HqError(refusal(named))
        return named
    return None


def label(o: dict) -> str:
    return f"{o['repo'] or o['path']} ({o['id']})"


def refusal(o: dict) -> str:
    fix = {"remote_changed": f"confirm it with `hq org update {o['id']} --confirm-scope SCOPE`",
           "missing_checkout": f"restore it, or confirm a move with `hq org update {o['id']} --path DIR --confirm-scope "
                               "SCOPE`"}.get(o["reason"] if o["registered"] else "", "see `hq org list`")
    why = REASONS[o["reason"]]
    if o["reason"] == "missing_checkout" and os.path.lexists(o["path"]) and not os.access(o["path"], os.R_OK | os.X_OK):
        why = "its checkout is there but cannot be read"
    return f"HQ {label(o)} at {o['at']} is not usable: {why}; {fix}"


# ---------------------------------------------------------------- hq org register, update, unregister

def checkout(h: ModuleType, folder: Path) -> tuple[Path, str | None, str, dict]:
    """(main checkout, GitHub repo or None, root commit, org.yml) of the HQ in a folder, or why it cannot be registered."""
    path = settings.resolved(settings.expand(str(folder), "the HQ folder"))
    if not (path / h.org.ORG_FILE).is_file():
        raise OrgError("not_an_hq", f"{path} has no {h.org.ORG_FILE}", f"run `hq org init {path}`, or name your HQ folder")
    if not (path / ".git").exists():
        raise OrgError("not_an_hq", f"{path} is not a git repo", f"run `git init` in {path} and commit {h.org.ORG_FILE}")
    main = h.main_checkout(path)
    if main != path:
        raise OrgError("not_main_checkout", f"{path} is a linked worktree of {main}", f"use {main} instead")
    if git(path, "rev-parse", "--verify", "--quiet", "HEAD") is None:
        raise OrgError("no_commits", f"{path} has no commits, so hq has nothing to recognise it by",
                       f"commit {h.org.ORG_FILE} there, then run the same command again")
    root = root_commit(path)
    if root is None:
        raise OrgError("shallow_checkout", f"{path} is a shallow clone, so its first commit is unknown",
                       "run `git fetch --unshallow` there")
    org, errors = settings.read_org(path)
    if errors:
        raise OrgError("invalid_org", f"{path / h.org.ORG_FILE} is not valid", f"run `hq org check {path}` and fix it")
    return path, h.git_origin(path), root, org


def refuse_claims(h: ModuleType, host: dict, others: list[dict], mine: dict, org: dict) -> None:
    """Stop when another organization already claims this HQ's repo, root commit, id, vault scope or a factory."""
    look = "run `hq org list` to see it, and unregister the entry that is wrong"
    for key, reason, what in (("repo", "repo_claimed", "GitHub repo"), ("root_commit", "root_claimed", "root commit"),
                              ("id", "id_claimed", "id"), ("vault_scope", "scope_claimed", "vault scope")):
        rival = next((o for o in others if mine[key] and o[key] and o[key].casefold() == mine[key].casefold()
                      and not (o["reason"] in ALIASES and key in ("repo", "root_commit"))), None)
        if rival:
            raise OrgError(reason, f"HQ {label(rival)} already has this {what}", look)
    for row in host.get("retired_scopes") or []:
        if row["id"] == mine["id"]:
            raise OrgError("id_retired", f"{mine['id']} belongs to an HQ that was unregistered", "to bring that same HQ back, pass its old "
                           "--id and --confirm-scope; for another HQ, pass another --id")
        if row["scope"].casefold() == mine["vault_scope"].casefold():
            raise OrgError("scope_retired", "this vault scope belongs to an HQ that was unregistered",
                           "register with --fresh-scope, then set its vault values again")
    wanted = {f.casefold() for f in org["factories"]}
    for o in others:
        shared = sorted(wanted & set(listed(o)))
        if shared:
            raise OrgError("factory_claimed", f"HQ {label(o)} also lists {', '.join(shared)}",
                           "keep each factory in one org.yml, then run the same command again")


def register(h: ModuleType, a) -> dict:
    with host_lock(h):
        host = h.org.read_host(h)
        path, repo, root, org = checkout(h, Path(a.dir or "."))
        orgs = organizations(h, a.hq, host)
        if any(o["registered"] and o["path"] == path and o["reason"] not in ALIASES for o in orgs):
            raise OrgError("already_registered", f"{path} is already registered", "run `hq org list` to see it")
        # The HQ in use now, by --hq, $HQ_ORG or `hq:`: its credentials already live under its default scope.
        using = [o for o in orgs if not o["registered"] and h.main_checkout(o["path"]) == path]
        if host.get("hq") and not using and h.main_checkout(settings.host_path(host["hq"])) == path:
            using = [{"id": org_id(repo, root, path), "vault_scope": repo or str(settings.host_path(host["hq"]))}]
        others = [o for o in orgs if o not in using]
        retired = host.get("retired_scopes") or []
        entry = {"id": a.id or org_id(repo, root, path), "path": str(path), "repo": repo, "root_commit": root}
        if not settings.ID_RE.fullmatch(entry["id"]):
            raise OrgError("invalid_id", "an id holds letters, digits, - and _ only", "pass another --id")
        back = next((r for r in retired if r["id"] == a.id and r["scope"] == a.confirm_scope and r["path"] == str(path)
                     and r["root_commit"] == root and (r.get("repo") or None) == repo), None)
        default = using[0]["vault_scope"] if using else repo or str(path)
        taken = {x.casefold() for x in [*(o["vault_scope"] for o in others), *(r["scope"] for r in retired)]}
        if back:  # the same HQ in the same place, and its owner named both: its scope comes back
            entry["vault_scope"], host["retired_scopes"] = back["scope"], [r for r in retired if r is not back]
        elif a.fresh_scope and (not using or default.casefold() in taken):
            entry["vault_scope"] = "hq-" + secrets.token_hex(16)
        elif using or a.confirm_scope:
            known = using[0]["id"] if using else org_id(repo, root, path)
            free = known not in {*(o["id"] for o in others), *(r["id"] for r in retired)}
            want = known if free else a.id
            entry["vault_scope"] = default
            refuse_claims(h, host, others, {**entry, "id": want or known}, org)
            confirm(a.id, a.confirm_scope, want, default,
                    f"{path} is this host's HQ, and its credentials are stored under an existing vault scope" if using
                    else f"{path} is not registered yet",
                    f"hq org register {path} --id {want} --confirm-scope {default}")
        else:
            entry["vault_scope"] = repo or "hq-" + secrets.token_hex(16)
        refuse_claims(h, host, others, entry, org)
        if repo is None:
            entry.pop("repo")
        host["hqs"] = [*(host.get("hqs") or []), entry]
        save(h, host)
    return entry


def confirm(given_id: str | None, given_scope: str | None, want_id: str, want_scope: str, why: str, command: str) -> None:
    """The owner names both the organization and the scope it keeps; anything else stops before a write."""
    if given_scope is None:
        raise OrgError("confirmation_required", f"{why}. Confirm that organization {want_id} keeps vault scope {want_scope}",
                       f"run `{command}`", id=want_id, vault_scope=want_scope)
    if given_id != want_id or given_scope != want_scope:
        raise OrgError("confirmation_mismatch", f"the confirmation must name id {want_id} and vault scope {want_scope}",
                       f"run `{command}`", id=want_id, vault_scope=want_scope)


def save(h: ModuleType, host: dict) -> None:
    for key in ("hqs", "retired_scopes"):
        if not host.get(key):
            host.pop(key, None)
    write_host(h, host)


def one_entry(h: ModuleType, host: dict, given: str) -> dict:
    rows = [e for e in host.get("hqs") or [] if e["id"] == given]
    if not rows:
        raise OrgError("unknown_id", f"no registered HQ has id {given}", "run `hq org list` for the ids")
    if len(rows) > 1:
        raise OrgError("id_claimed", f"{len(rows)} entries have id {given}",
                       f"delete the wrong one from {h.factories_file()} by hand")
    return rows[0]


def update(h: ModuleType, a) -> dict:
    """Accept one change to a registered HQ: its new folder with --path, else its first or changed GitHub remote."""
    with host_lock(h):
        host = h.org.read_host(h)
        entry = one_entry(h, host, a.id)
        old = settings.host_path(entry["path"])
        if not a.path and not (old / ".git").exists():
            raise OrgError("missing_checkout", f"{old} is gone", "pass the folder it moved to as --path")
        path, repo, root, org = checkout(h, Path(a.path) if a.path else old)
        pinned = (entry.get("repo") or "").casefold() or None
        again = f"hq org update {a.id}{f' --path {path}' if a.path else ''} --confirm-scope {entry['vault_scope']}"
        moving = str(path) != entry["path"]
        if path != old and holds(old, entry):
            raise OrgError("original_exists", f"the registered checkout is still at {old}",
                           "a copy never takes over from it; remove the original first if you moved it")
        if root != entry["root_commit"]:
            raise OrgError("root_changed", f"{path} has another root commit than the registered HQ",
                           "restore its history; or unregister it and register it with --fresh-scope")
        if moving and repo != pinned:
            raise OrgError("remote_changed", f"{path} has another GitHub remote than the registered HQ",
                           "one change at a time: put the old remote back, confirm the move, then change the remote")
        if pinned and not repo:
            raise OrgError("remote_removed", f"{path} no longer has the GitHub remote {pinned}", "add the remote back")
        if not moving and repo == pinned:
            raise OrgError("nothing_to_update", f"{path} is already what is registered", "nothing to do")
        others = [o for o in organizations(h, a.hq, host)
                  if (o["id"] != a.id if o["registered"] else h.main_checkout(o["path"]) != path)]
        refuse_claims(h, host, others, {**entry, "repo": repo}, org)
        confirm(a.id, a.confirm_scope, a.id, entry["vault_scope"],
                f"HQ {a.id} {f'moved from {old} to {path}' if moving else f'now has GitHub remote {repo}'}", again)
        entry["path"] = str(path)
        if repo:
            entry["repo"] = repo
        if host.get("hq") and settings.host_path(host["hq"]) == old:
            host["hq"] = str(path)  # `hq:` named the folder that moved
        save(h, host)
    return entry


def unregister(h: ModuleType, a) -> dict:
    """Remove an entry and retire its id and scope, so no other HQ can take over its credentials."""
    with host_lock(h):
        host = h.org.read_host(h)
        entry = one_entry(h, host, a.id)
        path = settings.host_path(entry["path"])
        alias = anchor(h, entry, path) in ALIASES
        if not alias and host.get("hq") and h.main_checkout(settings.host_path(host["hq"])) == path:
            raise OrgError("is_default_hq", f"`hq:` in {h.factories_file()} points at this HQ",
                           "point `hq:` elsewhere or remove it first")
        rest = [e for e in host["hqs"] if e is not entry]
        shared = any(e["vault_scope"].casefold() == entry["vault_scope"].casefold() for e in rest)
        if shared and not alias:
            raise OrgError("scope_claimed", "another entry claims the same vault scope, and hq cannot tell which is right",
                           f"delete the wrong entry from {h.factories_file()} by hand")
        host["hqs"] = rest
        if not shared:
            row = {"id": entry["id"], "scope": entry["vault_scope"], "root_commit": entry["root_commit"],
                   "path": entry["path"], "retired": dt.date.today().isoformat()}
            host["retired_scopes"] = [*(host.get("retired_scopes") or []),
                                      {**row, **({"repo": entry["repo"]} if entry.get("repo") else {})}]
        save(h, host)
    return entry


def show(h: ModuleType, a) -> None:
    host = h.org.read_host(h)
    found = organizations(h, a.hq, host)
    orgs = [{**o, "vault_scope": f["vault_scope"]} for o, f in zip(inventory(h, found, host), found)]
    if a.json:
        print(json.dumps({"ok": True, "organizations": h.redact_data(orgs)}, indent=2))
        return
    lines = []
    for o in orgs:
        lines += [f"{o['id']}  {o['status']}  {o['name']}{'  (default)' if o['default'] else ''}",
                  f"  path: {o['path']}", f"  repo: {o['repo'] or '(no GitHub remote)'}", f"  vault scope: {o['vault_scope']}",
                  *([f"  {o['reason']}: {REASONS[o['reason']]}"] if o["reason"] else [])]
        for f in o["factories"]:
            why = f"  {f['reason']}: {REASONS[f['reason']]}" if f["reason"] and not o["reason"] else ""
            lines.append(f"  - {f['id']}  {f['status']}  {f['repo']}  {f['path'] or ''}".rstrip() + why)
    print(h.redact("\n".join(lines)) or f"No HQ on this host; {h.org.HOW_TO_POINT}")


def cmd(h: ModuleType, a, act: Callable | None) -> None:
    """Run `hq org list`, or one of the three commands that write, with --json's stable reasons on a refusal."""
    try:
        if act is None:
            return show(h, a)
        entry = act(h, a)
    except (OrgError, h.HqError) as e:
        reason, step = getattr(e, "reason", "invalid_host"), getattr(e, "next_step", f"fix {h.factories_file()}")
        if not a.json:
            raise h.HqError(f"{reason}: {e}; {step}") from None
        print(json.dumps(h.redact_data({"ok": False, "reason": reason, "message": str(e), "next_step": step,
                                        **getattr(e, "extra", {})}), indent=2))
        raise SystemExit(1) from None
    if a.json:
        print(json.dumps({"ok": True, "organization": entry}, indent=2))
    else:
        print(f"hq: {a.org_cmd} done: {entry['id']} at {entry['path']}, vault scope {entry['vault_scope']}")
