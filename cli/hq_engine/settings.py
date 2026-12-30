"""Every settings file of a factory, its HQ and its host: one strict decoder, and one validator per file (#368).

The files are factories.yml, hq.yml, org.yml, roster.yml, .jflow/config.json (and the file $JFLOW_CONFIG names),
conductor's config.json, .hq/repos.yml and routing.yml. Each has a named reader here that gives a caller checked data
or a fault: BadSettings, or Unreadable for hq.yml, which no caller may pass over. A file that is absent is None or the
defaults, never a fault. Nothing outside this module should parse one of these files. tests/settings_manifest.yml lists
who reads which, and the other parser calls in cli/, and a test compares it with the code. The test sees the usual ways to
call a parser, not every one: #376.

hq.py and brain.py both use it, and brain.py runs without hq.py, so this module needs PyYAML and nothing of hq's.
"""
from __future__ import annotations

import contextlib
import contextvars
import errno
import json
import math
import os
import re
import stat
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import urlsplit

import yaml

if TYPE_CHECKING:
    from collections.abc import Callable

SECRET_RE = re.compile("|".join([
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\bgh[pousr]_[A-Za-z0-9]{36,}",
    r"\bgithub_pat_[A-Za-z0-9_]{40,}",
    r"\bsk-(ant-|proj-)?[A-Za-z0-9_-]{20,}",
    r"\bxai-[A-Za-z0-9]{20,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bxox[abpr]-[A-Za-z0-9-]{10,}",
    r"\b(api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}",
]), re.IGNORECASE)


def redact(text: str) -> str:
    """Hides anything SECRET_RE matches, so no diagnostic repeats a secret it found."""
    return SECRET_RE.sub("[redacted]", text)


class HqError(Exception):
    """A user-facing error: printed without a traceback, exit code 1."""


class BadSettings(HqError):
    """A settings file, other than hq.yml, that is there and cannot be used. `why` never holds its path."""

    def __init__(self, where, why: list[str]):
        super().__init__("\n".join(f"{where}: {w}" for w in why))
        self.why = why


def denied(e: OSError) -> str:
    """A refused file access in one line."""
    return f"{e.filename or 'a file'}: {e.strerror or type(e).__name__}"


class Unreadable(PermissionError):
    """A settings file that is there, or may be, and that hq cannot use: denied, malformed or holding a bad value. Not an
    HqError: callers that pass over one of those would go on without the file's rules."""


# ---------------------------------------------------------------- one decoder

# What PyYAML and json raise on a value they cannot build: ValueError for the date 2026-02-31, KeyError for `!!bool x`.
BAD_CONFIG = (yaml.YAMLError, ArithmeticError, AttributeError, LookupError, RecursionError, TypeError, ValueError)


class Refused(ValueError):
    """Why a settings parser stopped, in words that hold nothing from the file."""


class Invalid(Refused):
    """A file that decodes, and holds what its validator refuses."""

    def __init__(self, errors: list[str]):
        self.errors = [redact(e) for e in errors]
        super().__init__("; ".join(self.errors))


REPEATED = "a map repeats a key"


class SettingsLoader(yaml.SafeLoader):
    """SafeLoader that refuses a repeated key in any map as it is written, so before a `<<` merge fills in more, and an
    alias inside the very value it names."""

    def compose_node(self, parent, index):
        node = super().compose_node(parent, index)
        if node is not None and node.end_mark is None:  # still open: PyYAML sets the end last
            raise Refused("a value holds itself")
        return node

    def compose_mapping_node(self, anchor):
        node, seen = super().compose_mapping_node(anchor), set()
        for key, _ in node.value:
            if isinstance(key, yaml.ScalarNode):
                name = (key.tag,) if key.tag.endswith((":merge", ":value")) else self.construct_object(key)
                if name in seen:
                    raise Refused(REPEATED)
                seen.add(name)
        return node


def parse_yaml(text: str):
    return yaml.load(text, Loader=SettingsLoader)


def parse_json(text: str):
    """JSON as the standard has it: no repeated key, and no NaN or Infinity."""
    def pairs(items):
        if len(dict(items)) != len(items):
            raise Refused(REPEATED)
        return dict(items)

    def constant(name):
        raise Refused(f"{name} is not JSON")

    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)


def cause(e: Exception) -> str:
    """Why a settings file cannot be used, without a word of what it holds."""
    if isinstance(e, OSError):
        return e.strerror or type(e).__name__
    if isinstance(e, Refused):
        return str(e)
    context = getattr(e, "context", None) or ""  # PyYAML's own words, such as "while parsing a flow sequence"
    if context.startswith("while "):
        return context
    return type(e).__name__ + (", a value YAML cannot build, such as the date 2026-02-31" if type(e) is ValueError else "")


REPORTING: contextvars.ContextVar[bool] = contextvars.ContextVar("reporting", default=False)


@contextlib.contextmanager
def reporting():
    """`hq check` names each broken file and goes on to the next check, where every other command stops."""
    token = REPORTING.set(True)
    try:
        yield
    finally:
        REPORTING.reset(token)


def present(path: Path, folder: bool = False) -> bool:
    """Whether a settings file, or a checkout's `folder`, is there. It is absent only when nothing has its name and the
    nearest folder above it that exists is a real one. Anything else raises Unreadable on every Python, before the file
    is opened: a denied path, a broken link, a folder or a pipe in its place. `Path.is_file` calls those absent, and a
    rule in the file would be skipped. A report counts them as there, and names them when it reads them."""
    try:
        return _present(path.absolute(), folder)
    except Unreadable:
        if REPORTING.get():
            return True
        raise


def _present(path: Path, folder: bool) -> bool:
    for place in (path, *path.parents):
        try:
            mode = place.stat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            if os.path.islink(place):
                raise Unreadable(errno.ENOENT, f"{'it' if place == path else 'a folder above it'} is a symlink to a missing file",
                                 str(path)) from None
            continue
        except OSError as e:
            raise Unreadable(e.errno, e.strerror, str(path)) from None
        if place == path and not (stat.S_ISDIR if folder else stat.S_ISREG)(mode):
            raise Unreadable(errno.EINVAL, f"it is not a {'folder' if folder else 'regular file'}", str(path))
        if place != path and not stat.S_ISDIR(mode):
            raise Unreadable(errno.ENOTDIR, "a folder above it is not a folder", str(path))
        return place == path
    return False


def read_text(path: Path, inside: Path | None = None) -> str:
    """A settings file's text. Never opens a pipe, which would wait for a writer. With `inside`, a file of that folder."""
    if not os.path.isfile(path):
        with contextlib.suppress(FileNotFoundError):
            os.stat(path)
            raise OSError(errno.EINVAL, "it is not a regular file", str(path))
        raise FileNotFoundError(errno.ENOENT, "it is a symlink to a missing file" if os.path.islink(path)
                                else os.strerror(errno.ENOENT), str(path))
    return path.read_text(encoding="utf-8") if inside is None else read_inside(path, inside).decode("utf-8")


def read_inside(path: Path, folder: Path) -> bytes:
    """The bytes of a file that lies in `folder`. It opens one name after the other from there and follows no link, so a name
    that is swapped meanwhile fails and never leads out."""
    top = os.path.realpath(folder)
    names = os.path.relpath(os.path.realpath(path), top).split(os.sep)
    if names[0] == os.pardir:
        raise OSError(errno.ELOOP, "it is a link that leads out of its own checkout", str(path))
    fd = os.open(top, os.O_RDONLY | os.O_DIRECTORY)
    for name in names:
        above = fd
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=above)
        finally:
            os.close(above)
    with open(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "it is not a regular file", str(path))
        return f.read()


def resolved(path: Path) -> Path:
    """The path with every symlink followed, on every Python: Path.resolve raises on a loop before 3.13."""
    return Path(os.path.realpath(path))


def expand(raw: str, where: str) -> Path:
    """A path as a person wrote it, with ~ expanded. One that names an unknown user, or holds a NUL byte, is no path."""
    with contextlib.suppress(RuntimeError):  # no such user, or no home folder
        if "\0" not in raw:
            return Path(raw).expanduser()
    raise HqError(f"{where} is not a path this host can use: {'it holds a NUL byte' if chr(0) in raw else '~ names no user here'}")


def bad_path(raw: str, where: str) -> list[str]:
    try:
        expand(raw, where)
    except HqError as e:
        return [str(e)]
    return []


class Profile(NamedTuple):
    """How one settings file decodes. `required`: a blank one, or one with only comments, is a fault and not the defaults."""

    parse: Callable
    check: Callable[[dict], list[str]] = lambda data: []
    required: bool = False


def _decode(raw: str | bytes, profile: Profile) -> dict:
    """A settings file's text as a checked map, {} for a blank one. JSON has no comments, so one there is a fault."""
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    if profile.parse is parse_yaml:
        blank = all(not line.strip() or line.lstrip().startswith("#") for line in text.splitlines())
    else:
        blank = not text.strip()
    if blank:
        if profile.required:
            raise Invalid(["must be a map, and it is blank"])
        return {}
    data = profile.parse(text)
    errors = profile.check(data) if isinstance(data, dict) else ["must be a map"]
    if errors:
        raise Invalid(errors)
    return data


