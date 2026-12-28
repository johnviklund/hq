"""`hq vault`: credentials for the HQ, each factory and each connected repo, kept in the Linux Secret Service (#284).

Config holds entry names only, such as STRIPE_KEY. The HQ names its entries in org.yml `vault`, a factory its own in
hq.yml `vault`, and each connected repo's in hq.yml `repo_vaults`. A value is stored under the full scope of the level
that names it, so a sibling factory or repo with the same name keeps its own value. hq reads these grants from the
HQ checkout and the factory's main checkout, never from a run's branch.

hq conduct and hq web write each run's names, never a value, to a record in hq's state folder, and give conductor
only the record's id in $HQ_VAULT_RUN. Inside the run, `hq vault run NAME -- TOOL` checks each name against that
record, looks the value up with `secret-tool`, and starts the tool with the values in its environment alone. hq passes
the tool's output on with each value replaced by `[vault:NAME]`, so a tool that prints a value never shows it to the
model. A launch replaces the worktree's earlier record and the record goes when conductor exits, so no run keeps
another's access.
"""
from __future__ import annotations

import datetime as dt
import getpass
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import warnings
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

SERVICE = "hq-vault"  # the Secret Service attribute every hq entry carries, beside `scope` and `name`
RUN_ENV = "HQ_VAULT_RUN"
NAME_RE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
RUN_ID_RE = re.compile(r"[0-9a-f]{32}")
LOOKUP_SECONDS = 60  # a locked keyring asks the desktop to unlock it; a backend that never answers is unavailable
BACKEND = "secret-tool"
INSTALL = "install libsecret's secret-tool (Arch: libsecret, Debian and Ubuntu: libsecret-tools)"


# ---------------------------------------------------------------- config: names only

def check_names(h: ModuleType, where: str, value) -> list[str]:
    """Errors in a list of entry names. A bad entry is named by its position, never its value."""
    if not isinstance(value, list):
        return [f"{where} must be a list of entry names such as STRIPE_KEY, never values"]
    errors, seen = [], set()
    for n, entry in enumerate(value, 1):
        if isinstance(entry, str) and h.SECRET_RE.search(entry):
            errors.append(f"{where} entry {n} looks like a secret value ([redacted]); list the entry's name, such as "
                          "STRIPE_KEY, never its value")
        elif not isinstance(entry, str) or not NAME_RE.fullmatch(entry):
            errors.append(f"{where} entry {n} must be an UPPER_SNAKE name such as STRIPE_KEY, never a value")
        elif entry in seen:
            errors.append(f"{where} lists {entry} twice")
        else:
            seen.add(entry)
    return errors


def check_config(h: ModuleType, data: dict) -> list[str]:
    """hq.yml `vault` and `repo_vaults`: names only, each repo connected in `repos`, each name at one level."""
    errors = check_names(h, "hq.yml: vault", data["vault"]) if "vault" in data else []
    own = set(data["vault"]) if not errors and isinstance(data.get("vault"), list) else set()
    if "repo_vaults" not in data:
        return errors
    grants = data["repo_vaults"]
    if not isinstance(grants, dict):
        return [*errors, "hq.yml: repo_vaults must map each connected owner/name in repos to a list of entry names"]
    repos = data.get("repos") if isinstance(data.get("repos"), list) else []
    connected = {r.casefold() for r in repos if isinstance(r, str)}
    seen = set()
    for n, (repo, names) in enumerate(grants.items(), 1):
        if not isinstance(repo, str) or h.SECRET_RE.search(repo) or not h.REPO_RE.fullmatch(repo):
            errors.append(f"hq.yml: repo_vaults key {n} must be a connected repo as owner/name")
            continue
        where = f"hq.yml: repo_vaults {repo}"
        if repo.casefold() not in connected:
            errors.append(f"{where}: {repo} is not in repos; connect it there or remove its entry")
        elif repo.casefold() in seen:
            errors.append(f"hq.yml: repo_vaults lists {repo} twice")
        seen.add(repo.casefold())
        bad = check_names(h, where, names)
        errors += bad or [f"{where}: {name} is also in hq.yml vault; name an entry at one level" for name in names
                          if name in own]
    return errors


