"""`hq org` and the HQ: the organization repo that runs one or more factories (#283).

An HQ is its own git repo. Its `org.yml` holds what code can check: the factories it runs, its data rules (`jev`,
`hosted_agents`), its enforceable principles (`different_vendors`, `zero_human_merge`), optional `owners`, optional
`docs` (relative Markdown steering docs for rules only a model can follow) and optional `vault` entry names. An HQ
has no brain. Each host points at its HQ checkout with `hq:` in ~/.config/hq/factories.yml, $HQ_ORG or --hq, may
register more HQs under `hqs:` there (hosts.py), and maps factory checkouts with `paths:` or finds them beside the HQ
checkout, so machine paths stay local.

A factory belongs to an HQ when its hq.yml says `hq: owner/name`, or when the host's HQ lists the factory. A factory
under an HQ cannot loosen the HQ's rules, and every run reads the HQ checkout without writing to it.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import stat
import subprocess
import sys
from collections import namedtuple
from pathlib import Path
from typing import TYPE_CHECKING

from hq_engine import identity, settings
from hq_engine.settings import DATA_RULES, ORG_FILE, PRINCIPLES

if TYPE_CHECKING:
    from types import ModuleType

CONTEXT_FILE = "hq-context.json"  # in a run's <git-dir>/jflow/<N>/, written by hq conduct and hq web run launch
STANDALONE_FILE = "hq-standalone.json"  # there instead when the run's factory has no HQ: {"factory": its name}
HOW_TO_POINT = "set `hq: /path/to/hq-checkout` in ~/.config/hq/factories.yml, set $HQ_ORG, or pass --hq"


# ---------------------------------------------------------------- org.yml


def load_org(h: ModuleType, hq_dir: Path) -> dict:
    org, errors = settings.read_org(hq_dir)
    if errors:
        raise h.HqError(f"HQ at {hq_dir} is invalid; run `hq org check {hq_dir}`:\n" + "\n".join(errors))
    return org


def init_org(h: ModuleType, dest: Path, name: str | None, factories: list[str]) -> list[str]:
    """Scaffold an HQ repo: org.yml with the strict defaults and a git repo. Refuses to overwrite an org.yml."""
    dest = dest.resolve()
    if (dest / ORG_FILE).exists():
        raise h.HqError(f"{dest / ORG_FILE} exists; edit it, or pick an empty folder")
    bad = [f for f in factories if not h.REPO_RE.fullmatch(f)]
    if bad:
        raise h.HqError(f"--factory {bad[0]} must be owner/name")
    dest.mkdir(parents=True, exist_ok=True)
    lines = ["# An HQ: the organization that runs these factories. `hq org check` validates this file (#283).",
             "schema_version: 1", f"name: {json.dumps(name or dest.name)}",
             f"factories: {json.dumps(factories)}  # owner/name of each factory repo this HQ runs",
             "# Data rules: false means no factory may turn it on.",
             "jev: false", "hosted_agents: false",
             "# Principles every factory keeps.",
             "different_vendors: true  # a check seat never runs on the build seat's vendor",
             "zero_human_merge: false  # no work merges without a human",
             "docs: []  # Markdown steering docs in this repo for rules only a model can follow, such as BRAND.md",
             "vault: []  # names of secret entries, such as STRIPE_KEY; never the values"]
    (dest / ORG_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")
    made = [str(dest / ORG_FILE)]
    if not (dest / ".git").exists():
        subprocess.run(["git", "-C", str(dest), "init", "--quiet"], check=True)
        made.append(str(dest / ".git"))
    return made


# ---------------------------------------------------------------- the host: factories.yml


def read_host(h: ModuleType) -> dict:
    """factories.yml, checked: settings.read_host."""
    return settings.read_host()


def host_hq(h: ModuleType, explicit: str | None = None, host: dict | None = None) -> tuple[Path | None, str | None]:
    """(HQ checkout, where it came from): --hq, then $HQ_ORG, then factories.yml `hq:`; (None, None) when no HQ is
    configured. A configured checkout that is missing stops: a run never goes on without its HQ."""
    host = read_host(h) if host is None else host
    for source, value, base in (("--hq", explicit, Path.cwd()), ("$HQ_ORG", os.environ.get("HQ_ORG"), Path.cwd()),
                                (f"{h.factories_file()} hq", host.get("hq"), None)):
        if not value:
            continue
        path = settings.host_path(value) if base is None else h.resolved(base / settings.expand(value, source))
        if not os.path.isfile(path / ORG_FILE):
            raise h.HqError(f"{source} points at {path}, which is not an HQ checkout (no {ORG_FILE}); clone your HQ "
                            f"repo there or fix {source}")
        return path, source
    return None, None


def factory_place(h: ModuleType, hq_dir: Path, repo: str, host: dict) -> Path:
    """Where a factory's checkout belongs, no symlink followed: its folder under factories.yml `paths:`, else one with
    the repo's name beside the HQ checkout."""
    raw = next((raw for key, raw in (host.get("paths") or {}).items() if key.casefold() == repo.casefold()), None)
    return h.factories_file().parent / settings.expand(raw, repo) if raw else hq_dir.parent / repo.split("/")[1]