def _why(e: Exception) -> list[str]:
    return e.errors if isinstance(e, Invalid) else [f"cannot read: {cause(e)}"]


def _read(path: Path, profile: Profile, inside: Path | None = None) -> dict | None:
    """A settings file as a checked map, None when nothing is there. Raises BadSettings."""
    try:
        if not present(path):
            return None
        return _decode(read_text(path, inside) if inside else read_text(path), profile)
    except (OSError, *BAD_CONFIG) as e:
        raise BadSettings(path, _why(e)) from None


def _from_text(raw: str | bytes, profile: Profile, where: str) -> dict:
    """The same for a file's text that git or GitHub gave; `where` names it."""
    try:
        return _decode(raw, profile)
    except BAD_CONFIG as e:
        raise BadSettings(where, _why(e)) from None


# ---------------------------------------------------------------- factories.yml

REPO_RE = re.compile(r"(?!\.+/)[\w.-]+/(?!\.+$)[\w.-]+")
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
SHA_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
RETIRED_HOST_KEYS = {
    "factories": "the factory list moved to your HQ repo: list each factory as owner/name under `factories:` in its "
                 "org.yml (`hq org init` makes one), then set `hq: /path/to/hq-checkout` in this file and map "
                 "checkouts under `paths:` when they are not beside it",
    "brains": "upstream brains are retired, so no factory reads another factory's brain; delete `brains:`. "
              "Shared rules go in your HQ repo's org.yml and its docs, which `hq: /path/to/hq-checkout` here points at",
}
PERMISSION_MODES = ("ask", "auto-read", "auto")
T3_KEYS = ("url", "web_url", "open_mode", "thread_url_template", "environment_id", "token_env")
T3_OPEN_MODES = ("web", "desktop")
T3_TOKEN_ENV = "HQ_T3_TOKEN"


def factories_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "hq" / "factories.yml"


def read_host(retired: tuple[str, ...] = tuple(RETIRED_HOST_KEYS)) -> dict:
    """~/.config/hq/factories.yml as a map, {} when absent or blank. A key in `retired` stops with its migration error. A
    file that may be there but cannot be read stops too: without it hq would take every factory for a standalone one."""
    return _read(factories_file(), Profile(parse_yaml, lambda data: check_host(data, retired))) or {}


def host_path(raw: str) -> Path:
    """A path from factories.yml: ~ expands, and a relative path counts from the file's folder."""
    return resolved(factories_file().parent / expand(raw, f"{factories_file()}: a path"))


def check_host(data: dict, retired: tuple[str, ...] = tuple(RETIRED_HOST_KEYS)) -> list[str]:
    """Every error in factories.yml, whichever command reads it."""
    errors = [f"`{key}:` is retired (#283): {RETIRED_HOST_KEYS[key]}" for key in retired if key in data]
    if "hq" in data:
        errors += bad_path(data["hq"], "hq") if isinstance(data["hq"], str) and data["hq"].strip() \
            else ["hq must be the path of your HQ checkout"]
    paths = data.get("paths")
    if "paths" in data and not isinstance(paths, dict):
        errors.append("paths must map owner/name to a local checkout path")
    for repo, path in paths.items() if isinstance(paths, dict) else []:
        if not isinstance(repo, str) or not REPO_RE.fullmatch(repo) or not isinstance(path, str) or not path.strip():
            errors.append(f"paths entry {redact(repr(repo))} must map owner/name to a local checkout path")
        else:
            errors += bad_path(path, f"paths entry {repo}")
    if "hqs" in data or "retired_scopes" in data:
        errors += check_registry(data)
    if data.get("chat_permissions") is not None and data["chat_permissions"] not in PERMISSION_MODES:
        errors.append(f"chat_permissions: invalid mode {redact(repr(data['chat_permissions']))}; use {', '.join(PERMISSION_MODES)}")
    if data.get("t3") is not None:
        errors += check_t3(data["t3"])
    if not errors and paths:
        seen: dict[str, Path] = {}
        errors = [f"paths gives {repo.casefold()} two different folders; keep one" for repo, path in paths.items()
                  if seen.setdefault(repo.casefold(), host_path(path)) != host_path(path)]
    return errors


def check_registry(host: dict) -> list[str]:
    """Schema errors in `hqs:` and `retired_scopes:`; a key that is there needs a list, so null is an error. Colliding
    entries are not errors here: they are quarantined."""
    errors = []
    for key, required, optional in (
        ("hqs", ("id", "path", "root_commit", "vault_scope"), ("repo",)),
        ("retired_scopes", ("id", "scope", "root_commit", "path", "retired"), ("repo",)),
    ):
        if key not in host:
            continue
        rows = host[key]
        if not isinstance(rows, list):
            errors.append(f"{key} must be a list; `hq org register` writes it")
            continue
        for n, row in enumerate(rows, 1):
            where = f"{key} entry {n}"
            if not isinstance(row, dict) or not {*required} <= {*row} <= {*required, *optional}:
                errors.append(f"{where} must have {', '.join(required)} and, with a GitHub remote, repo")
                continue
            bad = [k for k in required if k != "retired" and (not isinstance(row[k], str) or not row[k].strip())]
            if not bad and not ID_RE.fullmatch(row["id"]):
                bad.append("id")
            if not bad and not SHA_RE.fullmatch(row["root_commit"]):
                bad.append("root_commit")
            if "repo" in row and (not isinstance(row["repo"], str) or not REPO_RE.fullmatch(row["repo"])):
                bad.append("repo")
            errors += [f"{where}: {k} is not valid" for k in bad]
            if "path" not in bad:
                errors += bad_path(row["path"], f"{where}: path")
    return errors


def http_url(raw, where: str) -> str:
    """An http or https address with nothing secret in it."""
    url = str(raw).strip()
    try:
        parts = urlsplit(url)
        good = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:  # such as an unclosed [ of an IPv6 address
        good = False
    if not good:
        raise HqError(f"{where}: {redact(url)!r} is not an http or https URL")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise HqError(f"{where}: put no credentials, query or fragment in the URL; the token goes in "
                      f"${T3_TOKEN_ENV} or the variable t3.token_env names")
    return url


def check_t3(block) -> list[str]:
    """Errors in factories.yml `t3:`, which names T3 Code's address and never holds its token."""
    if not isinstance(block, dict):
        return [f"t3 must be a mapping with keys {', '.join(T3_KEYS)}"]
    extra = sorted({str(k) for k in block} - {*T3_KEYS})
    if extra:
        if any(re.search(r"token|secret|key|password|auth", k, re.I) for k in extra):
            return [f"t3.{extra[0]}: hq web reads no inline token; put it in ${T3_TOKEN_ENV}, or in the variable "
                    "t3.token_env names"]
        return [f"unknown t3 key {redact(extra[0])}; use {', '.join(T3_KEYS)}"]
    errors = [f"t3.{key} must be text{' or a whole number' if key == 'environment_id' else ''}" for key in T3_KEYS if block.get(key) is not None and not isinstance(block[key], str)
              and not (key == "environment_id" and type(block[key]) is int)]  # which T3 Code may number
    if errors:
        return errors
    for key in ("url", "web_url"):
        if block.get(key):
            try:
                http_url(block[key], f"t3.{key}")
            except HqError as e:
                errors.append(str(e))
    if block.get("token_env") and not ENV_NAME_RE.fullmatch(block["token_env"]):
        errors.append("t3.token_env must name an environment variable, not hold a value")
    if block.get("open_mode") and block["open_mode"] not in T3_OPEN_MODES:
        errors.append(f"t3.open_mode {redact(block['open_mode'])!r}: use {' or '.join(T3_OPEN_MODES)}")
    if block.get("thread_url_template") and "{threadId}" not in block["thread_url_template"]:
        errors.append("t3.thread_url_template must contain {threadId}")
    return errors


# ---------------------------------------------------------------- hq.yml

LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
HANDLE_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,38}")  # brain.py's wiki/people/<handle>.md names
VAULT_NAME_RE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
DATA_RULES = ("jev", "hosted_agents")  # false in org.yml: no factory may turn it on
LANE_EFFORTS = ("low", "medium", "high")  # xhigh is never a lane default
DEFAULT_LANES = {
    "direct": {"description": "A typo, config edit, dependency bump or docs fix that one session can make",
               "steps": ["one session", "automated review", "CI", "merge"], "effort": "low"},
    "design": {"description": "A UI or UX change to an existing screen, with no new data or logic",
               "steps": ["design", "design check"], "effort": "medium"},
    "jflow": {"description": "A change to how the code behaves",
              "steps": ["spec", "build", "check", "done"], "effort": "medium"},
    "jflow-plus-review": {"description": "A change to auth, secrets, money, migrations or concurrency",
                          "steps": ["spec", "build", "check", "review by the other vendor", "done"],
                          "effort": "high"},
    "non-code": {"description": "Copy, research or outreach with no code change",
                 "steps": ["make", "rubric review"], "effort": "low"},
    "answer": {"description": "A question that a reply on the issue answers, with no branch or pull request",
               "steps": ["reply on the issue"]},
    "clarify": {"description": "A request too unclear to start; it needs the human first",
                "steps": ["gate label", "ask the human"]},
}
DEFAULT_LANE = "jflow"
DREAM_ROLES = ("writer", "pruner")
DREAM_KEYS = ("harness", "model", "effort")
DREAM_HARNESSES = ("claude", "codex", "agy", "copilot")
DREAM_EFFORTS = ("low", "medium", "high", "xhigh", "max")
WAKE_INT_KEYS = (
    "lease_minutes",
    "max_active",
    "max_reclaims",
    "missed_after_minutes",
    "max_consecutive_failures",
)
WAKE_KEYS = frozenset(("enabled", *WAKE_INT_KEYS))
REPO_REVIEW_KEYS = frozenset({
    "exact_head",
    "bookkeeping_paths",
    "required_suites",
    "required_checks",
    "after_draft_checks",
    "board",
})
BOARD_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9-]{0,38})/(\d+)$")
INSTANCE = Profile(parse_yaml, required=True)


def _instance(root: Path) -> dict | None:
    """hq.yml as a map that nothing has checked yet, None when absent. Raises Unreadable."""
    path = root / "hq.yml"
    try:
        return _decode(read_text(path), INSTANCE) if present(path) else None
    except Unreadable:
        raise
    except OSError as e:
        raise Unreadable(e.errno, cause(e), str(path)) from None
    except BAD_CONFIG as e:
        raise Unreadable(None, "; ".join(_why(e)), str(path)) from None


def load_instance(root: Path | None) -> dict:
    """hq.yml as a dict, {} when absent. One that is blank, cannot be read, or whose rules are not valid raises
    Unreadable, so no command goes on without them. A report gets the keys that are valid, and check_instance's errors."""
    if not root:
        return {}
    try:
        data = _instance(root) or {}
    except Unreadable:
        if REPORTING.get():
            return {}
        raise
    if REPORTING.get():
        broken = {*instance_errors(data)}
        broken |= {"default_lane"} if "lanes" in broken else set()  # it names one of them
        return {k: v for k, v in data.items() if k not in broken}
    errors = check_rules(data)
    if errors:
        raise _bad_instance(root, errors)
    return data


def _bad_instance(root: Path, errors: list[str]) -> Unreadable:
    return Unreadable(None, redact("; ".join(e.removeprefix("hq.yml: ") for e in errors)), str(root / "hq.yml"))


def load_lanes(root: Path | None) -> dict:
    """load_instance for a command that reads `lanes` or `default_lane`: a bad one stops it, an absent one is the
    engine's default."""
    data = load_instance(root)
    errors = lane_errors(data)
    if errors:
        raise _bad_instance(root, errors)
    return data


def committed_instance(raw: str | bytes, where: str) -> dict:
    """hq.yml's text in a commit. `hq check all` judges the file it is edited into, so only its shape counts here."""
    return _from_text(raw, INSTANCE, where)


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def rule_errors(data: dict) -> dict[str, list[str]]:
    """Errors, by key, in the hq.yml keys that decide who may do what, and where: every command refuses these."""
    found = {key: [f"hq.yml: {key} must be true or false"] for key in ("jev", "hosted_agents")
             if key in data and type(data[key]) is not bool}
    if "gate_label" in data and not _text(data["gate_label"]):
        found["gate_label"] = ["hq.yml: gate_label must be non-empty text"]
    if "brain" in data:
        found["brain"] = bad_path(data["brain"], "hq.yml: brain") if _text(data["brain"]) \
            else ["hq.yml: brain must be non-empty text"]
    if "hq" in data:  # the HQ repo this factory belongs to, owner/name; `hq check all` checks it against the HQ
        found["hq"] = check_declared(data)
    if "owners" in data:
        found["owners"] = check_owners(data["owners"])
    if "repo_rules" in data:
        found["repo_rules"] = check_repo_rules(data)
    if "repo_review" in data:
        found["repo_review"] = check_repo_review(data)
    if "vault" in data:  # names only, as in repo_vaults (#284)
        found["vault"] = check_names("hq.yml: vault", data["vault"])
    if "repo_vaults" in data:
        found["repo_vaults"] = check_repo_vaults(data)
    if "repos" in data:
        found["repos"] = check_repos(data["repos"])
    return {key: errors for key, errors in found.items() if errors}


def check_rules(data: dict) -> list[str]:
    """rule_errors as one list. The rest of the file's lint is instance_errors', which `hq check all` runs."""
    return [e for errors in rule_errors(data).values() for e in errors]


def check_repos(value) -> list[str]:
    if not isinstance(value, list):
        return ["hq.yml: repos must be a list of owner/name"]
    errors, seen = [], set()
    for repo in value:
        if not isinstance(repo, str) or not REPO_RE.fullmatch(repo):
            errors.append(f"hq.yml: repos entry {redact(repr(repo))} must be owner/name")
        elif repo.casefold() in seen:
            errors.append(f"hq.yml: repos lists {repo!r} twice")
        else:
            seen.add(repo.casefold())
    return errors


def instance_errors(data: dict) -> dict[str, list[str]]:
    """Every error in hq.yml by key, less a missing `lanes`, which only `hq check all` needs."""
    found: dict[str, list[str]] = {}
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        found["schema_version"] = ["hq.yml: schema_version must be 1"]
    if "kind" in data:
        found["kind"] = ["hq.yml: kind is no longer used; remove it and set jev, hosted_agents and brain directly"]
    if "env_paths" in data:
        found["env_paths"] = ["hq.yml: env_paths is retired (#285): hq no longer reads $HQ_BRAIN or ../hq-brain; remove it "
                              "and set brain: to the brain's folder inside the factory repo, such as brain for a submodule"]
    found.update({key: [f"hq.yml: {key} must be non-empty text"] for key in ("name", "gate_label", "gate_column")
                  if not _text(data.get(key))})
    if "upstream_brains" in data:
        found["upstream_brains"] = [
            "hq.yml: upstream_brains is retired (#283): no factory reads another factory's brain; remove it "
            "and put shared rules in your HQ repo's org.yml and docs, linked with hq: owner/name"]
    if "people" in data:
        found["people"] = check_people(data["people"])
    if "wake" in data:
        found["wake"] = check_wake(data["wake"])
    if "dream" in data:
        found["dream"] = check_dream(data["dream"])
    found.update(rule_errors(data))
    found["lanes"] = lane_errors(data)
    return {key: errors for key, errors in found.items() if errors}


def check_instance(root: Path, lanes: bool = False) -> list[str]:
    """hq.yml errors; missing lanes count only for `hq check all`, so commands that read repos work before lanes exist.
    Raises Unreadable for a file that cannot be opened, except in a report."""
    try:
        data = _instance(root)
    except Unreadable as e:
        if e.errno is not None and not REPORTING.get():
            raise
        return [f"hq.yml: {'' if e.errno is None else 'cannot read: '}{e.strerror}"]
    if data is None:
        return ["hq.yml: must be a map"]
    errors = [e for key, found in instance_errors(data).items() if key != "lanes" for e in found]
    return errors + (check_lanes(data) if lanes else lane_errors(data))


def check_declared(data: dict) -> list[str]:
    """hq.yml `hq`: syntax only, so `hq check all` passes without a local HQ checkout."""
    value = data["hq"]
    if not isinstance(value, str) or not REPO_RE.fullmatch(value):
        return [f"hq.yml: hq must be your HQ repo as owner/name, not {redact(repr(value))}"]
    return []


def check_owners(value) -> list[str]:
    """Errors in hq.yml `owners`, a non-empty list of GitHub logins allowed to approve gated work."""
    if not isinstance(value, list) or not value:
        return ["hq.yml: owners must be a non-empty list of GitHub logins"]
    errors, seen = [], set()
    for entry in value:
        if not isinstance(entry, str) or not LOGIN_RE.fullmatch(entry) or SECRET_RE.search(entry):
            errors.append(f"hq.yml: owners entry {redact(str(entry))!r}: must be a GitHub login")
        elif entry.casefold() in seen:
            errors.append(f"hq.yml: owners lists {entry!r} twice")
        else:
            seen.add(entry.casefold())
    return errors


def check_people(value) -> list[str]:
    """Errors in hq.yml `people`, which maps a GitHub login to a brain person handle for `hq brain recall`."""
    if not isinstance(value, dict):
        return ["hq.yml: people must map a GitHub login to a person handle"]
    return [f"hq.yml: people entry {redact(str(login))!r}: must map a GitHub login to a handle of lowercase letters, "
            "digits, - and _" for login, handle in value.items()
            if not isinstance(login, str) or not LOGIN_RE.fullmatch(login) or not isinstance(handle, str)
            or not HANDLE_RE.fullmatch(handle) or SECRET_RE.search(f"{login} {handle}")]


