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

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

ORG_FILE = "org.yml"
CONTEXT_FILE = "hq-context.json"  # in a run's <git-dir>/jflow/<N>/, written by hq conduct and hq web run launch
STANDALONE_FILE = "hq-standalone.json"  # there instead when the run's factory has no HQ: {"factory": its name}
# Any of these in a run's folder means a run was there, so its factory must be on record (run_owner).
RUN_STATE = {"conductor.jsonl", "conductor.lock", "conductor-events.jsonl", "outbox.jsonl", "snapshot.json"}
DATA_RULES = ("jev", "hosted_agents")  # false in org.yml: no factory may turn it on
PRINCIPLES = ("different_vendors", "zero_human_merge")
REQUIRED = ("schema_version", "name", "factories", *DATA_RULES, *PRINCIPLES)
OPTIONAL = ("owners", "docs", "vault")
RETIRED_HOST_KEYS = {
    "factories": "the factory list moved to your HQ repo: list each factory as owner/name under `factories:` in its "
                 "org.yml (`hq org init` makes one), then set `hq: /path/to/hq-checkout` in this file and map "
                 "checkouts under `paths:` when they are not beside it",
    "brains": "upstream brains are retired, so no factory reads another factory's brain; delete `brains:`. "
              "Shared rules go in your HQ repo's org.yml and its docs, which `hq: /path/to/hq-checkout` here points at",
}
HOW_TO_POINT = "set `hq: /path/to/hq-checkout` in ~/.config/hq/factories.yml, set $HQ_ORG, or pass --hq"


# ---------------------------------------------------------------- org.yml

def read_org(h: ModuleType, hq_dir: Path) -> tuple[dict | None, list[str]]:
    path = hq_dir / ORG_FILE
    if not os.path.isfile(path):  # False, not an error, in a folder hq may not open: another HQ's stops no one else
        return None, [f"{hq_dir}: no {ORG_FILE}; `hq org init` makes one"]
    try:
        data = h.yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, h.yaml.YAMLError) as e:
        return None, [f"{ORG_FILE}: cannot read: {type(e).__name__}"]
    if not isinstance(data, dict):
        return None, [f"{ORG_FILE}: must be a map"]
    return data, []


def check_org(h: ModuleType, hq_dir: Path) -> list[str]:
    """Every error in an HQ repo: org.yml's schema, a brain anywhere, a doc path outside the repo, a vault entry that
    is not a name, and any line that looks like a secret. A secret value is never repeated."""
    hq_dir = hq_dir.resolve()
    data, errors = read_org(h, hq_dir)
    if os.path.exists(hq_dir / "brain"):
        errors.append("brain/: an HQ has no brain; brains live in factories, so move it into one and delete it here")
    errors += [e for e in h.check_secrets(hq_dir, [hq_dir / ORG_FILE]) if e not in errors]  # read_org said it too
    if data is None:
        return errors
    if "brain" in data:
        errors.append(f"{ORG_FILE}: brain: an HQ has no brain; brains live in factories, so remove the key")
    unknown = sorted(str(k) for k in data if k not in (*REQUIRED, *OPTIONAL, "brain"))
    if unknown:
        errors.append(f"{ORG_FILE}: unknown key {', '.join(unknown)} (use {', '.join((*REQUIRED, *OPTIONAL))})")
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        errors.append(f"{ORG_FILE}: schema_version must be 1")
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        errors.append(f"{ORG_FILE}: name must be non-empty text")
    errors += [f"{ORG_FILE}: {key} must be true or false" for key in (*DATA_RULES, *PRINCIPLES)
               if type(data.get(key)) is not bool]
    factories = data.get("factories")
    if not isinstance(factories, list):
        errors.append(f"{ORG_FILE}: factories must be a list of owner/name")
    else:
        seen = set()
        for entry in factories:
            if not isinstance(entry, str) or not h.REPO_RE.fullmatch(entry):
                errors.append(f"{ORG_FILE}: factories entry {h.redact(repr(entry))} must be owner/name")
            elif entry.casefold() in seen:
                errors.append(f"{ORG_FILE}: factories lists {entry} twice")
            else:
                seen.add(entry.casefold())
    if "owners" in data:
        errors += [e.replace("hq.yml", ORG_FILE) for e in h.check_owners(data["owners"])]
    if "docs" in data:
        errors += check_docs(hq_dir, data["docs"])
    if "vault" in data:
        errors += h.vault.check_names(h, f"{ORG_FILE}: vault", data["vault"])
    return errors