def factory_checkout(h: ModuleType, hq_dir: Path, repo: str, host: dict, beside: dict | None = None) -> Path | None:
    """A factory's local checkout: the folder factories.yml `paths:` maps it to, then a git checkout beside the HQ
    checkout whose origin is the repo; None when neither has it. `beside` keeps the remotes found for the next call of
    one loop. A sibling that cannot be read is passed over."""
    for key, raw in (host.get("paths") or {}).items():
        if key.casefold() == repo.casefold():
            path = settings.host_path(raw)
            return path if os.path.isdir(path) else None
    beside = {} if beside is None else beside
    if not beside:
        # A linked worktree's .git is a file; it counts too, after any main checkout of the same repo.
        for sibling in sorted(hq_dir.parent.iterdir(), key=lambda p: (not os.path.isdir(p / ".git"), p.name)):
            if os.path.exists(sibling / ".git"):
                with contextlib.suppress(identity.Broken):
                    seen = identity.glance(sibling)
                    beside.setdefault(seen.repo, []).append(seen)
    for seen in beside.get(repo.casefold(), []):
        with contextlib.suppress(identity.Broken):
            return identity.inspect(seen.path, seen).path
    return None


def org_factories(h: ModuleType, explicit: str | None = None) -> tuple[Path, list[tuple[str, Path | None]]]:
    """(HQ checkout, [(owner/name, local checkout or None)]) for each factory the one HQ lists that --hq, $HQ_ORG or
    `hq:` selects. HQs only registered under `hqs:` never count here."""
    host = read_host(h)
    hq_dir, _ = host_hq(h, explicit, host)
    org = None
    if not hq_dir:
        raise h.HqError(f"no HQ is configured, so hq does not know your factories; {HOW_TO_POINT}")
    if h.hosts.registered(host):
        chosen = h.hosts.organizations(h, explicit, host)[0]
        if chosen["reason"]:
            raise h.HqError(h.hosts.refusal(chosen))
        hq_dir, org = chosen["path"], chosen["org"]
    org = org or load_org(h, hq_dir)
    beside: dict = {}
    return hq_dir, [(repo, factory_checkout(h, hq_dir, repo, host, beside)) for repo in org["factories"]]


# ---------------------------------------------------------------- a factory under its HQ

def mapped(h: ModuleType, found: identity.Identity, host: dict) -> list[str]:
    """The repos factories.yml `paths:` gives a main checkout to, when git names no origin for it."""
    if found.repo:
        return []
    return sorted({key.casefold() for key, raw in (host.get("paths") or {}).items() if settings.host_path(raw) == found.main})


def named(h: ModuleType, found: identity.Identity, host: dict) -> str | None:
    """The owner/name of the factory at a checkout: its git origin, else the factories.yml `paths:` key that maps it. Two
    keys for one folder stop: which one counts would decide its HQ and vault scope."""
    names = mapped(h, found, host)
    if len(names) > 1:
        raise h.HqError(f"{h.factories_file()}: paths gives {found.main} to more than one repo: {', '.join(names)}; keep one")
    return found.repo or (names[0] if names else None)


def factory_repo(h: ModuleType, root: Path, host: dict, active: bool = False) -> str | None:
    """`named` for the factory at `root`, by its main checkout. For the `active` factory a linked worktree that git cannot
    read stops too: without its origin it would run without its HQ's rules."""
    return named(h, identity.inspect(root if active else h.main_checkout(root)), host)


