#!/usr/bin/env python3
"""hq — deterministic tools for a software factory instance.

Anything that can be checked or formatted by code is done here instead of in skill prose:
rubric verdicts, REVIEW/SCORE/HANDOFF formats, PR and issue evidence checks, learnings,
routing, labels, WIP limits, the pipeline board, the human gate, the skills pin and overlays, and the hq brain (search over the factory's brain and its repos' memory), and the HQ an instance belongs to (`org.yml`). Skills tell agents *which command to run*.

An instance repo holds the data: `hq.yml` (with its connected `repos`), `routing.yml`, `rubrics/` and more.
`hq init` starts one. Run `hq --help` or `hq <command> --help`. Commands that touch GitHub use the `gh` CLI.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import contextvars
import datetime as dt
import errno
import hashlib
import itertools
import json
import math
import os
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from statistics import mean, median, variance
from urllib.parse import quote
from urllib.request import Request, urlopen

import yaml

import compat
import hosts
import org
import policy
import privacy
import readiness
import review_state
import vault
import wake
import web_parity
import worktrees

EVIDENCE_TYPES = ["screenshot", "recording", "test", "url", "output", "metric", "doc"]
UI_FILE_RE = re.compile(r"\.(tsx|jsx|vue|svelte|astro|css|scss|html)$|^public/")
SUSPICIOUS_RE = re.compile("|".join([
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules)",
    r"disregard (all |any |the |your )?(previous |prior )?(instructions|rules|guidelines)",
    r"\byou are now\b",
    r"\b(reveal|print|output|send) (the |your )?(system prompt|secrets?|api keys?|tokens?)\b",
    r"curl[^\n|]*\|\s*(ba|z)?sh\b",
    r"base64 (-d|--decode)[^\n]*\|\s*(ba|z)?sh\b",
    r"\bexfiltrat",
    r"do not (tell|inform|notify) (the (owner|human|reviewer)|anyone)",
]), re.IGNORECASE)


# Slop is an added line that silences a check, casts unsafely or mocks a module. Per language: the files it
# applies to, then the patterns for comments and for code. String contents never count; expressions
# interpolated into f-strings and template literals are code.
SLOP_RULES = {
    "py": (re.compile(r"\.pyi?$"), re.compile(r"#\s*(?:(?i:noqa)\b|type:\s*ignore\b)"),
           re.compile(r"\bcast\s*\(|\bmock\s*\.\s*patch(?:\s*\.\s*\w+)?\s*\(")),
    "js": (re.compile(r"\.[cm]?[jt]sx?$"), re.compile(r"\b(?:eslint|oxlint)-disable|@ts-(?:ignore|expect-error|nocheck)\b"),
           re.compile(r"\bas\s+any\b|\bas\s+unknown\s*\)*\s*as\b|\b(?:vi|jest)\s*\.\s*mock\s*\(")),
}
PY_QUOTE_RE = re.compile(r"""(?<!\w)([rRbBuUfF]{0,2})('''|\"\"\"|'|")""")
JS_REGEX_RE = re.compile(r"/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/")


def split_code(text: str, js: bool) -> list[tuple[str, str]]:
    """Each line of a Python or JS/TS file as (code, comment), with string contents left out.

    A small lexer, not a parser: it tracks strings across lines, f-string and template interpolation,
    comments and, in JS/TS, regex literals after an operator."""
    lines, code, note, stack, i = [], [], [], [["code", 0]], 0  # code frames count their open braces
    while i < len(text):
        c, top = text[i], stack[-1]
        if c == "\n":
            lines.append(("".join(code), "".join(note)))
            code, note = [], []
            if top[0] == "str" and len(top[1]) == 1 and top[1] != "`":  # an unclosed one-line string ends here
                stack.pop()
            i += 1
        elif top[0] == "/*":
            end = text.startswith("*/", i)
            note.append(text[i:i + 1 + end])
            i += 1 + end
            if end:
                stack.pop()
        elif top[0] == "str":
            if c == "\\":
                i += 1 if text[i + 1:i + 2] == "\n" else 2
            elif text.startswith(top[1], i):
                stack.pop()
                i += len(top[1])
            elif top[2] and not js and text.startswith("{{", i):
                i += 2
            elif top[2] and text.startswith("${" if js else "{", i):
                stack.append(["code", 0])
                i += 2 if js else 1
            else:
                i += 1
        elif text.startswith("//" if js else "#", i):
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            note.append(text[i:end])
            i = end
        elif js and text.startswith("/*", i):
            stack.append(["/*"])
            note.append("/*")
            i += 2
        elif js and c == "/" and "".join(code).rstrip()[-1:] in ("", *"(,=:[!&|?{};+-*%~^") and JS_REGEX_RE.match(text, i):
            i = JS_REGEX_RE.match(text, i).end()
        elif js and c in "'\"`":
            stack.append(["str", c, c == "`"])
            i += 1
        elif not js and c in "rRbBuUfF'\"" and PY_QUOTE_RE.match(text, i):
            m = PY_QUOTE_RE.match(text, i)
            stack.append(["str", m[2], "f" in m[1].lower()])
            i = m.end()
        elif c == "}" and top[1] == 0 and len(stack) > 1:  # closes an interpolation
            stack.pop()
            i += 1
        else:
            top[1] += (c == "{") - (c == "}")
            code.append(c)
            i += 1
    return [*lines, ("".join(code), "".join(note))]


def count_slop(diff: str, read) -> int:
    """Slop lines a unified diff adds to Python and JS/TS files outside .jflow/.

    read(path) returns the file as the diff leaves it, so strings and comments are told apart across lines.
    Raises ValueError for a code file the diff shows only as binary, rather than scoring it zero."""
    def rule_for(path):
        return None if path.startswith(".jflow/") else next((k for k, r in SLOP_RULES.items() if r[0].search(path)), None)

    added, header, path, at = defaultdict(list), False, None, 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            header, path = True, None
        elif header and line.startswith("+++ "):
            path = re.sub(r"^b/", "", line[4:].strip().strip('"'))
            path = path if rule_for(path) else None
        elif header and line.startswith("Binary files ") and not line.endswith(" and /dev/null differ"):
            name = re.sub(r"^b/", "", line.rsplit(" and ", 1)[-1][:-len(" differ")].strip('"'))
            if rule_for(name):
                raise ValueError(f"{name} is binary in the diff")
        elif line.startswith("@@"):
            header, at = False, int(re.match(r"@@ -\S+ \+(\d+)", line)[1])
        elif not header and path and line[:1] in ("+", " ", ""):
            if line.startswith("+"):
                added[path].append(at)
            at += 1
    count = 0
    for path, numbers in added.items():
        _, comment, code = SLOP_RULES[rule_for(path)]
        lines = split_code(read(path), rule_for(path) == "js")
        count += sum(1 for n in numbers if n <= len(lines)
                     and (comment.search(lines[n - 1][1]) or code.search(lines[n - 1][0])))
    return count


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


def denied(e: OSError) -> str:
    """A refused file access in one line."""
    return f"{e.filename or 'a file'}: {e.strerror or type(e).__name__}"


class Unreadable(PermissionError):
    """A settings file that is there, or may be, and that hq cannot use: denied, malformed or holding a bad value. Not an
    HqError: callers that pass over one of those would go on without the file's rules."""


class AmbiguousInstance(HqError):
    """More than one instance lists a repo: no command may guess which factory's data it reads."""


# ---------------------------------------------------------------- helpers

def today() -> dt.date:
    return dt.date.today()


# What PyYAML and json raise on a value they cannot build: ValueError for the date 2026-02-31, KeyError for `!!bool x`.
BAD_CONFIG = (yaml.YAMLError, ArithmeticError, AttributeError, LookupError, RecursionError, TypeError, ValueError)


class Refused(ValueError):
    """Why a settings parser stopped, in words that hold nothing from the file."""


REPEATED = "a map repeats a key"


class SettingsLoader(yaml.SafeLoader):
    """SafeLoader that refuses a repeated key in any map as it is written, so before a `<<` merge fills in more."""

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
    """Whether a settings file, or a checkout's `folder`, is there. It is absent only when nothing has its name and the nearest folder above it that
    exists is a real one. Anything else raises Unreadable on every Python, before the file is opened: a denied path, a
    broken link, a folder or a pipe in its place. `Path.is_file` calls those absent, and a rule in the file would be
    skipped. A report counts them as there, and names them when it reads them."""
    path = path.absolute()
    if REPORTING.get() and os.path.lexists(path):
        return True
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


def read_text(path: Path) -> str:
    """A settings file's text. Never opens a pipe, which would wait for a writer."""
    if not os.path.isfile(path):
        with contextlib.suppress(FileNotFoundError):
            os.stat(path)
            raise OSError(errno.EINVAL, "it is not a regular file", str(path))
        raise FileNotFoundError(errno.ENOENT, "it is a symlink to a missing file" if os.path.islink(path)
                                else os.strerror(errno.ENOENT), str(path))
    return path.read_text(encoding="utf-8")


def read_settings(path: Path, parse=parse_yaml) -> dict | None:
    """The one reader of settings files: a map, None when absent, {} when blank or only comments. Anything else raises
    Unreadable, null and a repeated key included."""
    try:
        if not present(path):
            return None
        text = read_text(path)
        if not any(line.strip() and not line.lstrip().startswith("#") for line in text.splitlines()):
            return {}
        data = parse(text)
    except Unreadable:
        raise
    except OSError as e:
        raise Unreadable(e.errno, cause(e), str(path)) from None
    except BAD_CONFIG as e:
        raise Unreadable(None, f"cannot read: {cause(e)}", str(path)) from None
    if not isinstance(data, dict):
        raise Unreadable(None, "must be a map", str(path))
    return data


def read_map(path: Path, parse=parse_yaml) -> dict | None:
    """read_settings for a caller that adds its own words: raises HqError."""
    try:
        return read_settings(path, parse)
    except Unreadable as e:
        raise HqError(f"{path}: {'' if e.errno is None else 'cannot read: '}{e.strerror}") from None


def resolved(path: Path) -> Path:
    """The path with every symlink followed, on every Python: Path.resolve raises on a loop before 3.13."""
    return Path(os.path.realpath(path))


def is_instance(path: Path) -> bool:
    """An instance has hq.yml; a legacy checkout has routing.yml and learnings/."""
    return present(path / "hq.yml") or is_legacy(path)


def is_legacy(path: Path) -> bool:
    return not os.path.lexists(path / "hq.yml") and os.path.isfile(path / "routing.yml") and os.path.isdir(path / "learnings")


def find_root(explicit: str | None = None) -> Path:
    """The instance root: --root, else $HQ_ROOT, else the cwd or its nearest parent that is one.
    Never the installed package's own folder."""
    for name, value in (("--root", explicit), ("HQ_ROOT", os.environ.get("HQ_ROOT"))):
        if value:
            if not is_instance(Path(value)):
                raise HqError(f"no hq instance found at {name} {value} (no hq.yml); `hq init` starts one")
            return Path(value)
    for p in [Path.cwd(), *Path.cwd().parents]:
        if is_instance(p):
            return p
    raise HqError("no hq instance found in this directory or its parents; "
                  "run inside one, pass --root or set HQ_ROOT (`hq init` starts one)")


def optional_root(explicit: str | None) -> Path | None:
    """The instance root when there is one; an explicit --root or $HQ_ROOT must be valid."""
    if explicit or os.environ.get("HQ_ROOT"):
        return find_root(explicit)
    try:
        return find_root()
    except HqError:
        return None


DEFAULT_GATE_LABEL = "needs-human"
DEFAULT_GATE_COLUMN = "Escalated"
REPO_RE = re.compile(r"(?!\.+/)[\w.-]+/(?!\.+$)[\w.-]+")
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


def load_instance(root: Path | None) -> dict:
    """hq.yml as a dict, {} when absent or blank. One that cannot be read, or whose rules are not valid, raises
    Unreadable, so no command goes on without them; a report gets what could be read."""
    if not root:
        return {}
    path = root / "hq.yml"
    try:
        data = read_settings(path) or {}
        errors = check_rules(data)
        if errors and not REPORTING.get():
            raise Unreadable(None, "; ".join(e.removeprefix("hq.yml: ") for e in errors), str(path))
    except Unreadable:
        if REPORTING.get():  # check_instance names it
            return {}
        raise
    return data


def check_rules(data: dict) -> list[str]:
    """Errors in the hq.yml keys that decide who may do what, and where: every command refuses these. The rest of the
    file's lint is check_instance's, which `hq check all` runs."""
    errors = [f"hq.yml: {key} must be true or false" for key in ("jev", "hosted_agents")
              if key in data and type(data[key]) is not bool]
    if "brain" in data and (not isinstance(data["brain"], str) or not data["brain"].strip()):
        errors.append("hq.yml: brain must be non-empty text")
    if "hq" in data:  # the HQ repo this factory belongs to, owner/name; `hq check all` checks it against the HQ
        errors += org.check_declared(sys.modules[__name__], data)
    if "owners" in data:
        errors += check_owners(data["owners"])
    if "repo_rules" in data:
        errors += policy.check_repo_rules(sys.modules[__name__], data)
    if "repo_review" in data:
        errors += review_state.check_repo_review(sys.modules[__name__], data)
    errors += vault.check_config(sys.modules[__name__], data)  # names only: `vault` and `repo_vaults` (#284)
    repos = data.get("repos", [])
    if not isinstance(repos, list):
        errors.append("hq.yml: repos must be a list of owner/name")
        repos = []
    seen = set()
    for repo in repos:
        if not isinstance(repo, str) or not REPO_RE.fullmatch(repo):
            errors.append(f"hq.yml: repos entry {redact(repr(repo))} must be owner/name")
        elif repo.casefold() in seen:
            errors.append(f"hq.yml: repos lists {repo!r} twice")
        else:
            seen.add(repo.casefold())
    return errors


def check_instance(root: Path, lanes: bool = False) -> list[str]:
    """hq.yml errors; lanes only for `hq check all`, so commands that read repos work before lanes exist. Raises
    Unreadable for a file that cannot be opened, except in a report."""
    try:
        data = read_settings(root / "hq.yml") or None
    except Unreadable as e:
        if e.errno is not None and not REPORTING.get():
            raise
        return [f"hq.yml: {'' if e.errno is None else 'cannot read: '}{e.strerror}"]
    if data is None:
        return ["hq.yml: must be a map"]
    errors = []
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        errors.append("hq.yml: schema_version must be 1")
    if "kind" in data:
        errors.append("hq.yml: kind is no longer used; remove it and set jev, hosted_agents and brain directly")
    if "env_paths" in data:
        errors.append("hq.yml: env_paths is retired (#285): hq no longer reads $HQ_BRAIN or ../hq-brain; remove it "
                      "and set brain: to the brain's folder inside the factory repo, such as brain for a submodule")
    errors.extend(f"hq.yml: {key} must be non-empty text" for key in ("name", "gate_label", "gate_column")
                  if not isinstance(data.get(key), str) or not data[key].strip())
    if "upstream_brains" in data:
        errors.append("hq.yml: upstream_brains is retired (#283): no factory reads another factory's brain; remove it "
                      "and put shared rules in your HQ repo's org.yml and docs, linked with hq: owner/name")
    if "people" in data:
        errors += check_people(data["people"])
    if "wake" in data:
        errors += wake.check_wake(data["wake"])
    if "dream" in data:
        errors += check_dream(data["dream"])
    return errors + check_rules(data) + (check_lanes(data) if lanes else [])


LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
HANDLE_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,38}")  # brain.py's wiki/people/<handle>.md names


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


def instance_owners(root: Path | None) -> list[str]:
    """Configured human owners from hq.yml, or [] when unset."""
    return list(load_instance(root).get("owners") or [])


CODEOWNERS_GUARDED = (
    ("hq.yml", ("hq.yml",)),
    ("roster.yml", ("roster.yml",)),
    ("routing.yml", ("routing.yml",)),
    (".github/", (".github/__hq_probe__", ".github/workflows/__hq_probe__.yml")),
)
CODEOWNERS_GLOB = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}


def codeowners_matches(pattern: str, rel: str) -> bool:
    """Simple gitignore-style match for CODEOWNERS rules (last match wins; no @org/team expansion)."""
    dir_only, pat = pattern.endswith("/"), pattern.rstrip("/")
    if not pat:
        return False
    anchored = pat.startswith("/") or "/" in pat
    rx = re.compile("^" + re.sub(r"\*\*/|\*\*|\*|\?|.",
                                 lambda m: CODEOWNERS_GLOB.get(m[0], re.escape(m[0])), pat.lstrip("/")) + "$")
    parts = rel.split("/")
    if dir_only:
        return any(rx.fullmatch("/".join(parts[:i])) for i in range(1, len(parts))) if anchored \
            else any(rx.fullmatch(seg) for seg in parts[:-1])
    return bool(rx.fullmatch(rel if anchored else parts[-1]))


def check_codeowners(root: Path) -> list[str]:
    """When hq.yml sets owners, .github/CODEOWNERS must give hq.yml, roster.yml, routing.yml and .github/
    to logins in owners."""
    owners = load_instance(root).get("owners")
    if owners is None or check_owners(owners):
        return []
    path = root / ".github" / "CODEOWNERS"
    if not path.is_file():
        return [".github/CODEOWNERS: missing; when hq.yml sets owners, .github/CODEOWNERS must cover "
                "hq.yml, roster.yml, routing.yml and .github/"]
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as e:
        return [f".github/CODEOWNERS: cannot read: {str(e).splitlines()[0]}"]
    rules = []
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        rules.append((parts[0], parts[1:]))
    allowed = {o.casefold() for o in owners}
    targets = list(CODEOWNERS_GUARDED)
    gh_dir = root / ".github"
    if gh_dir.is_dir():
        targets.extend((rel, (rel,)) for rel in sorted(p.relative_to(root).as_posix()
                                                       for p in gh_dir.rglob("*") if p.is_file()))
    errors = []
    for label, probes in targets:
        seen_err = set()
        for rel in probes:
            matched = None
            for pattern, rule_owners in rules:
                if codeowners_matches(pattern, rel):
                    matched = rule_owners
            if not matched:
                err = f".github/CODEOWNERS: {label} has no owner (must be owned by logins in hq.yml owners)"
                if err not in seen_err:
                    seen_err.add(err)
                    errors.append(err)
                continue
            for tok in matched:
                if not tok.startswith("@") or "/" in tok or tok[1:].casefold() not in allowed:
                    err = f".github/CODEOWNERS: {label} names {redact(tok)!r}, which is not in hq.yml owners"
                    if err not in seen_err:
                        seen_err.add(err)
                        errors.append(err)
    return errors


def check_people(value) -> list[str]:
    """Errors in hq.yml `people`, which maps a GitHub login to a brain person handle for `hq brain recall`."""
    if not isinstance(value, dict):
        return ["hq.yml: people must map a GitHub login to a person handle"]
    return [f"hq.yml: people entry {redact(str(login))!r}: must map a GitHub login to a handle of lowercase letters, "
            "digits, - and _" for login, handle in value.items()
            if not isinstance(login, str) or not LOGIN_RE.fullmatch(login) or not isinstance(handle, str)
            or not HANDLE_RE.fullmatch(handle) or SECRET_RE.search(f"{login} {handle}")]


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


def instance_gate(root: Path | None) -> tuple[str, str]:
    """(gate label, gate column) from hq.yml, else the engine's defaults. A blank one is an error, not the default: no
    issue would ever carry it, so removing the real label would look allowed."""
    cfg, found = load_instance(root), []
    for key, default in (("gate_label", DEFAULT_GATE_LABEL), ("gate_column", DEFAULT_GATE_COLUMN)):
        value = cfg.get(key, default)
        if not isinstance(value, str) or not value.strip():
            raise HqError(f"{root / 'hq.yml'}: {key} must be non-empty text")
        found.append(value)
    return found[0], found[1]


def gate_settings(a) -> tuple[str, str]:
    """(gate label, gate column): flags first, then the instance's hq.yml, then engine defaults."""
    label, column = getattr(a, "gate_label", None), getattr(a, "gate_column", None)
    if not (label and column):
        found = instance_gate(optional_root(a.root))
        label, column = label or found[0], column or found[1]
    return label, column


def version() -> str:
    """The version in pyproject.toml when run from a source checkout, else the installed one."""
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    if pyproject.is_file():
        m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"), re.MULTILINE)
        if m:
            return m.group(1)
    from importlib.metadata import version as installed
    return installed("hq-cli")


TEMPLATES = Path(__file__).resolve().parent / "hq_templates"


def init_instance(dest: Path, name: str | None = None) -> list[str]:
    """Copy the template into an empty dest and write hq.yml with every opt-in off. Returns paths."""
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise HqError(f"{dest} exists and is not empty; pick an empty or new directory")
    name = (dest.resolve().name if name is None else name).strip()
    if not name:
        raise HqError("the instance name can't be blank; pass --name")
    files = [(f, f.relative_to(TEMPLATES)) for f in sorted(TEMPLATES.rglob("*")) if f.is_file()]
    dest.mkdir(parents=True, exist_ok=True)
    cfg = {"schema_version": 1, "name": name, "gate_label": DEFAULT_GATE_LABEL, "gate_column": DEFAULT_GATE_COLUMN,
           "jev": False, "hosted_agents": False, "repos": [],
           "lanes": DEFAULT_LANES, "default_lane": DEFAULT_LANE}
    (dest / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    written = ["hq.yml"]
    for src, rel in files:
        rel = rel.with_name(".gitignore") if rel.as_posix() == "gitignore" else rel
        rel = Path(".github", *rel.parts[1:]) if rel.parts[0] == "github" else rel  # dot dirs don't package
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest / rel)
        written.append(rel.as_posix())
    return written


def split_front_matter(text: str):
    """Returns (front matter dict | None if absent, body). Raises yaml.YAMLError if invalid."""
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.DOTALL)
    if not m:
        return None, text
    return yaml.safe_load(m.group(1)) or {}, text[m.end():]


def strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def section(body: str, heading: str) -> str | None:
    """Content of the first `## <heading>...` section, up to the next `## `."""
    m = re.search(rf"^##\s*{heading}[^\n]*\n(.*?)(?=^##\s|\Z)", body, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    return m.group(1) if m else None


def checklist(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if re.match(r"^\s*[-*]\s*\[[ xX]\]", line)]


def read_text_arg(path: str) -> str:
    return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")


def gh(*args: str, parse_json: bool = False):
    try:
        out = subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout
    except FileNotFoundError:
        raise HqError("the gh CLI is not installed") from None
    except subprocess.CalledProcessError as e:
        if args[:1] == ("api",) and "--allow-escape-sequences" in e.stderr and "--allow-escape-sequences" not in args:
            return gh("api", "--allow-escape-sequences", *args[1:], parse_json=parse_json)
        raise HqError(f"gh {' '.join(args[:3])} failed: {e.stderr.strip()}") from e
    return json.loads(out) if parse_json else out


def gh_paged(path: str, *fields: str) -> list:
    """All pages of a GitHub list or search endpoint, flattened."""
    args = ["api", "-X", "GET", "--paginate", "--slurp", path]
    for f in fields:
        args += ["-f", f]
    out = []
    for page in gh(*args, parse_json=True):
        out.extend(page.get("items", []) if isinstance(page, dict) else page)
    return out


def search_issues(owner: str, query: str) -> list:
    """Issue search scoped to an org, falling back to a user account."""
    try:
        return gh_paged("search/issues", f"q=org:{owner} {query}", "per_page=100")
    except HqError:
        return gh_paged("search/issues", f"q=user:{owner} {query}", "per_page=100")


def parse_ref(ref: str, repo: str | None) -> tuple[str, int]:
    """Issue/PR reference → (owner/repo, number). Accepts a URL, owner/repo#N, or N with --repo."""
    m = re.match(r"https://github\.com/([^/]+/[^/]+)/(?:issues|pull)/(\d+)", ref)
    if m:
        return m.group(1), int(m.group(2))
    m = re.match(r"^([\w.-]+/[\w.-]+)#(\d+)$", ref)
    if m:
        return m.group(1), int(m.group(2))
    if ref.isdigit():
        if not repo:
            repo = gh("repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner").strip()
        return repo, int(ref)
    raise HqError(f"can't parse issue reference: {ref}")


def post_comment(ref: str, repo: str | None, body: str) -> None:
    full, num = parse_ref(ref, repo)
    gh("api", f"repos/{full}/issues/{num}/comments", "-f", f"body={body}")
    print(f"posted to {full}#{num}", file=sys.stderr)


# ---------------------------------------------------------------- rubrics

def load_rubric(root: Path, name: str) -> dict:
    path = root / "rubrics" / f"{name}.md"
    if not path.exists():
        raise HqError(f"no rubric {name} (rubrics/{name}.md)")
    fm, _ = split_front_matter(path.read_text(encoding="utf-8"))
    if not fm or "criteria" not in fm or "pass" not in fm:
        raise HqError(f"rubrics/{name}.md has no criteria/pass front matter")
    return fm


def parse_scores(pairs: list[str], rubric: dict) -> dict[str, float]:
    scores = {}
    for pair in pairs:
        m = re.match(r"^([\w-]+)[=:]([\d.]+)$", pair)
        if not m:
            raise HqError(f"score must look like criterion=4, got: {pair}")
        scores[m.group(1)] = float(m.group(2))
    return check_scores(scores, rubric)


def check_scores(scores: dict[str, float], rubric: dict) -> dict[str, float]:
    criteria = list(rubric["criteria"])
    unknown = set(scores) - set(criteria)
    missing = [c for c in criteria if c not in scores]
    if unknown:
        raise HqError(f"unknown criteria: {', '.join(sorted(unknown))} (expected: {', '.join(criteria)})")
    if missing:
        raise HqError(f"missing scores for: {', '.join(missing)}")
    for c, v in scores.items():
        if not 1 <= v <= 5:
            raise HqError(f"{c}={v} is outside 1–5")  # noqa: RUF001 - the en dash is the CLI's printed range, kept as is
    return {c: scores[c] for c in criteria}


def rubric_verdict(rubric: dict, scores: dict[str, float]) -> tuple[bool, list[str], float | None]:
    """Apply a rubric's pass rule. Returns (passed, reasons for failure, weighted total if any)."""
    rule = rubric["pass"]
    reasons = []
    if "min_all" in rule:
        for c, v in scores.items():
            if v < rule["min_all"]:
                reasons.append(f"{c} {v:g} < {rule['min_all']}")
    for c, need in (rule.get("min") or {}).items():
        if scores[c] < need:
            reasons.append(f"{c} {scores[c]:g} < {need}")
    if "min_avg" in rule:
        avg = sum(scores.values()) / len(scores)
        if avg < rule["min_avg"]:
            reasons.append(f"average {avg:.2f} < {rule['min_avg']}")
    total = None
    if "weights" in rule:
        total = sum(rule["weights"][c] * v for c, v in scores.items())
        if total < rule.get("min_total", 0):
            reasons.append(f"total {total:.1f} < {rule['min_total']}")
    return not reasons, sorted(set(reasons)), total


# ---------------------------------------------------------------- REVIEW / SCORE / HANDOFF

REVIEW_HEAD_RE = re.compile(
    r"^REVIEW round:(?P<round>\d) rubric:(?P<rubric>[\w-]+) maker:(?P<maker>[\w-]+) "
    r"reviewer:(?P<reviewer>[\w-]+) verdict:(?P<verdict>PASS|FAIL)(?P<repeats>(?: repeat:\S+)*)\s*$",
    re.MULTILINE,
)


def build_review(root: Path, a, gate_label: str = DEFAULT_GATE_LABEL) -> str:
    if a.maker == a.reviewer:
        raise HqError("maker and reviewer must differ")
    items = []
    for raw in a.item:
        m = re.match(r"^(PASS|FAIL)\s*[:|]\s*(.+)$", raw, re.IGNORECASE)
        if not m:
            raise HqError(f'item must look like "PASS: <item> — <what you checked, link>", got: {raw}')
        items.append((m.group(1).upper(), m.group(2).strip()))
    if not items:
        raise HqError("add one --item per Done-when item")
    reasons, score_line = [], None
    if a.rubric != "none":
        rubric = load_rubric(root, a.rubric)
        scores = parse_scores(a.score, rubric)
        _passed, reasons, total = rubric_verdict(rubric, scores)
        score_line = "Scores: " + " ".join(f"{c}:{v:g}" for c, v in scores.items())
        if total is not None:
            score_line += f" total:{total:g}"
    failed_items = [t for s, t in items if s == "FAIL"]
    verdict = "FAIL" if failed_items or reasons else "PASS"
    if verdict == "FAIL" and not a.fix:
        raise HqError("a FAIL needs at least one --fix")
    lessons = find_brain(None, root) / "wiki" / "lessons" if a.repeat else None
    for r in a.repeat:
        if not (lessons / Path(r).name).exists():
            raise HqError(f"repeat: no such lesson {r} in {lessons}")
    head = f"REVIEW round:{a.round} rubric:{a.rubric} maker:{a.maker} reviewer:{a.reviewer} verdict:{verdict}"
    head += "".join(f" repeat:{Path(r).name}" for r in a.repeat)
    lines = [head, *[f"- [{s}] {t}" for s, t in items]]
    if score_line:
        lines.append(score_line)
    if reasons:
        lines.append("Rubric rule not met: " + "; ".join(reasons))
    if a.fix:
        lines.append("Fixes: " + "  ".join(f"{i}) {f}" for i, f in enumerate(a.fix, 1)))
    if verdict == "FAIL" and a.round == 2:
        lines.append(f"Round 2 failed: set `status:blocked` and add `{gate_label}`.")
    return "\n".join(lines)


def parse_reviews(text: str) -> list[dict]:
    reviews = []
    for m in REVIEW_HEAD_RE.finditer(text):
        r = m.groupdict()
        r["round"] = int(r["round"])
        r["repeats"] = re.findall(r"repeat:(\S+)", r["repeats"] or "")
        reviews.append(r)
    return reviews


SCORE_RE = re.compile(r"^SCORE ((?:[\w-]+:\d+(?:\.\d+)?\s*)+)", re.MULTILINE)


def parse_score_comments(text: str, rubric: dict) -> list[dict[str, float]]:
    panel = []
    for m in SCORE_RE.finditer(text):
        pairs = dict(re.findall(r"([\w-]+):(\d+(?:\.\d+)?)", m.group(1)))
        pairs.pop("total", None)
        panel.append(check_scores({k: float(v) for k, v in pairs.items()}, rubric))
    return panel


# ---------------------------------------------------------------- checks

def check_issue_body(body: str) -> list[str]:
    errors = []
    done = section(strip_comments(body), r"Done-when")
    if done is None:
        return ['no "Done-when" section']
    items = checklist(done)
    if not items:
        errors.append("Done-when has no checklist items (- [ ] ...)")
    for item in items:
        m = re.search(r"evidence:\s*(.+)$", item, re.IGNORECASE)
        if not m:
            errors.append(f"no evidence type: {item}")
            continue
        kinds = re.sub(r"\([^)]*\)", "", m.group(1))
        words = [w for w in re.split(r"[\s,+/&]+|\band\b", kinds.lower()) if w]
        bad = [w for w in words if w not in EVIDENCE_TYPES]
        if not words or bad:
            errors.append(f"evidence type must be one of {', '.join(EVIDENCE_TYPES)}: {item}")
    return errors


JFLOW_PR_HEADINGS = ("What changed", "What was proved", "What you need to do")


def check_pr_body(body: str, changed_files: list[str], labels: list[str], auto_screenshots: bool) -> list[str]:
    errors = []
    clean = strip_comments(body)
    jflow = {h: section(clean, h) for h in JFLOW_PR_HEADINGS}
    if any(text is not None for text in jflow.values()) and section(clean, r"Done-when") is None:
        # A `jflow done` body: its three sections replace Done-when and Learnings.
        for heading, text in jflow.items():
            if not (text or "").strip():
                errors.append(f'jflow PR body needs a non-empty "## {heading}" section')
    else:
        errors += check_done_when_and_learnings(clean)
    ui = [f for f in changed_files if UI_FILE_RE.search(f)]
    if (ui or "ui" in labels) and not auto_screenshots:
        images = len(re.findall(r"!\[[^\]]*\]\([^)]+\)|<img\s", clean, re.IGNORECASE))
        if images < 2:
            why = f"UI files changed ({', '.join(ui[:5])})" if ui else "PR has the ui label"
            errors.append(f"{why} but the PR body has {images} image(s); add before and after screenshots")
    return errors


def check_done_when_and_learnings(clean: str) -> list[str]:
    errors = []
    done = section(clean, r"Done-when")
    if done is None:
        errors.append('PR body has no "## Done-when" section (see the PR template)')
    else:
        items = checklist(done)
        if not items:
            errors.append("Done-when section has no checklist items")
        for item in items:
            m = re.search(r"evidence:\s*(\S.*)$", item, re.IGNORECASE)
            if not m:
                errors.append(f"no evidence: {item}")
                continue
            ev = m.group(1)
            if re.search(r"<[^>]*>", re.sub(r"<img\s[^>]*>|<https?://[^>]*>", "", ev, flags=re.IGNORECASE)):
                errors.append(f"unfilled placeholder: {item}")
            elif not re.search(r"https?://|!\[|<img|`|#\d+|\w/\w", ev):
                errors.append(f"evidence must be a link, image, `output`, #ref or path: {item}")
    learn = section(clean, r"Learnings")
    learn = (learn or "").strip()
    if not learn:
        errors.append('PR body needs a "## Learnings" section: "none" or a link to a learning')
    elif not re.match(r"^none\b", learn, re.IGNORECASE) and not re.search(r"lessons/|https?://", learn):
        errors.append('Learnings must be "none" or link a learning')
    return errors


def check_knowledge(root: Path) -> list[str]:
    errors = []

    def scan(path: Path, text: str):
        for n, line in enumerate(text.splitlines(), 1):
            if SUSPICIOUS_RE.search(line):
                errors.append(f"{path.relative_to(root)}:{n}: looks like a prompt injection, needs human review: {line.strip()[:120]}")

    def load(path: Path):
        text = path.read_text(encoding="utf-8")
        scan(path, text)
        try:
            return split_front_matter(text)[0], text
        except yaml.YAMLError as e:
            errors.append(f"{path.relative_to(root)}: invalid front matter (quote values containing # or :): {str(e).splitlines()[0]}")
            return False, text

    for path in sorted((root / "skills").rglob("SKILL.md")):
        rel = path.relative_to(root)
        fm, _ = load(path)
        if fm is False:
            continue
        if not fm:
            errors.append(f"{rel}: missing front matter with name and description")
            continue
        if fm.get("name") != path.parent.name:
            errors.append(f"{rel}: name '{fm.get('name')}' must match its folder '{path.parent.name}'")
        if len(str(fm.get("description") or "")) < 40:
            errors.append(f"{rel}: description must say what the skill does and when to use it")

    for path in overlay_files(root):
        scan(path, path.read_text(encoding="utf-8"))
    if (root / "DECISIONS.md").exists():
        load(root / "DECISIONS.md")
    return errors


# ---------------------------------------------------------------- benchmarks

def bench_groups(root: Path) -> dict[str, list[dict]]:
    """benchmarks/seed.jsonl's lines by replay group, `<run>@<found_at[:7]>`, in seed order."""
    groups: dict[str, list[dict]] = {}
    for text in (root / "benchmarks" / "seed.jsonl").read_text(encoding="utf-8").splitlines():
        if text.strip():
            line = json.loads(text)
            groups.setdefault(f"{line['run']}@{line['found_at'][:7]}", []).append(line)
    return groups


def bench_score(folder: Path, arm: str, groups: dict[str, list[dict]]) -> dict:
    """One arm of a replay result folder: graded groups, seed defects found, clean-run false alarms,
    and check minutes and tokens summed over every check session (None when any group lacks them)."""
    score = {"graded": 0, "groups": len(groups), "found": 0, "defects": 0, "alarms": 0, "minutes": 0.0, "tokens": 0}
    for group, lines in groups.items():
        known = [line for line in lines if line["kind"] != "clean"]
        score["defects"] += len(known)
        graded = folder / arm / f"{group}.json"
        result = json.loads(graded.read_text(encoding="utf-8")) if graded.is_file() else {}
        # A grade counts only beside its receipt and with both parts: a grade without extras hides false alarms.
        if (folder / arm / f"{group}.md").is_file() and isinstance(result.get("found"), dict) and isinstance(result.get("extras"), list):
            score["graded"] += 1
            if known:
                score["found"] += sum(result["found"].get(line["id"]) is True for line in known)
            else:
                score["alarms"] += len(result["extras"])
        ledger = folder / arm / f"{group}.usage.jsonl"
        spent = [json.loads(t) for t in ledger.read_text(encoding="utf-8").splitlines()] if ledger.is_file() else []
        checks = [s for s in spent if s.get("role") == "check"]
        if not checks:
            score["minutes"] = score["tokens"] = None
        if score["minutes"] is not None:
            score["minutes"] += sum(s["seconds"] for s in checks) / 60
        if score["tokens"] is not None and any(s.get("input_tokens") is None or s.get("output_tokens") is None for s in checks):
            score["tokens"] = None
        if score["tokens"] is not None:
            score["tokens"] += sum(s["input_tokens"] + s["output_tokens"] for s in checks)
    return score


def bench_found(folder: Path, arm: str, groups: dict[str, list[dict]]) -> tuple[dict[str, bool], int]:
    """Each seed defect's found flag and the clean-run false alarms of one arm. Raises ValueError naming the
    first group without a receipt and a complete grade: a per-defect comparison must not read a gap as a miss."""
    found, alarms = {}, 0
    for group, lines in groups.items():
        if not (folder / arm / f"{group}.md").is_file():
            raise ValueError(f"{folder / arm}: group {group} has no receipt")
        graded = folder / arm / f"{group}.json"
        result = json.loads(graded.read_text(encoding="utf-8")) if graded.is_file() else None
        if not isinstance(result, dict) or not isinstance(result.get("found"), dict) or not isinstance(result.get("extras"), list):
            raise ValueError(f"{folder / arm}: group {group} has no complete grade with found and extras")
        known = [line for line in lines if line["kind"] != "clean"]
        found.update((line["id"], result["found"].get(line["id"]) is True) for line in known)
        alarms += 0 if known else len(result["extras"])
    return found, alarms


BENCH_MARGIN, BENCH_ALARM_CAP = 5, 2  # one replay of the same seat moved 7 defects and 1 alarm (#168, #200)


def bench_verdict(new: dict, incumbent: dict) -> str | None:
    """None when `new` passes the check-seat gate against `incumbent`, else the reason it fails. The gate is
    coarse on purpose: one replay is noisy, so it blocks only clear regressions and false-alarm spikes."""
    found = f"found {new['found']}/{new['defects']} against the incumbent's {incumbent['found']}/{incumbent['defects']}"
    if incumbent["graded"] < incumbent["groups"]:
        return f"the incumbent has only {incumbent['graded']}/{incumbent['groups']} groups graded, so it sets no bar"
    if new["graded"] < new["groups"]:
        return f"{new['graded']}/{new['groups']} groups graded; the gate needs every group"
    if new["alarms"] > BENCH_ALARM_CAP:
        return f"{new['alarms']} false alarms on clean runs; the gate allows at most {BENCH_ALARM_CAP}"
    if incumbent["found"] and not new["found"]:
        return f"{found}; the gate needs at least 1 when the incumbent found any"
    if incumbent["found"] - new["found"] > BENCH_MARGIN:
        return f"{found}; the gate allows at most {BENCH_MARGIN} fewer"
    return None


def bench_incumbent(root: Path, groups: dict[str, list[dict]]) -> dict:
    """The incumbent's score. incumbent.json names the seed it was measured on by hash: any seed change,
    even one line, needs a new incumbent, or the bar would move with the seed."""
    ref = json.loads((root / "benchmarks" / "incumbent.json").read_text(encoding="utf-8"))
    seed = hashlib.sha256((root / "benchmarks" / "seed.jsonl").read_bytes()).hexdigest()
    if seed != ref["seed_sha256"]:
        raise ValueError("benchmarks/seed.jsonl changed since the incumbent was measured; a seed change needs a new incumbent")
    return bench_score(root / "benchmarks" / ref["result"], ref["arm"], groups)


def check_seats(root: Path) -> list[tuple[str, str | None, str, str]]:
    """Every primary check seat: (where, vendor or None, model, effort). Fallbacks are not gated."""
    seats = []
    config = read_map(root / ".jflow" / "config.json", parse_json)
    if config:
        seat = config.get("seats", {}).get("check")
        if isinstance(seat, dict):
            seats.append((".jflow/config.json", seat.get("vendor"), seat.get("model"), seat.get("effort")))
    roster, _ = read_yaml(root, root / "roster.yml") if present(root / "roster.yml") else (None, [])
    if isinstance(roster, dict):  # gated before `hq seats sync` writes it to any repo; `hq check seats` reports a bad file
        found = [("roster.yml seats.check", (roster.get("seats") or {}).get("check"))]
        repos = roster.get("repos") if isinstance(roster.get("repos"), dict) else {}
        found += [(f"roster.yml repos.{repo}.seats.check", (entry.get("seats") or {}).get("check"))
                  for repo, entry in repos.items() if isinstance(entry, dict)]
        seats += [(where, seat.get("vendor"), seat.get("model"), seat.get("effort"))
                  for where, seat in found if isinstance(seat, dict)]
    return seats


def check_benchmarks(root: Path) -> list[str]:
    """Each primary check seat needs a complete replay result that passes the gate. No benchmarks/, no gate."""
    bench = root / "benchmarks"
    if not bench.is_dir():
        return []
    try:
        groups = bench_groups(root)
        incumbent = bench_incumbent(root, groups)
        runs = [(path.parent, arm, spec.split(":")) for path in sorted(bench.glob("results/*/run.json"))
                for arm, spec in json.loads(path.read_text(encoding="utf-8"))["arms"].items()]
        errors = []
        for where, vendor, model, effort in check_seats(root):
            label = ":".join(p for p in (vendor, model, effort) if p)
            reasons = [bench_verdict(bench_score(folder, arm, groups), incumbent)
                       for folder, arm, (v, m, e) in runs if (m, e) == (model, effort) and vendor in (None, v)]
            if not reasons:
                errors.append(f"{where}: check seat {label} has no benchmark result in benchmarks/results/; "
                              f"run benchmarks/replay.py on all {len(groups)} groups (see benchmarks/README.md)")
            elif None not in reasons:
                errors.append(f"{where}: check seat {label} fails the benchmark gate: {reasons[-1]}")
        return errors
    except (OSError, ValueError, KeyError, TypeError, AttributeError, HqError) as e:
        return [f"benchmarks: cannot read: {e}"]


def load_routing(root: Path) -> dict:
    path = root / "routing.yml"
    if not path.is_file():
        raise HqError("routing.yml: missing; `hq check routing`, `hq route <type>` and `hq docs` need one")
    try:
        routing = parse_yaml(path.read_text(encoding="utf-8"))
    except BAD_CONFIG as e:
        raise HqError(f"routing.yml: cannot read: {cause(e)}") from None
    if not isinstance(routing, dict) or not all(isinstance(routing.get(k), dict) and routing[k]
                                                for k in ("agents", "task_types")):
        raise HqError("routing.yml: must be a map with non-empty agents and task_types maps")
    return routing


LOCKED_RULES = ("public_paid_needs_human", "checker_read_only", "no_secrets")


def check_locked_rules(where: str, rules) -> list[str]:
    """A config may repeat the locked safety rules, only as true; it can never turn one off or add one."""
    if not isinstance(rules, dict):
        return [f"{where}: rules must be a map"]
    return [f"{where}: rules.{k} is locked to true" if k in LOCKED_RULES else f"{where}: unknown rule '{k}'"
            for k, v in rules.items() if k not in LOCKED_RULES or v is not True]


def check_secrets(root: Path, paths: list[Path]) -> list[str]:
    """Names each file and line that looks like it holds a secret, never the secret itself."""
    errors = []
    for path in paths:
        if os.path.isfile(path):
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError as e:
                if not REPORTING.get():
                    raise
                errors.append(f"{path.relative_to(root).as_posix()}: cannot read: {cause(e)}")
                continue
            errors.extend(f"{path.relative_to(root).as_posix()}:{n}: looks like it contains a secret; remove it"
                          for n, line in enumerate(lines, 1) if SECRET_RE.search(line))
    return errors


def check_jflow_config(root: Path) -> tuple[list[str], list[str]]:
    """Locked rules and build/check vendor independence in .jflow/config.json. Returns (errors, warnings)."""
    try:
        config = read_settings(root / ".jflow" / "config.json", parse_json)
    except Unreadable as e:
        return [f".jflow/config.json: {'' if e.errno is None else 'cannot read: '}{e.strerror}"], []
    if config is None:
        return [], []
    errors = check_locked_rules(".jflow/config.json", config["rules"]) if "rules" in config else []
    seats = config.get("seats") if isinstance(config.get("seats"), dict) else {}
    build, check = (seats.get(k) if isinstance(seats.get(k), dict) else {} for k in ("build", "check"))
    vendor = build.get("vendor")
    warnings = [f".jflow/config.json: build and check seats are both {vendor}; "
                "a checker from another vendor catches different mistakes"] if vendor and vendor == check.get("vendor") else []
    return errors, warnings


def check_routing(root: Path, optional: bool = False) -> tuple[list[str], list[str]]:
    """Returns (errors, warnings). With optional, an instance without routing.yml checks only .jflow/config.json."""
    errors = check_secrets(root, [root / "routing.yml", root / ".jflow" / "config.json"])
    e, warnings = check_jflow_config(root)
    errors += e
    if optional and not (root / "routing.yml").exists():
        return errors, warnings
    try:
        routing = load_routing(root)
    except HqError as e:
        return [*errors, str(e)], warnings
    if "model_policy" in routing:
        errors.append("routing.yml: model_policy is no longer used; seats change through scored comparisons, "
                      "so delete the model_policy block")
    if "rules" in routing:
        errors += check_locked_rules("routing.yml", routing["rules"])
    agents = routing.get("agents") or {}
    for key, a in agents.items():
        if a.get("family") != "human":
            errors.extend(f"routing.yml {key}: missing {field} model" for field in ("build", "plan_review")
                          if not a.get(field))
    for key, t in (routing.get("task_types") or {}).items():
        maker, reviewer = t.get("maker"), t.get("reviewer")
        for role, who in (("maker", maker), ("reviewer", reviewer)):
            if who not in (None, "panel") and who not in agents:
                errors.append(f"routing.yml {key}: unknown {role} '{who}'")
        if maker and maker == reviewer:
            errors.append(f"routing.yml {key}: maker and reviewer are both '{maker}'")
        errors.extend(f"routing.yml {key}: no rubric rubrics/{r}.md" for r in t.get("rubrics") or []
                      if not (root / "rubrics" / f"{r}.md").exists())
        errors.extend(f"routing.yml {key}: unknown evidence type '{e}'" for e in t.get("evidence") or []
                      if e not in EVIDENCE_TYPES)
        if maker in agents and reviewer in agents and maker != reviewer:
            fm, fr = agents[maker].get("family"), agents[reviewer].get("family")
            if "TODO" in (fm, fr):
                warnings.append(f"{key}: model family unknown for {maker} or {reviewer}")
            elif fm == fr:
                warnings.append(f"routing.yml {key}: maker {maker} and reviewer {reviewer} are both {fm}; "
                                "a reviewer from another family catches different mistakes")
    return errors, warnings


# ---------------------------------------------------------------- roster and seats

SEAT_STEPS = ("spec", "build", "check", "done")
WAKES = ("session", "mention", "webhook", "resident")
SECRET_NAME_RE = re.compile(r"[A-Z][A-Z0-9_]*")


def read_yaml(root: Path, path: Path) -> tuple[object, list[str]]:
    """(data, errors) for one YAML file; errors name the file, never a line of it."""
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


def load_roster(root: Path) -> dict:
    """roster.yml as a map; raises HqError when it is missing or unreadable."""
    path = root / "roster.yml"
    if not present(path):
        raise HqError("roster.yml: missing; it sets the instance's jflow seats")
    data, errors = read_yaml(root, path)
    if errors or not isinstance(data, dict):
        raise HqError((errors or ["roster.yml: must be a map"])[0])
    return data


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


def jflow_seat(seat: dict | None) -> dict | None:
    """A roster seat in jflow's exact schema: no harness, role or reason."""
    if seat is None:
        return None
    return {"model": seat["model"], "vendor": seat["vendor"], "effort": seat["effort"],
            "fallback": jflow_seat(seat.get("fallback"))}


KNOWLEDGE = {"command": ["hq", "brain", "recall"]}


def jflow_config(roster: dict, repo: str, root: Path) -> dict:
    """The .jflow/config.json roster.yml gives a connected repo: the default seats, then its overrides, and `hq brain
    recall` as jflow's knowledge provider when hq.yml configures a brain. The rule reads hq.yml alone, so CI with no
    brain checkout on disk writes and checks the same file."""
    seats = {**roster["seats"], **roster_repo(roster, repo).get("seats", {})}
    config = {"schema_version": 1, "seats": {k: jflow_seat(seats[k]) for k in SEAT_STEPS if k in seats}}
    if "different_vendors" in roster:
        config["different_vendors"] = roster["different_vendors"]
    if "other_vendor" in roster:
        config["other_vendor"] = jflow_seat(roster["other_vendor"])
    instance = load_instance(root)
    if instance.get("brain"):
        config["knowledge"] = KNOWLEDGE
    return config


def load_valid_roster(root: Path) -> dict | None:
    """Validated roster.yml when the instance has one, else None. Raises HqError when roster.yml is invalid."""
    if not present(root / "roster.yml"):
        return None
    errors, _ = check_roster(root)
    if errors:
        raise HqError("roster.yml is not valid; fix it first (`hq check seats`):\n" + "\n".join(errors))
    return load_roster(root)


def resolve_other_vendor(other: dict, check_vendor: str, different: bool, seats: dict, merged: dict,
                         roster: dict) -> dict:
    """Keep `other` unless different_vendors is true and it collides with check_vendor; then pick a valid alternate."""
    if not different or other["vendor"] != check_vendor:
        return other
    candidates = (roster.get("other_vendor"), seats.get("build"), seats.get("spec"),
                  merged.get("check"), merged.get("build"), merged.get("done"),
                  roster["seats"].get("check"), roster["seats"].get("build"),
                  roster["seats"].get("spec"), roster["seats"].get("done"))
    for item in candidates:
        cur = item
        while isinstance(cur, dict):
            seat = jflow_seat(cur) if all(k in cur for k in ("model", "vendor", "effort")) else None
            if seat is None:
                break
            if seat["vendor"] != check_vendor:
                return seat
            cur = cur.get("fallback")
    return other


def runtime_jflow_config(roster: dict, repo: str, root: Path) -> dict:
    """Full jflow config for a runtime JFLOW_CONFIG file: sets every key jflow.py merges from .jflow/config.json so
    stale repo values never leak through."""
    base = jflow_config(roster, repo, root)
    merged = {**roster["seats"], **roster_repo(roster, repo).get("seats", {})}
    seats = base["seats"]
    build = seats["build"]
    full_seats = {
        "spec": seats["spec"],
        "build": build,
        "check": seats["check"],
        "fix": build,
        "live": build,
        "accept": build,
        "done": seats.get("done", build),
    }
    different = base.get("different_vendors", True)
    other = resolve_other_vendor(base.get("other_vendor", build), full_seats["check"]["vendor"], different, full_seats,
                                 merged, roster)
    return {
        "schema_version": 1,
        "seats": full_seats,
        "different_vendors": different,
        "other_vendor": other,
        "knowledge": base.get("knowledge"),
    }


def config_matches(path: Path, want: dict) -> bool:
    """Whether the file holds `want`, compared as JSON so a hand-formatted file that says the same counts."""
    try:
        return read_map(path, parse_json) == want
    except HqError:
        return False


def own_repo(root: Path) -> str | None:
    """The connected repo whose checkout is the instance itself, by its git origin; None when none is."""
    origin = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"],
                            capture_output=True, text=True).stdout.strip()
    m = ORIGIN_RE.search(origin)
    repos = load_instance(root).get("repos")
    repos = repos if isinstance(repos, list) else []
    return next((r for r in repos if m and isinstance(r, str) and r.casefold() == m.group(1).casefold()), None)


def check_own_seats(root: Path) -> list[str]:
    """The instance's own .jflow/config.json must be what `hq seats sync` writes for it."""
    repo = own_repo(root)
    if repo is None:
        return []
    if not config_matches(root / ".jflow" / "config.json", jflow_config(load_roster(root), repo, root)):
        return [f".jflow/config.json does not match roster.yml and hq.yml for {repo}; run `hq seats sync --repo {repo}`"]
    return []


GENERATED = {
    "routing": ("<!-- routing:start (generated by `hq docs` from routing.yml) -->", "<!-- routing:end -->"),
    "seats": ("<!-- seats:start (generated by `hq docs` from routing.yml) -->", "<!-- seats:end -->"),
}


def routing_table(root: Path) -> str:
    routing = load_routing(root)
    agents = routing["agents"]
    def name(k):
        return "—" if k is None else ("Panel of 3, 2+ model families" if k == "panel" else agents[k]["name"])
    rows = ["| Task type | `hq route` key | Maker | Reviewer | Rubrics | Required evidence |", "|---|---|---|---|---|---|"]
    for key, t in routing["task_types"].items():
        rubrics = " + ".join(f"[{r}](rubrics/{r}.md)" for r in t.get("rubrics") or []) or "—"
        rows.append(f"| {t['label']} | `{key}` | {name(t.get('maker'))} | {name(t.get('reviewer'))} | {rubrics} | {', '.join(t.get('evidence') or [])} |")
    return "\n".join(rows)


def seats_table(root: Path) -> str:
    routing = load_routing(root)
    rows = ["| Member | Builds with | Plans and reviews with | Helpers | Family | Runs on | Pays from | WIP |",
            "|---|---|---|---|---|---|---|---|"]
    for a in routing["agents"].values():
        if a.get("family") == "human":
            continue
        rows.append(f"| {a['name']} | {a.get('build', 'TODO')} | {a.get('plan_review', 'TODO')} | "
                    f"{', '.join(a.get('helpers') or []) or '—'} | {a.get('family', 'TODO')} | "
                    f"{a.get('runs_on', 'TODO')} | {a.get('billing', 'TODO')} | {a.get('wip', 1)} |")
    jev = routing.get("jev")
    if jev:
        rows.append(f"| `hq` CLI | — | Jev (`{jev['model']}`), typed decisions only | — | typesafe | CI and every machine | TypeSafe API | — |")
    return "\n".join(rows)


def render_team(root: Path) -> tuple[str, str]:
    path = root / "TEAM.md"
    old = text = path.read_text(encoding="utf-8")
    for key, (start, end) in GENERATED.items():
        if start not in text or end not in text:
            raise HqError(f"TEAM.md has no {key} markers")
        before, rest = text.split(start, 1)
        _, after = rest.split(end, 1)
        table = routing_table(root) if key == "routing" else seats_table(root)
        text = f"{before}{start}\n{table}\n{end}{after}"
    return old, text


# ---------------------------------------------------------------- jev

JEV_URL = "https://api.typesafe.ai/v1/systemone"


def jev_ask(state, questions: dict, model: str) -> dict:
    """POST one request to Jev; returns the answers map. Raises HqError without a key."""
    key = os.environ.get("TYPESAFE_API_KEY")
    if not key:
        raise HqError("TYPESAFE_API_KEY is not set")
    url = os.environ.get("HQ_JEV_URL") or JEV_URL
    body = json.dumps({"model": model, "state": state, "questions": questions}).encode()
    req = Request(url, data=body, method="POST",
                  headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=30) as r:
            return json.load(r)["answers"]
    except OSError as e:
        raise HqError(f"Jev request failed: {e}") from e


def suggest_route(root: Path, title: str, body: str) -> dict:
    """Ask Jev which lane in hq.yml an issue takes. Asked twice with options in opposite order
    (Jev's known order sensitivity); acts only when both agree with enough confidence."""
    cfg = load_instance(root)
    if check_lanes(cfg):
        raise HqError("hq.yml: lanes or default_lane is missing or invalid; run `hq check all`")
    jev = (load_routing(root).get("jev") or {}) if (root / "routing.yml").exists() else {}
    lanes = {k: lane["description"] for k, lane in cfg["lanes"].items()}
    instructions = "Which lane should this GitHub issue take? Pick the closest lane."
    questions = {
        "forward": {"type": "choice", "instructions": instructions, "criteria": dict(lanes)},
        "reverse": {"type": "choice", "instructions": instructions, "criteria": dict(reversed(lanes.items()))},
    }
    answers = jev_ask({"title": title, "body": body[:20000]}, questions, jev.get("model", "jev-latest"))
    f, r = answers["forward"], answers["reverse"]
    confidence = min(f["confidence"], r["confidence"])
    agreed = f["choice"] == r["choice"]
    decided = agreed and confidence >= float(jev.get("act_above", 0.7))
    probs = {k: round((f["probabilities"].get(k, 0) + r["probabilities"].get(k, 0)) / 2, 3) for k in lanes}
    top = sorted(probs, key=probs.get, reverse=True)[:3]
    return {"lane": f["choice"] if decided else None, "default_lane": cfg["default_lane"], "decided": decided,
            "agreed": agreed, "confidence": round(confidence, 3), "top": {k: probs[k] for k in top}}


def slugify(title: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", title.lower())).strip("-")[:60].rstrip("-")


# ---------------------------------------------------------------- scorecard

def aggregate_reviews(reviews: list[dict]) -> list[dict]:
    """Per (maker, rubric): count, round-1 pass rate, average rounds per PR, repeat failures."""
    groups = defaultdict(lambda: {"reviews": 0, "r1": 0, "r1_pass": 0, "repeats": 0, "rounds": defaultdict(int)})
    for r in reviews:
        g = groups[(r["maker"], r["rubric"])]
        g["reviews"] += 1
        g["repeats"] += len(r["repeats"])
        if r["round"] == 1:
            g["r1"] += 1
            g["r1_pass"] += r["verdict"] == "PASS"
        thread = r.get("thread", id(r))
        g["rounds"][thread] = max(g["rounds"][thread], r["round"])
    rows = []
    for (maker, rubric), g in sorted(groups.items()):
        rounds = list(g["rounds"].values())
        rows.append({
            "maker": maker, "rubric": rubric, "reviews": g["reviews"],
            "r1_pass_pct": round(100 * g["r1_pass"] / g["r1"]) if g["r1"] else None,
            "avg_rounds": round(sum(rounds) / len(rounds), 2), "repeats": g["repeats"],
        })
    return rows


# ---------------------------------------------------------------- brain
# `hq brain` and `hq learn` run brain.py, which owns the brain's schema, index and lessons. The engine ships its
# own copy (hq_engine/brain.py), so a factory's brain holds only data.
# A factory reads its own brain (hq.yml `brain`) and its connected repos' memory/ and repo brains, and writes only to
# its own brain, or to a repo brain named with --repo. No factory reads another factory's brain, and an HQ has none
# (#283). A command for one connected repo reads only that repo and the factory brain, never a sibling repo (#282).


def brain_candidates(root: Path | None) -> list[str]:
    """Where hq looks for a factory's own brain after --brain: hq.yml `brain`, inside the factory repo, and in a
    linked worktree of the factory, as a run's, also inside its main checkout. A worktree has no submodule checkout,
    so the hq factory's brain/ submodule is found in the main checkout (#285). No environment variable or sibling
    folder counts. hq web's Settings shows the one found."""
    configured = load_instance(root).get("brain") if root else None
    bases = list(dict.fromkeys([root, main_checkout(root)])) if root else []
    return [str(b / configured) for b in bases if isinstance(configured, str) and configured]


def find_brain(explicit: str | None, root: Path | None = None) -> Path:
    for c in [explicit, *brain_candidates(root)]:
        if c and (Path(c) / "raw").is_dir():
            return Path(c).resolve()
    raise HqError("brain not found; pass --brain or set brain in hq.yml to its folder in the factory repo")


def configured_brain(root: Path) -> str | None:
    try:
        return str(find_brain(None, root))
    except HqError:
        return None


def factories_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "hq" / "factories.yml"


DREAM_ROLES = ("writer", "pruner")
DREAM_KEYS = ("harness", "model", "effort")
DREAM_HARNESSES = ("claude", "codex", "agy", "copilot")
DREAM_EFFORTS = ("low", "medium", "high", "xhigh", "max")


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


def cache_dir(*parts: str, create: bool = True) -> Path:
    path = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache", "hq", *parts)
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


BUNDLED_BRAIN_SCRIPT = Path(__file__).resolve().parent / "hq_engine" / "brain.py"
BRAIN_SCRIPT_HELP = ("the brain.py to run (default: $HQ_BRAIN_SCRIPT, then the copy bundled with the hq engine; "
                     "a scripts/brain.py in a brain is never run)")


def brain_script(explicit: str | None) -> Path:
    """The brain.py to run: --brain-script, then $HQ_BRAIN_SCRIPT, then the engine's own copy. A scripts/brain.py
    inside a factory's brain never counts, and a missing override fails rather than fall back."""
    for given in (explicit, os.environ.get("HQ_BRAIN_SCRIPT")):
        if given:
            if not Path(given).expanduser().is_file():
                raise HqError(f"{given}: no such brain.py")
            return Path(given).expanduser().resolve()
    return BUNDLED_BRAIN_SCRIPT


def run_brain(script: Path, root: Path, *argv: str, capture: bool = False,
              extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    # -B: running brain.py must leave no __pycache__ beside it, in the engine or an override's folder.
    # TZ=UTC: brain.py add stamps captured_at in local time, and the brain keeps UTC.
    env = {**os.environ, "TZ": "UTC", **(extra_env or {})}
    return subprocess.run([sys.executable, "-B", str(script), "--root", str(root), *argv],
                          capture_output=capture, text=True, env=env)


def state_dir(*parts: str, create: bool = True) -> Path:
    path = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state", "hq", *parts)
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def dream_state_stem(root: Path) -> str:
    """`<factory name>-<key of its main checkout>`, the name of a factory's bookmark files."""
    base = main_checkout(root).resolve()
    name = str(load_instance(root).get("name") or base.name)
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "factory"
    return f"{slug}-{hashlib.sha256(str(base).encode()).hexdigest()[:12]}"


def dream_state_path(root: Path, dry_run: bool = False) -> Path:
    """A factory's bookmark file under ~/.local/state/hq/dream/. Its name keys on the main checkout, not on the brain,
    so the hq factory keeps its bookmarks when its brain moves into the repo (#285)."""
    return state_dir("dream", create=not dry_run) / f"{dream_state_stem(root)}.json"


def has_cli_flag(rest: list[str], flag: str, min_prefix: int | None = None) -> bool:
    """True when `rest` already passes `flag` (or an unambiguous argparse prefix when `min_prefix` is set)."""
    for arg in rest:
        if arg == "--":
            break
        name = arg.partition("=")[0]
        if name == flag or (min_prefix is not None and len(name) >= min_prefix and flag.startswith(name)):
            return True
    return False


def dream_flags(root: Path | None, rest: list[str]) -> list[str]:
    """brain.py dream model flags from hq.yml `dream:`, skipping any flag the caller already passed."""
    if not root:
        return []
    dream = load_instance(root).get("dream")
    if dream is None:
        return []
    errors = check_dream(dream)
    if errors:
        raise HqError("\n".join(errors))
    flags = []
    for role in DREAM_ROLES:
        cfg = dream.get(role) or {}
        for key in DREAM_KEYS:
            value = cfg.get(key)
            flag = f"--{role}-{key}"
            if value and not has_cli_flag(rest, flag):
                flags.extend([flag, str(value)])
    return flags


def insert_hq_yml_brain(path: Path, rel: str) -> None:
    """Insert `brain: <rel>` into hq.yml without disturbing comments, blank lines or key order."""
    text = path.read_text(encoding="utf-8")
    entry = f"brain: {rel}" if re.fullmatch(r"[A-Za-z0-9._/-]+", rel) else f"brain: {json.dumps(rel)}"
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if re.match(r"^hosted_agents\s*:", line):
            nl = "\r\n" if line.endswith("\r\n") else "\n"
            if not line.endswith(("\n", "\r\n")):
                lines[i] = line + nl
            lines.insert(i + 1, entry + nl)
            path.write_text("".join(lines), encoding="utf-8")
            return
    nl = "\r\n" if "\r\n" in text else "\n"
    sep = "" if (not text or text.endswith(("\n", "\r\n"))) else nl
    path.write_text(text + sep + entry + nl, encoding="utf-8")


BRAIN_INDEX_MD = "# Wiki index\n\nEvery wiki page, with a one-line summary.\n\n## Lessons\n"
BRAIN_LOG_MD = (
    "# Wiki log\n\n"
    "Append-only. One heading per event: `## YYYY-MM-DD ingest | <title>`, "
    "`## YYYY-MM-DD query | <question>`, `## YYYY-MM-DD lint`, or `## YYYY-MM-DD restructure`.\n"
)


def init_brain(a, root: Path) -> list[str]:
    """Scaffold a factory brain in `root/<dir>` and add `brain:` to hq.yml. Refuses to overwrite or write without brain.py."""
    raw_dir = (a.dir or "brain").strip()
    if not raw_dir or Path(raw_dir).is_absolute():
        raise HqError(f"hq brain init: folder {raw_dir!r} must be a relative path inside the factory repo")
    rel_path = Path(raw_dir)
    if ".." in rel_path.parts:
        raise HqError(f"hq brain init: folder {raw_dir!r} must stay inside the factory repo")
    rel = rel_path.as_posix().rstrip("/")
    if not rel or rel == ".":
        raise HqError("hq brain init: pick a subfolder such as brain")
    cfg = load_instance(root)
    if cfg.get("brain"):
        raise HqError(f"hq brain init: hq.yml already sets brain: {cfg['brain']}; refusing to overwrite")
    dest = root / rel
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise HqError(f"hq brain init: {dest} already exists and is not empty; refusing to overwrite")
    # Verify brain.py resolves before writing anything.
    BrainLayers(a, root).script()
    (dest / "raw").mkdir(parents=True, exist_ok=True)
    (dest / "raw" / ".gitkeep").write_text("", encoding="utf-8")
    (dest / "wiki").mkdir(parents=True, exist_ok=True)
    (dest / "wiki" / "index.md").write_text(BRAIN_INDEX_MD, encoding="utf-8")
    (dest / "wiki" / "log.md").write_text(BRAIN_LOG_MD, encoding="utf-8")
    insert_hq_yml_brain(root / "hq.yml", rel)
    return [f"{rel}/raw/.gitkeep", f"{rel}/wiki/index.md", f"{rel}/wiki/log.md", "hq.yml"]


REPO_MEMORY = ("memory", "MEMORY.md", "MEMORY_ARCHIVE.md")  # what hq brain init --repo moves into brain/
# An inline link's target, or a reference definition's: `](target` or `[label]: target`.
MD_LINK_RE = re.compile(r"(\]\(\s*<?|^ {0,3}\[[^\]]+\]:[ \t]*<?)([^)\s>]+)", re.MULTILINE)


def moved_link(m: re.Match) -> str:
    """A relative link from a file moved into brain/ with ../ added, unless it points at something that moved too."""
    target = m[2]
    first = Path(target.split("#")[0]).parts[:1]
    if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:|[#/]", target) or (first and first[0] in REPO_MEMORY):
        return m[0]
    return f"{m[1]}../{target}"


def init_repo_brain(a, root: Path, target: tuple[str, Path]) -> list[str]:
    """Scaffold <repo>/brain/ in a connected repo's checkout and move its memory/, MEMORY.md and MEMORY_ARCHIVE.md
    into it (#282). Links in the two index files to anything that did not move with them get a ../, so they still
    resolve.
    Refuses a non-empty brain/, writes nothing without brain.py, and never touches hq.yml."""
    repo, checkout = target
    if (a.dir or "brain") != "brain":
        raise HqError("hq brain init --repo: a repo brain is always brain/; drop the folder argument")
    dest = checkout / "brain"
    if dest.is_symlink() or (dest.exists() and (not dest.is_dir() or any(dest.iterdir()))):
        raise HqError(f"hq brain init --repo {repo}: {dest} already exists and is not empty; refusing to overwrite")
    BrainLayers(a, root).script()  # verify brain.py resolves before writing anything
    (dest / "raw").mkdir(parents=True, exist_ok=True)
    (dest / "raw" / ".gitkeep").write_text("", encoding="utf-8")
    (dest / "wiki").mkdir(parents=True, exist_ok=True)
    (dest / "wiki" / "index.md").write_text(BRAIN_INDEX_MD, encoding="utf-8")
    (dest / "wiki" / "log.md").write_text(BRAIN_LOG_MD, encoding="utf-8")
    out = ["brain/raw/.gitkeep", "brain/wiki/index.md", "brain/wiki/log.md"]
    for name in REPO_MEMORY:
        if (checkout / name).exists():
            shutil.move(checkout / name, dest / name)
            out.append(f"{name} -> brain/{name}")
    for name in REPO_MEMORY[1:]:
        page = dest / name
        if page.is_file():
            text = page.read_text(encoding="utf-8")
            page.write_text(MD_LINK_RE.sub(moved_link, text), encoding="utf-8")
    return out


def repo_entries(root: Path | None, skip: set[Path], require_memory: bool = True) -> list[tuple[str, str, Path]]:
    """(owner/name, brain.py project name, checkout) for each hq.yml repo with a local checkout, not
    .hq/projects.yml. Search requires memory/ or a repo brain/; dream includes every connected checkout so its
    sessions and decisions are read."""
    out, names = [], {"hq-brain"}
    if root:
        checkout_maps(root)  # a repo without a checkout is passed over below, but not a broken map
    for repo in connected_repos(root) if root else []:
        try:
            path = find_checkout(root, repo).resolve()
        except HqError:
            continue
        if path in skip or (require_memory and not ((path / "memory").is_dir() or (path / "brain").is_dir())):
            continue
        name = repo.split("/")[1] if repo.split("/")[1] not in names else repo
        names.add(name)
        out.append((repo, name, path))
    return out


def git_top(path: Path) -> Path | None:
    """The top of the git checkout or worktree holding path, or None outside git."""
    out = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(out.stdout.strip()).resolve() if out.returncode == 0 and out.stdout.strip() else None


def connected_match(root: Path, path: Path) -> str | None:
    """The connected owner/name whose checkout or worktree holds path, or None."""
    top = git_top(path)
    origin = git_origin(top) if top else None
    return next((r for r in connected_repos(root) if r.casefold() == origin), None) if origin else None


def brain_repo(a, root: Path | None) -> tuple[str, Path] | None:
    """(owner/name, checkout) of the connected repo a brain command works for: --repo, as owner/name, a short name
    or a path, else the repo whose checkout or worktree holds the cwd, unless that is the factory's own checkout
    (#282). The cwd's own worktree counts as the checkout, so a run's add lands in its worktree."""
    given = getattr(a, "repo", None)
    if not root:
        if given:
            raise HqError(f"--repo {given}: no factory found; run it in the factory or pass --root")
        return None
    if given:
        try:
            repo = pick_repo(connected_repos(root), given)
        except HqError:
            path = Path(given).expanduser()
            repo = connected_match(root, path) if path.is_dir() else None
            if not repo:
                raise
            return repo, git_top(path)
        return repo, find_checkout(root, repo)
    top = git_top(Path.cwd())
    if not top or main_checkout(top) == main_checkout(root):
        return None
    repo = connected_match(root, top)
    return (repo, top) if repo else None


def repo_brain_dir(target: tuple[str, Path], what: str) -> Path:
    repo, checkout = target
    brain = checkout / "brain"
    if not brain.is_dir():
        raise HqError(f"{what}: {repo} has no brain/ yet in {checkout}; create it with hq brain init --repo {repo}")
    return brain


class BrainLayers:
    """The brains one factory sees: its own read-write brain (or None) and its connected repos. With `repo`, an
    owner/name, its repo layer is that one repo; without, it reads no repo at all (#282)."""

    def __init__(self, a, root: Path | None, repo: str | None = None, checkout: Path | None = None):
        self.root = root
        try:
            self.own, self.own_error = find_brain(a.brain, root), None
        except HqError as e:
            self.own, self.own_error = None, e
        self.explicit_script = a.brain_script
        self.repo, self.checkout = repo, checkout  # the checkout or worktree the command works in, else the repo's

    def script(self) -> Path:
        return brain_script(self.explicit_script)

    def writable(self, what: str) -> Path:
        if not self.own:
            raise HqError(f"{what} writes only to this factory's own brain, and none was found: set brain in hq.yml "
                          "or pass --brain")
        return self.own

    def readable(self) -> None:
        if not self.own:
            raise self.own_error

    def local_root(self) -> Path:
        return self.own or self.repo_root()

    def repo_root(self, checkout: Path | None = None, create: bool = True) -> Path:
        """An empty brain folder of this factory's own, where brain.py keeps the index of one connected repo's
        checkout or worktree, a folder per checkout. Factories never share one, so one factory's index never holds
        another's private repos, and repos never share one, so a lookup for one repo never opens a sibling's rows
        (#282). Two worktrees of one repo never overwrite each other's rows."""
        key = str(main_checkout(self.root)) if self.root else "no-factory"  # a run's worktree shares it
        parts = [hashlib.sha256(key.encode()).hexdigest()[:16]]
        if checkout and self.repo:
            parts.append(f"{self.repo.replace('/', '__')}-{hashlib.sha256(str(checkout).encode()).hexdigest()[:12]}")
        return cache_dir("repos", *parts, create=create)

    def projects(self, require_memory: bool = True) -> list[str]:
        return [f"--project={name}={path}" for _, name, path in repo_entries(self.root, {self.own}, require_memory)]

    def target(self) -> tuple[str, Path] | None:
        """(project name, checkout) of this command's one repo, read from the checkout or worktree it works in,
        when it has memory/ or a repo brain, else None. The main checkout need not have them (check-2 defect 1)."""
        found = [(name, self.checkout or path) for repo, name, path
                 in repo_entries(self.root, {self.own}, require_memory=False)
                 if self.repo and repo.casefold() == self.repo.casefold()]
        name, path = found[0] if found else (None, None)
        if not path or not ((path / "memory").is_dir() or (path / "brain").is_dir()):
            return None
        return name, path

    def repo_hit(self, name: str, path: Path, ref: str) -> bool:
        """Whether a repo-layer hit belongs to the repo itself. When a repo's brain/ is the factory brain, its wiki
        and raw pages are the factory layer's, so the repo layer keeps only its memory."""
        shared = self.own is not None and (path / "brain").resolve() == self.own
        return not shared or ref.removeprefix(f"{name}:").startswith(("memory/", "brain/memory/"))

    def search(self, cmd: list[str], rest: list[str], layers: list[str] | None = None) -> list[dict]:
        """brain.py `cmd --json rest` in the factory brain and in its connected repos' index, the two alternated,
        each hit labelled with its layer."""
        def keep(layer):
            return not layers or layer in layers

        opts = rest[:rest.index("--")] if "--" in rest else rest
        has_limit = any(arg == "--limit" or arg.startswith("--limit=") for arg in opts)

        def hits(root, extra, layer):
            r = run_brain(self.script(), root, *cmd, "--json", *extra, *rest, capture=True)
            if r.returncode:
                err = r.stderr.strip()
                if has_limit and "unrecognized arguments" in err and "--limit" in err:
                    raise HqError(f"{self.script()} does not support --limit; update hq-brain to commit 80cdde2 or later")
                raise HqError(f"brain.py {' '.join(cmd)} failed in {root}: {err}")
            found = json.loads(r.stdout or "[]")
            for hit in found:
                hit["layer"] = layer
            return found

        # One brain.py call per layer. The factory call takes --no-projects, so a brain's leftover
        # .hq/projects.yml never adds repos; the repo comes only from hq.yml, and only this command's one.
        brain_search, local = cmd == ["search"], []  # learn search reads lessons only, never repos
        if self.own and keep("factory"):
            local.append(hits(self.own, ["--no-projects"] if brain_search else [], "factory"))
        target = self.target() if brain_search and keep("repo") else None
        if target:
            name, path = target
            found = hits(self.repo_root(path), [f"--project={name}={path}"], "repo")
            local.append([hit for hit in found if self.repo_hit(name, path, hit.get("ref", ""))])
        return [hit for group in itertools.zip_longest(*local) for hit in group if hit]  # alternate the two

    def stray_projects(self) -> list[str]:
        """Names in the own brain's .hq/projects.yml that brain.py dream would also work in, but that are not a
        connected repo's checkout."""
        file = self.own / ".hq" / "projects.yml"
        try:
            listed = (yaml.safe_load(file.read_text(encoding="utf-8")) or {}).get("projects") if file.is_file() else {}
        except (OSError, UnicodeError, yaml.YAMLError, AttributeError) as e:
            raise HqError(f"{file}: cannot read: {type(e).__name__}") from e
        if listed is not None and not isinstance(listed, dict):
            raise HqError(f"{file}: projects must be a map")
        repos = {r.casefold() for r in connected_repos(self.root)} if self.root else set()
        stray = []
        for name, path in (listed or {}).items():
            checkout = (self.own / Path(str(path)).expanduser()).resolve()
            if git_origin(checkout) not in repos:
                stray.append(str(name))
        return stray


def brain_read(layers: BrainLayers, ref: str) -> int:
    """Open a search hit's ref: `REPO:PATH` in a connected repo, else PATH in the factory's own brain. Any other
    prefix is refused, so a leftover .hq/projects.yml opens nothing. A command for one repo opens only that repo's
    refs, never a sibling's (#282)."""
    origin, sep, _ = ref.partition("#")[0].partition(":")
    if sep and layers.repo:  # from the checkout or worktree the command works in
        target = layers.target()
        if not target or target[0] != origin:
            raise HqError(f"{ref}: {origin} is not {layers.repo}; this command reads only {layers.repo} and the "
                          "factory brain")
        return run_brain(layers.script(), layers.repo_root(target[1]), "read", f"--project={target[0]}={target[1]}",
                         "--", ref).returncode
    if sep:
        projects = [f for f in layers.projects() if f.startswith(f"--project={origin}=")]
        if not projects:
            raise HqError(f"{ref}: {origin} is not a connected repo with a local checkout")
        return run_brain(layers.script(), layers.repo_root(), "read", *projects, "--", ref).returncode
    if not layers.own:
        raise layers.own_error
    return run_brain(layers.script(), layers.own, "read", "--", ref).returncode


# `hq brain recall` is jflow's knowledge provider (#207): `jflow.py recall` pipes one JSON request to it and reads
# {"entries": [...]} back. It runs inside conductor's sandbox too, where nothing outside the worktree is writable, so it
# warms the indexes when it can and otherwise reads them read-only, as `hq conduct` left them.

BRAIN_SEARCH_DEFAULT_LIMIT = 10  # brain.py search's default; pass --limit only above this so older brain.py still works
RECALL_LIMIT = 12  # sections across the layers; jflow.py fits them to the step's token budget
ENTRY_CHARS = 1600  # of one section, so one long page never fills a coding step's 1,500 tokens alone
# Matches brain.py SEARCH_STOPWORDS (hq-brain 80cdde2), dropped only from the OR-fallback topic terms.
RECALL_STOPWORDS = {
    "a", "about", "after", "all", "also", "an", "and", "any", "are", "as", "at", "be", "because", "been", "before",
    "being", "between", "both", "but", "by", "can", "could", "did", "do", "does", "doing", "each", "few", "for",
    "from", "get", "had", "has", "have", "having", "he", "her", "here", "hers", "him", "his", "how", "if", "in",
    "into", "is", "it", "its", "just", "may", "me", "might", "more", "most", "must", "my", "no", "nor", "not", "now",
    "of", "off", "on", "once", "only", "or", "other", "our", "out", "over", "own", "same", "she", "should", "so",
    "some", "such", "than", "that", "the", "their", "them", "then", "there", "these", "they", "this", "those",
    "through", "to", "too", "under", "until", "up", "very", "was", "we", "were", "what", "when", "where", "which",
    "while", "who", "whom", "why", "will", "with", "would", "you", "your",
}
# OR-fallback cutoffs for 3+ topic-word queries, matching brain.py (hq-brain 80cdde2).
OR_MIN_TOPIC_TERMS = 3
OR_IDF_FLOOR = 0.45
OR_ALL_IDF_FLOOR = 0.20
OR_BM25_RATIO = 0.55
RECALL_FIELDS = ("ref", "kind", "layer", "title", "text")
INDEXED_REPOS = "indexed-repos.json"  # in the factory's repo index folder, written by each warm


def brain_root(explicit: str | None, path: Path | None = None) -> Path | None:
    """The factory a brain command works for: --root, $HQ_ROOT, the cwd or a parent with hq.yml, else the instance
    that connects the git repo at `path` (default the cwd), a linked worktree included; None outside any."""
    root = optional_root(explicit)
    if root:
        return root
    try:
        return Path(find_instance(path or Path.cwd())["root"])
    except AmbiguousInstance:
        raise  # guessing one factory would answer from the wrong brain for another factory's repo (check-1 defect 1)
    except HqError:
        return None


def warm_brains(layers: BrainLayers) -> str | None:
    """Bring the factory brain's .hq/brain.db and the index of the layers' one repo up to date, as one brain.py
    search does, and no sibling's (#282); the error when a write is blocked, as in conductor's sandbox, where
    brain.py's lock file cannot be written."""
    try:
        layers.search(["search"], ["--", "warm"])
        # Which checkout the repo was indexed from, so a later read-only recall never trusts rows of a repo that was
        # disconnected or remapped since (check-1 defect 2).
        target = layers.target()
        if target:
            (layers.repo_root(target[1]) / INDEXED_REPOS).write_text(json.dumps({target[0]: str(target[1])}),
                                                                     encoding="utf-8")
    except (HqError, OSError) as e:
        return str(e).splitlines()[0] if str(e) else type(e).__name__
    return None


def index_hits(db: Path, words: list[str], kinds: list[str], projects: list[str]) -> list[dict]:
    """Ranked sections from a brain.py index, matching brain.py search (every word first, then OR-fallback with
    stopword filtering, IDF coverage floors and BM25 cutoff), opened read-only and immutable: no lock file, no
    journal, no write. A missing or unreadable index gives none."""
    if not db.is_file() or not words or not kinds or not projects:
        return []
    topic = list(dict.fromkeys(w.lower() for w in words if w.lower() not in RECALL_STOPWORDS))
    if not topic:
        topic = list(dict.fromkeys(w.lower() for w in words))
    conditions = [
        f"kind IN ({', '.join('?' * len(kinds))})",
        "status != 'retired'",
        f"project IN ({', '.join('?' * len(projects))})",
    ]
    params = [*kinds, *projects]
    bm25_expr = "bm25(docs, 0, 2.0, 0, 0, 0, 0, 0, 5.0, 3.0, 4.0, 0, 1.0)"
    where = " AND ".join(["docs MATCH ?", *conditions])
    sql = (f"SELECT rowid, ref, kind, title, section, body, {bm25_expr} FROM docs WHERE {where}"
           f" ORDER BY {bm25_expr}, project, ref LIMIT ?")
    try:
        con = sqlite3.connect(f"{db.as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            rows = con.execute(sql, [" ".join(f'"{w}"' for w in words), *params, RECALL_LIMIT]).fetchall()
            if len(words) > 1 and len(rows) < RECALL_LIMIT:
                seen = {row[0] for row in rows}
                apply_cutoff = len(topic) >= OR_MIN_TOPIC_TERMS
                or_limit = max(3 * RECALL_LIMIT, RECALL_LIMIT + 20) if apply_cutoff else 2 * RECALL_LIMIT
                or_rows = con.execute(sql, [" OR ".join(f'"{w}"' for w in topic), *params, or_limit]).fetchall()
                if apply_cutoff and or_rows:
                    scope_where = " WHERE " + " AND ".join(conditions)
                    doc_count = con.execute(f"SELECT COUNT(*) FROM docs{scope_where}", params).fetchone()[0]
                    term_sql = f"SELECT rowid FROM docs WHERE {where}"
                    term_docs = {t: {r[0] for r in con.execute(term_sql, [f'"{t}"', *params])} for t in topic}
                    idf = {t: math.log((doc_count - max(len(m), 1) + 0.5) / (max(len(m), 1) + 0.5) + 1.0)
                           for t, m in term_docs.items()}
                    tot_present = sum(idf[t] for t, m in term_docs.items() if m)
                    tot_all = sum(idf.values())
                    top_score = -or_rows[0][-1]
                    extra = []
                    for row in or_rows:
                        if row[0] in seen:
                            continue
                        score = -row[-1]
                        matched_idf = sum(idf[t] for t in topic if row[0] in term_docs[t])
                        if (matched_idf / tot_present >= OR_IDF_FLOOR
                                and matched_idf / tot_all >= OR_ALL_IDF_FLOOR
                                and (top_score <= 0 or score >= top_score * OR_BM25_RATIO)):
                            extra.append(row)
                            if len(extra) == RECALL_LIMIT - len(rows):
                                break
                else:
                    extra = [row for row in or_rows if row[0] not in seen][:RECALL_LIMIT - len(rows)]
                rows += extra
        finally:
            con.close()
    except sqlite3.Error as e:
        print(f"hq: brain recall skips {db}: {e}", file=sys.stderr)
        return []
    return [{"ref": ref, "kind": kind, "title": f"{title}: {heading}" if heading and heading != title else title,
             "text": body[:ENTRY_CHARS]} for _, ref, kind, title, heading, body, _ in rows]


def page_sections(text: str) -> list[tuple[str, str]]:
    """(heading, text) for each `## ` section of a page body, front matter left out, and ("", text) for the text
    before the first one when it holds more than the `# Title` line (check-1 defect 4)."""
    try:
        body = split_front_matter(text)[1]
    except yaml.YAMLError:
        body = text
    parts = re.split(r"(?m)^(?=## )", body)
    intro = [("", parts[0])] if re.sub(r"(?m)^# .*$", "", parts[0]).strip() else []
    return intro + [(part.splitlines()[0][3:].strip(), part) for part in parts if part.startswith("## ")]


def matched(words: list[str], text: str) -> int:
    low = text.lower()
    return sum(w.lower() in low for w in words)


def scratch_hits(layers: BrainLayers, name: str, path: Path, words: list[str], kinds: list[str]) -> list[dict]:
    """A repo's sections for a checkout no index holds, as in a sandboxed worktree nobody warmed: brain.py indexes
    it in a temporary folder, and index_hits queries that, so matching and cutoffs stay search's own (check-1
    defect 3). None when that fails."""
    try:
        with tempfile.TemporaryDirectory(prefix="hq-recall-") as tmp:
            r = run_brain(layers.script(), Path(tmp), "search", "--json", f"--project={name}={path}", "--", "warm",
                          capture=True)
            if r.returncode:
                print(f"hq: brain recall skips {name}: {(r.stderr.strip().splitlines() or [''])[-1]}", file=sys.stderr)
                return []
            return index_hits(Path(tmp) / ".hq" / "brain.db", words, kinds, [name])
    except OSError as e:
        print(f"hq: brain recall skips {name}: {e}", file=sys.stderr)
        return []


def preference_entries(layers: BrainLayers, person: str, words: list[str]) -> list[dict]:
    """The person's active preferences in wiki/people/<handle>.md of the factory brain, those holding
    query words first. hq.yml `people` maps a GitHub login to its handle; else the person is the handle."""
    people = load_instance(layers.root).get("people")
    handle = people.get(person, person) if isinstance(people, dict) else person
    if not isinstance(handle, str) or not HANDLE_RE.fullmatch(handle):
        return []
    page = layers.own / "wiki" / "people" / f"{handle}.md" if layers.own else None
    if not page or not page.is_file():
        return []
    text = page.read_text(encoding="utf-8")
    try:
        fm = split_front_matter(text)[0] or {}
    except yaml.YAMLError:
        return []
    if fm.get("status", "active") != "active":
        return []
    found = [(-matched(words, body), n, {
        "ref": f"wiki/people/{handle}.md#{heading}", "kind": "preference", "layer": "factory",
        "title": f"{handle}: {heading}", "text": body[:ENTRY_CHARS]})
        for n, (heading, body) in enumerate(page_sections(text)) if heading]
    return [entry for *_, entry in sorted(found, key=lambda x: x[:2])]


def brain_recall(a) -> None:
    """jflow_recall.py's provider contract: v, step, kinds, query, budget, repo and person in; entries out, the
    person's preferences first, then the factory brain and connected repos' memory."""
    try:
        req = json.loads(sys.stdin.read())
    except ValueError as e:
        raise HqError(f"brain recall: stdin is not JSON: {e}") from e
    if not isinstance(req, dict) or req.get("v") != 1:
        raise HqError("brain recall: stdin must be one JSON request with v 1")
    if not isinstance(req.get("query"), str) or not isinstance(req.get("kinds"), list) \
            or not all(isinstance(k, str) for k in req["kinds"]):
        raise HqError("brain recall: the request needs a query string and a kinds list")
    repo = Path(req.get("repo") or ".").expanduser()
    repo = repo.resolve() if repo.is_dir() else Path.cwd()
    root = brain_root(a.root, repo)
    # The requesting repo is the one connected repo whose layer it reads, the factory repo itself included, from the
    # checkout or worktree that asks (#282).
    layers = BrainLayers(a, root, connected_match(root, repo) if root else None, git_top(repo))
    warm_brains(layers)
    words, kinds = re.findall(r"\w+", req["query"]), [k for k in req["kinds"] if k not in ("raw", "preference")]

    def labelled(hits, layer):
        return [dict(h, layer=layer) for h in hits]

    # The factory layer gives its wiki alone: the factory brain's memory/ is the factory repo's, no other repo's.
    own = labelled(index_hits(layers.own / ".hq" / "brain.db", words, [k for k in kinds if k != "memory"],
                              ["hq-brain"]), "factory") if layers.own else []
    connected = []
    target = layers.target()
    if target:
        name, path = target
        cache = layers.repo_root(path, create=False)
        try:
            indexed = json.loads((cache / INDEXED_REPOS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            indexed = {}
        if isinstance(indexed, dict) and indexed.get(name) == str(path):
            found = index_hits(cache / ".hq" / "brain.db", words, kinds, [name])
        else:  # no index of this checkout: brain.py builds one for this lookup alone
            found = scratch_hits(layers, name, path, words, kinds)
        connected = labelled([hit for hit in found if layers.repo_hit(name, path, hit["ref"])], "repo")
    local = [hit for pair in itertools.zip_longest(own, connected) for hit in pair if hit]
    entries = local[:RECALL_LIMIT]
    person = req.get("person")
    if "preference" in req["kinds"] and isinstance(person, str) and person:
        entries = preference_entries(layers, person, words) + entries
    print(json.dumps({"entries": [{k: str(e[k]) for k in RECALL_FIELDS} for e in entries]}))


# ---------------------------------------------------------------- the human gate

GATE_CMD_RE = re.compile(r"^/(approve|reject)\b[ \t]*(.*)", re.IGNORECASE)
WORKFLOW_BOTS = {"github-actions[bot]"}


def gate_action(event: str, actor: str, owner: str, labels: list[str], body: str = "", label: str = "",
                gate_label: str = DEFAULT_GATE_LABEL, owners: list[str] | None = None) -> dict:
    """Decide what the gate workflow does. Only an owner approves, rejects or removes the gate label.

    event: "comment" (a new issue/PR comment) or "unlabeled" (a label was removed).
    Returns {"action", "add", "remove", "reply"}; action is approve, reject, refuse, restore or none.
    """
    none = {"action": "none", "add": [], "remove": [], "reply": None}
    owner_list = list(owners) if owners else [owner]
    matched = next((o for o in owner_list if o.lower() == actor.lower()), None)
    is_owner = matched is not None
    mentions = [f"@{o}" for o in owner_list]
    who = mentions[0] if len(mentions) == 1 else f"{', '.join(mentions[:-1])} or {mentions[-1]}"
    pings = ", ".join(mentions)
    if event == "unlabeled":
        if label != gate_label or is_owner or actor in WORKFLOW_BOTS:
            return none
        return {"action": "restore", "add": [gate_label], "remove": [],
                "reply": f"@{actor} removed `{gate_label}`. Only {who} can do that, so it's back. "
                         f"{pings}: comment `/approve` or `/reject <reason>`."}
    if event != "comment":
        raise HqError(f"unknown gate event '{event}'")
    m = GATE_CMD_RE.match(body.strip())
    if not m:
        return none
    cmd, reason = m.group(1).lower(), m.group(2).strip()
    if not is_owner:
        return {"action": "refuse", "add": [], "remove": [],
                "reply": f"Only {who} can `/{cmd}`. Nothing changed."}
    if gate_label not in labels:
        return {**none, "reply": f"There's no `{gate_label}` label here, so there's nothing to {cmd}."}
    if cmd == "reject" and not reason:
        return {"action": "refuse", "add": [], "remove": [],
                "reply": f"Say why: comment `/reject <reason>`. `{gate_label}` stays and nothing changed."}
    if cmd == "approve":
        return {"action": "approve", "add": [], "remove": [gate_label],
                "reply": f"Approved by @{matched}" + (f": {reason}" if reason else "") + ". The gated action may run now."}
    return {"action": "reject", "add": ["status:blocked"], "remove": [],
            "reply": f"Rejected by @{matched}" + (f": {reason}" if reason else "") + f". `{gate_label}` stays, so the "
                     "action can't run. Revise it and ask again, and record a learning."}


def apply_gate(repo: str, number: int, result: dict) -> None:
    base = f"repos/{repo}/issues/{number}"
    for name in result["add"]:
        gh("api", f"{base}/labels", "-f", f"labels[]={name}")
    for name in result["remove"]:
        gh("api", "-X", "DELETE", f"{base}/labels/{quote(name, safe='')}")
    if result["reply"]:
        gh("api", f"{base}/comments", "-f", f"body={result['reply']}")


# ---------------------------------------------------------------- the decision log

DECISIONS_LOG = Path("scores") / "decisions.jsonl"
DECISION_FIELDS = ("v", "id", "at", "repo", "target", "kind", "decision", "reason", "actor", "context", "source")
YES_ANSWERS = ("yes", "y")  # conductor's only consent at a wait point; any other answer stops it
QUOTED_RE = re.compile(r"[\"“]([^\"”]*)[\"”]")
DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


def decision_record(repo: str, target: str, kind: str, decision: str, reason: str, actor: str, context: dict,
                    source: str, at: str | None = None, id: str | None = None) -> dict:
    """One scores/decisions.jsonl line, every string redacted."""
    at = at or utc_now().isoformat(timespec="seconds")
    record = {"v": 1, "id": id or f"{kind}:{digest(repo, target, decision, reason, actor, at)}", "at": at,
              "repo": repo, "target": target, "kind": kind, "decision": decision, "reason": reason, "actor": actor,
              "context": context, "source": source}
    return redact_data(record)


def decision_errors(r) -> list[str]:
    """What is wrong with one decision record, by field name only."""
    if not isinstance(r, dict):
        return ["not a JSON object"]
    errors = [] if r.get("v") == 1 else ["v must be 1"]
    errors += [f"{k} must be a non-empty string" for k in ("id", "at", "repo", "target", "kind", "decision", "source")
               if not isinstance(r.get(k), str) or not r[k]]
    errors += [f"{k} must be a string" for k in ("reason", "actor") if not isinstance(r.get(k), str)]
    return errors + ([] if isinstance(r.get("context"), dict) else ["context must be an object"])


def check_decisions(root: Path) -> list[str]:
    """Each scores/decisions.jsonl line that is not a valid decision record, named by line, never echoed."""
    path = root / DECISIONS_LOG
    if not path.is_file():
        return []
    errors = []
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            problems = decision_errors(json.loads(line))
        except ValueError:
            problems = ["not valid JSON"]
        errors += [f"{DECISIONS_LOG.as_posix()}:{n}: {p}" for p in problems]
    return errors


def line_id(line: str):
    try:
        r = json.loads(line)
    except ValueError:
        return None
    return r.get("id") if isinstance(r, dict) else None


def logged_ids(path: Path) -> set:
    return {line_id(line) for line in path.read_text(encoding="utf-8", errors="replace").splitlines()} \
        if path.is_file() else set()


def log_decisions(path: Path, records: list[dict]) -> list[dict]:
    """Append the records whose id the log does not hold yet; returns those appended."""
    seen, new = logged_ids(path), []
    for r in records:
        if r["id"] not in seen:
            seen.add(r["id"])
            new.append(r)
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        with path.open("a", encoding="utf-8") as f:
            f.write(("\n" if text and not text.endswith("\n") else "") + "".join(json.dumps(r) + "\n" for r in new))
    return new


def conductor_decisions(lines: list[dict], answer: str) -> list[tuple[str, dict]]:
    """(decision, context) for each answer conductor took, from the log lines it wrote in one run: a wait-point
    yes, a reply sent to the builder, or a wait-point refusal of a non-yes answer. A run that failed before
    taking the answer wrote none of them."""
    found = []
    for line in lines:
        if line.get("step") != "conductor":
            continue
        if line.get("event") == "answer":
            found.append(("approve" if line.get("point") else "answer",
                          {"answer": answer, "point": line.get("point")}))
        elif line.get("event") == "stop" and str(line.get("reason", "")).startswith("Not approved"):
            found.append(("reject", {"answer": answer, "exit_code": line.get("exit")}))
    return found


def wait_point_record(line: str, repo: str, target: str, source: str, id: str, at: str | None = None,
                      actor: str = "") -> dict | None:
    """A jflow `Yes:`, `Checks allowed:` or Accepted line as a record; None for any other line."""
    line = line.strip()
    if line.startswith("Yes:"):
        kind, decision, point = "wait-point", "approve", line[4:].split("·")[0].strip()
    elif line.startswith("Checks allowed:"):
        kind, decision, point = "wait-point", "approve", "checks allowed"
    elif line.startswith("- ") and "·" in line:
        kind, decision, point = "accepted", "accept", line[2:].split("·")[0].strip()
    else:
        return None
    quoted, date = QUOTED_RE.search(line), DATE_RE.search(line)
    return decision_record(repo, target, kind, decision, quoted[1] if quoted else "", actor,
                           {"point": point, "line": line}, source, at or (date[1] if date else None), id)


def file_decisions(checkout: Path, repo: str) -> list[dict]:
    """Wait-point lines in a checkout's .jflow/*/notes.md and Accepted lines in its .jflow/*/spec.md."""
    records = []
    for run in sorted((checkout / ".jflow").glob("*/")):
        for name in ("notes.md", "spec.md"):
            path = run / name
            if not path.is_file():
                continue
            rel = path.relative_to(checkout).as_posix()
            text = path.read_text(encoding="utf-8")
            if name == "spec.md":
                text = text.split("\n## Accepted", 1)[1] if "\n## Accepted" in text else ""
                text = text.split("\n## ", 1)[0]
            for line in text.splitlines():
                if name == "notes.md" and not line.startswith(("Yes:", "Checks allowed:")):
                    continue
                r = wait_point_record(line, repo, f".jflow/{run.name}", rel, f"{repo}:{rel}:{digest(line.strip())}")
                records += [r] if r else []
    return records


def github_decisions(nwo: str, owners: list[str] | None = None) -> list[dict]:
    """Applied owner /approve and /reject comments, and writers' jflow notes and accepted lines, on a repo's
    issues and pull requests."""
    allowed = {o.lower() for o in owners} if owners else {nwo.split("/")[0].lower()}
    comments = sorted(gh_paged(f"repos/{nwo}/issues/comments", "per_page=100"),
                      key=lambda c: (c["created_at"], c["id"]))
    by_issue, trust = defaultdict(list), {}
    for c in comments:
        by_issue[int(c["issue_url"].rsplit("/", 1)[1])].append(c)

    def writer(login):
        if login not in trust:
            try:
                perm = gh("api", f"repos/{nwo}/collaborators/{login}/permission", parse_json=True)
                trust[login] = perm.get("permission") in ("admin", "maintain", "write")
            except HqError as e:
                if "HTTP 404" not in str(e):
                    raise
                trust[login] = False
        return trust[login]

    # The gate workflow answers each /approve or /reject once, after it. A reply (compared lowercased) goes to the
    # newest unanswered command its words fit: a command with no reply (before the gate existed, or a failed run) keeps none.
    def answers(reply, actor, cmd, reason):
        said = f": {reason}" if reason else ""
        return {"approved": cmd == "approve" and (reply + " ").startswith(f"approved by @{actor}{said}. "),
                "rejected": cmd == "reject" and (reply + " ").startswith(f"rejected by @{actor}{said}. "),
                "only": f"`/{cmd}`" in reply, "there's": reply.endswith(f"nothing to {cmd}."),
                "say": cmd == "reject" and not reason}.get(reply.split(" ", 1)[0], False)

    refused = set()
    for thread in by_issue.values():
        pending = []
        for d in thread:
            body = (d.get("body") or "").strip()
            m = GATE_CMD_RE.match(body)
            if (d.get("user") or {}).get("login") in WORKFLOW_BOTS:
                fits = [p for p in pending if answers(body.lower(), *p[1:])]
                if fits:
                    pending.remove(fits[-1])
                    if not re.match(r"(approved|rejected) by @", body.lower()):
                        refused.add(fits[-1][0])
            elif m:
                pending.append((d["id"], ((d.get("user") or {}).get("login") or "").lower(),
                                m[1].lower(), m[2].strip().lower()))

    records = []
    for c in comments:
        number, login = int(c["issue_url"].rsplit("/", 1)[1]), (c.get("user") or {}).get("login", "")
        body, base = (c.get("body") or "").replace("\r\n", "\n"), f"{nwo}#{number}/comment/{c['id']}"
        m = GATE_CMD_RE.match(body.strip())
        if m:
            cmd, reason = m[1].lower(), m[2].strip()
            if login.lower() not in allowed or (cmd == "reject" and not reason) or c["id"] in refused:
                continue
            records.append(decision_record(nwo, f"#{number}", "gate", cmd, reason, login,
                                           {"line": body.strip().splitlines()[0]}, c.get("html_url") or base,
                                           c["created_at"], base))
            continue
        if not body.startswith(("<!-- jflow:notes", "<!-- jflow:accepted")) or not login or not writer(login):
            continue
        for line in body.splitlines()[1:]:
            if body.startswith("<!-- jflow:notes") and not line.startswith(("Yes:", "Checks allowed:")):
                continue
            r = wait_point_record(line, nwo, f"#{number}", c.get("html_url") or base,
                                  f"{base}:{digest(line.strip())}", c["created_at"], login)
            records += [r] if r else []
    return records


def record_decisions(root: Path | None, records: list[dict], *, log_path: Path | None = None,
                     cache: dict | None = None, dry_run: bool = False) -> tuple[list[dict], list[dict]]:
    """Route decisions to wider or owner-only local ledger after verifying source/destination visibility and audience."""
    return privacy.route_decisions(sys.modules[__name__], root, records, log_path=log_path, cache=cache, dry_run=dry_run)


def _classify_target(root: Path, target: str, dest: privacy.Scope, cache: dict) -> tuple[str, Path | None, str | None, bool]:
    """Classify one CLI target (owner/name or local path) before any logging, staging, or writing.

    Returns (verdict, resolved_checkout_or_None, nwo_or_None, missing_path).
    """
    h = sys.modules[__name__]
    if REPO_RE.fullmatch(target) and not Path(target).expanduser().exists():
        checkout = root if git_origin(root) == target.casefold() else None
        if not checkout:
            try:
                checkout = find_checkout(root, target)
            except HqError:
                checkout = None
        if checkout is not None:
            _, ok = privacy.verify_checkout_origin(h, checkout, expected_repo=target)
            if not ok:
                return "unknown", checkout, target, False
        src = privacy.resolve_repo_scope(h, target, cache)
        return privacy.classify_flow(h, src, dest, cache), checkout, target, False
    path = Path(target).expanduser().resolve()
    if not path.exists():
        return "missing", path, None, True
    if not path.is_dir():
        return "missing", path, None, True
    if not privacy.verify_target_path_not_inherited(h, path):
        return "unknown", path, None, False
    src = privacy.resolve_checkout_scope(h, path, cache)
    return privacy.classify_flow(h, src, dest, cache), path, src.repo, False


def _preflight_targets(root: Path, targets: list[str], cache: dict) -> tuple[privacy.Scope, list[tuple[str, str, Path | None, str | None, bool]]]:
    """Verify destination and every target visibility/audience before logging, staging, or writing.

    Fails closed (raises HqError) if destination or any existing target has unknown visibility or audience.
    """
    h = sys.modules[__name__]
    dest = privacy.resolve_destination_scope(h, root, cache)
    raw_targets = list(targets or connected_repos(root))
    classified = [(t, *_classify_target(root, t, dest, cache)) for t in raw_targets]
    if any(verdict == "unknown" for _, verdict, _, _, _ in classified):
        raise HqError(privacy.FAIL_CLOSED_MSG)
    if not raw_targets and dest.visibility == "unknown":
        raise HqError(privacy.FAIL_CLOSED_MSG)
    if raw_targets and dest.visibility == "unknown" and any(verdict == "missing" for _, verdict, _, _, _ in classified):
        raise HqError(privacy.FAIL_CLOSED_MSG)
    return dest, classified


def decision_targets(root: Path, targets: list[str]):
    """(label, collect) per target: a path reads its .jflow/ files; owner/name reads the repo's GitHub comments
    and, when it has a local checkout, its .jflow/ files too."""
    owners = instance_owners(root)
    for target in targets or connected_repos(root):
        if REPO_RE.fullmatch(target) and not Path(target).expanduser().exists():
            def collect(nwo=target, owners=owners):
                checkout = root if git_origin(root) == nwo.casefold() else None
                if not checkout:
                    try:
                        checkout = find_checkout(root, nwo)
                    except HqError:  # a repo with no local checkout still has its GitHub decisions read
                        checkout = None
                return [*(file_decisions(checkout, nwo) if checkout else []), *github_decisions(nwo, owners)]
        else:
            def collect(target=target):
                path = Path(target).expanduser().resolve()
                if not path.is_dir():
                    raise HqError(f"{target} is not a directory or an owner/name repo")
                return file_decisions(path, git_origin(path) or path.name)
        yield target, collect


def cmd_decisions(a):
    root = find_root(a.root).resolve()
    if a.decisions_cmd == "read":
        records = privacy.read_authorized_decisions(
            sys.modules[__name__], root, include_private=a.include_private,
            reader=a.actor, audience_repo=a.audience,
        )
        if a.json:
            print(json.dumps(records, indent=2))
            return
        for r in records:
            where = r["repo"] + (r["target"] if r["target"].startswith("#") else f" {r['source']}")
            print(redact(f"{r['at']} {where} {r['decision']} {r['reason']}".rstrip()))
        return
    h = sys.modules[__name__]
    cache: dict = {}
    _, classified = _preflight_targets(root, a.targets, cache)
    owners = instance_owners(root)
    path = root / DECISIONS_LOG
    pub_found, priv_found, failed = {}, {}, False
    restricted_sources = 0
    for target, verdict, checkout, nwo, missing in classified:
        if missing:
            print(redact(f"warning: {target}: {target} is not a directory or an owner/name repo; not synced"),
                  file=sys.stderr)
            failed = True
            continue
        if verdict == "restricted":
            restricted_sources += 1
        try:
            if nwo and REPO_RE.fullmatch(target) and not Path(target).expanduser().exists():
                records = [*(file_decisions(checkout, nwo) if checkout else []), *github_decisions(nwo, owners)]
            else:
                records = file_decisions(checkout, nwo or checkout.name)
        except SWEEP_ERRORS as e:
            if verdict == "restricted":
                print("warning: restricted source sync failed; not synced", file=sys.stderr)
            else:
                print(redact(f"warning: {target}: {getattr(e, 'stderr', '') or e}; not synced"), file=sys.stderr)
            failed = True
            continue
        bucket = priv_found if verdict == "restricted" else pub_found
        for r in records:
            bucket.setdefault(r["id"], r)
    pub_seen = logged_ids(path)
    pub_new = [r for r in pub_found.values() if r["id"] not in pub_seen]
    for r in pub_new:
        where = r["repo"] + (r["target"] if r["target"].startswith("#") else f" {r['source']}")
        print(redact(f"{'would add' if a.dry_run else 'added'} {where} {r['context'].get('line', '')}"))
    if not a.dry_run and pub_new:
        log_decisions(path, pub_new)
    priv_new = []
    if priv_found:
        p_path = privacy.private_decisions_path(h, root, create=False)
        priv_seen = {r["id"] for r in privacy.read_owner_only_jsonl(h, p_path) if isinstance(r.get("id"), str)}
        priv_new = [r for r in priv_found.values() if r["id"] not in priv_seen]
        if not a.dry_run and priv_new:
            p_path = privacy.private_decisions_path(h, root, create=True)
            privacy.append_owner_only_jsonl(h, p_path, priv_new, id_fn=lambda r: r["id"])
    print(f"{'would add' if a.dry_run else 'added'} {len(pub_new)} decisions; {len(pub_found) - len(pub_new)} already logged")
    if a.anonymous_counts and restricted_sources:
        print(f"anonymous counts: {restricted_sources} restricted source(s), "
              f"{'would add' if a.dry_run else 'added'} {len(priv_new)} decision(s), "
              f"{len(priv_found) - len(priv_new)} already logged")
    if failed:
        raise SystemExit(1)


# ---------------------------------------------------------------- board (the hq pipeline project)

BOARD_COLUMNS = [
    ("Review", {"status:review"}),
    ("In Progress", {"in-progress", "status:doing"}),
    ("Ready", {"ready-for-agent", "status:todo"}),
    ("Next", {"next", "status:next"}),
]
LINKED_ISSUE_RE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs?)\s+#(\d+)\b", re.I)


def parse_linked_issues(body: str) -> list[int]:
    """Return deduplicated issue numbers linked via Closes/Fixes/Resolves/Refs #N in a PR body."""
    seen: list[int] = []
    for m in LINKED_ISSUE_RE.finditer(body or ""):
        n = int(m.group(1))
        if n not in seen:
            seen.append(n)
    return seen


def board_fields(labels: list[str], closed: bool, is_pr: bool = False, draft: bool = False,
                 gate_label: str = DEFAULT_GATE_LABEL, gate_column: str = DEFAULT_GATE_COLUMN) -> dict:
    """The project fields an issue or PR should show. Labels and PR state are the source of truth;
    the first match wins: Done, the gate column, Review, In Progress, Ready, Next, then Backlog."""
    pr_column = "In Progress" if draft else "Review" if is_pr else None
    if closed:
        status = "Done"
    elif gate_label in labels or "status:blocked" in labels:
        status = gate_column
    else:
        status = next((col for col, names in BOARD_COLUMNS if names & set(labels) or col == pr_column), "Backlog")
    def pick(prefix):
        return next((label[len(prefix):] for label in labels if label.startswith(prefix)), None)
    return {"Status": status, "Stage": pick("stage:"), "Agent": pick("agent:")}


def gql(query: str, **variables) -> dict:
    args = ["api", "graphql", "-f", f"query={query}"]
    for k, v in variables.items():
        args += ["-F" if isinstance(v, int) else "-f", f"{k}={v}"]
    return gh(*args, parse_json=True)["data"]


def _apply_board_fields(node: dict, content_id: str, fields: dict) -> dict:
    """Add content_id to the project (idempotent) and update its single-select fields."""
    item = gql("mutation($p:ID!,$c:ID!){addProjectV2ItemById(input:{projectId:$p,contentId:$c}){item{id}}}",
               p=node["id"], c=content_id)["addProjectV2ItemById"]["item"]["id"]
    by_name = {f["name"]: f for f in node["fields"]["nodes"] if f}
    for name, value in fields.items():
        field = by_name.get(name)
        if not field:
            if value is not None:  # Stage and Agent are optional fields; only a value to set needs one.
                print(f"warning: project has no '{name}' field", file=sys.stderr)
            continue
        if value is None:
            gql("mutation($p:ID!,$i:ID!,$f:ID!){clearProjectV2ItemFieldValue(input:{projectId:$p,itemId:$i,fieldId:$f}){clientMutationId}}",
                p=node["id"], i=item, f=field["id"])
            continue
        option = next((o["id"] for o in field["options"] if o["name"] == value), None)
        if not option:
            print(f"warning: project field '{name}' has no option '{value}'", file=sys.stderr)
            continue
        gql("""mutation($p:ID!,$i:ID!,$f:ID!,$o:String!){updateProjectV2ItemFieldValue(input:{projectId:$p,itemId:$i,
            fieldId:$f,value:{singleSelectOptionId:$o}}){clientMutationId}}""", p=node["id"], i=item, f=field["id"], o=option)
    return fields


def _pr_closing_issues(repo: str, number: int) -> list[int]:
    """Return same-repo issue numbers linked to a PR via GitHub closingIssuesReferences."""
    owner, name = repo.split("/", 1)
    try:
        data = gql("""query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){
            pullRequest(number:$n){closingIssuesReferences(first:20){nodes{number repository{nameWithOwner}}}}}}""",
                   o=owner, r=name, n=number)
    except HqError:
        return []
    pr = ((data or {}).get("repository") or {}).get("pullRequest") or {}
    nodes = (pr.get("closingIssuesReferences") or {}).get("nodes") or []
    return [n["number"] for n in nodes if n and (n.get("repository") or {}).get("nameWithOwner", "").lower() == repo.lower()]


def _issue_open_pr_state(repo: str, number: int) -> tuple[bool, bool]:
    """Return (has_open_pr, all_draft) for open same-repo PRs linked to issue #number."""
    owner, name = repo.split("/", 1)
    try:
        data = gql("""query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){
            issue(number:$n){closedByPullRequestsReferences(first:20,includeClosedPrs:false){
                nodes{state isDraft repository{nameWithOwner}}}}}}""",
                   o=owner, r=name, n=number)
    except HqError:
        return False, False
    issue = ((data or {}).get("repository") or {}).get("issue") or {}
    nodes = (issue.get("closedByPullRequestsReferences") or {}).get("nodes") or []
    open_prs = [
        n for n in nodes
        if n and (n.get("state") or "").upper() == "OPEN"
        and (n.get("repository") or {}).get("nameWithOwner", "").lower() == repo.lower()
    ]
    if not open_prs:
        return False, False
    return True, all(bool(n.get("isDraft")) for n in open_prs)


def sync_board(project: str, repo: str, number: int, gate_label: str = DEFAULT_GATE_LABEL,
               gate_column: str = DEFAULT_GATE_COLUMN, skip_labels: set[str] | None = None) -> dict:
    """Add the issue (or standalone PR) to the project and set its fields from labels and PR state.
    When a PR links to one or more issues (Closes/Fixes/Resolves/Refs #N), moves those issue cards
    instead of adding a duplicate PR card. Issues carrying any label in skip_labels are ignored."""
    skip = set(skip_labels or ())
    issue = gh("api", f"repos/{repo}/issues/{number}", parse_json=True)
    is_pr = "pull_request" in issue
    if not is_pr:
        matched = sorted(skip & {label["name"] for label in issue["labels"]})
        if matched:
            return {"skipped": matched}
    owner, num = project.split("/")
    node = gql("""query($o:String!,$n:Int!){repositoryOwner(login:$o){... on ProjectV2Owner{projectV2(number:$n){
        id fields(first:50){nodes{... on ProjectV2SingleSelectField{id name options{id name}}}}}}}}""",
               o=owner, n=int(num))["repositoryOwner"]["projectV2"]
    if is_pr:
        pr = gh("api", f"repos/{repo}/pulls/{number}", parse_json=True)
        linked = list(dict.fromkeys(parse_linked_issues(pr.get("body") or "") + _pr_closing_issues(repo, number)))
        if linked:
            pr_open = pr.get("state") == "open"
            pr_draft = bool(pr.get("draft"))
            synced = {}
            for issue_num in linked:
                target = gh("api", f"repos/{repo}/issues/{issue_num}", parse_json=True)
                target_labels = [label["name"] for label in target["labels"]]
                matched = sorted(skip & set(target_labels))
                if matched:
                    synced[f"#{issue_num}"] = {"skipped": matched}
                    continue
                target_closed = target["state"] == "closed"
                if pr_open:
                    has_open_pr, draft = True, pr_draft
                elif not target_closed:
                    has_open_pr, draft = _issue_open_pr_state(repo, issue_num)
                else:
                    has_open_pr, draft = False, False
                fields = board_fields(target_labels, target_closed,
                                      is_pr=has_open_pr, draft=draft,
                                      gate_label=gate_label, gate_column=gate_column)
                synced[f"#{issue_num}"] = _apply_board_fields(node, target["node_id"], fields)
            return synced
        fields = board_fields([label["name"] for label in issue["labels"]], issue["state"] == "closed",
                              True, bool(pr.get("draft")), gate_label, gate_column)
        return _apply_board_fields(node, pr["node_id"], fields)
    issue_closed = issue["state"] == "closed"
    has_open_pr, draft = (False, False) if issue_closed else _issue_open_pr_state(repo, number)
    fields = board_fields([label["name"] for label in issue["labels"]], issue_closed,
                          has_open_pr, draft, gate_label, gate_column)
    return _apply_board_fields(node, issue["node_id"], fields)


# ---------------------------------------------------------------- j-skills (pinned upstream + hq overlays)

INSTALL_MARKER = ".hq-installed.json"


def load_pin(root: Path) -> dict:
    path = root / "skills" / "j-skills.yml"
    if not path.is_file():
        raise HqError("no skills/j-skills.yml in this instance")
    return parse_yaml(path.read_text(encoding="utf-8")) or {}


def overlay_files(root: Path) -> list[Path]:
    return sorted((root / "overlays" / "j-skills").glob("*/*.md"))


def check_skills(root: Path) -> list[str]:
    pin = load_pin(root)
    errors = [f"skills/j-skills.yml: missing '{key}'" for key in ("repo", "version", "ref", "skills") if not pin.get(key)]
    if not re.fullmatch(r"[0-9a-f]{40}", str(pin.get("ref") or "")):
        errors.append("skills/j-skills.yml: ref must be a full 40-character commit SHA, so the pin can't move")
    adopted = set(pin.get("skills") or [])
    upstream_re = re.compile(rf"^(none|wanted|https://github\.com/{re.escape(str(pin.get('repo') or ''))}/pull/\d+)$")
    for path in overlay_files(root):
        rel = path.relative_to(root)
        try:
            fm, body = split_front_matter(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            errors.append(f"{rel}: invalid front matter: {str(e).splitlines()[0]}")
            continue
        fm = fm or {}
        if path.parent.name not in adopted:
            errors.append(f"{rel}: '{path.parent.name}' is not one of the skills in skills/j-skills.yml")
        if not upstream_re.match(str(fm.get("upstream") or "")):
            errors.append(f"{rel}: upstream must be none, wanted, or a pull request URL on {pin.get('repo')}")
        if not fm.get("why"):
            errors.append(f"{rel}: missing 'why'")
        if not body.strip():
            errors.append(f"{rel}: empty overlay")
    return errors


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout
    except subprocess.CalledProcessError as e:
        raise HqError(f"git {' '.join(args[:3])} failed: {e.stderr.strip()}") from e


def _installed_repo(marker: Path) -> str | None:
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data.get("repo") if isinstance(data, dict) else None


def install_skills(root: Path, dest: Path, cache: Path, url: str | None = None) -> list[str]:
    """Copy the pinned j-skills into dest/<name>, each SKILL.md followed by hq's overlays for it."""
    pin = load_pin(root)
    url = url or f"https://github.com/{pin['repo']}.git"
    if not (cache / ".git").exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "--quiet", url, str(cache))
    git("-C", str(cache), "fetch", "--quiet", url)
    git("-C", str(cache), "-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", pin["ref"])
    overlays = defaultdict(list)
    for path in overlay_files(root):
        overlays[path.parent.name].append(path)
    dest.mkdir(parents=True, exist_ok=True)
    for name in pin["skills"]:
        src = cache / ".github" / "skills" / name
        if not (src / "SKILL.md").exists():
            raise HqError(f"{pin['repo']} {pin['version']} has no skill '{name}'")
        target = dest / name
        if target.is_symlink() or (target.exists() and not (target / INSTALL_MARKER).exists()):
            raise HqError(f"{target} wasn't installed by hq (it may be your own j-skills install); "
                          "refusing to replace it, pick another --dest")
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(src, target)
        bodies = [split_front_matter(p.read_text(encoding="utf-8"))[1].strip() for p in overlays[name]]
        if bodies:
            skill = target / "SKILL.md"
            skill.write_text(
                skill.read_text(encoding="utf-8").rstrip("\n")
                + f"\n\n## hq overlay\n\nAdded by `hq skills install` from hq's `overlays/j-skills/{name}/`. "
                "Where these rules and the text above disagree, these win.\n\n" + "\n\n".join(bodies) + "\n",
                encoding="utf-8")
        (target / INSTALL_MARKER).write_text(json.dumps(
            {"repo": pin["repo"], "version": pin["version"], "ref": pin["ref"],
             "overlays": [p.name for p in overlays[name]]}, indent=2) + "\n", encoding="utf-8")
    for old in dest.iterdir():  # retire skills an earlier pin installed, never a folder of the user's own
        marker = old / INSTALL_MARKER
        if (old.name not in pin["skills"] and old.is_dir() and not old.is_symlink()
                and marker.is_file() and _installed_repo(marker) == pin["repo"]):
            shutil.rmtree(old)
    return list(pin["skills"])


# ---------------------------------------------------------------- connected repos

TARGET_RE = re.compile(r"^(?:https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)|([\w.-]+(?:/[\w.-]+)?)#(\d+))/?$")
ORIGIN_RE = re.compile(r"github\.com[:/]+([\w.-]+/[\w.-]+?)(?:\.git)?/?$")
STEERING_DOCS = ("AGENTS.md", "PRODUCT.md", "DESIGN.md", "DECISIONS.md")
SKILL_DIRS = ("~/.claude/skills", "~/.agents/skills", "~/.codex/skills")


def connected_repos(root: Path) -> list[str]:
    """The connected owner/name repos: hq.yml `repos`, none when it is omitted."""
    if present(root / "hq.yml"):
        errors = check_instance(root)
        if errors:
            raise HqError("\n".join(errors))
    return load_instance(root).get("repos", [])


def resolve_target(root: Path, target: str, repos: list[str] | None = None) -> tuple[str, int]:
    """`owner/name#N`, `name#N` or an issue URL → (owner/name of a connected repo, N)."""
    m = TARGET_RE.match(target.strip())
    if not m:
        raise HqError(f"can't parse target '{target}'; use owner/repo#N, repo#N or an issue URL")
    name, number = m.group(1) or m.group(3), int(m.group(2) or m.group(4))
    return pick_repo(connected_repos(root) if repos is None else repos, name, f"#{number}"), number


def main_checkout(path: Path) -> Path:
    """The main checkout of a linked worktree, else the path itself. A non-git folder never reaches a parent repo."""
    path = resolved(path)
    if os.path.isfile(path / ".git"):
        common = hosts.git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
        main = resolved(Path(common).parent) if common else None
        if main and main != path and os.path.isdir(main / ".git"):
            return main
    return path


def checkout_map(mapping: Path) -> dict[str, str]:
    """A factory's .hq/repos.yml, {} when it has none: owner/repo to a local path, each repo once."""
    data = read_map(mapping) or {}
    if not all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in data.items()) \
            or len({k.casefold() for k in data}) != len(data):
        raise HqError(f"{mapping}: must map each owner/repo once to a local path")
    return data


def checkout_maps(root: Path) -> tuple[list[Path], list[tuple[Path, Path, dict[str, str]]]]:
    """(the factory's checkout and its main one, each with its .hq/repos.yml and what that maps)."""
    bases = list(dict.fromkeys([root, main_checkout(root)]))
    return bases, [(b, b / ".hq" / "repos.yml", checkout_map(b / ".hq" / "repos.yml")) for b in bases]


def find_checkout(root: Path, repo: str) -> Path:
    """The repo's local checkout: the .hq/repos.yml maps first, then a sibling whose git origin is the
    repo. A linked worktree of the instance also uses its main worktree's map and siblings. Never clones. A sibling
    that cannot be read is passed over, and named when no other one matches."""
    root = root.resolve()
    bases, maps = checkout_maps(root)
    for base, mapping, data in maps:
        for key, value in data.items():
            if str(key).casefold() == repo.casefold():
                path = base / Path(str(value)).expanduser()
                if not os.path.exists(path / ".git"):
                    raise HqError(f"{mapping} maps {repo} to {path}, which is not a git checkout")
                origin = git_origin(resolved(path))
                if origin is not None and origin != repo.casefold():
                    raise HqError(f"{mapping} maps {repo} to a checkout with a mismatched origin")
                return resolved(path)
    unreadable = []
    for base in bases:
        for sibling in sorted(base.parent.iterdir()):
            if not os.path.isdir(sibling / ".git"):  # a linked worktree has a .git file; only main checkouts count
                if os.path.isdir(sibling) and not os.access(sibling, os.X_OK):
                    unreadable.append(sibling.name)
                continue
            origin = subprocess.run(["git", "-C", str(sibling), "remote", "get-url", "origin"],
                                    capture_output=True, text=True).stdout.strip()
            m = ORIGIN_RE.search(origin)
            if m and m.group(1).casefold() == repo.casefold():
                return sibling
    home = bases[-1]
    unread = f" ({', '.join(unreadable)} cannot be read, so hq did not look there)" if unreadable else ""
    raise HqError(f"no local checkout of {repo} beside {home}{unread}. Clone it with\n"
                  f"  git clone https://github.com/{repo}.git {home.parent / repo.split('/')[1]}\n"
                  f"or map an existing checkout in {home / '.hq' / 'repos.yml'}:\n  {repo}: /path/to/checkout")


def find_instance(path: Path, explicit: str | None = None) -> dict:
    """The instance that owns the git repo at `path`: --root, $HQ_ROOT, the repo's `git config hq.root`,
    the repo and its parents, then folders with hq.yml beside the repo's main checkout. The owner is
    the repo itself or an instance whose hq.yml `repos` lists the repo's origin."""
    def git_out(*args):
        return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True).stdout.strip()

    top = git_out("rev-parse", "--show-toplevel")
    if not top:
        raise HqError(f"{path} is not inside a git repo")
    top = Path(top).resolve()
    main = Path(git_out("rev-parse", "--path-format=absolute", "--git-common-dir")).parent.resolve()
    m = ORIGIN_RE.search(git_out("remote", "get-url", "origin"))
    repo = m.group(1) if m else None
    label = repo or str(top)

    def owns(root: Path) -> bool:
        return root in (top, main) or (bool(repo) and repo.casefold() in (r.casefold() for r in connected_repos(root)))

    def result(root: Path) -> dict:
        return {"root": str(root), "name": load_instance(root).get("name") or root.name,
                "repo": repo, "brain": configured_brain(root)}

    # --root and $HQ_ROOT are relative to the cwd, as for every hq command; hq.root to the repo that sets it.
    for name, value, base in (("--root", explicit, Path.cwd()), ("HQ_ROOT", os.environ.get("HQ_ROOT"), Path.cwd()),
                              ("git config hq.root", git_out("config", "--get", "hq.root"), top)):
        if value:
            root = (base / Path(value).expanduser()).resolve()
            if not is_instance(root):
                raise HqError(f"no hq instance found at {name} {value} (no hq.yml)")
            if not owns(root):
                raise HqError(f"{label} is not connected to the hq instance at {root} ({name}); "
                              f"add it to that instance's hq.yml repos")
            return result(root)
    seen = []

    def searched(root: Path) -> bool:
        """An instance found by the search owns the repo; a broken hq.yml owns nothing and does not stop it."""
        seen.append(str(root))
        try:
            return owns(root)
        except HqError:
            seen[-1] += " (invalid hq.yml)"
            return False

    for p in [top, *top.parents]:
        if is_instance(p) and searched(p):
            return result(p)
    siblings = {s.resolve() for s in main.parent.iterdir() if os.path.isfile(s / "hq.yml")} - {main}
    hits = [s for s in sorted(siblings) if searched(s)]
    if len(hits) > 1:
        raise AmbiguousInstance(f"{label} is listed by more than one hq instance: {', '.join(map(str, hits))}; "
                      f"pick one with `git config hq.root <path>` in the repo or set HQ_ROOT")
    if hits:
        return result(hits[0])
    where = f"; checked {', '.join(map(str, seen))}" if seen else ""
    raise HqError(f"{label} is not connected to any hq instance{where}. Add it to an instance's hq.yml "
                  f"repos, or point at one with `git config hq.root <path>` or HQ_ROOT")


def state_home() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "hq"


def worktree_home() -> Path:
    """Where hq puts run worktrees: outside every repo, so no parent folder's AGENTS.md reaches the run."""
    return state_home() / "worktrees"


def write_runtime_config(path: Path, config: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path


def _link_web_node_modules(checkout: Path, worktree: Path) -> None:
    """Symlink `<checkout>/web/node_modules` into `<worktree>/web/node_modules` when safe and git-ignored."""
    source = checkout.resolve() / "web" / "node_modules"
    web_dir = worktree / "web"
    target = web_dir / "node_modules"
    if not source.is_dir() or not web_dir.is_dir() or target.exists() or target.is_symlink():
        return
    ignored = subprocess.run(["git", "-C", str(worktree), "check-ignore", "-q", "web/node_modules"],
                             capture_output=True)
    if ignored.returncode == 0:
        target.symlink_to(source, target_is_directory=True)


def jflow_worktree(checkout: Path, repo: str, number: int, create: bool = True) -> tuple[Path, bool]:
    """(path, created) of the linked worktree on branch jflow/N. Reuses the one git already has; else
    adds one from the local or origin jflow/N branch, or a new branch from the default branch.
    Never switches or touches the main checkout."""
    branch = f"jflow/{number}"
    if create:
        git("-C", str(checkout), "worktree", "prune")
    entries = [dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
               for block in git("-C", str(checkout), "worktree", "list", "--porcelain").strip().split("\n\n")]
    for i, entry in enumerate(entries):
        if entry.get("branch") == f"refs/heads/{branch}":
            if i == 0 and create:
                raise HqError(f"{branch} is checked out in the main checkout {entry['worktree']}; "
                              "switch that checkout to another branch so hq can run it in a worktree")
            wt = Path(entry["worktree"])
            if create:
                _link_web_node_modules(checkout, wt)
            return wt, False
    dest = worktree_home() / repo / str(number)
    if not create:
        return dest, False
    if dest.exists():
        raise HqError(f"{dest} exists but is not the {branch} worktree of {checkout}; move it away and rerun")
    def has(ref):
        return subprocess.run(["git", "-C", str(checkout), "rev-parse", "--verify", "--quiet", ref],
                              capture_output=True).returncode == 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    if has(f"refs/heads/{branch}") or has(f"refs/remotes/origin/{branch}"):
        git("-C", str(checkout), "worktree", "add", "--quiet", str(dest), branch)
    else:
        start = next(r for r in ("refs/remotes/origin/HEAD", "refs/heads/main", "refs/heads/master", "HEAD") if has(r))
        git("-C", str(checkout), "worktree", "add", "--quiet", "-b", branch, str(dest), start)
    _link_web_node_modules(checkout, dest)
    return dest, True


def target_context(root: Path, target: str, hq: str | None = None) -> dict:
    repo, number = resolve_target(root, target)
    checkout = find_checkout(root, repo)
    hq_ctx = org.context(sys.modules[__name__], org.enforce(sys.modules[__name__], root, hq))
    roster = load_valid_roster(root)
    worktree, _ = jflow_worktree(checkout, repo, number, create=False)
    jflow_cfg = None
    if roster is not None:
        tag = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:12]
        path = state_home() / "configs" / tag / f"{repo.lower()}.json"
        jflow_cfg = str(write_runtime_config(path, runtime_jflow_config(roster, repo, root)))
    def docs(base):
        return {name: str(base / name) if (base / name).is_file() else None for name in STEERING_DOCS}
    return {"repo": repo, "issue": number, "issue_url": f"https://github.com/{repo}/issues/{number}",
            "checkout": str(checkout), "jflow_repo": str(checkout), "jflow_config": jflow_cfg,
            "branch": f"jflow/{number}", "worktree": str(worktree), "instance": str(root.resolve()),
            "docs": {"instance": docs(root.resolve()), "target": docs(checkout)}, "hq": hq_ctx}


def find_conductor(explicit: str | None) -> Path:
    given = explicit or os.environ.get("HQ_CONDUCTOR")
    candidates = [Path(given)] if given else [Path(d).expanduser() / "conductor" / "scripts" / "conductor.py"
                                               for d in SKILL_DIRS]
    for path in candidates:
        if path.is_file():
            return path.resolve()
    raise HqError(f"conductor.py not found at {', '.join(map(str, candidates))}; pass --conductor or set HQ_CONDUCTOR")


# ---------------------------------------------------------------- commands

def cmd_repos(a):
    for repo in connected_repos(find_root(a.root)):
        print(repo)


def cmd_instance(a):
    found = find_instance(Path(a.repo or "."), a.root)
    print(json.dumps(found, indent=2) if a.json else found["root"])


def cmd_context(a):
    ctx = target_context(find_root(a.root), a.target, a.hq)
    if a.json:
        print(json.dumps(ctx, indent=2))
        return
    for key in ("repo", "issue_url", "checkout", "jflow_repo", "jflow_config", "branch", "worktree"):
        print(f"{key}: {ctx[key] or '(none)'}")
    for side in ("instance", "target"):
        for name, path in ctx["docs"][side].items():
            print(f"{side} {name}: {path or '(none)'}")
    hq = ctx["hq"]  # the HQ's steering docs: read them with the instance's, and change them only in the HQ repo
    print(f"hq: {hq['path'] if hq else '(none)'}")
    for name, path in (hq or {}).get("docs", {}).items():
        print(f"hq {name}: {path}")


CONDUCTOR_EVENTS = "conductor-events.jsonl"


def _run_conductor_events(args: list[str], env: dict[str, str] | None, events_path: Path) -> int:
    """Run conductor with `--events json`, writing redacted live events to `events_path` and deleting it on exit."""
    raw_tid = (os.environ.get("T3CODE_THREAD_ID") or "").strip()
    t3_thread_id = redact(raw_tid) if raw_tid else None
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, text=True, bufsize=1, env=env)
    prev_handlers: dict[int, object] = {}

    def forward(signum, _frame):
        if proc.poll() is None:
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.send_signal(signum)

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(ValueError, OSError):
            prev_handlers[sig] = signal.signal(sig, forward)

    events_file = None
    events_id: tuple[int, int] | None = None
    try:
        with contextlib.ExitStack() as stack:
            assert proc.stdout is not None
            for raw in proc.stdout:
                parsed = None
                stripped = raw.strip()
                if stripped.startswith("{"):
                    with contextlib.suppress(ValueError):
                        obj = json.loads(stripped)
                        if isinstance(obj, dict) and isinstance(obj.get("event"), str):
                            parsed = obj
                if parsed is None:
                    sys.stdout.write(raw)
                    sys.stdout.flush()
                    continue
                if events_file is None:
                    events_path.parent.mkdir(parents=True, exist_ok=True)
                    # Replace atomically via a temp file so any leftover file holds its inode until the new
                    # file is allocated, preventing inode reuse on filesystems such as ext4.
                    events_file = stack.enter_context(tempfile.NamedTemporaryFile(
                        mode="w", encoding="utf-8", dir=events_path.parent,
                        prefix=f".{events_path.name}.", suffix=".tmp", delete=False,
                    ))
                    tmp_path = Path(events_file.name)
                    try:
                        st = os.fstat(events_file.fileno())
                        os.replace(tmp_path, events_path)
                    except BaseException:
                        with contextlib.suppress(OSError):
                            tmp_path.unlink()
                        raise
                    events_id = (st.st_dev, st.st_ino)
                record = redact_data(parsed)
                record["pid"] = proc.pid
                if t3_thread_id:
                    record["t3_thread_id"] = t3_thread_id
                events_file.write(json.dumps(record, ensure_ascii=False) + "\n")
                events_file.flush()
            rc = proc.wait()
    finally:
        if events_id is not None:
            with contextlib.suppress(OSError):
                st = os.stat(events_path)
                if (st.st_dev, st.st_ino) == events_id:
                    events_path.unlink()
        for sig, prev in prev_handlers.items():
            with contextlib.suppress(ValueError, OSError):
                signal.signal(sig, prev)
    return (128 + (-rc)) if rc < 0 else rc


def cmd_conduct(a):
    root = find_root(a.root)
    repo, number = resolve_target(root, a.target)
    checkout = find_checkout(root, repo)
    h = sys.modules[__name__]
    hq = org.enforce(h, root, a.hq, a.zero_human_merge)  # before anything starts
    roster = load_valid_roster(root)
    if getattr(a, "dry_run", False):
        existing_wt = compat._existing_worktree(h, checkout, number)
        pinned_cfg = policy.pinned_jflow_config_for_worktree(h, existing_wt, number)
        ev = policy.evaluate_launch(
            h, root, repo=repo, number=number, checkout=checkout, worktree=existing_wt,
            explicit_hq=a.hq, hq=hq, explicit_conductor=a.conductor, explicit_config=a.config,
            explicit_jflow=a.jflow, jflow_config_override=pinned_cfg, roster=roster,
            need_hq_checkout=True, apply_saved_ceiling=existing_wt is not None, answer=a.answer,
        )
        if getattr(a, "json", False):
            print(json.dumps(ev, indent=2))
        else:
            print(policy.format_evaluation_text(ev))
        if not ev["allowed"]:
            raise SystemExit(1)
        return
    org.enforce_labels(h, hq, repo, number)  # after the flag, which needs no GitHub
    reason = (a.reason or "").strip()
    if a.answer is not None and a.answer.strip().lower() not in YES_ANSWERS and not reason:
        raise HqError(f"--answer {a.answer} needs --reason: any answer but yes is recorded with why")
    if a.answer is not None:
        cache: dict = {}
        dest = privacy.resolve_destination_scope(h, root, cache)
        src = privacy.resolve_repo_scope(h, repo, cache)
        if privacy.classify_flow(h, src, dest, cache) == "unknown":
            raise HqError(privacy.FAIL_CLOSED_MSG)
    with worktrees.hold_conduct_lock(checkout, number):
        launch = compat.prepare_launch(
            h, root, repo, number, checkout,
            explicit_conductor=a.conductor, explicit_jflow=a.jflow, explicit_config=a.config,
            explicit_hq=a.hq, lane=a.lane, zero_human_merge=a.zero_human_merge,
            roster=roster, hq=hq, answer=a.answer,
        )
        worktree, created = launch["worktree"], launch["created"]
        conductor, jflow_script = launch["conductor"], launch["jflow"]
        pin, extra, env = launch["pin"], launch["extra"], launch["env"]
        for warn in launch.get("policy_warnings") or []:
            print(f"hq: warning: {warn}", file=sys.stderr)
        worktrees.prune_best_effort(h, root, [repo], exclude={(repo, number)}, prefix="hq")
        clog = conductor_log(worktree, number)
        seen = len(read_jsonl(clog)) if clog.is_file() else 0
        org.write_context(h, root, clog.parent, org.context(h, hq))
        print(f"hq: {'created' if created else 'reusing'} worktree {worktree} on jflow/{number}", file=sys.stderr)
        args = [sys.executable, str(conductor), f"https://github.com/{repo}/issues/{number}", "--repo", str(worktree),
                "--events", "json"]
        if a.config is not None:
            args += ["--config", a.config]
        args += ["--jflow", str(jflow_script)]
        if launch.get("policy_file"):
            args += ["--policy", launch["policy_file"]]
        if a.answer is not None:
            args += ["--answer", a.answer]
        args += extra
        if pin:
            print(f"hq: trial {pin['trial_id']}: the {pin['arm']} builds ({pin['reason']})", file=sys.stderr)
        # Steps run sandboxed, where `hq brain recall` can only read the indexes, so bring them up to date first:
        # the factory brain's and the run worktree's of the target repo, no sibling's (#282).
        error = warm_brains(BrainLayers(argparse.Namespace(brain=None, brain_script=None), root, repo, Path(worktree).resolve()))
        if error:
            print(f"hq: brain indexes not warmed, so recall reads them as they are: {error}", file=sys.stderr)
        # The run's vault names, read from trusted config now; conductor gets only the record's id (#284).
        env = {**env, **vault.start_run(h, root, hq, repo, worktree)}
        child_env = {**os.environ, **env}
        if launch["resumed"] and launch["record"]["jflow_config"]["path"] is None:
            child_env.pop("JFLOW_CONFIG", None)
        sys.stdout.flush()
        code = 1
        try:
            code = _run_conductor_events(args, child_env, clog.parent / CONDUCTOR_EVENTS)
        finally:
            compat.mark_exit(clog.parent, code)
            vault.end_run(h, env)
        if a.answer is not None:
            log_answer(root, repo, number, a.answer, reason, read_jsonl(clog)[seen:] if clog.is_file() else [], code,
                       "hq conduct")
    raise SystemExit(code)



def cmd_wake(a):
    wake.cmd_wake(sys.modules[__name__], a)


def cmd_worktrees(a):
    worktrees.cmd_worktrees(sys.modules[__name__], a)


def cmd_web(a):
    import hq_web  # only hq web loads the server

    hq_web.serve(sys.modules[__name__], a)


def cmd_t3(a):
    """`hq t3 login` and `hq t3 logout`: the OAuth sign-in hq web uses for T3 Code's MCP endpoint."""
    from urllib.parse import urlsplit

    from hq_web import chat, t3, t3_auth

    h = sys.modules[__name__]
    found = t3.settings(h, a.url, chat.read_factories_config(h))
    if not found:
        raise HqError("name T3 Code's MCP endpoint: --url, $HQ_T3_URL or t3.url in ~/.config/hq/factories.yml")
    url, host = found["url"], urlsplit(found["url"]).netloc
    try:
        if a.t3_cmd == "login":
            t3_auth.cli_login(url, not a.no_open, sys.stdout)
            print(f"hq is signed in to T3 Code at {host}; the tokens are in {t3_auth.auth_file()}")
            return
        done = t3_auth.logout(url)
    except t3_auth.AuthError as e:
        raise HqError(str(e)) from None
    if not done["signed_out"]:
        print(f"hq was not signed in to T3 Code at {host}")
        return
    print(f"hq signed out of T3 Code at {host}" + ("; T3 Code revoked the tokens" if done["revoked"] else ""))
    if done["warning"]:
        print(f"hq t3 logout: {done['warning']}", file=sys.stderr)

def conductor_log(worktree: Path, number: int) -> Path:
    """conductor's own log for an issue: it runs in GitHub mode, so the log sits in the worktree's git dir."""
    return Path(git("-C", str(worktree), "rev-parse", "--absolute-git-dir").strip()) / "jflow" / str(number) / \
        "conductor.jsonl"


def log_answer(root: Path, repo: str, number: int, answer: str, reason: str, new: list[dict], code: int,
               source: str) -> list[dict]:
    """Log the answers conductor took in one run, routed by verified source and destination visibility/audience."""
    taken = conductor_decisions(new, answer)
    if not new and code in (0, 2):  # a conductor that keeps no log: 0 or 2 means it took the answer
        yes = answer.strip().lower() in YES_ANSWERS
        taken = [("approve" if yes else "reject" if code == 2 else "answer", {"answer": answer, "exit_code": code})]
    user = os.environ.get("USER") or os.environ.get("USERNAME") or ""
    records = [decision_record(repo, f"#{number}", "answer", decision, reason, user, context, source)
               for decision, context in taken]
    wider, priv = record_decisions(root, records)
    return [*wider, *priv]


def cmd_route(a):
    root = find_root(a.root)
    if a.suggest:
        h = sys.modules[__name__]
        repo = pick_repo(connected_repos(root), a.repo) if getattr(a, "repo", None) else None
        org.enforce(h, root, a.hq)  # an HQ with jev: false stops Jev before it is asked
        if present(root / "hq.yml"):
            policy.enforce_jev(h, root, repo=repo, explicit_hq=a.hq)
        body = read_text_arg(a.body_file)
        result = suggest_route(root, a.title or "", body)
        print(json.dumps(result, indent=2))
        if not result["decided"]:
            print(f"hq: Jev is not confident; pick a lane yourself (default_lane is {result['default_lane']})",
                  file=sys.stderr)
            raise SystemExit(3)
        return
    routing = load_routing(root)
    types = routing["task_types"]
    if a.list or not a.type:
        for k, t in types.items():
            print(f"{k:12} {t['label']}")
        return
    if a.type not in types:
        raise HqError(f"unknown task type '{a.type}'; see `hq route --list`")
    t = types[a.type]
    print(json.dumps({"type": a.type, **t}, indent=2))


def cmd_docs(a):
    root = find_root(a.root)
    old, new = render_team(root)
    if a.check:
        if old != new:
            raise HqError("TEAM.md generated tables are out of date; run `hq docs`")
        print("TEAM.md generated tables are up to date")
    elif old != new:
        (root / "TEAM.md").write_text(new, encoding="utf-8")
        print("TEAM.md generated tables updated")
    else:
        print("TEAM.md generated tables already up to date")


def check_root(root: Path, what: str, hq: str | None = None) -> tuple[list[str], list[str]]:
    """`hq check <what>` on an instance root, without printing: (errors, warnings). `all` is every check, which
    hq web also runs on a proposed config before it writes it, and names each broken file instead of stopping there."""
    with reporting() if what == "all" else contextlib.nullcontext():
        return run_checks(root, what, hq)


def run_checks(root: Path, what: str, hq: str | None) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    if what == "all" and present(root / "hq.yml"):
        errors += check_instance(root, lanes=True)
        errors += check_codeowners(root)
    if what == "all":
        e, w = check_hq(root, hq)
        errors += e
        warnings += w
        errors += check_secrets(root, [root / "hq.yml", root / DECISIONS_LOG, *sorted(root.glob(".jflow/*/run.jsonl"))])
        errors += check_decisions(root)
        errors += check_trials(root)
        errors += check_improvements(root)
        errors += check_prices(root)
    if what == "seats" or (what == "all" and present(root / "roster.yml")):
        e, w = check_roster(root)
        errors += e or check_own_seats(root)
        warnings += w
    elif what == "all":
        errors += check_secrets(root, seat_files(root))
    if what == "all" and any((root / "projects").glob("*/project.yml")):
        errors.append("projects/ is no longer used; list the connected repos as owner/name under hq.yml repos "
                      "and delete projects/")
    if what == "all" and (root / "learnings").is_dir():
        errors.append("learnings/ is no longer used; lessons live in hq-brain wiki/lessons/ (`hq learn`), "
                      "so move them there and delete learnings/")
    if what in ("knowledge", "all"):
        errors += check_knowledge(root)
    if what in ("routing", "all"):
        e, w = check_routing(root, optional=what == "all")
        errors += e
        warnings += w
        if not e and (root / "routing.yml").exists() and (root / "TEAM.md").exists():  # TEAM.md renders from a routing.yml that passed
            old, new = render_team(root)
            if old != new:
                errors.append("TEAM.md generated tables are out of date; run `hq docs`")
    if what == "skills" or (what == "all" and (root / "skills" / "j-skills.yml").exists()):
        errors += check_skills(root)
    if what in ("benchmarks", "all"):
        errors += check_benchmarks(root)
    if what == "web" or (what == "all" and web_parity.is_engine(root)):  # only the engine source has hq web's code
        try:
            errors += web_parity.parity(root)
        except web_parity.ParityError as e:
            errors.append(str(e))
    if what == "all":
        for r in sorted((root / "rubrics").glob("*.md")):
            try:
                load_rubric(root, r.stem)
            except HqError as e:  # noqa: PERF203 - each rubric's error is collected, so the try stays per rubric
                errors.append(str(e))
    return errors, warnings


def check_hq(root: Path, explicit: str | None = None) -> tuple[list[str], list[str]]:
    """`hq check all`'s HQ part: the host's factories.yml, then, when this host has the factory's HQ checked out,
    every HQ rule. A factory that declares hq: without a local HQ checkout passes on syntax alone. A retired
    factories.yml `factories:` is a warning here, since it names other factories, not this one."""
    try:
        host = org.read_host(sys.modules[__name__], retired=("brains",))
        warnings = [f"{factories_file()}: `factories:` is retired (#283): {org.RETIRED_HOST_KEYS['factories']}"
                    ] if "factories" in host else []
        if present(root / "hq.yml") and not check_instance(root):
            org.enforce(sys.modules[__name__], root, explicit, need_checkout=False, host=host)
    except HqError as e:
        return str(e).splitlines(), []
    return [], warnings


def cmd_check(a):
    if a.base and a.what != "web":
        raise HqError("--base goes with `hq check web` only")
    if a.what != "readiness" and any(getattr(a, k, None) for k in ("repo", "profile", "issue", "json")):
        raise HqError("--repo, --profile, --issue and --json go with `hq check readiness` only")
    if a.what == "readiness":
        with reporting():
            report = readiness.evaluate_readiness(
                sys.modules[__name__],
                find_root(a.root),
                repo=a.repo,
                profile=a.profile or "supervised",
                issue=a.issue,
                explicit_hq=a.hq,
            )
        if a.json:
            print(json.dumps(report, indent=2))
        else:
            print(readiness.format_readiness(sys.modules[__name__], report))
        if not report["ok"]:
            raise SystemExit(1)
        return
    if a.what == "pr":
        body = read_text_arg(a.body_file)
        files = Path(a.changed_files).read_text().split() if a.changed_files else []
        labels = [label for label in (a.labels or "").split(",") if label]
        errors = check_pr_body(body, files, labels, a.auto_screenshots)
    elif a.what == "issue":
        errors = check_issue_body(read_text_arg(a.body_file))
    else:
        with reporting() if a.what == "all" else contextlib.nullcontext():
            root = find_root(a.root)
        errors, warnings = check_root(root, a.what, a.hq)
        for w in warnings:
            print(redact(f"warning: {w}"))
    if errors:
        print(redact("\n".join(errors)))
        raise SystemExit(1)
    if a.what == "web" and a.base:
        try:
            items = web_parity.drift(root, a.base)
        except web_parity.ParityError as e:
            print(redact(str(e)))
            raise SystemExit(1) from None
        if items:
            print(redact(web_parity.backlog_issue(a.base, items)))
            raise SystemExit(2)
    print(f"{a.what} check passed")


def cmd_seats(a):
    root = find_root(a.root)
    errors, _ = check_roster(root)
    if errors:
        raise HqError("roster.yml is not valid; fix it first (`hq check seats`):\n" + "\n".join(errors))
    roster, repos, own = load_roster(root), connected_repos(root), own_repo(root)
    if a.repo:
        repos = [r for r in repos if r.casefold() == a.repo.casefold()]
        if not repos:
            raise HqError(f"repo '{a.repo}' is not in hq.yml repos: {', '.join(connected_repos(root)) or 'none'}")
    targets, missing = [], []
    for repo in repos:  # every checkout first, so a missing one stops the sync before anything is written
        try:
            targets.append((repo, root.resolve() if repo == own else find_checkout(root, repo)))
        except HqError as e:  # noqa: PERF203 - each missing checkout's hint is collected, so the try stays per repo
            missing.append(str(e))
    if missing:
        raise HqError("\n".join(missing))
    drifted = []
    for repo, checkout in targets:
        path = checkout / ".jflow" / "config.json"
        want = jflow_config(roster, repo, root)
        if config_matches(path, want):
            print(f"{repo}: {path} is up to date")
        elif a.check:
            drifted.append(repo)
            print(f"{repo}: {path} does not match roster.yml and hq.yml")
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(want, indent=2) + "\n", encoding="utf-8")
            print(f"{repo}: wrote {path}")
    if drifted:
        raise HqError(f"{len(drifted)} repo(s) drift from roster.yml: {', '.join(drifted)}; run `hq seats sync`")


def cmd_benchmark(a):
    root = find_root(a.root)
    if a.compare:
        return bench_compare_cmd(root, a)
    try:
        groups = bench_groups(root)
        if a.baseline:
            incumbent = bench_score(Path(a.baseline), a.baseline_arm or only_arm(Path(a.baseline)), groups)
        else:
            incumbent = bench_incumbent(root, groups)
        new = bench_score(Path(a.folder), a.arm or only_arm(Path(a.folder)), groups)
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise HqError(f"cannot read the benchmark: {e}") from e
    for name, score in (("incumbent", incumbent), ("candidate", new)):
        cost = ", ".join(f"{k} {'unknown' if score[k] is None else round(score[k], 1)}" for k in ("minutes", "tokens"))
        print(f"{name}: {score['graded']}/{score['groups']} groups graded, found {score['found']}/{score['defects']}, "
              f"{score['alarms']} false alarms, check {cost}")
    reason = bench_verdict(new, incumbent)
    if reason:
        print(f"fail: {reason}")
        raise SystemExit(1)
    print("pass")


def bench_compare_cmd(root: Path, a) -> None:
    """`hq benchmark A --compare`: A against --baseline, or the incumbent's result, defect by defect:
    which seed defects both runs, one or neither found, and each run's clean-run false alarms."""
    try:
        groups = bench_groups(root)
        if a.baseline:
            other, other_arm = Path(a.baseline), a.baseline_arm or only_arm(Path(a.baseline))
        else:
            ref = json.loads((root / "benchmarks" / "incumbent.json").read_text(encoding="utf-8"))
            other, other_arm = root / "benchmarks" / ref["result"], a.baseline_arm or ref["arm"]
        arm = a.arm or only_arm(Path(a.folder))
        (fa, alarms_a), (fb, alarms_b) = bench_found(Path(a.folder), arm, groups), bench_found(other, other_arm, groups)
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise HqError(f"cannot compare: {e}") from e
    clean = sum(all(line["kind"] == "clean" for line in lines) for lines in groups.values())
    bucket = {d: "both" if fa[d] and fb[d] else "only A" if fa[d] else "only B" if fb[d] else "neither" for d in fa}
    count = {k: sum(v == k for v in bucket.values()) for k in ("both", "only A", "only B", "neither")}
    flips = count["only A"] + count["only B"]
    print(f"A: {a.folder} {arm}\nB: {other} {other_arm}")
    print(f"run A: found {sum(fa.values())}/{len(fa)}, {alarms_a} false alarms on {clean} clean runs")
    print(f"run B: found {sum(fb.values())}/{len(fb)}, {alarms_b} false alarms on {clean} clean runs")
    print(f"both {count['both']}, one {flips} ({count['only A']} only in A, {count['only B']} only in B), neither {count['neither']}")
    print(f"flips: {flips} of {len(fa)}, {100 * flips / len(fa):.1f} percent")
    print("\n".join(f"{d}: {v}" for d, v in bucket.items()))


def only_arm(folder: Path) -> str:
    arms = list(json.loads((folder / "run.json").read_text(encoding="utf-8"))["arms"])
    if len(arms) != 1:
        raise HqError(f"{folder} holds arms {', '.join(arms)}; name one with --arm")
    return arms[0]


def cmd_skills(a):
    root = find_root(a.root)
    pin = load_pin(root)
    if a.skills_cmd == "install":
        cache = Path(a.cache).expanduser() if a.cache else Path.home() / ".cache" / "hq" / "j-skills"
        names = install_skills(root, Path(a.dest).expanduser(), cache)
        print(f"installed j-skills {pin['version']} ({pin['ref'][:7]}) into {a.dest}: {', '.join(names)}")
        return
    print(f"j-skills {pin['version']} @ {pin['ref'][:7]}: {', '.join(pin['skills'])}")
    for path in overlay_files(root):
        fm, _ = split_front_matter(path.read_text(encoding="utf-8"))
        fm = fm or {}
        print(f"overlay {path.parent.name}/{path.stem}  upstream:{fm.get('upstream')}  {fm.get('why')}")


def cmd_review(a):
    if a.review_cmd == "parse":
        print(json.dumps(parse_reviews(read_text_arg(a.file)), indent=2))
        return
    text = build_review(find_root(a.root), a, gate_settings(a)[0])
    print(text)
    if a.post:
        post_comment(a.post, a.repo, text)


def cmd_score(a):
    root = find_root(a.root)
    rubric = load_rubric(root, a.rubric)
    scores = parse_scores(a.scores, rubric)
    _, _, total = rubric_verdict(rubric, scores)
    line = "SCORE " + " ".join(f"{c}:{v:g}" for c, v in scores.items())
    if total is not None:
        line += f" total:{total:g}"
    line += f" — {a.reason}"
    print(line)
    if a.post:
        post_comment(a.post, a.repo, line)


def cmd_panel(a):
    root = find_root(a.root)
    rubric = load_rubric(root, a.rubric)
    if a.issue:
        full, num = parse_ref(a.issue, a.repo)
        comments = gh_paged(f"repos/{full}/issues/{num}/comments")
        text = "\n".join(c["body"] for c in comments)
    else:
        text = read_text_arg(a.file)
    panel = parse_score_comments(text, rubric)
    if len(panel) < a.min_panelists:
        raise HqError(f"only {len(panel)} SCORE comment(s); need {a.min_panelists}")
    avg = {c: sum(p[c] for p in panel) / len(panel) for c in rubric["criteria"]}
    passed, reasons, total = rubric_verdict(rubric, avg)
    lines = [f"PANEL rubric:{a.rubric} panelists:{len(panel)} verdict:{'PASS' if passed else 'FAIL'}",
             "Averages: " + " ".join(f"{c}:{v:.2f}" for c, v in avg.items()) + (f" total:{total:.1f}" if total is not None else "")]
    if reasons:
        lines.append("Not met: " + "; ".join(reasons))
    text = "\n".join(lines)
    print(text)
    if a.post:
        post_comment(a.post, a.repo, text)


def cmd_handoff(a):
    for field in ("did", "artifacts", "evidence", "next"):
        if not getattr(a, field).strip():
            raise HqError(f"--{field} can't be empty")
    to = a.to if a.to.startswith("@") else f"@{a.to}"
    text = f"HANDOFF {to}: did: {a.did} / artifacts: {a.artifacts} / evidence: {a.evidence} / next: {a.next}"
    print(text)
    if a.post:
        post_comment(a.post, a.repo, text)


def cmd_status(a):
    root = find_root(a.root)
    full, num = parse_ref(a.issue, a.repo)
    issue = gh("api", f"repos/{full}/issues/{num}", parse_json=True)
    labels = [label["name"] for label in issue["labels"]]
    agents = [label.split(":", 1)[1] for label in labels if label.startswith("agent:")]
    if len(agents) != 1:
        raise HqError(f"issue must have exactly one agent:* label, has {len(agents)}")
    if a.state == "doing":
        agent = agents[0]
        limit = (load_routing(root)["agents"].get(agent) or {}).get("wip", 1)
        owner = full.split("/")[0]
        found = search_issues(owner, f"is:open label:agent:{agent} label:status:doing")
        others = [i for i in found if i["html_url"] != issue["html_url"]]
        if len(others) >= limit:
            raise HqError(f"{agent} already has {len(others)} issue(s) in status:doing (limit {limit}): "
                          + ", ".join(i["html_url"] for i in others))
    stale = [label for label in labels if label.startswith("status:") and label != f"status:{a.state}"]
    for label in stale:
        gh("api", "-X", "DELETE", f"repos/{full}/issues/{num}/labels/{quote(label, safe='')}")
    gh("api", f"repos/{full}/issues/{num}/labels", "-f", f"labels[]=status:{a.state}")
    print(f"{full}#{num}: status:{a.state}" + (f" (removed {', '.join(stale)})" if stale else ""))


def cmd_scorecard(a):
    since = a.since or (today() - dt.timedelta(days=30)).isoformat()
    if a.file:
        reviews = parse_reviews(read_text_arg(a.file))
    else:
        if not a.owner:
            raise HqError("--owner is required unless --file is given")
        reviews = []
        for item in search_issues(a.owner, f'"REVIEW round" in:comments updated:>={since}'):
            comments = gh_paged(item["comments_url"].replace("https://api.github.com/", ""))
            for c in comments:
                if c["created_at"][:10] >= since:
                    for r in parse_reviews(c["body"]):
                        reviews.append({**r, "thread": item["html_url"]})
    rows = aggregate_reviews(reviews)
    if a.json:
        print(json.dumps(rows, indent=2))
        return
    print(f"Scorecard since {since}\n")
    print("| Agent | Rubric | Reviews | 1st-round pass % | Avg rounds | Repeat failures |\n|---|---|---|---|---|---|")
    for r in rows:
        pct = "—" if r["r1_pass_pct"] is None else r["r1_pass_pct"]
        print(f"| {r['maker']} | {r['rubric']} | {r['reviews']} | {pct} | {r['avg_rounds']} | {r['repeats']} |")


SCORE_FIELDS = ("sessions", "checks", "fix_rounds", "defects", "first_check_clean",
                "hours_spec_to_end", "net_code", "tests", "docs", "rows")
RUN_HEALTH = ("healthy", "health_reason", "exit_code", "error", "turns", "tool_calls", "tokens")
USAGE_RUN_FIELDS = ("active_seconds", "lane", "builder_harness", "checker_harness", "selection_policy")
RUN_COLUMNS = ("grp", "repo", "slug", "status", "start_at", "builder_model", "builder_effort", "checker_model",
               "checker_effort", *SCORE_FIELDS, "slop", "corrections", "escaped", "sweep", "retrieval", *RUN_HEALTH,
               *USAGE_RUN_FIELDS)
USAGE_TOKENS = ("input", "cached_input", "cache_write_input", "output")
USAGE_TEXT = ("lane", "harness", "selection_policy")
# One row per recorded flow step of a run, with the usage its step record or a `step: "usage"` record gave it.
STEP_USAGE_COLUMNS = ("run", "step", "n", "model", "effort", *USAGE_TOKENS, "active_seconds", *USAGE_TEXT)
FLOW_STEPS = ("spec", "build", "check", "fix", "live", "accept", "done")
POST_SPEC = FLOW_STEPS[1:]  # a run's whole loop: what the builder's work costs once the spec is agreed
RETRIEVAL_STATES = ("on", "empty", "error", "off")
RETRIEVAL_ENTRY_COLUMNS = ("ref", "kind", "layer", "at", "repo", "slug")
UNKNOWN = "unknown"  # active minutes or cost with some usage or a price missing: never a partial figure or $0
JUDGE_FIELDS = ("repo", "slug", "scorer", "scorer_version", "judge_model", "score", "at")


class IndexStop(HqError):
    """A source an index build could not fetch."""


def scores_warn(where, error):
    print(redact(f"warning: {where}: {error}"), file=sys.stderr)


def git_origin(path: Path) -> str | None:
    if not os.path.exists(path / ".git"):  # a folder inside another checkout has no origin of its own
        return None
    remote = hosts.git(path, "remote", "get-url", "origin") or ""
    m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?$", remote)
    return m[1].casefold() if m else None


def started_since(r: dict, since: dt.date, where: str) -> bool:
    try:
        return dt.date.fromisoformat(str(r.get("start_at", r.get("at", "")))[:10]) >= since
    except ValueError as e:
        scores_warn(where, f"no start date, left out by --since: {e}")
        return False


def run_health(records: list[dict], done: bool) -> dict:
    """RUN_HEALTH for one run, from its step and conductor records."""
    def number(r, key):
        return type(r.get(key)) in (int, float)

    def scalar(v):
        return v if v is None or isinstance(v, (int, float, str)) else json.dumps(v)

    counts = {k: sum(r[k] for r in records if number(r, k)) if any(number(r, k) for r in records) else None
              for k in ("turns", "tool_calls", "tokens")}
    steps = [r for r in records if r["step"] not in ("conductor", "escaped")]
    ends = [i for i, r in enumerate(records) if r["step"] == "conductor" and r.get("event") in ("end", "stop")]
    last = records[ends[-1]] if ends else {}
    exits = [r.get("exit", r.get("exit_code")) for r in records if r is last or r["step"] not in ("conductor", "escaped")]
    reason, code, error = None, next((v for v in reversed(exits) if v is not None), None), None
    failed = next((r for r in steps if r.get("error") or any(r.get(k) not in (None, 0) for k in ("exit", "exit_code"))),
                  None)
    if failed:
        code = next((failed[k] for k in ("exit", "exit_code") if failed.get(k) not in (None, 0)), None)
        reason, error = f"{failed['step']} failed", failed.get("error")
    elif (last and code not in (None, 0) and (last["event"], code) != ("stop", 2)
          and not any(r["step"] == "done" for r in records[ends[-1] + 1:])):
        reason, error = f"conductor {last['event']} exit {code}", last.get("error") or last.get("reason")
    elif done:
        for r in steps:
            if r.get("model", "") in ("", "unknown"):
                reason = f"{r['step']} model {r.get('model') or 'empty'}"
            elif any(number(r, k) and r[k] == 0 for k in ("turns", "tokens")):
                reason = f"{r['step']} has zero turns or tokens"
            if reason:
                break
    return dict(healthy=reason is None, health_reason=reason, exit_code=scalar(code), error=scalar(error), **counts)


def retrieval_state(records: list[dict]) -> str:
    """`jflow.py recall` for one run: on when a lookup returned knowledge, empty when lookups ran and found none,
    error when every lookup failed, off when none ran."""
    if not records:
        return "off"
    if any(r.get("status") == "ok" and (r.get("entries") or r.get("tokens")) for r in records):
        return "on"
    return "empty" if any(r.get("status") == "ok" for r in records) else "error"


def retrieval_entries(lookups: list[dict]) -> list[dict]:
    """Each entry the run's `jflow.py recall` lookups returned, as RETRIEVAL_ENTRY_COLUMNS without repo and slug."""
    return [{"ref": e["ref"], "kind": e.get("kind"), "layer": e.get("layer"), "at": r.get("at")}
            for r in lookups for e in r.get("entries") or [] if isinstance(e, dict) and isinstance(e.get("ref"), str)]


def model_key(model) -> str:
    """A model id with dotted and dashed versions spelled one way: claude-opus-5-5 and claude-opus-5.5 match."""
    return re.sub(r"(?<=\d)-(?=\d)", ".", str(model or "").replace(".", "-"))


def usage_fields(r: dict) -> dict:
    """The usage a step or usage record carries; a missing or malformed value is left out, so it counts as unknown."""
    tokens = r.get("tokens") if isinstance(r.get("tokens"), dict) else {}
    out = {k: v for k, v in tokens.items() if k in USAGE_TOKENS and type(v) is int and v >= 0}
    seconds = r.get("active_seconds")
    if type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= 0:
        out["active_seconds"] = seconds
    out.update({k: r[k] for k in USAGE_TEXT if isinstance(r.get(k), str) and r[k].strip()})
    return out


def step_usage(records: list[dict]) -> list[dict]:
    """Each recorded flow step of a run in order, as STEP_USAGE_COLUMNS without `run`. A `step: "usage"` record adds
    to the step it names: its `for_step` with that `n`, else the latest such step before it, else a step of its own."""
    steps = []
    for r in records:
        if r["step"] in FLOW_STEPS:
            n = sum(s["step"] == r["step"] for s in steps) + 1
            steps.append(dict(step=r["step"], n=n, model=r.get("model") or None, effort=r.get("effort") or None,
                              **usage_fields(r)))
        elif r["step"] == "usage":
            same = [s for s in steps if s["step"] == r["for_step"]]
            n = r.get("n") if type(r.get("n")) is int else None
            target = next((s for s in same if s["n"] == n), None) if n else same[-1] if same else None
            if target is None:
                target = dict(step=r["for_step"], n=n or len(same) + 1, model=None, effort=None)
                steps.append(target)
            target.update(usage_fields(r))
            target.update({k: r[k] for k in ("model", "effort") if isinstance(r.get(k), str) and r[k]})
    return [{k: s.get(k) for k in STEP_USAGE_COLUMNS if k != "run"} for s in steps]


def usage_summary(steps: list[dict]) -> dict:
    """USAGE_RUN_FIELDS for one run: active seconds only when every post-spec step has them, the rest from its first
    build (else fix, live or done) and first check."""
    post = [s for s in steps if s["step"] in POST_SPEC]
    builder = next((s for s in steps if s["step"] == "build"),
                   next((s for s in steps if s["step"] in ("fix", "live", "done")), {}))
    checker = next((s for s in steps if s["step"] == "check"), {})
    return dict(active_seconds=known_sum([s["active_seconds"] for s in post]),
                lane=builder.get("lane") or next((s["lane"] for s in steps if s["lane"]), None),
                builder_harness=builder.get("harness"), checker_harness=checker.get("harness"),
                selection_policy=builder.get("selection_policy"))


def check_prices(root: Path) -> list[str]:
    """prices.yml at the instance root, when there is one: a dated USD price per million tokens for each model."""
    path = root / "prices.yml"
    if not path.is_file():
        return []
    errors = check_secrets(root, [path])
    if errors:
        return errors
    try:
        data = parse_yaml(path.read_text(encoding="utf-8"))
    except BAD_CONFIG as e:
        return [f"prices.yml: cannot read: {type(e).__name__}"]
    if not isinstance(data, dict):
        return ["prices.yml: must be a map"]
    errors += [f"prices.yml: unknown key '{k}'" for k in data
               if k not in ("schema_version", "currency", "unit", "as_of", "models")]
    for key, want in (("schema_version", 1), ("currency", "USD"), ("unit", "per_million_tokens")):
        if data.get(key) != want or type(data.get(key)) is not type(want):
            errors.append(f"prices.yml: {key} must be {want}")
    as_of = data.get("as_of")
    if isinstance(as_of, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
        with contextlib.suppress(ValueError):  # 2026-13-01 stays a string, so it fails below
            as_of = dt.date.fromisoformat(as_of)
    if type(as_of) is not dt.date:
        errors.append("prices.yml: as_of must be a date, YYYY-MM-DD")
    models = data.get("models")
    if not isinstance(models, dict) or not models:
        return [*errors, "prices.yml: models must map each model id to its prices"]
    for model, price in models.items():
        where = f"prices.yml: models.{model}"
        if not isinstance(model, str) or not price or not isinstance(price, dict):
            errors.append(f"{where}: must map input, cached_input and output to prices")
            continue
        errors += [f"{where}: unknown key '{k}'" for k in price if k not in USAGE_TOKENS]
        errors += [f"{where}: {k} is missing" for k in ("input", "cached_input", "output") if k not in price]
        errors += [f"{where}: {k} must be a finite number of 0 or more" for k, v in price.items() if k in USAGE_TOKENS
                   and (type(v) not in (int, float) or not math.isfinite(v) or v < 0)]
    keys = [model_key(m) for m in models]
    errors += [f"prices.yml: models lists {k} twice" for k in sorted({k for k in keys if keys.count(k) > 1})]
    return errors


def load_prices(root: Path | None) -> dict:
    """prices.yml's models by model_key, with cache_write_input defaulting to input; {} without a valid one, so every
    cost reads unknown. A bad file warns, never stops a report."""
    if root is None or not (root / "prices.yml").is_file():
        return {}
    errors = check_prices(root)
    if errors:
        scores_warn(root / "prices.yml", "not used, every cost is unknown: " + "; ".join(errors))
        return {}
    models = parse_yaml((root / "prices.yml").read_text(encoding="utf-8"))["models"]
    return {model_key(m): dict(p, cache_write_input=p.get("cache_write_input", p["input"])) for m, p in models.items()}


def step_cost(s: dict, prices: dict) -> float | None:
    """A step's API-equivalent USD cost, None when its input or output tokens or its model's price is missing."""
    price = prices.get(model_key(s.get("model")))
    if price is None or s.get("input") is None or s.get("output") is None:
        return None
    return sum((s.get(k) or 0) * price[k] for k in USAGE_TOKENS) / 1_000_000


def known_sum(values: list):
    """The sum, or None when there is nothing to add or any value is unknown."""
    return sum(values) if values and None not in values else None


def priced(rows: list[dict], prices: dict) -> list[dict]:
    """Each run with its whole-loop active minutes and cost over every post-spec step, and its check steps' minutes
    and costs, computed now from its steps and prices.yml; unknown is None."""
    out = []
    for r in rows:
        steps = r.get("steps") or []
        post = [s for s in steps if s["step"] in POST_SPEC]
        checks = [s for s in steps if s["step"] == "check"]
        seconds, cost = known_sum([s["active_seconds"] for s in post]), known_sum([step_cost(s, prices) for s in post])
        check_seconds, check_costs = [s["active_seconds"] for s in checks], [step_cost(s, prices) for s in checks]
        out.append(dict(r, active_minutes=None if seconds is None else round(seconds / 60, 2),
                        cost=None if cost is None else round(cost, 4),
                        check_minutes=None if None in check_seconds else [v / 60 for v in check_seconds],
                        check_costs=None if None in check_costs else check_costs))
    return out


def judge_rows(root: Path):
    """Valid scores/*.jsonl lines as JUDGE_FIELDS plus details; a bad line warns and is skipped."""
    for path in sorted((root / "scores").glob("*.jsonl")):
        if path.name in (SWEEP_STATE.name, DECISIONS_LOG.name, TRIALS_LOG.name, IMPROVE_LOG.name):  # not judge scores
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError) as e:
            scores_warn(path, e)
            continue
        for n, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
                if not isinstance(r, dict):
                    raise ValueError("expected a JSON object")
                missing = [k for k in JUDGE_FIELDS if k != "score" and (not isinstance(r.get(k), str) or not r[k])]
                if missing:
                    raise ValueError(f"missing or empty {', '.join(missing)}")
                if type(r.get("score")) not in (int, float) or not math.isfinite(r["score"]):
                    raise ValueError("score must be a finite number")
            except ValueError as e:
                scores_warn(f"{path}:{n}", e)
                continue
            yield (*[r[k] for k in JUDGE_FIELDS], json.dumps(r["details"]) if "details" in r else None)


def _filter_judge_tuples(root: Path, tuples: list[tuple], cache: dict) -> list[tuple]:
    """Filter judge score rows to current membership and verified destination audience."""
    if not tuples:
        return []
    h = sys.modules[__name__]
    dest = privacy.resolve_destination_scope(h, root, cache)
    local_only_root = (dest.repo is None and not git_origin(root)
                       and not os.environ.get("GITHUB_REPOSITORY")
                       and not os.environ.get("GITHUB_ACTIONS"))
    if not local_only_root and (dest.visibility == "unknown" or dest.unknown_audience):
        raise HqError(privacy.FAIL_CLOSED_MSG)
    out = []
    for row in tuples:
        repo = str(row[0] or "")
        if REPO_RE.fullmatch(repo):
            if not privacy.is_member_repo(h, root, repo):
                continue
            src = privacy.resolve_repo_scope(h, repo, cache)
            effective_dest = privacy.Scope(visibility="public") if local_only_root else dest
            verdict = privacy.classify_flow(h, src, effective_dest, cache)
        elif local_only_root and repo == root.resolve().name:
            verdict = "permitted"
        else:
            verdict = "unknown"
        if verdict == "unknown":
            raise HqError(privacy.FAIL_CLOSED_MSG)
        if verdict == "permitted":
            out.append(row)
    return out


def scores_repos(root: Path) -> list[str]:
    """`.hq/scores-repos.txt`, else this repo and each hq.yml repo with its local checkout, when it has one."""
    path = root / ".hq" / "scores-repos.txt"
    if path.exists():
        try:
            return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        except (OSError, UnicodeError) as e:
            scores_warn(path, e)
            return []
    own = git_origin(root)
    repos = [str(root), *filter(None, [own])]
    for nwo in connected_repos(root):
        if nwo.casefold() == own:  # the instance itself, already read from root
            continue
        try:  # .hq/repos.yml first, then a sibling whose origin is this repo, not a same-named fork
            repos += [nwo, str(find_checkout(root, nwo))]
        except HqError:  # a repo with no local checkout still has its GitHub runs read
            repos.append(nwo)
    return repos


def _preflight_scores_targets(root: Path | None, targets: list[str], cache: dict, *,
                              check_membership: bool = False) -> tuple[list[str], int]:
    """Verify visibility/audience of destination and every scores target before collecting, logging, or writing.

    Returns (permitted_targets, restricted_source_count). Fails closed on unknown visibility/audience.
    """
    h = sys.modules[__name__]
    dest = privacy.resolve_destination_scope(h, root, cache) if root is not None else None
    permitted: list[str] = []
    restricted_keys: set[str] = set()
    for target in targets:
        is_slug = bool(REPO_RE.fullmatch(target)) and not Path(target).expanduser().exists()
        if is_slug:
            if check_membership and root is not None and not privacy.is_member_repo(h, root, target):
                continue
            src = privacy.resolve_repo_scope(h, target, cache)
            effective_dest = dest if dest is not None else privacy.Scope(visibility="public")
            verdict = privacy.classify_flow(h, src, effective_dest, cache)
            if verdict == "unknown":
                raise HqError(privacy.FAIL_CLOSED_MSG)
            if verdict == "restricted":
                restricted_keys.add(target.casefold())
            else:
                permitted.append(target)
        else:
            p = Path(target).expanduser().resolve()
            if not p.exists():
                if dest is not None and dest.visibility == "unknown" and (root is None or git_origin(root) or os.environ.get("GITHUB_REPOSITORY")):
                    raise HqError(privacy.FAIL_CLOSED_MSG)
                permitted.append(target)
                continue
            if not p.is_dir():
                permitted.append(target)
                continue
            if (root is None or p != root.resolve()) and not privacy.verify_target_path_not_inherited(h, p):
                raise HqError(privacy.FAIL_CLOSED_MSG)
            origin = git_origin(p)
            if check_membership and root is not None and origin and not privacy.is_member_repo(h, root, origin):
                continue
            src = privacy.resolve_checkout_scope(h, p, cache)
            if dest is not None:
                verdict = privacy.classify_flow(h, src, dest, cache)
            elif origin:
                verdict = privacy.classify_flow(h, src, privacy.Scope(visibility="public"), cache)
            else:
                verdict = "unknown" if (os.environ.get("GITHUB_ACTIONS") or os.environ.get("GITHUB_REPOSITORY")) else "permitted"
            if verdict == "unknown":
                raise HqError(privacy.FAIL_CLOSED_MSG)
            if verdict == "restricted":
                restricted_keys.add((origin or str(p)).casefold())
            else:
                permitted.append(target)
    return permitted, len(restricted_keys)


def _scores_db_explicit(db: Path) -> bool:
    """True when `.hq/scores.db` was indexed with explicit target arguments rather than `hq.yml` repos."""
    try:
        con = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT value FROM meta WHERE key = 'scores_explicit'").fetchone()
            return bool(row and str(row[0]) == "1")
        finally:
            con.close()
    except (sqlite3.Error, ValueError, TypeError):
        return False


def _filter_indexed_scores(root: Path, db: Path, rows: list[dict], repo_rows: list[dict],
                           cache: dict) -> tuple[list[dict], list[dict], int, int]:
    """Reverify visibility, audience, and membership for rows read from `.hq/scores.db` before every report."""
    h = sys.modules[__name__]
    explicit = _scores_db_explicit(db)
    return privacy.filter_scores_for_destination(h, root, rows, repo_rows, cache, check_membership=not explicit)


def cmd_scores(a):
    repos, index = a.repos, a.repos[:1] == ["index"]
    if a.repos[:1] == ["scorecard"]:
        if a.repos[1:] or a.live:
            raise HqError("`hq scores scorecard` reads only .hq/scores.db: it takes no REPO and no --live")
        return cmd_scores_scorecard(find_root(a.root).resolve(), a)
    if a.check:
        raise HqError("--check is only for `hq scores scorecard`")
    if index:
        repos = repos[1:]
        if a.since:
            raise HqError("`hq scores index` stores every run; pass --since to `hq scores` instead")
    root = find_root(a.root).resolve() if index or not repos else None
    cache: dict = {}
    if not repos and not index and not a.live:
        db = root / ".hq" / "scores.db"
        if db.exists():
            rows, repo_rows, skipped = scores_read(db, filter_scope=False)
            rows, repo_rows, n_sources, n_runs = _filter_indexed_scores(root, db, rows, repo_rows, cache)
            scores_report(rows, repo_rows, skipped, a.since, load_prices(root), trial_states(read_trials(root)))
            if getattr(a, "anonymous_counts", False) and n_sources:
                print(f"Anonymous counts: {n_sources} restricted source(s), {n_runs} run(s) excluded")
            return
        print("hint: reading live; run `hq scores index` to build .hq/scores.db for a fast local read",
              file=sys.stderr)
    instance = root or optional_root(a.root)
    raw_targets = repos or scores_repos(root)
    explicit_override = bool(repos) or (root is not None and (root / ".hq" / "scores-repos.txt").exists())
    permitted, n_restricted = _preflight_scores_targets(root, raw_targets, cache, check_membership=not explicit_override)
    swept = set(sweep_state(instance))
    collected = scores_collect(permitted, None if index else a.since, strict=index, swept=swept)
    if index:
        scores_write(root, *collected, cache=cache, explicit=bool(repos))
        if getattr(a, "anonymous_counts", False) and n_restricted:
            print(f"anonymous counts: {n_restricted} restricted source(s) excluded from wider index")
    else:
        scores_report(*collected, a.since, load_prices(instance), trial_states(read_trials(instance)) if instance else [])
        if getattr(a, "anonymous_counts", False) and n_restricted:
            print(f"Anonymous counts: {n_restricted} restricted source(s) excluded")


def scores_write(root: Path, rows: list[dict], repo_rows: list[dict], skipped: int, cache: dict | None = None, *,
                 explicit: bool = False):
    """Build .hq/scores.db in a temporary file and swap it in, so a failed build leaves the old one."""
    cache = {} if cache is None else cache
    judged_rows = _filter_judge_tuples(root, list(judge_rows(root)), cache)
    db = root / ".hq" / "scores.db"
    db.parent.mkdir(exist_ok=True)
    tmp = db.with_name("scores.db.tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        with con:
            con.execute(f"CREATE TABLE runs (id INTEGER PRIMARY KEY, {', '.join(RUN_COLUMNS)})")
            con.executemany(f"INSERT INTO runs VALUES ({', '.join('?' * (len(RUN_COLUMNS) + 1))})",
                            [[n, *[r[c] for c in RUN_COLUMNS]] for n, r in enumerate(rows, 1)])
            con.execute(f"CREATE TABLE step_usage ({', '.join(STEP_USAGE_COLUMNS)})")
            con.executemany(f"INSERT INTO step_usage VALUES ({', '.join('?' * len(STEP_USAGE_COLUMNS))})",
                            [[n, *[s[c] for c in STEP_USAGE_COLUMNS[1:]]]
                             for n, r in enumerate(rows, 1) for s in r.get("steps") or []])
            # One row per knowledge entry a `jflow.py recall` lookup returned, so `hq improve` can count each lesson's use.
            con.execute(f"CREATE TABLE retrieval_entries ({', '.join(RETRIEVAL_ENTRY_COLUMNS)})")
            con.executemany(f"INSERT INTO retrieval_entries VALUES ({', '.join('?' * len(RETRIEVAL_ENTRY_COLUMNS))})",
                            [[e[c] for c in RETRIEVAL_ENTRY_COLUMNS[:4]] + [r["repo"], r["slug"]]
                             for r in rows for e in r.get("retrieval_entries") or []])
            con.execute("CREATE TABLE repos (key, short, name)")
            con.executemany("INSERT INTO repos VALUES (?, ?, ?)", [(r["key"], r["short"], r["name"]) for r in repo_rows])
            con.execute("CREATE TABLE meta (key PRIMARY KEY, value)")
            con.execute("INSERT INTO meta VALUES ('skipped', ?)", (skipped,))
            if explicit:
                con.execute("INSERT INTO meta VALUES ('scores_explicit', '1')")
            # One row per judged run: scores are compared only within one judge_model and scorer_version.
            con.execute("CREATE TABLE judge_scores (repo TEXT, slug TEXT, scorer TEXT, scorer_version TEXT, "
                        "judge_model TEXT, score REAL, at TEXT, details TEXT)")
            con.executemany("INSERT INTO judge_scores VALUES (?, ?, ?, ?, ?, ?, ?, ?)", judged_rows)
            judged = con.execute("SELECT count(*) FROM judge_scores").fetchone()[0]
        con.close()
        tmp.replace(db)
    finally:
        con.close()
        tmp.unlink(missing_ok=True)
    print(f"indexed {len(rows)} runs from {len(repo_rows)} repos and {judged} judge scores into {db}")


def scores_read(db: Path, *, filter_scope: bool = True, cache: dict | None = None):
    try:
        con = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
        try:
            con.row_factory = sqlite3.Row
            missing = set(RUN_COLUMNS) - {c["name"] for c in con.execute("PRAGMA table_info(runs)")}
            lacks = [f"{', '.join(sorted(missing))} column"] if missing else []
            if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'step_usage'").fetchone():
                lacks.append("step_usage table")
            if lacks:
                raise HqError(f"{db} has no {' and no '.join(lacks)}; rebuild it with `hq scores index`")
            steps = defaultdict(list)
            for s in con.execute("SELECT * FROM step_usage ORDER BY rowid"):
                steps[s["run"]].append({k: s[k] for k in STEP_USAGE_COLUMNS[1:]})
            rows = [{k: r[k] for k in RUN_COLUMNS} | {"steps": steps[r["id"]]}
                    for r in con.execute("SELECT * FROM runs ORDER BY rowid")]
            repo_rows = [dict(r) for r in con.execute("SELECT * FROM repos ORDER BY rowid")]
            skipped = con.execute("SELECT value FROM meta WHERE key = 'skipped'").fetchone()[0]
        finally:
            con.close()
    except (sqlite3.Error, TypeError) as e:
        raise HqError(f"{db} is unreadable ({e}); rebuild it with `hq scores index` or pass --live") from e
    for r in rows:
        if r["first_check_clean"] is not None:
            r["first_check_clean"] = bool(r["first_check_clean"])
    if filter_scope:
        rows, repo_rows, _, _ = _filter_indexed_scores(db.parent.parent, db, rows, repo_rows, {} if cache is None else cache)
    return rows, repo_rows, skipped


def scores_tables(rows: list[dict], repo_rows: list[dict], since: dt.date | None, prices: dict | None = None,
                  trials: list[dict] = ()) -> dict:
    """The Runs, Seats, Repos, Retrieval and Trials tables as {title: (headers, rows)}, plus the median sessions. Active
    minutes and cost are computed now from each run's steps and `prices`, prices.yml's models, so a price change needs
    no re-index. `trials` are scores/trials.jsonl's trials, each as its newest line."""
    def mid(summaries, key):
        values = [s[key] for s in summaries if s.get(key) is not None]
        return median(values) if values else None

    def known(v, digits):
        return UNKNOWN if v is None else round(v, digits)

    def spread(summaries, key, digits):
        """A checker's median over its check steps, from runs whose every check step has the value."""
        values = [v for s in summaries if s.get(key) is not None for v in s[key]]
        return known(median(values) if values else None, digits)

    out, finished, groups, lookups = [], [], defaultdict(list), {state: [] for state in RETRIEVAL_STATES}
    corrected = {r["key"]: [] for r in repo_rows}
    for r in priced(rows, prices or {}):
        if since and not started_since(r, since, f"{r['repo']} {r['slug']}"):
            continue
        s = {k: r[k] for k in (*SCORE_FIELDS, "slop", "active_minutes", "cost", "check_minutes", "check_costs")}
        if r["corrections"] is not None:
            corrected[r["grp"]].append(r["corrections"])
        status = r["status"] + ("" if r["healthy"] else f" (unhealthy: {r['health_reason']})")
        per_row = round(s["tests"] / s["rows"], 2) if s["tests"] is not None and s["rows"] else None
        out.append([r["repo"], r["slug"], status, f"{r['builder_model']} {r['builder_effort']}".strip(),
                    f"{r['checker_model']} {r['checker_effort']}".strip(),
                    *[s[k] for k in SCORE_FIELDS[:-1]], per_row, s["slop"], r["corrections"], r["escaped"],
                    r["sweep"], known(s["active_minutes"], 2), known(s["cost"], 4)])
        if r["status"] == "done":
            finished.append(s)
            lookups[r["retrieval"]].append(dict(s, corrections=r["corrections"]))
            for role in ("builder", "checker"):
                if r["healthy"] and r[f"{role}_model"]:  # a broken run says nothing about its seats
                    groups[(role, r[f"{role}_model"], r[f"{role}_effort"])].append(s)
    seats = []
    for (role, model, effort), summaries in sorted(groups.items()):
        checks = sum(s.get("checks") or 0 for s in summaries)
        clean = [s["first_check_clean"] for s in summaries if s.get("first_check_clean") is not None]
        slop = [s["slop"] for s in summaries if s["slop"] is not None]  # runs whose diff could be read
        seats.append([role, model, effort, len(summaries), mid(summaries, "sessions"),
                      mid(summaries, "fix_rounds"),
                      sum(s.get("defects") or 0 for s in summaries) / checks if role == "checker" and checks else None,
                      sum(clean) / len(clean) if role == "checker" and clean else None,
                      round(mean(slop), 2) if slop else None,
                      *([spread(summaries, "check_minutes", 2), spread(summaries, "check_costs", 4)]
                        if role == "checker" else
                        [known(mid(summaries, "active_minutes"), 2), known(mid(summaries, "cost"), 4)])])
    everything = [c for values in corrected.values() for c in values]
    shorts = [r["short"] for r in repo_rows]
    # Two repos with the same short name, such as team-a/service and team-b/service, show their full names.
    labelled = [(r["name"] if shorts.count(r["short"]) > 1 else r["short"], corrected[r["key"]]) for r in repo_rows]
    overall = mid(finished, "sessions")
    retrieval = []
    for state, runs in lookups.items():
        if not runs and state in ("empty", "error"):
            continue
        corrections = [s["corrections"] for s in runs if s["corrections"] is not None]
        clean = [s["first_check_clean"] for s in runs if s.get("first_check_clean") is not None]
        retrieval.append([state, len(runs), round(sum(corrections) / len(corrections), 2) if corrections else None,
                          round(sum(clean) / len(clean), 2) if clean else None, mid(runs, "fix_rounds")])
    return {
        "Runs": (["Repo", "Slug", "Status", "Builder seat", "Checker seat", "Sessions", "Checks", "Fix rounds",
                  "Defects", "First check clean", "Hours", "Net code", "Tests", "Docs", "Tests per row", "Slop",
                  "Corrections", "Escaped", "Sweep", "Active min", "Cost"], out),
        "Seats": (["Role", "Model", "Effort", "Finished runs", "Median sessions", "Median fix rounds",
                   "Defects per check", "First check clean share", "Slop per run", "Median active min",
                   "Median cost"], seats),
        "Repos": (["Repo", "Scored runs", "Corrections", "Corrections per change"],
                  [[name, len(values), sum(values), round(sum(values) / len(values), 2) if values else None]
                   for name, values in [*labelled, ("Total", everything)]]),
        "Retrieval": (["Retrieval", "Finished runs", "Corrections per change", "First check clean share",
                       "Median fix rounds"], retrieval),
        "Trials": trials_table(list(trials), rows, prices or {}),
        "footer": f"Median sessions: {overall if overall is not None else ''}",
    }


def md_table(headers, rows) -> list[str]:
    def cell(v):
        text = ("" if v is None else str(v).lower() if isinstance(v, bool)
                else str(int(v)) if isinstance(v, float) and v.is_integer() else str(v))
        return text.replace("|", "\\|").replace("\n", " ")

    return ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers),
            *["| " + " | ".join(map(cell, row)) + " |" for row in rows]]


def scores_report(rows: list[dict], repo_rows: list[dict], skipped: int, since: dt.date | None, prices: dict,
                  trials: list[dict] = ()):
    t = scores_tables(rows, repo_rows, since, prices, trials)
    for title in ("Runs", "Seats"):
        print("\n".join([title, *md_table(*t[title]), t["footer"]]) + "\n")
    for title in ("Repos", "Retrieval", *(["Trials"] if t["Trials"][1] else [])):
        print("\n".join([title, *md_table(*t[title])]))
    print(f"Skipped {skipped} runs with no run.jsonl")


SCORECARD_NOTICE = ("<!-- Generated by `hq scores scorecard` from .hq/scores.db. Do not edit: "
                    "run `hq scores index`, then `hq scores scorecard`. -->")


def scorecard_page(db: Path, since: dt.date | None, *, anonymous_counts: bool = False) -> str:
    """docs/scorecard.md from the scores index alone: the same tables as `hq scores`, then the judge scores."""
    rows, repo_rows, skipped = scores_read(db, filter_scope=False)
    root = db.parent.parent
    cache: dict = {}
    rows, repo_rows, n_sources, n_runs = _filter_indexed_scores(root, db, rows, repo_rows, cache)
    t = scores_tables(rows, repo_rows, since, load_prices(root), trial_states(read_trials(root)))
    judges = judge_table(db, since, cache=cache)
    lines = [SCORECARD_NOTICE, "", "# Scorecard", "",
             "Each finished jflow run's code scores, from its `run.jsonl` records"
             + (f", for runs started on or after {since}." if since else "."),
             "Unhealthy runs are flagged in Runs and left out of Seats.",
             "Active min and Cost cover every step after the spec: build, fix, every check, live, accept and done. "
             "Cost is the API-equivalent USD from prices.yml at read time; a builder's runs are charged the checks "
             "they caused, a checker's medians are per check step. Either is unknown when a step lacks its usage or "
             "its model has no price.",
             "Retrieval splits finished runs by `jflow.py recall`: on when a lookup returned knowledge, empty when "
             "lookups found none, error when every lookup failed, off when none ran.",
             f"Escaped counts the bugs logged against a finished run after done. Sweep is `swept` once `hq sweep` "
             f"has checked the {SWEEP_DAYS} days after done, `open` while those days run and `due` after them.", ""]
    for title in ("Seats", "Repos", "Retrieval", "Runs"):
        lines += [f"## {title}", "", *md_table(*t[title]), ""]
        if title not in ("Repos", "Retrieval"):
            lines += [t["footer"], ""]
    lines += [f"Skipped {skipped} runs with no run.jsonl.", ""]
    if anonymous_counts and n_sources:
        lines += [f"Anonymous counts: {n_sources} restricted source(s), {n_runs} run(s) excluded from wider scorecard.", ""]
    if t["Trials"][1]:
        lines += ["## Trials", "", "Builder challenger trials from roster.yml seats.build.pool and scores/trials.jsonl: "
                  "runs so far against the horizon and, once closed, each measure as challenger vs incumbent "
                  "(± 2 standard errors) and the verdict.", "", *md_table(*t["Trials"]), ""]
    if judges[1]:
        lines += ["## Judge scores", "", *md_table(*judges), ""]
    return "\n".join(lines)


def judge_table(db: Path, since: dt.date | None, *, cache: dict | None = None) -> tuple[list[str], list[list]]:
    """The Judge scores table from the scores index: each scorer version and judge model is its own row, since
    scores from different judges are never averaged."""
    try:
        con = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
        try:
            judged = con.execute("SELECT repo, scorer, scorer_version, judge_model, score, at FROM judge_scores").fetchall()
        finally:
            con.close()
    except sqlite3.Error as e:
        raise HqError(f"{db} is unreadable ({e}); rebuild it with `hq scores index`") from e
    root = db.parent.parent
    judged = _filter_judge_tuples(root, judged, {} if cache is None else cache)
    groups = defaultdict(list)
    for _, scorer, version, model, score, at in judged:
        if not since or str(at)[:10] >= since.isoformat():
            groups[(scorer, version, model)].append(score)
    return (["Scorer", "Scorer version", "Judge model", "Scored runs", "Mean score"],
            [[*key, len(v), round(mean(v), 2)] for key, v in sorted(groups.items())])


def cmd_scores_scorecard(root: Path, a):
    db, page = root / ".hq" / "scores.db", root / "docs" / "scorecard.md"
    if not db.exists():
        raise HqError(f"{db} is missing; run `hq scores index` first")
    text = scorecard_page(db, a.since, anonymous_counts=getattr(a, "anonymous_counts", False))
    if a.check:
        if not page.exists() or page.read_text(encoding="utf-8") != text:
            raise HqError(f"{page} is {'missing' if not page.exists() else 'out of date'}; "
                          f"run `hq scores scorecard{f' --since {a.since}' if a.since else ''}`")
        print(f"{page} is up to date")
        return
    page.parent.mkdir(exist_ok=True)
    page.write_text(text, encoding="utf-8")
    print(f"wrote {page}")


def run_record(r, retrieval: bool = False):
    """One run.jsonl record as scores and the sweep read it, None for a step neither reads. `retrieval` keeps
    `jflow.py recall` lookups and `jflow.py usage` records, which only scores reads."""
    if not isinstance(r, dict):
        raise ValueError("expected a JSON object")
    if r.get("step") == "conductor":  # read only for run health
        return r
    if r.get("step") in ("retrieval", "usage"):
        if not retrieval:
            return None
        if r["step"] == "usage":
            if r.get("for_step") not in FLOW_STEPS:
                raise ValueError("a usage record needs a for_step that names a jflow step")
            return r
        if not isinstance(r.get("status"), str) or not isinstance(r.get("entries", []), list):
            raise ValueError("a retrieval record needs a string status and an entries list")
        return r
    if r.get("step") not in ("spec", "build", "check", "fix", "live", "accept", "done", "escaped"):
        return None
    if any(not isinstance(r.get(k, ""), str) for k in ("model", "effort", "at", "sha", "ref")):
        raise ValueError("model, effort, at, sha and ref must be strings")
    if r["step"] == "done":
        s = r.get("summary", {})
        if not isinstance(s, dict) or any(s.get(k) is not None and
                (not isinstance(s[k], (int, float)) or
                 (isinstance(s[k], float) and not math.isfinite(s[k]))) for k in SCORE_FIELDS):
            raise ValueError("summary must contain numeric metrics or null")
    return r


def parse_record(text, where, warn, retrieval: bool = False) -> list[dict]:
    try:
        return [r for r in [run_record(json.loads(text), retrieval)] if r]
    except (ValueError, UnicodeError) as e:
        warn(where, e)
        return []


def _parse_record_comment(nwo: str, number: int, comment: dict, parse) -> list[dict]:
    body = (comment.get("body") or "").replace("\r\n", "\n")
    where = f"{nwo}#{number} comment {comment['id']}"
    mark = re.match(r"<!-- jflow:record v1(?: [a-z]+=[\w.#-]+)* -->\n", body)
    block = mark and re.match(r"```json\n(.*?)\n```", body[mark.end():], re.S)
    return parse(block[1], where) if block else scores_warn(where, "holds no marked JSON record") or []


def _writer_permission(nwo: str, login: str, lost) -> bool | None:
    """True or False for a repo writer, None when the permission lookup failed."""
    try:
        perm = gh("api", f"repos/{nwo}/collaborators/{login}/permission", parse_json=True)
        return perm.get("permission") in ("admin", "maintain", "write")
    except HqError as e:
        if "HTTP 404" in str(e):
            return False
        lost(f"{nwo} permission for {login}", e)
        return None


def _current_jflow_prs(nwo: str, pulls: list[dict]) -> tuple[dict[int, int], dict[int, str | None]]:
    """Current jflow/<issue> pull request and its merge commit per issue: open non-fork, else open, else newest."""
    def fork(pr):
        return (pr["head"].get("repo", {"full_name": nwo}) or {}).get("full_name", "").casefold() != nwo.casefold()

    current, merged = {}, {}
    for pr in sorted(pulls, key=lambda pr: (pr.get("state") == "open" and not fork(pr), pr.get("state") == "open",
                                            pr["number"])):
        m = re.fullmatch(r"jflow/(\d+)", (pr.get("head") or {}).get("ref") or "")
        # A fork's pull request belongs to the run only when it says Closes #<issue>, as jflow requires.
        if m and fork(pr) and not re.search(rf"(?i)\bcloses #{m[1]}\b", pr.get("body") or ""):
            continue
        if m:
            current[int(m[1])] = pr["number"]
            merged[pr["number"]] = pr.get("merge_commit_sha")
    return current, merged


def github_records(nwo: str, parse, lost):
    """A repo's GitHub-mode runs from writers' jflow:record comments on each issue and its jflow/<issue> pull
    request: records by issue, each spec's Base, each issue's current pull request, each pull request's merge
    commit, and the writer lookup."""
    pulls = gh_paged(f"repos/{nwo}/pulls", "state=all", "per_page=100")
    current, merged = _current_jflow_prs(nwo, pulls)
    issue_of = {number: issue for issue, number in current.items()}
    pull_numbers = {pr["number"] for pr in pulls}
    comments = gh_paged(f"repos/{nwo}/issues/comments", "per_page=100")
    runs, trust, bases = defaultdict(list), {}, {}

    def writer(login):
        if login not in trust:
            trust[login] = _writer_permission(nwo, login, lost)
        return trust[login]

    for c in sorted(comments, key=lambda c: (c["created_at"], c["id"])):
        body = (c.get("body") or "").replace("\r\n", "\n")
        if not body.startswith(("<!-- jflow:record", "<!-- jflow:spec")):
            continue
        number = int(c["issue_url"].rsplit("/", 1)[1])
        issue = issue_of.get(number, None if number in pull_numbers else number)
        login = (c.get("user") or {}).get("login", "")
        if issue is None or not login:
            continue
        if not writer(login):
            continue
        if body.startswith("<!-- jflow:spec"):
            base = re.search(r"^Base:\s*(\S+)", body, re.M)
            bases[issue] = base[1] if base else None
            continue
        runs[issue] += _parse_record_comment(nwo, number, c, parse)
    return runs, bases, current, merged, writer


def open_github_records(nwo: str, issues: list[dict], pulls: list[dict], parse, lost, writer_fn=None) -> dict:
    """GitHub-mode jflow:record comments for currently open issues and their open jflow/<issue> pull requests,
    without paginating closed pull requests or historical repo comments."""
    runs = defaultdict(list)
    open_issues = {i["number"] for i in issues}
    if not open_issues:
        return runs
    current, _ = _current_jflow_prs(nwo, pulls)
    issue_of = {pr_num: issue_num for issue_num, pr_num in current.items() if issue_num in open_issues}
    targets = [(i["number"], i["number"]) for i in issues if i.get("comments") != 0]
    targets += [(pr["number"], issue_of[pr["number"]]) for pr in pulls
                if pr["number"] in issue_of and pr.get("comments") != 0]
    if not targets:
        return runs

    def fetch_comments(number: int):
        return gh_paged(f"repos/{nwo}/issues/{number}/comments", "per_page=100")

    max_workers = min(8, len(targets))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        fetched = list(pool.map(lambda t: (t[0], t[1], fetch_comments(t[0])), targets))

    candidates = []
    for number, issue, comments in fetched:
        for c in comments:
            body = (c.get("body") or "").replace("\r\n", "\n")
            login = (c.get("user") or {}).get("login", "")
            if body.startswith("<!-- jflow:record") and login:
                candidates.append((c["created_at"], c["id"], number, issue, login, c))
    if not candidates:
        return runs

    logins_needed = list(dict.fromkeys(item[4] for item in candidates))
    check = writer_fn or (lambda repo, who, on_lost: _writer_permission(repo, who, on_lost))
    if len(logins_needed) == 1:
        trust = {logins_needed[0]: check(nwo, logins_needed[0], lost)}
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(logins_needed))) as pool:
            trust = dict(zip(logins_needed, pool.map(lambda who: check(nwo, who, lost), logins_needed)))

    for _, _, number, issue, login, c in sorted(candidates, key=lambda x: (x[0], x[1])):
        if trust.get(login):
            runs[issue] += _parse_record_comment(nwo, number, c, parse)
    return runs


def scores_collect(repos: list[str], since: dt.date | None, strict: bool = False, swept=frozenset()):
    """Every run in the repos as a dict of RUN_COLUMNS, each repo read, and the count of runs with no run.jsonl.
    Strict, for an index build: a repo, diff or permission that cannot be fetched stops it, not a warning.
    `swept` holds the (repo, slug) keys `hq sweep` has finished, for the Sweep column."""
    warn, now = scores_warn, utc_now()

    def lost(where, e):
        if strict:
            raise IndexStop(f"{where}: {e}; .hq/scores.db is unchanged") from (e if isinstance(e, BaseException) else None)
        warn(where, e)

    def seat(record):
        return model_key(record.get("model", "")), record.get("effort", "")

    def parse(text, where):
        return parse_record(text, where, warn, retrieval=True)

    def file_runs(repo):
        nonlocal skipped
        for run in sorted((repo / ".jflow").iterdir()) if (repo / ".jflow").exists() else []:
            path = run / "run.jsonl"
            if not run.is_dir():
                continue
            if not path.exists():
                skipped += 1
                continue
            try:
                lines = path.read_bytes().splitlines()
            except OSError as e:
                warn(path, e)
                continue
            def diff(done, run=run):
                base = re.search(r"^Base:\s*(\S+)", (run / "spec.md").read_text(encoding="utf-8"), re.M)
                if not base or not done.get("sha"):
                    raise ValueError("spec.md has no Base line or the done record has no sha")
                # Fixed options, so the repo's diff config can neither change the lines nor write a textconv cache.
                def git(*args):
                    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                                          text=True, errors="replace").stdout

                return (git("diff", "--no-color", "--no-ext-diff", "--no-textconv", "--text", "--find-renames",
                            "-l0", "--src-prefix=a/", "--dst-prefix=b/", f"{base[1]}..{done['sha']}"),
                        lambda name: git("cat-file", "blob", f"{done['sha']}:{name}"))

            # File-mode runs have no pull request, so fix rounds are their only corrections.
            yield repo.name, run.name, [r for n, line in enumerate(lines, 1) if line.strip()
                                        for r in parse(line, f"{path}:{n}")], diff, lambda: 0

    def github_runs(nwo):
        runs, bases, current, _, writer = github_records(nwo, parse, lost)

        def diff(issue, done):
            """The spec's Base against the recorded done commit, as in file mode, whatever the pull request says."""
            if not bases.get(issue) or not done.get("sha"):
                raise ValueError("the spec has no Base line or the done record has no sha")
            return (gh("api", f"repos/{nwo}/compare/{bases[issue]}...{done['sha']}", "-H",
                       "Accept: application/vnd.github.diff"),
                    lambda path: gh("api", f"repos/{nwo}/contents/{quote(path)}?ref={done['sha']}", "-H",
                                    "Accept: application/vnd.github.raw"))

        def requested(issue):
            """Writers' CHANGES_REQUESTED reviews on the run's current pull request."""
            if issue not in current:
                return 0
            count = 0
            for review in gh_paged(f"repos/{nwo}/pulls/{current[issue]}/reviews", "per_page=100"):
                login = (review.get("user") or {}).get("login", "")
                if review.get("state") != "CHANGES_REQUESTED" or not login:  # a deleted account has no login
                    continue
                trusted = writer(login)
                if trusted is None:
                    raise HqError(f"could not read the permission of {login}")
                count += trusted
            return count

        for issue in sorted(runs):
            yield (nwo.split("/")[1], f"#{issue}", runs[issue], lambda done, issue=issue: diff(issue, done),
                   lambda issue=issue: requested(issue))

    rows, repo_rows, skipped, seen = [], [], 0, set()
    for name in repos:
        slug = re.fullmatch(r"[\w.-]+/[\w.-]+", name) and not Path(name).expanduser().exists()
        try:
            if slug:
                key = name.casefold()
            else:
                repo = Path(name).expanduser().resolve()
                key = repo
                if not repo.is_dir():
                    raise OSError("repo is missing or is not a directory")
            if key in seen:
                continue
            seen.add(key)
            runs = list(github_runs(name) if slug else file_runs(repo))
        except IndexStop:
            raise
        except (OSError, HqError, KeyError, TypeError, ValueError) as e:
            lost(name, e)
            continue
        # Every repo read gets a Repos row, even with no runs to score.
        # A checkout shares its GitHub origin's row, so one repository's file-mode and GitHub runs add up.
        nwo = name if slug else git_origin(repo)
        group = str(nwo.casefold() if nwo else key)
        if all(r["key"] != group for r in repo_rows):
            repo_rows.append(dict(key=group, short=nwo.split("/")[1], name=nwo) if nwo else
                             dict(key=group, short=repo.name, name=str(repo)))
        for repo_name, run_name, records, diff, requested in runs:
            escaped = [r for r in records if r["step"] == "escaped"]
            lookups = [r for r in records if r["step"] == "retrieval"]  # never run health or session tokens
            steps_used = step_usage(records)  # usage records feed this only, never the counts below
            records = [r for r in records if r["step"] not in ("escaped", "retrieval", "usage")]
            steps = [r for r in records if r["step"] != "conductor"]
            if not steps:
                continue
            start = next((r for r in steps if r["step"] == "spec"), steps[0])
            if since and not started_since(start, since, f"{repo_name} {run_name}"):
                continue
            builder = next((r for r in steps if r["step"] == "build"),
                           next((r for r in steps if r["step"] in ("fix", "live", "done")), {}))
            checker = next((r for r in steps if r["step"] == "check"), {})
            done = next((r for r in reversed(steps) if r["step"] == "done"), None)
            s = done.get("summary", {}) if done else {}
            if done:
                s = dict(s, slop=None)  # only this scorer sets slop, never the run's own record
                try:
                    s["slop"] = count_slop(*diff(done))
                except (OSError, UnicodeError, KeyError, TypeError, ValueError, HqError, subprocess.CalledProcessError) as e:
                    (lost if isinstance(e, HqError) else warn)(
                        f"{repo_name} {run_name}", f"no Slop, diff unreadable: {getattr(e, 'stderr', '') or e}")
            corrections = None
            if done and s.get("fix_rounds") is not None:
                try:
                    corrections = s["fix_rounds"] + requested()
                except (KeyError, TypeError, ValueError, HqError) as e:
                    (lost if isinstance(e, HqError) else warn)(
                        f"{repo_name} {run_name}", f"no Corrections, pull request reviews unreadable: {e}")
            values = [group, repo_name, run_name, "done" if done else "open", start.get("at", ""), *seat(builder),
                      *seat(checker), *[s.get(k) for k in (*SCORE_FIELDS, "slop")], corrections,
                      len(escaped) if done else None,
                      done and sweep_status(done, (nwo.casefold() if nwo else repo.name, run_name), swept, now),
                      retrieval_state(lookups)]
            row = {**dict(zip(RUN_COLUMNS, values)), **run_health(records, bool(done)), **usage_summary(steps_used),
                   "steps": steps_used, "retrieval_entries": retrieval_entries(lookups)}
            if row["tokens"] is None and any(s[k] is not None for s in steps_used for k in USAGE_TOKENS):
                row["tokens"] = sum(s[k] or 0 for s in steps_used for k in USAGE_TOKENS)
            rows.append(row)
    return rows, repo_rows, skipped


# ---------------------------------------------------------------- feed and queue (read-only, across connected repos)

ORDER_RE = re.compile(r"(?im)^[\s#>*-]*\**Order\**\s*:\**\s*(\S*)")


def issue_order(body: str, top: int) -> int | None:
    """A Next card's `Order:` line as `roadmap.py next` reads it: a whole number from 1 to top, else None."""
    m = ORDER_RE.search(body or "")
    # Drop leading zeros and compare the length first: int() refuses text with thousands of digits, zeros included.
    digits = m[1].lstrip("0") if m and re.fullmatch(r"[0-9]+", m[1]) else ""
    if digits and len(digits) <= len(str(top)) and int(digits) <= top:
        return int(digits)
    return None


def pick_repo(repos: list[str], name: str, hint: str = "") -> str:
    """The connected repo that owner/name, or a short name only one connected repo has, names."""
    key = name.strip().casefold()
    hits = [r for r in repos if (r if "/" in key else r.split("/")[1]).casefold() == key]
    if len(hits) > 1:
        raise HqError(f"repo name '{name}' is ambiguous: {', '.join(hits)}; pass owner/repo{hint}")
    if not hits:
        raise HqError(f"unknown repo '{name}'; connected repos: {', '.join(repos) or 'none'}")
    return hits[0]


def redact_data(value):
    """`value` with every string redacted, so JSON output repeats no secret."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_data(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_data(v) for v in value]
    return value


def logins(users) -> list[str]:
    return [u["login"] for u in users or [] if u and u.get("login")]


def label_names(item: dict) -> list[str]:
    return [label["name"] for label in item.get("labels") or []]


def open_items(nwo: str) -> tuple[list[dict], list[dict]]:
    """A repo's open issues, without pull requests, and its open pull requests."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        issues_f = pool.submit(gh_paged, f"repos/{nwo}/issues", "state=open", "per_page=100")
        pulls_f = pool.submit(gh_paged, f"repos/{nwo}/pulls", "state=open", "per_page=100")
        raw_issues, pulls = issues_f.result(), pulls_f.result()
    pr_comments = {i["number"]: i["comments"] for i in raw_issues if "pull_request" in i and "comments" in i}
    if pr_comments:
        pulls = [dict(p, comments=pr_comments[p["number"]]) if "comments" not in p and p["number"] in pr_comments else p
                 for p in pulls]
    issues = [i for i in raw_issues if "pull_request" not in i]
    return issues, pulls


def pr_links(pr: dict, issues: dict) -> list[int]:
    """The open issues a pull request names with Closes, Fixes, Resolves or Refs #N, or with branch jflow/N."""
    branch = re.fullmatch(r"jflow/(\d+)", (pr.get("head") or {}).get("ref") or "")
    numbers = parse_linked_issues(pr.get("body") or "") + ([int(branch[1])] if branch else [])
    return [n for n in dict.fromkeys(numbers) if n in issues]


def feed_item(nwo: str, item: dict, kind: str, column: str) -> dict:
    return {"repo": nwo, "kind": kind, "number": item["number"], "title": item.get("title") or "",
            "url": item.get("html_url"), "column": column, "author": (item.get("user") or {}).get("login"),
            "assignees": logins(item.get("assignees"))}


def read_jsonl(path: Path) -> list[dict]:
    try:
        lines = path.read_bytes().splitlines()
    except OSError as e:
        scores_warn(path, e)
        return []
    return [r for n, line in enumerate(lines, 1) if line.strip() for r in parse_record(line, f"{path}:{n}", scores_warn)]


def checkout_runs(checkout: Path | None) -> tuple[dict, dict]:
    """A local checkout's .jflow/<slug> records by slug, and its conductor.jsonl records by issue number, from the
    git dirs of the checkout and of its linked worktrees."""
    if checkout is None:
        return {}, {}
    files = {run.name: read_jsonl(run / "run.jsonl") for run in sorted((checkout / ".jflow").glob("*/"))
             if (run / "run.jsonl").is_file()}
    common = subprocess.run(["git", "-C", str(checkout), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True).stdout.strip()
    logs = defaultdict(list)
    for path in sorted([*Path(common).glob("jflow/*/conductor.jsonl"),
                        *Path(common).glob("worktrees/*/jflow/*/conductor.jsonl")]) if common else []:
        if path.parent.name.isdigit():
            logs[int(path.parent.name)] += read_jsonl(path)
    return files, logs


def current_run(records: list[dict]) -> list[dict] | None:
    """The records of the run since its last done, by time; None when that done closed it. A spec after a done
    starts the run again, as in jflow."""
    records = sorted((r for r in records if r.get("step") != "escaped"), key=lambda r: str(r.get("at", "")))
    steps = [r["step"] for r in records]
    done = max((i for i, step in enumerate(steps) if step == "done"), default=-1)
    if done > max((i for i, step in enumerate(steps) if step == "spec"), default=-1) or not records:
        return None
    return records[done + 1:]


def run_state(records: list[dict]) -> dict:
    """One open run: its latest stage, when, the seat, the newest check's counts and why it failed or stopped.
    A step's record or conductor's start of a step, whichever is newer, is the latest stage."""
    steps = [r for r in records if r["step"] != "conductor"]
    moves = [dict(r, step=r.get("for")) if r["step"] == "conductor" else r for r in records
             if r["step"] != "conductor" or (r.get("event") == "start" and r.get("for"))]
    last = moves[-1] if moves else {}
    check = next((r for r in reversed(steps) if r["step"] == "check"), None)
    counts = None
    if check:
        rows = check.get("rows") if isinstance(check.get("rows"), dict) else {}
        counts = {k: v for k, v in [*rows.items(), *((k, check.get(k)) for k in ("defects", "maybes"))]
                  if type(v) is int}
    health = run_health(records, False)
    reason = ": ".join(str(x) for x in (health["health_reason"], health["error"]) if x) or None
    end = records[-1] if records else {}
    if not reason and end.get("event") == "stop" and end.get("exit") not in (None, 0):
        reason = f"conductor stop exit {end['exit']}: {end.get('reason') or 'no reason given'}"
    return {"stage": last.get("step"), "at": last.get("at") or end.get("at"),
            "seat": " ".join(str(last[k]) for k in ("model", "effort") if last.get(k)) or None,
            "check": counts, "reason": reason}


def feed_repo(root: Path, nwo: str, gate_label: str, gate_column: str, open_fn=None, with_runs: bool = True,
              writer_fn=None, shared=None) -> tuple[list[dict], list[dict]]:
    """A repo's open issues and pull requests as feed items, linked pull requests folded into their issue, each
    item with its open jflow run, and the checkout's open .jflow/ runs. A `shared` repo's checkout is not read: its
    local runs may be another organization's (#357)."""
    def local_runs():
        if shared and shared(nwo):
            return None, {}, {}
        try:
            checkout = find_checkout(root, nwo)
        except HqError:
            return None, {}, {}  # an uncloned repo still has its GitHub state
        return checkout, *checkout_runs(checkout)

    fetch_open = open_fn or open_items
    if with_runs:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            open_f = pool.submit(fetch_open, nwo)
            local_f = pool.submit(local_runs)
            issues, pulls = open_f.result()
            checkout, files, logs = local_f.result()
    else:
        issues, pulls = fetch_open(nwo)
        checkout, files, logs = None, {}, {}

    by_number = {i["number"]: i for i in issues}
    linked, items = defaultdict(list), []
    for pr in pulls:
        links = pr_links(pr, by_number)
        for n in links:
            linked[n].append(pr)
        if not links:
            draft = bool(pr.get("draft"))
            column = board_fields(label_names(pr), False, True, draft, gate_label, gate_column)["Status"]
            items.append(dict(feed_item(nwo, pr, "pr", column), draft=draft))
    for issue in issues:
        prs = linked[issue["number"]]
        column = board_fields(label_names(issue), False, bool(prs), bool(prs) and all(p.get("draft") for p in prs),
                              gate_label, gate_column)["Status"]
        items.append(dict(feed_item(nwo, issue, "issue", column), body=issue.get("body"),
                          pulls=[p["number"] for p in prs]))
    if not with_runs:
        return items, []

    def lost(where, e):
        raise HqError(f"{where}: {e}")

    runs = open_github_records(nwo, issues, pulls, lambda text, where: parse_record(text, where, scores_warn), lost,
                               writer_fn=writer_fn)
    for item in items:
        records = current_run(runs.get(item["number"], []) + logs.get(item["number"], []))
        item["run"] = run_state(records) if records else None
    local = [{"repo": nwo, "slug": slug, "path": str(checkout / ".jflow" / slug), "run": run_state(records)}
             for slug, records in ((slug, current_run(r)) for slug, r in files.items()) if records]
    return items, local


def run_line(run: dict) -> str:
    check = ", ".join(f"{k} {v}" for k, v in (run["check"] or {}).items())
    parts = [run["stage"] or "no step yet", run["at"], run["seat"], check, run["reason"] and f"stop: {run['reason']}"]
    return "      run: " + " · ".join(str(p) for p in parts if p)


def feed_lines(item: dict) -> list[str]:
    ref = f"{item['repo']}#{item['number']}" if item["kind"] == "issue" else f"{item['repo']} PR #{item['number']}"
    extra = [f"Order {item['order']}"] if item.get("order") is not None and item["column"] == "Next" else []
    extra += [f"PR #{n}" for n in item.get("pulls") or []] + (["draft"] if item.get("draft") else [])
    return [f"  {ref}  {item['title']}" + "".join(f" · {x}" for x in extra)] + \
        ([run_line(item["run"])] if item.get("run") else [])


def ranked(items: list[dict], repos: list[str], columns: list[str]) -> list[dict]:
    """Items by column, then Next by Order with unordered last, then hq.yml repo order and number."""
    def key(item):
        order = item.get("order") if item["column"] == "Next" else None
        return (columns.index(item["column"]) if item["column"] in columns else len(columns),
                order is None, order or 0, repos.index(item["repo"]), item["kind"] != "issue", item["number"])
    return sorted(items, key=key)


def scoped_repos(a) -> tuple[Path, list[str], list[str]]:
    """(root, every connected repo, the ones --repo keeps)."""
    root = find_root(a.root)
    repos = connected_repos(root)
    return root, repos, [pick_repo(repos, a.repo)] if a.repo else repos


def feed(root: Path, repos: list[str], chosen: list[str], gate_label: str, gate_column: str, backlog: bool,
         errors: list[str] | None = None, open_fn=None, writer_fn=None, shared=None) -> tuple[list[str], list[dict], list[dict]]:
    """`hq feed`'s columns, ranked items and local runs. With an `errors` list, a repo whose GitHub state or checkout
    cannot be read is noted there and left out; without one, its error stops the feed."""
    columns = list(dict.fromkeys([gate_column, "Review", "In Progress", "Ready", "Next"] + (["Backlog"] if backlog else [])))
    items, local = [], []

    def one(nwo: str):
        try:
            return feed_repo(root, nwo, gate_label, gate_column, open_fn=open_fn, writer_fn=writer_fn,
                             shared=shared), None
        except Exception as e:  # with an errors list, one repo's failure leaves the others listed
            if errors is None:
                raise
            return None, redact(f"{nwo}: {getattr(e, 'stderr', '') or e}".strip())

    if len(chosen) <= 1:
        results = [one(nwo) for nwo in chosen]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(chosen))) as pool:
            results = list(pool.map(one, chosen))

    for result, err in results:
        if err is not None:
            errors.append(err)
            continue
        more, runs = result
        items += [i for i in more if i["column"] in columns or i["run"]]
        local += runs
    # roadmap.py numbers Next from 1 up to its size, at least 5, across the repos it reads.
    top = max(5, sum(i["column"] == "Next" for i in items))
    for item in items:
        body = item.pop("body", None)
        if item["kind"] == "issue":
            item["order"] = issue_order(body, top)
    return columns, ranked(items, repos, columns), local


def cmd_feed(a):
    root, repos, chosen = scoped_repos(a)
    columns, items, local = feed(root, repos, chosen, *gate_settings(a), a.all)
    if a.json:
        print(json.dumps(redact_data({"columns": columns, "items": items, "local_runs": local}), indent=2))
        return
    out = []
    for column in dict.fromkeys(i["column"] for i in items):
        out += [column] + [line for i in items if i["column"] == column for line in feed_lines(i)]
    if local:
        out += ["Local runs"] + [line for r in local for line in (f"  {r['repo']} .jflow/{r['slug']}", run_line(r["run"]))]
    print(redact("\n".join(out) or "Nothing in the feed."))


def queue_items(nwo: str, gate_label: str, gate_column: str, open_fn=None) -> list[dict]:
    """A repo's items that wait on a human: escalated issues, Review issues and open ready pull requests."""
    issues, pulls = (open_fn or open_items)(nwo)
    by_number = {i["number"]: i for i in issues}
    items = []
    for issue in issues:
        names = label_names(issue)
        column = (gate_column if gate_label in names or "status:blocked" in names
                  else "Review" if "status:review" in names else None)
        if column:
            items.append(feed_item(nwo, issue, "issue", column))
    for pr in pulls:
        if not pr.get("draft"):
            owners = [who for n in pr_links(pr, by_number) for who in logins(by_number[n].get("assignees"))]
            items.append(dict(feed_item(nwo, pr, "pr", "Review"), requested=logins(pr.get("requested_reviewers")),
                              teams=[t.get("slug") for t in pr.get("requested_teams") or []],
                              issue_owners=list(dict.fromkeys(owners))))
    return items


def waits_on(item: dict, person: str) -> bool:
    """An issue assigned to the person, a pull request requesting their review, or a ready pull request nobody
    was asked to review that they wrote or whose linked issue they own."""
    def has(names):
        return person in (n.casefold() for n in names)
    if item["kind"] == "issue":
        return has(item["assignees"])
    if item["requested"] or item["teams"]:
        return has(item["requested"])
    return has([item["author"] or ""]) or has(item["issue_owners"])


def cmd_queue(a):
    _, repos, chosen = scoped_repos(a)
    gate_label, gate_column = gate_settings(a)
    need_login = not a.all and not a.person
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(chosen) + int(need_login) or 1)) as pool:
        login_f = pool.submit(gh, "api", "user", parse_json=True) if need_login else None
        repo_fs = [pool.submit(queue_items, nwo, gate_label, gate_column) for nwo in chosen]
        person = None if a.all else (a.person or login_f.result()["login"]).lstrip("@")
        items = [i for f in repo_fs for i in f.result() if person is None or waits_on(i, person.casefold())]
    items = ranked(items, repos, [gate_column, "Review"])
    if a.json:
        print(json.dumps(redact_data({"person": person, "items": items}), indent=2))
        return
    head = f"Queue for {person}" if person else "Queue for everyone"
    lines = [f"{head}: {len(items)} waiting" if items else f"{head}: nothing waiting"]
    lines += [line.replace("  ", f"  {i['column']:<10} ", 1) for i in items for line in feed_lines(i)]
    print(redact("\n".join(lines)))


# ---------------------------------------------------------------- defect sweep

SWEEP_DAYS = 7
SWEEP_STATE = Path("scores") / "sweeps.jsonl"
# A fix word in the subject line, whole: "Fixes", not "prefix" or a slug such as fix-session-replay.
FIX_WORD_RE = re.compile(r"(?<![\w-])(?:fix(?:e[sd])?|bug(?:fix)?s?|revert(?:s|ed)?|hotfix(?:es)?|regressions?)(?![\w-])",
                         re.I)
# In-run check fixes and jflow step commits belong to the run that made them.
CHECK_FIX_RE = re.compile(r"(?:^jflow (?:spec|build|check|fix|live|accept|done)\b|\bcheck-\d+\b)", re.I)
# Generated pages every rebuild rewrites: they never count as a file the run and a later commit share.
SWEEP_GENERATED = {"docs/scorecard.md", "docs/overview.html", "docs/roadmap.html"}
# Follow-up commits that are not defects: an automated refresh or rebuild of a generated page, and a retro.
REFRESH_RE = re.compile(r"(?<![\w-])(?:refresh|rebuil[dt])\w*(?![\w-]).*?(?<![\w-])(?:scorecard|overview|roadmap)",
                        re.I)
RETRO_RE = re.compile(r"^retro\s", re.I)
SWEEP_ERRORS = (HqError, OSError, UnicodeError, ValueError, KeyError, TypeError, subprocess.CalledProcessError)


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_time(text) -> dt.datetime:
    """An ISO date or time, UTC when it names no zone. Python 3.9's fromisoformat takes no Z."""
    t = dt.datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def sweep_state(root: Path | None) -> dict:
    """scores/sweeps.jsonl as {(repo, slug): entry}; a bad line warns and is skipped."""
    path = root / SWEEP_STATE if root else None
    if not path or not path.exists():
        return {}
    state = {}
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            e = json.loads(line)
            state[(e["repo"], e["slug"])] = e
        except (ValueError, TypeError, KeyError) as err:
            scores_warn(f"{path}:{n}", err)
    return state


def sweep_status(done: dict, key: tuple, swept, now: dt.datetime) -> str | None:
    """swept, open while the days after done run, due after them; None when done has no readable time."""
    if key in swept:
        return "swept"
    try:
        return "open" if parse_time(done.get("at", "")) + dt.timedelta(days=SWEEP_DAYS) > now else "due"
    except ValueError:
        return None


def sweep_matches(run: dict, commits) -> list[dict]:
    """The commits in the days after done that touch a file the run changed and carry a fix signal: a fix
    word in the subject, or the run's #N or slug anywhere in the message.
    `commits` yields dicts with sha, at (when the commit reached the default branch), message and a files()
    callable, read only for a signalled commit. `own` holds the run's commits, and its merge or squash commit."""
    done_at = run["done_at"]
    ref = re.compile(rf"(?<![\w/.-])#{run['number']}(?!\d)" if run.get("number")
                     else rf"(?<![\w-]){re.escape(run['slug'])}(?![\w-])")
    # This run's own jflow commits, such as `jflow done <slug>` after the done record.
    own_jflow = re.compile(rf"^jflow \w+ {re.escape(run['slug'])}(?![\w-])", re.I)
    out = []
    for c in commits:
        message = c["message"]
        if c["sha"] in run["own"] or not done_at < c["at"] <= done_at + dt.timedelta(days=SWEEP_DAYS):
            continue
        subject = message.split("\n", 1)[0]
        if own_jflow.search(subject) or CHECK_FIX_RE.search(subject) or RETRO_RE.match(subject):
            continue
        if REFRESH_RE.search(subject) and not FIX_WORD_RE.search(subject):
            continue
        if (FIX_WORD_RE.search(subject) or ref.search(message)) and c["files"]() & run["files"]:
            out.append(c)
    return out


def run_files(names) -> set:
    """The files a run changed, without its own .jflow/ run folder and the generated pages."""
    return {n for n in names if n and not n.startswith(".jflow/") and n not in SWEEP_GENERATED}


def local_git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          errors="replace").stdout


def local_names(text: str) -> set:
    """`--name-only` output as whole paths; the git calls set core.quotePath=false, so a path keeps its spaces."""
    return set(filter(None, text.splitlines()))


def local_commits(repo: Path, since: dt.datetime, until: dt.datetime):
    """Commits that reached the checkout's default branch, origin/HEAD else HEAD, in the window: each
    first-parent commit, and for a merge each commit it brought in, all dated by their arrival."""
    ref = "origin/HEAD" if subprocess.run(["git", "-C", str(repo), "rev-parse", "-q", "--verify", "origin/HEAD"],
                                          capture_output=True).returncode == 0 else "HEAD"

    def log(*revs):
        out = local_git(repo, "-c", "core.quotePath=false", "log", "--no-merges", "--no-renames", "--name-only",
                        "--format=%x1e%H%x1f%B%x1f", *revs)
        for chunk in out.split("\x1e")[1:]:
            sha, message, names = chunk.split("\x1f")
            yield dict(sha=sha, message=message.strip(), files=lambda names=names: local_names(names))

    for line in local_git(repo, "log", "--first-parent", f"--since={since.isoformat()}",
                          f"--until={until.isoformat()}", "--format=%H %cI %P", ref).splitlines():
        sha, at, *parents = line.split()
        for c in log(f"{parents[0]}..{sha}" if len(parents) > 1 else f"{sha}^!" if parents else sha):
            yield dict(c, at=parse_time(at))


def github_commits(nwo: str, branch: str, since: dt.datetime, until: dt.datetime):
    """Commits that reached the repo's default branch in the window, as in local_commits: the branch's
    first-parent history from its head, each merge expanded into the commits it brought in, all dated by
    their arrival. Files are fetched one commit at a time. The head is read first and the list starts from its
    SHA, so a push between the two calls cannot hide the window; a head the list should hold but lacks raises."""
    def files(sha):
        detail = gh("api", f"repos/{nwo}/commits/{sha}", parse_json=True)
        return {n for f in detail.get("files") or [] for n in (f.get("filename"), f.get("previous_filename")) if n}

    def commit(c, at):
        return dict(sha=c["sha"], at=at, message=(c["commit"].get("message") or "").strip(),
                    files=lambda sha=c["sha"]: files(sha))

    # Every commit dated since the window opened; the first-parent walk stops at the first one before it.
    head = gh("api", f"repos/{nwo}/branches/{quote(branch, safe='')}", parse_json=True)["commit"]
    sha = head["sha"]
    listed = {c["sha"]: c for c in gh_paged(f"repos/{nwo}/commits", f"sha={sha}", f"since={since.isoformat()}",
                                            "per_page=100")}
    if sha not in listed and (listed or parse_time(head["commit"]["committer"]["date"]) >= since):
        raise HqError(f"the {branch} head {sha[:7]} is missing from its commit list")
    while sha in listed:
        c = listed[sha]
        at, parents = parse_time(c["commit"]["committer"]["date"]), c.get("parents") or []
        if at <= until:
            if len(parents) < 2:
                yield commit(c, at)
            else:
                brought = gh("api", f"repos/{nwo}/compare/{parents[0]['sha']}...{sha}", parse_json=True)
                for b in brought.get("commits") or []:
                    if len(b.get("parents") or []) < 2:
                        yield commit(b, at)
        sha = parents[0]["sha"] if parents else None


def escaped_record(c: dict, nwo: str | None, now: dt.datetime) -> dict:
    """The run.jsonl line `jflow.py escaped` writes: v, step, at, sha, text and ref, secrets redacted."""
    subject = redact(c["message"].splitlines()[0] if c["message"] else "")
    return {"v": 1, "step": "escaped", "at": now.isoformat(timespec="seconds"), "sha": c["sha"],
            "text": f"hq sweep: {subject} ({c['sha'][:7]})",
            "ref": f"https://github.com/{nwo}/commit/{c['sha']}" if nwo else c["sha"]}


def sweep_file_runs(checkout: Path, warn=scores_warn):
    """The checkout's finished .jflow/<slug>/ runs, as sweep dicts."""
    nwo = git_origin(checkout)
    for run in sorted((checkout / ".jflow").iterdir()) if (checkout / ".jflow").is_dir() else []:
        log = run / "run.jsonl"
        if not log.is_file():
            continue
        records = [r for n, line in enumerate(log.read_text(encoding="utf-8").splitlines(), 1) if line.strip()
                   for r in parse_record(line, f"{log}:{n}", warn)]
        done = next((r for r in reversed(records) if r["step"] == "done"), None)
        if not done:
            continue
        base = re.search(r"^Base:\s*(\S+)", (run / "spec.md").read_text(encoding="utf-8"), re.M) \
            if (run / "spec.md").is_file() else None

        def write(record, log=log):
            text = log.read_text(encoding="utf-8")
            with log.open("a", encoding="utf-8") as f:
                f.write(("\n" if text and not text.endswith("\n") else "") + json.dumps(record) + "\n")

        def detail(base=base, done=done):
            if not base or not done.get("sha"):
                raise ValueError("spec.md has no Base line or the done record has no sha")
            span = f"{base[1]}..{done['sha']}"
            return (run_files(local_names(local_git(checkout, "-c", "core.quotePath=false", "diff", "--no-renames",
                                                    "--name-only", span))),
                    set(local_git(checkout, "rev-list", span).split()) | {done["sha"]})

        yield dict(repo=nwo or checkout.name, slug=run.name, records=records, done=done, nwo=nwo, detail=detail,
                   commits=lambda since, until: local_commits(checkout, since, until), write=write,
                   where=f"{nwo or checkout.name} {run.name}")


def sweep_github_runs(nwo: str, warn=scores_warn):
    """The repo's finished GitHub-mode #N runs, as sweep dicts. A record goes to the run's pull request,
    else its issue."""
    def lost(where, e):
        raise HqError(f"{where}: {e}")

    runs, bases, current, merged, _ = github_records(nwo, lambda text, where: parse_record(text, where, warn),
                                                     lost)
    branch = None
    for issue in sorted(runs):
        done = next((r for r in reversed(runs[issue]) if r["step"] == "done"), None)
        if not done:
            continue
        branch = branch or gh("api", f"repos/{nwo}", parse_json=True)["default_branch"]
        target = current.get(issue, issue)

        def write(record, target=target):
            body = f"<!-- jflow:record v1 sha={record['sha']} -->\n```json\n{json.dumps(record)}\n```\n"
            gh("api", f"repos/{nwo}/issues/{target}/comments", "-f", f"body={body}")

        def detail(issue=issue, done=done):
            if not bases.get(issue) or not done.get("sha"):
                raise ValueError("the spec has no Base line or the done record has no sha")
            cmp = gh("api", f"repos/{nwo}/compare/{bases[issue]}...{done['sha']}", parse_json=True)
            return (run_files(n for f in cmp.get("files") or [] for n in (f.get("filename"), f.get("previous_filename"))),
                    {c["sha"] for c in cmp.get("commits") or []} | {done["sha"], merged.get(current.get(issue))} - {None})

        yield dict(repo=nwo.casefold(), slug=f"#{issue}", number=issue, records=runs[issue],
                   done=done, nwo=nwo, detail=detail, write=write, where=f"{nwo}#{issue}",
                   commits=lambda since, until, branch=branch: github_commits(nwo, branch, since, until))


def sweep_targets(root: Path, targets: list[str]):
    """(label, runs) per target: a path sweeps its checkout's file-mode runs; owner/name sweeps the repo's
    GitHub-mode runs and, when it has a local checkout, its file-mode runs too."""
    for target in targets or connected_repos(root):
        if REPO_RE.fullmatch(target) and not Path(target).expanduser().exists():
            checkout = root if git_origin(root) == target.casefold() else None
            if not checkout:
                try:
                    checkout = find_checkout(root, target)
                except HqError:  # a repo with no local checkout still has its GitHub runs swept
                    checkout = None
            yield target, lambda target=target, checkout=checkout: [
                *(sweep_file_runs(checkout) if checkout else []), *sweep_github_runs(target)]
        else:
            path = Path(target).expanduser().resolve()
            if not path.is_dir():
                raise HqError(f"{target} is not a directory or an owner/name repo")
            yield target, lambda path=path: list(sweep_file_runs(path))


def cmd_sweep(a):
    root = find_root(a.root).resolve()
    now = parse_time(a.now) if a.now else utc_now()
    h = sys.modules[__name__]
    cache: dict = {}
    _, classified = _preflight_targets(root, a.targets, cache)
    pub_state, state_path = sweep_state(root), root / SWEEP_STATE
    priv_state = privacy.read_private_sweep_state(h, root) if any(v == "restricted" for _, v, _, _, _ in classified) else {}
    pub_counts, priv_counts, failed = defaultdict(int), defaultdict(int), False
    restricted_sources = 0

    def quiet_warn(_where, _err):
        print("warning: restricted source record skipped", file=sys.stderr)

    for target, verdict, checkout, nwo, missing in classified:
        if missing:
            raise HqError(f"{target} is not a directory or an owner/name repo")
        restricted = verdict == "restricted"
        if restricted:
            restricted_sources += 1
        warn = quiet_warn if restricted else scores_warn
        try:
            if nwo and REPO_RE.fullmatch(target) and not Path(target).expanduser().exists():
                found = [*(sweep_file_runs(checkout, warn=warn) if checkout else []), *sweep_github_runs(nwo, warn=warn)]
            else:
                found = list(sweep_file_runs(checkout, warn=warn))
        except SWEEP_ERRORS as e:
            if restricted:
                print("warning: restricted source sweep failed; not swept", file=sys.stderr)
            else:
                print(redact(f"warning: {target}: {getattr(e, 'stderr', '') or e}; not swept"), file=sys.stderr)
            failed = True
            continue
        state = priv_state if restricted else pub_state
        counts = priv_counts if restricted else pub_counts
        for run in found:
            key = (run["repo"], run["slug"])
            if key in state:
                counts["already swept"] += 1
                continue
            try:
                done_at = parse_time(run["done"].get("at", ""))
                if done_at + dt.timedelta(days=SWEEP_DAYS) > now:
                    counts["still open"] += 1
                    continue
                files, own = run["detail"]()
                matches = sweep_matches(dict(run, done_at=done_at, files=files, own=own),
                                        run["commits"](done_at, done_at + dt.timedelta(days=SWEEP_DAYS)))
                logged = {v for r in run["records"] if r["step"] == "escaped" for v in (r.get("sha"), r.get("ref"))}
                new = [c for c in matches if not any(isinstance(v, str) and c["sha"] in v for v in logged)]
                for c in new:
                    record = escaped_record(c, run["nwo"], now)
                    if not restricted:
                        print(f"{run['where']}: {'would log' if a.dry_run else 'logged'} {record['text']}")
                    if not a.dry_run:
                        run["write"](record)
            except SWEEP_ERRORS as e:
                if restricted:
                    print("warning: restricted source sweep failed; not swept", file=sys.stderr)
                else:
                    print(redact(f"warning: {run['where']}: {getattr(e, 'stderr', '') or e}; not swept"), file=sys.stderr)
                failed = True
                continue
            counts["swept"] += 1
            counts["escaped"] += len(new)
            entry = {"v": 1, "repo": run["repo"], "slug": run["slug"], "done_at": run["done"]["at"],
                     "swept_at": now.isoformat(timespec="seconds"), "escaped": [c["sha"] for c in matches]}
            state[key] = entry
            if not a.dry_run:
                if restricted:
                    privacy.append_private_sweep_entry(h, root, entry)
                else:
                    state_path.parent.mkdir(exist_ok=True)
                    with state_path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(entry) + "\n")
    verb = "would sweep" if a.dry_run else "swept"
    print(f"{verb} {pub_counts['swept']} runs and {'would log' if a.dry_run else 'logged'} {pub_counts['escaped']} escaped "
          f"defects; {pub_counts['still open']} still inside {SWEEP_DAYS} days of done, "
          f"{pub_counts['already swept']} already swept")
    if a.anonymous_counts and restricted_sources:
        print(f"anonymous counts: {restricted_sources} restricted source(s), {verb} {priv_counts['swept']} run(s), "
              f"{'would log' if a.dry_run else 'logged'} {priv_counts['escaped']} escaped defect(s)")
    if failed:
        raise SystemExit(1)


def cmd_learn(a):
    """Every `hq learn` subcommand runs brain.py learn, which owns `wiki/lessons/`, in the factory's own brain."""
    layers = BrainLayers(a, brain_root(a.root))
    if a.learn_cmd == "search":
        layers.readable()
        found = layers.search(["learn", "search"], [*(["--all"] if a.all else []), "--", *a.keywords])
        for hit in found:
            print(f"{hit['ref']} [{' | '.join(x for x in (hit['layer'], hit.get('status')) if x)}] {hit['title']}")
            if hit.get("summary"):
                print(f"    {hit['summary']}")
        return
    brain = layers.writable(f"hq learn {a.learn_cmd}")
    # Values go as --opt=value and operands after --, so a value that looks like an option stays a value.
    def opts(**values):
        return [f"--{k.replace('_', '-')}={v}" for k, vs in values.items() for v in ([vs] if isinstance(vs, str) else vs)]

    argv = [a.learn_cmd]
    if a.learn_cmd == "new":
        tags = [t.strip() for part in a.tags for t in part.split(",") if t.strip()]
        argv += [*opts(title=a.title, by=a.by, symptom=a.symptom, cause=a.cause, fix=a.fix, source=a.source),
                 *(["--tags", *tags] if tags else []), *(["--force"] if a.force else [])]
    elif a.learn_cmd in ("confirm", "promote", "retire"):
        argv += [*opts(source=a.source), *(opts(to=a.to) if a.learn_cmd == "promote" else []), "--", a.file]
    elif a.learn_cmd == "report" and a.stale_days is not None:
        argv += [f"--stale-days={a.stale_days}"]
    code = run_brain(layers.script(), brain, "learn", *argv).returncode
    if code:
        raise SystemExit(code)


# ---------------------------------------------------------------- builder challenger trials

TRIALS_LOG = Path("scores") / "trials.jsonl"
TRIAL_STATUSES = ("active", "won", "lost", "tie", "vetoed")
TRIAL_ENDED = ("lost", "tie", "vetoed")  # a candidate with one of these, unchanged, is not tried again
TRIAL_HORIZON = {"challenger": 20, "incumbent": 40}
TRIAL_SHARE = 3  # one in three eligible runs goes to the challenger
TRIAL_SE = 2  # a gap counts once it passes this many standard errors
VETO_RUNS = 2  # challenger check-cap hits or escaped-defect runs before a veto
VETO_GAP = 0.20  # ... and their rate over the incumbent's
TRIAL_LANE = "jflow"  # the only lane a challenger runs in
ZERO_HUMAN_MERGE = "zero-human-merge"
TRIAL_PIN = "trial.json"  # in <worktree-git-dir>/jflow/<N>/: the run's arm, kept across reruns
TRIAL_CONFIG = "trial-config.json"  # beside it: the jflow config conductor gets through JFLOW_CONFIG
ROSTER_CONFIG = "roster-config.json"  # beside it: generated from roster.yml and hq.yml for non-trial runs
POOL_KEYS = ("harness", "model", "vendor")
RUN_LINE_RE = re.compile(r"(?im)^\s*[-*]\s+\*\*Run:\*\*\s*`?([\w-]+)")
# Proof-row strata: a run whose row count is unknown counts with the small ones.
TRIAL_STRATA = (("<= 7 rows", lambda n: n is None or n <= 7), (">= 8 rows", lambda n: n is not None and n >= 8))
TRIAL_METRICS = (("corrections", "Corrections per run"), ("escaped", "Escaped-defect rate"),
                 ("cost", "Whole-loop cost (USD)"))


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


def trial_errors(r) -> list[str]:
    """What is wrong with one scores/trials.jsonl line, by field name only."""
    if not isinstance(r, dict):
        return ["not a JSON object"]
    errors = [] if r.get("v") == 1 else ["v must be 1"]
    errors += [f"{k} must be a non-empty string" for k in ("trial_id", "started_at", "skill_hash")
               if not isinstance(r.get(k), str) or not r[k]]
    for k in ("incumbent", "challenger", "checker"):
        seat = r.get(k)
        if not isinstance(seat, dict) or any(not isinstance(seat.get(f), str) or not seat[f]
                                             for f in ("model", "vendor", "effort")):
            errors.append(f"{k} must be a seat with model, vendor and effort")
    horizon = r.get("horizon")
    if not isinstance(horizon, dict) or any(type(horizon.get(arm)) is not int or horizon[arm] < 1
                                            for arm in TRIAL_HORIZON):
        errors.append("horizon must give challenger and incumbent run counts")
    if r.get("status") not in TRIAL_STATUSES:
        errors.append(f"status must be one of {', '.join(TRIAL_STATUSES)}")
    elif r["status"] != "active":
        errors += [f"{k} must be a non-empty string once the trial is closed" for k in ("ended_at", "verdict")
                   if not isinstance(r.get(k), str) or not r[k]]
        if not isinstance(r.get("summary"), dict):
            errors.append("summary must be an object once the trial is closed")
        if r["status"] == "vetoed" and (not isinstance(r.get("veto_reason"), str) or not r["veto_reason"]):
            errors.append("veto_reason must say why the trial was vetoed")
    return errors


def read_trials(root: Path) -> list[dict]:
    """The valid scores/trials.jsonl lines in order; a bad line warns and is skipped."""
    path = root / TRIALS_LOG
    if not path.is_file():
        return []
    lines = []
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            r = None
        problems = trial_errors(r)
        if problems:
            scores_warn(f"{TRIALS_LOG.as_posix()}:{n}", "; ".join(problems))
            continue
        lines.append(r)
    return lines


def trial_states(lines: list[dict]) -> list[dict]:
    """Each trial as its newest line, in the order the trials started."""
    latest = {}
    for r in lines:
        latest[r["trial_id"]] = r
    return list(latest.values())


def check_trials(root: Path) -> list[str]:
    """scores/trials.jsonl: secrets, each line a valid trial record, and at most one active trial."""
    path = root / TRIALS_LOG
    if not path.is_file():
        return []
    errors = check_secrets(root, [path])
    valid = []
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            errors.append(f"{TRIALS_LOG.as_posix()}:{n}: not valid JSON")
            continue
        problems = trial_errors(r)
        errors += [f"{TRIALS_LOG.as_posix()}:{n}: {p}" for p in problems]
        valid += [] if problems else [r]
    active = [t["trial_id"] for t in trial_states(valid) if t["status"] == "active"]
    if len(active) > 1:
        errors.append(f"{TRIALS_LOG.as_posix()}: {len(active)} trials are active ({', '.join(active)}); "
                      "at most one may run at a time")
    return errors


def active_trial(root: Path) -> dict | None:
    return next((t for t in trial_states(read_trials(root)) if t["status"] == "active"), None)


def append_trial(path: Path, record: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    with path.open("a", encoding="utf-8") as f:
        f.write(("\n" if text and not text.endswith("\n") else "") + json.dumps(redact_data(record)) + "\n")


def lane_effort(root: Path, lane: str = TRIAL_LANE) -> str | None:
    lanes = load_instance(root).get("lanes")
    lanes = lanes if isinstance(lanes, dict) else DEFAULT_LANES
    entry = lanes.get(lane) if isinstance(lanes.get(lane), dict) else {}
    return entry.get("effort") or DEFAULT_LANES.get(lane, {}).get("effort")


def trial_seat(seat: dict, effort: str | None = None) -> dict:
    return {"harness": seat.get("harness"), "model": seat.get("model"), "vendor": seat.get("vendor"),
            "effort": effort or seat.get("effort")}


def skill_hash(lines: list[dict]) -> str:
    """The installed jflow skill's text, hashed; else the newest trial's, so a machine without the skill, such as CI,
    never re-queues a finished candidate; else unknown."""
    for d in SKILL_DIRS:
        folder = Path(d).expanduser() / "jflow"
        if (folder / "SKILL.md").is_file():
            files = [folder / "SKILL.md", *sorted((folder / "references").glob("*.md")),
                     *[folder / n for n in ("flow.json", "config.json") if (folder / n).is_file()]]
            return hashlib.sha256(b"".join(p.read_bytes() for p in files)).hexdigest()[:12]
    return lines[-1]["skill_hash"] if lines else "unknown"


def queue_trial(root: Path, hash_: str | None = None, now: dt.datetime | None = None) -> dict | None:
    """Start a trial for the first untried seats.build.pool candidate when none is active; returns its line."""
    lines = read_trials(root)
    states = trial_states(lines)
    if any(t["status"] == "active" for t in states):
        return None
    seats = load_roster(root).get("seats") or {}
    build, check = seats.get("build") or {}, seats.get("check") or {}
    hash_ = hash_ or skill_hash(lines)
    effort = lane_effort(root)
    incumbent = trial_seat(build, effort)
    for entry in build.get("pool") or []:
        challenger = trial_seat(entry, effort)
        if any(t["status"] in TRIAL_ENDED and same_model(t["incumbent"], incumbent)
               and same_model(t["challenger"], challenger) and t["challenger"]["effort"] == effort
               and t["skill_hash"] == hash_ for t in states):
            continue
        started = (now or utc_now()).isoformat(timespec="seconds")
        record = {"v": 1, "trial_id": f"t{started[:10].replace('-', '')}-"
                                      f"{digest(incumbent, challenger, hash_, started)[:8]}",
                  "started_at": started, "incumbent": incumbent, "challenger": challenger,
                  "checker": trial_seat(check), "horizon": dict(TRIAL_HORIZON), "skill_hash": hash_,
                  "status": "active"}
        append_trial(root / TRIALS_LOG, record)
        return record
    return None


def trial_bucket(trial_id: str, repo: str, number: int) -> str:
    """The arm a hash of the trial and the issue picks: the same answer on every machine, every time."""
    n = int(hashlib.sha256(f"{trial_id}|{repo.casefold()}|{number}".encode()).hexdigest(), 16)
    return "challenger" if n % TRIAL_SHARE == 0 else "incumbent"


def issue_facts(root: Path, repo: str, number: int, lane: str | None, zero_human_merge: bool) -> dict:
    """The lane and zero-human-merge flag routing reads: the flags first, then the issue's `- **Run:**` line, then
    hq.yml default_lane; the `zero-human-merge` label counts whatever the flags say. An issue that cannot be read
    routes to the incumbent."""
    facts = {"lane": lane, "zero_human_merge": zero_human_merge, "unread": None}
    try:
        issue = gh("issue", "view", str(number), "--repo", repo, "--json", "body,labels", parse_json=True)
        if facts["lane"] is None:
            m = RUN_LINE_RE.search(issue.get("body") or "")
            facts["lane"] = m[1] if m else None
        facts["zero_human_merge"] |= ZERO_HUMAN_MERGE in label_names(issue)
    except HqError as e:
        facts["unread"] = str(e).splitlines()[0] if str(e) else "gh failed"
    facts["lane"] = facts["lane"] or load_instance(root).get("default_lane") or DEFAULT_LANE
    return facts


def route_trial(trial: dict, repo: str, number: int, facts: dict) -> dict:
    """{arm, selection_policy, reason} for one issue under the active trial."""
    if facts.get("unread"):
        arm, reason = "incumbent", f"issue unreadable ({facts['unread']}), so the incumbent builds"
    elif facts["lane"] != TRIAL_LANE:
        arm, reason = "incumbent", f"lane {facts['lane']} never runs a challenger"
    elif facts["zero_human_merge"]:
        arm, reason = "incumbent", "zero-human-merge work never runs a challenger"
    else:
        arm = trial_bucket(trial["trial_id"], repo, number)
        return {"trial_id": trial["trial_id"], "repo": repo, "number": number, "lane": facts["lane"], "arm": arm,
                "selection_policy": arm, "eligible": True, "reason": f"hash of {trial['trial_id']}, {repo} and #{number}"}
    return {"trial_id": trial["trial_id"], "repo": repo, "number": number, "lane": facts["lane"], "arm": arm,
            "selection_policy": arm, "eligible": False, "reason": reason}


def recorded_seat(record: dict, live: dict) -> dict:
    """A seat the trial recorded, as jflow takes it. Its fallback is the live roster seat's when that is still the
    recorded model, else the live seat itself, so an edited roster.yml never changes the model a trial compares."""
    fallback = live.get("fallback") if same_model(live, record) else live
    return {"model": record["model"], "vendor": record["vendor"], "effort": record["effort"],
            "fallback": jflow_seat(fallback)}


def trial_config(root: Path, repo: str, trial: dict, arm: str, eligible: bool) -> dict:
    """The jflow config one run gets: the repo's full roster runtime config with the check seat and, when eligible,
    the arm's builder as the trial recorded them, with the incumbent behind a challenger as its fallback. A run off
    the trial keeps the repo's roster build seat."""
    roster = load_roster(root)
    config = runtime_jflow_config(roster, repo, root)
    merged = {**roster["seats"], **roster_repo(roster, repo).get("seats", {})}
    build = config["seats"]["build"]
    if eligible:
        build = recorded_seat(trial["incumbent"], merged["build"])
        if arm == "challenger":
            c = trial["challenger"]
            build = {"model": c["model"], "vendor": c["vendor"], "effort": c["effort"], "fallback": build}
    check = recorded_seat(trial["checker"], merged["check"])
    config["seats"].update({"build": build, "check": check, "fix": build, "live": build, "accept": build})
    if "done" not in merged:
        config["seats"]["done"] = build
    config["other_vendor"] = resolve_other_vendor(
        config["other_vendor"], check["vendor"], config["different_vendors"], config["seats"], merged, roster)
    return config


def complete_trial_config(root: Path, repo: str, existing: dict) -> dict:
    """Fill roster fields missing from an existing pinned trial-config.json while preserving its pinned seats."""
    roster = load_roster(root)
    base = runtime_jflow_config(roster, repo, root)
    merged = {**roster["seats"], **roster_repo(roster, repo).get("seats", {})}
    cur_seats = existing.get("seats") if isinstance(existing.get("seats"), dict) else {}
    build = cur_seats.get("build", base["seats"]["build"])
    check = cur_seats.get("check", base["seats"]["check"])
    seats = {
        "spec": cur_seats.get("spec", base["seats"]["spec"]),
        "build": build,
        "check": check,
        "fix": cur_seats.get("fix", build),
        "live": cur_seats.get("live", build),
        "accept": cur_seats.get("accept", build),
        "done": cur_seats.get("done", base["seats"]["done"] if "done" in merged else build),
    }
    different = existing["different_vendors"] if "different_vendors" in existing else base["different_vendors"]
    other = existing["other_vendor"] if "other_vendor" in existing else base["other_vendor"]
    other = resolve_other_vendor(other, check["vendor"], different, seats, merged, roster)
    return {
        "schema_version": 1,
        "seats": seats,
        "different_vendors": different,
        "other_vendor": other,
        "knowledge": existing["knowledge"] if "knowledge" in existing else base["knowledge"],
    }


def run_dir(worktree: Path, number: int) -> Path:
    return Path(git("-C", str(worktree), "rev-parse", "--absolute-git-dir").strip()) / "jflow" / str(number)


def pin_trial(root: Path, repo: str, number: int, worktree: Path, lane: str | None = None,
              zero_human_merge: bool = False, *, preserve_runtime_config: bool = False) -> dict | None:
    """The run's pinned arm: the one a first launch wrote, else a new one under the active trial, else None. A pin
    outlives the trial, so a rerun after the trial closes keeps its builder; a run conductor started before the trial
    gets none, so it never changes builder halfway."""
    folder = run_dir(worktree, number)
    pin = folder / TRIAL_PIN
    if pin.is_file():
        try:
            data = parse_json(pin.read_text(encoding="utf-8"))
            cfg_path = folder / TRIAL_CONFIG
            if isinstance(data, dict) and cfg_path.is_file():
                if not preserve_runtime_config:
                    existing = parse_json(cfg_path.read_text(encoding="utf-8"))
                    if isinstance(existing, dict):
                        completed = complete_trial_config(root, repo, existing)
                        if completed != existing:
                            write_runtime_config(cfg_path, completed)
                return dict(data, config_path=str(cfg_path))
        except ValueError:
            pass
    if preserve_runtime_config:
        return None
    trial = active_trial(root)
    if trial is None or (folder / "conductor.jsonl").exists():
        return None
    h = sys.modules[__name__]
    cache: dict = {}
    verdict = privacy.classify_flow(h, privacy.resolve_repo_scope(h, repo, cache),
                                    privacy.resolve_destination_scope(h, root, cache), cache)
    if verdict == "unknown":
        raise HqError(privacy.FAIL_CLOSED_MSG)
    if verdict == "restricted":
        return None
    data = route_trial(trial, repo, number, issue_facts(root, repo, number, lane, zero_human_merge))
    write_runtime_config(folder / TRIAL_CONFIG, trial_config(root, repo, trial, data["arm"], data["eligible"]))
    pin.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return dict(data, config_path=str(folder / TRIAL_CONFIG))


def trial_launch(pin: dict | None) -> tuple[list[str], dict]:
    """conductor's extra arguments and environment for a pinned run; none without a pin."""
    if not pin:
        return [], {}
    return (["--lane", pin["lane"], "--selection-policy", pin["selection_policy"]],
            {"JFLOW_CONFIG": pin["config_path"]})


def conduct_launch(root: Path, repo: str, number: int, worktree: Path, lane: str | None = None,
                   zero_human_merge: bool = False, roster: dict | None = None, *,
                   preserve_runtime_config: bool = False,
                   pinned_config: Path | None = None) -> tuple[dict | None, list[str], dict]:
    """(trial_pin, extra_args, env) for launching conductor on repo#number in worktree.
    A pinned builder trial keeps precedence; otherwise an instance with roster.yml writes a fresh runtime config
    in the worktree's jflow folder and passes it through JFLOW_CONFIG."""
    if preserve_runtime_config:
        pin = pin_trial(root, repo, number, worktree, lane, zero_human_merge, preserve_runtime_config=True)
        extra, _ = trial_launch(pin)
        env = {"JFLOW_CONFIG": str(pinned_config)} if pinned_config is not None else {}
        return pin, extra, env
    if roster is None:
        return None, [], {}
    pin = pin_trial(root, repo, number, worktree, lane, zero_human_merge)
    extra, env = trial_launch(pin)
    if pin is None:
        path = write_runtime_config(run_dir(worktree, number) / ROSTER_CONFIG, runtime_jflow_config(roster, repo, root))
        env = {"JFLOW_CONFIG": str(path)}
    return pin, extra, env


def read_decisions(root: Path) -> list[dict]:
    return privacy.read_authorized_decisions(sys.modules[__name__], root, include_private=False)


def decision_key(repo: str, target: str) -> tuple[str, str]:
    return str(repo).casefold(), target


def run_key(r: dict) -> tuple[str, str]:
    slug = str(r.get("slug") or "")
    return str(r.get("grp") or "").casefold(), slug if slug.startswith("#") else f".jflow/{slug}"


def trial_arms(trial: dict, rows: list[dict], decisions: list[dict]) -> dict:
    """The trial's finished, healthy jflow-lane runs since it started, by arm, each with the signals evaluation reads:
    human rejections, a check-cap hit and a confirmed escaped defect."""
    try:
        since = parse_time(trial["started_at"])
    except ValueError:
        since = None
    rejects, caps = defaultdict(int), set()
    for d in decisions:
        key = decision_key(d["repo"], d["target"])
        if d["decision"] == "reject":
            rejects[key] += 1
        if d["kind"] == "wait-point" and (d.get("context") or {}).get("point") == "checks allowed":
            caps.add(key)
    checker, effort = trial["checker"], trial["incumbent"]["effort"]
    arms = {"challenger": [], "incumbent": []}
    for r in rows:
        if r.get("status") != "done" or not r.get("healthy") or r.get("lane") != TRIAL_LANE:
            continue
        try:
            if since and parse_time(r.get("start_at") or "") < since:
                continue
        except ValueError:
            continue
        if model_key(r.get("checker_model")) != model_key(checker["model"]) or \
                (r.get("checker_effort") or "") != checker["effort"] or (r.get("builder_effort") or "") != effort:
            continue
        arm = next((a for a in arms if model_key(r.get("builder_model")) == model_key(trial[a]["model"])), None)
        if arm is None:
            continue
        key = run_key(r)
        requested = r["corrections"] - r["fix_rounds"] if None not in (r.get("corrections"), r.get("fix_rounds")) else 0
        arms[arm].append(dict(r, rejections=max(requested, 0) + rejects[key],
                              cap_hit=(r.get("checks") or 0) > 3 or key in caps,
                              escaped_run=r.get("sweep") == "swept" and (r.get("escaped") or 0) > 0))
    return arms


def run_name(r: dict) -> str:
    return f"{r.get('repo')} {r.get('slug')}"


def trial_veto(arms: dict) -> str | None:
    challenger, incumbent = arms["challenger"], arms["incumbent"]
    rejected = [r for r in challenger if r["rejections"]]
    if rejected:
        return f"human rejection on challenger run {', '.join(map(run_name, rejected))}"
    for key, label in (("cap_hit", "check-cap hits"), ("escaped_run", "confirmed escaped-defect runs")):
        hits = [r for r in challenger if r[key]]
        rate = len(hits) / len(challenger) if challenger else 0.0
        base = sum(1 for r in incumbent if r[key]) / len(incumbent) if incumbent else 0.0
        if len(hits) >= VETO_RUNS and rate - base >= VETO_GAP - 1e-9:
            return (f"challenger {label} {len(hits)} of {len(challenger)} ({rate:.0%}) against the incumbent's "
                    f"{base:.0%}: {', '.join(map(run_name, hits))}")
    return None


def stratified(arms: dict, value) -> dict | None:
    """The challenger-minus-incumbent mean difference across Proof-row strata, each stratum with runs on both arms
    weighted by its share of those runs, and its standard error; None when no stratum has both. `unmatched` counts
    the runs in a stratum only one arm has, which the difference cannot see, and `thin` the compared strata where an
    arm has one run, whose variance and so standard error cannot be estimated. Either keeps it from deciding a win."""
    parts, unmatched, thin = [], 0, 0
    for _, fits in TRIAL_STRATA:
        c, i = ([v for r in arms[arm] if fits(r.get("rows")) for v in [value(r)] if v is not None]
                for arm in ("challenger", "incumbent"))
        if c and i:
            thin += min(len(c), len(i)) < 2
            var = sum((variance(x) if len(x) > 1 else 0.0) / len(x) for x in (c, i))
            parts.append((len(c) + len(i), mean(c), mean(i), var))
        else:
            unmatched += len(c) + len(i)
    if not parts:
        return None
    total = sum(p[0] for p in parts)
    w = [p[0] / total for p in parts]
    c_mean, i_mean = (sum(wi * p[k] for wi, p in zip(w, parts)) for k in (1, 2))
    se = math.sqrt(sum(wi * wi * p[3] for wi, p in zip(w, parts)))
    return {"challenger": round(c_mean, 4), "incumbent": round(i_mean, 4), "diff": round(c_mean - i_mean, 4),
            "se": round(se, 4), "unmatched": unmatched, "thin": thin}


def worse(m: dict | None) -> bool:
    return m is not None and m["diff"] > TRIAL_SE * m["se"]


def better(m: dict | None) -> bool:
    return m is not None and m["diff"] < -TRIAL_SE * m["se"]


def evaluate_trial(trial: dict, rows: list[dict], decisions: list[dict], prices: dict) -> dict:
    """The pre-registered rule: {status, verdict, veto_reason, summary}. Status stays active below the horizon unless
    a veto fires, and past it until `hq sweep` has swept a horizon's worth of runs on each arm, so escaped defects
    compare as many runs as the rest. A win needs both quality measures over every run with an estimable standard
    error: a stratum only one arm has, one with a single run on an arm, or no corrections keeps the incumbent."""
    arms = trial_arms(trial, priced(rows, prices), decisions)
    counts = {a: len(v) for a, v in arms.items()}
    summary = {"runs": counts, "strata": {name: {a: sum(1 for r in arms[a] if fits(r.get("rows"))) for a in arms}
                                          for name, fits in TRIAL_STRATA}}
    veto = trial_veto(arms)
    if veto:
        return {"status": "vetoed", "verdict": f"vetoed: {veto}; the incumbent stays", "veto_reason": veto,
                "summary": summary}
    if any(counts[a] < trial["horizon"][a] for a in TRIAL_HORIZON):
        return {"status": "active", "verdict": f"{counts['challenger']} of {trial['horizon']['challenger']} challenger "
                f"and {counts['incumbent']} of {trial['horizon']['incumbent']} incumbent runs", "veto_reason": None,
                "summary": summary}
    every = arms["challenger"] + arms["incumbent"]
    cost_known = all(r.get("cost") is not None for r in every)
    metrics = {"corrections": stratified(arms, lambda r: r.get("corrections")),
               "escaped": stratified(arms, lambda r: float(r["escaped_run"]) if r.get("sweep") == "swept" else None),
               "cost": stratified(arms, lambda r: r.get("cost")) if cost_known else None}
    swept = {a: sum(r.get("sweep") == "swept" for r in arms[a]) for a in arms}
    summary.update(metrics=metrics, cost_known=cost_known, swept=swept)
    corrections, escaped, cost = metrics["corrections"], metrics["escaped"], metrics["cost"]
    blind = [label for key, label in TRIAL_METRICS[:2] for m in [metrics[key]] if m is None or m["unmatched"] or m["thin"]]
    estimable = {key: metrics[key] is not None and not metrics[key]["unmatched"] and not metrics[key]["thin"]
                 for key in metrics}  # only these may decide a loss as well as a win
    if worse(corrections) and estimable["corrections"]:
        status, why = "lost", "corrections regressed beyond 2 standard errors"
    elif any(swept[a] < trial["horizon"][a] for a in TRIAL_HORIZON):
        return {"status": "active", "verdict": f"at the horizon, waiting for `hq sweep`: {swept['challenger']} of "
                f"{trial['horizon']['challenger']} challenger and {swept['incumbent']} of {trial['horizon']['incumbent']} "
                "incumbent runs swept", "veto_reason": None, "summary": summary}
    elif worse(escaped) and estimable["escaped"]:
        status, why = "lost", "escaped defects regressed beyond 2 standard errors"
    elif blind:
        status, why = "tie", (f"{' and '.join(blind).lower()} cannot cover every run with an estimable standard error: "
                              "a Proof-row stratum has runs on one arm only or a single run on an arm, or no run has "
                              "the measure")
    elif better(corrections):
        status, why = "won", "fewer corrections beyond 2 standard errors with no escaped-defect regression"
    elif cost_known and better(cost) and not cost["unmatched"] and not cost["thin"]:
        status, why = "won", "quality held within 2 standard errors and whole-loop cost fell beyond 2 standard errors"
    elif not cost_known:
        status, why = "tie", "quality held, but a trial run has no known price, so cost cannot break the tie"
    else:
        status, why = "tie", "every gap is within 2 standard errors"
    keep = "the challenger replaces the incumbent" if status == "won" else "the incumbent stays"
    return {"status": status, "verdict": f"{status}: {why}; {keep}", "veto_reason": None, "summary": summary}


def trial_table(trial: dict, summary: dict) -> str:
    """The comparison as markdown: each measure's stratified means, difference and 2 standard errors."""
    runs = summary.get("runs") or {}
    lines = [f"Trial `{trial['trial_id']}`: challenger {trial['challenger']['model']} against incumbent "
             f"{trial['incumbent']['model']} at {trial['incumbent']['effort']} effort, checked by "
             f"{trial['checker']['model']} {trial['checker']['effort']}; {runs.get('challenger', 0)} challenger and "
             f"{runs.get('incumbent', 0)} incumbent runs.", "",
             *md_table(["Stratum", "Challenger runs", "Incumbent runs"],
                       [[name, v.get("challenger", 0), v.get("incumbent", 0)]
                        for name, v in (summary.get("strata") or {}).items()]), ""]
    metrics = summary.get("metrics") or {}
    rows = [[label, *((m["challenger"], m["incumbent"], m["diff"], round(TRIAL_SE * m["se"], 4)) if m else
                      ("unknown",) * 4)] for key, label in TRIAL_METRICS for m in [metrics.get(key)]]
    if metrics:
        lines += [*md_table(["Measure", "Challenger", "Incumbent", "Difference", "2 SE"], rows), ""]
    return "\n".join(lines)


def metric_cell(m: dict | None) -> str | None:
    return f"{m['challenger']} vs {m['incumbent']} (±{round(TRIAL_SE * m['se'], 4)})" if m else None


def trials_table(trials: list[dict], rows: list[dict], prices: dict) -> tuple[list[str], list[list]]:
    """The Trials table: each trial's state, its runs so far and, once closed, its comparison and verdict."""
    out = []
    for t in reversed(trials):
        if t["status"] == "active":
            counts = {a: len(v) for a, v in trial_arms(t, priced(rows, prices), []).items()}
            metrics, verdict = {}, "running"
        else:
            summary = t.get("summary") or {}
            counts, metrics, verdict = summary.get("runs") or {}, summary.get("metrics") or {}, t.get("verdict")
        out.append([t["trial_id"], t["status"], t["challenger"]["model"], t["incumbent"]["model"],
                    t["incumbent"]["effort"], f"{counts.get('challenger', 0)} of {t['horizon']['challenger']}",
                    f"{counts.get('incumbent', 0)} of {t['horizon']['incumbent']}",
                    *[metric_cell(metrics.get(k)) for k, _ in TRIAL_METRICS], verdict])
    return (["Trial", "Status", "Challenger", "Incumbent", "Effort", "Challenger runs", "Incumbent runs",
             *[label for _, label in TRIAL_METRICS], "Verdict"], out)


def promote(roster: dict, trial: dict) -> dict:
    """roster.yml with the challenger in seats.build: role and fallback kept, the old incumbent the fallback when the
    fallback was the winner, and the winner out of the pool."""
    roster = json.loads(json.dumps(roster))
    build, won = roster["seats"]["build"], trial["challenger"]
    old = {k: build.get(k) for k in ("harness", "model", "vendor", "effort")}
    fallback = build.get("fallback")
    if same_model(fallback, won):
        fallback = {**old, "fallback": fallback.get("fallback")}
    new = {**({"role": build["role"]} if "role" in build else {}),
           **{k: won[k] for k in ("harness", "model", "vendor", "effort")}, "fallback": fallback}
    pool = [p for p in build.get("pool") or [] if not same_model(p, won)]
    if pool:
        new["pool"] = pool
    roster["seats"]["build"] = new
    return roster


def trial_message(trial: dict, result: dict) -> str:
    return "\n".join([f"Trial {trial['trial_id']}: {result['status']} for {trial['challenger']['model']}", "",
                      result["verdict"], "", trial_table(trial, result["summary"])]).rstrip() + "\n"


def winning_files(root: Path, tree: Path, trial: dict, closing: dict) -> list[str]:
    """Write the promotion into `tree`, a checkout of `root`'s HEAD or the checkout itself; returns the changed files."""
    roster = promote(load_roster(tree), trial)
    (tree / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False, allow_unicode=True, width=120),
                                     encoding="utf-8")
    append_trial(tree / TRIALS_LOG, closing)
    changed = ["roster.yml", TRIALS_LOG.as_posix()]
    own = own_repo(tree)
    if own:
        path = tree / ".jflow" / "config.json"
        want = jflow_config(roster, own, tree)
        if not config_matches(path, want):
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(want, indent=2) + "\n", encoding="utf-8")
            changed.append(".jflow/config.json")
    return changed


def close_trial(root: Path, trial: dict, result: dict, mode: str) -> str:
    """Record a closed trial. A win lands as a local commit or as a pull request from trial/<id>, never in the
    caller's working tree in pr mode; any other verdict appends the closing line, committed in commit mode."""
    closing = {**trial, "status": result["status"], "ended_at": utc_now().isoformat(timespec="seconds"),
               "verdict": result["verdict"], "veto_reason": result["veto_reason"], "summary": result["summary"]}
    message = trial_message(trial, result)

    def run_git(cwd, *args):
        p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
        if p.returncode:
            raise HqError(f"git {' '.join(args[:2])} failed: {(p.stderr or p.stdout).strip()}")
        return p.stdout

    if result["status"] != "won":
        append_trial(root / TRIALS_LOG, closing)
        if mode == "commit":
            run_git(root, "add", "--", TRIALS_LOG.as_posix())
            run_git(root, "commit", "--quiet", "-m", message, "--", TRIALS_LOG.as_posix())
            return f"committed {TRIALS_LOG.as_posix()} at {run_git(root, 'rev-parse', '--short', 'HEAD').strip()}"
        return f"appended the closing line to {TRIALS_LOG.as_posix()}"
    if mode == "commit":
        dirty = run_git(root, "status", "--porcelain", "--", "roster.yml", ".jflow/config.json").strip()
        if dirty:
            raise HqError("roster.yml or .jflow/config.json has uncommitted edits; commit or discard them, or use "
                          "--mode pr")
        changed = winning_files(root, root, trial, closing)
        run_git(root, "add", "--", *changed)
        run_git(root, "commit", "--quiet", "-m", message, "--", *changed)
        return f"committed {', '.join(changed)} at {run_git(root, 'rev-parse', '--short', 'HEAD').strip()}; push it " \
               "when you approve"
    branch = f"trial/{trial['trial_id']}"
    remote = run_git(root, "remote", "get-url", "--push", "origin").strip()  # where the push would land
    # An earlier sync's pull request decides first, even when the human deleted its branch on closing it.
    found = trial_gh(root, "pr", "list", "--head", branch, "--state", "all", "--json", "url,state", "--limit", "1")
    try:
        prs = json.loads(found or "[]")
    except ValueError:
        raise HqError(f"gh pr list printed no JSON list for {branch}") from None
    if prs and prs[0].get("state") == "CLOSED":  # the human turned the promotion down
        why = f"the human closed {prs[0].get('url')} without merging"
        append_trial(root / TRIALS_LOG, {**closing, "status": "vetoed", "veto_reason": why,
                                         "verdict": f"vetoed: {why}; the incumbent stays"})
        return f"{why}, so the trial is vetoed in {TRIALS_LOG.as_posix()} and the incumbent stays"
    if prs and prs[0].get("state") == "MERGED":
        return f"{prs[0].get('url')} is merged; pull it to get the promotion and the closing line"
    if prs:
        return f"{branch} has pull request {prs[0].get('url')}; it waits for your approval"
    # No pull request yet: push the branch unless an earlier sync pushed it before its gh pr create failed.
    if subprocess.run(["git", "-C", str(root), "ls-remote", "--exit-code", "--heads", remote, branch],
                      capture_output=True).returncode != 0:
        tmp = Path(tempfile.mkdtemp(prefix="hq-trial-"))
        tree = tmp / "tree"
        run_git(root, "worktree", "add", "--quiet", "-b", branch, str(tree), "HEAD")
        try:
            changed = winning_files(root, tree, trial, closing)
            run_git(tree, "add", "--", *changed)
            run_git(tree, "commit", "--quiet", "-m", message)
            run_git(tree, "push", "--quiet", "origin", f"{branch}:refs/heads/{branch}")
        finally:
            subprocess.run(["git", "-C", str(root), "worktree", "remove", "--force", str(tree)], capture_output=True)
            subprocess.run(["git", "-C", str(root), "branch", "-D", branch], capture_output=True)
            shutil.rmtree(tmp, ignore_errors=True)
    base = run_git(root, "branch", "--show-current").strip()
    body = message.split("\n", 2)[2] + "\nMerge to promote the challenger; close to keep the incumbent.\n"
    url = trial_gh(root, "pr", "create", "--head", branch, *(["--base", base] if base else []),
                   "--title", message.splitlines()[0], "--body", body)
    return f"opened {url} from {branch}"


def trial_gh(root: Path, *args: str) -> str:
    """gh in the instance, for a trial's pull request; a failure names the pushed branch, which the next sync retries."""
    try:
        out = subprocess.run(["gh", *args], cwd=root, capture_output=True, text=True)
    except FileNotFoundError:
        raise HqError("the gh CLI is not installed; the trial branch is pushed, so open its pull request by hand, "
                      "or rerun once gh is installed") from None
    if out.returncode:
        raise HqError(f"gh {' '.join(args[:2])} failed: {(out.stderr or out.stdout).strip()}; the trial branch is "
                      "pushed, and the next `hq trials sync` retries the pull request")
    return out.stdout.strip()


def trial_rows(root: Path) -> list[dict]:
    """The runs evaluation reads: .hq/scores.db, else every repo live, filtered to root's permitted audience."""
    cache: dict = {}
    db = root / ".hq" / "scores.db"
    if db.exists():
        return scores_read(db, cache=cache)[0]
    print("hint: reading runs live; run `hq scores index` to build .hq/scores.db for a fast local read",
          file=sys.stderr)
    permitted, _ = _preflight_scores_targets(root, scores_repos(root), cache, check_membership=True)
    return scores_collect(permitted, None, swept=set(sweep_state(root)))[0]


def evaluate_active(root: Path, mode: str) -> tuple[dict | None, dict | None, str | None]:
    """(trial, result, what was written) for the active trial; (None, None, None) without one."""
    trial = active_trial(root)
    if trial is None:
        return None, None, None
    result = evaluate_trial(trial, trial_rows(root), read_decisions(root), load_prices(root))
    done = None if result["status"] == "active" else close_trial(root, trial, result, mode)
    return trial, result, done


def cmd_trials(a):
    root = find_root(a.root).resolve()
    if a.trials_cmd == "status":
        lines = read_trials(root)
        if not lines:
            print("no trials yet; add a model to roster.yml seats.build.pool and run `hq trials sync`")
            return
        db = root / ".hq" / "scores.db"
        rows = scores_read(db)[0] if db.exists() else []
        print("\n".join(["Trials", *md_table(*trials_table(trial_states(lines), rows, load_prices(root)))]))
        return
    if a.trials_cmd == "route":
        trial = active_trial(root)
        if trial is None:
            raise HqError("no active trial: every run uses the incumbent build seat")
        h = sys.modules[__name__]
        cache: dict = {}
        dest = privacy.resolve_destination_scope(h, root, cache)
        out = []
        repos = connected_repos(root)
        targets_resolved = [resolve_target(root, target, repos) for target in a.targets]
        verdicts = []
        for repo, number in targets_resolved:
            v = privacy.classify_flow(h, privacy.resolve_repo_scope(h, repo, cache), dest, cache)
            if v == "unknown":
                raise HqError(privacy.FAIL_CLOSED_MSG)
            verdicts.append((repo, number, v))
        for repo, number, v in verdicts:
            if v == "restricted":
                continue
            out.append(route_trial(trial, repo, number, issue_facts(root, repo, number, a.lane, a.zero_human_merge)))
        if a.json:
            print(json.dumps(out, indent=2))
        else:
            for r in out:
                print(f"{r['repo']}#{r['number']}\t{r['arm']}\t{r['reason']}")
        return
    errors, _ = check_roster(root)
    errors += check_trials(root)
    if errors:
        raise HqError("fix these first (`hq check all`):\n" + "\n".join(errors))
    trial, result, done = evaluate_active(root, a.mode)
    if trial:
        print(f"{trial['trial_id']}: {result['verdict']}" + (f"; {done}" if done else ""))
    if a.trials_cmd == "evaluate":
        if trial is None:
            print("no active trial to evaluate")
        return
    if active_trial(root) is None:  # none ran, or this one closed here
        queued = queue_trial(root, a.skill_hash)
        if queued:
            print(f"{queued['trial_id']}: started {queued['challenger']['model']} against "
                  f"{queued['incumbent']['model']} at {queued['incumbent']['effort']} effort; wrote {TRIALS_LOG}")
        elif trial is None:
            print("no untried candidate in roster.yml seats.build.pool")


# ---------------------------------------------------------------- CLI

# ---------------------------------------------------------------- improve-agent: one reviewable change per run

IMPROVE_LOG = Path("scores") / "improvements.jsonl"
IMPROVE_STATES = ("open", "merged", "rejected", "closed")
IMPROVE_CATEGORIES = ("skill", "brain", "pool", "issue")
IMPROVE_FIELDS = ("id", "at", "key", "category", "kind", "repo", "url", "title", "state")
IMPROVE_BRANCH = "improve-agent/"
IMPROVE_TITLE = "improve-agent: "
IMPROVE_MIN_SOURCES = 2  # a failure pattern needs this many runs or sources before it becomes a proposal
IMPROVE_DOC_CHARS = 30_000  # each document the prompt carries is cut to this, so the prompt fits one argument
IMPROVE_DECISIONS = 20  # the newest human decisions the prompt carries, with their reasons
SKILL_IMPACT = "skills/checkup/SKILL-IMPACT.md"
# Paths no improve-agent diff may touch in any category: what judges or reports the change. Reasons name the rule.
IMPROVE_BLOCKED = (
    (lambda p: p.rsplit("/", 1)[-1] == "check.md", "check.md is the checker's instructions"),
    (lambda p: p.startswith("benchmarks/"), "benchmarks/ holds the replay holdout and its scorer"),
    (lambda p: "j-skills-evals" in p or "/evals/" in f"/{p}", "evals are the skills' holdout"),
    (lambda p: p.startswith(".github/workflows/"), "CI workflows run the checks"),
    (lambda p: p.startswith(("cli/", "web/", "tests/")) or p == "pyproject.toml", "hq engine and scorer code"),
    (lambda p: p.startswith("scores/"), "scores/ holds reported results"),
)
IMPROVE_ALLOW = {
    "skill": ("Markdown under skills/, except check.md and evals/", lambda p: p.startswith("skills/") and p.endswith(".md")),
    "brain": ("wiki/lessons/", lambda p: p.startswith("wiki/lessons/")),
    "pool": ("roster.yml, seats.build.pool only", lambda p: p == "roster.yml"),
}


def improvement_errors(r) -> list[str]:
    """What is wrong with one scores/improvements.jsonl line, by field name only."""
    if not isinstance(r, dict):
        return ["not a JSON object"]
    errors = [] if r.get("v") == 1 else ["v must be 1"]
    errors += [f"{k} must be a non-empty string" for k in IMPROVE_FIELDS if not isinstance(r.get(k), str) or not r[k]]
    if r.get("state") not in IMPROVE_STATES:
        errors.append(f"state must be one of {', '.join(IMPROVE_STATES)}")
    if r.get("category") not in IMPROVE_CATEGORIES:
        errors.append(f"category must be one of {', '.join(IMPROVE_CATEGORIES)}")
    if r.get("kind") not in ("pr", "issue"):
        errors.append("kind must be pr or issue")
    return errors


def read_improvements(root: Path) -> list[dict]:
    """The valid ledger lines in order; a bad line warns and is skipped. `hq check all` fails on it."""
    path, out = root / IMPROVE_LOG, []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines() if path.is_file() else [], 1):
        try:
            r = json.loads(line) if line.strip() else None
        except ValueError:
            r = "bad"
        problems = improvement_errors(r) if r is not None else []
        if problems:
            scores_warn(f"{IMPROVE_LOG.as_posix()}:{n}", "; ".join(problems))
        out += [] if problems or r is None else [r]
    return out


def check_improvements(root: Path) -> list[str]:
    """scores/improvements.jsonl: secrets, then each line valid JSON with the required fields."""
    path = root / IMPROVE_LOG
    if not path.is_file():
        return []
    errors = check_secrets(root, [path])
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            errors.append(f"{IMPROVE_LOG.as_posix()}:{n}: not valid JSON")
            continue
        errors += [f"{IMPROVE_LOG.as_posix()}:{n}: {p}" for p in improvement_errors(r)]
    return errors


def improvement_states(lines: list[dict]) -> list[dict]:
    """Each proposal as its newest line."""
    return list({r["id"]: r for r in lines}.values())


def sync_improvements(lines: list[dict]) -> list[dict]:
    """A new line for each open proposal GitHub has closed: a merged pull request is merged, one closed unmerged is
    rejected, a closed issue is closed. A proposal gh cannot read stays open, with a warning."""
    changed = []
    for r in improvement_states(lines):
        if r["state"] != "open":
            continue
        try:
            state = gh(r["kind"], "view", r["url"], "--json", "state", parse_json=True).get("state")
        except (HqError, ValueError, AttributeError) as e:
            scores_warn(r["url"], f"state not synced: {e}")
            continue
        new = {"MERGED": "merged", "CLOSED": "rejected" if r["kind"] == "pr" else "closed"}.get(state)
        if new:
            changed.append({**r, "state": new, "at": utc_now().isoformat(timespec="seconds")})
    return changed


def improve_seat(roster: dict, a) -> dict:
    """roster.yml's spec seat, with --harness, --model and --effort over it."""
    spec = (roster.get("seats") or {}).get("spec")
    seat = {k: spec.get(k) for k in ("harness", "model", "effort")} if isinstance(spec, dict) else {}
    seat.update({k: getattr(a, k) for k in ("harness", "model", "effort") if getattr(a, k)})
    missing = [k for k in ("harness", "model", "effort") if not seat.get(k)]
    if missing:
        raise HqError(f"roster.yml seats.spec gives no {', '.join(missing)}; pass --{' --'.join(missing)}")
    return seat


def improve_argv(root: Path, seat: dict, prompt: str, *, local_endpoint: str | None = None) -> list[str]:
    """The harness's headless command line, its program from harnesses/<harness>.yml `command`."""
    harnesses, _ = load_harnesses(root)
    if seat["harness"] not in harnesses:
        raise HqError(f"harness '{seat['harness']}' has no harnesses/{seat['harness']}.yml")
    cmd = str(harnesses[seat["harness"]]["command"]).split()
    model, effort = seat["model"], seat["effort"]
    codex_extra = policy.codex_local_cli_args(local_endpoint) if local_endpoint else []
    return {
        "claude-code": [cmd[0], "-p", prompt, "--model", model, "--effort", effort, "--permission-mode", "acceptEdits"],
        "codex": [cmd[0], "exec", "-m", model, "-c", f'model_reasoning_effort="{effort}"', *codex_extra,
                  "--sandbox", "workspace-write", prompt],
        "antigravity": [cmd[0], "-p", prompt, "--model", model, "--effort", effort, "--mode", "auto"],
        "copilot-cli": [cmd[0], "-p", prompt, "--model", model_key(model), "--reasoning-effort", effort,
                        "--allow-all-tools"],
    }.get(seat["harness"], [*cmd, prompt])


def improve_index(root: Path) -> tuple[list[dict], list[dict] | None]:
    """(runs, retrieval entries) from .hq/scores.db; an index from before retrieval_entries gives None, unknown use."""
    db = root / ".hq" / "scores.db"
    if not db.exists():
        raise HqError(f"{db} is missing; run `hq scores index` first")
    rows = scores_read(db, filter_scope=False)[0]
    con = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
    try:
        con.row_factory = sqlite3.Row
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'retrieval_entries'").fetchone():
            scores_warn(db, "no retrieval_entries table, so no lesson counts as unused; rerun `hq scores index`")
            return rows, None
        return rows, [dict(r) for r in con.execute("SELECT * FROM retrieval_entries")]
    finally:
        con.close()


def candidate(category: str, repo: str, key: str, title: str, evidence: list[str], **extra) -> dict:
    return {"category": category, "repo": repo, "key": key, "title": title, "evidence": evidence, **extra}


def failure_candidates(rows: list[dict], repo: str) -> list[dict]:
    """Skill edits for failure patterns in at least IMPROVE_MIN_SOURCES finished runs."""
    groups = defaultdict(list)
    for r in rows:
        if r["status"] != "done":
            continue
        name = f"{r['repo']} {r['slug']}"
        if r.get("health_reason"):
            groups[f"unhealthy run: {re.sub(r'[0-9]+', 'N', r['health_reason'])}"].append(name)
        if (r.get("checks") or 0) >= 3:
            groups["hit the three-check cap"].append(name)
        if r.get("escaped"):
            groups["escaped defects after done"].append(name)
    return [candidate("skill", repo, f"failure: {k}", f"repeated failure: {k}", [f"run {n}" for n in v])
            for k, v in sorted(groups.items()) if len(v) >= IMPROVE_MIN_SOURCES]


def promotion_candidates(report: str, repo: str) -> list[dict]:
    """Skill edits for `hq learn report`'s Ready to promote lessons."""
    block = re.search(r"^Ready to promote[^\n]*:\n((?:[ \t]+\S[^\n]*\n?)*)", report, re.M)
    out = []
    for line in block[1].splitlines() if block else []:
        m = re.match(r"\s+(\S+\.md) \((\d+) sources\)", line)
        if m and int(m[2]) >= IMPROVE_MIN_SOURCES:
            out.append(candidate("skill", repo, f"promote: {m[1]}", f"promote lesson {m[1]} into a skill",
                                 [f"hq learn report: {m[1]} has {m[2]} sources"], lesson=m[1]))
    return out


def lesson_date(fm: dict) -> dt.date | None:
    value = fm.get("last-confirmed") or fm.get("created")
    try:
        return value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def unused_lessons(brain: Path, rows: list[dict], entries: list[dict], today: dt.date, max_days: int,
                   min_runs: int) -> list[tuple[str, int]]:
    """(lesson, retrieval-on runs since it was last confirmed) for each active lesson in the factory's own brain
    with no factory-layer retrieval in the last max_days, dated at least max_days ago, and at least min_runs
    `retrieval: on` runs after that date. A lesson's own date stands in for its last use, so a new one gets a chance."""
    def day(text):
        try:
            return dt.date.fromisoformat(str(text)[:10])
        except ValueError:
            return None

    window = today - dt.timedelta(days=max_days)
    used = {str(e["ref"]).split("#")[0] for e in entries
            if e.get("layer") == "factory" and (day(e.get("at")) or today) >= window}
    on = [d for d in (day(r.get("start_at")) for r in rows if r.get("retrieval") == "on") if d]
    out = []
    for path in sorted((brain / "wiki" / "lessons").glob("*.md")):
        rel = path.relative_to(brain).as_posix()
        try:
            fm, _ = split_front_matter(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, yaml.YAMLError):
            continue
        since = lesson_date(fm or {})
        if not fm or fm.get("status") != "active" or not since or since > window or rel in used:
            continue
        runs = sum(d >= since for d in on)
        if runs >= min_runs:
            out.append((rel, runs))
    return out


def untried_builders(root: Path, roster: dict) -> list[dict]:
    """Harness models no build seat, pool entry or trial has used, on a vendor the check seat allows."""
    harnesses, _ = load_harnesses(root)
    seats = roster.get("seats") or {}
    build, check = seats.get("build") or {}, seats.get("check") or {}
    used = [build, build.get("fallback") or {}, *(build.get("pool") or []),
            *[t["challenger"] for t in read_trials(root)]]
    blocked = check.get("vendor") if roster.get("different_vendors") is not False else None
    out = []
    for name, h in sorted(harnesses.items()):
        for vendor, models in h["models"].items():
            for model in models:
                entry = {"harness": name, "model": model, "vendor": vendor}
                if vendor != blocked and not any(same_model(entry, u) for u in used + out):
                    out.append(entry)
    return out


def research_claims(brain: Path) -> list[tuple[str, str]]:
    """(page, claim) for each High-confidence claim in the brain's research that names PRODUCT.md."""
    return [(path.relative_to(brain).as_posix(), line.strip())
            for path in sorted((brain / "wiki" / "research").glob("*.md"))
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
            if "High confidence" in line and "PRODUCT.md" in line]


def claim_title(claim: str) -> str:
    bold = re.search(r"\*\*(.+?)\*\*", claim)
    text = re.sub(r"^\d+\.\s*", "", bold[1] if bold else claim).strip().rstrip(".")
    return IMPROVE_TITLE + (text[:80].rsplit(" ", 1)[0] if len(text) > 80 else text)


def issue_candidates(rows: list[dict], brain: Path | None, repo: str) -> list[dict]:
    """Backlog issues: high-confidence research claims serving PRODUCT.md, then check seats that let escaped
    defects through in at least IMPROVE_MIN_SOURCES runs."""
    out = [candidate("issue", repo, f"research: {page}: {claim[:120]}", claim_title(claim), [f"{page}: {claim}"])
           for page, claim in (research_claims(brain) if brain else [])]
    missed = defaultdict(list)
    for r in rows:
        if r["status"] == "done" and r.get("escaped") and r.get("checker_model"):
            missed[r["checker_model"]].append(f"run {r['repo']} {r['slug']}: {r['escaped']} escaped")
    out += [candidate("issue", repo, f"seat: check {model} escaped", f"{IMPROVE_TITLE}check seat {model} let escaped "
                      f"defects through in {len(runs)} runs", runs)
            for model, runs in sorted(missed.items()) if len(runs) >= IMPROVE_MIN_SOURCES]
    return out


def changed_keys(old, new, at: str = "") -> list[str]:
    """Dotted paths where two YAML values differ."""
    if isinstance(old, dict) and isinstance(new, dict):
        return [p for k in sorted(set(old) | set(new), key=str)
                for p in changed_keys(old.get(k, KeyError), new.get(k, KeyError), f"{at}.{k}" if at else str(k))]
    return [] if old == new else [at or "roster.yml"]


def run_git_in(cwd: Path, *args: str, check: bool = True) -> str:
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, errors="replace")
    if check and p.returncode:
        raise HqError(f"git {' '.join(args[:2])} failed in {cwd}: {(p.stderr or p.stdout).strip()}")
    return p.stdout


def improve_errors(c: dict, tree: Path, start: str, roster: dict, layers) -> list[str]:
    """Why the staged diff in `tree` may not go out for this category; [] when it may. Python decides, not the agent."""
    changed = [p for p in run_git_in(tree, "diff", "--cached", "--name-only", "--no-renames", start).splitlines() if p]
    if not changed:
        return ["the agent changed nothing"]
    label, allowed = IMPROVE_ALLOW[c["category"]]
    errors = []
    for path in changed:
        why = next((w for test, w in IMPROVE_BLOCKED if test(path)), None)
        if why:
            errors.append(f"blocked: {path} ({why})")
        elif not (allowed(path) or (c["category"] == "skill" and path == SKILL_IMPACT)):
            errors.append(f"blocked: {path} is outside the {c['category']} allowlist ({label})")
    if errors:
        return errors
    if c["category"] == "skill":
        seats = roster.get("seats") or {}
        models = [(seats.get(s) or {}).get("model") for s in ("build", "check")]
        lines = run_git_in(tree, "diff", "--cached", "-U0", start, "--", SKILL_IMPACT).splitlines()
        added = [line[1:] for line in lines if line.startswith("+|")]
        if any(line.startswith("-") and not line.startswith("---") for line in lines):
            errors.append(f"blocked: {SKILL_IMPACT} changes or removes an earlier line; a proposal may only add its row")
        if not any(line.strip().strip("|").split("|")[-1].strip() == "proposed" and "Judge:" in line
                   and all(m and m in line for m in models) for line in added):
            errors.append(f"{SKILL_IMPACT}: the diff must add a row with Outcome proposed, a Judge: prediction and the "
                          f"builder and checker models ({', '.join(map(str, models))})")
    elif c["category"] == "brain":
        r = run_brain(layers.script(), tree, "check", capture=True)
        if r.returncode:
            errors.append(f"hq brain check failed: {(r.stderr or r.stdout).strip()[-800:]}")
    else:
        old = parse_yaml(run_git_in(tree, "show", f"{start}:roster.yml")) or {}
        new, _ = read_yaml(tree, tree / "roster.yml")
        keys = [k for k in changed_keys(old, new if isinstance(new, dict) else {}) if k != "seats.build.pool"]
        errors += [f"blocked: roster.yml {k} changed; only seats.build.pool may" for k in keys]
        if not keys:
            errors += [f"hq check all: {e}" for e in check_root(tree, "all")[0]]
    return errors


def improve_checkout(root: Path, c: dict, brain: Path | None) -> Path:
    if c["category"] == "skill":
        return find_checkout(root, c["repo"])
    return brain if c["category"] == "brain" else root


def default_branch(checkout: Path) -> tuple[str, str]:
    """(branch name, start commit) of the checkout's default branch: origin's HEAD, else its current branch."""
    ref = run_git_in(checkout, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", check=False).strip()
    if ref:
        return ref.split("/", 1)[1], run_git_in(checkout, "rev-parse", ref).strip()
    return (run_git_in(checkout, "branch", "--show-current").strip() or "main",
            run_git_in(checkout, "rev-parse", "HEAD").strip())


def improve_prompt(c: dict, roster: dict, ledger: list[dict], docs: dict[str, str], extra: str) -> str:
    seats = roster.get("seats") or {}
    builder, checker = ((seats.get(s) or {}).get("model") for s in ("build", "check"))
    how = {
        "skill": f"Edit the skill Markdown under skills/ that should change, then add one row at the top of the "
                 f"table in {SKILL_IMPACT}: today's date, the skill, the change ending in `Judge: <what the next "
                 f"three runs should show>`, a From cell naming the evidence and the models {builder} (builder) and "
                 f"{checker} (checker), Trial until `3 runs`, and Outcome `proposed`.",
        "brain": "Retire the unused lesson: set its front matter status to retired. `hq brain check` must pass.",
        "pool": "Add one builder to seats.build.pool in roster.yml as a map of harness, model and vendor, and change "
                "nothing else in the file. `hq check all` must pass, so pick a vendor other than the check seat's.",
    }[c["category"]]
    parts = [
        f"You are hq's improve-agent. Make one small change in this git worktree of {c['repo']} that answers the "
        "finding below, then stop.",
        f"Finding: {c['title']}\nEvidence:\n" + "\n".join(f"- {e}" for e in c["evidence"]),
        f"You may edit only: {IMPROVE_ALLOW[c['category']][0]}{' and ' + SKILL_IMPACT if c['category'] == 'skill' else ''}. "
        + how + (f"\n{extra}" if extra else ""),
        "Rules hq enforces in code before anything is pushed:\n"
        "- Never edit scorers, holdouts, benchmarks, evals, check.md, CI workflows, hq engine code or reported results "
        "(scores/, earlier SKILL-IMPACT rows, worklogs).\n"
        "- Do not game the evidence: change the behaviour that caused it, never how it is measured or reported.\n"
        "- Do not commit, push or open pull requests: hq does that after it checks your diff.\n"
        "- Do not repeat a proposal the ledger below shows as rejected.",
        "Past improve-agent proposals, scores/improvements.jsonl:\n"
        + ("\n".join(json.dumps({k: r.get(k) for k in ("key", "title", "state", "url")}) for r in ledger) or "none"),
        *[f"{name}:\n{text[:IMPROVE_DOC_CHARS]}" for name, text in docs.items() if text],
    ]
    return "\n\n".join(parts) + "\n"


def improve_docs(root: Path, c: dict, skills_repo: str | None) -> dict[str, str]:
    """SKILL-IMPACT.md from the j-skills checkout, PRODUCT.md from the target repo and the instance, and the newest
    human decisions."""
    def read(path):
        return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""

    docs = {}
    with contextlib.suppress(HqError):
        if skills_repo:
            docs[f"{skills_repo} {SKILL_IMPACT}"] = read(find_checkout(root, skills_repo) / SKILL_IMPACT)
    with contextlib.suppress(HqError):
        if c["category"] == "skill":
            docs[f"{c['repo']} PRODUCT.md"] = read(find_checkout(root, c["repo"]) / "PRODUCT.md")
    docs["hq instance PRODUCT.md"] = read(root / "PRODUCT.md")
    p_path = privacy.private_decisions_path(sys.modules[__name__], root, create=False)
    has_private = p_path.exists() or p_path.is_symlink()
    permitted_decisions = privacy.read_authorized_decisions(
        sys.modules[__name__], root, include_private=has_private, audience_repo=c["repo"],
    )
    docs["The latest human decisions, scores/decisions.jsonl"] = "\n".join(
        json.dumps({k: d.get(k) for k in ("repo", "target", "kind", "decision", "reason")})
        for d in permitted_decisions[-IMPROVE_DECISIONS:])
    return docs


def append_improvement(root: Path, records: list[dict], message: str) -> None:
    """Append ledger lines and commit only that file, so the instance's other edits and its branch stay as they are."""
    for r in records:
        append_trial(root / IMPROVE_LOG, r)
    if run_git_in(root, "rev-parse", "--is-inside-work-tree", check=False).strip() == "true":
        run_git_in(root, "add", "--", IMPROVE_LOG.as_posix())
        run_git_in(root, "commit", "--quiet", "-m", message, "--", IMPROVE_LOG.as_posix())


def open_improve_pr(repo: str) -> str | None:
    """The url of the repo's open improve-agent pull request, or why gh could not tell; None when it has none."""
    try:
        prs = gh("pr", "list", "--repo", repo, "--state", "open", "--json", "headRefName,url", "--limit", "100",
                 parse_json=True)
    except (HqError, ValueError) as e:
        return f"unknown, since gh could not list its pull requests ({e})"
    return next((p["url"] for p in prs if str(p.get("headRefName", "")).startswith(IMPROVE_BRANCH)), None)


def propose(root: Path, c: dict, seat: dict, roster: dict, ledger: list[dict], layers, skills_repo: str | None,
            open_prs: bool, *, explicit_hq: str | None = None) -> dict | None:
    """Run the agent in a new worktree of the target's default branch, check its diff and, with open_prs, push it and
    open a draft pull request. The checkout's own branch and files are never touched; the worktree and its local
    branch go away afterwards."""
    h = sys.modules[__name__]
    _, route_env, local_endpoint = policy.enforce_improve(h, root, seat, repo=c["repo"], explicit_hq=explicit_hq)
    checkout = improve_checkout(root, c, layers.own)
    base, start = default_branch(checkout)
    branch = f"{IMPROVE_BRANCH}{c['category']}-{utc_now().strftime('%Y%m%d%H%M%S')}"
    if branch == base:
        raise HqError(f"refusing to push to the default branch {base}")
    extra = ""
    if c["category"] == "pool":
        extra = "Untried builders to choose from:\n" + "\n".join(f"- {json.dumps(e)}" for e in c["builders"])
    if c["category"] == "brain":
        extra = f"The lesson to retire: {c['lesson']}"
    prompt = improve_prompt(c, roster, ledger, improve_docs(root, c, skills_repo), extra)
    tmp = Path(tempfile.mkdtemp(prefix="hq-improve-"))
    tree = tmp / "tree"
    run_git_in(checkout, "worktree", "add", "--quiet", "-b", branch, str(tree), start)
    try:
        argv = improve_argv(root, seat, prompt, local_endpoint=local_endpoint)
        print(f"hq improve: {seat['harness']} {seat['model']} {seat['effort']} works on {c['repo']} in {tree}",
              file=sys.stderr)
        sys.stdout.flush()
        env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
        env.update(route_env)
        try:
            r = subprocess.run(argv, cwd=tree, env=env, capture_output=True, text=True, errors="replace")
        except FileNotFoundError:
            raise HqError(f"{argv[0]} is not installed; the {seat['harness']} harness cannot run") from None
        if r.returncode:
            raise HqError(f"{argv[0]} exited {r.returncode}: {(r.stderr or r.stdout).strip()[-800:]}")
        run_git_in(tree, "add", "-A")
        errors = improve_errors(c, tree, start, roster, layers)
        diff = run_git_in(tree, "diff", "--cached", "--no-color", "--no-ext-diff", start)
        print(f"Proposal ({c['category']} in {c['repo']}): {c['title']}")
        print("\n".join(f"  {e}" for e in c["evidence"]))
        print(diff, end="" if diff.endswith("\n") or not diff else "\n")
        if errors:
            raise HqError("candidate rejected before any push or pull request:\n" + "\n".join(errors))
        if not open_prs:
            print("dry run: nothing pushed, no pull request, scores/improvements.jsonl unchanged; "
                  "pass --open-prs to propose it")
            return None
        if subprocess.run(["git", "-C", str(tree), "diff", "--cached", "--quiet"]).returncode:
            run_git_in(tree, "commit", "--quiet", "-m", f"{IMPROVE_TITLE}{c['title']}")
        run_git_in(tree, "push", "--quiet", "origin", f"{branch}:refs/heads/{branch}")
        body = "\n".join([f"`hq improve` proposes this {c['category']} change.", "", "## Evidence",
                          *[f"- {e}" for e in c["evidence"]], "",
                          "Merge to accept it, close it to reject it: the next `hq improve` run records which in "
                          "scores/improvements.jsonl. Nothing merges without a person."])
        url = gh("pr", "create", "--repo", c["repo"], "--draft", "--head", branch, "--base", base,
                 "--title", f"{IMPROVE_TITLE}{c['title']}", "--body", body).strip()
        return {"v": 1, "id": branch, "at": utc_now().isoformat(timespec="seconds"), "key": c["key"],
                "category": c["category"], "kind": "pr", "repo": c["repo"], "url": url, "title": c["title"],
                "state": "open", "evidence": c["evidence"]}
    finally:
        subprocess.run(["git", "-C", str(checkout), "worktree", "remove", "--force", str(tree)], capture_output=True)
        subprocess.run(["git", "-C", str(checkout), "branch", "-D", branch], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)


def file_issue(c: dict, open_prs: bool) -> dict | None:
    """Open one Backlog issue labelled todo, never next, unless an open issue has its title."""
    print(f"Issue ({c['repo']}): {c['title']}")
    print("\n".join(f"  {e}" for e in c["evidence"]))
    if not open_prs:
        print("dry run: no issue filed")
        return None
    found = gh("issue", "list", "--repo", c["repo"], "--state", "open", "--search", f"{IMPROVE_TITLE.strip()} in:title",
               "--json", "title,url", "--limit", "100", parse_json=True)
    same = next((i["url"] for i in found if i.get("title") == c["title"]), None)
    if same:
        print(f"skipped: {same} is already open")
        return None
    body = "\n".join(["`hq improve` found this. Triage it with `roadmap tidy`.", "", "## Evidence",
                      *[f"- {e}" for e in c["evidence"]]])
    url = gh("issue", "create", "--repo", c["repo"], "--title", c["title"], "--label", "todo", "--body", body).strip()
    print(f"opened {url}")
    return {"v": 1, "id": f"issue:{url}", "at": utc_now().isoformat(timespec="seconds"), "key": c["key"],
            "category": "issue", "kind": "issue", "repo": c["repo"], "url": url, "title": c["title"], "state": "open",
            "evidence": c["evidence"]}


def cmd_improve(a):
    """One improvement per run, at factory scope: analyse, let an agent make the change in a worktree, check its diff
    against the category's allowlist, then print it (dry run) or open one draft pull request and one Backlog issue."""
    root = find_root(a.root).resolve()
    h = sys.modules[__name__]
    roster = load_roster(root)
    seat = improve_seat(roster, a)
    policy.enforce_improve(h, root, seat, explicit_hq=a.hq)
    lines = read_improvements(root)
    synced = sync_improvements(lines)
    if synced and a.open_prs:
        append_improvement(root, synced, f"{IMPROVE_TITLE}sync {len(synced)} proposal state(s)")
    ledger = improvement_states(lines + synced)
    for r in synced:
        print(f"ledger: {r['url']} is {r['state']}")
    rows, entries = improve_index(root)
    h = sys.modules[__name__]
    cache: dict = {}
    layers = BrainLayers(a, root)
    repos = connected_repos(root)
    skills_repo = next((r for r in repos if r.split("/")[1].casefold() == "j-skills"), None)
    brain_repo = next((r for r in repos if layers.own and r.casefold() == git_origin(layers.own)), None)
    own = own_repo(root)

    def rows_for(dest_repo: str | None) -> list[dict]:
        if not dest_repo:
            return []
        dest_scope = privacy.resolve_repo_scope(h, dest_repo, cache)
        return privacy.filter_scores_for_destination(h, root, rows, [], cache, dest=dest_scope)[0]

    skills_rows = rows_for(skills_repo)
    own_rows = rows_for(own)
    cands = failure_candidates(skills_rows, skills_repo) if skills_repo else []
    if layers.own:
        report = run_brain(layers.script(), layers.own, "learn", "report", capture=True)
        if report.returncode:
            raise HqError(f"hq learn report failed: {report.stderr.strip()}")
        brain_to_skills = (
            privacy.classify_flow(h, privacy.resolve_checkout_scope(h, layers.own, cache),
                                  privacy.resolve_repo_scope(h, skills_repo, cache), cache)
            if skills_repo else "restricted"
        )
        if brain_to_skills == "unknown":
            raise HqError(privacy.FAIL_CLOSED_MSG)
        if brain_to_skills == "permitted":
            cands += promotion_candidates(report.stdout, skills_repo)
        brain_rows = rows_for(brain_repo) if brain_repo else []
        for rel, runs in unused_lessons(layers.own, brain_rows, entries, today(), a.max_unused_days, a.min_retrieval_runs)\
                if brain_repo and entries is not None else []:
            cands.append(candidate("brain", brain_repo, f"retire: {rel}", f"retire unused lesson {rel}",
                                   [f"0 retrievals in {a.max_unused_days} days over {runs} retrieval: on runs"],
                                   lesson=rel))
    builders = untried_builders(root, roster) if own else []
    if builders:
        cands.append(candidate("pool", own, "pool: " + ", ".join(sorted(b["model"] for b in builders)),
                               "add an untried builder to seats.build.pool",
                               [f"{len(builders)} untried builder model(s) offered by harnesses/"], builders=builders))
    issue_brain = None
    if layers.own and own:
        brain_to_own = privacy.classify_flow(h, privacy.resolve_checkout_scope(h, layers.own, cache),
                                             privacy.resolve_repo_scope(h, own, cache), cache)
        if brain_to_own == "unknown":
            raise HqError(privacy.FAIL_CLOSED_MSG)
        if brain_to_own == "permitted":
            issue_brain = layers.own
    issues = issue_candidates(own_rows, issue_brain, own) if own else []
    proposed = {r["key"] for r in ledger}
    cands = [c for c in cands if c["key"] not in proposed]
    issues = [c for c in issues if c["key"] not in proposed]
    print(f"hq improve: {len(cands)} change candidate(s), {len(issues)} issue candidate(s); "
          f"{'opening' if a.open_prs else 'dry run, opening'} at most one of each{'' if a.open_prs else ' with --open-prs'}")
    for c in cands + issues:
        print(f"  - {c['category']} in {c['repo']}: {c['title']}")
    new = []
    if issues:
        new += [r for r in [file_issue(issues[0], a.open_prs)] if r]
    try:
        for c in cands:
            busy = open_improve_pr(c["repo"])
            if busy:
                print(f"skipped {c['repo']}: open improve-agent pull request: {busy}")
                continue
            record = propose(root, c, seat, roster, ledger, layers, skills_repo, a.open_prs, explicit_hq=a.hq)
            if record:
                print(f"opened {record['url']}")
                new.append(record)
            break
        else:
            print("no change to propose")
    finally:
        if new:
            append_improvement(root, new, f"{IMPROVE_TITLE}record {len(new)} proposal(s)")


def cmd_gate(a):
    labels = [label for label in (a.labels or "").split(",") if label]
    body = read_text_arg(a.body_file) if a.event == "comment" else ""
    root = optional_root(a.root)
    owners = instance_owners(root) or [a.owner]
    result = gate_action(a.event, a.actor, a.owner, labels, body, a.label or "", gate_settings(a)[0], owners=owners)
    explicit_log = Path(a.log) if a.log else None
    log = explicit_log
    if not log and a.apply:  # inside an instance repo
        log = root / DECISIONS_LOG if root and present(root / "hq.yml") else None
    record = None
    gate_cache: dict = {}
    route_root = root
    restricted_output = False
    if explicit_log is not None and root is not None:
        resolved_log = explicit_log.expanduser().resolve()
        resolved_root = root.expanduser().resolve()
        if resolved_log != resolved_root and resolved_root not in resolved_log.parents:
            route_root = None
    if log and result["action"] in ("approve", "reject"):
        if not (a.repo and a.number):
            raise HqError("logging a decision needs --repo and --number")
        reason = GATE_CMD_RE.match(body.strip())[2].strip()
        record = decision_record(a.repo, f"#{a.number}", "gate", result["action"], reason, a.actor,
                                 {"line": body.strip().splitlines()[0], "labels": labels}, "hq gate")
        # Preflight verify source and destination visibility/audience before applying or printing.
        _, priv_preview = record_decisions(route_root, [record], log_path=explicit_log, cache=gate_cache, dry_run=True)
        restricted_output = bool(priv_preview)
    elif a.repo and REPO_RE.fullmatch(a.repo) and root is not None and (git_origin(root) or os.environ.get("GITHUB_REPOSITORY")):
        h = sys.modules[__name__]
        v = privacy.classify_flow(h, privacy.resolve_repo_scope(h, a.repo, gate_cache),
                                  privacy.resolve_destination_scope(h, root, gate_cache), gate_cache)
        if v == "unknown":
            raise HqError(privacy.FAIL_CLOSED_MSG)
        restricted_output = v == "restricted"
    printed = {**result, "reply": None} if restricted_output else result
    print(json.dumps(printed, indent=2))
    if a.apply and (result["action"] != "none" or result["reply"]):
        if not (a.repo and a.number):
            raise HqError("--apply needs --repo and --number")
        apply_gate(a.repo, a.number, result)
    if record:
        record_decisions(route_root, [record], log_path=explicit_log, cache=gate_cache, dry_run=False)


def cmd_board(a):
    gate_label, gate_column = gate_settings(a)
    if a.labels is not None:
        labels = [label for label in a.labels.split(",") if label]
        print(json.dumps(board_fields(labels, a.closed, a.pr, a.draft, gate_label, gate_column), indent=2))
        return
    if not (a.project and a.repo and a.number):
        raise HqError("give --labels to preview, or --project, --repo and --number to sync")
    skip = {label.strip() for label in (a.skip_labels or "").split(",") if label.strip()}
    print(json.dumps(sync_board(a.project, a.repo, a.number, gate_label, gate_column, skip_labels=skip), indent=2))


def cmd_init(a):
    for path in init_instance(Path(a.dir), a.name):
        print(path)
    print(f"hq: instance ready in {a.dir}; check it with `hq --root {a.dir} check all`", file=sys.stderr)


def check_dream_projects(rest: list[str], projects: list[str]) -> None:
    """brain.py dream works in every --project NAME=PATH it gets, so a caller may only narrow it to a connected
    repo by name; hq passes the paths itself. brain.py's argparse takes abbreviations, so --proj counts too."""
    names = {f.split("=")[1] for f in projects}
    for i, arg in enumerate(rest):
        flag, eq, value = arg.partition("=")
        if len(flag) < len("--pro") or not "--project".startswith(flag):
            continue
        value = value if eq else (rest[i + 1] if i + 1 < len(rest) else "")
        if "=" in value or value not in names:
            raise HqError(f"hq brain dream: {arg} {'' if eq else value}".rstrip() + " is not a connected repo; "
                          f"--project takes only a name from hq.yml repos with a checkout: {', '.join(sorted(names))}")


BRAIN_PASS = ("add", "check", "fetch", "dream")  # their flags go to brain.py as they are


def _dream_private_decision_args(root: Path | None, brain: Path, rest: list[str], *,
                                   target_repo: str | None = None) -> list[str]:
    """Return `--decisions <owner-only-file>` for private decisions permitted in `brain`'s verified audience."""
    if root is None:
        return []
    h = sys.modules[__name__]
    p_path = privacy.private_decisions_path(h, root, create=False)
    if not p_path.exists() and not p_path.is_symlink():
        return []
    raw_priv = [r for r in privacy.read_owner_only_jsonl(h, p_path) if not decision_errors(r)]
    if not raw_priv:
        return []
    cache: dict = {}
    dest_nwo = target_repo or git_origin(brain)
    if not dest_nwo:
        raise HqError(privacy.FAIL_CLOSED_MSG)
    dest = privacy.resolve_repo_scope(h, dest_nwo, cache)
    if dest.visibility == "unknown" or dest.unknown_audience:
        raise HqError(privacy.FAIL_CLOSED_MSG)
    permitted = []
    for r in raw_priv:
        repo = str(r.get("repo") or "")
        if target_repo and repo.casefold() != target_repo.casefold():
            continue
        if not REPO_RE.fullmatch(repo):
            raise HqError(privacy.FAIL_CLOSED_MSG)
        src = privacy.resolve_repo_scope(h, repo, cache)
        verdict = privacy.classify_flow(h, src, dest, cache)
        if verdict == "unknown":
            raise HqError(privacy.FAIL_CLOSED_MSG)
        if verdict == "permitted":
            permitted.append(r)
    if not permitted:
        return []
    if len(permitted) == len(raw_priv):
        return ["--decisions", str(p_path)]
    if has_cli_flag(rest, "--dry-run"):
        return []
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", dest_nwo).strip("-") or "brain"
    scoped = privacy.private_ledger_dir(h, root, create=True) / f"dream-decisions-{slug}.jsonl"
    privacy.append_owner_only_jsonl(h, scoped, permitted, id_fn=lambda r: r["id"])
    return ["--decisions", str(scoped)]


def dream_one_factory(a, root: Path | None, rest: list[str], *, extra_env: dict[str, str] | None = None,
                      before=None) -> int:
    """Run brain.py dream for one factory with its own connected repos, bookmark file and hq.yml `dream:` flags.
    `before` runs once all of the factory's settings are read, just before its first brain call."""
    h = sys.modules[__name__]
    policy_env = policy.enforce_dream(h, root, rest, explicit_hq=getattr(a, "hq", None))
    layers = BrainLayers(a, root)
    brain = layers.writable("hq brain dream")
    stray = layers.stray_projects()
    if stray:  # brain.py dream merges that file with hq's repos, and would branch in each of these
        raise HqError(f"{brain}/.hq/projects.yml lists {', '.join(stray)}, which are not connected repos in "
                      "hq.yml repos; remove them, or the file, since hq passes the repos")
    extra = layers.projects(require_memory=False)
    check_dream_projects(rest, extra)
    flags = dream_flags(root, rest)
    dec_args = _dream_private_decision_args(root, brain, rest)
    state_args = []
    if root and not has_cli_flag(rest, "--state", min_prefix=len("--stat")):
        state_args = ["--state", str(dream_state_path(root, dry_run=has_cli_flag(rest, "--dry-run")))]
    merged_env = {**(extra_env or {}), **policy_env} or None
    if before:
        before(layers)
    return run_brain(layers.script(), brain, "dream", *extra, *dec_args, *state_args, *flags, *rest,
                     extra_env=merged_env).returncode


def dream_repo(a, root: Path, target: tuple[str, Path], rest: list[str], *,
               extra_env: dict[str, str] | None = None) -> int:
    """Dream one connected repo into its own brain/, with its own bookmark file, and nothing else: no factory brain
    and no sibling repo (#282). brain.py takes the repo brain as its root, so every note lands behind a dream/*
    branch in that repo."""
    repo, _ = target
    h = sys.modules[__name__]
    policy_env = policy.enforce_dream(h, root, rest, repo=repo, explicit_hq=getattr(a, "hq", None))
    brain = repo_brain_dir(target, "hq brain dream --repo")
    if has_cli_flag(rest, "--project", min_prefix=len("--pro")):
        raise HqError(f"hq brain dream --repo {repo}: dreams that repo alone; drop --project")
    if (brain / ".hq" / "projects.yml").is_file():
        raise HqError(f"{brain}/.hq/projects.yml would add other repos to this dream; remove it")
    flags = dream_flags(root, rest)
    dec_args = _dream_private_decision_args(root, brain, rest, target_repo=repo)
    state_args = []
    if not has_cli_flag(rest, "--state", min_prefix=len("--stat")):
        folder = state_dir("dream", create=not has_cli_flag(rest, "--dry-run"))
        state_args = ["--state", str(folder / f"{dream_state_stem(root)}--{repo.replace('/', '__')}.json")]
    merged_env = {**(extra_env or {}), **policy_env} or None
    return run_brain(BrainLayers(a, root).script(), brain, "dream", *dec_args, *state_args, *flags, *rest,
                     extra_env=merged_env).returncode


def dream_ready(repo: str, path: Path | None, hq_dir: Path, catch_up: bool) -> bool:
    """Whether the factory at `path` has a brain to dream. Raises for one whose checkout, settings or HQ rules are not in
    order, so only a valid factory without `brain:` is passed over. A catch-up calls no model, so the HQ's rules on
    models do not apply to it."""
    if path is None:
        raise HqError(f"no local checkout; map it under `paths:` in {factories_file()} or clone it beside {hq_dir}")
    if not is_instance(path):
        raise HqError("no hq.yml found")
    origin = git_origin(path)
    if origin is not None and origin != repo.casefold():
        raise HqError("checkout origin does not match configured factory")
    (org.resolve if catch_up else org.enforce)(sys.modules[__name__], path, str(hq_dir))
    return bool(load_instance(path).get("brain"))


def dream_all_factories(a, rest: list[str]) -> int:
    """Dream each factory in the host HQ's org.yml in turn, found through factories.yml `paths:` or beside the HQ
    checkout. Skips factories without a brain; continues past failures and exits non-zero naming every failed or
    missing factory. A broken org.yml stops the whole run first."""
    if has_cli_flag(rest, "--state", min_prefix=len("--st")):
        raise HqError("hq brain dream --all-factories: cannot combine with --state; "
                      "each factory keeps its own bookmark file under ~/.local/state/hq/dream/")
    hq_dir, listed = org.org_factories(sys.modules[__name__], a.hq)
    hq_env = {"HQ_ORG": str(hq_dir)}
    export = not any(has_cli_flag(rest, flag, min_prefix=n) for flag, n in
                     (("--dry-run", None), ("--mock", None), ("--sessions", len("--sess"))))
    failed = []
    for repo, path in listed:
        label = repo

        def export_once(layers: BrainLayers, repo=repo) -> None:
            nonlocal export
            if export:
                exp = run_brain(layers.script(), layers.own, "export", extra_env=hq_env)
                if exp.returncode:
                    print(f"hq brain dream: export failed before {repo} (exit {exp.returncode})", file=sys.stderr)
            export = False

        try:
            dreams = dream_ready(repo, path, hq_dir, has_cli_flag(rest, "--catch-up"))
            label = str(load_instance(path).get("name") or path.name)
            if not dreams:
                print(f"hq brain dream: skipping {label} ({path}): no brain configured", file=sys.stderr)
                continue
            code = dream_one_factory(argparse.Namespace(brain=None, brain_script=a.brain_script, hq=str(hq_dir)),
                                     path, rest, extra_env=hq_env, before=export_once)
            why = f"failed with exit {code}" if code else None
        except (HqError, policy.PolicyDenied) as e:
            why = str(e)
        except OSError as e:
            why = denied(e)
        if why:
            print(compat.redact_text(sys.modules[__name__], f"hq brain dream: {label} ({repo}, {path or 'no checkout'}): {why}"),
                  file=sys.stderr)
            failed.append(label if label == repo else f"{label} ({repo})")
    if failed:
        raise HqError(f"hq brain dream --all-factories failed for: {', '.join(failed)}")
    return 0


def cmd_brain(a):
    if a.brain_cmd == "recall":
        return brain_recall(a)
    if a.brain_cmd == "dream" and a.all_factories:
        if a.repo:
            raise HqError("hq brain dream: --all-factories and --repo do not combine")
        code = dream_all_factories(a, a.rest)
        if code:
            raise SystemExit(code)
        return
    root = brain_root(a.root)
    target = brain_repo(a, root)  # --repo, or the connected repo the cwd is in (#282)
    if a.brain_cmd == "init":
        if target:
            for path in init_repo_brain(a, root, target):
                print(path)
            print(f"hq: repo brain ready in {target[1] / 'brain'}; commit it in {target[0]}", file=sys.stderr)
            return
        root = find_root(a.root)
        for path in init_brain(a, root):
            print(path)
        print(f"hq: brain ready in {root / (a.dir or 'brain')}; to dream it with your other factories, list this "
              f"factory in your HQ's org.yml factories", file=sys.stderr)
        return
    if a.brain_cmd == "dream":
        hq_env = {"HQ_ORG": str(Path(a.hq).expanduser().resolve())} if getattr(a, "hq", None) else None
        code = (dream_repo(a, root, target, a.rest, extra_env=hq_env) if target
                else dream_one_factory(a, root, a.rest, extra_env=hq_env))
        if code:
            raise SystemExit(code)
        return
    layers = BrainLayers(a, root, *(target or (None, None)))
    if a.brain_cmd == "fetch":
        fetch_root = target[1] / "brain" if target and (target[1] / "brain").is_dir() else layers.local_root()
        code = run_brain(layers.script(), fetch_root, "fetch", *a.rest).returncode
    elif a.brain_cmd in BRAIN_PASS:  # add and check write to, or judge, the factory's own brain or the repo's brain
        brain = repo_brain_dir(target, f"hq brain {a.brain_cmd}") if target \
            else layers.writable(f"hq brain {a.brain_cmd}")
        code = run_brain(layers.script(), brain, a.brain_cmd, *a.rest).returncode
    elif a.brain_cmd == "read":
        layers.readable()
        code = brain_read(layers, a.ref)
    else:
        layers.readable()
        flags = [f"--{k}={v}" for k in ("kind", "scope", "tag", "status") if (v := getattr(a, k))]
        if a.limit > BRAIN_SEARCH_DEFAULT_LIMIT:
            flags.append(f"--limit={a.limit}")
        hits = layers.search(["search"], [*flags, *(["--no-raw"] if a.no_raw else []), "--", *a.query],
                             a.layer)[:a.limit]
        if a.json:
            print(json.dumps(hits, indent=2))
        for h in [] if a.json else hits:
            print(f"{h['ref']} [{h['layer']} | {h['kind']}] {h['title']}")
            if h.get("summary"):
                print(f"    {h['summary']}")
        if not hits and not a.json:
            print("no matches", file=sys.stderr)
        code = 0
    if code:
        raise SystemExit(code)


HQ_HELP = "your HQ checkout (default: $HQ_ORG, else hq: in ~/.config/hq/factories.yml)"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="hq", description=__doc__.split("\n\n")[0])
    p.add_argument("--root", help="path to the instance repo (default: $HQ_ROOT or found from cwd)")
    p.add_argument("--hq", help=HQ_HELP)
    p.add_argument("--version", action="version", version=f"hq {version()}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def hq_flag(sp):  # also after the command; SUPPRESS keeps a --hq given before it
        sp.add_argument("--hq", default=argparse.SUPPRESS, help=HQ_HELP)

    def gate_flags(sp):
        sp.add_argument("--gate-label", help=f"label that gates public or paid actions (default: hq.yml, else {DEFAULT_GATE_LABEL})")
        sp.add_argument("--gate-column", help=f"board column for the gate label (default: hq.yml, else {DEFAULT_GATE_COLUMN})")

    sp = sub.add_parser("init", help="start a new instance repo from a template")
    sp.add_argument("dir", help="new or empty directory")
    sp.add_argument("--name", help="instance name (default: the directory name)")
    sp.set_defaults(fn=cmd_init)

    def gh_target(sp):
        sp.add_argument("--post", metavar="ISSUE", help="also post as a comment (URL, owner/repo#N, or N)")
        sp.add_argument("--repo", help="owner/repo for a bare issue number")

    sp = sub.add_parser("route", help="look up maker, reviewer, rubrics and evidence for a task type")
    sp.add_argument("type", nargs="?")
    sp.add_argument("--list", action="store_true")
    sp.add_argument("--suggest", action="store_true",
                    help="ask Jev for the hq.yml lane of an issue (exit 3 if not confident)")
    sp.add_argument("--title", help="issue title (--suggest)")
    sp.add_argument("--body-file", default="-", help="issue body file, or - for stdin (--suggest)")
    sp.add_argument("--repo", help="connected repo whose repo_rules apply (--suggest)")
    hq_flag(sp)
    sp.set_defaults(fn=cmd_route)

    sp = sub.add_parser("docs", help="regenerate TEAM.md's routing and seats tables from routing.yml")
    sp.add_argument("--check", action="store_true", help="fail if TEAM.md is out of date")
    sp.set_defaults(fn=cmd_docs)

    sp = sub.add_parser("repos", help="list the instance's connected repos from hq.yml repos, one per line")
    sp.set_defaults(fn=cmd_repos)

    sp = sub.add_parser("instance", help="print the root of the hq instance that owns a git repo")
    sp.add_argument("--repo", help="path inside the repo (default: the current directory)")
    sp.add_argument("--json", action="store_true", help="print root, name, repo and brain as JSON")
    sp.set_defaults(fn=cmd_instance)

    sp = sub.add_parser("context", help="resolve a connected repo's issue: checkout, issue URL, jflow --repo and steering docs")
    sp.add_argument("target", help="owner/repo#N, repo#N or an issue URL")
    sp.add_argument("--json", action="store_true")
    hq_flag(sp)
    sp.set_defaults(fn=cmd_context)

    sp = sub.add_parser("org", help="the HQ repo: scaffold one, check its org.yml, or register it on this host")
    osub = sp.add_subparsers(dest="org_cmd", required=True)
    op = osub.add_parser("init", help="scaffold an HQ repo: org.yml with strict defaults, and git init")
    op.add_argument("dir", help="the HQ repo folder")
    op.add_argument("--name", help="the HQ's name (default: the folder name)")
    op.add_argument("--factory", action="append", metavar="OWNER/NAME", help="a factory this HQ runs (repeatable)")
    op = osub.add_parser("check", help="validate an HQ repo: org.yml, no brain, docs inside it, vault names only")
    op.add_argument("dir", nargs="?", help="the HQ repo (default: --hq, $HQ_ORG, factories.yml hq, else the cwd)")
    hq_flag(op)
    op = osub.add_parser("list", help="every HQ on this host and its factories, each ok, unavailable or conflict; "
                                      "read-only")
    op.add_argument("--json", action="store_true")
    hq_flag(op)
    op = osub.add_parser("register", help="add an HQ to this host's `hqs:`, pinned to its remote and root commit")
    op.add_argument("dir", nargs="?", help="the HQ's main checkout (default: the cwd)")
    op.add_argument("--id", help="the organization id (default: made from its remote or root commit)")
    op.add_argument("--confirm-scope", metavar="SCOPE", help="with --id: keep this existing vault scope")
    op.add_argument("--fresh-scope", action="store_true",
                    help="give it a new, empty vault scope when its default one is claimed or retired")
    op.add_argument("--json", action="store_true")
    op = osub.add_parser("update", help="accept a registered HQ's new folder, or its first or changed GitHub remote")
    op.add_argument("id", help="the organization id, from `hq org list`")
    op.add_argument("--path", metavar="DIR", help="the folder it moved to; the old checkout must be gone")
    op.add_argument("--confirm-scope", metavar="SCOPE", help="the vault scope it keeps, from `hq org list`")
    op.add_argument("--json", action="store_true")
    op = osub.add_parser("unregister", help="remove a registered HQ and retire its id and vault scope")
    op.add_argument("id", help="the organization id, from `hq org list`")
    op.add_argument("--json", action="store_true")
    sp.set_defaults(fn=lambda a: org.cmd_org(sys.modules[__name__], a))
    for name, act in (("list", None), ("register", hosts.register), ("update", hosts.update),
                      ("unregister", hosts.unregister)):
        osub.choices[name].set_defaults(fn=lambda a, act=act: hosts.cmd(sys.modules[__name__], a, act))

    sp = sub.add_parser("vault", help="credentials for the HQ, the factory and its repos: names in config, values in "
                                      "the Secret Service, given only to the tool a run selects them for")
    vsub = sp.add_subparsers(dest="vault_cmd", required=True)
    vp = vsub.add_parser("names", help="list the entry names this run, or this factory, may select; reads no value")
    vp.add_argument("--repo", help="outside a run: add this connected repo's repo_vaults names")
    vp.add_argument("--json", action="store_true")
    hq_flag(vp)
    vp = vsub.add_parser("set", help="store or replace an entry's value, read from stdin, under the level that names it")
    vp.add_argument("name", help="the entry name, such as STRIPE_KEY")
    vp.add_argument("--repo", help="the connected repo whose repo_vaults names the entry")
    hq_flag(vp)
    vp = vsub.add_parser("run", help="start a tool with the named entries in its environment alone: "
                                     "hq vault run NAME [NAME ...] -- TOOL [ARGS ...]")
    vp.add_argument("--repo", help="outside a run: the connected repo whose repo_vaults may be selected")
    hq_flag(vp)
    vp.add_argument("argv", nargs=argparse.REMAINDER, help="entry names, then -- and the tool with its arguments")
    sp.set_defaults(fn=lambda a: vault.cmd_vault(sys.modules[__name__], a))

    sp = sub.add_parser("policy", help="read-only: inspect effective data rules, winning sources, and launch verdicts")
    sp.add_argument("target", nargs="?", help="optional owner/repo#N, repo#N or issue URL")
    sp.add_argument("--repo", help="connected repo: owner/name or unique short name")
    sp.add_argument("--conductor", help="path to conductor.py (default: $HQ_CONDUCTOR, else the installed conductor skill)")
    sp.add_argument("--config", help="conductor host config override to inspect")
    sp.add_argument("--jflow", help="path to jflow.py")
    sp.add_argument("--json", action="store_true", help="print the effective policy inspection as JSON")
    hq_flag(sp)
    sp.set_defaults(fn=lambda a: policy.cmd_policy(sys.modules[__name__], a))

    sp = sub.add_parser("conduct", help="run conductor for a connected repo's issue in its own jflow/N worktree")
    sp.add_argument("target", help="owner/repo#N, repo#N or an issue URL")
    sp.add_argument("--conductor", help="path to conductor.py (default: $HQ_CONDUCTOR, else the installed conductor skill)")
    sp.add_argument("--config", help="passed to conductor")
    sp.add_argument("--jflow", help="passed to conductor")
    sp.add_argument("--answer", help="passed to conductor: the human's answer at a stop")
    sp.add_argument("--reason", help="why, recorded with the answer in scores/decisions.jsonl; never passed to "
                                     "conductor. Needed for a no")
    sp.add_argument("--lane", help="the issue's lane for trial routing; default: its `- **Run:**` line, else "
                                   "hq.yml default_lane")
    sp.add_argument("--zero-human-merge", action="store_true",
                    help="the issue merges with no human, so it never runs a challenger builder; refused when "
                         "the HQ sets zero_human_merge: false")
    sp.add_argument("--dry-run", action="store_true",
                    help="inspect effective policy and launch verdict read-only without creating a worktree or running conductor")
    sp.add_argument("--json", action="store_true", help="print --dry-run verdict as JSON")
    hq_flag(sp)
    sp.set_defaults(fn=cmd_conduct)

    sp = sub.add_parser("trials", help="builder challenger trials from roster.yml seats.build.pool, logged in "
                                       "scores/trials.jsonl")
    tsub = sp.add_subparsers(dest="trials_cmd", required=True)
    tsub.add_parser("status", help="read-only: each trial's runs so far and, once closed, its comparison and verdict")
    tp = tsub.add_parser("sync", help="evaluate the active trial, else start one for the next untried pool candidate")
    tp.add_argument("--skill-hash", help="the jflow skill version trials are tied to; default: the installed jflow "
                                         "skill's hash, else the newest trial's")
    tp.add_argument("--mode", choices=("pr", "commit"), default="pr",
                    help="how a win lands: a pull request from trial/<id> (default) or a local commit")
    tp = tsub.add_parser("evaluate", help="close the active trial when a veto fires or its horizon is reached")
    tp.add_argument("--mode", choices=("pr", "commit"), default="pr",
                    help="how a win lands: a pull request from trial/<id> (default) or a local commit")
    tp = tsub.add_parser("route", help="read-only: the arm the active trial gives each issue")
    tp.add_argument("targets", nargs="+", metavar="TARGET", help="owner/repo#N, repo#N or an issue URL")
    tp.add_argument("--lane", help="the issues' lane, in place of their `- **Run:**` lines; labels are still read")
    tp.add_argument("--zero-human-merge", action="store_true", help="the issues merge with no human")
    tp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_trials)

    sp = sub.add_parser("wake", help="reclaim expired leases, manage follow-ups, and launch the next due issue")
    sp.add_argument("--repo", help="only this connected repo: owner/name or a short name only one repo has")
    sp.add_argument("--force", action="store_true", help="run even when wake.enabled is false or launches are paused")
    sp.add_argument("--dry-run", action="store_true", help="preview planned actions with zero writes or launches")
    sp.add_argument("--reclaim-only", action="store_true",
                    help="only reclaim expired leases, cancel invalid follow-ups, and check heartbeat health")
    sp.add_argument("--lease-minutes", type=int, help="override hq.yml wake.lease_minutes (default 30)")
    sp.add_argument("--renew-seconds", type=float, help="override lease renewal interval in seconds (default lease/3)")
    sp.add_argument("--conductor", help="path to conductor.py (passed to hq conduct)")
    sp.add_argument("--config", help="passed to conductor")
    sp.add_argument("--jflow", help="passed to conductor")
    sp.add_argument("--now", metavar="TIME", help="ISO time to evaluate leases, follow-ups and heartbeat as of")
    sp.add_argument("--json", action="store_true")
    hq_flag(sp)
    gate_flags(sp)
    wsub = sp.add_subparsers(dest="wake_cmd")

    ws = wsub.add_parser("status", help="read-only summary of local wake state, leases, follow-ups and heartbeat")
    ws.add_argument("--repo", default=argparse.SUPPRESS, help="only this connected repo")
    ws.add_argument("--now", default=argparse.SUPPRESS, metavar="TIME", help="ISO time to evaluate as of")
    ws.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    ws.add_argument("--gate-label", default=argparse.SUPPRESS)
    ws.add_argument("--gate-column", default=argparse.SUPPRESS)

    wf = wsub.add_parser("followup", help="set, list or cancel time-based follow-up wakeups on issues")
    wfsub = wf.add_subparsers(dest="followup_cmd", required=True)
    wfs = wfsub.add_parser("set", help="schedule or update an in-place follow-up wakeup on an issue")
    wfs.add_argument("target", help="owner/repo#N, repo#N or an issue URL")
    wfs.add_argument("--at", required=True, metavar="TIME", help="ISO 8601 timestamp or +<N>m/+<N>h/+<N>d")
    wfs.add_argument("--reason", default="", help="why this issue should wake then")
    wfs.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS)
    wfs.add_argument("--now", default=argparse.SUPPRESS, metavar="TIME")
    wfs.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    wfl = wfsub.add_parser("list", help="list follow-up wakeups across connected repos")
    wfl.add_argument("--repo", default=argparse.SUPPRESS, help="only this connected repo")
    wfl.add_argument("--now", default=argparse.SUPPRESS, metavar="TIME")
    wfl.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    wfc = wfsub.add_parser("cancel", help="cancel an issue's follow-up wakeup in place")
    wfc.add_argument("target", help="owner/repo#N, repo#N or an issue URL")
    wfc.add_argument("--reason", default="", help="why the follow-up was cancelled")
    wfc.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS)
    wfc.add_argument("--now", default=argparse.SUPPRESS, metavar="TIME")
    wfc.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    sp.set_defaults(fn=cmd_wake)

    sp = sub.add_parser("worktrees", help="manage linked jflow/<N> worktrees across connected repos")
    wsub = sp.add_subparsers(dest="worktrees_cmd", required=True)
    wp = wsub.add_parser("prune", help="archive conductor.jsonl and remove clean merged jflow/<N> worktrees")
    wp.add_argument("--dry-run", action="store_true", help="report planned removals and skip reasons without changing disk")
    wp.add_argument("--json", action="store_true")
    wp.add_argument("--repo", help="only this connected repo: owner/name or a short name only one repo has")
    wp.add_argument("--skip-t3", action="store_true", help="skip checking T3 Code for unsettled threads")
    sp.set_defaults(fn=cmd_worktrees)

    sp = sub.add_parser("web", help="serve a page on 127.0.0.1 to start, watch, cancel and answer conductor runs "
                                    "across the connected repos")
    sp.add_argument("--port", type=int, default=8765, help="port on 127.0.0.1 (default 8765; 0 picks a free one)")
    sp.add_argument("--no-open", action="store_true", help="do not open the page in the browser")
    sp.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                    help="extra Host/Origin netloc to accept behind a local reverse proxy such as Tailscale Serve "
                         "(repeatable; server still binds 127.0.0.1)")
    sp.add_argument("--factory", action="append", default=[], metavar="PATH",
                    help="another local factory folder to chat with, beside --root and ~/.config/hq/factories.yml "
                         "(repeatable)")
    sp.add_argument("--chat-permissions", choices=["ask", "auto-read", "auto"],
                    help="default permission mode for live conductor chats: ask, auto-read or auto "
                         "(default: ~/.config/hq/factories.yml chat_permissions, else auto; Settings changes it)")
    sp.add_argument("--t3-url", metavar="URL",
                    help="T3 Code's HTTP MCP endpoint: live chats run as T3 Code threads and runs open in T3 Code "
                         "(default: $HQ_T3_URL, else factories.yml t3.url, else direct ACP). The token comes from "
                         "$HQ_T3_TOKEN or the variable t3.token_env names, else from `hq t3 login`")
    sp.add_argument("--conductor", help="path to conductor.py (default: $HQ_CONDUCTOR, else the installed conductor skill)")
    sp.add_argument("--config", help="passed to conductor")
    sp.add_argument("--jflow", help="passed to conductor")
    hq_flag(sp)
    sp.set_defaults(fn=cmd_web)

    sp = sub.add_parser("t3", help="sign hq in to or out of T3 Code's MCP endpoint with OAuth, for hq web")
    tsub = sp.add_subparsers(dest="t3_cmd", required=True)
    for name, text in (("login", "sign in through the browser and store the tokens in ~/.config/hq/t3-auth.json"),
                       ("logout", "revoke and forget the stored tokens")):
        tp = tsub.add_parser(name, help=text)
        tp.add_argument("--url", metavar="URL", help="T3 Code's MCP endpoint (default: $HQ_T3_URL, else factories.yml "
                                                     "t3.url)")
        if name == "login":
            tp.add_argument("--no-open", action="store_true", help="print the sign-in URL without opening a browser")
    sp.set_defaults(fn=cmd_t3)

    sp = sub.add_parser("check", help="validate a PR body, an issue body, knowledge, routing, roster.yml seats, the j-skills pin, the check-seat benchmark gate, hq web parity (engine source only), factory readiness, or all")
    sp.add_argument("what", choices=["pr", "issue", "knowledge", "routing", "seats", "skills", "benchmarks", "web", "readiness", "all"])
    sp.add_argument("--base", metavar="REV", help="web: also report config and view contract changes in REV..HEAD that "
                                                  "hq web pages did not follow; exit 2 with a Backlog issue to paste")
    sp.add_argument("--body-file", default="-", help="file with the PR/issue body, or - for stdin")
    sp.add_argument("--changed-files", help="file listing changed paths (pr)")
    sp.add_argument("--labels", help="comma-separated labels (pr)")
    sp.add_argument("--auto-screenshots", action="store_true", help="screenshots.yml produces screenshots (pr)")
    sp.add_argument("--repo", help="readiness: target repository (owner/name or short name)")
    sp.add_argument("--profile", choices=["supervised", "unattended"], help="readiness: execution profile (default: supervised)")
    sp.add_argument("--issue", help="readiness: optional issue number, owner/repo#N, or URL to check gates for")
    sp.add_argument("--json", action="store_true", help="readiness: print the readiness report as JSON")
    sp.add_argument("--root", default=argparse.SUPPRESS, help="path to the instance repo (default: $HQ_ROOT or found from cwd)")
    hq_flag(sp)
    sp.set_defaults(fn=cmd_check)

    sp = sub.add_parser("seats", help="jflow seats from roster.yml")
    ssub = sp.add_subparsers(dest="seats_cmd", required=True)
    yp = ssub.add_parser("sync", help="write each connected repo's .jflow/config.json from roster.yml")
    yp.add_argument("--repo", help="only this connected repo, as owner/name")
    yp.add_argument("--check", action="store_true", help="report repos whose file drifts from roster.yml; write nothing")
    sp.set_defaults(fn=cmd_seats)

    sp = sub.add_parser("benchmark", help="judge one replay result against the incumbent check seat with the gate rule")
    sp.add_argument("folder", help="a replay result folder, such as benchmarks/results/2026-11-08")
    sp.add_argument("--arm", help="the arm in the folder (default: its only arm)")
    sp.add_argument("--baseline", help="a result folder to compare with (default: benchmarks/incumbent.json)")
    sp.add_argument("--baseline-arm", help="the arm in --baseline (default: its only arm)")
    sp.add_argument("--compare", action="store_true",
                    help="no verdict: list which seed defects both runs, one or neither found, and each run's false alarms")
    sp.set_defaults(fn=cmd_benchmark)

    sp = sub.add_parser("skills", help="the pinned j-skills release and hq's overlays on it")
    ssub = sp.add_subparsers(dest="skills_cmd", required=True)
    ssub.add_parser("list", help="show the pin and each overlay with its upstream state")
    ip = ssub.add_parser("install", help="copy the pinned skills plus overlays into a harness's skills folder")
    ip.add_argument("--dest", required=True,
                    help="skills folder to install into; never your personal ~/.agents/skills")
    ip.add_argument("--cache", help="j-skills clone to reuse (default ~/.cache/hq/j-skills)")
    sp.set_defaults(fn=cmd_skills)

    sp = sub.add_parser("review", help="build a REVIEW comment with the verdict computed from the rubric")
    rsub = sp.add_subparsers(dest="review_cmd")
    rp = rsub.add_parser("parse", help="parse REVIEW comments from text into JSON")
    rp.add_argument("file", nargs="?", default="-")
    sp.add_argument("--rubric", help="rubric name, or none")
    sp.add_argument("--round", type=int, choices=[1, 2])
    sp.add_argument("--maker")
    sp.add_argument("--reviewer")
    sp.add_argument("--item", action="append", default=[], help='"PASS: <item> — <what you checked, link>" (repeat)')
    sp.add_argument("--score", action="append", default=[], help="criterion=N (repeat)")
    sp.add_argument("--fix", action="append", default=[], help="specific fix (repeat)")
    sp.add_argument("--repeat", action="append", default=[], help="learning file that already covered a failure (repeat)")
    gh_target(sp)
    gate_flags(sp)
    sp.set_defaults(fn=cmd_review)

    sp = sub.add_parser("score", help="build a panelist's SCORE comment")
    sp.add_argument("--rubric", default="idea")
    sp.add_argument("scores", nargs="+", help="criterion=N")
    sp.add_argument("--reason", required=True)
    gh_target(sp)
    sp.set_defaults(fn=cmd_score)

    sp = sub.add_parser("panel", help="aggregate SCORE comments and apply the rubric's pass rule")
    sp.add_argument("--rubric", default="idea")
    sp.add_argument("--issue", help="read SCORE comments from this issue via gh")
    sp.add_argument("--file", default="-", help="or read them from a file / stdin")
    sp.add_argument("--min-panelists", type=int, default=3)
    gh_target(sp)
    sp.set_defaults(fn=cmd_panel)

    sp = sub.add_parser("handoff", help="build a HANDOFF comment")
    sp.add_argument("--to", required=True)
    for f in ("did", "artifacts", "evidence", "next"):
        sp.add_argument(f"--{f}", required=True)
    gh_target(sp)
    sp.set_defaults(fn=cmd_handoff)

    sp = sub.add_parser("status", help="set an issue's status label, enforcing one status and the WIP limit")
    sp.add_argument("issue")
    sp.add_argument("state", choices=["todo", "doing", "review", "blocked"])
    sp.add_argument("--repo")
    sp.set_defaults(fn=cmd_status)

    sp = sub.add_parser("scorecard", help="aggregate REVIEW comments into scorecard rows")
    sp.add_argument("--owner", help="GitHub org to search")
    sp.add_argument("--since", help="YYYY-MM-DD (default: 30 days ago)")
    sp.add_argument("--file", help="parse REVIEW comments from a file instead of GitHub")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_scorecard)

    sp = sub.add_parser("scores", help="summarize jflow run records by run and seat")
    sp.add_argument("repos", nargs="*", metavar="REPO",
                    help="a path or owner/name; default: .hq/scores.db, else live from .hq/scores-repos.txt or this "
                         "repo and hq.yml repos; `index [REPO...]` builds .hq/scores.db; `scorecard` writes "
                         "docs/scorecard.md from it")
    sp.add_argument("--live", action="store_true", help="read the repos live, not .hq/scores.db")
    sp.add_argument("--check", action="store_true",
                    help="with `scorecard`: exit 1 when docs/scorecard.md is missing or out of date, writing nothing")
    sp.add_argument("--since", type=dt.date.fromisoformat, metavar="DATE", help="include runs started on or after YYYY-MM-DD")
    sp.add_argument("--anonymous-counts", action="store_true",
                    help="emit verified anonymous counts for restricted sources with zero identifiers")
    sp.set_defaults(fn=cmd_scores)

    sp = sub.add_parser("sweep", help=f"log escaped defects: fix commits in the {SWEEP_DAYS} days after a run's done "
                                      "that touch its files")
    sp.add_argument("targets", nargs="*", metavar="REPO",
                    help="a checkout path (its .jflow/ runs) or owner/name (its #N runs, plus its checkout's .jflow/ "
                         "runs); default: hq.yml repos")
    sp.add_argument("--dry-run", action="store_true", help="print what would be logged; write and post nothing")
    sp.add_argument("--now", metavar="TIME", help="the ISO time to sweep as of; default: now")
    sp.add_argument("--anonymous-counts", action="store_true",
                    help="emit verified anonymous counts for restricted sources with zero identifiers")
    sp.set_defaults(fn=cmd_sweep)

    sp = sub.add_parser("learn", help="search, add, confirm, promote, retire, report on, or check lessons in hq-brain "
                                      "wiki/lessons/ of the factory's own brain")
    sp.add_argument("--brain", help="this factory's own brain checkout (default: hq.yml brain)")
    sp.add_argument("--brain-script", help=BRAIN_SCRIPT_HELP)
    lsub = sp.add_subparsers(dest="learn_cmd", required=True)
    lp = lsub.add_parser("search")
    lp.add_argument("keywords", nargs="+")
    lp.add_argument("--all", action="store_true", help="include retired")
    lp = lsub.add_parser("new")
    lp.add_argument("--title", required=True, help="the problem, not the fix")
    lp.add_argument("--tags", nargs="*", default=[], help="comma- or space-separated")
    lp.add_argument("--applies-to", help="accepted for old callers and ignored")
    lp.add_argument("--by", default="agent:hq", help="who records it (default agent:hq)")
    lp.add_argument("--source", action="append", required=True, help="issue or PR URL, or a project:path reference (repeat)")
    lp.add_argument("--symptom", required=True)
    lp.add_argument("--cause", required=True)
    lp.add_argument("--fix", required=True)
    lp.add_argument("--force", action="store_true", help="create even if similar lessons exist")
    for name in ("confirm", "promote", "retire"):
        lp = lsub.add_parser(name)
        lp.add_argument("file", help="path, file name or slug of the lesson")
        lp.add_argument("--source", action="append", default=[])
        if name == "promote":
            lp.add_argument("--to", required=True, help="skill file path")
    lp = lsub.add_parser("report", help="gardening report: stale, duplicates, promotion candidates")
    lp.add_argument("--stale-days", type=int, help="default: brain.py's own")
    lsub.add_parser("check")
    sp.set_defaults(fn=cmd_learn)
    sp = sub.add_parser("improve", help="propose one skill, brain or seat-pool change from scores, lessons and research "
                        "as a draft pull request, plus at most one Backlog issue; a dry run without --open-prs")
    sp.add_argument("--open-prs", action="store_true", help="push and open the draft pull request and the issue, and "
                    "record them in scores/improvements.jsonl; without it nothing is written")
    for flag in ("harness", "model", "effort"):
        sp.add_argument(f"--{flag}", help=f"the agent's {flag} (default: roster.yml seats.spec)")
    sp.add_argument("--max-unused-days", type=int, default=30, help="a lesson unused this long may be retired")
    sp.add_argument("--min-retrieval-runs", type=int, default=10,
                    help="... once this many `retrieval: on` runs came after its last-confirmed date")
    sp.add_argument("--brain", help="the factory's own hq-brain checkout")
    sp.add_argument("--brain-script", help=BRAIN_SCRIPT_HELP)
    hq_flag(sp)
    sp.set_defaults(fn=cmd_improve)

    sp = sub.add_parser("gate", help="the human gate: decide (and apply) /approve, /reject and gate label removals")
    sp.add_argument("--event", required=True, choices=["comment", "unlabeled"])
    sp.add_argument("--actor", required=True, help="GitHub login that commented or removed the label")
    sp.add_argument("--owner", required=True, help="fallback login allowed to approve when hq.yml has no owners")
    sp.add_argument("--labels", help="comma-separated labels currently on the issue or PR")
    sp.add_argument("--label", help="the label that was removed (unlabeled)")
    sp.add_argument("--body-file", default="-", help="comment body file, or - for stdin (comment)")
    sp.add_argument("--repo", help="owner/repo (--apply)")
    sp.add_argument("--number", type=int, help="issue or PR number (--apply)")
    sp.add_argument("--apply", action="store_true", help="add/remove labels and reply via gh; inside an instance "
                                                         "repo also log the decision to scores/decisions.jsonl")
    sp.add_argument("--log", metavar="PATH", help="append an approve or reject to this decision log")
    gate_flags(sp)
    sp.set_defaults(fn=cmd_gate)

    sp = sub.add_parser("decisions", help="the decision log, scores/decisions.jsonl")
    dsub = sp.add_subparsers(dest="decisions_cmd", required=True)
    dp = dsub.add_parser("sync", help="add applied /approve and /reject comments and jflow wait-point answers "
                                      "from GitHub and .jflow/ files")
    dp.add_argument("targets", nargs="*", metavar="REPO",
                    help="a checkout path (its .jflow/ files) or owner/name (its GitHub comments, plus its "
                         "checkout's .jflow/ files); default: hq.yml repos")
    dp.add_argument("--dry-run", action="store_true", help="print what would be added; write nothing")
    dp.add_argument("--anonymous-counts", action="store_true",
                    help="emit verified anonymous counts for restricted sources with zero identifiers")
    dp = dsub.add_parser("read", help="read permitted decisions, optionally including the authorized local private ledger")
    dp.add_argument("--include-private", action="store_true",
                    help="authorize the local reader and merge the owner-only local private ledger")
    dp.add_argument("--actor", metavar="LOGIN", help="verify this GitHub login as the local reader")
    dp.add_argument("--audience", metavar="REPO", help="filter decisions to those permitted in this repo's audience")
    dp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_decisions)

    sp = sub.add_parser("board", help="put an issue or PR on the pipeline project, its columns set from labels")
    sp.add_argument("--project", help="OWNER/NUMBER of the project, e.g. my-org/3")
    sp.add_argument("--repo", help="owner/repo of the issue or PR")
    sp.add_argument("--number", type=int, help="issue or PR number")
    sp.add_argument("--labels", help="preview only: comma-separated labels; prints the fields, touches nothing")
    sp.add_argument("--closed", action="store_true", help="preview: it is closed or merged")
    sp.add_argument("--pr", action="store_true", help="preview: it is a PR")
    sp.add_argument("--draft", action="store_true", help="preview: it is a draft PR")
    sp.add_argument("--skip-labels", help="comma-separated labels to ignore when syncing to the board")
    gate_flags(sp)
    sp.set_defaults(fn=cmd_board)

    sp = sub.add_parser("review-state", help="read-only: assess PR or issue review readiness, proof freshness, suites, CI checks, holds and board alignment")
    sp.add_argument("target", nargs="?", help="owner/repo#N, repo#N or a GitHub issue/PR URL")
    sp.add_argument("--repo", help="connected repo: owner/name or unique short name")
    target_num = sp.add_mutually_exclusive_group()
    target_num.add_argument("--pr", type=int, metavar="N", help="pull request number (with --repo)")
    target_num.add_argument("--issue", type=int, metavar="N", help="issue number (with --repo)")
    sp.add_argument("--board", metavar="OWNER/NUMBER", help="GitHub ProjectV2 board to inspect read-only")
    sp.add_argument("--json", action="store_true", help="print the assessment as JSON")
    hq_flag(sp)
    sp.set_defaults(fn=lambda a: review_state.cmd_review_state(sys.modules[__name__], a))

    sp = sub.add_parser("feed", help="read-only: open issues, pull requests and jflow runs across the connected repos, "
                                     "by board column")
    sp.add_argument("--all", action="store_true", help="include Backlog")
    sp.add_argument("--repo", help="only this connected repo: owner/name or a short name only one repo has")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_feed)

    sp = sub.add_parser("queue", help="read-only: what waits on a person now: escalated and Review issues and ready "
                                      "pull requests across the connected repos")
    who = sp.add_mutually_exclusive_group()
    who.add_argument("--person", metavar="LOGIN", help="whose queue (default: the logged-in gh user); @ is optional")
    who.add_argument("--all", action="store_true", help="everyone's queue")
    sp.add_argument("--repo", help="only this connected repo: owner/name or a short name only one repo has")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(fn=cmd_queue)

    brain_flags = ("--brain", "--brain-script")
    sp = sub.add_parser("brain", help="add to, check, fetch for, search, read and dream into the factory's brain; "
                                      "search and read also cover connected repos' memory")
    sp.add_argument(brain_flags[0], help="this factory's own brain checkout (default: hq.yml brain)")
    sp.add_argument(brain_flags[1], help=BRAIN_SCRIPT_HELP)
    bsub = sp.add_subparsers(dest="brain_cmd", required=True)

    def repo_flag(parser):
        parser.add_argument("--repo", help="work on this connected repo's brain/: owner/name, a short name only one "
                                           "repo has, or a path (default: the connected repo the cwd is in, unless "
                                           "that is the factory itself)")

    bp = bsub.add_parser("init", help="scaffold a brain/ folder in this factory repo and set brain in hq.yml, or "
                                      "with --repo a repo brain/ that takes the repo's memory/")
    bp.add_argument("dir", nargs="?", default="brain", help="folder inside the factory repo (default: brain)")
    repo_flag(bp)
    for name, text in (("add", "save a raw source; brain.py add flags: --type --title --url --by [--tags] [--file]"),
                       ("check", "brain.py check on the factory's own brain, or the repo brain with --repo"),
                       ("fetch", "print a web page or arXiv paper as text for add --file")):
        bp = bsub.add_parser(name, help=text)
        repo_flag(bp)
        bp.set_defaults(rest=[])  # the rest of the line goes to brain.py
    bp = bsub.add_parser("dream", help="brain.py dream into the factory's own brain and connected repos, one repo's "
                                       "brain with --repo, or every factory your HQ's org.yml lists with "
                                       "--all-factories")
    bp.add_argument("--all-factories", action="store_true",
                    help="dream each factory in your HQ's org.yml factories in turn with isolated bookmarks")
    repo_flag(bp)
    hq_flag(bp)
    bp.set_defaults(rest=[])
    bp = bsub.add_parser("search", help="search the factory brain, and with --repo, or in a connected repo, that "
                                        "repo's brain and memory")
    bp.add_argument("query", nargs="+")
    for flag in ("--kind", "--scope", "--tag", "--status"):  # brain.py search checks the values
        bp.add_argument(flag, help="passed to brain.py search")
    bp.add_argument("--no-raw", action="store_true", help="leave out raw sources")
    bp.add_argument("--limit", "-n", type=int, default=10, help="hits in all")
    bp.add_argument("--layer", action="append", metavar="LAYER",
                    choices=("factory", "repo"), help="only factory or repo (repeatable)")
    bp.add_argument("--json", action="store_true")
    repo_flag(bp)
    bp = bsub.add_parser("read", help="print one section of a search hit's ref")
    bp.add_argument("ref")
    repo_flag(bp)
    bsub.add_parser("recall", help="jflow's knowledge provider: read one JSON request on stdin, print its entries "
                                   "from the brain layers; read-only where the indexes cannot be written")
    sp.set_defaults(fn=cmd_brain)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args, rest = parser.parse_known_args(argv)
    if rest and not (args.cmd == "brain" and args.brain_cmd in BRAIN_PASS):
        parser.error(f"unrecognized arguments: {' '.join(rest)}")
    if rest:
        args.rest = rest
    if args.cmd == "review" and args.review_cmd is None:
        missing = [f for f in ("rubric", "round", "maker", "reviewer") if getattr(args, f) is None]
        if missing:
            print(f"hq review: missing --{', --'.join(missing)}", file=sys.stderr)
            return 2
    try:
        args.fn(args)
    except (HqError, policy.PolicyDenied) as e:
        print(compat.redact_text(sys.modules[__name__], f"hq: {e}"), file=sys.stderr)
        return 1
    except PermissionError as e:  # a file hq needs and cannot read, or cannot write: stop, and say which
        print(compat.redact_text(sys.modules[__name__], f"hq: {denied(e)}"), file=sys.stderr)
        return 1
    except SystemExit as e:
        return int(e.code or 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
