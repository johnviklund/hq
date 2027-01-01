"""`hq worktrees prune` and automatic pruning from `hq conduct` and `hq wake` (#257)."""
from __future__ import annotations

import argparse
import concurrent.futures
import fcntl
import json
import os
import socket
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import hq
import hq_web
import pytest
import test_wake
import yaml
from t3_stub import Stub

HQ = Path(hq.__file__).resolve()
REPO = Path(__file__).resolve().parent.parent
GH_STUB = REPO / ".agents" / "skills" / "verify-hq" / "scripts" / "stubs" / "gh.py"

STUB_CONDUCTOR = """import os, sys
if "--help" in sys.argv:
    print("usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]")
    sys.exit(0)
repo = sys.argv[sys.argv.index("--repo") + 1]
with open(os.path.join(repo, "stub-work.txt"), "w") as f:
    f.write("in-progress\\n")
sys.exit(int(os.environ.get("STUB_EXIT", "0")))
"""


def _clean_git_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({
        "GIT_AUTHOR_NAME": "tester",
        "GIT_AUTHOR_EMAIL": "tester@example.com",
        "GIT_COMMITTER_NAME": "tester",
        "GIT_COMMITTER_EMAIL": "tester@example.com",
    })
    if extra:
        env.update(extra)
    return env


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
        env=_clean_git_env(),
    ).stdout


def _unused_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _install_gh_stub(tmp_path: Path, monkeypatch, seed: dict) -> tuple[Path, Path]:
    bin_dir = tmp_path / "gh-bin"
    bin_dir.mkdir(exist_ok=True)
    gh_bin = bin_dir / "gh"
    gh_bin.write_text(f"#!/bin/sh\nexec {sys.executable} {GH_STUB} \"$@\"\n", encoding="utf-8")
    gh_bin.chmod(0o755)
    seed_path = tmp_path / "gh-seed.json"
    log_path = tmp_path / "gh-log.jsonl"
    seed_path.write_text(json.dumps(seed), encoding="utf-8")
    monkeypatch.setenv("VERIFY_HQ_GH_SEED", str(seed_path))
    monkeypatch.setenv("VERIFY_HQ_GH_LOG", str(log_path))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return seed_path, log_path


def _write_seed(seed_path: Path, seed: dict) -> None:
    seed_path.write_text(json.dumps(seed), encoding="utf-8")