def factory_name(h: ModuleType, root: Path, repo: str | None) -> str:
    """What a factory's runs record it as: `factory_repo`'s answer, else its main checkout's path; casefolded."""
    return (repo or str(h.main_checkout(root))).casefold()


def scoped(h: ModuleType, org: dict, there: identity.Identity, registered: bool) -> dict:
    """The org.yml that applies from the HQ checkout `there`. The scope of an HQ without a GitHub origin or an entry under
    `hqs:` is its main checkout's folder, so its vault names are that one's too: a branch cannot add a name."""
    if registered or there.repo or not there.linked:
        return org
    main = load_org(h, there.main) if h.present(there.main / ORG_FILE) else {}
    return {**org, "vault": main.get("vault") or []}


def resolve(h: ModuleType, root: Path, explicit: str | None = None, need_checkout: bool = True,
            host: dict | None = None) -> dict | None:
    """The HQ that applies to the factory at `root`, as {repo, path, scope, source, org, factory}, or None when the
    factory is standalone. Without a local HQ checkout a factory that declares `hq:` stops when `need_checkout`, and
    is None otherwise, so `hq check all` checks the syntax alone. On a host with registered HQs the one that lists the
    factory applies, whichever `hq:` names, and a claim hq cannot settle stops (hosts.owner)."""
    declared = h.load_instance(root).get("hq")
    host = read_host(h) if host is None else host
    registered, found = h.hosts.registered(host), None
    hq_dir, source = (None, None) if registered else host_hq(h, explicit, host)
    repo = factory_repo(h, root, host, active=True)
    if registered:
        found = h.hosts.owner(h, repo, declared, h.hosts.organizations(h, explicit, host),
                              bool(explicit or os.environ.get("HQ_ORG")))
        if not found and not declared:
            return None
        hq_dir, source = (found["path"], found["source"]) if found else (None, None)
    if not hq_dir:
        if declared and need_checkout:
            raise h.HqError(f"hq.yml says this factory belongs to HQ {declared}, but this host has no HQ checkout; "
                            f"{HOW_TO_POINT}")
        return None
    org = found["org"] if found else load_org(h, hq_dir)  # the copy that made it the owner
    listed = bool(repo) and repo in (f.casefold() for f in org["factories"])
    if not declared and not listed:
        return None
    there, hq_id = identity.inspect(hq_dir), found["id"] if found and found["registered"] else None
    org = scoped(h, org, there, bool(hq_id))
    return {"id": hq_id, "repo": there.repo, "path": hq_dir,
            "scope": found["vault_scope"] if found else there.repo or str(there.main), "source": source, "org": org,
            "factory": repo, "declared": declared, "listed": listed}


def vendor_file(h: ModuleType, root: Path) -> Path | None:
    """The one file that holds a factory's different_vendors: its roster.yml, else its own .jflow/config.json, which a
    roster.yml makes irrelevant, so hq then never opens it. None when it has neither."""
    return next((p for p in (root / "roster.yml", root / ".jflow" / "config.json") if h.present(p)), None)


def read_vendor_file(h: ModuleType, root: Path) -> tuple[Path | None, dict]:
    """(vendor_file, what it holds). One that cannot be read, or whose different_vendors is not true or false, stops: it
    may turn off a rule its HQ sets."""
    path = vendor_file(h, root)
    try:
        return path, (path and (settings.read_roster(root) if path.name == "roster.yml" else settings.read_jflow(path))) or {}
    except settings.BadSettings as e:
        raise h.HqError(f"{e}, so hq cannot tell whether it keeps the HQ's different_vendors rule") from None


def vendors_off(h: ModuleType, root: Path) -> Path | None:
    """The factory's own file when it leaves different_vendors false, else None: the key defaults to true. What a run
    gets is policy.effective_jflow_config's to say."""
    path, data = read_vendor_file(h, root)
    return path if data.get("different_vendors") is False else None


