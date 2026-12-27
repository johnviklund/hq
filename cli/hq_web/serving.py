"""Which factories hq web serves (#357): standalone ones, and those of the one HQ that --hq, $HQ_ORG or `hq:` selects.

A factory of any other registered HQ is inventory only until #358: Settings lists it with the fields hosts.inventory
allows, and no route, poller, gh call or T3 Code match reaches it. Ownership decides, not how the factory was found, and
it is read again before each action, so an HQ registered while hq web runs takes effect. While it cannot be read, no
factory is served. A work repo that such a
factory also connects is `shared`: a request must name its factory, and only that factory's own runs show.

A served factory whose own hq.yml breaks is `broken`: it alone is blocked until the file is valid again. Its runs are
blocked with it wherever they show: a run belongs to the factory its own record names, so no factory that connects the
same repo takes it over (Console.blocked_run). One that was broken when hq web started is blocked until the next start.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

ANY = "*"  # in `shared`: every repo
TTL = 30  # seconds before ownership is read again when no watched file changed; every action reads it fresh


@contextlib.contextmanager
def strict(h: ModuleType):
    """Look for HQs and their factories with pathlib's own path checks, and refuse where they raise. Until #365 checks
    each run's owner, a path of another HQ that hq cannot follow could hide which runs are that HQ's. pathlib raises on
    a denied folder before Python 3.14 and on a symlink loop before 3.13, so hq web never started there. Later versions
    call the path missing, and hq web already served without it. Both stay as they were."""
    try:
        with h.raw_paths():
            yield
    except (OSError, RuntimeError) as e:
        why = h.denied(e) if isinstance(e, OSError) else str(e)
        raise h.HqError(f"hq web cannot tell which repos HQs on this host connect, so it serves nothing: {why}; make it "
                        "readable again") from None


def judge(h: ModuleType, roots: list[Path], hq: str | None, connects: dict | None = None, broken=()) -> dict:
    """`broken` names the roots whose hq.yml cannot be used. `connects` keeps the repos last read from each factory hq web does not serve, for when its hq.yml breaks. `refused` says why a root is not served, `ids` and `repos` hold each root's canonical id and owner/name, `shared`
    the repos that a factory hq web does not serve connects too, and `watch` the files that can change the answer."""
    with strict(h):
        return _judge(h, roots, hq, {} if connects is None else connects, broken)


def _judge(h: ModuleType, roots: list[Path], hq: str | None, connects: dict, broken) -> dict:
    host = h.org.read_host(h)
    registry, orgs = h.hosts.registered(host), h.hosts.organizations(h, hq, host)
    out: dict = {"refused": {}, "ids": {}, "repos": {}, "shared": set(), "watch": []}
    for root in roots:
        repo = out["repos"][root] = h.org.factory_repo(h, root, host)
        own = next((o for o in orgs if repo in h.hosts.listed(o)), None)
        if registry:
            declared = None if root in broken else h.load_instance(root).get("hq")
            try:
                h.hosts.check_git(h, h.main_checkout(root))
                own = h.hosts.owner(h, repo, declared if isinstance(declared, str) else None, orgs,
                                    bool(hq or os.environ.get("HQ_ORG")))
                if own and not own["default"]:
                    out["refused"][root] = (f"it belongs to HQ {h.hosts.label(own)}, which hq web lists but does not "
                                            f"serve; start hq web with --hq {own['path']} to work in it")
            except h.HqError as e:
                out["refused"][root] = str(e)
        out["ids"][root] = h.hosts.factory_id(own["id"] if own else None, repo, root)
    if not registry:
        return out
    if sys.version_info < (3, 14):  # the lookup of each work repo raises too; later pathlib has nothing to tell here
        for root in roots:
            for repo in [] if root in broken or root in out["refused"] else h.load_instance(root).get("repos") or []:
                with contextlib.suppress(h.HqError):
                    h.find_checkout(root, str(repo))
    served = {out["repos"][r] for r in roots if r not in out["refused"]}
    others = [r for r in roots if r in out["refused"]]
    for o in orgs:
        others += [f["path"] for f in h.hosts.factories(h, orgs, o, host) if f["path"] and f["repo"] not in served
                   and (not o["default"] or f["reason"] == "claimed_twice")]
        out["watch"] += [o["path"].parent, *(o["path"] / p for p in (h.org.ORG_FILE, ".git/config", ".git/HEAD",
                                                                    ".git/logs/HEAD", ".git/packed-refs"))]
    for path in others:
        cfg = h.load_instance(path) if h.is_file(path / "hq.yml") else {}
        repos = cfg.get("repos", [] if cfg or not h.exists(path / "hq.yml") else None)
        if isinstance(repos, list):
            connects[path] = {r.casefold() for r in repos if isinstance(r, str)}
        out["shared"] |= connects.get(path, {ANY})  # never read yet: it may connect any repo
    out["watch"] += [p / name for p in (*roots, *others) for name in ("hq.yml", ".git/config")]
    return out


class Serving:
    """The answer for a running hq web, kept until a watched file changes."""

    def __init__(self, h: ModuleType, factories: list[dict], hq: str | None):
        self.h, self.roots, self.hq, self.lock = h, [f["root"] for f in factories], hq, threading.Lock()
        self.refused: dict[Path, str] = {}
        self.broken: dict[Path, str] = {}  # each root whose own hq.yml is broken, and why
        self.names: dict[Path, str] = {}  # each root as its runs record it (org.factory_name), kept while it is broken
        self.repos: dict[Path, set[str]] = {}  # the repos each root connected when its hq.yml was last valid
        self.legacy = {r for r in self.roots if h.is_legacy(r)}  # served with no hq.yml, as before hq.yml existed
        self.skipped: list[dict] = []  # HQ factories discover() skipped, with why; `root` when only its hq.yml is broken
        self.connects: dict[Path, set[str]] = {}
        self.error: str | None = None  # why ownership cannot be read
        self.shared: set[str] = set()
        self.watch: list[Path] = []
        self.sig: tuple | None = None
        self.at = 0.0

    def _sig(self) -> tuple:
        def stat(path):
            try:
                st = path.stat()
            except OSError:
                return None
            return st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns  # ctime: a chmod changes nothing else
        return tuple(stat(p) for p in (self.h.factories_file(), *(r / "hq.yml" for r in self.roots), *self.watch))

    def refresh(self, force: bool = False) -> bool:
        """Read ownership again when `force`, a watched file changed or TTL passed; True when the answer changed. When it
        cannot be read, `error` says why and every root is refused, until a later call can read it."""
        with self.lock:
            sig = self._sig()
            if not force and self.sig == sig and (not self.watch or time.monotonic() - self.at < TTL):
                return False
            found, self.error = {"refused": {}, "shared": set(), "watch": []}, None
            broken = {r: why for r in self.roots if not (r in self.legacy and self.h.is_legacy(r))
                      and (why := self.h.hosts.factory_error(self.h, r))}
            try:
                host = self.h.org.read_host(self.h)
                if self.h.hosts.registered(host):
                    found = judge(self.h, self.roots, self.hq, self.connects, broken)
                for r in self.roots:
                    if r not in broken or r not in self.names:
                        self.names[r] = self.h.org.factory_name(self.h, r, host)
                    if r not in broken:
                        with contextlib.suppress(self.h.HqError):
                            self.repos[r] = {x.casefold() for x in self.h.connected_repos(r)}
            except (self.h.HqError, OSError, ValueError) as e:
                self.error = str(e)
                found.update(refused=dict.fromkeys(self.roots, self.error), shared=self.shared)
            changed = (found["refused"], found["shared"], broken) != (self.refused, self.shared, self.broken)
            # The signature was taken before the read, so a change during it is read again next time.
            self.sig = sig if not self.error and found["watch"] == self.watch else None
            self.refused, self.broken = found["refused"], broken
            self.shared, self.watch, self.at = found["shared"], found["watch"], time.monotonic()
            return changed

    def serves(self, factory: dict | None) -> bool:
        return factory is None or not (self.dropped(factory) or factory["root"] in self.broken)

    def dropped(self, factory: dict | None) -> bool:
        """Whether hq web may not serve the factory at all. A broken one is only hidden, and comes back as it was."""
        return factory is not None and factory["root"] in self.refused

    def blocked(self, repo: str) -> dict[Path, str]:
        """Why each blocked factory that connects this repo is blocked. One whose hq.yml was never valid while hq web
        ran may connect any repo."""
        out = {r: f"factory {r.name} is blocked until its hq.yml is fixed: {why}" for r, why in self.broken.items()}
        for x in self.skipped:
            if x.get("root"):
                out.setdefault(x["root"], f"factory {x['entry']} was skipped when hq web started, so its runs are blocked "
                                          f"until its hq.yml is fixed and hq web starts again: {x['warning']}")
        return {r: why for r, why in out.items() if repo.casefold() in self.repos.get(r, {repo.casefold()})}

    def name(self, root: Path) -> str:
        """The factory as its runs record it."""
        if root not in self.names:  # one that discover() skipped
            self.names[root] = self.h.org.factory_name(self.h, root, self.h.org.read_host(self.h))
        return self.names[root]

    def is_shared(self, repo: str) -> bool:
        return ANY in self.shared or repo.casefold() in self.shared

    def owns_run(self, root: Path, repo: str, run_dir: Path) -> bool:
        """Whether a run in a shared repo's checkout is this factory's: the run's own record must name the factory."""
        return not self.is_shared(repo) or self.run_factory(run_dir) == self.names[root]

    def run_factory(self, run_dir: Path) -> str | None:
        """The factory that started a run, from what org.write_context left in its folder; None when nothing says."""
        for file in (self.h.org.CONTEXT_FILE, self.h.org.STANDALONE_FILE):
            try:
                data = json.loads((run_dir / file).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            name = data.get("factory") if isinstance(data, dict) else None
            return name.casefold() if isinstance(name, str) else None
        return None
