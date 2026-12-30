"""Which factories hq web serves (#357): standalone ones, and those of the one HQ that --hq, $HQ_ORG or `hq:` selects.

A factory of any other registered HQ is inventory only until #358: Settings lists it with the fields hosts.inventory
allows, and no route, poller, gh call or T3 Code match reaches it. Ownership decides, not how the factory was found, and
it is read again before each action, so an HQ registered while hq web runs takes effect. While it cannot be read, no
factory is served.

On a host with registered HQs every run belongs to the factory its own folder names (org.run_owner), in any repo: no
other factory sees it or acts on it, and a run with no valid record is nobody's (#365). A work repo is also `shared`,
so a request must name its factory, when a factory hq web does not serve connects it or has a run in its checkout.
"""
from __future__ import annotations

import os
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

ANY = "*"  # in `shared`: every repo
TTL = 30  # seconds before ownership is read again when no watched file changed; every action reads it fresh


def judge(h: ModuleType, roots: list[Path], hq: str | None, connects: dict | None = None) -> dict:
    """`refused` says why a root is not served, `ids` and `repos` hold each root's canonical id and owner/name, `shared`
    the repos that a factory hq web does not serve connects too, and `watch` the files that can change the answer.
    `connects` keeps the repos last read from each such factory, by name, for when its hq.yml breaks or it is gone."""
    host = h.org.read_host(h)
    registry, orgs = h.hosts.registered(host), h.hosts.organizations(h, hq, host)
    out: dict = {"refused": {}, "ids": {}, "repos": {}, "shared": set(), "watch": []}
    for root in roots:
        repo = out["repos"][root] = h.org.factory_repo(h, root, host)
        own = next((o for o in orgs if repo in h.hosts.listed(o)), None)
        if registry:
            declared = h.load_instance(root).get("hq")
            try:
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
    served = {out["repos"][r] for r in roots if r not in out["refused"]}
    others = {out["repos"][r] or str(r): r for r in roots if r in out["refused"]}
    for o in orgs:
        others |= {f["repo"]: f["path"] for f in h.hosts.factories(h, orgs, o, host) if f["path"]
                   and f["repo"] not in served and (not o["default"] or f["reason"] == "claimed_twice")}
        out["watch"] += [o["path"].parent, *(o["path"] / p for p in (h.org.ORG_FILE, ".git/config", ".git/HEAD",
                                                                    ".git/logs/HEAD", ".git/packed-refs"))]
    connects = {} if connects is None else connects
    for name in served & connects.keys():
        del connects[name]
    for name, path in others.items():
        cfg = h.load_instance(path)
        repos = cfg.get("repos", []) if cfg else None
        if isinstance(repos, list):
            connects[name] = {r.casefold() for r in repos if isinstance(r, str)}
        elif name not in connects and not absent(path / "hq.yml"):
            out["shared"].add(ANY)  # it is here but was never read, so it may connect any repo
    out["shared"] |= set().union(*connects.values())
    out["watch"] += [p / name for p in (*roots, *others.values()) for name in ("hq.yml", ".git/config")]
    return out


def absent(path: Path) -> bool:
    """True when the file is surely not there; a folder hq may not look into does not say so."""
    try:
        path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


def signature(path: Path) -> tuple | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


class Serving:
    """The answer for a running hq web, kept until a watched file changes."""

    def __init__(self, h: ModuleType, factories: list[dict], hq: str | None):
        self.h, self.roots, self.hq, self.lock = h, [f["root"] for f in factories], hq, threading.Lock()
        self.refused: dict[Path, str] = {}
        self.names: dict[Path, str] = {}  # each root as its runs record it (org.factory_name)
        self.connects: dict[str, set[str]] = {}
        self.strict = False  # the host has registered HQs, so each run's own record decides who sees it
        self.on_disk: set[str] = set()  # repos whose checkout holds a run no served factory owns (Console.sweep_runs)
        self.owners: dict[Path, tuple[tuple, str | None]] = {}
        self.error: str | None = None  # why ownership cannot be read
        self.shared: set[str] = set()
        self.watch: list[Path] = []
        self.sig: tuple | None = None
        self.at = 0.0

    def _sig(self) -> tuple:
        return tuple(signature(p) for p in (self.h.factories_file(), *self.watch))

    def refresh(self, force: bool = False) -> bool:
        """Read ownership again when `force`, a watched file changed or TTL passed; True when the answer changed. When it
        cannot be read, `error` says why and every root is refused, until a later call can read it."""
        with self.lock:
            sig = self._sig()
            if not force and self.sig == sig and (not self.watch or time.monotonic() - self.at < TTL):
                return False
            found, self.error, strict = {"refused": {}, "shared": set(), "watch": []}, None, False
            try:
                host = self.h.org.read_host(self.h)
                strict = self.h.hosts.registered(host)
                if strict:
                    found = judge(self.h, self.roots, self.hq, self.connects)
                    self.names = {r: self.h.org.factory_name(self.h, r, host) for r in self.roots}
            except (self.h.HqError, OSError, ValueError) as e:
                self.error, strict = str(e), self.strict
                found.update(refused=dict.fromkeys(self.roots, self.error), shared=self.shared)
            changed = (found["refused"], found["shared"], strict) != (self.refused, self.shared, self.strict)
            # The signature was taken before the read, so a change during it is read again next time.
            self.sig = sig if not self.error and found["watch"] == self.watch else None
            self.refused, self.strict = found["refused"], strict
            self.shared, self.watch, self.at = found["shared"], found["watch"], time.monotonic()
            return changed

    def serves(self, factory: dict | None) -> bool:
        return factory is None or factory["root"] not in self.refused

    def is_shared(self, repo: str) -> bool:
        return ANY in self.shared or repo.casefold() in self.shared or repo.casefold() in self.on_disk

    def run_owner(self, run_dir: Path) -> str | None:
        """org.run_owner, read again only when the run's folder or a record in it changed."""
        sig = tuple(signature(p) for p in (run_dir, run_dir / self.h.org.CONTEXT_FILE,
                                           run_dir / self.h.org.STANDALONE_FILE))
        hit = self.owners.get(run_dir)
        if hit is None or hit[0] != sig:
            hit = self.owners[run_dir] = (sig, self.h.org.run_owner(run_dir))
        return hit[1]

    def owns_run(self, root: Path, run_dir: Path) -> bool:
        """Whether this factory may read the run. Without registered HQs every factory may, as before."""
        return not self.strict or self.run_owner(run_dir) == self.names[root]

    def foreign_run(self, root: Path, run_dir: Path) -> bool:
        """Whether the folder holds a run that is not surely this factory's."""
        return self.strict and self.run_owner(run_dir) not in (None, self.names[root])

    def may_read(self, root: Path, repo: str, run_dir: Path) -> bool:
        """owns_run for a folder that may hold no run at all, such as a jflow/N worktree made by hand: in a repo that
        no other factory shares it is this factory's."""
        return self.owns_run(root, run_dir) or not (self.is_shared(repo) or self.foreign_run(root, run_dir))
