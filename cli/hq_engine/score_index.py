"""Whether `.hq/scores.db` can be trusted (#312): one refresh at a time, a record of the last attempt, and one offline
answer, `health`, that every CLI and web reader shares. Nothing here calls GitHub.

Three files sit in `.hq/`: `scores.db` with its own coverage in `meta`, `scores-status.json` with the last attempt, and
`scores.lock`, which a refresh holds from its first read to its last write. Stored reasons are fixed codes, never an
error, a path or a URL."""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import math
import os
import re
import secrets
import stat
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType, SimpleNamespace

DB, STATUS, LOCK = "scores.db", "scores-status.json", "scores.lock"
VERSION = 1  # of the coverage in `meta` and of the status file
MAX_AGE_HOURS = 24.0
RECOVERY = "hq scores index"
CLOCK_SLACK = dt.timedelta(minutes=5)
FAILURES = {  # a failed attempt's code, and what a person reads
    "source_unreadable": "a source could not be read",
    "foreign_source": "a source is not this factory's own repo or in hq.yml repos",
    "audience_unknown": "who may see a repo could not be checked",
    "write_failed": "a file could not be read or written",
    "refused": "a setting or an input was refused",
    "interrupted": "it was interrupted",
    "internal": "hq hit an error",
}
PROBLEMS = {  # what makes coverage partial, singular and plural
    "malformed_record": ("malformed record", "malformed records"),
    "unreadable_record": ("unreadable run file", "unreadable run files"),
    "malformed_judge_line": ("malformed judge score", "malformed judge scores"),
    "unreadable_judge_file": ("unreadable judge score file", "unreadable judge score files"),
    "malformed_sweep_line": ("malformed sweep line", "malformed sweep lines"),
    # Never shown, since it may be a hidden repo's file; the refresh prints which one.
    "unreadable_input": ("unreadable local input", "unreadable local inputs"),
}
FACTORY_PROBLEMS = ("malformed_judge_line", "unreadable_judge_file", "malformed_sweep_line")  # of no single source
META_KEYS = ("health_version", "attempt", "refresh_started_at", "refresh_finished_at", "partial", "partial_codes", "subset",
             "use_unknown", "inputs_sha256", "sources")
# A temporary file as write_file and scores_write name it, or what SQLite keeps beside one.
LEFTOVER_RE = re.compile(rf"(?:{re.escape(DB)}\.[0-9]+-[0-9a-f]{{8}}\.tmp(?:-journal|-wal|-shm)?"
                         rf"|{re.escape(STATUS)}\.[0-9]+-[0-9a-f]{{8}}\.tmp)")


class Busy(Exception):
    """Another refresh holds the lock."""


# ---------------------------------------------------------------- files

def there(path: Path) -> bool:
    """Whether something has this name, a broken link included. A folder hq may not search raises OSError."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def read_file(path: Path) -> bytes | None:
    """A regular file's bytes, None when there is none. A broken link, a pipe or a locked file raises OSError."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except (FileNotFoundError, NotADirectoryError):
        if there(path):
            raise OSError(f"{path} is a link to nothing") from None
        return None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise OSError(f"{path} is not a regular file")
        return f.read()


def list_folder(path: Path) -> list[Path]:
    """What a folder holds, sorted; [] when there is no such folder. A locked folder raises OSError."""
    try:
        return sorted(path / name for name in os.listdir(path))
    except FileNotFoundError:
        if there(path):
            raise
        return []


def run_folders(repo: Path) -> list[Path]:
    """A checkout's `.jflow/` run folders. One hq cannot look into raises OSError, since its run would go missing."""
    return [p for p in list_folder(repo / ".jflow") if stat.S_ISDIR(os.stat(p).st_mode)]


