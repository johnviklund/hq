"""Session-scope verification tests (#311): Git identity, factory config, and optional trusted host
metadata across export, sessions search/read, and dream."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from typing import TYPE_CHECKING

import hq
import pytest
import yaml
from test_repo_brain import DREAM, GIT_ENV, brain, git, hq_cmd, note, write

if TYPE_CHECKING:
    from pathlib import Path

BRAIN_PY = hq.BUNDLED_BRAIN_SCRIPT
OLD_TIME = time.time() - 3600


def brain_cmd(root: Path | None, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-B", str(BRAIN_PY)]
    if root is not None:
        cmd += ["--root", str(root)]
    cmd += list(args)
    return subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, **(env or {})})


def make_git_repo(path: Path, nwo: str, files: dict[str, str], bare_dir: Path, *,
                  github_remote: bool = False) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    write(path, files)
    git(path, "add", "-A")
    git(path, "commit", "-qm", "init", "--allow-empty")
    if github_remote:
        git(path, "remote", "add", "origin", f"https://github.com/{nwo}.git")
    else:
        bare = bare_dir / f"{nwo.replace('/', '__')}.git"
        git(bare_dir, "init", "-q", "--bare", "-b", "main", bare.name)
        git(path, "remote", "add", "origin", str(bare))
        git(path, "push", "-q", "origin", "main")
    return path


def make_factory(base: Path, bare_dir: Path, name: str, repos: dict[str, Path] | None = None, *,
                 github_remote: bool = False) -> Path:
    fac = base / name
    repos = repos or {}
    cfg = {
        "schema_version": 1, "name": name, "gate_label": "g", "gate_column": "c",
        "jev": True, "hosted_agents": True,
        "brain": "brain", "repos": list(repos),
    }
    files = {
        "hq.yml": yaml.safe_dump(cfg, sort_keys=False),
        ".gitignore": ".hq/\n",
        "src/.gitkeep": "",
        **brain("brain/", {"lessons/keep.md": ("lesson", f"{name} keep", f"lesson of {name}")}),
    }
    make_git_repo(fac, f"org/{name}", files, bare_dir, github_remote=github_remote)
    if repos:
        write(fac / ".hq", {"repos.yml": "".join(f"{nwo}: {p}\n" for nwo, p in repos.items())})
    return fac


def register_org(base: Path, factories: dict[str, Path]) -> Path:
    hq_dir = base / "hq-org"
    hq.org.init_org(hq, hq_dir, "acme", list(factories))
    fcfg = hq.factories_file()
    fcfg.parent.mkdir(parents=True, exist_ok=True)
    fcfg.write_text(
        yaml.safe_dump({"hq": str(hq_dir), "paths": {nwo: str(p) for nwo, p in factories.items()}}),
        encoding="utf-8",
    )
    return hq_dir


def write_claude_raw(home: Path, sid: str, records: list[dict], *, project_slug: str = "proj") -> Path:
    path = home / ".claude" / "projects" / project_slug / f"{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    os.utime(path, (OLD_TIME, OLD_TIME))
    return path


def claude_msg(role: str, cwd: str | None, content, ts: str = "2026-12-19T10:00:00Z") -> dict:
    rec: dict = {"type": role, "timestamp": ts, "message": {"content": content}}
    if cwd is not None:
        rec["cwd"] = cwd
    return rec


def claude_tool_use(cwd: str, name: str, tool_input: dict, call_id: str = "c1") -> dict:
    return claude_msg("assistant", cwd, [{"type": "tool_use", "id": call_id, "name": name, "input": tool_input}])


def write_exported(sessions: Path, harness: str, sid: str, header: dict, events: list[dict]) -> Path:
    path = sessions / harness / f"{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    head = {"type": "session", "schema": 1, "harness": harness, "session_id": sid, **header}
    path.write_text("".join(json.dumps(r) + "\n" for r in (head, *events)), encoding="utf-8")
    return path


def sqlite_contains(db_path: Path, marker: str) -> bool:
    if not db_path.is_file():
        return False
    con = sqlite3.connect(db_path)
    try:
        rows = con.execute("SELECT path, cwd, title, scope_git FROM files").fetchall()
        if any(marker in str(cell or "") for row in rows for cell in row):
            return True
        import zlib
        for (blob,) in con.execute("SELECT z FROM turn_data"):
            if marker in zlib.decompress(blob).decode("utf-8", errors="replace"):
                return True
        return False
    finally:
        con.close()


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    bare = tmp_path / "bare"
    bare.mkdir()
    for key, val in {
        "HOME": home,
        "XDG_CONFIG_HOME": home / ".config",
        "XDG_STATE_HOME": home / ".local" / "state",
        "XDG_CACHE_HOME": home / ".cache",
        **GIT_ENV,
    }.items():
        monkeypatch.setenv(key, str(val))
    for key in ("HQ_ROOT", "HQ_ORG", "HQ_BRAIN", "HQ_BRAIN_SCRIPT", "HQ_BRAIN_DREAM_STATE",
                "HQ_BRAIN_SESSIONS_DIR", "HQ_BRAIN_HOST_METADATA"):
        monkeypatch.delenv(key, raising=False)
    return tmp_path, home, bare


# ---- Proof row 1: verified ownership only; mixed with Factory C cwd stays out; content-free diagnostics

def test_row1_mixed_two_factory_session_with_third_factory_cwd_excluded_everywhere(env):
    tmp_path, home, bare = env
    fac_a = make_factory(tmp_path, bare, "fac-a")
    fac_b = make_factory(tmp_path, bare, "fac-b")
    fac_c = make_factory(tmp_path, bare, "fac-c")
    register_org(tmp_path, {"org/fac-a": fac_a, "org/fac-b": fac_b, "org/fac-c": fac_c})
    sessions = tmp_path / "sessions"

    lesson_a = {**note("fac-a-lesson"), "kind": "lesson", "tags": ["a"]}
    lesson_b = {**note("fac-b-lesson"), "kind": "lesson", "tags": ["b"]}
    lesson_mixed = {**note("mixed-leak"), "kind": "lesson", "tags": ["m"]}

    write_claude_raw(home, "ctrl-a", [
        claude_msg("user", str(fac_a), "MARKER_FAC_A control work"),
        claude_msg("assistant", str(fac_a), "dream-mock: " + json.dumps(lesson_a)),
    ])
    write_claude_raw(home, "ctrl-b", [
        claude_msg("user", str(fac_b), "MARKER_FAC_B control work"),
        claude_msg("assistant", str(fac_b), "dream-mock: " + json.dumps(lesson_b)),
    ])
    write_claude_raw(home, "mixed-c", [
        claude_msg("user", str(fac_c), "MARKER_MIXED_SECRET turn text"),
        claude_tool_use(str(fac_c), "Read", {"file_path": str(fac_a / "hq.yml")}, "c1"),
        claude_tool_use(str(fac_c), "Read", {"file_path": str(fac_b / "hq.yml")}, "c2"),
        claude_msg("assistant", str(fac_c), "dream-mock: " + json.dumps(lesson_mixed)),
    ])
    write_claude_raw(home, "unattr-1", [
        claude_msg("user", str(tmp_path / "home"), "MARKER_UNATTR_SECRET turn text"),
        claude_msg("assistant", str(tmp_path / "home"), "ok"),
    ])

    exp = brain_cmd(fac_a / "brain", "export", "--out", str(sessions), "--quiet", "0")
    assert exp.returncode == 0, exp.stderr
    assert (sessions / "claude-code" / "ctrl-a.jsonl").is_file()
    assert (sessions / "claude-code" / "ctrl-b.jsonl").is_file()
    assert not (sessions / "claude-code" / "mixed-c.jsonl").exists()
    assert not (sessions / "claude-code" / "unattr-1.jsonl").exists()
    # Diagnostics name source id and content-free reason only.
    assert "skipped claude-code/mixed-c: mixed_factories" in exp.stderr
    assert "skipped claude-code/unattr-1: not_a_git_repo" in exp.stderr
    for secret in ("MARKER_MIXED_SECRET", "MARKER_UNATTR_SECRET", "fac-a", "fac-b", "fac-c"):
        assert secret not in exp.stderr

    # Defense in depth: also drop an unfiltered mixed session directly into sessions/ and verify search & dream reject it.
    write_exported(sessions, "claude-code", "mixed-direct", {
        "cwd": str(fac_c), "title": "TITLE_MIXED_DIRECT",
    }, [
        {"type": "user", "at": "2026-12-19T10:00:00Z", "text": "MARKER_DIRECT_MIXED"},
        {"type": "tool_call", "at": "2026-12-19T10:00:01Z", "name": "Read",
         "input": {"file_path": str(fac_a / "hq.yml")}},
        {"type": "assistant", "at": "2026-12-19T10:00:02Z", "text": "dream-mock: " + json.dumps(lesson_mixed)},
    ])

    for fac, own_marker, foreign_markers in (
        (fac_a, "MARKER_FAC_A", ("MARKER_FAC_B", "MARKER_MIXED_SECRET", "MARKER_DIRECT_MIXED", "MARKER_UNATTR_SECRET")),
        (fac_b, "MARKER_FAC_B", ("MARKER_FAC_A", "MARKER_MIXED_SECRET", "MARKER_DIRECT_MIXED", "MARKER_UNATTR_SECRET")),
        (fac_c, None, ("MARKER_FAC_A", "MARKER_FAC_B", "MARKER_MIXED_SECRET", "MARKER_DIRECT_MIXED")),
    ):
        if own_marker:
            sr = brain_cmd(fac / "brain", "sessions", "search", "--sessions", str(sessions), "--json", own_marker)
            assert sr.returncode == 0, sr.stderr
            assert len(json.loads(sr.stdout)) == 1
        for bad in foreign_markers:
            sr = brain_cmd(fac / "brain", "sessions", "search", "--sessions", str(sessions), "--json", bad)
            assert sr.returncode == 0, sr.stderr
            assert json.loads(sr.stdout) == []
            assert "TITLE_MIXED_DIRECT" not in sr.stderr and "MARKER_DIRECT_MIXED" not in sr.stderr

    assert not sqlite_contains(sessions.with_name(sessions.name + ".search.sqlite"), "MARKER_DIRECT_MIXED")
    assert not sqlite_contains(sessions.with_name(sessions.name + ".search.sqlite"), "TITLE_MIXED_DIRECT")

    # Dream per factory: controls land in their factories; Factory C gets nothing and emits content-free skip reason.
    for fac, want_branches in (
        (fac_a, ["dream/fac-a-lesson"]),
        (fac_b, ["dream/fac-b-lesson"]),
        (fac_c, []),
    ):
        r = hq_cmd("brain", "dream", *DREAM, "--sessions", str(sessions), cwd=fac)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "dream: skipped claude-code/mixed-direct: mixed_factories" in r.stderr
        assert "TITLE_MIXED_DIRECT" not in r.stdout + r.stderr
        assert "MARKER_DIRECT_MIXED" not in r.stdout + r.stderr
        assert git(fac, "branch", "--list", "dream/*", "--format=%(refname:short)").split() == want_branches


# ---- Proof row 2: mixed-repo sessions stay out whole; prose never grants scope

def test_row2_mixed_repo_excluded_whole_and_prose_never_grants_scope(env):
    tmp_path, home, bare = env
    repo_a = make_git_repo(tmp_path / "repo-a", "org/repo-a", {"memory/.gitkeep": "", "src/a.py": "a = 1\n"}, bare)
    repo_b = make_git_repo(tmp_path / "repo-b", "org/repo-b", {"memory/.gitkeep": "", "src/b.py": "b = 1\n"}, bare)
    fac = make_factory(tmp_path, bare, "fac", {"org/repo-a": repo_a, "org/repo-b": repo_b})
    sessions = tmp_path / "sessions"

    # 1. Mixed-repo session: Repo A touching Repo B via structured tool path.
    write_claude_raw(home, "mixed-ab", [
        claude_msg("user", str(repo_a), "MIXED_AB_MARKER turn in repo a"),
        claude_tool_use(str(repo_a), "Read", {"file_path": str(repo_b / "src/b.py")}),
        claude_msg("assistant", str(repo_a), "dream-mock: " + json.dumps(note("mixed-ab-note"))),
    ])
    # 2. Unknown session claiming Repo A in prose only.
    unknown_dir = tmp_path / "scratch"
    unknown_dir.mkdir()
    write_claude_raw(home, "prose-claim", [
        claude_msg("user", str(unknown_dir), f"PROSE_CLAIM_MARKER working in org/repo-a at {repo_a}"),
        claude_msg("assistant", str(unknown_dir), "dream-mock: " + json.dumps(note("prose-claim-note"))),
    ])
    # 3. Repo B session mentioning Repo A in prose only (must stay ONLY in Repo B).
    write_claude_raw(home, "repo-b-mentions-a", [
        claude_msg("user", str(repo_b), f"REPO_B_MARKER comparing with org/repo-a at {repo_a}"),
        claude_msg("assistant", str(repo_b), "dream-mock: " + json.dumps(note("repo-b-only-note"))),
    ])
    # 4. Clean Repo A session.
    write_claude_raw(home, "repo-a-clean", [
        claude_msg("user", str(repo_a), "REPO_A_CLEAN_MARKER"),
        claude_msg("assistant", str(repo_a), "dream-mock: " + json.dumps(note("repo-a-only-note"))),
    ])

    exp = brain_cmd(fac / "brain", "export", "--out", str(sessions), "--quiet", "0")
    assert exp.returncode == 0, exp.stderr
    assert not (sessions / "claude-code" / "mixed-ab.jsonl").exists()
    assert not (sessions / "claude-code" / "prose-claim.jsonl").exists()
    assert (sessions / "claude-code" / "repo-b-mentions-a.jsonl").is_file()
    assert (sessions / "claude-code" / "repo-a-clean.jsonl").is_file()
    assert "skipped claude-code/mixed-ab: mixed_repos" in exp.stderr
    assert "skipped claude-code/prose-claim: not_a_git_repo" in exp.stderr

    # Search scoped to Repo A vs Repo B: zero foreign markers in either sibling.
    sa_a = brain_cmd(fac / "brain", "sessions", "search", "--sessions", str(sessions), "--project", "repo-a", "--json", "REPO_A_CLEAN_MARKER")
    assert len(json.loads(sa_a.stdout)) == 1
    for marker in ("MIXED_AB_MARKER", "PROSE_CLAIM_MARKER", "REPO_B_MARKER"):
        sa = brain_cmd(fac / "brain", "sessions", "search", "--sessions", str(sessions), "--project", "repo-a", "--json", marker)
        assert json.loads(sa.stdout) == []
    sb_b = brain_cmd(fac / "brain", "sessions", "search", "--sessions", str(sessions), "--project", "repo-b", "--json", "REPO_B_MARKER")
    assert len(json.loads(sb_b.stdout)) == 1
    sb_a = brain_cmd(fac / "brain", "sessions", "search", "--sessions", str(sessions), "--project", "repo-b", "--json", "REPO_A_CLEAN_MARKER")
    assert json.loads(sb_a.stdout) == []

    # Dream: Repo A gets only repo-a-only-note; Repo B gets only repo-b-only-note; mixed and unknown stay out.
    r = hq_cmd("brain", "dream", *DREAM, "--sessions", str(sessions), cwd=fac)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repo_a, "branch", "--list", "dream/*", "--format=%(refname:short)").split() == ["dream/repo-a-only-note"]
    assert git(repo_b, "branch", "--list", "dream/*", "--format=%(refname:short)").split() == ["dream/repo-b-only-note"]
    assert git(fac, "branch", "--list", "dream/*", "--format=%(refname:short)").split() == []


# ---- Proof row 3: linked worktree + moved checkout + reused path + missing unverified path

def test_row3_linked_worktree_moved_checkout_path_reuse_and_missing_path(env):
    tmp_path, home, bare = env
    old_a = tmp_path / "repo-a"
    repo_a = make_git_repo(old_a, "org/repo-a", {"memory/.gitkeep": "", "src/a.py": "a = 1\n"}, bare)
    repo_b = make_git_repo(tmp_path / "repo-b", "org/repo-b", {"memory/.gitkeep": "", "src/b.py": "b = 1\n"}, bare)
    wt_a = tmp_path / "repo-a-wt-beside-b"
    git(repo_a, "worktree", "add", "-q", "-b", "wt-a", str(wt_a))
    fac = make_factory(tmp_path, bare, "fac", {"org/repo-a": repo_a, "org/repo-b": repo_b})
    sessions = tmp_path / "sessions"

    # Session in Repo A linked worktree beside Repo B.
    write_claude_raw(home, "wt-a", [
        claude_msg("user", str(wt_a), "WT_A_MARKER worktree turn"),
        claude_tool_use(str(wt_a), "Read", {"file_path": str(wt_a / "src/a.py")}),
        claude_msg("assistant", str(wt_a), "dream-mock: " + json.dumps(note("wt-a-note"))),
    ])
    # Session in Repo A main checkout before move (with tool call inside old_a).
    write_claude_raw(home, "main-a", [
        claude_msg("user", str(old_a), "MOVED_A_MARKER main checkout turn"),
        claude_tool_use(str(old_a), "Read", {"file_path": str(old_a / "src/a.py")}),
        claude_msg("assistant", str(old_a), "dream-mock: " + json.dumps(note("moved-a-note"))),
    ])
    # Session with missing unverified path.
    write_claude_raw(home, "missing-1", [
        claude_msg("user", str(tmp_path / "never-existed-repo"), "MISSING_SECRET_MARKER"),
        claude_msg("assistant", str(tmp_path / "never-existed-repo"), "ok"),
    ])

    exp = brain_cmd(fac / "brain", "export", "--out", str(sessions), "--quiet", "0")
    assert exp.returncode == 0, exp.stderr
    assert (sessions / "claude-code" / "wt-a.jsonl").is_file()
    assert (sessions / "claude-code" / "main-a.jsonl").is_file()
    assert not (sessions / "claude-code" / "missing-1.jsonl").exists()
    assert "skipped claude-code/missing-1: missing_path" in exp.stderr
    assert "MISSING_SECRET_MARKER" not in exp.stderr

    # Warm the session search index BEFORE moving Repo A to verify cached rows survive moves without leaking.
    pre = brain_cmd(fac / "brain", "sessions", "search", "--sessions", str(sessions), "--project", "repo-a", "--json", "MOVED_A_MARKER")
    assert pre.returncode == 0 and len(json.loads(pre.stdout)) == 1

    # Move exported Repo A to a new path, update .hq/repos.yml, and put Repo B at Repo A's old path
    # (without repairing wt_a, proving exported Git identity survives even an un-repaired worktree).
    new_a = tmp_path / "repo-a-moved"
    shutil.move(str(old_a), str(new_a))
    shutil.move(str(repo_b), str(old_a))
    (fac / ".hq" / "repos.yml").write_text(f"org/repo-a: {new_a}\norg/repo-b: {old_a}\n", encoding="utf-8")

    # Also place a legacy unverified missing-path session directly into sessions/ to test search + dream refusal.
    write_exported(sessions, "claude-code", "missing-direct", {
        "cwd": str(tmp_path / "deleted-unverified"), "title": "MISSING_DIRECT_TITLE",
    }, [
        {"type": "user", "at": "2026-12-19T10:00:00Z", "text": "MISSING_DIRECT_CONTENT"},
    ])

    # Search: Repo A (by name and by new path) keeps BOTH; Repo B (by name and by reused old_a path) gets NEITHER.
    for proj in ("repo-a", str(new_a)):
        for marker in ("WT_A_MARKER", "MOVED_A_MARKER"):
            sr = brain_cmd(fac / "brain", "sessions", "search", "--sessions", str(sessions), "--project", proj, "--json", marker)
            assert sr.returncode == 0, sr.stderr
            assert len(json.loads(sr.stdout)) == 1, (proj, marker, sr.stdout)
    for proj in ("repo-b", str(old_a)):
        for marker in ("WT_A_MARKER", "MOVED_A_MARKER", "MISSING_DIRECT_CONTENT"):
            sr = brain_cmd(fac / "brain", "sessions", "search", "--sessions", str(sessions), "--project", proj, "--json", marker)
            assert sr.returncode == 0, sr.stderr
            assert json.loads(sr.stdout) == [], (proj, marker, sr.stdout)
            assert "MISSING_DIRECT_TITLE" not in sr.stderr and "MISSING_DIRECT_CONTENT" not in sr.stderr

    # Dream: Repo A gets both notes; Repo B gets neither; missing-direct refused without content.
    r = hq_cmd("brain", "dream", *DREAM, "--sessions", str(sessions), cwd=fac)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "dream: skipped claude-code/missing-direct: missing_path" in r.stderr
    assert "MISSING_DIRECT_TITLE" not in r.stdout + r.stderr
    assert "MISSING_DIRECT_CONTENT" not in r.stdout + r.stderr
    a_branches = git(new_a, "branch", "--list", "dream/*", "--format=%(refname:short)").split()
    assert len(a_branches) == 1
    a_files = set(git(new_a, "diff", "--name-only", "main", a_branches[0]).split())
    assert {"memory/wt-a-note.md", "memory/moved-a-note.md"} <= a_files
    assert git(old_a, "branch", "--list", "dream/*", "--format=%(refname:short)").split() == []


# ---- Proof row 4: unknown owners and repeated catch-ups leak no content and keep rightful sources

def test_row4_all_factories_repeated_catch_up_leak_free_and_idempotent(env):
    tmp_path, _home, bare = env
    fac_a = make_factory(tmp_path, bare, "fac-a")
    fac_b = make_factory(tmp_path, bare, "fac-b")
    # Factory C maps to a checkout with a mismatched GitHub origin (refused in --all-factories),
    # while mixed session also targets Factory C's path!
    fac_c = make_factory(tmp_path, bare, "fac-c", github_remote=True)
    git(fac_c, "remote", "set-url", "origin", "https://github.com/org/wrong-factory.git")
    register_org(tmp_path, {"org/fac-a": fac_a, "org/fac-b": fac_b, "org/fac-c": fac_c})
    sessions = tmp_path / "sessions"

    markers = (
        "TURN_MARKER_A", "TITLE_MARKER_A",
        "TURN_MARKER_B", "TITLE_MARKER_B",
        "TURN_MARKER_MIXED", "TITLE_MARKER_MIXED",
        "TURN_MARKER_UNKNOWN", "TITLE_MARKER_UNKNOWN",
    )
    write_exported(sessions, "claude-code", "s-a1", {"cwd": str(fac_a), "title": "TITLE_MARKER_A"}, [
        {"type": "user", "at": "2026-12-19T10:00:00Z", "text": "TURN_MARKER_A"},
        {"type": "assistant", "at": "2026-12-19T10:00:01Z",
         "text": "dream-mock: " + json.dumps({**note("old-a"), "kind": "lesson", "tags": ["a"]})},
    ])
    write_exported(sessions, "claude-code", "s-b1", {"cwd": str(fac_b), "title": "TITLE_MARKER_B"}, [
        {"type": "user", "at": "2026-12-19T10:00:00Z", "text": "TURN_MARKER_B"},
        {"type": "assistant", "at": "2026-12-19T10:00:01Z",
         "text": "dream-mock: " + json.dumps({**note("old-b"), "kind": "lesson", "tags": ["b"]})},
    ])
    write_exported(sessions, "claude-code", "s-mixed", {"cwd": str(fac_a), "title": "TITLE_MARKER_MIXED"}, [
        {"type": "user", "at": "2026-12-19T10:00:00Z", "text": "TURN_MARKER_MIXED"},
        {"type": "tool_call", "at": "2026-12-19T10:00:01Z", "name": "Read",
         "input": {"file_path": str(fac_b / "hq.yml")}},
        {"type": "assistant", "at": "2026-12-19T10:00:02Z",
         "text": "dream-mock: " + json.dumps({**note("mixed-note"), "kind": "lesson", "tags": ["m"]})},
    ])
    write_exported(sessions, "claude-code", "s-unknown",
                   {"cwd": str(tmp_path / "nowhere"), "title": "TITLE_MARKER_UNKNOWN"}, [
        {"type": "user", "at": "2026-12-19T10:00:00Z", "text": "TURN_MARKER_UNKNOWN"},
        {"type": "assistant", "at": "2026-12-19T10:00:01Z",
         "text": "dream-mock: " + json.dumps({**note("unknown-note"), "kind": "lesson", "tags": ["u"]})},
    ])

    # First catch-up: Factory C is refused (mismatched origin), Factory A and B catch up cleanly.
    r1 = hq_cmd("brain", "dream", "--all-factories", "--catch-up", "--no-github",
                "--sessions", str(sessions), cwd=fac_a)
    assert r1.returncode != 0  # Factory C failed
    assert "fac-c" in r1.stderr
    for m in markers:
        assert m not in r1.stdout + r1.stderr

    state_a = hq.dream_state_path(fac_a)
    state_b = hq.dream_state_path(fac_b)
    assert state_a.is_file() and state_b.is_file()
    state_a_bytes = state_a.read_bytes()
    state_b_bytes = state_b.read_bytes()
    for state_bytes in (state_a_bytes, state_b_bytes):
        text = state_bytes.decode("utf-8")
        for m in markers:
            assert m not in text

    # Second catch-up: idempotent (0 new items for A and B; bookmark files byte-identical; no leaks).
    r2 = hq_cmd("brain", "dream", "--all-factories", "--catch-up", "--no-github",
                "--sessions", str(sessions), cwd=fac_a)
    assert r2.returncode != 0
    for m in markers:
        assert m not in r2.stdout + r2.stderr
    assert state_a.read_bytes() == state_a_bytes
    assert state_b.read_bytes() == state_b_bytes

    # Immediate --mock Dream per owner: nothing old, mixed, or unknown leaks into proposals.
    for fac in (fac_a, fac_b):
        r = hq_cmd("brain", "dream", *DREAM, "--sessions", str(sessions), cwd=fac)
        assert r.returncode == 0, r.stdout + r.stderr
        assert git(fac, "branch", "--list", "dream/*", "--format=%(refname:short)").split() == []
        for m in markers:
            assert m not in r.stdout + r.stderr

    # New rightful session for Factory A after catch-up still lands cleanly in Factory A alone.
    time.sleep(0.02)
    write_exported(sessions, "claude-code", "s-a2", {"cwd": str(fac_a), "title": "fresh a"}, [
        {"type": "user", "at": "2026-12-20T10:00:00Z", "text": "fresh rightful work"},
        {"type": "assistant", "at": "2026-12-20T10:00:01Z",
         "text": "dream-mock: " + json.dumps({**note("fresh-a-lesson"), "kind": "lesson", "tags": ["a"]})},
    ])
    ra = hq_cmd("brain", "dream", *DREAM, "--sessions", str(sessions), cwd=fac_a)
    assert ra.returncode == 0, ra.stdout + ra.stderr
    assert git(fac_a, "branch", "--list", "dream/*", "--format=%(refname:short)").split() == ["dream/fresh-a-lesson"]
    assert git(fac_b, "branch", "--list", "dream/*", "--format=%(refname:short)").split() == []


# ---- Proof row 5: normal local sessions stay usable across export, search, dream (all 4 harnesses)

def test_row5_normal_local_sessions_usable_across_harnesses(env):
    tmp_path, home, bare = env
    repo_a = make_git_repo(tmp_path / "repo-a", "org/repo-a", {"memory/.gitkeep": "", "src/a.py": "a = 1\n"}, bare)
    fac = make_factory(tmp_path, bare, "fac", {"org/repo-a": repo_a})
    sessions = tmp_path / "sessions"

    # 1. Claude Code single-factory session (including a harmless /tmp scratch file touch).
    write_claude_raw(home, "norm-fac", [
        claude_msg("user", str(fac / "src"), "NORM_FAC_MARKER local factory work"),
        claude_tool_use(str(fac / "src"), "Read", {"file_path": "/tmp/harmless-scratch.txt"}),
        claude_msg("assistant", str(fac / "src"),
                   "dream-mock: " + json.dumps({**note("norm-fac-lesson"), "kind": "lesson", "tags": ["ok"]})),
    ])
    # 2. Codex single-repo session.
    codex_path = home / ".codex" / "sessions" / "2026" / "12" / "rollout-2026-12-19T10-00-00-norm-repo.jsonl"
    codex_path.parent.mkdir(parents=True, exist_ok=True)
    codex_path.write_text("".join(json.dumps(r) + "\n" for r in [
        {"type": "session_meta", "timestamp": "2026-12-19T10:00:00Z", "payload": {"cwd": str(repo_a)}},
        {"type": "response_item", "timestamp": "2026-12-19T10:00:01Z",
         "payload": {"type": "message", "role": "user", "content": "NORM_REPO_MARKER codex work"}},
        {"type": "response_item", "timestamp": "2026-12-19T10:00:02Z",
         "payload": {"type": "message", "role": "assistant",
                     "content": "dream-mock: " + json.dumps(note("norm-repo-note"))}},
    ]), encoding="utf-8")
    os.utime(codex_path, (OLD_TIME, OLD_TIME))

    exp = brain_cmd(fac / "brain", "export", "--out", str(sessions), "--quiet", "0")
    assert exp.returncode == 0, exp.stderr
    assert (sessions / "claude-code" / "norm-fac.jsonl").is_file()
    assert (sessions / "codex" / "norm-repo.jsonl").is_file()

    # Search finds each marker and sessions read works.
    for marker, sid in (("NORM_FAC_MARKER", "norm-fac"), ("NORM_REPO_MARKER", "norm-repo")):
        sr = brain_cmd(fac / "brain", "sessions", "search", "--sessions", str(sessions), "--json", marker)
        assert sr.returncode == 0, sr.stderr
        hits = json.loads(sr.stdout)
        assert [h["session_id"] for h in hits] == [sid]
        rd = brain_cmd(fac / "brain", "sessions", "read", sid, "--turn", "1", "--sessions", str(sessions), "--json")
        assert rd.returncode == 0, rd.stderr
        assert marker in rd.stdout

    # Dream opens each dream/* branch alone.
    r = hq_cmd("brain", "dream", *DREAM, "--sessions", str(sessions), cwd=fac)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(fac, "branch", "--list", "dream/*", "--format=%(refname:short)").split() == ["dream/norm-fac-lesson"]
    assert git(repo_a, "branch", "--list", "dream/*", "--format=%(refname:short)").split() == ["dream/norm-repo-note"]


# ---- Adversarial edge cases: multi-workspace Antigravity, conflicting T3, Codex turn_context, symlinks, host metadata

def test_multi_workspace_antigravity_and_conflicting_t3_and_codex_excluded(env):
    tmp_path, home, bare = env
    repo_a = make_git_repo(tmp_path / "repo-a", "org/repo-a", {"memory/.gitkeep": ""}, bare, github_remote=True)
    repo_b = make_git_repo(tmp_path / "repo-b", "org/repo-b", {"memory/.gitkeep": ""}, bare, github_remote=True)
    fac = make_factory(tmp_path, bare, "fac", {"org/repo-a": repo_a, "org/repo-b": repo_b})
    sessions = tmp_path / "sessions"

    # Antigravity conversation spanning both repo-a and repo-b in workspace_uris.
    ag_root = home / ".gemini" / "antigravity-cli"
    ag_logs = ag_root / "brain" / "ag-mixed" / ".system_generated" / "logs"
    ag_logs.mkdir(parents=True)
    ag_transcript = ag_logs / "transcript.jsonl"
    ag_transcript.write_text(json.dumps({"type": "USER_INPUT", "created_at": "2026-12-19T10:00:00Z",
                                         "content": "AG_MIXED_MARKER"}) + "\n", encoding="utf-8")
    os.utime(ag_transcript, (OLD_TIME, OLD_TIME))
    with sqlite3.connect(ag_root / "conversation_summaries.db") as db:
        db.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, workspace_uris TEXT,"
                   " status TEXT, not_fully_idle INTEGER)")
        db.execute("INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?)",
                   ("ag-mixed", "AG_TITLE", json.dumps([f"file://{repo_a}", f"file://{repo_b}"]), "IDLE", 0))

    # T3 Code thread with worktreePath in repo-a and workspace_root in repo-b.
    t3_db = home / ".t3" / "userdata" / "statev2.sqlite"
    t3_db.parent.mkdir(parents=True)
    with sqlite3.connect(t3_db) as db:
        db.executescript("""
            CREATE TABLE projection_projects (project_id TEXT, workspace_root TEXT);
            CREATE TABLE orchestration_v2_projection_threads (thread_id TEXT, project_id TEXT, title TEXT,
                payload_json TEXT, updated_at TEXT, deleted_at TEXT);
            CREATE TABLE orchestration_v2_projection_runs (thread_id TEXT, status TEXT);
            CREATE TABLE orchestration_v2_projection_provider_threads (thread_id TEXT, provider TEXT,
                provider_session_id TEXT, payload_json TEXT, first_run_ordinal INTEGER);
            CREATE TABLE orchestration_v2_projection_turn_items (turn_item_id TEXT, thread_id TEXT, type TEXT,
                payload_json TEXT, ordinal INTEGER, updated_at TEXT);
        """)
        db.execute("INSERT INTO projection_projects VALUES ('p1', ?)", (str(repo_b),))
        db.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('t3-conflict', 'p1', 'T3_TITLE', ?, ?, NULL)",
                   (json.dumps({"worktreePath": str(repo_a), "createdAt": "2026-12-19T10:00:00Z",
                                "updatedAt": "2026-12-19T10:00:00Z"}), "2026-12-19T10:00:00Z"))
        db.execute("INSERT INTO orchestration_v2_projection_turn_items VALUES ('i1', 't3-conflict', 'user_message', ?, 1, ?)",
                   (json.dumps({"text": "T3_CONFLICT_MARKER", "startedAt": "2026-12-19T10:00:00Z"}),
                    "2026-12-19T10:00:00Z"))

    # Codex session with turn_context changing cwd to repo-b, and another with conflicting git.repository_url.
    cdir = home / ".codex" / "sessions" / "2026" / "12"
    cdir.mkdir(parents=True)
    for sid, recs in (
        ("codex-shift", [
            {"type": "session_meta", "timestamp": "2026-12-19T10:00:00Z", "payload": {"cwd": str(repo_a)}},
            {"type": "turn_context", "timestamp": "2026-12-19T10:00:01Z", "payload": {"cwd": str(repo_b)}},
            {"type": "response_item", "timestamp": "2026-12-19T10:00:02Z",
             "payload": {"type": "message", "role": "user", "content": "CODEX_SHIFT_MARKER"}},
        ]),
        ("codex-git-conflict", [
            {"type": "session_meta", "timestamp": "2026-12-19T10:00:00Z",
             "payload": {"cwd": str(repo_a), "git": {"repository_url": "https://github.com/org/repo-b.git"}}},
            {"type": "response_item", "timestamp": "2026-12-19T10:00:01Z",
             "payload": {"type": "message", "role": "user", "content": "CODEX_GIT_CONFLICT_MARKER"}},
        ]),
    ):
        p = cdir / f"rollout-2026-12-19T10-00-00-{sid}.jsonl"
        p.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
        os.utime(p, (OLD_TIME, OLD_TIME))

    # Claude Code session touching repo-b via a symlink inside repo-a and via relative traversal ../repo-b.
    (repo_a / "escape-link").symlink_to(repo_b)
    write_claude_raw(home, "sym-escape", [
        claude_msg("user", str(repo_a), "SYM_ESCAPE_MARKER"),
        claude_tool_use(str(repo_a), "Read", {"file_path": str(repo_a / "escape-link" / "memory")}),
    ])
    write_claude_raw(home, "rel-escape", [
        claude_msg("user", str(repo_a), "REL_ESCAPE_MARKER"),
        claude_tool_use(str(repo_a), "Read", {"file_path": "../repo-b/memory/.gitkeep"}),
    ])

    exp = brain_cmd(fac / "brain", "export", "--out", str(sessions), "--quiet", "0")
    assert exp.returncode == 0, exp.stderr
    assert not list(sessions.rglob("*.jsonl"))
    assert "skipped antigravity/ag-mixed: mixed_repos" in exp.stderr
    assert "skipped t3-code/t3-conflict: mixed_repos" in exp.stderr
    assert "skipped codex/codex-shift: mixed_repos" in exp.stderr
    assert "skipped codex/codex-git-conflict: conflicting_metadata" in exp.stderr
    assert "skipped claude-code/sym-escape: mixed_repos" in exp.stderr
    assert "skipped claude-code/rel-escape: mixed_repos" in exp.stderr
    for leaked in ("AG_TITLE", "T3_TITLE", "AG_MIXED_MARKER", "T3_CONFLICT_MARKER",
                   "CODEX_SHIFT_MARKER", "CODEX_GIT_CONFLICT_MARKER"):
        assert leaked not in exp.stderr


def test_trusted_host_metadata_disambiguates_and_catches_conflicts(env, monkeypatch):
    tmp_path, home, bare = env
    shared = make_git_repo(tmp_path / "shared", "org/shared", {"memory/.gitkeep": ""}, bare)
    fac_a = make_factory(tmp_path, bare, "fac-a", {"org/shared": shared})
    fac_b = make_factory(tmp_path, bare, "fac-b", {"org/shared": shared})
    register_org(tmp_path, {"org/fac-a": fac_a, "org/fac-b": fac_b})
    sessions = tmp_path / "sessions"

    write_claude_raw(home, "ambig-no-meta", [claude_msg("user", str(shared), "AMBIG_MARKER")])
    write_claude_raw(home, "with-meta-a", [claude_msg("user", str(shared), "META_A_MARKER")])
    write_claude_raw(home, "meta-conflict", [claude_msg("user", str(fac_a), "META_CONFLICT_MARKER")])

    meta_file = home / ".local" / "state" / "hq" / "session-metadata.json"
    meta_file.parent.mkdir(parents=True, exist_ok=True)
    meta_file.write_text(json.dumps({
        "claude-code/with-meta-a": {"factory": "org/fac-a", "repo": "org/shared"},
        "claude-code/meta-conflict": {"factory": "org/fac-b"},
    }), encoding="utf-8")
    meta_file.chmod(0o600)
    monkeypatch.setenv("HQ_BRAIN_HOST_METADATA", str(meta_file))

    exp = brain_cmd(fac_a / "brain", "export", "--out", str(sessions), "--quiet", "0")
    assert exp.returncode == 0, exp.stderr
    assert not (sessions / "claude-code" / "ambig-no-meta.jsonl").exists()
    assert "skipped claude-code/ambig-no-meta: ambiguous_owner" in exp.stderr
    assert not (sessions / "claude-code" / "meta-conflict.jsonl").exists()
    assert "skipped claude-code/meta-conflict: conflicting_metadata" in exp.stderr
    assert (sessions / "claude-code" / "with-meta-a.jsonl").is_file()
    header = json.loads((sessions / "claude-code" / "with-meta-a.jsonl").read_text().splitlines()[0])
    assert header["scope"]["factory"] == "org/fac-a"
    assert header["scope"]["host_metadata"] is True


def test_check1_defect1_shared_repo_factory_filter_on_search_and_read(env, monkeypatch):
    """Factory B's scoped search and read never expose a shared-repo session assigned to Factory A."""
    tmp_path, home, bare = env
    shared = make_git_repo(tmp_path / "shared", "org/shared", {"memory/.gitkeep": ""}, bare)
    fac_a = make_factory(tmp_path, bare, "fac-a", {"org/shared": shared})
    fac_b = make_factory(tmp_path, bare, "fac-b", {"org/shared": shared})
    register_org(tmp_path, {"org/fac-a": fac_a, "org/fac-b": fac_b})
    sessions = tmp_path / "sessions"

    write_claude_raw(home, "shared-a", [
        claude_msg("user", str(shared), "SHARED_A_ONLY_MARKER work for factory A"),
        claude_msg("assistant", str(shared), "dream-mock: " + json.dumps(note("shared-a-note"))),
    ])
    meta_file = home / ".local" / "state" / "hq" / "session-metadata.json"
    meta_file.parent.mkdir(parents=True, exist_ok=True)
    meta_file.write_text(json.dumps({
        "claude-code/shared-a": {"factory": "org/fac-a", "repo": "org/shared"},
    }), encoding="utf-8")
    meta_file.chmod(0o600)
    monkeypatch.setenv("HQ_BRAIN_HOST_METADATA", str(meta_file))

    exp = brain_cmd(fac_a / "brain", "export", "--out", str(sessions), "--quiet", "0")
    assert exp.returncode == 0, exp.stderr
    assert (sessions / "claude-code" / "shared-a.jsonl").is_file()

    # Factory A sees it in search (with and without --project) and read.
    for extra in ((), ("--project", "shared")):
        sa = brain_cmd(fac_a / "brain", "sessions", "search", "--sessions", str(sessions), *extra, "--json", "SHARED_A_ONLY_MARKER")
        assert sa.returncode == 0 and len(json.loads(sa.stdout)) == 1, sa.stdout + sa.stderr
    ra = brain_cmd(fac_a / "brain", "sessions", "read", "shared-a", "--turn", "1", "--sessions", str(sessions), "--json")
    assert ra.returncode == 0 and "SHARED_A_ONLY_MARKER" in ra.stdout, ra.stderr

    # Factory B must NOT see it in search (with or without --project), unscoped --project org/fac-b, or read.
    for root, extra in ((fac_b / "brain", ()), (fac_b / "brain", ("--project", "shared")), (None, ("--project", "org/fac-b"))):
        sb = brain_cmd(root, "sessions", "search", "--sessions", str(sessions), *extra, "--json", "SHARED_A_ONLY_MARKER")
        assert sb.returncode == 0 and json.loads(sb.stdout) == [], (root, extra, sb.stdout)
    rb = brain_cmd(fac_b / "brain", "sessions", "read", "shared-a", "--turn", "1", "--sessions", str(sessions), "--json")
    assert rb.returncode != 0 and "SHARED_A_ONLY_MARKER" not in rb.stdout + rb.stderr


