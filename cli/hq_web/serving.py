"""Which factories hq web serves (#357): standalone ones, and those of the one HQ that --hq, $HQ_ORG or `hq:` selects.

A factory of any other registered HQ is inventory only until #358: Settings lists it with the fields hosts.inventory
allows, and no route, poller, gh call or T3 Code match reaches it. Ownership decides, not how the factory was found, and
it is read again before each action, so an HQ registered while hq web runs takes effect. While it cannot be read, no
factory is served. A work repo that such a
factory also connects is `shared`: a request must name its factory, and only that factory's own runs show.
"""
from __future__ import annotations

import json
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
    """`connects` keeps the repos last read from each factory hq web does not serve, for when its hq.yml breaks. `refused` says why a root is not served, `ids` and `repos` hold each root's canonical id and owner/name, `shared`
    the repos that a factory hq web does not serve connects too, and `watch` the files that can change the answer."""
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
    others = [r for r in roots if r in out["refused"]]
    for o in orgs:
        others += [f["path"] for f in h.hosts.factories(h, orgs, o, host) if f["path"] and f["repo"] not in served
                   and (not o["default"] or f["reason"] == "claimed_twice")]
        out["watch"] += [o["path"].parent, *(o["path"] / p for p in (h.org.ORG_FILE, ".git/config", ".git/HEAD",
                                                                    ".git/logs/HEAD", ".git/packed-refs"))]
    connects = {} if connects is None else connects
    for path in others:
        cfg = h.load_instance(path)
        repos = cfg.get("repos", [] if cfg or not (path / "hq.yml").exists() else None)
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
        self.names: dict[Path, str] = {}  # each root as its runs record it (org.factory_name)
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
            return st.st_ino, st.st_size, st.st_mtime_ns
        return tuple(stat(p) for p in (self.h.factories_file(), *self.watch))

    def refresh(self, force: bool = False) -> bool:
        """Read ownership again when `force`, a watched file changed or TTL passed; True when the answer changed. When it
        cannot be read, `error` says why and every root is refused, until a later call can read it."""
        with self.lock:
            sig = self._sig()
            if not force and self.sig == sig and (not self.watch or time.monotonic() - self.at < TTL):
                return False
            found, self.error = {"refused": {}, "shared": set(), "watch": []}, None
            try:
                host = self.h.org.read_host(self.h)
                if self.h.hosts.registered(host):
                    found = judge(self.h, self.roots, self.hq, self.connects)
                    self.names = {r: self.h.org.factory_name(self.h, r, host) for r in self.roots}
            except (self.h.HqError, OSError, ValueError) as e:
                self.error = str(e)
                found.update(refused=dict.fromkeys(self.roots, self.error), shared=self.shared)
            changed = (found["refused"], found["shared"]) != (self.refused, self.shared)
            # The signature was taken before the read, so a change during it is read again next time.
            self.sig = sig if not self.error and found["watch"] == self.watch else None
            self.refused = found["refused"]
            self.shared, self.watch, self.at = found["shared"], found["watch"], time.monotonic()
            return changed

    def serves(self, factory: dict | None) -> bool:
        return factory is None or factory["root"] not in self.refused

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