def trusted_config(h: ModuleType, root: Path) -> dict:
    """The factory's hq.yml from its main checkout, so a run's branch or another linked worktree adds no grant."""
    main = h.main_checkout(root)
    cfg = h.load_instance(main)
    errors = check_config(h, cfg)
    if errors:
        raise h.HqError(f"{main / 'hq.yml'} has vault errors; run `hq check all` there:\n" + "\n".join(errors))
    return cfg


# ---------------------------------------------------------------- scope

def scope_key(parts: list[tuple[str, str]]) -> str:
    """The Secret Service `scope` attribute: the owning level and every level above it, so lookups match exactly."""
    return json.dumps([list(p) for p in parts], separators=(",", ":"))


def scope(h: ModuleType, root: Path, hq: dict | None, repo: str | None) -> dict:
    """The names a run in `repo` may select, from its HQ, its factory and that repo only, each with the levels that
    name it. `hq` is org.enforce's result, None for a standalone factory."""
    cfg = trusted_config(h, root)
    main = h.main_checkout(root)
    factory = (hq or {}).get("factory") or h.git_origin(main) or str(main)
    top = [("hq", hq["scope"])] if hq else []
    hq_name = (hq["repo"] or str(hq["path"])) if hq else None
    levels = [("hq", top, hq["org"].get("vault") or [])] if hq else []
    levels.append(("factory", [*top, ("factory", factory)], cfg.get("vault") or []))
    if repo:
        names = next((v for k, v in (cfg.get("repo_vaults") or {}).items() if k.casefold() == repo.casefold()), [])
        levels.append(("repo", [*top, ("factory", factory), ("repo", repo.casefold())], names))
    entries: dict[str, list[dict]] = {}
    for level, parts, names in levels:
        for name in names:
            entries.setdefault(name, []).append({"level": level, "owner": hq_name if level == "hq" else parts[-1][1],
                                                 "scope": scope_key(parts)})
    return {"hq": hq_name, "factory": factory, "repo": repo.casefold() if repo else None,
            "entries": entries}


def runs_dir(h: ModuleType) -> Path:
    return h.state_home() / "vault" / "runs"


