"""hq web's config edits: Settings and Setup change a factory's hq.yml and roster.yml, and nothing else.

A save takes the edited keys, applies them to the files as committed at HEAD, and writes the result into a temporary
linked git worktree. There it syncs the factory's own .jflow/config.json when roster.yml or hq.yml changed and the
factory connects itself, starts a builder challenger trial in scores/trials.jsonl when roster.yml's seats.build.pool
has an untried candidate and no trial is active, then runs full `hq check all`, benchmark seat gate included. A failing check removes the worktree
and leaves the factory's files and git as they were. A passing save lands as a local commit on the checked-out branch,
never pushed, or as a pull request from a new branch pushed from that worktree. Git is the only store.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

# The keys each file's edits may set; null removes an optional key. Anything else in a file is kept as it is.
EDITABLE = {
    "hq.yml": ("name", "gate_label", "gate_column", "jev", "hosted_agents", "env_paths", "brain", "upstream_brains",
               "people", "repos", "lanes", "default_lane"),
    "roster.yml": ("seats", "repos", "different_vendors", "other_vendor", "tools", "secrets"),
}
OWN_CONFIG = ".jflow/config.json"
TRIALS = "scores/trials.jsonl"  # a save that leaves seats.build pool candidates queues the next trial here
MODES = ("commit", "pr")
SYNCED = ("roster.yml", "hq.yml")  # seats come from roster.yml, the knowledge provider from hq.yml
SYNC_REMINDER = ("roster.yml or hq.yml changed: run `hq seats sync` to write the other connected repos' .jflow/config.json; "
                 "hq web never edits their checkouts.")
LOCKS: dict[str, threading.Lock] = {}  # one save at a time per factory root


class Conflict(Exception):
    """The factory's git state stops the save: HTTP 409."""


class Invalid(Exception):
    """The proposed config fails `hq check all`: HTTP 400 with every error."""

    def __init__(self, errors: list[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


def git(h, cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if check and p.returncode:
        raise h.HqError(f"git {' '.join(args[:2])} failed: {(p.stderr or p.stdout).strip()}")
    return p


def committed(h, root: Path, name: str):
    """The file's map at HEAD, or None when HEAD has no such file."""
    p = git(h, root, "show", f"HEAD:{name}", check=False)
    if p.returncode:
        return None
    try:
        data = h.yaml.safe_load(p.stdout)
    except h.yaml.YAMLError as e:
        raise h.HqError(f"{name}: cannot read at HEAD: {type(e).__name__}") from e
    if not isinstance(data, dict):
        raise h.HqError(f"{name}: must be a map at HEAD")
    return data


def proposed(h, root: Path, edits: dict) -> dict[str, str]:
    """Each edited file's new text: its HEAD map with the edited keys replaced. Raises HqError for a bad request."""
    if not edits:
        raise h.HqError("nothing to save: send hq.yml or roster.yml edits")
    texts = {}
    for name, changes in edits.items():
        if name not in EDITABLE:
            raise h.HqError(f"hq web edits only hq.yml and roster.yml, not {name}")
        if not isinstance(changes, dict) or not changes:
            raise h.HqError(f"{name}: send a map of the keys to change")
        bad = sorted(str(k) for k in changes if k not in EDITABLE[name])
        if bad:
            raise h.HqError(f"{name}: hq web cannot edit {', '.join(bad)}")
        data = committed(h, root, name)
        if data is None:
            raise h.HqError(f"{name}: this factory has no committed {name}, so hq web edits nothing"
                            + ("; it reads seats from .jflow/config.json" if name == "roster.yml" else ""))
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        texts[name] = h.yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=120)
    return texts


def git_root(h, root: Path) -> Path:
    p = git(h, root, "rev-parse", "--show-toplevel", check=False)
    if p.returncode or Path(p.stdout.strip()).resolve() != root.resolve():
        raise h.HqError(f"{root} is not the top of a git checkout, so hq web cannot commit its config")
    return root.resolve()


def refuse_dirty(h, root: Path, names: list[str]):
    """A local commit takes only the edited files, so it needs them unmodified and nothing else staged."""
    dirty = git(h, root, "status", "--porcelain", "--", *names).stdout.splitlines()
    if dirty:
        raise Conflict(f"{', '.join(line[3:] for line in dirty)} has uncommitted edits; commit or discard them "
                       "first, or open a pull request")
    staged = git(h, root, "diff", "--cached", "--name-only").stdout.split()
    if staged:
        raise Conflict(f"the git index has staged changes ({', '.join(staged)}); commit or unstage them first, "
                       "or open a pull request")


def prepare(h, tree: Path, texts: dict[str, str]) -> list[str]:
    """Write the edited files into the worktree, the factory's own .jflow/config.json when roster.yml or hq.yml
    changed and the factory connects itself, and a new trial when roster.yml changed and its pool has an untried
    candidate. Returns the files that changed."""
    for name, text in texts.items():
        (tree / name).write_text(text, encoding="utf-8")
    changed = list(texts)
    if any(name in texts for name in SYNCED) and not h.check_roster(tree)[0]:
        own = h.own_repo(tree)
        path = tree / OWN_CONFIG
        if own:
            want = h.jflow_config(h.load_roster(tree), own, tree)
            if not h.config_matches(path, want):
                path.parent.mkdir(exist_ok=True)
                path.write_text(json.dumps(want, indent=2) + "\n", encoding="utf-8")
                changed.append(OWN_CONFIG)
    if "roster.yml" in texts and not h.check_roster(tree)[0] and not h.check_trials(tree) and h.queue_trial(tree):
        changed.append(TRIALS)
    return changed


def message(changed: list[str]) -> str:
    names = [n for n in changed if n not in (OWN_CONFIG, TRIALS)]
    return f"hq web: edit {' and '.join(names)}" + (f"\n\nSync {OWN_CONFIG} from roster.yml and hq.yml." if OWN_CONFIG in changed
                                                    else "") + (f"\n\nStart a builder challenger trial in {TRIALS}."
                                                                if TRIALS in changed else "")


def save(h, root: Path, edits: dict, mode: str) -> dict:
    """Validate and land one edit. Raises HqError (400), Invalid (400) or Conflict (409); writes nothing then."""
    if mode not in MODES:
        raise h.HqError(f"mode must be commit or pr, not {mode!r}")
    root = git_root(h, root)
    lock = LOCKS.setdefault(str(root), threading.Lock())
    if not lock.acquire(blocking=False):
        raise Conflict("another config save for this factory is still running")
    try:
        texts = proposed(h, root, edits)
        if mode == "commit":
            refuse_dirty(h, root, [*texts, *([OWN_CONFIG] if any(name in texts for name in SYNCED) else []),
                                   *([TRIALS] if "roster.yml" in texts else [])])
        return land(h, root, texts, mode)
    finally:
        lock.release()


def land(h, root: Path, texts: dict[str, str], mode: str) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="hq-config-"))
    tree = tmp / "tree"
    branch = f"hq-config/{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d-%H%M%S')}" if mode == "pr" else None
    git(h, root, "worktree", "add", "--quiet", *(["-b", branch] if branch else ["--detach"]), str(tree), "HEAD")
    try:
        try:
            changed = prepare(h, tree, texts)
            errors, warnings = h.check_root(tree, "all")
        except (TypeError, AttributeError, KeyError, ValueError) as e:  # a JSON shape no check expected
            errors = [f"hq check all cannot read the proposed config: {type(e).__name__}: {e}"]
        if errors:
            raise Invalid(errors)
        result = {"mode": mode, "files": changed, "warnings": warnings,
                  "reminder": SYNC_REMINDER if OWN_CONFIG in changed or "roster.yml" in texts else None}
        if mode == "commit":
            commit(h, root, tree, changed)
            result["commit"] = git(h, root, "rev-parse", "HEAD").stdout.strip()
            result["branch"] = git(h, root, "branch", "--show-current").stdout.strip() or None
        else:
            result.update(pull_request(h, root, tree, branch, changed))
        return result
    finally:
        git(h, root, "worktree", "remove", "--force", str(tree), check=False)
        shutil.rmtree(tmp, ignore_errors=True)
        if branch:  # pushed, or never meant to be: the local branch would only linger
            git(h, root, "branch", "-D", branch, check=False)