def write_file(path: Path, data: bytes) -> None:
    """Replace a file in one step, so a reader sees the old text or the new."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------- one refresh at a time

@contextlib.contextmanager
def lock(folder: Path):
    """Hold the factory's refresh lock, or raise Busy. The kernel frees it when the process ends, however it ends."""
    folder.mkdir(exist_ok=True)
    fd = os.open(folder / LOCK, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        for attempt in range(5):  # a reader that asks `active` holds a shared lock for an instant
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if attempt == 4:
                    raise Busy(os.pread(fd, 200, 0).decode("utf-8", "replace").strip()) from None
                time.sleep(0.02)
        os.ftruncate(fd, 0)
        os.pwrite(fd, f"pid {os.getpid()}".encode(), 0)
        yield
    finally:
        os.close(fd)


def active(folder: Path) -> bool:
    """Whether a refresh runs now."""
    try:
        fd = os.open(folder / LOCK, os.O_RDONLY | os.O_CLOEXEC)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def write_status(folder: Path, attempt: str, state: str, started: dt.datetime, finished: dt.datetime | None = None,
                 code: str | None = None) -> None:
    """Record the refresh `attempt`. The index it builds holds the same ID, so an `ok` counts only for that index."""
    record = {"v": VERSION, "attempt": attempt, "state": state, "started_at": stamp(started),
              "finished_at": stamp(finished) if finished else None, "code": code}
    write_file(folder / STATUS, (json.dumps(record) + "\n").encode())


def read_status(folder: Path) -> dict | None:
    """The last attempt, None when there is no valid record of one."""
    try:
        record = json.loads(read_file(folder / STATUS) or b"")
        moment(record["started_at"])
        if record["state"] != "running":
            moment(record["finished_at"])
        valid = record["v"] == VERSION and isinstance(record["attempt"], str) and (record["state"] in ("running", "ok") or (
            record["state"] == "failed" and record["code"] in FAILURES))
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return record if valid else None


def clear_leftovers(folder: Path) -> None:
    """Drop the temporary files of killed refreshes. Only the holder of the lock may call this."""
    for path in folder.iterdir():
        if LEFTOVER_RE.fullmatch(path.name):
            path.unlink(missing_ok=True)


# ---------------------------------------------------------------- what the index was built from

def stamp(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).isoformat(timespec="seconds")


def moment(text) -> dt.datetime:
    """A stored time; anything without a zone raises ValueError."""
    if not isinstance(text, str):
        raise ValueError("not a time")
    t = dt.datetime.fromisoformat(text)
    if t.tzinfo is None:
        raise ValueError("a time without a zone")
    return t


def local_inputs(h: ModuleType, root: Path, lists: tuple | None = None) -> tuple[str, list[Exception]]:
    """(SHA-256 of the local files an index is built from, why hq could not read some of them). prices.yml, the trial,
    decision and proposal ledgers and the private sweep state are read live, so they are not in it. `lists` are the bound
    ordinary and configured sources, when a refresh that reads them has them already."""
    digest, faults = hashlib.sha256(), []

    def add(*parts) -> None:
        for part in parts:
            data = part if isinstance(part, bytes) else b"\0none" if part is None else os.fsencode(str(part))
            digest.update(len(data).to_bytes(8, "big") + data)

    def attempt(read, *args):
        try:
            return read(*args)
        except (OSError, h.HqError) as e:
            faults.append(e)
            return None

    own = attempt(h.git_origin, root)
    if lists is None:  # a configured list is whole only against the ordinary one
        ordinary = attempt(h.factory_sources, root) or []
        lists = [h.bind_sources(root, listed) for listed in (ordinary, attempt(h.scores_repos, root, ordinary) or [])]
    add("members", own, *sorted(r.casefold() for r in attempt(h.connected_repos, root) or []))
    checkouts = {}
    for listed in lists:
        add("sources")
        for source in listed:
            if h.REPO_RE.fullmatch(source):
                add("repo", source.casefold())
            else:
                path = Path(source)
                checkouts[path] = add("checkout", path)
    for path in dict.fromkeys([root.resolve(), *checkouts]):
        add("runs", path, attempt(h.git_origin, path))
        attempt(os.listdir, path)
        for run in attempt(run_folders, path) or []:
            add(run.name, *(attempt(read_file, run / name) for name in ("run.jsonl", "spec.md")))
    add("scores")
    for path in [*(attempt(h.judge_files, root) or []), root / h.SWEEP_STATE]:
        add(path.name, attempt(read_file, path))
    return digest.hexdigest(), faults


def new_source(kind: str) -> dict:
    """One source's coverage, filled in while it is read."""
    return {"key": None, "kind": kind, "runs": 0, "skipped": 0, "latest": None, "without_slop": 0, "partial": False, "codes": {}}


def note(codes: dict, code: str) -> None:
    codes[code] = codes.get(code, 0) + 1


def newest(h: ModuleType, records: list[dict], latest: str | None) -> str | None:
    """The latest `at` of the records and `latest`, passing over what is no time."""
    times = [moment(latest)] if latest else []
    for r in records:
        with contextlib.suppress(ValueError, OverflowError):
            times.append(h.parse_time(r.get("at", "")).astimezone(dt.timezone.utc))
    return stamp(max(times)) if times else None


def coverage_meta(attempt: str, started: dt.datetime, finished: dt.datetime, inputs: str, sources: list[dict], codes: dict,
                  subset: bool, use_unknown: bool) -> dict:
    """The `meta` rows that make a new index's health known. `codes` are the problems of no single source. `use_unknown`
    says only that lessons may have been used where this index cannot tell, and never why."""
    total = dict(codes)
    for s in sources:
        s["partial"] = bool(s["codes"])
        for code, n in s["codes"].items():
            total[code] = total.get(code, 0) + n
    return {"health_version": VERSION, "attempt": attempt, "use_unknown": int(use_unknown), "refresh_started_at": stamp(started), "refresh_finished_at": stamp(finished),
            "partial": int(bool(total)), "partial_codes": json.dumps(total, sort_keys=True), "subset": int(subset),
            "inputs_sha256": inputs, "sources": json.dumps(sources)}


def coverage(meta: dict) -> dict | None:
    """`meta` as coverage_meta wrote it, None for an index from before it or with any part missing or malformed."""
    try:
        out = {k: meta[k] for k in META_KEYS}
        out["started"], out["finished"] = moment(out["refresh_started_at"]), moment(out["refresh_finished_at"])
        out["partial_codes"], out["sources"] = json.loads(out["partial_codes"]), json.loads(out["sources"])
        counts = [out["partial_codes"], *(s["codes"] for s in out["sources"])]
        valid = (out["health_version"] == VERSION and out["partial"] in (0, 1) and out["subset"] in (0, 1)
                 and out["use_unknown"] in (0, 1) and isinstance(out["inputs_sha256"], str) and isinstance(out["attempt"], str)
                 and all(code in PROBLEMS and type(n) is int for codes in counts for code, n in codes.items())
                 and all(isinstance(s["key"], str) and s["kind"] in ("github", "local") and type(s["runs"]) is int
                         and type(s["skipped"]) is int and type(s["without_slop"]) is int and type(s["partial"]) is bool
                         and (s["latest"] is None or moment(s["latest"])) for s in out["sources"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    return out if valid else None


# ---------------------------------------------------------------- health

def max_age(text) -> float:
    """`--max-age`'s hours; ValueError unless a finite number above 0."""
    hours = float(text)
    if not math.isfinite(hours) or hours <= 0:
        raise ValueError("not a number of hours above 0")
    return hours


def health(h: ModuleType, root: Path, meta: dict | None, fault: str | None, now: dt.datetime,
           hours: float | None = None) -> dict:
    """The state of the index whose `meta` is given, from local files alone: `current`, `outdated` or `unknown`, with a
    plain reason, the recovery command and the coverage. `meta` None is a missing index, or with `fault` one hq cannot
    read. `sources` and `codes` name every source: a reader shows only those its audience may see."""
    folder, hours = root / ".hq", hours or MAX_AGE_HOURS
    cover = coverage(meta) if meta is not None else None
    last = read_status(folder)

    def answer(state: str, reason: str) -> dict:
        return {"state": state, "reason": reason, "recovery": RECOVERY, "readable": meta is not None,
                "refreshed_at": cover and cover["refresh_started_at"],
                "sources": cover["sources"] if cover else [], "codes": cover["partial_codes"] if cover else {}}

    if meta is None:
        failed = f" The last refresh failed: {FAILURES[last['code']]}." if last and last["state"] == "failed" else ""
        return answer("unknown", (fault or "No .hq/scores.db yet.") + failed)
    if cover is None:
        return answer("unknown", "This index does not record what it covers, so it may be old or incomplete.")
    try:
        running = active(folder)
        if not running and last and last["state"] == "running":  # it may have ended since the status was read
            running, last = active(folder), read_status(folder)
    except OSError:
        return answer("unknown", "hq cannot tell whether a refresh is running.")
    if last is None:
        return answer("unknown", "The record of the last refresh is missing or damaged.")
    if running:
        return answer("outdated", "A refresh is running now.")
    if last["state"] == "running":
        return answer("outdated", "The last refresh was stopped before it finished.")
    if last["state"] == "failed":
        return answer("outdated", f"The last refresh failed: {FAILURES[last['code']]}.")
    if last["attempt"] != cover["attempt"]:
        return answer("outdated", "This is not the index that the last refresh built.")
    if cover["partial"] or cover["partial_codes"] or any(s["partial"] or s["codes"] for s in cover["sources"]):
        return answer("outdated", "The last refresh could not read every record; it printed where.")
    if cover["subset"]:
        return answer("outdated", "The last refresh read only the repos it was given.")
    inputs, faults = local_inputs(h, root)
    if faults:
        return answer("unknown", "A local run, score or repo list cannot be read.")
    if inputs != cover["inputs_sha256"]:
        return answer("outdated", "Local runs, scores or the repo list changed since the refresh.")
    age = now - cover["started"]
    if age < -CLOCK_SLACK:
        return answer("unknown", "The refresh is dated in the future.")
    if age > dt.timedelta(hours=hours):
        return answer("outdated", f"The refresh is older than {hours:g} hours.")
    return answer("current", "The index is within the age limit and local inputs are unchanged.")


def skipped(stored: SimpleNamespace, repo_rows: list[dict]) -> int | None:
    """The run folders without a run.jsonl in the repos of `repo_rows`. An index without coverage has only one total, so
    None when `repo_rows` leaves out a stored repo: the total would count its runs."""
    cover, keys = coverage(stored.meta), {r["key"] for r in repo_rows}
    if cover:
        return sum(s["skipped"] for s in cover["sources"] if s["key"] in keys)
    return stored.meta["skipped"] if keys >= {r["key"] for r in stored.repo_rows} else None


def shown(found: dict, repo_rows: list[dict]) -> dict:
    """`found` for one audience: only the sources of `repo_rows`, the repos it may see, by their names there, and only
    the problems of those sources and of the factory's own score files."""
    shorts = [r["short"] for r in repo_rows]  # two repos of one short name show their full ones, as in the Repos table
    names = {r["key"]: r["name"] if shorts.count(r["short"]) > 1 else r["short"] for r in repo_rows}
    sources = [{"name": names[s["key"]], "kind": s["kind"], "runs": s["runs"], "latest": s["latest"],
                "without_slop": s["without_slop"], "partial": s["partial"], "problems": problems(s["codes"])}
               for s in found["sources"] if s["key"] in names]
    own = problems({code: n for code, n in found["codes"].items() if code in FACTORY_PROBLEMS})
    return {**{k: v for k, v in found.items() if k != "codes"}, "sources": sources, "problems": own,
            "runs": sum(s["runs"] for s in sources), "latest": max((s["latest"] for s in sources if s["latest"]),
                                                                  default=None),
            "github": any(s["kind"] == "github" for s in sources)}


def problems(codes: dict) -> list[str]:
    return [f"{n} {PROBLEMS[code][n != 1]}" for code, n in sorted(codes.items())]


def line(found: dict) -> str:
    """The state, the reason and the recovery command, with no source named."""
    return f"Score index: {found['state']}. {found['reason']} Run `{found['recovery']}` to refresh it."


def report(view: dict) -> list[str]:
    """What `shown` returned, as the CLI prints it."""
    def when(text):
        return moment(text).strftime("%Y-%m-%d %H:%M UTC")

    out = [line(view)]
    if view["refreshed_at"]:
        out.append(f"Refreshed {when(view['refreshed_at'])}."
                   + (" GitHub sources are as of then and are not checked live." if view["github"] else ""))
    for s in view["sources"]:
        parts = [f"{s['runs']} run{'' if s['runs'] == 1 else 's'}",
                 f"latest record {when(s['latest'])}" if s["latest"] else "no dated record"]
        if s["without_slop"]:
            parts.append(f"{s['without_slop']} run{'' if s['without_slop'] == 1 else 's'} without Slop")
        out.append(f"- {s['name']} ({'GitHub' if s['kind'] == 'github' else 'local'}): {', '.join(parts + s['problems'])}")
    if view["problems"]:
        out.append(f"- scores/ files: {', '.join(view['problems'])}")
    return out