def lane_errors(data: dict) -> list[str]:
    """check_lanes for the lane keys that are there. An hq.yml without `lanes` has the engine's."""
    lanes = data.get("lanes", DEFAULT_LANES)
    first = next(iter(lanes), None) if isinstance(lanes, dict) else None
    return check_lanes({"lanes": lanes, "default_lane": data.get("default_lane", first)})


def check_lanes(data: dict) -> list[str]:
    lanes = data.get("lanes")
    if not isinstance(lanes, dict) or not lanes:
        return ["hq.yml: lanes must be a non-empty map of lane name to description, steps and optional effort"]
    errors = []
    for name, lane in lanes.items():
        lane = lane if isinstance(lane, dict) else {}
        if not isinstance(lane.get("description"), str) or not lane["description"].strip():
            errors.append(f"hq.yml: lanes {name}: description must be non-empty text")
        steps = lane.get("steps")
        if not isinstance(steps, list) or not steps or not all(isinstance(x, str) and x.strip() for x in steps):
            errors.append(f"hq.yml: lanes {name}: steps must be a non-empty list of text")
        if "effort" in lane and lane["effort"] not in LANE_EFFORTS:
            errors.append(f"hq.yml: lanes {name}: effort must be low, medium or high, not {lane['effort']!r}")
    default = data.get("default_lane")
    if not isinstance(default, str) or default not in lanes:
        errors.append(f"hq.yml: default_lane must name one of lanes, not {default!r}")
    return errors


def check_dream(value) -> list[str]:
    """Errors in hq.yml `dream:` (writer and pruner harness, model and effort for `hq brain dream`)."""
    if not isinstance(value, dict):
        return ["hq.yml: dream must be a map with writer and/or pruner"]
    errors = [f"hq.yml: dream.{key}: unknown key (use {', '.join(DREAM_ROLES)})"
              for key in value if key not in DREAM_ROLES]
    for role in DREAM_ROLES:
        if role not in value:
            continue
        cfg = value[role]
        if not isinstance(cfg, dict):
            errors.append(f"hq.yml: dream.{role} must be a map")
            continue
        errors.extend(f"hq.yml: dream.{role}.{key}: unknown key (use {', '.join(DREAM_KEYS)})"
                      for key in cfg if key not in DREAM_KEYS)
        if "harness" in cfg and cfg["harness"] not in DREAM_HARNESSES:
            errors.append(f"hq.yml: dream.{role}.harness must be one of {', '.join(DREAM_HARNESSES)}, "
                          f"got {cfg['harness']!r}")
        if "model" in cfg and (not isinstance(cfg["model"], str) or not cfg["model"].strip()
                               or "\n" in cfg["model"] or SECRET_RE.search(cfg["model"])):
            errors.append(f"hq.yml: dream.{role}.model must be non-empty single-line text")
        if "effort" in cfg and cfg["effort"] not in DREAM_EFFORTS:
            errors.append(f"hq.yml: dream.{role}.effort must be one of {', '.join(DREAM_EFFORTS)}, "
                          f"got {cfg['effort']!r}")
    return errors


def check_wake(value: object) -> list[str]:
    """Validate an optional hq.yml `wake` block."""
    if not isinstance(value, dict):
        return ["hq.yml: wake must be a map"]
    errors = [f"hq.yml: wake has unknown key {key!r}" for key in value if key not in WAKE_KEYS]
    if "enabled" in value and type(value["enabled"]) is not bool:
        errors.append("hq.yml: wake.enabled must be true or false")
    errors.extend(
        f"hq.yml: wake.{key} must be a positive integer"
        for key in WAKE_INT_KEYS
        if key in value and (type(value[key]) is not int or value[key] < 1)
    )
    return errors


def check_names(where: str, value) -> list[str]:
    """Errors in a list of entry names. A bad entry is named by its position, never its value."""
    if not isinstance(value, list):
        return [f"{where} must be a list of entry names such as STRIPE_KEY, never values"]
    errors, seen = [], set()
    for n, entry in enumerate(value, 1):
        if isinstance(entry, str) and SECRET_RE.search(entry):
            errors.append(f"{where} entry {n} looks like a secret value ([redacted]); list the entry's name, such as "
                          "STRIPE_KEY, never its value")
        elif not isinstance(entry, str) or not VAULT_NAME_RE.fullmatch(entry):
            errors.append(f"{where} entry {n} must be an UPPER_SNAKE name such as STRIPE_KEY, never a value")
        elif entry in seen:
            errors.append(f"{where} lists {entry} twice")
        else:
            seen.add(entry)
    return errors


def check_repo_vaults(data: dict) -> list[str]:
    """hq.yml `repo_vaults`: names only, each repo connected in `repos`, each name at one level."""
    errors, own = [], set() if check_names("", data.get("vault", [])) else set(data.get("vault", []))
    grants = data["repo_vaults"]
    if not isinstance(grants, dict):
        return ["hq.yml: repo_vaults must map each connected owner/name in repos to a list of entry names"]
    repos = data.get("repos") if isinstance(data.get("repos"), list) else []
    connected = {r.casefold() for r in repos if isinstance(r, str)}
    seen = set()
    for n, (repo, names) in enumerate(grants.items(), 1):
        if not isinstance(repo, str) or SECRET_RE.search(repo) or not REPO_RE.fullmatch(repo):
            errors.append(f"hq.yml: repo_vaults key {n} must be a connected repo as owner/name")
            continue
        where = f"hq.yml: repo_vaults {repo}"
        if repo.casefold() not in connected:
            errors.append(f"{where}: {repo} is not in repos; connect it there or remove its entry")
        elif repo.casefold() in seen:
            errors.append(f"hq.yml: repo_vaults lists {repo} twice")
        seen.add(repo.casefold())
        bad = check_names(where, names)
        errors += bad or [f"{where}: {name} is also in hq.yml vault; name an entry at one level" for name in names
                          if name in own]
    return errors


def check_repo_rules(data: dict, org_policy: dict | None = None) -> list[str]:
    """Validate optional tightening-only `hq.yml` `repo_rules` map."""
    if "repo_rules" not in data or data["repo_rules"] is None:
        return []
    raw = data["repo_rules"]
    if not isinstance(raw, dict):
        return ["hq.yml: repo_rules must be a map of connected owner/name to jev and/or hosted_agents"]
    repos = data.get("repos")
    connected = {r.casefold(): r for r in repos if isinstance(r, str)} if isinstance(repos, list) else {}
    errors: list[str] = []
    seen: set[str] = set()
    for repo, entry in raw.items():
        if not isinstance(repo, str) or not REPO_RE.fullmatch(repo):
            errors.append("hq.yml: repo_rules keys must be connected owner/name entries")
            continue
        key_cf = repo.casefold()
        if key_cf in seen:
            errors.append(f"hq.yml: repo_rules lists {repo} twice")
            continue
        seen.add(key_cf)
        if key_cf not in connected:
            errors.append(f"hq.yml: repo_rules entry {repo} is not in hq.yml repos")
        if not isinstance(entry, dict) or not entry:
            errors.append(f"hq.yml: repo_rules.{repo} must be a non-empty map with jev and/or hosted_agents")
            continue
        for rule_key, val in entry.items():
            if rule_key not in DATA_RULES:
                errors.append(f"hq.yml: repo_rules.{repo}.{rule_key}: unknown key (use {', '.join(DATA_RULES)})")
                continue
            if type(val) is not bool:
                errors.append(f"hq.yml: repo_rules.{repo}.{rule_key} must be true or false")
                continue
            factory_val = data.get(rule_key) is True
            if val is True and not factory_val:
                errors.append(
                    f"hq.yml: repo_rules.{repo}.{rule_key}: true cannot widen factory {rule_key}: false"
                )
            if org_policy is not None and org_policy.get(rule_key) is False and val is True:
                errors.append(
                    f"hq.yml: repo_rules.{repo}.{rule_key}: true cannot widen HQ {rule_key}: false"
                )
    return errors


def parse_board(value: object, where: str = "--board") -> tuple[str, int]:
    """Validate and parse OWNER/NUMBER into (owner, project_number)."""
    if not isinstance(value, str):
        raise HqError(f"{where} must be OWNER/NUMBER, got {type(value).__name__}")
    raw = value.strip()
    m = BOARD_RE.fullmatch(raw)
    if not m or int(m.group(2)) < 1 or SECRET_RE.search(raw):
        raise HqError(f"{where} must be OWNER/NUMBER with a positive project number, got {redact(raw)!r}")
    return m.group(1), int(m.group(2))


def _valid_relative_path(path_str: str) -> bool:
    if not path_str or not path_str.strip() or "\n" in path_str or "\r" in path_str:
        return False
    if path_str.startswith(("/", "~", "\\")):
        return False
    return ".." not in Path(path_str).parts