def start_run(h: ModuleType, root: Path, hq: dict | None, repo: str, worktree: Path) -> dict[str, str]:
    """Record the names a run about to start may select, and return the environment conductor gets: the record's id
    alone. Any earlier record for the same worktree goes first, so a resumed or reused run starts from today's
    config."""
    record = scope(h, root, hq, repo)
    folder = runs_dir(h)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    tree = str(Path(worktree).resolve())
    for old in folder.glob("*.json"):
        if read_record(old).get("worktree") == tree:
            old.unlink(missing_ok=True)
    run_id = secrets.token_hex(16)
    record.update(worktree=tree, at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
    fd = os.open(folder / f"{run_id}.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)
    return {RUN_ENV: run_id}


def read_record(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def end_run(h: ModuleType, env: dict[str, str] | None) -> None:
    """The run's access ends with its conductor."""
    run_id = (env or {}).get(RUN_ENV)
    if run_id and RUN_ID_RE.fullmatch(run_id):
        (runs_dir(h) / f"{run_id}.json").unlink(missing_ok=True)


def current_run(h: ModuleType) -> dict | None:
    """The record of the run this command runs inside, None outside a run. A run whose access has ended stops."""
    run_id = os.environ.get(RUN_ENV)
    if run_id is None:
        return None
    if not RUN_ID_RE.fullmatch(run_id):
        raise h.HqError(f"${RUN_ENV} is not a run id that hq conduct or hq web gave")
    record = read_record(runs_dir(h) / f"{run_id}.json")
    if not isinstance(record.get("entries"), dict):
        raise h.HqError("this run's vault access has ended: its conductor exited or a newer launch replaced it; "
                        "start the run again with hq conduct or hq web")
    return record


def terminal(h: ModuleType, a) -> tuple[Path, dict | None, str | None]:
    """Outside a run: the factory found from --root or the cwd, its HQ, and --repo when given."""
    root = h.find_root(a.root)
    hq = h.org.enforce(h, root, getattr(a, "hq", None))
    return root, hq, h.pick_repo(trusted_config(h, root).get("repos") or [], a.repo) if a.repo else None


def terminal_scope(h: ModuleType, a) -> dict:
    return scope(h, *terminal(h, a))


def destination(h: ModuleType, a) -> tuple[dict, tuple, set[Path], tuple[bool, Path | None]]:
    """(the one level that owns the entry `hq vault set` names, everything that makes it the owner, each hq.yml that said
    so, (whether the HQ has a rule on vendors, the factory's file with that setting))."""
    folder, files = h.find_root(a.root), set()
    for path in dict.fromkeys((h.main_checkout(folder), Path(os.path.realpath(folder)))):
        if not h.present(path / "hq.yml"):
            continue
        files.add(path / "hq.yml")
        h.load_instance(path)
    root, hq, repo = terminal(h, a)
    rule = bool(hq and hq["org"]["different_vendors"])
    vendors = rule, h.org.vendor_file(h, root) if rule else None
    seen = (h.hosts.anchors(h, h.main_checkout(root)), h.hosts.anchors(h, hq["path"]) if hq else None)
    if hq and hq["id"] and not hq["repo"] and h.hosts.git(hq["path"], "config", "--get-all", "remote.origin.url"):
        raise h.HqError(f"HQ {hq['id']} at {hq['path']} is registered without a GitHub remote, but it has an origin that "
                        "nobody confirmed. Set origin to its GitHub URL and confirm it with "
                        f"`hq org update {hq['id']} --confirm-scope SCOPE`, or remove it")
    sc = scope(h, root, hq, repo)
    if a.name not in sc["entries"] and NAME_RE.fullmatch(a.name):
        raise h.HqError(f"{a.name} is not named in {where(sc)}; list it in org.yml vault, hq.yml vault or hq.yml "
                        "repo_vaults (with --repo) first")
    owner = owner_of(h, sc, a.name, 1)
    return owner, (owner, sc["hq"], sc["factory"], sc["repo"], seen), files, vendors


def selected(h: ModuleType, a) -> dict:
    """The run's scope inside a run, else the terminal's. A run selects only the names hq gave it: no flag moves it
    to another scope."""
    run = current_run(h)
    if run is None:
        return terminal_scope(h, a)
    flags = [f for f, given in (("--root", a.root), ("--hq", getattr(a, "hq", None)), ("--repo", a.repo)) if given]
    if flags:
        raise h.HqError(f"{', '.join(flags)}: a run cannot switch vault scopes; it selects only the names hq gave it")
    return run


def where(sc: dict) -> str:
    return " under ".join(f"{level} {sc[level]}" for level in ("repo", "factory", "hq") if sc.get(level))


def owner_of(h: ModuleType, sc: dict, name: str, n: int) -> dict:
    """The one level that names `name` in this scope; an unknown or ambiguous name stops without a lookup."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise h.HqError(f"entry {n} is not a vault entry name such as STRIPE_KEY; pass names, never values")
    owners = sc["entries"].get(name) or []
    if not owners:
        raise h.HqError(f"{name} is not a vault entry of {where(sc)}; `hq vault names` lists the ones it has")
    if len(owners) > 1:
        raise h.HqError(f"{name} is ambiguous: {' and '.join(o['level'] for o in owners)} both name it; keep it at "
                        "one level")
    return owners[0]


# ---------------------------------------------------------------- the backend: secret-tool

def backend(h: ModuleType) -> str:
    tool = shutil.which(BACKEND)
    if not tool:
        raise h.HqError(f"the vault backend is unavailable: {BACKEND} is not installed; {INSTALL}")
    return tool


def call(h: ModuleType, argv: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
    try:
        # Text-mode subprocess pipes turn embedded CR and CRLF into LF, changing multiline credentials.
        payload = stdin.encode("utf-8", "surrogateescape") if stdin is not None else None
        return subprocess.run(argv, input=payload, capture_output=True, timeout=LOOKUP_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise h.HqError(f"the vault backend is unavailable: {BACKEND} failed ({type(e).__name__})") from None


UNAVAILABLE_HINT = ("check that a Secret Service, such as gnome-keyring or KeePassXC, runs and is unlocked in this "
                    "session, and that this process can reach its D-Bus session bus")


def unavailable(h: ModuleType, r: subprocess.CompletedProcess) -> Exception:
    """The backend's exit code and a fixed hint. Its own message is never shown: on a lookup or store it may repeat a
    value, even one hq never learned."""
    return h.HqError(f"the vault backend is unavailable: {BACKEND} exited with code {r.returncode}; {UNAVAILABLE_HINT}")


def lookup(h: ModuleType, tool: str, name: str, owner: dict) -> str:
    r = call(h, [tool, "lookup", "service", SERVICE, "scope", owner["scope"], "name", name])
    if r.returncode == 0 and r.stdout:
        if b"\x00" in r.stdout:
            raise h.HqError(f"{name} contains a NUL byte, which a tool's environment cannot hold. Set it again.")
        return r.stdout.decode("utf-8", "surrogateescape")
    if r.stderr.strip():
        raise unavailable(h, r)
    hint = f" --repo {owner['owner']}" if owner["level"] == "repo" else ""
    raise h.HqError(f"{name} has no value for {owner['level']} {owner['owner']}; set one with "
                    f"`hq vault set {name}{hint}`")


def store(h: ModuleType, tool: str, name: str, owner: dict, value: str) -> None:
    label = f"hq vault {name} for {owner['level']} {owner['owner']}"
    r = call(h, [tool, "store", f"--label={label}", "service", SERVICE, "scope", owner["scope"], "name", name], value)
    if r.returncode != 0:
        raise unavailable(h, r)


# ---------------------------------------------------------------- commands

def read_value(h: ModuleType, name: str) -> str:
    """The value from stdin, never an argument: a hidden prompt on a terminal, else the piped text less one final
    newline."""
    if sys.stdin.isatty():
        # getpass normally falls back to echoing input if it cannot disable terminal echo.
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                value = getpass.getpass(f"{name}: ")
            except (getpass.GetPassWarning, EOFError, OSError):
                raise h.HqError(f"cannot read {name} privately. Pipe the value into hq vault set instead.") from None
    else:
        value = sys.stdin.buffer.read().decode("utf-8", "surrogateescape")
        value = value[:-2] if value.endswith("\r\n") else value[:-1] if value.endswith("\n") else value
    if "\x00" in value:
        raise h.HqError(f"cannot store {name} because a tool's environment cannot hold a NUL byte")
    if not value:
        raise h.HqError(f"no value for {name} on stdin; pipe it in or type it at the prompt")
    return value


def cmd_names(h: ModuleType, a) -> None:
    sc = selected(h, a)
    rows = [{"name": name, "level": o["level"], "owner": o["owner"]}
            for name in sorted(sc["entries"]) for o in sc["entries"][name]]
    if a.json:
        print(json.dumps({"scope": {k: sc.get(k) for k in ("hq", "factory", "repo")}, "entries": rows}, indent=2))
        return
    print(f"# vault entries of {where(sc)}; names only, no value is read")
    for row in rows:
        print(f"{row['name']}\t{row['level']}\t{row['owner']}")


def cmd_set(h: ModuleType, a) -> None:
    if current_run(h) is not None:
        raise h.HqError("a run cannot set vault values; a person sets them with `hq vault set` outside the run")
    owner, before, files, (_, vendors) = destination(h, a)
    tool = backend(h)
    value = read_value(h, a.name)
    # Reading may wait on a person for as long as they like, so everything is resolved again before the store.
    # The HQ's rules as they are now decide whether the vendor file still counts. A roster.yml may take over from it.
    _, now, left, (rule, applies) = destination(h, a)
    if rule and vendors and applies != vendors and (applies is None or applies.name != "roster.yml"):
        files.add(vendors)
    if files - left:
        raise h.HqError(f"{min(files - left)} is gone since hq started to read the value of {a.name}, so nothing was "
                        "stored; put it back, or run the command again without it")
    if now != before:
        raise h.HqError(f"the factory, HQ or level that owns {a.name} changed while hq read its value, so nothing was "
                        "stored; check `hq vault names` and run the command again")
    store(h, tool, a.name, owner, value)
    print(f"hq: stored {a.name} for {owner['level']} {owner['owner']}", file=sys.stderr)


def split_run(h: ModuleType, argv: list[str]) -> tuple[list[str], list[str]]:
    if "--" not in argv:
        raise h.HqError("name the entries, then `--` and the tool: hq vault run STRIPE_KEY -- ./deploy.sh")
    cut = argv.index("--")
    names, command = argv[:cut], argv[cut + 1:]
    if not names or not command:
        raise h.HqError("name at least one entry before `--` and the tool after it")
    return list(dict.fromkeys(names)), command


def scrub(data: bytes, values: dict[str, bytes], final: bool) -> tuple[bytes, bytes]:
    """(output to pass on, output held back): each whole value becomes [vault:NAME]. Unless `final`, a tail that could
    still grow into a value waits for the next read, so a value split across two writes is caught too."""
    out, i = bytearray(), 0
    while True:
        hits = [(at, -len(v), name) for name, v in values.items() if (at := data.find(v, i)) >= 0]
        if not hits:
            break
        at, length, name = min(hits)
        out += data[i:at] + f"[vault:{name}]".encode()
        i = at - length
    rest = data[i:]
    keep = 0 if final else max((k for v in values.values() for k in range(min(len(v) - 1, len(rest)), 0, -1)
                                if rest.endswith(v[:k])), default=0)
    return bytes(out + rest[:len(rest) - keep]), rest[len(rest) - keep:]


def relay(src, dst, values: dict[str, bytes]) -> None:
    """Pass the tool's output on, scrubbed. When the reader goes away, close the tool's pipe as a shell pipeline would,
    so the tool stops instead of blocking on a full pipe, and send hq's own leftover output to /dev/null."""
    held = b""
    try:
        while chunk := os.read(src.fileno(), 65536):
            out, held = scrub(held + chunk, values, final=False)
            dst.write(out)
            dst.flush()
        dst.write(scrub(held, values, final=True)[0])
        dst.flush()
    except BrokenPipeError:
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, dst.fileno())
        os.close(null)
    finally:
        src.close()


def cmd_run(h: ModuleType, a) -> None:
    """Start the tool with only the selected entries added to its environment, and pass its output on with each value
    replaced by [vault:NAME]. Every name is checked and every value looked up before it starts, so a denied, unknown or
    unavailable entry never starts it. hq exits with the tool's code."""
    names, command = split_run(h, a.argv)
    sc = selected(h, a)
    owners = [(name, owner_of(h, sc, name, n)) for n, name in enumerate(names, 1)]
    tool = backend(h)
    values = {name: lookup(h, tool, name, owner) for name, owner in owners}
    env = {k: v for k, v in os.environ.items() if k != RUN_ENV}
    try:
        proc = subprocess.Popen(command, env={**env, **values}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as e:
        raise h.HqError(f"cannot start {command[0]}: {e.strerror or type(e).__name__}") from None
    raw = {name: v.encode("utf-8", "surrogateescape") for name, v in values.items()}
    pumps = [threading.Thread(target=relay, args=(src, dst, raw), daemon=True)
             for src, dst in ((proc.stdout, sys.stdout.buffer), (proc.stderr, sys.stderr.buffer))]
    for pump in pumps:
        pump.start()
    previous = {sig: signal.signal(sig, lambda signum, _frame: proc.send_signal(signum))
                for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        code = proc.wait()
        for pump in pumps:
            pump.join()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    code = 128 - code if code < 0 else code
    if code:
        print(f"hq: {command[0]} exited with code {code}", file=sys.stderr)
    raise SystemExit(code)


def cmd_vault(h: ModuleType, a) -> None:
    {"names": cmd_names, "set": cmd_set, "run": cmd_run}[a.vault_cmd](h, a)