def violations(h: ModuleType, root: Path, hq: dict, zero_human_merge: bool = False) -> list[str]:
    """Each way the factory at `root` breaks its HQ: a mismatched or missing link, a data rule or principle it
    loosens, or owners its HQ does not have."""
    org, name = hq["org"], hq["repo"] or str(hq["path"])
    errors = []
    if hq["declared"] and not hq["repo"]:
        errors.append(f"hq.yml says hq: {hq['declared']}, but the HQ checkout at {hq['path']} has no GitHub origin, "
                      "so hq cannot match them; set its origin")
    elif hq["declared"] and hq["declared"].casefold() != hq["repo"]:
        errors.append(f"hq.yml says hq: {hq['declared']}, but this host's HQ ({hq['source']}) is {hq['repo']}; "
                      f"fix hq.yml hq, or {HOW_TO_POINT}")
    if not hq["listed"]:
        errors.append(f"this factory ({hq['factory'] or 'no GitHub origin'}) is not in HQ {name} org.yml factories; "
                      "add it there, or map its checkout under `paths:` in ~/.config/hq/factories.yml")
    cfg = h.load_instance(root)
    errors += [f"hq.yml: {key}: true, but HQ {name} sets {key}: false; a factory cannot loosen its HQ's data rules"
               for key in DATA_RULES if org[key] is False and cfg.get(key) is True]
    errors += settings.check_repo_rules(cfg, org)
    off = vendors_off(h, root) if org["different_vendors"] else None
    if off:
        errors.append(f"{off}: different_vendors: false, but HQ {name} sets different_vendors: true; a factory "
                      "cannot loosen its HQ's principles")
    if zero_human_merge and org["zero_human_merge"] is False:
        errors.append(f"--zero-human-merge: HQ {name} sets zero_human_merge: false, so every merge waits for a human")
    if isinstance(org.get("owners"), list) and isinstance(cfg.get("owners"), list):
        extra = sorted(str(o) for o in cfg["owners"] if str(o).casefold() not in {str(x).casefold() for x in org["owners"]})
        if extra:
            errors.append(f"hq.yml: owners {', '.join(extra)} are not owners of HQ {name}; a factory's owners must "
                          "be HQ owners")
    return errors


def enforce(h: ModuleType, root: Path, explicit: str | None = None, zero_human_merge: bool = False,
            need_checkout: bool = True, host: dict | None = None) -> dict | None:
    """The factory's HQ after checking it keeps every HQ rule, or None for a standalone factory. Raises HqError
    naming each broken rule, before the caller starts anything. policy.evaluate_launch judges what a run will read."""
    hq = resolve(h, root, explicit, need_checkout, host)
    if hq is None:
        return None
    errors = violations(h, root, hq, zero_human_merge)
    if errors:
        raise h.HqError("\n".join(f"HQ rule: {e}" for e in errors))
    return hq


def enforce_labels(h: ModuleType, hq: dict | None, repo: str, number: int) -> None:
    """Refuse repo#number when its HQ sets zero_human_merge: false and the issue has the zero-human-merge label (#291).
    Reads the labels fresh, so every start and resume sees a label added since; labels it cannot read refuse too."""
    if hq is None or hq["org"]["zero_human_merge"] is not False:
        return
    name, issue = hq["repo"] or str(hq["path"]), f"{repo}#{number}"
    unread = (f"HQ rule: HQ {name} sets zero_human_merge: false, so hq checks {issue} for the {h.ZERO_HUMAN_MERGE} "
              "label before it starts work, but")
    try:
        data = h.gh("issue", "view", str(number), "--repo", repo, "--json", "labels", parse_json=True)
    except h.HqError as e:
        raise h.HqError(f"{unread} it could not read the issue: {str(e).splitlines()[0] if str(e) else 'gh failed'}; "
                        "fix gh's access to the repo and try again") from None
    except ValueError:
        raise h.HqError(f"{unread} gh's answer was not JSON; try again") from None
    labels = data.get("labels") if isinstance(data, dict) else None
    if not isinstance(labels, list) or not all(
        isinstance(x, dict) and isinstance(x.get("name"), str) and x["name"].strip() for x in labels
    ):
        raise h.HqError(f"{unread} gh's answer had no list of labels; try again")
    if any(x["name"].strip().casefold() == h.ZERO_HUMAN_MERGE for x in labels):
        raise h.HqError(f"HQ rule: {issue} has the {h.ZERO_HUMAN_MERGE} label, but HQ {name} sets "
                        f"zero_human_merge: false, so every merge waits for a human; remove the label to run it")