def _check_string_list(value: object, where: str) -> list[str]:
    if not isinstance(value, list):
        return [f"{where} must be a list of non-empty strings"]
    errors: list[str] = []
    seen: set[str] = set()
    for i, item in enumerate(value):
        if not isinstance(item, str) or not item.strip() or item.splitlines() != [item]:
            errors.append(f"{where}[{i}] must be a single non-empty line")
            continue
        if SECRET_RE.search(item):
            errors.append(f"{where}[{i}] looks like a secret")
            continue
        norm = item.strip()
        if norm in seen:
            errors.append(f"{where} lists {redact(norm)!r} twice")
        else:
            seen.add(norm)
    return errors


def check_repo_review(data: dict) -> list[str]:
    """Validate optional `hq.yml` `repo_review` map keyed by connected `owner/name` repo."""
    raw = data.get("repo_review")
    if raw is None:
        return []
    if not isinstance(raw, dict):
        return ["hq.yml: repo_review must be a map keyed by connected owner/name repo"]
    repos = data.get("repos") if isinstance(data.get("repos"), list) else []
    connected = {r.casefold(): r for r in repos if isinstance(r, str)}
    errors: list[str] = []
    seen_repos: set[str] = set()
    for repo_key, entry in raw.items():
        if not isinstance(repo_key, str) or not REPO_RE.fullmatch(repo_key):
            errors.append(f"hq.yml: repo_review key {redact(str(repo_key))!r} must be owner/name")
            continue
        low = repo_key.casefold()
        if low in seen_repos:
            errors.append(f"hq.yml: repo_review lists {repo_key!r} twice")
            continue
        seen_repos.add(low)
        if low not in connected:
            errors.append(f"hq.yml: repo_review repo {repo_key!r} is not listed in hq.yml repos")
        where = f"hq.yml: repo_review.{repo_key}"
        if not isinstance(entry, dict) or not entry:
            errors.append(f"{where} must be a non-empty map")
            continue
        unknown = sorted(str(k) for k in entry if k not in REPO_REVIEW_KEYS)
        if unknown:
            errors.append(f"{where}: unknown key(s): {', '.join(unknown)}")
        errors += check_review_rules(where, entry)
        for list_key in ("required_checks", "after_draft_checks"):
            if list_key in entry:
                errors.extend(_check_string_list(entry[list_key], f"{where}.{list_key}"))
        if "board" in entry:
            try:
                parse_board(entry["board"], f"{where}.board")
            except HqError as exc:
                errors.append(str(exc))
    return errors


def check_review_rules(where: str, entry: dict) -> list[str]:
    """Errors in the review rules that hq.yml `repo_review` and a repo's jflow `done_policy` share."""
    errors: list[str] = []
    if "exact_head" in entry and type(entry["exact_head"]) is not bool:
        errors.append(f"{where}.exact_head must be true or false")
    if "bookkeeping_paths" in entry:
        bp = entry["bookkeeping_paths"]
        if not isinstance(bp, list):
            errors.append(f"{where}.bookkeeping_paths must be a list of relative paths")
        else:
            seen_bp: set[str] = set()
            for i, p in enumerate(bp):
                if not isinstance(p, str) or not _valid_relative_path(p) or SECRET_RE.search(p):
                    errors.append(f"{where}.bookkeeping_paths[{i}] must be a valid relative path")
                elif p in seen_bp:
                    errors.append(f"{where}.bookkeeping_paths lists {p!r} twice")
                else:
                    seen_bp.add(p)
    if entry.get("exact_head") is True and entry.get("bookkeeping_paths"):
        errors.append(f"{where}: cannot set both exact_head: true and non-empty bookkeeping_paths")
    if "required_suites" in entry:
        suites = entry["required_suites"]
        if not isinstance(suites, list):
            errors.append(f"{where}.required_suites must be a list of {{name, command?}} objects")
        else:
            seen_suites: set[str] = set()
            for i, s in enumerate(suites):
                swhere = f"{where}.required_suites[{i}]"
                if not isinstance(s, dict):
                    errors.append(f"{swhere} must be an object with name and optional command")
                    continue
                extra = sorted(str(k) for k in s if k not in ("name", "command"))
                if extra or "name" not in s:
                    errors.append(f"{swhere} must have name and optional command only")
                    continue
                name = s.get("name")
                if not isinstance(name, str) or not name.strip() or name.splitlines() != [name] or SECRET_RE.search(name):
                    errors.append(f"{swhere}.name must be a single non-empty line")
                elif name in seen_suites:
                    errors.append(f"{where}.required_suites lists {name!r} twice")
                else:
                    seen_suites.add(name)
                if "command" in s and s["command"] is not None:
                    cmd = s["command"]
                    ok_str = isinstance(cmd, str) and bool(cmd.strip()) and cmd.splitlines() == [cmd] and not SECRET_RE.search(cmd)
                    ok_list = (
                        isinstance(cmd, list)
                        and bool(cmd)
                        and all(isinstance(x, str) and bool(x) and not SECRET_RE.search(x) for x in cmd)
                    )
                    if not (ok_str or ok_list):
                        errors.append(f"{swhere}.command must be a non-empty string or list of strings")
    return errors


# ---------------------------------------------------------------- org.yml

ORG_FILE = "org.yml"
PRINCIPLES = ("different_vendors", "zero_human_merge")
REQUIRED = ("schema_version", "name", "factories", *DATA_RULES, *PRINCIPLES)
OPTIONAL = ("owners", "docs", "vault")
ORG = Profile(parse_yaml, required=True)


def check_org(hq_dir: Path) -> list[str]:
    """Every error in an HQ repo, for a caller that uses none of its values."""
    return read_org(hq_dir)[1]


def read_org(hq_dir: Path) -> tuple[dict | None, list[str]]:
    """(org.yml as a map, None when it holds none; every error in the HQ repo): its schema, a brain anywhere, a doc path
    outside the repo, a vault entry that is not a name, and any line that looks like a secret, whose value is never
    repeated. The file is read once, so the map is the very copy that was checked: use it only when there is no error."""
    hq_dir = resolved(hq_dir)
    path, text, data, errors = hq_dir / ORG_FILE, "", None, []
    try:
        if present(path):
            text = read_text(path)
            data = _decode(text, ORG)
        else:
            errors.append(f"{hq_dir}: no {ORG_FILE}; `hq org init` makes one")
    except (OSError, *BAD_CONFIG) as e:
        errors.append(str(BadSettings(path, _why(e))))
        if isinstance(e, UnicodeDecodeError):
            text = e.object.decode("utf-8", "replace")
    if os.path.lexists(hq_dir / "brain"):
        errors.append("brain/: an HQ has no brain; brains live in factories, so move it into one and delete it here")
    errors += secret_lines(ORG_FILE, text)
    if data is None:
        return None, errors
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
            if not isinstance(entry, str) or not REPO_RE.fullmatch(entry):
                errors.append(f"{ORG_FILE}: factories entry {redact(repr(entry))} must be owner/name")
            elif entry.casefold() in seen:
                errors.append(f"{ORG_FILE}: factories lists {entry} twice")
            else:
                seen.add(entry.casefold())
    if "owners" in data:
        errors += [e.replace("hq.yml", ORG_FILE) for e in check_owners(data["owners"])]
    if "docs" in data:
        errors += check_docs(hq_dir, data["docs"])
    if "vault" in data:
        errors += check_names(f"{ORG_FILE}: vault", data["vault"])
    return data, errors


def check_docs(hq_dir: Path, docs) -> list[str]:
    if not isinstance(docs, list):
        return [f"{ORG_FILE}: docs must be a list of Markdown paths inside the HQ repo"]
    errors = []
    for entry in docs:
        if not isinstance(entry, str) or not entry.strip():
            errors.append(f"{ORG_FILE}: docs entry {entry!r} must be a relative Markdown path")
            continue
        if "\0" in entry:
            errors.append(f"{ORG_FILE}: docs entry {entry!r} holds a NUL byte")
            continue
        path = Path(entry)
        target = resolved(hq_dir / path)
        if path.is_absolute() or entry.startswith("~") or not target.is_relative_to(hq_dir):
            errors.append(f"{ORG_FILE}: docs entry {entry} leaves the HQ repo; list paths inside it")
        elif path.suffix.lower() != ".md":
            errors.append(f"{ORG_FILE}: docs entry {entry} must be a Markdown (.md) file")
        elif not os.path.isfile(target):
            errors.append(f"{ORG_FILE}: docs entry {entry} does not exist in the HQ repo")
        else:
            try:
                target.open("rb").close()
            except OSError as e:
                errors.append(f"{ORG_FILE}: docs entry {entry} cannot be read: {cause(e)}")
    return errors


# ---------------------------------------------------------------- seats: roster.yml and .jflow/config.json

SEAT_STEPS = ("spec", "build", "check", "done")
WAKES = ("session", "mention", "webhook", "resident")
SECRET_NAME_RE = re.compile(r"[A-Z][A-Z0-9_]*")
LOCKED_RULES = ("public_paid_needs_human", "checker_read_only", "no_secrets")
POOL_KEYS = ("harness", "model", "vendor")


def _version(data: dict) -> list[str]:
    ok = "schema_version" not in data or (type(data["schema_version"]) is int and data["schema_version"] == 1)
    return [] if ok else ["schema_version must be 1"]