def _run_hq(root: Path, *args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = _clean_git_env(extra_env)
    return subprocess.run(
        [sys.executable, str(HQ), "--root", str(root), *args],
        capture_output=True,
        text=True,
        cwd=root,
        env=env,
    )


def _conductor_line(event: str, at: str, **extra) -> dict:
    return {"v": 1, "step": "conductor", "event": event, "at": at, **extra}


def _branches(checkout: Path) -> set[str]:
    out = _git(checkout, "for-each-ref", "--format=%(refname:short)", "refs/heads/")
    return {line.strip() for line in out.splitlines() if line.strip()}


def _worktree_paths(checkout: Path) -> set[str]:
    out = _git(checkout, "worktree", "list", "--porcelain")
    return {
        str(Path(line.split(" ", 1)[1]).resolve())
        for line in out.splitlines()
        if line.startswith("worktree ")
    }


def _common_dir(checkout: Path) -> Path:
    return Path(_git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())


def _wt_git_dir(wt: Path) -> Path:
    return Path(_git(wt, "rev-parse", "--path-format=absolute", "--git-dir").strip())


def _add_jflow_worktree(
    checkout: Path,
    state_home: Path,
    repo: str,
    number: int,
    *,
    commit_file: str | None = None,
    commit_text: str = "work\n",
    merge_to_origin: bool = False,
    log_lines: list[dict] | None = None,
) -> tuple[Path, Path, str]:
    """Create linked worktree `jflow/<number>` under `state_home/hq/worktrees/<repo>/<number>`."""
    wt = state_home / "hq" / "worktrees" / repo / str(number)
    wt.parent.mkdir(parents=True, exist_ok=True)
    _git(checkout, "worktree", "add", "-q", "-b", f"jflow/{number}", str(wt), "origin/main")
    if commit_file:
        (wt / commit_file).write_text(commit_text, encoding="utf-8")
        _git(wt, "add", commit_file)
        _git(wt, "commit", "-qm", f"Work for #{number}")
    head_oid = _git(wt, "rev-parse", "HEAD").strip()
    if merge_to_origin:
        _git(checkout, "merge", "--no-ff", "-q", "-m", f"Merge jflow/{number}", f"jflow/{number}")
        _git(checkout, "push", "-q", "origin", "main")
    git_dir = _wt_git_dir(wt)
    jdir = git_dir / "jflow" / str(number)
    if log_lines is not None:
        jdir.mkdir(parents=True, exist_ok=True)
        (jdir / "conductor.jsonl").write_text(
            "\n".join(json.dumps(line) for line in log_lines) + "\n",
            encoding="utf-8",
        )
    return wt, jdir, head_oid


@pytest.fixture
def factory(tmp_path: Path, monkeypatch):
    """Isolated temp factory with connected repo `org/demo`, bare `origin`, and offline `gh` stub."""
    state_home = tmp_path / "state"
    config_home = tmp_path / "config"
    state_home.mkdir()
    config_home.mkdir()
    monkeypatch.setenv("XDG_STATE_HOME", str(state_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    monkeypatch.delenv("HQ_ROOT", raising=False)
    monkeypatch.delenv("HQ_T3_URL", raising=False)
    monkeypatch.delenv("HQ_T3_TOKEN", raising=False)
    monkeypatch.delenv("HQ_CONDUCTOR", raising=False)

    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(bare)], check=True, env=_clean_git_env())

    demo = tmp_path / "work" / "demo"
    demo.parent.mkdir(parents=True)
    subprocess.run(["git", "clone", "-q", str(bare), str(demo)], check=True, env=_clean_git_env())
    _git(demo, "config", "commit.gpgsign", "false")
    _git(demo, "config", "core.hooksPath", "/dev/null")
    _git(demo, "checkout", "-q", "-b", "main")
    (demo / "README.md").write_text("# demo\n", encoding="utf-8")
    _git(demo, "add", "README.md")
    _git(demo, "commit", "-qm", "init")
    _git(demo, "push", "-q", "-u", "origin", "main")
    _git(demo, "remote", "set-head", "origin", "main")

    inst = tmp_path / "work" / "inst"
    inst.mkdir()
    (inst / "hq.yml").write_text(
        yaml.safe_dump({
            "schema_version": 1,
            "name": "inst",
            "gate_label": "needs-human",
            "gate_column": "Escalated",
            "jev": True,
            "hosted_agents": True,
            "repos": ["org/demo"],
            "wake": {"enabled": True, "max_active": 1, "lease_minutes": 30},
        }),
        encoding="utf-8",
    )
    (inst / ".hq").mkdir()
    (inst / ".hq" / "repos.yml").write_text(f"org/demo: {demo}\n", encoding="utf-8")

    seed = {"login": "tester", "issues": {"org/demo": []}, "pulls": {"org/demo": []}, "comments": {"org/demo": []}}
    seed_path, gh_log = _install_gh_stub(tmp_path, monkeypatch, seed)

    return {
        "tmp": tmp_path,
        "inst": inst,
        "demo": demo,
        "bare": bare,
        "state_home": state_home,
        "config_home": config_home,
        "seed": seed,
        "seed_path": seed_path,
        "gh_log": gh_log,
    }


def test_prune_archives_logs_and_keeps_feed_and_web_activity(factory):
    """Proof row 1: archive conductor.jsonl and remove git-ancestor and squash-merged worktrees;
    `hq feed` and `hq web` `/api/activity` keep both runs with `worktree: null`."""
    inst, demo, state_home = factory["inst"], factory["demo"], factory["state_home"]

    log10 = [
        _conductor_line("start", "2026-12-06T10:00:00+00:00", **{"for": "build", "model": "m", "effort": "high"}),
        _conductor_line("stop", "2026-12-06T10:05:00+00:00", exit=0, reason="done"),
    ]
    log11 = [
        _conductor_line("start", "2026-12-06T11:00:00+00:00", **{"for": "build", "model": "m", "effort": "high"}),
        _conductor_line("stop", "2026-12-06T11:05:00+00:00", exit=0, reason="done"),
    ]

    wt10, _, _ = _add_jflow_worktree(
        demo, state_home, "org/demo", 10, commit_file="f10.txt", merge_to_origin=True, log_lines=log10,
    )
    wt11, _, oid11 = _add_jflow_worktree(
        demo, state_home, "org/demo", 11, commit_file="f11.txt", merge_to_origin=False, log_lines=log11,
    )
    # Non-jflow linked worktree must never be touched.
    other_wt = factory["tmp"] / "t3-worktree"
    _git(demo, "worktree", "add", "-q", "-b", "t3/keep-me", str(other_wt), "origin/main")

    factory["seed"]["issues"]["org/demo"] = [
        {"number": 10, "title": "Merged ancestor", "state": "open", "labels": [{"name": "ready-for-agent"}],
         "assignees": [], "user": {"login": "tester"}, "body": "", "html_url": "https://github.com/org/demo/issues/10"},
        {"number": 11, "title": "Squash merged", "state": "open", "labels": [{"name": "ready-for-agent"}],
         "assignees": [], "user": {"login": "tester"}, "body": "", "html_url": "https://github.com/org/demo/issues/11"},
    ]
    factory["seed"]["pulls"]["org/demo"] = [
        {
            "number": 111,
            "title": "Squash PR for #11",
            "state": "closed",
            "draft": False,
            "merged_at": "2026-12-06T11:10:00Z",
            "body": "Closes #11",
            "head": {"ref": "jflow/11", "sha": oid11},
            "labels": [],
            "user": {"login": "tester"},
            "html_url": "https://github.com/org/demo/pull/111",
        }
    ]
    _write_seed(factory["seed_path"], factory["seed"])

    # Load `hq web` before pruning too, to confirm live reload keeps timelines without duplicating events.
    web_args = argparse.Namespace(
        root=str(inst), conductor=None, config=None, jflow=None, gate_label=None, gate_column=None,
    )
    console = hq_web.Console(hq, web_args, [{"id": "inst", "name": "inst", "root": inst, "active": True}])
    console.load_threads(initial=True, wait=True)
    server = hq_web.ThreadingHTTPServer(("127.0.0.1", 0), hq_web.Handler)
    server.daemon_threads = True
    server.console = console
    server.allowed_hosts = set()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    console.url = url + "/"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        before_count_10 = console.threads["org/demo#10"].log_count
        assert before_count_10 == 2

        res = _run_hq(inst, "worktrees", "prune", "--json")
        assert res.returncode == 0, res.stderr
        data = json.loads(res.stdout)
        pruned_nums = {item["number"]: item["merged_via"] for item in data["pruned"]}
        assert pruned_nums == {10: "git_ancestor", 11: "github_pr"}
        assert data["skipped"] == []
        assert data["errors"] == []

        assert not wt10.exists() and not wt11.exists()
        assert other_wt.is_dir()
        wt_set = _worktree_paths(demo)
        assert str(wt10.resolve()) not in wt_set and str(wt11.resolve()) not in wt_set
        assert str(other_wt.resolve()) in wt_set

        branches = _branches(demo)
        assert "jflow/10" not in branches and "jflow/11" not in branches
        assert "t3/keep-me" in branches

        common = _common_dir(demo)
        for num, expected in ((10, log10), (11, log11)):
            archived = common / "jflow" / str(num) / "conductor.jsonl"
            assert archived.is_file()
            got = [json.loads(line) for line in archived.read_text(encoding="utf-8").splitlines() if line.strip()]
            assert got == expected

        # `hq feed` still shows both runs from archived conductor.jsonl.
        feed_res = _run_hq(inst, "feed", "--json")
        assert feed_res.returncode == 0, feed_res.stderr
        feed_items = {item["number"]: item for item in json.loads(feed_res.stdout)["items"]}
        assert feed_items[10]["run"] is not None and feed_items[10]["run"]["stage"] == "build"
        assert feed_items[11]["run"] is not None and feed_items[11]["run"]["stage"] == "build"

        # `hq web` `/api/activity` keeps both runs with `worktree: null` and no duplicated events.
        console.load_threads(wait=True)
        assert console.threads["org/demo#10"].log_count == 2
        with urllib.request.urlopen(f"{url}/api/activity?refresh=1") as resp:
            activity = json.loads(resp.read().decode("utf-8"))
        by_id = {item["id"]: item for item in activity["items"]}
        assert by_id["org/demo#10"]["worktree"] is None
        assert by_id["org/demo#11"]["worktree"] is None
        assert any(s["kind"] == "run" for s in by_id["org/demo#10"]["sessions"])
        assert any(s["kind"] == "run" for s in by_id["org/demo#11"]["sessions"])
    finally:
        server.shutdown()
        server.server_close()


def test_prune_dry_run_leaves_disk_untouched(factory):
    """Proof row 2: `--dry-run` reports planned removals and skip reasons with zero disk writes."""
    inst, demo, state_home = factory["inst"], factory["demo"], factory["state_home"]

    wt10, _, _ = _add_jflow_worktree(
        demo, state_home, "org/demo", 10, commit_file="f10.txt", merge_to_origin=True,
        log_lines=[_conductor_line("stop", "2026-12-06T10:00:00+00:00", exit=0, reason="done")],
    )
    wt11, _, _ = _add_jflow_worktree(
        demo, state_home, "org/demo", 11, commit_file="f11.txt", merge_to_origin=True,
    )
    (wt11 / "f11.txt").write_text("dirty edit\n", encoding="utf-8")

    common_jflow = _common_dir(demo) / "jflow"
    assert not common_jflow.exists()

    res = _run_hq(inst, "worktrees", "prune", "--dry-run", "--json")
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    assert data["dry_run"] is True
    assert data["pruned"] == []
    assert [item["number"] for item in data["planned"]] == [10]
    assert data["planned"][0]["planned"] is True
    assert [(item["number"], item["reason"]) for item in data["skipped"]] == [(11, "dirty")]

    assert wt10.is_dir() and wt11.is_dir()
    assert {"jflow/10", "jflow/11"} <= _branches(demo)
    assert not common_jflow.exists()


def test_prune_merges_existing_log_and_keeps_worktree_on_archive_error(factory):
    """Proof row 3: merge overlapping logs chronologically without duplicates, and keep worktree on archive failure."""
    inst, demo, state_home = factory["inst"], factory["demo"], factory["state_home"]
    common = _common_dir(demo)

    line1 = _conductor_line("start", "2026-12-06T09:00:00+00:00", **{"for": "build"})
    line2 = _conductor_line("end", "2026-12-06T09:10:00+00:00", **{"for": "build"})
    line3 = _conductor_line("stop", "2026-12-06T09:20:00+00:00", exit=0, reason="done")

    common_166 = common / "jflow" / "166"
    common_166.mkdir(parents=True)
    (common_166 / "conductor.jsonl").write_text(json.dumps(line1) + "\n", encoding="utf-8")

    wt166, _, _ = _add_jflow_worktree(
        demo, state_home, "org/demo", 166, commit_file="f166.txt", merge_to_origin=True,
        log_lines=[line1, line2, line3],
    )
    wt167, jdir167, _ = _add_jflow_worktree(
        demo, state_home, "org/demo", 167, commit_file="f167.txt", merge_to_origin=True,
        log_lines=[line1, line3],
    )

    ro_dir = common / "jflow" / "167"
    ro_dir.mkdir(parents=True)
    ro_dir.chmod(0o555)
    try:
        res = _run_hq(inst, "worktrees", "prune", "--json")
        assert res.returncode == 0, res.stderr
        data = json.loads(res.stdout)

        assert [item["number"] for item in data["pruned"]] == [166]
        assert not wt166.exists()
        assert "jflow/166" not in _branches(demo)
        archived_lines = [
            json.loads(line)
            for line in (common_166 / "conductor.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert archived_lines == [line1, line2, line3]

        assert [(item["number"], item["reason"]) for item in data["errors"]] == [(167, "archive_failed")]
        assert wt167.is_dir()
        assert (jdir167 / "conductor.jsonl").is_file()
        assert "jflow/167" in _branches(demo)
    finally:
        ro_dir.chmod(0o755)


def test_prune_safety_guards_skip_all_six_unsafe_states(factory):
    """Proof row 4: skip unmerged, unpushed past headRefOid, dirty, untracked, unsynced outbox, and live lock."""
    inst, demo, state_home = factory["inst"], factory["demo"], factory["state_home"]

    # 31: unmerged branch (with a closed-unmerged PR too)
    wt31, _, oid31 = _add_jflow_worktree(demo, state_home, "org/demo", 31, commit_file="f31.txt", merge_to_origin=False)

    # 32: squash-merged PR with 1 extra local commit past headRefOid
    wt32, _, oid32_pr = _add_jflow_worktree(demo, state_home, "org/demo", 32, commit_file="f32.txt", merge_to_origin=False)
    (wt32 / "extra32.txt").write_text("local only\n", encoding="utf-8")
    _git(wt32, "add", "extra32.txt")
    _git(wt32, "commit", "-qm", "Extra local commit")

    # 33: merged with modified tracked file
    wt33, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 33, commit_file="f33.txt", merge_to_origin=True)
    (wt33 / "f33.txt").write_text("modified\n", encoding="utf-8")

    # 34: merged with untracked file
    wt34, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 34, commit_file="f34.txt", merge_to_origin=True)
    (wt34 / "untracked.tmp").write_text("scratch\n", encoding="utf-8")

    # 35: merged with non-empty outbox.jsonl
    wt35, jdir35, _ = _add_jflow_worktree(demo, state_home, "org/demo", 35, commit_file="f35.txt", merge_to_origin=True)
    jdir35.mkdir(parents=True, exist_ok=True)
    (jdir35 / "outbox.jsonl").write_text('{"op":"note"}\n', encoding="utf-8")

    # 36: merged with live exclusive flock on conductor.lock
    wt36, jdir36, _ = _add_jflow_worktree(demo, state_home, "org/demo", 36, commit_file="f36.txt", merge_to_origin=True)
    jdir36.mkdir(parents=True, exist_ok=True)
    lock_fd = os.open(jdir36 / "conductor.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    factory["seed"]["pulls"]["org/demo"] = [
        {
            "number": 231,
            "state": "closed",
            "merged_at": None,
            "head": {"ref": "jflow/31", "sha": oid31},
        },
        {
            "number": 232,
            "state": "closed",
            "merged_at": "2026-12-06T12:00:00Z",
            "head": {"ref": "jflow/32", "sha": oid32_pr},
        },
    ]
    _write_seed(factory["seed_path"], factory["seed"])

    try:
        res = _run_hq(inst, "worktrees", "prune", "--json")
        assert res.returncode == 0, res.stderr
        data = json.loads(res.stdout)
        assert data["pruned"] == []
        reasons = {item["number"]: item["reason"] for item in data["skipped"]}
        assert reasons == {
            31: "unmerged",
            32: "unpushed_commits",
            33: "dirty",
            34: "untracked_files",
            35: "unsynced_outbox",
            36: "conductor_lock_active",
        }
        for wt, num in ((wt31, 31), (wt32, 32), (wt33, 33), (wt34, 34), (wt35, 35), (wt36, 36)):
            assert wt.is_dir()
            assert f"jflow/{num}" in _branches(demo)
    finally:
        os.close(lock_fd)


def test_prune_t3_protection_unreachable_skip_t3_and_unconfigured(factory):
    """Proof row 5: unsettled T3 thread protects worktree, settled allows prune, unreachable fails closed unless --skip-t3,
    and unconfigured T3 prunes normally with no warning."""
    inst, demo, state_home = factory["inst"], factory["demo"], factory["state_home"]

    wt20, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 20, commit_file="f20.txt", merge_to_origin=True)
    wt21, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 21, commit_file="f21.txt", merge_to_origin=True)

    token = "t3tok-prune-test"
    stub = Stub(token)
    try:
        pid = stub.seed_project(str(demo.resolve()), "demo")
        stub.seed_thread(pid, "t-open-20", title="Work on #20", settled=False, worktree_path=str(wt20))
        stub.seed_thread(pid, "t-done-21", title="Work on #21", settled=True, worktree_path=str(wt21))

        # 1. Reachable T3: skips #20, prunes #21.
        res = _run_hq(inst, "worktrees", "prune", "--json", extra_env={"HQ_T3_URL": stub.url, "HQ_T3_TOKEN": token})
        assert res.returncode == 0, res.stderr
        data = json.loads(res.stdout)
        assert data["t3_checked"] is True
        assert data["warnings"] == []
        assert [item["number"] for item in data["pruned"]] == [21]
        assert [(item["number"], item["reason"]) for item in data["skipped"]] == [(20, "open_t3_thread")]
        assert wt20.is_dir() and not wt21.exists()
    finally:
        stub.close()

    # 2. Configured T3 on unreachable port without --skip-t3: fails closed with warning, prunes 0.
    dead_url = f"http://127.0.0.1:{_unused_port()}/mcp"
    res = _run_hq(inst, "worktrees", "prune", "--json", extra_env={"HQ_T3_URL": dead_url, "HQ_T3_TOKEN": token})
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    assert data["pruned"] == []
    assert data["warnings"] and "warning:" in res.stderr.lower()
    assert [(item["number"], item["reason"]) for item in data["skipped"]] == [(20, "t3_unavailable")]
    assert wt20.is_dir()

    # 3. Same unreachable T3 with --skip-t3: prunes without calling T3 and with no warning.
    res = _run_hq(
        inst, "worktrees", "prune", "--skip-t3", "--json",
        extra_env={"HQ_T3_URL": dead_url, "HQ_T3_TOKEN": token},
    )
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    assert data["t3_checked"] is False
    assert data["warnings"] == []
    assert [item["number"] for item in data["pruned"]] == [20]
    assert not wt20.exists()

    # 4. No T3 configured: prunes normally with no warning.
    wt22, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 22, commit_file="f22.txt", merge_to_origin=True)
    res = _run_hq(inst, "worktrees", "prune", "--json")
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    assert data["t3_checked"] is False
    assert data["warnings"] == []
    assert [item["number"] for item in data["pruned"]] == [22]
    assert not wt22.exists()


