"""Which factories hq web serves (#357): standalone ones, and those of the one HQ that --hq, $HQ_ORG or `hq:` selects.

A factory of any other registered HQ is inventory only until #358: Settings lists it with the fields hosts.inventory
allows, and no route, poller, gh call or T3 Code match reaches it. Ownership decides, not how the factory was found, and
it is read again before each action, so an HQ registered while hq web runs takes effect. While it cannot be read, no
factory is served. A work repo that such a
factory also connects is `shared`: a request must name its factory, and only that factory's own runs show.

A served factory whose own hq.yml breaks is `broken`: it alone is blocked until the file is valid again.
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


def stop_unread(h: ModuleType, orgs: list[dict], host: dict) -> None:
    """Stop when another HQ's org.yml cannot be read, or when this Python's pathlib raises on a path of that HQ: until
    #365 checks each run's owner, hq web would show that HQ's runs in a shared repo as the served factory's own.

    Before Python 3.14 pathlib raises on a denied folder, and before 3.13 on a symlink loop, so hq web never started
    there. Later ones call the path missing, and hq web already served without it. Both stay as they were."""
    for o in orgs:
        if o["default"]:
            continue
        path = o["path"]
        try:
            path.resolve()
            (path / ".git").exists()
            if o["reason"] in ("missing_checkout", "path_reused", *h.hosts.ALIASES):
                continue
            if os.path.isfile(path / h.org.ORG_FILE):
                (path / h.org.ORG_FILE).read_bytes()
            docs = (h.org.read_org(h, path)[0] or {}).get("docs")
            for doc in docs if isinstance(docs, list) else []:
                (path / str(doc)).resolve()
            beside: dict = {}
            for repo in h.hosts.listed(o):
                found = h.org.factory_checkout(h, path, repo, host, beside) or h.org.mapped_path(h, repo, host)
                for folder in [found] if found else path.parent.iterdir():  # not found: any sibling may be it
                    folder.resolve()
                    (folder / ".git").exists()
        except (OSError, RuntimeError) as e:
            why = h.denied(e) if isinstance(e, OSError) else str(e)
            raise h.HqError(f"hq web cannot tell which repos HQ {h.hosts.label(o)} connects, so it serves nothing: "
                            f"{why}; make it readable again") from None


def judge(h: ModuleType, roots: list[Path], hq: str | None, connects: dict | None = None, broken=()) -> dict:
    """`broken` names the roots whose hq.yml cannot be used. `connects` keeps the repos last read from each factory hq web does not serve, for when its hq.yml breaks. `refused` says why a root is not served, `ids` and `repos` hold each root's canonical id and owner/name, `shared`
    the repos that a factory hq web does not serve connects too, and `watch` the files that can change the answer."""
    host = h.org.read_host(h)
    registry, orgs = h.hosts.registered(host), h.hosts.organizations(h, hq, host)
    if registry:
        stop_unread(h, orgs, host)
    out: dict = {"refused": {}, "ids": {}, "repos": {}, "shared": set(), "watch": []}
    for root in roots:
        repo = out["repos"][root] = h.org.factory_repo(h, root, host)
        own = next((o for o in orgs if repo in h.hosts.listed(o)), None)
        if registry:
            declared = None if root in broken else h.load_instance(root).get("hq")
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
        cfg = h.load_instance(path) if os.path.isfile(path / "hq.yml") else {}
        repos = cfg.get("repos", [] if cfg or not os.path.exists(path / "hq.yml") else None)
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
            broken = {r: why for r in self.roots if (why := self.h.hosts.factory_error(self.h, r))}
            try:
                host = self.h.org.read_host(self.h)
                if self.h.hosts.registered(host):
                    found = judge(self.h, self.roots, self.hq, self.connects, broken)
                    self.names = {r: self.h.org.factory_name(self.h, r, host) for r in self.roots}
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