def _types(data: dict, kinds: dict[str, type]) -> list[str]:
    return [f"{key} must be {'true or false' if kind is bool else 'a map'}" for key, kind in kinds.items()
            if key in data and type(data[key]) is not kind]


def _seat_shape(where: str, seat) -> list[str]:
    """A seat and each fallback under it: maps, whose names are text."""
    while True:
        if not isinstance(seat, dict):
            return [f"{where} must be a map"]
        bad = [k for k in ("harness", "model", "vendor", "effort") if seat.get(k) is not None and not isinstance(seat[k], str)]
        if bad:
            return [f"{where}.{bad[0]} must be text"]
        if "pool" in seat and not (isinstance(seat["pool"], list) and all(isinstance(p, dict) for p in seat["pool"])):
            return [f"{where}.pool must be a list of maps"]
        if seat.get("fallback") is None:
            return []
        where, seat = f"{where}.fallback", seat["fallback"]


def seat_shapes(data: dict) -> list[str]:
    """What a caller may rely on in either file: `seats` maps names to seats, and `different_vendors` is true or false."""
    errors = _types(data, {"seats": dict, "different_vendors": bool})
    seats = data.get("seats") if isinstance(data.get("seats"), dict) else {}
    for step, seat in seats.items():
        errors += _seat_shape(f"seats.{step}", seat)
    return errors + (_seat_shape("other_vendor", data["other_vendor"]) if data.get("other_vendor") is not None else [])


def roster_shapes(data: dict) -> list[str]:
    errors = _version(data) + seat_shapes(data) + _types(data, {"repos": dict})
    for repo, entry in data["repos"].items() if isinstance(data.get("repos"), dict) else ():
        errors += [f"repos.{repo}: {e}" for e in (seat_shapes(entry) if isinstance(entry, dict) else ["must be a map"])]
    return errors


SETUP_KEYS = ("seats", "repos", "different_vendors", "other_vendor", "tools", "secrets")  # what hq web's Setup shows


def _not_json(where: str, value) -> list[str]:
    """What JSON cannot hold in a YAML value, such as a date, a set or a key that is no text. Named by its place alone."""
    if isinstance(value, dict):
        return [e for k, v in value.items()
                for e in (_not_json(f"{where}.{k}", v) if isinstance(k, str) else [f"{where} has a key that is not text"])]
    if isinstance(value, list):
        return [e for i, v in enumerate(value) for e in _not_json(f"{where}[{i}]", v)]
    plain = value is None or type(value) in (str, bool, int) or (type(value) is float and math.isfinite(value))
    return [] if plain else [f"{where} must be text, a number, true or false"]


def setup_errors(roster: dict) -> list[str]:
    """Errors in what hq web's Setup shows of a roster.yml and sends to the browser, beyond roster_shapes'."""
    errors = [e for key in SETUP_KEYS if key in roster for e in _not_json(key, roster[key])]
    errors += [e for key in ("tools", "secrets") if roster.get(key) is not None for e in names_list(key, roster[key])]
    seats = {"other_vendor": roster.get("other_vendor")}
    for where, entry in (("", roster), *((f"repos.{repo}.", entry) for repo, entry in (roster.get("repos") or {}).items())):
        seats.update({f"{where}seats.{step}": seat for step, seat in entry.get("seats", {}).items()})
    for where, seat in seats.items():
        while seat:
            errors += [f"{where}.{key} must be text" for key in ("role", "reason")
                       if seat.get(key) is not None and not isinstance(seat[key], str)]
            where, seat = f"{where}.fallback", seat.get("fallback")
    return list(dict.fromkeys(errors))


ROSTER = Profile(parse_yaml, roster_shapes)


def read_roster(root: Path) -> dict | None:
    """roster.yml, None when absent and {} when blank. check_roster has the rest of its rules."""
    return _read(root / "roster.yml", ROSTER)


def committed_roster(raw: str | bytes, where: str) -> dict:
    """roster.yml's text in a commit."""
    return _from_text(raw, ROSTER, where)


def check_done_policy(value) -> list[str]:
    """Errors in the jflow config's `done_policy`: when a pull request counts as reviewed."""
    if not isinstance(value, dict):
        return ["done_policy must be a map"]
    known = ("bookkeeping_paths", "protected_paths", "exact_head", "required_suites")
    errors = [f"done_policy: unknown key {redact(str(k))!r}" for k in value if k not in known] + check_review_rules("done_policy", value)
    paths, suites = value.get("protected_paths", []), value.get("required_suites")
    if not isinstance(paths, list) or not all(isinstance(p, str) and _valid_relative_path(p) for p in paths):
        errors.append("done_policy.protected_paths must be a list of relative paths")
    # jflow runs each suite, so its command is optional only in hq.yml's repo_review
    return errors + [f"done_policy.required_suites[{i}].command is missing" for i, s in enumerate(suites if isinstance(suites, list) else [])
                     if isinstance(s, dict) and s.get("command") is None]


def check_jflow(data: dict) -> list[str]:
    # jflow takes a null done_policy for none, which is looser than most: only a missing key may mean the defaults.
    return _version(data) + seat_shapes(data) + (check_done_policy(data["done_policy"]) if "done_policy" in data else [])


JFLOW = Profile(parse_json, check_jflow)


def read_jflow(path: Path, required: bool = False, inside: Path | None = None) -> dict | None:
    """A jflow config file: .jflow/config.json, or the one a run gets through JFLOW_CONFIG, which is `required` and so
    may be neither absent nor blank."""
    return _required(path, JFLOW, inside) if required else _read(path, JFLOW, inside)


def committed_jflow(raw: str | bytes, where: str) -> dict:
    """.jflow/config.json's text on a branch."""
    return _from_text(raw, JFLOW, where)


def _required(path: Path, profile: Profile, inside: Path | None = None) -> dict:
    data = _read(path, profile._replace(required=True), inside)
    if data is None:
        raise BadSettings(path, ["cannot read: it is missing"])
    return data


def check_locked_rules(where: str, rules) -> list[str]:
    """A config may repeat the locked safety rules, only as true; it can never turn one off or add one."""
    if not isinstance(rules, dict):
        return [f"{where}: rules must be a map"]
    return [f"{where}: rules.{k} is locked to true" if k in LOCKED_RULES else f"{where}: unknown rule '{k}'"
            for k, v in rules.items() if k not in LOCKED_RULES or v is not True]


def secret_lines(where: str, text: str) -> list[str]:
    return [f"{where}:{n}: looks like it contains a secret; remove it"
            for n, line in enumerate(text.splitlines(), 1) if SECRET_RE.search(line)]


def check_secrets(root: Path, paths: list[Path]) -> list[str]:
    """Names each file and line that looks like it holds a secret, never the secret itself."""
    errors = []
    for path in paths:
        if os.path.isfile(path):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                if not REPORTING.get():
                    raise
                errors.append(f"{path.relative_to(root).as_posix()}: cannot read: {cause(e)}")
                continue
            errors += secret_lines(path.relative_to(root).as_posix(), text)
    return errors


def read_yaml(root: Path, path: Path) -> tuple[object, list[str]]:
    """(data, errors) for a YAML file that is no settings file, such as agents/*.yml; errors never repeat a line of it."""
    try:
        return parse_yaml(read_text(path)), []
    except (OSError, *BAD_CONFIG) as e:
        return None, [f"{path.relative_to(root).as_posix()}: cannot read: {cause(e)}"]


def seat_files(root: Path) -> list[Path]:
    return [root / "roster.yml", *sorted(root.glob("agents/*.yml")), *sorted(root.glob("harnesses/*.yml"))]


def names_list(where: str, value, secret_names: bool = False) -> list[str]:
    """A list of names; a secret entry must be a name such as GH_TOKEN. Errors never repeat a value."""
    if not isinstance(value, list):
        return [f"{where} must be a list"]
    errors = [f"{where}[{i}] must be non-empty text" for i, v in enumerate(value) if not isinstance(v, str) or not v.strip()]
    if secret_names:
        errors += [f"{where}[{i}] must be a secret name such as GH_TOKEN, never a value" for i, v in enumerate(value)
                   if isinstance(v, str) and v.strip() and not SECRET_NAME_RE.fullmatch(v)]
    return errors


def load_roles(root: Path) -> tuple[dict, list[str]]:
    roles, errors = {}, []
    for path in sorted(root.glob("agents/*.yml")):
        where = f"agents/{path.name}"
        data, e = read_yaml(root, path)
        if e or not isinstance(data, dict):
            errors += e or [f"{where}: must be a map"]
            continue
        if not isinstance(data.get("job"), str) or not data["job"].strip():
            errors.append(f"{where}: job must be non-empty text")
        if "skill" in data and (not isinstance(data["skill"], str) or not data["skill"].strip()):
            errors.append(f"{where}: skill must be non-empty text")
        steps = data.get("steps", [])
        if not isinstance(steps, list) or any(s not in SEAT_STEPS for s in steps):
            errors.append(f"{where}: steps must list jflow steps from {', '.join(SEAT_STEPS)}")
            steps = []
        roles[path.stem] = {**data, "steps": steps}
    return roles, errors