def test_conduct_and_wake_auto_prune_best_effort(factory, monkeypatch):
    """Proof row 6: `hq conduct` and `hq wake` auto-prune merged worktrees and never fail on unreachable T3."""
    inst, demo, state_home = factory["inst"], factory["demo"], factory["state_home"]
    conductor = factory["tmp"] / "stub_conductor.py"
    conductor.write_text(STUB_CONDUCTOR, encoding="utf-8")

    # Install test_wake's gh stub so `hq wake` can update/create the heartbeat issue cleanly.
    wake_gh_dir = factory["tmp"] / "wake-gh-bin"
    wake_gh_dir.mkdir()
    wake_gh = wake_gh_dir / "gh"
    wake_gh.write_text(test_wake.STUB_GH, encoding="utf-8")
    wake_gh.chmod(0o755)
    wake_state = factory["tmp"] / "wake-gh-state.json"
    wake_state.write_text(
        json.dumps({"user": "wakebot", "repos": {"org/demo": {"issues": [], "pulls": [], "comments": [], "permissions": {}}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("STUB_GH_STATE", str(wake_state))
    monkeypatch.setenv("PATH", f"{wake_gh_dir}{os.pathsep}{os.environ['PATH']}")

    # 1. `hq conduct` prunes merged #10 while keeping target #12.
    wt10, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 10, commit_file="f10.txt", merge_to_origin=True)
    res = _run_hq(inst, "conduct", "demo#12", "--conductor", str(conductor))
    assert res.returncode == 0, res.stderr
    wt12 = state_home / "hq" / "worktrees" / "org" / "demo" / "12"
    assert not wt10.exists()
    assert "jflow/10" not in _branches(demo)
    assert wt12.is_dir() and "jflow/12" in _branches(demo)

    # 2. `hq wake` prunes merged #13 across connected repos while keeping in-progress #12.
    wt13, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 13, commit_file="f13.txt", merge_to_origin=True)
    res = _run_hq(inst, "wake", "--json")
    assert res.returncode == 0, res.stderr
    assert not wt13.exists()
    assert "jflow/13" not in _branches(demo)
    assert wt12.is_dir()

    # 3. `hq conduct` with unreachable T3 warns, keeps #14, and still returns conductor's exit code.
    wt14, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 14, commit_file="f14.txt", merge_to_origin=True)
    dead_url = f"http://127.0.0.1:{_unused_port()}/mcp"
    res = _run_hq(
        inst, "conduct", "demo#12", "--conductor", str(conductor),
        extra_env={"HQ_T3_URL": dead_url, "HQ_T3_TOKEN": "t3tok-dead", "STUB_EXIT": "2"},
    )
    assert res.returncode == 2, res.stderr
    assert "warning" in res.stderr.lower()
    assert wt14.is_dir() and "jflow/14" in _branches(demo)


def test_concurrent_conduct_protects_targets_and_prunes_merged_once(factory):
    """Defect check-1#1 regression: concurrent `hq conduct` runs must protect each target from the other's prune pass."""
    inst, demo, state_home = factory["inst"], factory["demo"], factory["state_home"]
    conductor = factory["tmp"] / "stub_conductor.py"
    conductor.write_text(STUB_CONDUCTOR, encoding="utf-8")

    # Seed clean merged #10 plus clean initial worktrees #12 and #13 at origin/main.
    wt10, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 10, commit_file="f10.txt", merge_to_origin=True)
    wt12, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 12)
    wt13, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 13)

    token = "t3tok-concurrent"
    stub = Stub(token)
    barrier = threading.Barrier(2)
    orig_list = stub.t3_thread_list

    def synced_list(args):
        barrier.wait(timeout=15)
        return orig_list(args)

    stub.t3_thread_list = synced_list
    stub.seed_project(str(demo.resolve()), "demo")
    try:
        env = {"HQ_T3_URL": stub.url, "HQ_T3_TOKEN": token}
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futs = [
                pool.submit(_run_hq, inst, "conduct", f"demo#{n}", "--conductor", str(conductor), extra_env=env)
                for n in (12, 13)
            ]
            results = [f.result(timeout=30) for f in futs]
        assert [r.returncode for r in results] == [0, 0], [r.stderr for r in results]
        assert wt12.is_dir() and (wt12 / "stub-work.txt").is_file()
        assert wt13.is_dir() and (wt13 / "stub-work.txt").is_file()
        assert not wt10.exists() and "jflow/10" not in _branches(demo)
    finally:
        stub.close()