def context(h: ModuleType, hq: dict | None) -> dict | None:
    """The resolved HQ a run sees, JSON-ready: what `hq context --json` prints and runs record."""
    if hq is None:
        return None
    org = hq["org"]
    head = subprocess.run(["git", "-C", str(hq["path"]), "rev-parse", "--verify", "--quiet", "HEAD"],
                          capture_output=True, text=True).stdout.strip() or None
    return {"repo": hq["repo"], "path": str(hq["path"]), "source": hq["source"], "head": head, "name": org["name"],
            "factory": hq["factory"],
            "hq_id": hq.get("id") or (h.hosts.org_id(None, root, hq["path"]) if not hq["repo"] and (root := h.hosts.root_commit(hq["path"])) else None),
            "policy": {key: org[key] for key in (*DATA_RULES, *PRINCIPLES)},
            "owners": [str(o) for o in org.get("owners") or []],
            "docs": {entry: str(hq["path"] / entry) for entry in org.get("docs") or []},
            "vault": list(org.get("vault") or [])}


OWNED, FOREIGN, UNKNOWN, UNREADABLE = "owned", "foreign", "unknown", "unreadable"
SAYS_WHO = ("factory", "repo", "path", "hq_id", "origin_unknown")  # what no later launch changes in an owner record
PINS = ("release-compatibility.json", "vendor-rule-config.json", "trial.json", "trial-config.json", "roster-config.json")  # from getting it ready
RUN_FILES = {"conductor.jsonl", "conductor.lock", "conductor-events.jsonl", "outbox.jsonl", *PINS}  # any one: a run was started
Run = namedtuple("Run", "status folders records started why checkout")  # `records`: each owner record's text by file, `started`: files that show a run


class NotOurs(settings.HqError):
    """A run that this factory may not touch. The text names its owner and folder, so hq web shows it to nobody."""


def run_viewer(h: ModuleType, root: Path, hq: dict | None, host: dict | None = None) -> dict:
    """What owner records are held against: the factory at `root` and its HQ, org.resolve's answer. Plain data, to keep."""
    host = read_host(h) if host is None else host
    first = hq and (next((e["root_commit"] for e in host.get("hqs") or [] if e["id"] == hq["id"]), None) or h.hosts.root_commit(hq["path"]))
    return {"factory": (hq and hq["factory"]) or factory_name(h, root, factory_repo(h, root, host)), "registered": h.hosts.registered(host),
            "folder": str(h.main_checkout(root)).casefold(),
            "hq": hq and {"repo": hq["repo"], "path": str(hq["path"]), "id": hq["id"], "root": first and h.hosts.org_id(None, first, hq["path"])}}


def _judge(data: dict, alone: bool, me: dict) -> str:
    """Whose one record is, `alone` for a standalone factory's. Another factory or HQ wins over what hq cannot tell."""
    factory, repo, path, known, lost = said = [data.get(k) for k in SAYS_WHO]
    if not {*map(type, said[:4])} <= {str, type(None)} or type(lost) not in (bool, type(None)) or (
            not factory or repo or path or known if alone else not path):  # a standalone one names no HQ
        raise ValueError("a damaged owner record")
    factory, repo, hq = (factory or "").casefold(), (repo or "").casefold(), me["hq"]
    if alone != (hq is None) or factory not in ("", me["factory"], me["folder"]) or (repo and repo != hq["repo"]) or (
            not repo and known and hq["root"] and known not in (hq["id"], hq["root"])):  # with no root commit hq cannot say that
        return FOREIGN
    same = alone or repo or (known and not hq["repo"] and (known == hq["id"] or (known, path) == (hq["root"], hq["path"])))
    return OWNED if same and not lost and factory == me["factory"] and re.fullmatch(r"[\w.-]+/[\w.-]+", factory) else UNKNOWN


def folder_names(folder: Path | str) -> list[str]:
    """What a folder holds. Only one that is not there is empty: a link in its place, or one hq cannot list, raises."""
    if os.path.islink(folder):
        raise OSError(0, "it is a link", str(folder))
    with contextlib.suppress(FileNotFoundError, NotADirectoryError):
        return sorted(os.listdir(folder))
    return []