def load_harnesses(root: Path) -> tuple[dict, list[str]]:
    harnesses, errors = {}, []
    for path in sorted(root.glob("harnesses/*.yml")):
        where = f"harnesses/{path.name}"
        data, e = read_yaml(root, path)
        if e or not isinstance(data, dict):
            errors += e or [f"{where}: must be a map"]
            continue
        for key in ("name", "command", "pays_from"):
            if not isinstance(data.get(key), str) or not data[key].strip():
                errors.append(f"{where}: {key} must be non-empty text")
        wake = data.get("wake")
        if not isinstance(wake, list) or not wake or any(w not in WAKES for w in wake):
            errors.append(f"{where}: wake must list one or more of {', '.join(WAKES)}")
        models = data.get("models")
        if not isinstance(models, dict) or not models or not all(
                isinstance(v, str) and isinstance(m, list) and m and all(isinstance(x, str) and x for x in m)
                for v, m in models.items()):
            errors.append(f"{where}: models must map each vendor to a non-empty list of model ids")
            models = {}
        errors += names_list(f"{where}: secrets", data.get("secrets", []), secret_names=True)
        harnesses[path.stem] = {**data, "models": models}
    return harnesses, errors


def check_seat(where: str, seat, step: str, roles: dict, harnesses: dict, top: bool = True,
               override: bool = False) -> list[str]:
    """One roster seat: a role (top level only), a harness that offers its vendor and model, an effort,
    and a fallback seat or null. An override also needs a reason."""
    if not isinstance(seat, dict):
        return [f"{where}: must be a seat map with harness, model, vendor and effort"]
    allowed = {"harness", "model", "vendor", "effort", "fallback"} | ({"role"} if top else set()) | (
        {"reason"} if override else set()) | ({"pool"} if top and step == "build" and not override else set())
    errors = [f"{where}: unknown key '{k}'" for k in seat if k not in allowed]
    errors += [f"{where}: {k} must be non-empty text" for k in ("harness", "model", "vendor", "effort")
               if not isinstance(seat.get(k), str) or not seat[k].strip()]
    if override and (not isinstance(seat.get("reason"), str) or not seat["reason"].strip()):
        errors.append(f"{where}: a per-repo seat needs a reason for the change from the default")
    if top:
        role = seat.get("role")
        if not isinstance(role, str) or role not in roles:
            errors.append(f"{where}: role '{role}' has no agents/{role}.yml")
        elif step not in roles[role]["steps"]:
            errors.append(f"{where}: role '{role}' does not fill the {step} step (agents/{role}.yml steps)")
    harness = seat.get("harness")
    if isinstance(harness, str) and harness.strip():
        offered = harnesses.get(harness, {}).get("models", {})
        vendor, model = seat.get("vendor"), seat.get("model")
        if harness not in harnesses:
            errors.append(f"{where}: harness '{harness}' has no harnesses/{harness}.yml")
        elif not isinstance(vendor, str) or vendor not in offered:
            errors.append(f"{where}: harness '{harness}' offers no vendor '{vendor}'")
        elif model not in offered[vendor]:
            errors.append(f"{where}: harness '{harness}' does not offer model '{model}' for vendor '{vendor}'")
    if seat.get("fallback") is not None:
        errors += check_seat(f"{where}.fallback", seat["fallback"], step, roles, harnesses, top=False)
    if "pool" in seat and "pool" in allowed:
        errors += check_pool(where, seat, harnesses)
    return errors


def model_key(model) -> str:
    """A model id with dotted and dashed versions spelled one way: claude-opus-5-5 and claude-opus-5.5 match."""
    return re.sub(r"(?<=\d)-(?=\d)", ".", str(model or "").replace(".", "-"))


def same_model(a, b) -> bool:
    """Two seats or pool entries name the same vendor and model."""
    return isinstance(a, dict) and isinstance(b, dict) and a.get("vendor") == b.get("vendor") \
        and model_key(a.get("model")) == model_key(b.get("model"))


def check_pool(where: str, seat: dict, harnesses: dict) -> list[str]:
    """seats.build.pool: untried builders, each a harness, model and vendor the harness offers, none the incumbent's
    model and no two the same."""
    pool = seat.get("pool")
    if not isinstance(pool, list):
        return [f"{where}.pool: must be a list of harness, model and vendor maps"]
    errors = []
    for i, entry in enumerate(pool):
        at = f"{where}.pool[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"{at}: must be a map with harness, model and vendor")
            continue
        errors += [f"{at}: unknown key '{k}'" for k in entry if k not in POOL_KEYS]
        bad = [k for k in POOL_KEYS if not isinstance(entry.get(k), str) or not entry[k].strip()]
        errors += [f"{at}: {k} must be non-empty text" for k in bad]
        if bad:
            continue
        offered = harnesses.get(entry["harness"], {}).get("models", {})
        if entry["harness"] not in harnesses:
            errors.append(f"{at}: harness '{entry['harness']}' has no harnesses/{entry['harness']}.yml")
        elif entry["model"] not in offered.get(entry["vendor"], []):
            errors.append(f"{at}: harness '{entry['harness']}' does not offer model '{entry['model']}' "
                          f"for vendor '{entry['vendor']}'")
        if same_model(entry, seat):
            errors.append(f"{at}: {entry['model']} is the incumbent build seat; a challenger must differ")
        if any(same_model(entry, other) for other in pool[:i]):
            errors.append(f"{at}: {entry['model']} is listed twice")
    return errors


def pool_vendor_errors(roster: dict, seats: dict) -> list[str]:
    """A challenger on the check seat's vendor would be checked by its own vendor, which jflow allows only with
    different_vendors: false."""
    build, check = (seats.get(k) if isinstance(seats.get(k), dict) else {} for k in ("build", "check"))
    pool = build.get("pool") if isinstance(build.get("pool"), list) else []
    vendor = check.get("vendor")
    if roster.get("different_vendors") is False or not vendor:
        return []
    return [f"roster.yml seats.build.pool[{i}]: vendor {vendor} is also the check seat's vendor, and different_vendors "
            f"is not false; a {vendor} builder needs a checker from another vendor, and a new checker must first be "
            "certified through the benchmarks/ replay gate (`hq benchmark`). Pick a builder on another vendor, or "
            "set different_vendors: false"
            for i, entry in enumerate(pool) if isinstance(entry, dict) and entry.get("vendor") == vendor]


def load_roster(root: Path) -> dict:
    """roster.yml as a map; raises HqError when it is missing or unreadable."""
    try:
        roster = read_roster(root)
    except BadSettings as e:
        raise BadSettings("roster.yml", e.why) from None
    if roster is None:
        raise HqError("roster.yml: missing; it sets the instance's jflow seats")
    if not roster:
        raise HqError("roster.yml: must be a map")
    return roster


def roster_repo(roster: dict, repo: str) -> dict:
    """The roster's per-repo entry for owner/name, matched without case; {} when it has none."""
    repos = roster.get("repos") if isinstance(roster.get("repos"), dict) else {}
    return next((v for k, v in repos.items() if str(k).casefold() == repo.casefold() and isinstance(v, dict)), {})