def test_prune_revalidates_head_outbox_and_log_under_lock_after_t3(factory):
    """Defect check-2#1 regression: state written during T3 wait must be revalidated under the prune lock,
    and an unstarted branch with zero commits past base is never pruned as merged."""
    inst, demo, state_home = factory["inst"], factory["demo"], factory["state_home"]

    # #12 starts merged, then gets an unpushed commit during T3 wait -> must be skipped.
    # #13 starts merged with no conductor.jsonl, then gets a conductor.jsonl during T3 wait -> must be archived.
    # #15 is an unstarted branch created at origin/main with 0 commits -> must be skipped as unmerged.
    wt12, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 12, commit_file="f12.txt", merge_to_origin=True)
    wt13, jdir13, _ = _add_jflow_worktree(demo, state_home, "org/demo", 13, commit_file="f13.txt", merge_to_origin=True)
    wt15, _, _ = _add_jflow_worktree(demo, state_home, "org/demo", 15)
    new_log_line = _conductor_line("stop", "2026-12-08T20:30:00+00:00", exit=0, reason="late log")

    conductor = factory["tmp"] / "commit_conductor.py"
    conductor.write_text(
        "import subprocess, sys\n"
        "from pathlib import Path\n"
        "if '--help' in sys.argv:\n"
        "    print('usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]')\n"
        "    sys.exit(0)\n"
        "repo = Path(sys.argv[sys.argv.index('--repo') + 1])\n"
        "(repo / 'valuable.txt').write_text('finished work, not pushed\\n')\n"
        "subprocess.run(['git', '-C', str(repo), 'add', 'valuable.txt'], check=True)\n"
        "subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'Unpushed work'], check=True)\n",
        encoding="utf-8",
    )

    token = "t3tok-revalidate"
    stub = Stub(token)
    orig_list = stub.t3_thread_list

    def mutate_during_t3(args):
        with hq.worktrees.hold_conduct_lock(hq, "org/demo", 13):
            res = _run_hq(inst, "conduct", "demo#12", "--conductor", str(conductor))
            assert res.returncode == 0, res.stderr
            jdir13.mkdir(parents=True, exist_ok=True)
            (jdir13 / "conductor.jsonl").write_text(json.dumps(new_log_line) + "\n", encoding="utf-8")
        return orig_list(args)

    stub.t3_thread_list = mutate_during_t3
    stub.seed_project(str(demo.resolve()), "demo")
    try:
        res = _run_hq(
            inst, "worktrees", "prune", "--json",
            extra_env={"HQ_T3_URL": stub.url, "HQ_T3_TOKEN": token},
        )
        assert res.returncode == 0, res.stderr
        data = json.loads(res.stdout)
        assert [item["number"] for item in data["pruned"]] == [13]
        assert {(item["number"], item["reason"]) for item in data["skipped"]} == {(12, "unmerged"), (15, "unmerged")}
        assert wt12.is_dir() and (wt12 / "valuable.txt").is_file() and "jflow/12" in _branches(demo)
        assert wt15.is_dir() and "jflow/15" in _branches(demo)
        assert not wt13.exists() and "jflow/13" not in _branches(demo)
        archived13 = _common_dir(demo) / "jflow" / "13" / "conductor.jsonl"
        assert archived13.is_file()
        assert [json.loads(line) for line in archived13.read_text(encoding="utf-8").splitlines() if line.strip()] == [new_log_line]
    finally:
        stub.close()