def check_docs(hq_dir: Path, docs) -> list[str]:
    if not isinstance(docs, list):
        return [f"{ORG_FILE}: docs must be a list of Markdown paths inside the HQ repo"]
    errors = []
    for entry in docs:
        if not isinstance(entry, str) or not entry.strip():
            errors.append(f"{ORG_FILE}: docs entry {entry!r} must be a relative Markdown path")
            continue
        path = Path(entry)
        target = (hq_dir / path).resolve()
        if path.is_absolute() or entry.startswith("~") or not target.is_relative_to(hq_dir):
            errors.append(f"{ORG_FILE}: docs entry {entry} leaves the HQ repo; list paths inside it")
        elif path.suffix.lower() != ".md":
            errors.append(f"{ORG_FILE}: docs entry {entry} must be a Markdown (.md) file")
        elif not os.path.isfile(target):
            errors.append(f"{ORG_FILE}: docs entry {entry} does not exist in the HQ repo")
    return errors


def load_org(h: ModuleType, hq_dir: Path) -> dict:
    errors = check_org(h, hq_dir)
    if errors:
        raise h.HqError(f"HQ at {hq_dir} is invalid; run `hq org check {hq_dir}`:\n" + "\n".join(errors))
    return read_org(h, hq_dir)[0]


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

def read_host(h: ModuleType, retired: tuple[str, ...] = tuple(RETIRED_HOST_KEYS)) -> dict:
    """~/.config/hq/factories.yml as a map, {} when absent or blank. `hq`, `paths`, `hqs` and `retired_scopes` are
    checked; a key in `retired` stops with its migration error."""
    file = h.factories_file()
    if not file.is_file():
        return {}
    try:
        text = file.read_text(encoding="utf-8")
        data = h.yaml.safe_load(text)
    except (OSError, UnicodeError, h.yaml.YAMLError) as e:
        raise h.HqError(f"{file}: cannot read: {type(e).__name__}") from e
    if data is None and not any(line.strip() and not line.lstrip().startswith("#") for line in text.splitlines()):
        return {}  # a blank or comment-only file; null, ~, [], false, 0 or "" are not mappings and are refused below
    if not isinstance(data, dict):
        raise h.HqError(f"{file}: must be a mapping with `hq:`, `hqs:`, `paths:`, `chat_permissions:` or `t3:`")
    errors = [f"{file}: `{key}:` is retired (#283): {RETIRED_HOST_KEYS[key]}" for key in retired if key in data]
    if "hq" in data and (not isinstance(data["hq"], str) or not data["hq"].strip()):
        errors.append(f"{file}: hq must be the path of your HQ checkout")
    paths = data.get("paths")
    if "paths" in data and not isinstance(paths, dict):
        errors.append(f"{file}: paths must map owner/name to a local checkout path")
    for repo, path in paths.items() if isinstance(paths, dict) else []:
        if not isinstance(repo, str) or not h.REPO_RE.fullmatch(repo) or not isinstance(path, str) or not path.strip():
            errors.append(f"{file}: paths entry {h.redact(repr(repo))} must map owner/name to a local checkout path")
    errors += [f"{file}: {e}" for e in h.hosts.check_registry(h, data.get("hqs"), data.get("retired_scopes"))]
    if errors:
        raise h.HqError("\n".join(errors))
    return data


def host_path(h: ModuleType, raw: str) -> Path:
    """A path from factories.yml: ~ expands, and a relative path counts from the file's folder."""
    return (h.factories_file().parent / Path(raw).expanduser()).resolve()