def test_check1_defect2_cache_revalidates_conflicting_host_metadata(env, monkeypatch):
    """Adding conflicting trusted host metadata invalidates cached search, cached read, and re-export."""
    tmp_path, home, bare = env
    fac_a = make_factory(tmp_path, bare, "fac-a")
    fac_b = make_factory(tmp_path, bare, "fac-b")
    register_org(tmp_path, {"org/fac-a": fac_a, "org/fac-b": fac_b})
    sessions = tmp_path / "sessions"
    db_path = sessions.with_name(sessions.name + ".search.sqlite")

    write_claude_raw(home, "fac-a-1", [
        claude_msg("user", str(fac_a), "CACHED_A_MARKER valid factory A turn"),
        claude_msg("assistant", str(fac_a), "ok"),
    ])
    exp1 = brain_cmd(fac_a / "brain", "export", "--out", str(sessions), "--quiet", "0")
    assert exp1.returncode == 0 and (sessions / "claude-code" / "fac-a-1.jsonl").is_file(), exp1.stderr

    # Warm the search index and verify both search and read succeed.
    s1 = brain_cmd(fac_a / "brain", "sessions", "search", "--sessions", str(sessions), "--json", "CACHED_A_MARKER")
    assert s1.returncode == 0 and len(json.loads(s1.stdout)) == 1
    r1 = brain_cmd(fac_a / "brain", "sessions", "read", "fac-a-1", "--turn", "1", "--sessions", str(sessions), "--json")
    assert r1.returncode == 0 and "CACHED_A_MARKER" in r1.stdout

    # Add conflicting trusted host metadata naming Factory B for the Factory A session.
    meta_file = home / ".local" / "state" / "hq" / "session-metadata.json"
    meta_file.parent.mkdir(parents=True, exist_ok=True)
    meta_file.write_text(json.dumps({"claude-code/fac-a-1": {"factory": "org/fac-b"}}), encoding="utf-8")
    meta_file.chmod(0o600)
    monkeypatch.setenv("HQ_BRAIN_HOST_METADATA", str(meta_file))

    # Cached search (no --reindex) must reject and purge it from .search.sqlite.
    s2 = brain_cmd(fac_a / "brain", "sessions", "search", "--sessions", str(sessions), "--json", "CACHED_A_MARKER")
    assert s2.returncode == 0 and json.loads(s2.stdout) == []
    assert "skipped claude-code/fac-a-1: conflicting_metadata" in s2.stderr
    assert "CACHED_A_MARKER" not in s2.stderr
    assert not sqlite_contains(db_path, "CACHED_A_MARKER")

    # Re-warm without host metadata, then verify cached sessions read (no --reindex) also rejects and purges it.
    monkeypatch.delenv("HQ_BRAIN_HOST_METADATA")
    meta_file.unlink()
    s3 = brain_cmd(fac_a / "brain", "sessions", "search", "--sessions", str(sessions), "--json", "CACHED_A_MARKER")
    assert s3.returncode == 0 and len(json.loads(s3.stdout)) == 1
    meta_file.write_text(json.dumps({"claude-code/fac-a-1": {"factory": "org/fac-b"}}), encoding="utf-8")
    meta_file.chmod(0o600)
    monkeypatch.setenv("HQ_BRAIN_HOST_METADATA", str(meta_file))
    r2 = brain_cmd(fac_a / "brain", "sessions", "read", "fac-a-1", "--turn", "1", "--sessions", str(sessions), "--json")
    assert r2.returncode != 0 and "CACHED_A_MARKER" not in r2.stdout + r2.stderr
    assert "skipped claude-code/fac-a-1: conflicting_metadata" in r2.stderr
    assert not sqlite_contains(db_path, "CACHED_A_MARKER")

    # Re-export with unchanged raw fingerprint must revalidate, skip, and unlink the stale export.
    exp2 = brain_cmd(fac_a / "brain", "export", "--out", str(sessions), "--quiet", "0")
    assert exp2.returncode == 0
    assert "unchanged 0" in exp2.stdout and "skipped 1 out-of-scope" in exp2.stdout
    assert "skipped claude-code/fac-a-1: conflicting_metadata" in exp2.stderr
    assert "CACHED_A_MARKER" not in exp2.stderr
    assert not (sessions / "claude-code" / "fac-a-1.jsonl").exists()