def test_prune_skips_an_issue_that_runs_from_another_clone(factory):  # #386 row 2
    """The other clone's launch leaves nothing in this one but the host's lock, whatever letters it spells the repo in."""
    inst, demo = factory["inst"], factory["demo"]
    wt, _, _ = _add_jflow_worktree(demo, factory["state_home"], "org/demo", 41, commit_file="f41.txt", merge_to_origin=True)
    with hq.worktrees.hold_conduct_lock(hq, "Org/Demo", 41), hq.worktrees.hold_conduct_lock(hq, "org/side", 41):
        for dry_run in (True, False):
            res = hq.worktrees.prune_worktrees(hq, inst, ["org/demo"], skip_t3=True, dry_run=dry_run)
            assert [(s["number"], s["reason"]) for s in res["skipped"]] == [(41, "conductor_lock_active")] and wt.is_dir()
    res = hq.worktrees.prune_worktrees(hq, inst, ["org/demo"], skip_t3=True)
    assert [p["number"] for p in res["pruned"]] == [41] and not wt.exists()


def test_prune_removes_merged_worktree_with_symlinked_web_node_modules(factory):
    """Proof row 5 (#262): pruning a merged worktree with symlinked web/node_modules unlinks it cleanly."""
    inst, demo = factory["inst"], factory["demo"]
    (demo / "web").mkdir()
    (demo / "web" / ".gitignore").write_text("node_modules\n", encoding="utf-8")
    _git(demo, "add", "web/.gitignore")
    _git(demo, "commit", "-qm", "add web gitignore")
    _git(demo, "push", "-q", "origin", "main")

    sentinel = demo / "web" / "node_modules" / "sentinel.txt"
    sentinel.parent.mkdir()
    sentinel.write_text("keep-me\n", encoding="utf-8")

    wt31, created = hq.jflow_worktree(demo, "org/demo", 31)
    assert created is True
    nm = wt31 / "web" / "node_modules"
    assert nm.is_symlink() and nm.readlink() == demo / "web" / "node_modules"

    (wt31 / "work.txt").write_text("done\n", encoding="utf-8")
    _git(wt31, "add", "work.txt")
    _git(wt31, "commit", "-qm", "Work for #31")
    _git(demo, "merge", "--ff-only", "-q", "jflow/31")
    _git(demo, "push", "-q", "origin", "main")

    res = hq.worktrees.prune_worktrees(hq, inst, ["org/demo"], skip_t3=True)
    assert [item["number"] for item in res["pruned"]] == [31]
    assert res["skipped"] == []
    assert res["errors"] == []
    assert not wt31.exists()
    assert "jflow/31" not in _branches(demo)
    assert sentinel.read_text(encoding="utf-8") == "keep-me\n"
