"""Which factories hq web serves (#357), and whether it may serve anything at all (#368).

It serves standalone factories, and those of the one HQ that --hq, $HQ_ORG or `hq:` selects. A factory of any other
registered HQ is inventory only until #358: Settings lists it with the fields hosts.inventory allows, and no route,
poller, gh call or T3 Code match reaches it. Ownership decides, not how the factory was found. A work repo that such a
factory also connects is `shared`: a request must name its factory, and only that factory's own runs show.

check() is the one reading of everything that decides whose data shows: the host registry, every HQ on it, every
factory hq web serves or lists, and every other HQ's factory. When any of it cannot be read it raises Fault, and hq web
stops as a whole: it does not start, or it answers every API request with 503 until the cause is repaired. #365 replaces
that with a stop of only the factory or run concerned.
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

STOPPED = "hq_web_stopped"  # the API's error code while a fault stops hq web
TTL = 30  # seconds before everything is read again when no watched file changed; every action reads it fresh
GIT_FILES = (".git", *(f".git/{n}" for n in ("config", "HEAD", "logs/HEAD", "packed-refs", "refs/heads", "objects")))
SETTINGS = ("hq.yml", "roster.yml", ".jflow/config.json", ".hq/repos.yml", "routing.yml", "learnings")


class Fault(Exception):
    """Why hq web shows nothing. `reason` goes to the browser, so it holds fixed words and the name of a factory folder
    or a registered HQ, never a path, a file's content or a parser's words. str() is the whole cause, for the terminal."""

    def __init__(self, reason: str, detail: str):
        super().__init__(detail)
        self.reason = reason


@contextlib.contextmanager
def needs(h: ModuleType, reason: str):
    """Whatever hq cannot read inside is a Fault with this reason."""
    try:
        yield
    except (h.HqError, OSError, ValueError) as e:
        raise Fault(reason, h.denied(e) if isinstance(e, OSError) else str(e)) from None


def check(h: ModuleType, roots: list[Path], hq: str | None, legacy: set[Path] | None = None) -> dict:
    """Read and validate everything hq web depends on, or raise Fault. `roots` are the folders it serves or was told to;
    one without an hq.yml is good only as a legacy checkout, and once served only when it was one then (`legacy`).

    `own` is each factory folder the selected HQ lists and `absent` why another one it lists is passed over: nothing is
    at its place, or a folder without hq.yml. `refused` says why a root or `own` folder is not served, `ids`, `repos`
    and `names` hold each one's canonical id, owner/name and name in its runs' records, `shared` the repos that a factory
    hq web does not serve connects too, and `watch` the files that can change the answer."""
    with needs(h, "The host registry, factories.yml, cannot be read or is not valid."):
        host = h.org.read_host(h)
    with needs(h, "The HQ that this host selects cannot be read or is not valid."):
        registry = h.hosts.registered(host)
        if not registry:
            h.org.host_hq(h, hq, host)  # says more than a missing checkout's reason
        orgs = h.hosts.organizations(h, hq, host)
        for o in orgs:
            if not o["registered"]:
                h.org.load_org(h, o["path"])
    for o in orgs:
        if h.hosts.spare(h, o, orgs):
            continue
        with needs(h, f"HQ {o['repo'] or o['id']} cannot be read, or is not as it was registered."):
            if o["reason"]:
                errors = h.org.check_org(h, o["path"]) if o["reason"] == "invalid_org" else []
                raise h.HqError("\n".join([h.hosts.refusal(o), *errors]))
            h.hosts.check_git(h, o["path"])
    own, absent, others = [], [], []
    watch = [h.factories_file()]
    for o in orgs:
        docs = o["org"].get("docs") or [] if o["org"] else []
        watch += [o["at"], o["path"].parent, *(o["path"] / p for p in (h.org.ORG_FILE, *docs, *GIT_FILES))]
        beside: dict = {}
        for repo in h.hosts.listed(o):
            if o["default"]:
                reason = f"Factory {repo.split('/')[1]}: its checkout or its hq.yml cannot be read or is not valid."
            else:
                reason = f"A factory of HQ {o['repo'] or o['id']} is missing on this host, or cannot be read."
            with needs(h, reason):
                place = h.org.factory_place(h, o["path"], repo, host)
                watch.append(place)
                path = h.org.factory_checkout(h, o["path"], repo, host, beside)
                there = path or h.present(place, folder=True)  # raises for a link to nothing or a folder hq cannot open
                if path and h.present(path / "hq.yml"):
                    (own if o["default"] else others).append(path)
                    if not o["default"]:
                        valid(h, path)
                        if h.org.factory_repo(h, path, host, active=True) != repo:
                            raise h.HqError(f"{path}: {h.hosts.REASONS['origin_mismatch']}")
                elif o["default"]:
                    if there and not path:
                        h.hosts.check_git(h, place)  # its checkout would not be found by a remote that git cannot read
                    absent.append((repo, f"{path} has no hq.yml" if path else "no local checkout: map it under `paths:` in "
                                                                            "factories.yml or clone it beside the HQ checkout"))
                else:
                    raise h.HqError(f"factory {repo} of {h.hosts.label(o)}: "
                                    f"{f'{path or place} is not its checkout' if there else h.hosts.REASONS['missing_checkout']}")
    served = list(dict.fromkeys([*roots, *own]))
    for root in served:
        usable(h, root, host, legacy)
    out = {"own": own, "absent": absent, "refused": {}, "ids": {}, "repos": {}, "names": {}, "shared": set()}
    for root in served:
        repo = out["repos"][root] = h.org.factory_repo(h, root, host)
        out["names"][root] = h.org.factory_name(h, root, host)
        mine = next((o for o in orgs if repo in h.hosts.listed(o)), None)
        if registry:
            try:
                mine = h.hosts.owner(h, repo, h.load_instance(root).get("hq"), orgs, bool(hq or os.environ.get("HQ_ORG")))
                if mine and not mine["default"]:
                    out["refused"][root] = (f"it belongs to HQ {h.hosts.label(mine)}, which hq web lists but does not "
                                            f"serve; start hq web with --hq {mine['path']} to work in it")
            except h.HqError as e:
                out["refused"][root] = str(e)
        out["ids"][root] = h.hosts.factory_id(mine["id"] if mine else None, repo, root)
    ours = {h.main_checkout(r) for r in served if r not in out["refused"]}
    for path in (*others, *out["refused"]):
        if h.main_checkout(path) not in ours:
            out["shared"] |= {r.casefold() for r in h.load_instance(path).get("repos") or []}
    out["watch"] = [*watch, *(p / name for root in (*served, *others) for p in dict.fromkeys((root, h.main_checkout(root)))
                              for name in (*SETTINGS, *GIT_FILES))]
    return out


def valid(h: ModuleType, root: Path) -> None:
    errors = h.check_instance(root)
    if errors:
        raise h.HqError("\n".join(f"{root}/{e}" for e in errors))


def usable(h: ModuleType, root: Path, host: dict, legacy: set[Path] | None) -> None:
    """Every settings file a served factory uses here can be read, and holds what the pages expect."""
    who = f"Factory {root.name}:"
    with needs(h, f"{who} its hq.yml is missing, cannot be read or is not valid."):
        if h.present(root / "hq.yml"):
            valid(h, root)
        elif not h.is_legacy(root) or (legacy is not None and root not in legacy):
            raise h.HqError(f"{root}: no hq.yml")
    with needs(h, f"{who} its routing.yml cannot be read or is not valid."):
        if not h.present(root / "hq.yml"):  # a legacy checkout, whose settings these are
            h.read_map(root / "routing.yml")
    with needs(h, f"{who} hq cannot tell which repo its checkout is."):
        h.org.factory_repo(h, root, host, active=True)
    with needs(h, f"{who} its .hq/repos.yml cannot be read or is not valid."):
        h.checkout_maps(root)
    with needs(h, f"{who} its roster.yml or .jflow/config.json cannot be read or is not valid."):
        file = h.org.vendor_file(h, root)
        data = (h.org.read_config(h, file) if file else None) or {}
        layers = [data, *maps(h, file, data, "repos")] if file and file.name == "roster.yml" else [data]
        for layer in layers:
            maps(h, file, layer, "seats")


def maps(h: ModuleType, file: Path, data: dict, key: str) -> list[dict]:
    """The maps in `data[key]`, itself a map or not set."""
    found = data.get(key) or {}
    if not isinstance(found, dict) or not all(isinstance(v, (dict, type(None))) for v in found.values()):
        raise h.HqError(f"{file}: {key} must be a map of maps")
    return [v for v in found.values() if v]


def signature(path: Path) -> tuple:
    """What tells a change of a file, its mode or a link to it. A failed read is an answer too: absent is not denied."""
    def read(stat) -> tuple:
        try:
            st = stat(path)
        except OSError as e:
            return (e.errno,)
        return st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns
    return read(os.lstat), read(os.stat)


class Serving:
    """check()'s answer for a running hq web, kept until a watched file changes."""

    def __init__(self, h: ModuleType, factories: list[dict], hq: str | None):
        self.h, self.roots, self.hq, self.lock = h, [f["root"] for f in factories], hq, threading.Lock()
        self.fault: Fault | None = None  # why hq web is stopped
        self.refused: dict[Path, str] = {}
        self.names: dict[Path, str] = {}  # each root as its runs record it (org.factory_name)
        self.shared: set[str] = set()
        self.legacy = {r for r in self.roots if h.is_legacy(r)}
        self.watch: list[Path] = []
        self.sig: tuple | None = None
        self.at = 0.0

    def refresh(self, force: bool = False) -> bool:
        """check() again when `force`, a watched file changed or TTL passed; True when the answer changed. A fault stays
        until a later call finds none, and each call looks."""
        with self.lock:
            sig = tuple(map(signature, self.watch))
            if not force and self.sig == sig and time.monotonic() - self.at < TTL:
                return False
            was = self.fault, self.refused, self.shared
            try:
                found = check(self.h, self.roots, self.hq, self.legacy)
            except Fault as e:
                if str(e) != str(self.fault):
                    self.say(f"stopped until this is fixed: {e}")
                self.fault, self.sig = e, None
                return was[0] is None
            if self.fault:
                self.say("the cause is fixed, so it serves again")
            self.fault, self.refused, self.names, self.shared = None, {
                r: why for r, why in found["refused"].items() if r in self.roots}, found["names"], found["shared"]
            self.legacy = {r for r in self.roots if self.h.is_legacy(r)}
            # The signature was taken before the read, so a change during it is read again next time.
            self.sig, self.watch, self.at = sig if found["watch"] == self.watch else None, found["watch"], time.monotonic()
            return was != (None, self.refused, self.shared)

    def say(self, text: str):
        print(self.h.compat.redact_text(self.h, f"hq web: {text}"), file=sys.stderr, flush=True)

    def serves(self, factory: dict | None) -> bool:
        return self.fault is None and (factory is None or factory["root"] not in self.refused)

    def is_shared(self, repo: str) -> bool:
        return repo.casefold() in self.shared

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