def run_folders(common: Path) -> dict[int, tuple[list[Path], list[Path]]]:
    """By issue: its run folders, the archived one first, and beside them the other numbered ones in a worktree on its branch."""
    found: dict[int, tuple[list[Path], list[Path]]] = {}
    for base in (f"{common}", *(f"{common}/worktrees/{name}" for name in folder_names(f"{common}/worktrees"))):
        runs = [(int(n), Path(f"{base}/jflow/{n}")) for n in folder_names(f"{base}/jflow") if n.isascii() and n.isdigit()]
        for number, run in runs:
            found.setdefault(number, ([], []))[0].append(run)
        asked = f"{base}/HEAD" if runs and base != f"{common}" else os.devnull  # no run there: its branch does not matter
        with contextlib.suppress(FileNotFoundError), open(asked, "rb", buffering=0) as head:
            for on in re.findall(rb"\Aref: refs/heads/jflow/(\d+)\s*\Z", head.read()):
                found.setdefault(int(on), ([], []))[1].extend(run for number, run in runs if number != int(on))
    return found


def read_run(h: ModuleType, checkout: Path, number: int, me: dict, found: dict | None = None, pins=()) -> Run:
    """Whose an issue's run is, from all its folders, or `found`, run_folders' answer. Whatever is wrong there makes it unreadable."""
    folders, records, said, started, at = [], {}, {}, set(), checkout
    try:
        folders, beside = (run_folders((identity.layout(checkout) or (checkout,))[-1]) if found is None else found).get(number, ([], []))
        for at in (*folders, *beside):
            held = folder_names(at)
            for name in {CONTEXT_FILE, STANDALONE_FILE, "conductor.jsonl"}.intersection(held):
                with open(at / name, encoding="utf-8", newline="", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
                    if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                        raise OSError(0, "it is not a regular file", str(at / name))
                    if name != "conductor.jsonl":
                        data = json.loads(records.setdefault(at / name, f.read()))
                        said[at / name] = _judge(data, name == STANDALONE_FILE, me), name, *(str(data.get(k)) for k in SAYS_WHO)
            started.update({at / name for name in held if at in folders and name in {CONTEXT_FILE, STANDALONE_FILE, *RUN_FILES}}.difference(pins))
    except (OSError, ValueError, AttributeError, RecursionError, identity.Broken) as e:
        why = h.denied(e) if isinstance(e, OSError) else f"{at} has a damaged owner record or a broken checkout"
        return Run(UNREADABLE, folders, records, started, f"cannot be read: {why}. Its folders: {', '.join(map(str, folders))}", checkout)
    own = {who for file, who in said.items() if file.parent in folders}  # a run beside it can refuse this one, never prove it
    kinds = {who[0] for who in said.values() if who in own or who[0] != OWNED} or {UNKNOWN}
    where = " and ".join(str(f.parent) for f, who in said.items() if f.parent in folders or who[0] in kinds) or ", ".join(map(str, folders))
    if len(kinds) > 1 or len(own) > 1:
        return Run(UNREADABLE, folders, records, started, f"has owner records that disagree, in {where}", checkout)
    why = f"has no owner that hq can verify, in {where}"
    for _, name, factory, repo, path, *_ in (who for who in said.values() if who[0] == FOREIGN):
        why = f"belongs to factory {factory} of {'no HQ' if name == STANDALONE_FILE else f'HQ {path}' if repo == 'None' else f'HQ {repo}'}, as {where} says"
    return Run(kinds.pop(), folders, records, started, why, checkout)


def run_owner_status(h: ModuleType, checkout: Path, number: int, root: Path, hq: dict | None, *, host: dict | None = None) -> str:
    """Whose an issue's run is, live, pruned or without a log: one of the four above. Offline, and never a guess from hq.yml `repos`."""
    return read_run(h, checkout, number, run_viewer(h, root, hq, host)).status


def enforce_run_owner(h: ModuleType, checkout: Path, number: int, root: Path, hq: dict | None, *, host: dict | None = None, pins=()) -> Run:
    """The issue's run, once this factory may go on with it or start the first one, else NotOurs. `pins`: files of the caller's own launch."""
    run = read_run(h, checkout, number, me := run_viewer(h, root, hq, host), pins=pins)
    if run.status in (FOREIGN, UNREADABLE) or (run.status == UNKNOWN and run.started and me["registered"]):  # without a registry, a run nobody can prove goes on
        raise NotOurs(f"the jflow/{number} run in {checkout} {run.why}, so hq leaves it as it is")
    return run


def current_run(h: ModuleType, root: Path, repo: str, number: int, explicit: str | None, at: Path | None = None,
                need_hq=True, pins=(), began=()) -> Run:
    """enforce_run_owner for what counts now: before hq touches a run, and with the checkout `at` then after every wait.
    `began`: the git folders that a run hq web still holds came from, wherever the repo is mapped to now."""
    for common in began:
        enforce_run_owner(h, common, number, root, resolve(h, root, explicit, need_hq))
    try:
        checkout = h.find_checkout(root, repo)
    except h.NoCheckout as e:
        if at or isinstance(e, h.BrokenCheckout):
            raise
        return Run(UNKNOWN, [], {}, set(), "has no checkout here", None)
    if at and settings.resolved(at) != settings.resolved(checkout):
        raise NotOurs(f"the checkout of {repo} is {checkout} now and was {at} before, so hq leaves the jflow/{number} run as it is")
    return enforce_run_owner(h, checkout, number, root, resolve(h, root, explicit, need_hq), pins=pins)


def run_visible(h: ModuleType, run: Run, me: dict) -> bool:
    """Whether hq web may show a run. On a host with registered HQs, one without a provable owner is finished history only."""
    if run.status != UNKNOWN or not me["registered"]:
        return run.status in (OWNED, UNKNOWN)
    last = [([x for x in h.read_jsonl(f / "conductor.jsonl") if x.get("step") == "conductor"] or [{}])[-1] for f in run.folders]
    return all((x.get("event"), x.get("exit")) == ("stop", 0) for x in last) and not any(f.parents[2].name == "worktrees" or h.wake._is_flock_held(f / "conductor.lock") for f in run.folders)


def run_withheld(h: ModuleType, run: Run, me: dict) -> bool:
    """Whether a run also keeps back the chats and files linked to its issue. Pins alone are a launch getting ready."""
    return not run_visible(h, run, me) and (run.status != UNKNOWN or any(f.name not in PINS for f in run.started))


def write_context(h: ModuleType, root: Path, repo: str, run_dir: Path, hq: dict | None, explicit: str | None, seen: Run, undo) -> None:
    """Record whose run it is, last of all before it starts, unless that changed since `seen`, from before the launch wrote. It never changes an owner."""
    now = current_run(h, root, repo, int(run_dir.name), explicit, seen.checkout, pins=() if seen.started else [run_dir / name for name in PINS])
    if (now.status, now.records, not now.started) != (seen.status, seen.records, not seen.started) or (
            run_viewer(h, root, hq) != run_viewer(h, root, resolve(h, root, explicit))):
        raise NotOurs(f"the owner of the run in {run_dir}, or this factory's HQ, changed while hq got it ready, so nothing was started")
    file = run_dir / (CONTEXT_FILE if hq else STANDALONE_FILE)
    old = seen.records.get(file) or next((text for f, text in seen.records.items() if f.parent in seen.folders), None)
    if seen.status == OWNED or not old:
        data = context(h, hq) if hq else {"factory": factory_name(h, root, factory_repo(h, root, read_host(h)))}
        said = json.loads(old) if old else {**data, "origin_unknown": True} if seen.started else data
        old = json.dumps({**said, **{k: v for k, v in data.items() if k not in SAYS_WHO}}, indent=2) + "\n"
    if old != seen.records.get(file):
        undo.keep(file)
        h.hosts.write_text(file, old, 0o666)


def cmd_org(h: ModuleType, a) -> None:
    if a.org_cmd == "init":
        for path in init_org(h, Path(a.dir), a.name, a.factory or []):
            print(path)
        print("hq: HQ ready; list it on each host with `hq: <this folder>` in ~/.config/hq/factories.yml, and set "
              "`hq: owner/name` in each factory's hq.yml; to add it beside another HQ, commit it and run "
              "`hq org register`", file=sys.stderr)
        return
    hq_dir = settings.resolved(Path(a.dir)) if a.dir else host_hq(h, a.hq)[0] or Path.cwd()
    errors = settings.check_org(hq_dir)
    if errors:
        print(h.redact("\n".join(errors)))
        raise SystemExit(1)
    print(f"org check passed: {hq_dir}")