def host_hq(h: ModuleType, explicit: str | None = None, host: dict | None = None) -> tuple[Path | None, str | None]:
    """(HQ checkout, where it came from): --hq, then $HQ_ORG, then factories.yml `hq:`; (None, None) when no HQ is
    configured. A configured checkout that is missing stops: a run never goes on without its HQ."""
    host = read_host(h) if host is None else host
    for source, value, base in (("--hq", explicit, Path.cwd()), ("$HQ_ORG", os.environ.get("HQ_ORG"), Path.cwd()),
                                (f"{h.factories_file()} hq", host.get("hq"), None)):
        if not value:
            continue
        path = host_path(h, value) if base is None else (base / Path(value).expanduser()).resolve()
        if not (path / ORG_FILE).is_file():
            raise h.HqError(f"{source} points at {path}, which is not an HQ checkout (no {ORG_FILE}); clone your HQ "
                            f"repo there or fix {source}")
        return path, source
    return None, None


def factory_checkout(h: ModuleType, hq_dir: Path, repo: str, host: dict, beside: dict | None = None) -> Path | None:
    """A factory's local checkout: the folder factories.yml `paths:` maps it to, then a git checkout beside the HQ
    checkout whose origin is the repo; None when neither has it, or hq may not look there. `beside` keeps the origins
    found for the next call."""
    for key, raw in (host.get("paths") or {}).items():
        if key.casefold() == repo.casefold():
            path = host_path(h, raw)
            return path if os.path.isdir(path) else None
    beside = {} if beside is None else beside
    if not beside:
        try:
            siblings = [*hq_dir.parent.iterdir()]
        except OSError:
            return None
        # A linked worktree's .git is a file; it counts too, after any main checkout of the same repo.
        for sibling in sorted(siblings, key=lambda p: (not os.path.isdir(p / ".git"), p.name)):
            if os.path.exists(sibling / ".git"):  # False, not an error, for a folder hq may not open
                beside.setdefault(h.git_origin(sibling), sibling)
    found = beside.get(repo.casefold())
    return found.resolve() if found else None


def org_factories(h: ModuleType, explicit: str | None = None) -> tuple[Path, list[tuple[str, Path | None]]]:
    """(HQ checkout, [(owner/name, local checkout or None)]) for each factory the one HQ lists that --hq, $HQ_ORG or
    `hq:` selects. HQs only registered under `hqs:` never count here."""
    host = read_host(h)
    hq_dir, _ = host_hq(h, explicit, host)
    if not hq_dir:
        raise h.HqError(f"no HQ is configured, so hq does not know your factories; {HOW_TO_POINT}")
    if h.hosts.registered(host):
        chosen = h.hosts.organizations(h, explicit, host)[0]
        if chosen["reason"]:
            raise h.HqError(h.hosts.refusal(chosen))
        hq_dir = chosen["path"]
    org = load_org(h, hq_dir)
    beside: dict = {}
    return hq_dir, [(repo, factory_checkout(h, hq_dir, repo, host, beside)) for repo in org["factories"]]


# ---------------------------------------------------------------- a factory under its HQ

def factory_repo(h: ModuleType, root: Path, host: dict) -> str | None:
    """The factory's owner/name: its main checkout's git origin, else the factories.yml `paths:` key that maps it."""
    main = h.main_checkout(root)
    origin = h.git_origin(main)
    if origin:
        return origin
    for key, raw in (host.get("paths") or {}).items():
        if host_path(h, raw) == main:
            return key.casefold()
    return None


def factory_name(h: ModuleType, root: Path, host: dict) -> str:
    """What a factory's runs record it as: its owner/name, else its main checkout's path; casefolded."""
    return (factory_repo(h, root, host) or str(h.main_checkout(root))).casefold()