def commit(h, root: Path, tree: Path, changed: list[str]):
    """Copy the checked files into the checkout and commit them there. refuse_dirty made them match HEAD with nothing
    staged, so a failed commit, such as a pre-commit hook that exits 1, puts them back to HEAD and unstages them."""
    try:
        for name in changed:
            dest = root / name
            dest.parent.mkdir(exist_ok=True)
            shutil.copyfile(tree / name, dest)
        git(h, root, "add", "--", *changed)
        git(h, root, "commit", "--quiet", "-m", message(changed), "--", *changed)
    except BaseException:
        git(h, root, "reset", "--quiet", "--", *changed, check=False)
        for name in changed:
            if git(h, root, "cat-file", "-e", f"HEAD:{name}", check=False).returncode:
                (root / name).unlink(missing_ok=True)  # new in this save: HEAD has no such file
            else:
                git(h, root, "checkout", "HEAD", "--", name, check=False)
        raise


def pull_request(h, root: Path, tree: Path, branch: str, changed: list[str]) -> dict:
    """Commit in the worktree, push the branch to origin and open a pull request against the checked-out branch."""
    git(h, tree, "add", "--", *changed)
    git(h, tree, "commit", "--quiet", "-m", message(changed))
    sha = git(h, tree, "rev-parse", "HEAD").stdout.strip()
    git(h, tree, "push", "--quiet", "origin", f"{branch}:refs/heads/{branch}")
    base = git(h, root, "branch", "--show-current").stdout.strip()
    title = message(changed).splitlines()[0]
    body = (f"hq web changed {', '.join(changed)}. `hq check all` passed on this commit before it was pushed."
            + (f"\n\n{SYNC_REMINDER}" if OWN_CONFIG in changed or "roster.yml" in changed else ""))
    try:
        out = subprocess.run(["gh", "pr", "create", "--head", branch, *(["--base", base] if base else []),
                              "--title", title, "--body", body], cwd=tree, capture_output=True, text=True)
    except FileNotFoundError:
        raise h.HqError(f"the gh CLI is not installed; branch {branch} is pushed, so open its pull request by hand") \
            from None
    if out.returncode:
        raise h.HqError(f"gh pr create failed: {(out.stderr or out.stdout).strip()}; branch {branch} is pushed")
    url = next((w for w in out.stdout.split() if w.startswith("https://")), out.stdout.strip())
    return {"branch": branch, "commit": sha, "url": url}