def check_roster(root: Path) -> tuple[list[str], list[str]]:
    """roster.yml, agents/*.yml and harnesses/*.yml: secrets, roles, harnesses, seats, overrides and rules.
    Returns (errors, warnings)."""
    errors = check_secrets(root, seat_files(root))
    roles, e = load_roles(root)
    errors += e
    harnesses, e = load_harnesses(root)
    errors += e
    try:
        roster = load_roster(root)
    except HqError as err:
        return [*errors, str(err)], []
    allowed = {"schema_version", "seats", "different_vendors", "other_vendor", "tools", "secrets", "repos", "rules"}
    errors += [f"roster.yml: unknown key '{k}'" for k in roster if k not in allowed]
    if type(roster.get("schema_version")) is not int or roster["schema_version"] != 1:
        errors.append("roster.yml: schema_version must be 1")
    seats = roster.get("seats")
    if not isinstance(seats, dict):
        errors.append("roster.yml: seats must map jflow steps to seats")
        seats = {}
    errors += [f"roster.yml: seats.{k} is not a jflow step; use {', '.join(SEAT_STEPS)}" for k in seats
               if k not in SEAT_STEPS]
    errors += [f"roster.yml: seats.{k} is missing" for k in ("spec", "build", "check") if k not in seats]
    for step in SEAT_STEPS:
        if step in seats:
            errors += check_seat(f"roster.yml seats.{step}", seats[step], step, roles, harnesses)
    errors += pool_vendor_errors(roster, seats)
    if "different_vendors" in roster and type(roster["different_vendors"]) is not bool:
        errors.append("roster.yml: different_vendors must be true or false")
    if "other_vendor" in roster:
        errors += check_seat("roster.yml other_vendor", roster["other_vendor"], "check", roles, harnesses)
    errors += names_list("roster.yml: tools", roster.get("tools", []))
    errors += names_list("roster.yml: secrets", roster.get("secrets", []), secret_names=True)
    if "rules" in roster:
        errors += check_locked_rules("roster.yml", roster["rules"])
    repos = roster.get("repos", {})
    if not isinstance(repos, dict):
        errors.append("roster.yml: repos must map owner/name to per-repo seats")
        repos = {}
    listed = load_instance(root).get("repos")  # check_instance reports a repos that is not a list
    connected = {r.casefold() for r in listed if isinstance(r, str)} if isinstance(listed, list) else set()
    merged = {"": seats}  # each repo's seats after its overrides, for the vendor independence check
    for repo, entry in repos.items():
        where = f"roster.yml repos.{repo}"
        if str(repo).casefold() not in connected:
            errors.append(f"{where}: {repo} is not a connected repo in hq.yml repos")
        if not isinstance(entry, dict) or set(entry) != {"seats"} or not isinstance(entry["seats"], dict):
            errors.append(f"{where}: must be a map with only seats")
            continue
        merged[repo] = {**seats, **entry["seats"]}
        for step, seat in entry["seats"].items():
            if step not in SEAT_STEPS:
                errors.append(f"{where}.seats.{step} is not a jflow step; use {', '.join(SEAT_STEPS)}")
            else:
                errors += check_seat(f"{where}.seats.{step}", seat, step, roles, harnesses, override=True)
    warnings = []
    other = roster.get("other_vendor") if isinstance(roster.get("other_vendor"), dict) else {}
    for repo, steps in merged.items():
        build, check = (steps.get(k) if isinstance(steps.get(k), dict) else {} for k in ("build", "check"))
        vendor, where = build.get("vendor"), f"roster.yml{' repos.' + repo if repo else ''}"
        if not vendor or vendor != check.get("vendor"):
            continue
        if roster.get("different_vendors") is False:
            warnings.append(f"{where}: build and check seats are both {vendor}; "
                            "a checker from another vendor catches different mistakes")
        elif other.get("vendor") in (None, vendor):
            # jflow swaps check to other_vendor here and refuses one on the builder's vendor; an unset
            # other_vendor would be jflow's own default, which hq cannot see.
            errors.append(f"{where}: build and check seats are both {vendor}, so jflow checks with other_vendor; "
                          f"set roster.yml other_vendor to a seat on another vendor than {vendor}")
    return errors, warnings


def load_valid_roster(root: Path) -> dict | None:
    """Validated roster.yml when the instance has one, else None. Raises HqError when roster.yml is invalid."""
    if not present(root / "roster.yml"):
        return None
    errors, _ = check_roster(root)
    if errors:
        raise HqError("roster.yml is not valid; fix it first (`hq check seats`):\n" + "\n".join(errors))
    return load_roster(root)


# ---------------------------------------------------------------- conductor's config.json

VALID_CLIS = frozenset({"claude", "codex", "copilot", "antigravity"})
ROUTE_KEYS = frozenset({"local_only", "cli", "models", "endpoint", "endpoint_env", "env"})
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def check_conductor(data: dict) -> list[str]:
    errors = _version(data) + _types(data, {"clis": dict, "routes": dict, "jev": dict, "different_vendors": bool})
    if isinstance(data.get("jev"), dict) and type(data["jev"].get("enabled", False)) is not bool:
        errors.append("jev.enabled must be true or false")
    if isinstance(data.get("clis"), dict) and not all(isinstance(cli, str) for cli in data["clis"].values()):
        errors.append("clis must map each vendor to a CLI's name")
    return errors


CONDUCTOR = Profile(parse_json, check_conductor)


def read_conductor(path: Path, required: bool = False) -> dict | None:
    """The installed conductor's config.json, or the `required` file that --config or $CONDUCTOR_CONFIG names, which also
    says its schema_version."""
    if not required:
        return _read(path, CONDUCTOR)
    data = _required(path, CONDUCTOR)
    if "schema_version" not in data:
        raise BadSettings(path, ["needs schema_version 1"])
    return data


def validate_conductor_routes(routes: object, clis: dict) -> str | None:
    if not isinstance(routes, dict):
        return "conductor config routes must be an object"
    for vendor, entry in routes.items():
        if not isinstance(vendor, str) or not vendor.strip() or vendor.splitlines() != [vendor]:
            return "conductor config routes key is invalid"
        if not isinstance(entry, dict):
            return "conductor config route entry must be an object"
        if set(entry) - ROUTE_KEYS:
            return "conductor config route entry has unknown key"
        if type(entry.get("local_only")) is not bool:
            return "conductor config route local_only must be true or false"
        cli = entry.get("cli")
        if cli is not None:
            if not isinstance(cli, str) or cli not in VALID_CLIS:
                return "conductor config route cli is unrecognized"
            mapped = clis.get(vendor)
            if mapped and mapped != cli:
                return "conductor config route cli mismatch"
        models = entry.get("models")
        if models is not None and (
            not isinstance(models, list)
            or not models
            or not all(isinstance(m, str) and m.strip() and m.splitlines() == [m] for m in models)
        ):
            return "conductor config route models is invalid"
        endpoint = entry.get("endpoint")
        if entry["local_only"] and not endpoint:
            return "local route endpoint is missing"
        if endpoint is not None and (
            not isinstance(endpoint, str) or not endpoint.strip() or endpoint.splitlines() != [endpoint]
        ):
            return "local route endpoint is invalid"
        endpoint_env = entry.get("endpoint_env")
        if endpoint_env is not None and (
            not isinstance(endpoint_env, str) or not ENV_NAME_RE.fullmatch(endpoint_env)
        ):
            return "local route endpoint_env is invalid"
        route_env = entry.get("env", {})
        if not isinstance(route_env, dict):
            return "local route env must be an object"
        for k, v in route_env.items():
            if not isinstance(k, str) or not ENV_NAME_RE.fullmatch(k):
                return "local route env contains invalid variable name"
            if not isinstance(v, str) or v.splitlines() != [v]:
                return "local route env contains invalid value"
    return None


# ---------------------------------------------------------------- .hq/repos.yml

def check_checkouts(data: dict) -> list[str]:
    if not all(isinstance(k, str) and REPO_RE.fullmatch(k) and isinstance(v, str) and v.strip() for k, v in data.items()) \
            or len({k.casefold() for k in data}) != len(data):
        return ["must map each owner/repo once to a local path"]
    return [e for repo, raw in data.items() for e in bad_path(raw, repo)]


def checkout_map(mapping: Path) -> dict[str, str]:
    """A factory's .hq/repos.yml, {} when it has none: owner/repo to a local path, each repo once."""
    return _read(mapping, Profile(parse_yaml, check_checkouts)) or {}


# ---------------------------------------------------------------- routing.yml

def check_routes(data: dict) -> list[str]:
    """Shape errors in what `hq route`, `hq docs`, `hq status doing` and the legacy hq web read."""
    errors = [f"{key} must be a map of maps" for key in ("agents", "task_types") if key in data
              and not (isinstance(data[key], dict) and all(isinstance(v, dict) for v in data[key].values()))]
    if errors:
        return errors
    for key, texts, lists in (("agents", ("name", "family", "build", "plan_review", "runs_on", "billing"), ("helpers",)),
                              ("task_types", ("label", "maker", "reviewer"), ("rubrics", "evidence"))):
        for name, entry in (data.get(key) or {}).items():
            where = f"{key}.{redact(str(name))}"
            errors += [f"{where}.{field} must be text" for field in texts
                       if entry.get(field) is not None and not isinstance(entry[field], str)]
            errors += [f"{where}.{field} must be a list of text" for field in lists if entry.get(field) is not None
                       and not (isinstance(entry[field], list) and all(isinstance(v, str) for v in entry[field]))]
            if key == "agents" and type(entry.get("wip", 1)) is not int:
                errors.append(f"{where}.wip must be a whole number")
    jev = data.get("jev")
    if jev is not None and not (isinstance(jev, dict) and isinstance(jev.get("model", ""), str)
                                and type(jev.get("act_above", 0)) in (int, float)):
        errors.append("jev must be a map of a text model and a number act_above")
    return errors


def read_routing(root: Path) -> dict | None:
    """routing.yml, None when absent. A legacy checkout's is all the settings it has."""
    return _read(root / "routing.yml", Profile(parse_yaml, check_routes))


def load_routing(root: Path) -> dict:
    """routing.yml for a command that needs one."""
    try:
        routing = read_routing(root)
    except BadSettings as e:
        raise BadSettings("routing.yml", e.why) from None
    if routing is None:
        raise HqError("routing.yml: missing; `hq check routing`, `hq route <type>` and `hq docs` need one")
    if not all(routing.get(k) for k in ("agents", "task_types")):
        raise HqError("routing.yml: must be a map with non-empty agents and task_types maps")
    unnamed = [f"{key}.{redact(str(name))}.{field} is missing" for key, field in (("agents", "name"), ("task_types", "label"))
               for name, entry in routing[key].items() if not entry.get(field)]
    if unnamed:
        raise BadSettings("routing.yml", unnamed)
    return routing