def check_declared(h: ModuleType, cfg: dict) -> list[str]:
    """hq.yml `hq`: syntax only, so `hq check all` passes without a local HQ checkout."""
    if "hq" not in cfg:
        return []
    value = cfg["hq"]
    if not isinstance(value, str) or not h.REPO_RE.fullmatch(value):
        return [f"hq.yml: hq must be your HQ repo as owner/name, not {h.redact(repr(value))}"]
    return []


def resolve(h: ModuleType, root: Path, explicit: str | None = None, need_checkout: bool = True,
            host: dict | None = None) -> dict | None:
    """The HQ that applies to the factory at `root`, as {repo, path, scope, source, org, factory}, or None when the
    factory is standalone. Without a local HQ checkout a factory that declares `hq:` stops when `need_checkout`, and
    is None otherwise, so `hq check all` checks the syntax alone. On a host with registered HQs the one that lists the
    factory applies, whichever `hq:` names, and a claim hq cannot settle stops (hosts.owner)."""
    cfg = h.load_instance(root)
    errors = check_declared(h, cfg)
    if errors:
        raise h.HqError("\n".join(errors))
    declared = cfg.get("hq")
    host = read_host(h) if host is None else host
    repo = factory_repo(h, root, host)
    found = None
    if h.hosts.registered(host):
        found = h.hosts.owner(h, repo, declared, h.hosts.organizations(h, explicit, host),
                              bool(explicit or os.environ.get("HQ_ORG")))
        if not found and not declared:
            return None
        hq_dir, source = (found["path"], found["source"]) if found else (None, None)
    else:
        hq_dir, source = host_hq(h, explicit, host)
    if not hq_dir:
        if declared and need_checkout:
            raise h.HqError(f"hq.yml says this factory belongs to HQ {declared}, but this host has no HQ checkout; "
                            f"{HOW_TO_POINT}")
        return None
    org = load_org(h, hq_dir)
    listed = bool(repo) and repo in (f.casefold() for f in org["factories"])
    if not declared and not listed:
        return None
    hq_repo = h.git_origin(hq_dir)
    return {"repo": hq_repo, "path": hq_dir, "scope": found["vault_scope"] if found else hq_repo or str(hq_dir),
            "source": source, "org": org, "factory": repo, "declared": declared, "listed": listed}


def read_config(h: ModuleType, path: Path) -> dict | None:
    """A jflow config or roster.yml as a map, None when absent or unreadable: jflow and `hq check all` report those."""
    try:
        data = h.yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None  # JSON is YAML
    except (OSError, UnicodeError, h.yaml.YAMLError):
        return None
    return data if isinstance(data, dict) else None


def vendors_off(h: ModuleType, root: Path, run: tuple[Path, str | None] | None = None) -> Path | None:
    """The file that leaves different_vendors false, or None.

    For a run about to start, `run` is (its worktree, the file conductor gets through --config or JFLOW_CONFIG):
    jflow reads the worktree's .jflow/config.json, then that file, whose keys win. hq writes that file from
    roster.yml, or keeps a pinned trial's, and both always set different_vendors.
    With no run (`hq check all`, `hq context`, `hq route --suggest`) it is the factory's setting: roster.yml when it
    has one, where the key defaults to true, else the factory's own .jflow/config.json."""
    if run is None:
        roster = root / "roster.yml"
        layers = [roster if roster.is_file() else root / ".jflow" / "config.json"]
    else:
        worktree, top = run
        layers = [worktree / ".jflow" / "config.json", *([Path(top)] if top else [])]
    off = None
    for path in layers:
        data = read_config(h, path)
        if data and "different_vendors" in data:
            off = path if data["different_vendors"] is False else None
    return off


def violations(h: ModuleType, root: Path, hq: dict, zero_human_merge: bool = False,
               run: tuple[Path, str | None] | None = None) -> list[str]:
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
    errors += h.policy.check_repo_rules(h, cfg, org)
    off = vendors_off(h, root, run) if org["different_vendors"] else None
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
    naming each broken rule, before the caller starts anything. A run calls `enforce_run` too, once its config
    exists."""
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


def enforce_run(h: ModuleType, root: Path, hq: dict | None, worktree: Path, top: str | None) -> None:
    """Check the jflow config a run will read, just before conductor starts: its jflow/N worktree's
    .jflow/config.json under `top`, the file conductor gets through --config or JFLOW_CONFIG."""
    errors = violations(h, root, hq, run=(worktree, top)) if hq else []
    if errors:
        raise h.HqError("\n".join(f"HQ rule: {e}" for e in errors))


def context(h: ModuleType, hq: dict | None) -> dict | None:
    """The resolved HQ a run sees, JSON-ready: what `hq context --json` prints and runs record."""
    if hq is None:
        return None
    org = hq["org"]
    head = subprocess.run(["git", "-C", str(hq["path"]), "rev-parse", "--verify", "--quiet", "HEAD"],
                          capture_output=True, text=True).stdout.strip() or None
    return {"repo": hq["repo"], "path": str(hq["path"]), "source": hq["source"], "head": head, "name": org["name"],
            "factory": hq["factory"],
            "policy": {key: org[key] for key in (*DATA_RULES, *PRINCIPLES)},
            "owners": [str(o) for o in org.get("owners") or []],
            "docs": {entry: str(hq["path"] / entry) for entry in org.get("docs") or []},
            "vault": list(org.get("vault") or [])}


def write_context(h: ModuleType, root: Path, run_dir: Path, ctx: dict | None) -> Path | None:
    """Record the run's HQ in its <git-dir>/jflow/<N>/, or, for a standalone factory, the factory alone. An earlier
    run's other record goes."""
    path, alone = run_dir / CONTEXT_FILE, run_dir / STANDALONE_FILE
    run_dir.mkdir(parents=True, exist_ok=True)
    if ctx is None:
        path.unlink(missing_ok=True)
        h.compat._write_json_atomic(alone, {"factory": factory_name(h, root, read_host(h))})
        return None
    alone.unlink(missing_ok=True)
    h.compat._write_json_atomic(path, ctx)  # in one step: hq web may read it meanwhile and hides a half-written one
    return path


def run_owner(run_dir: Path) -> str | None:
    """The factory a run's folder belongs to, as `factory_name` gives it, from what write_context left there. None when
    the folder holds no run, "" when it does but no single valid record says whose (#365)."""
    try:
        there = {*os.listdir(run_dir)}
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:
        return ""
    records = there & {CONTEXT_FILE, STANDALONE_FILE}
    if len(records) != 1:
        return "" if records or there & RUN_STATE else None
    try:
        data = json.loads((run_dir / records.pop()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    name = data.get("factory") if isinstance(data, dict) else None
    return name.casefold() if isinstance(name, str) else ""


def archive_record(h: ModuleType, src: Path, dst: Path) -> None:
    """Keep a pruned run's record beside its archived log. An archive that already holds another factory's run, or one
    with no valid record, keeps none, so hq web shows that mix to no factory."""
    owner, held = run_owner(src), run_owner(dst)
    for name in (CONTEXT_FILE, STANDALONE_FILE):
        if owner and held in (None, owner) and (src / name).is_file():
            h.compat._write_json_atomic(dst / name, json.loads((src / name).read_text(encoding="utf-8")))
        else:
            (dst / name).unlink(missing_ok=True)


def cmd_org(h: ModuleType, a) -> None:
    if a.org_cmd == "init":
        for path in init_org(h, Path(a.dir), a.name, a.factory or []):
            print(path)
        print("hq: HQ ready; list it on each host with `hq: <this folder>` in ~/.config/hq/factories.yml, and set "
              "`hq: owner/name` in each factory's hq.yml; to add it beside another HQ, commit it and run "
              "`hq org register`", file=sys.stderr)
        return
    hq_dir = Path(a.dir).resolve() if a.dir else host_hq(h, a.hq)[0] or Path.cwd()
    errors = check_org(h, hq_dir)
    if errors:
        print(h.redact("\n".join(errors)))
        raise SystemExit(1)
    print(f"org check passed: {hq_dir}")
