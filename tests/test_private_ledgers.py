"""Private ledgers, fail-closed visibility/audience checks, owner-only storage, and checklists (#326)."""
from __future__ import annotations

import datetime as dt
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml
from conftest import copy_roster

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cli"))
from hq_web import views

REPO = Path(__file__).resolve().parent.parent
NOW = dt.datetime(2026, 12, 19, 12, 0, 0, tzinfo=dt.timezone.utc)
TOKEN = "ghp_" + "Z9" * 18
PRIVATE_REPO = "example-org/private-app"
PUBLIC_REPO = "example-org/public-app"
FACTORY_REPO = "example-org/public-factory"
UNKNOWN_REPO = "example-org/unknown-app"
PEER_PRIVATE = "example-org/private-peer"
PRIVATE_TEXT = "RESTRICTED_MARKER_TEXT_42"
PRIVATE_URL = f"https://github.com/{PRIVATE_REPO}/issues/99#issuecomment-777"


def git(repo: Path, *args: str, at: str | None = None) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if at:
        env["GIT_AUTHOR_DATE"] = at
        env["GIT_COMMITTER_DATE"] = at
    out = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        check=True, capture_output=True, text=True, env=env,
    )
    return out.stdout.strip()


def commit_file(repo: Path, rel: str, content: str, msg: str, days_ago: float) -> str:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    at = (NOW - dt.timedelta(days=days_ago)).isoformat()
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", msg, at=at)
    return git(repo, "rev-parse", "HEAD")


def make_repo(path: Path, nwo: str) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "remote", "add", "origin", f"git@github.com:{nwo}.git")
    return path


def make_factory(tmp_path: Path, nwo: str, repos: list[str], *, owners: list[str] | None = None,
                 with_roster: bool = False) -> Path:
    root = make_repo(tmp_path / "work" / nwo.split("/")[1], nwo)
    cfg = {
        "schema_version": 1,
        "name": nwo.split("/")[1],
        "gate_label": "needs-human",
        "gate_column": "Escalated",
        "jev": True,
        "hosted_agents": True,
        "repos": repos,
        "default_lane": "jflow",
        "lanes": {"jflow": {"description": "code", "steps": ["spec", "build", "check", "done"], "effort": "medium"}},
    }
    if owners is not None:
        cfg["owners"] = owners
    (root / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    if with_roster:
        for name in ("agents", "harnesses", "prices.yml"):
            src = REPO / name
            if src.is_dir():
                import shutil
                shutil.copytree(src, root / name)
            else:
                (root / name).write_bytes(src.read_bytes())
        copy_roster(REPO / "roster.yml", root / "roster.yml")
    return root


def seed_file_run(repo: Path, slug: str, fix_msg: str, note_reason: str, *, days_done: float = 10) -> dict:
    base = commit_file(repo, "src/app.py", "v0\n", "init app", days_done + 5)
    done = commit_file(repo, "src/app.py", "v1\n", f"build {slug}", days_done + 0.5)
    run = repo / ".jflow" / slug
    run.mkdir(parents=True, exist_ok=True)
    done_at = (NOW - dt.timedelta(days=days_done)).isoformat()
    (run / "spec.md").write_text(f"# {slug}\nBase: {base}\n", encoding="utf-8")
    (run / "notes.md").write_text(f'Yes: gate · "{note_reason}" · 2026-12-10\n', encoding="utf-8")
    (run / "run.jsonl").write_text(
        json.dumps({"v": 1, "step": "spec", "at": done_at, "model": "gemini-4-neon", "effort": "high"}) + "\n"
        + json.dumps({"v": 1, "step": "build", "at": done_at, "model": "claude-opus-5-5", "effort": "high",
                      "lane": "jflow"}) + "\n"
        + json.dumps({"v": 1, "step": "check", "at": done_at, "model": "gpt-6.1-sol", "effort": "high"}) + "\n"
        + json.dumps({"v": 1, "step": "done", "at": done_at, "sha": done, "model": "claude-opus-5-5",
                      "effort": "high", "summary": {"sessions": 2, "checks": 1, "fix_rounds": 0, "defects": 0,
                                                    "first_check_clean": True, "hours_spec_to_end": 1.0,
                                                    "net_code": 10, "tests": 2, "docs": 0, "rows": 2}}) + "\n",
        encoding="utf-8",
    )
    fix_sha = commit_file(repo, "src/app.py", "v2\n", fix_msg, days_done - 3)
    return {"base": base, "done": done, "fix_sha": fix_sha}


def make_gh_stub(monkeypatch, *, visibility: dict[str, str], comments: dict[str, list] | None = None,
                 collaborators: dict[str, list[str] | Exception] | None = None,
                 user_login: str | None = "owner", access: dict[tuple[str, str], str] | None = None,
                 fail_comments: set[str] | None = None):
    comments = comments or {}
    collaborators = collaborators or {}
    access = access or {}
    fail_comments = fail_comments or set()

    def fake_gh(*args, parse_json=False):
        if args[:2] == ("api", "user"):
            if not user_login:
                raise hq.HqError("gh: not logged in")
            return {"login": user_login}
        if args[:1] == ("api",) and len(args) >= 2:
            path = args[1]
            if path.startswith("repos/") and path.count("/") == 2:
                nwo = path[len("repos/"):]
                vis = visibility.get(nwo)
                if vis is None or vis == "error":
                    raise hq.HqError("gh: Not Found (HTTP 404)")
                if vis == "missing":
                    return {"default_branch": "main"}
                if vis == "unknown_audience":
                    return {"visibility": "private", "private": True, "audience": "unknown", "default_branch": "main"}
                return {"visibility": vis, "private": vis != "public", "default_branch": "main"}
            if "/collaborators/" in path and path.endswith("/permission"):
                parts = path.split("/")
                nwo, login = f"{parts[1]}/{parts[2]}", parts[4]
                perm = access.get((nwo, login))
                if perm is None:
                    raise hq.HqError("gh: Not Found (HTTP 404)")
                return {"permission": perm}
        raise hq.HqError(f"unexpected gh call: {args}")

    def fake_gh_paged(path, *fields):
        parts = path.split("/")
        nwo = f"{parts[1]}/{parts[2]}"
        if path.endswith("/collaborators"):
            entry = collaborators.get(nwo)
            if isinstance(entry, Exception):
                raise entry
            if entry is None:
                raise hq.HqError("gh: Forbidden (HTTP 403)")
            return [{"login": u} for u in entry]
        if path.endswith("/issues/comments"):
            if nwo in fail_comments:
                raise hq.HqError(f"gh api failed for {nwo} ({PRIVATE_URL})")
            return list(comments.get(nwo, []))
        if path.endswith("/pulls"):
            return []
        return []

    monkeypatch.setattr(hq, "gh", fake_gh)
    monkeypatch.setattr(hq, "gh_paged", fake_gh_paged)


def assert_zero_markers(text: str, markers: list[str]):
    for m in markers:
        assert m not in text, f"leaked marker {m!r} in output:\n{text}"


def test_row1_restricted_and_unknown_visibility_in_decisions_and_sweep(tmp_path, monkeypatch, capsys):
    """Row 1: restricted source leaks zero markers to wider logs or scores/; unknown visibility fails closed first."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    factory = make_factory(tmp_path, FACTORY_REPO, [PUBLIC_REPO, PRIVATE_REPO], owners=["owner"])
    pub = make_repo(tmp_path / "work" / "public-app", PUBLIC_REPO)
    priv = make_repo(tmp_path / "work" / "private-app", PRIVATE_REPO)
    seed_file_run(pub, "pub-run", "Fix public crash", "ship public")
    priv_shas = seed_file_run(priv, "priv-run", f"Fix {PRIVATE_TEXT} crash", f"approve {PRIVATE_TEXT}")

    gh_comments = {
        PUBLIC_REPO: [{"id": 1, "issue_url": f"https://api.github.com/repos/{PUBLIC_REPO}/issues/5",
                       "user": {"login": "owner"}, "body": "/approve public ok", "created_at": "2026-12-10T00:00:00Z",
                       "html_url": f"https://github.com/{PUBLIC_REPO}/issues/5#issuecomment-1"}],
        PRIVATE_REPO: [{"id": 2, "issue_url": f"https://api.github.com/repos/{PRIVATE_REPO}/issues/99",
                        "user": {"login": "owner"}, "body": f"/approve {PRIVATE_TEXT}", "created_at": "2026-12-10T00:00:00Z",
                        "html_url": PRIVATE_URL}],
    }
    vis = {FACTORY_REPO: "public", PUBLIC_REPO: "public", PRIVATE_REPO: "private", UNKNOWN_REPO: "error"}
    make_gh_stub(monkeypatch, visibility=vis, comments=gh_comments,
                 collaborators={PRIVATE_REPO: ["owner"]}, access={(PRIVATE_REPO, "owner"): "admin"})

    markers = [PRIVATE_REPO, "private-app", str(priv), PRIVATE_TEXT, priv_shas["fix_sha"], priv_shas["fix_sha"][:7],
               PRIVATE_URL, "priv-run"]

    assert hq.main(["--root", str(factory), "decisions", "sync"]) == 0
    out_dec = capsys.readouterr()
    assert hq.main(["--root", str(factory), "sweep", "--now", NOW.isoformat()]) == 0
    out_swp = capsys.readouterr()

    wider_blob = "\n".join([
        out_dec.out, out_dec.err, out_swp.out, out_swp.err,
        (factory / "scores" / "decisions.jsonl").read_text(encoding="utf-8"),
        (factory / "scores" / "sweeps.jsonl").read_text(encoding="utf-8"),
    ])
    assert_zero_markers(wider_blob, markers)
    assert PUBLIC_REPO in (factory / "scores" / "decisions.jsonl").read_text(encoding="utf-8")
    # Private detail stayed in its own permitted scope: escaped defect written to private repo's own run.jsonl.
    priv_log = (priv / ".jflow" / "priv-run" / "run.jsonl").read_text(encoding="utf-8")
    assert priv_shas["fix_sha"] in priv_log
    # Local private ledger outside git holds private decisions & sweep state.
    priv_dec_path = hq.privacy.private_decisions_path(hq, factory, create=False)
    assert priv_dec_path.is_file() and PRIVATE_TEXT in priv_dec_path.read_text(encoding="utf-8")

    # Unknown source visibility fails closed BEFORE logging, staging, or writing anything.
    factory2 = make_factory(tmp_path / "u", FACTORY_REPO, [PUBLIC_REPO, UNKNOWN_REPO], owners=["owner"])
    for cmd in (["decisions", "sync"], ["sweep", "--now", NOW.isoformat()]):
        assert hq.main(["--root", str(factory2), *cmd]) == 1
        cap = capsys.readouterr()
        assert_zero_markers(cap.out + cap.err, [UNKNOWN_REPO, "unknown-app", PUBLIC_REPO])
        assert not (factory2 / "scores").exists()


def test_row2_normal_dry_run_error_retry_and_workflow_harness(tmp_path, monkeypatch, capsys):
    """Row 2: normal, dry-run, error, retry across CLI, scorecard, and defect-sweep.yml with GITHUB_STEP_SUMMARY."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    factory = make_factory(tmp_path, FACTORY_REPO, [FACTORY_REPO, PUBLIC_REPO, PRIVATE_REPO], owners=["owner"])
    pub = make_repo(tmp_path / "work" / "public-app", PUBLIC_REPO)
    priv = make_repo(tmp_path / "work" / "private-app", PRIVATE_REPO)
    seed_file_run(pub, "pub-run", "Fix public bug", "public ok")
    priv_shas = seed_file_run(priv, "priv-run", f"Fix {PRIVATE_TEXT} bug", f"private {PRIVATE_TEXT}")

    markers = [PRIVATE_REPO, "private-app", str(priv), PRIVATE_TEXT, priv_shas["fix_sha"], priv_shas["fix_sha"][:7],
               PRIVATE_URL, "priv-run"]
    vis = {FACTORY_REPO: "public", PUBLIC_REPO: "public", PRIVATE_REPO: "private"}

    # 1. Dry-run + Normal + Retry across decisions, sweep, scores index, scorecard.
    make_gh_stub(monkeypatch, visibility=vis, collaborators={PRIVATE_REPO: ["owner"]},
                 access={(PRIVATE_REPO, "owner"): "admin"})
    for argv in (
        ["decisions", "sync", "--dry-run"],
        ["sweep", "--dry-run", "--now", NOW.isoformat()],
        ["decisions", "sync"],
        ["decisions", "sync"],  # retry
        ["sweep", "--now", NOW.isoformat()],
        ["sweep", "--now", NOW.isoformat()],  # retry
        ["scores", "index"],
        ["scores", "scorecard"],
    ):
        assert hq.main(["--root", str(factory), *argv]) == 0
        cap = capsys.readouterr()
        assert_zero_markers(cap.out + cap.err, markers)
    assert_zero_markers((factory / "docs" / "scorecard.md").read_text(encoding="utf-8"), markers)

    # 2. Error path on private source leaks zero markers.
    make_gh_stub(monkeypatch, visibility=vis, collaborators={PRIVATE_REPO: ["owner"]}, fail_comments={PRIVATE_REPO})
    assert hq.main(["--root", str(factory), "decisions", "sync"]) == 1
    cap = capsys.readouterr()
    assert_zero_markers(cap.out + cap.err, markers)

    # 3. Workflow harness: verify defect-sweep.yml permissions and execute its steps with GITHUB_STEP_SUMMARY.
    wf = yaml.safe_load((REPO / ".github" / "workflows" / "defect-sweep.yml").read_text(encoding="utf-8"))
    assert wf["permissions"] == {"contents": "write"}
    steps = wf["jobs"]["sweep"]["steps"]
    commit_run = steps[-1]["run"]
    assert "GITHUB_STEP_SUMMARY" in commit_run

    # Run the workflow commands in an isolated checkout pushed to a local bare remote.
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    wf_repo = make_factory(tmp_path / "wf", FACTORY_REPO, [PUBLIC_REPO, PRIVATE_REPO], owners=["owner"])
    git(wf_repo, "remote", "set-url", "--push", "origin", str(bare))
    git(wf_repo, "add", ".")
    git(wf_repo, "commit", "-qm", "init factory")
    base_sha = git(wf_repo, "rev-parse", "HEAD")
    git(wf_repo, "push", "-q", "origin", "main")
    # Put a stub gh on PATH serving public/private visibility + comments.
    bin_dir = tmp_path / "wf-bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "a = sys.argv[1:]\n"
        f"vis = {json.dumps(vis)}\n"
        "if a[:1] == ['api']:\n"
        "    path = next((x for x in a[1:] if x.startswith('repos/')), '')\n"
        "    if path.startswith('repos/') and path.count('/') == 2:\n"
        "        v = vis[path[6:]]\n"
        "        print(json.dumps({'visibility': v, 'private': v != 'public', 'default_branch': 'main'}))\n"
        "        sys.exit(0)\n"
        "    if path.endswith('/collaborators'):\n"
        "        item = [{'login': 'owner'}]\n"
        "        print(json.dumps([item] if '--slurp' in a else item))\n"
        "        sys.exit(0)\n"
        "    if path.endswith('/issues/comments'):\n"
        "        nwo = '/'.join(path.split('/')[1:3])\n"
        f"        item = [{{'id': 9, 'issue_url': f'https://api.github.com/repos/{{nwo}}/issues/1', 'user': {{'login': 'owner'}}, 'body': '/approve ' + ('{PRIVATE_TEXT}' if nwo == '{PRIVATE_REPO}' else 'ok'), 'created_at': '2026-12-10T00:00:00Z', 'html_url': '{PRIVATE_URL}' if nwo == '{PRIVATE_REPO}' else 'https://github.com/example-org/public-app/issues/1'}}]\n"
        "        print(json.dumps([item] if '--slurp' in a else item))\n"
        "        sys.exit(0)\n"
        "    print(json.dumps([[]] if '--slurp' in a else []))\n"
        "    sys.exit(0)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    (bin_dir / "gh").chmod(0o755)
    summary = tmp_path / "step-summary.md"
    wf_env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_REPOSITORY": FACTORY_REPO,
        "GITHUB_ACTIONS": "true",
        "GITHUB_STEP_SUMMARY": str(summary),
        "XDG_STATE_HOME": str(tmp_path / "wf-state"),
    }
    res_swp = subprocess.run([sys.executable, str(REPO / "cli" / "hq.py"), "sweep"], cwd=wf_repo, env=wf_env,
                             capture_output=True, text=True)
    res_dec = subprocess.run([sys.executable, str(REPO / "cli" / "hq.py"), "decisions", "sync"], cwd=wf_repo,
                             env=wf_env, capture_output=True, text=True)
    # Set upstream so `git pull --rebase` works against the local bare remote.
    git(wf_repo, "branch", "--set-upstream-to=origin/main", "main")
    git(wf_repo, "remote", "set-url", "origin", str(bare))
    res_com = subprocess.run(["bash", "-euo", "pipefail", "-c", commit_run], cwd=wf_repo, env=wf_env,
                             capture_output=True, text=True)
    assert res_swp.returncode == 0 and res_dec.returncode == 0 and res_com.returncode == 0, \
        res_swp.stderr + res_dec.stderr + res_com.stderr
    diff = git(wf_repo, "diff", f"{base_sha}..HEAD")
    wf_blob = "\n".join([
        res_swp.stdout, res_swp.stderr, res_dec.stdout, res_dec.stderr, res_com.stdout, res_com.stderr,
        summary.read_text(encoding="utf-8") if summary.exists() else "",
        diff,
    ])
    assert_zero_markers(wf_blob, markers)
    assert PUBLIC_REPO in diff and "committed verified public ledger updates" in summary.read_text(encoding="utf-8")


@pytest.mark.parametrize("case", ["unknown_vis_opt_in", "unknown_audience_opt_in", "distinct_private_opt_in",
                                  "subset_private_allowed"])
def test_row3_visibility_audience_and_opt_in_counts(tmp_path, monkeypatch, capsys, case):
    """Row 3a: unknown visibility/audience emits zero wider output or counts even with opt-in; verified opt-in emits counts only."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    dest_nwo = FACTORY_REPO if case == "unknown_vis_opt_in" else PEER_PRIVATE
    src_nwo = UNKNOWN_REPO if case == "unknown_vis_opt_in" else PRIVATE_REPO
    factory = make_factory(tmp_path, dest_nwo, [src_nwo], owners=["alice"])
    src = make_repo(tmp_path / "work" / src_nwo.split("/")[1], src_nwo)
    seed_file_run(src, "run-1", f"Fix {PRIVATE_TEXT}", f"reason {PRIVATE_TEXT}")

    vis = {FACTORY_REPO: "public", PEER_PRIVATE: "private", PRIVATE_REPO: "private", UNKNOWN_REPO: "missing"}
    collabs: dict = {}
    if case == "unknown_audience_opt_in":
        collabs = {PEER_PRIVATE: hq.HqError("HTTP 403"), PRIVATE_REPO: ["alice"]}
    elif case == "distinct_private_opt_in":
        collabs = {PEER_PRIVATE: ["alice", "bob"], PRIVATE_REPO: ["alice"]}
    elif case == "subset_private_allowed":
        collabs = {PEER_PRIVATE: ["alice"], PRIVATE_REPO: ["alice", "bob"]}

    make_gh_stub(monkeypatch, visibility=vis, collaborators=collabs)
    for argv in (["decisions", "sync", "--anonymous-counts"], ["sweep", "--now", NOW.isoformat(), "--anonymous-counts"],
                 ["scores", "--live", "--anonymous-counts"]):
        rc = hq.main(["--root", str(factory), *argv])
        cap = capsys.readouterr()
        if case in ("unknown_vis_opt_in", "unknown_audience_opt_in"):
            assert rc == 1
            assert_zero_markers(cap.out + cap.err, [src_nwo, PRIVATE_TEXT, "anonymous counts", "Anonymous counts"])
            assert not (factory / "scores").exists()
        elif case == "distinct_private_opt_in":
            assert rc == 0
            assert_zero_markers(cap.out + cap.err, [src_nwo, "private-app", PRIVATE_TEXT, "run-1"])
            assert "anonymous counts:" in cap.out.lower()
            assert not (factory / "scores" / "decisions.jsonl").exists()
        else:
            assert rc == 0
            assert "anonymous counts:" not in cap.out.lower()


def test_row3_flipped_removed_inherited_and_gate_conduct_trials(tmp_path, monkeypatch, capsys):
    """Row 3b: flipped/removed repos, inherited checkouts, gate, conduct, and trials fail closed or stay clean."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    factory = make_factory(tmp_path, FACTORY_REPO, [PUBLIC_REPO, PRIVATE_REPO], owners=["owner"], with_roster=True)
    pub = make_repo(tmp_path / "work" / "public-app", PUBLIC_REPO)
    priv = make_repo(tmp_path / "work" / "private-app", PRIVATE_REPO)
    seed_file_run(pub, "pub-run", "Fix public", "ok pub")
    seed_file_run(priv, "priv-run", f"Fix {PRIVATE_TEXT}", f"ok {PRIVATE_TEXT}")

    # 1. Start with both public, index them, then flip PRIVATE_REPO to private and remove PUBLIC_REPO from hq.yml.
    vis = {FACTORY_REPO: "public", PUBLIC_REPO: "public", PRIVATE_REPO: "public"}
    make_gh_stub(monkeypatch, visibility=vis, collaborators={PRIVATE_REPO: ["owner"]})
    assert hq.main(["--root", str(factory), "scores", "index"]) == 0
    capsys.readouterr()

    # Remove PUBLIC_REPO from hq.yml -> scores and scorecard drop it immediately even from scores.db.
    cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
    cfg["repos"] = [PRIVATE_REPO]
    (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    assert hq.main(["--root", str(factory), "scores"]) == 0
    assert "pub-run" not in capsys.readouterr().out

    # Flip PRIVATE_REPO to private -> cached scores.db AND scorecard re-verify and drop it immediately (defect 1).
    vis[PRIVATE_REPO] = "private"
    assert hq.main(["--root", str(factory), "scores"]) == 0
    assert_zero_markers(capsys.readouterr().out, [PRIVATE_REPO, "priv-run"])
    assert hq.main(["--root", str(factory), "scores", "scorecard"]) == 0
    assert_zero_markers((factory / "docs" / "scorecard.md").read_text(encoding="utf-8"), [PRIVATE_REPO, "priv-run"])
    assert hq.main(["--root", str(factory), "scores", "--live"]) == 0
    assert_zero_markers(capsys.readouterr().out, [PRIVATE_REPO, "priv-run"])
    assert hq.main(["--root", str(factory), "scores", "index"]) == 0
    assert hq.main(["--root", str(factory), "scores", "scorecard"]) == 0
    assert_zero_markers((factory / "docs" / "scorecard.md").read_text(encoding="utf-8"), [PRIVATE_REPO, "priv-run"])

    # Trials route fails closed on unknown visibility and suppresses restricted targets completely (defect 4).
    trial = {"v": 1, "trial_id": "t1", "started_at": "2026-12-01T00:00:00+00:00", "status": "active",
             "skill_hash": "h1", "incumbent": {"harness": "claude-code", "model": "claude-opus-5-5", "vendor": "anthropic",
                                               "effort": "high"},
             "challenger": {"harness": "antigravity", "model": "gemini-4-neon", "vendor": "google", "effort": "high"},
             "checker": {"harness": "codex", "model": "gpt-6.1-sol", "vendor": "openai", "effort": "high"},
             "horizon": {"challenger": 20, "incumbent": 40}}
    (factory / "scores").mkdir(exist_ok=True)
    (factory / "scores" / "trials.jsonl").write_text(json.dumps(trial) + "\n", encoding="utf-8")
    capsys.readouterr()
    assert hq.main(["--root", str(factory), "trials", "route", f"{PRIVATE_REPO}#5", "--json"]) == 0
    out_trials = capsys.readouterr().out
    assert json.loads(out_trials) == []
    assert_zero_markers(out_trials, [PRIVATE_REPO, "#5", "private-app"])
    vis[PRIVATE_REPO] = "error"
    assert hq.main(["--root", str(factory), "trials", "route", f"{PRIVATE_REPO}#5"]) == 1
    capsys.readouterr()

    # Gate fails closed on unknown visibility before writing.
    body = tmp_path / "gate-body.md"
    body.write_text(f"/approve {PRIVATE_TEXT}", encoding="utf-8")
    assert hq.main(["--root", str(factory), "gate", "--event", "comment", "--actor", "owner", "--owner", "owner",
                    "--labels", "needs-human", "--repo", PRIVATE_REPO, "--number", "7",
                    "--body-file", str(body), "--log", str(factory / "scores" / "decisions.jsonl")]) == 1
    assert not (factory / "scores" / "decisions.jsonl").exists()
    capsys.readouterr()

    # Conduct with --answer fails closed on unknown visibility before running conductor or writing.
    stub = tmp_path / "stub-conductor.py"
    stub.write_text("import sys; sys.exit(0)\n", encoding="utf-8")
    assert hq.main(["--root", str(factory), "conduct", f"{PRIVATE_REPO}#7", "--conductor", str(stub),
                    "--answer", "yes"]) == 1
    assert not (factory / "scores" / "decisions.jsonl").exists()
    capsys.readouterr()

    # Inherited / mismatched checkout in .hq/repos.yml fails closed!
    vis[PUBLIC_REPO] = "public"
    vis[PRIVATE_REPO] = "private"
    (factory / ".hq").mkdir(exist_ok=True)
    (factory / ".hq" / "repos.yml").write_text(f"{PUBLIC_REPO}: {priv}\n", encoding="utf-8")
    cfg["repos"] = [PUBLIC_REPO]
    (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    assert hq.main(["--root", str(factory), "conduct", f"{PUBLIC_REPO}#1", "--conductor", str(stub)]) == 1
    capsys.readouterr()
    # Subdirectory inside a git checkout (inheriting parent .git) fails closed!
    nested = priv / "sub"
    nested.mkdir()
    assert hq.main(["--root", str(factory), "decisions", "sync", str(nested)]) == 1
    assert_zero_markers(capsys.readouterr().err, [PRIVATE_REPO, str(priv)])


def test_row4_local_ledger_permissions_authorization_and_downstream_reports(tmp_path, monkeypatch, capsys):
    """Row 4: 0700/0600 local ledger, retried sync & direct writes, authorized once vs unauthorized fail-closed, dream & improve."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    factory = make_factory(tmp_path, FACTORY_REPO, [FACTORY_REPO, PUBLIC_REPO, PRIVATE_REPO],
                           owners=["alice"], with_roster=True)
    priv = make_repo(tmp_path / "work" / "private-app", PRIVATE_REPO)
    seed_file_run(priv, "priv-run", f"Fix {PRIVATE_TEXT}", f"sync {PRIVATE_TEXT}")
    vis = {FACTORY_REPO: "public", PUBLIC_REPO: "public", PRIVATE_REPO: "private", "example-org/j-skills": "public"}
    make_gh_stub(monkeypatch, visibility=vis, collaborators={PRIVATE_REPO: ["alice"]},
                 user_login="alice", access={(PRIVATE_REPO, "alice"): "write"})

    # 1. Retried sync + direct writes (log_answer and gate --log pointing at factory scores/decisions.jsonl).
    assert hq.main(["--root", str(factory), "decisions", "sync"]) == 0
    assert hq.main(["--root", str(factory), "decisions", "sync"]) == 0
    hq.log_answer(factory, PRIVATE_REPO, 42, "yes", f"answer {PRIVATE_TEXT}", [], 0, "hq conduct")
    body = tmp_path / "g.md"
    body.write_text(f"/approve gate {PRIVATE_TEXT}", encoding="utf-8")
    assert hq.main(["--root", str(factory), "gate", "--event", "comment", "--actor", "alice", "--owner", "alice",
                    "--labels", "needs-human", "--repo", PRIVATE_REPO, "--number", "43",
                    "--body-file", str(body), "--log", str(factory / "scores" / "decisions.jsonl")]) == 0
    capsys.readouterr()

    # Zero private entries in scores/decisions.jsonl!
    pub_dec = factory / "scores" / "decisions.jsonl"
    assert not pub_dec.exists() or PRIVATE_TEXT not in pub_dec.read_text(encoding="utf-8")

    # Local ledger sits outside git with 0700 dir and 0600 file permissions.
    p_dir = hq.privacy.private_ledger_dir(hq, factory, create=False)
    p_file = hq.privacy.private_decisions_path(hq, factory, create=False)
    assert not hq.privacy._is_inside_git(p_file)
    assert stat.S_IMODE(os.lstat(p_dir).st_mode) == 0o700
    assert stat.S_IMODE(os.lstat(p_file).st_mode) == 0o600

    # 2. Authorized local readers (CLI and hq web) get each private decision exactly once!
    assert hq.main(["--root", str(factory), "decisions", "read", "--include-private", "--json"]) == 0
    cli_recs = json.loads(capsys.readouterr().out)
    assert len(cli_recs) == 3 and len({r["id"] for r in cli_recs}) == 3
    web_auth = views.decisions(hq, factory, viewer="alice")
    assert len(web_auth["records"]) == 3 and "private_error" not in web_auth

    # 3. Unauthorized reader (non-owner / no repo access) fails closed on CLI and hq web!
    make_gh_stub(monkeypatch, visibility=vis, collaborators={PRIVATE_REPO: ["alice"]}, user_login="mallory", access={})
    assert hq.main(["--root", str(factory), "decisions", "read", "--include-private", "--json"]) == 1
    capsys.readouterr()
    web_unauth = views.decisions(hq, factory, viewer="mallory")
    assert web_unauth["records"] == [] and "private_error" in web_unauth

    # Tampered permissions (0644) fail closed even for authorized owner!
    make_gh_stub(monkeypatch, visibility=vis, collaborators={PRIVATE_REPO: ["alice"]},
                 user_login="alice", access={(PRIVATE_REPO, "alice"): "write"})
    os.chmod(p_file, 0o644)
    assert hq.main(["--root", str(factory), "decisions", "read", "--include-private"]) == 1
    assert views.decisions(hq, factory, viewer="alice")["records"] == []
    os.chmod(p_file, 0o600)
    capsys.readouterr()

    # 4. Downstream reports: improve_docs for public target gets zero private decisions; private target gets permitted only.
    pub_docs = hq.improve_docs(factory, {"category": "skill", "repo": "example-org/j-skills"}, None)
    assert_zero_markers(json.dumps(pub_docs), [PRIVATE_REPO, PRIVATE_TEXT])
    priv_docs = hq.improve_docs(factory, {"category": "brain", "repo": PRIVATE_REPO}, None)
    assert PRIVATE_TEXT in json.dumps(priv_docs)

    # 5. Downstream brain dream: public brain gets zero private decisions; private repo brain gets its own private decisions.
    pub_brain = make_repo(tmp_path / "work" / "public-brain", PUBLIC_REPO)
    assert hq._dream_private_decision_args(factory, pub_brain, []) == []
    assert hq._dream_private_decision_args(factory, priv, [], target_repo=PRIVATE_REPO) == ["--decisions", str(p_file)]


def test_row5_docs_checklists_and_synthetic_examples_only():
    """Row 5: docs cover safe pause, private review, and resumption checklists with synthetic examples only."""
    doc = (REPO / "docs" / "private-ledgers.md").read_text(encoding="utf-8")
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert "docs/private-ledgers.md" in readme
    for heading in ("## Safe pause checklist", "## Private review checklist", "## Safe resumption checklist"):
        assert heading in doc
    assert "example-org/public-factory" in doc and "example-org/private-app" in doc
    for forbidden in ("/home/", "ghp_", "github_pat_", "sk-ant-"):
        assert forbidden not in doc


def test_row6_public_sync_redaction_idempotency_and_hq_checks(tmp_path, monkeypatch, capsys):
    """Row 6: public sync writes once, redacts secrets, and hq check all & hq check web pass."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    factory = make_factory(tmp_path, FACTORY_REPO, [PUBLIC_REPO], owners=["owner"])
    pub = make_repo(tmp_path / "work" / "public-app", PUBLIC_REPO)
    seed_file_run(pub, "pub-run", "Fix public", f"ok token {TOKEN}")
    make_gh_stub(monkeypatch, visibility={FACTORY_REPO: "public", PUBLIC_REPO: "public"})

    assert hq.main(["--root", str(factory), "decisions", "sync"]) == 0
    first = (factory / "scores" / "decisions.jsonl").read_text(encoding="utf-8")
    assert TOKEN not in first and "[redacted]" in first
    capsys.readouterr()
    assert hq.main(["--root", str(factory), "decisions", "sync"]) == 0
    assert "added 0 decisions; 1 already logged" in capsys.readouterr().out
    assert (factory / "scores" / "decisions.jsonl").read_text(encoding="utf-8") == first

    assert hq.main(["--root", str(REPO), "check", "all"]) == 0
    assert hq.main(["--root", str(REPO), "check", "web"]) == 0


def test_check1_defects_cache_web_identity_output_and_audience(tmp_path, monkeypatch, capsys):
    """Regressions for check-1 defects 1-5: cached scores, web historical ledger, caller auth, gate/trials output, unknown audience."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    factory = make_factory(tmp_path, FACTORY_REPO, [PRIVATE_REPO], owners=["alice"])
    priv = make_repo(tmp_path / "work" / "private-app", PRIVATE_REPO)
    seed_file_run(priv, "cached-run", f"Fix {PRIVATE_TEXT}", f"reason {PRIVATE_TEXT}")
    (factory / "scores").mkdir(exist_ok=True)
    (factory / "scores" / "taste.jsonl").write_text(
        json.dumps({"repo": PRIVATE_REPO, "slug": "cached-run", "scorer": "taste", "scorer_version": "1",
                    "judge_model": "m", "score": 8.0, "at": "2026-12-10"}) + "\n",
        encoding="utf-8",
    )
    vis = {FACTORY_REPO: "public", PRIVATE_REPO: "public"}
    collabs: dict = {PRIVATE_REPO: ["alice"]}
    make_gh_stub(monkeypatch, visibility=vis, collaborators=collabs, user_login="alice",
                 access={(PRIVATE_REPO, "alice"): "read"})

    # Defect 1: index while public, then flip to private or unknown -> scores, scorecard, judge_table, views.scorecard re-verify.
    assert hq.main(["--root", str(factory), "scores", "index"]) == 0
    capsys.readouterr()
    vis[PRIVATE_REPO] = "private"
    assert hq.main(["--root", str(factory), "scores"]) == 0
    assert_zero_markers(capsys.readouterr().out, [PRIVATE_REPO, "cached-run"])
    assert hq.main(["--root", str(factory), "scores", "scorecard"]) == 0
    sc_text = (factory / "docs" / "scorecard.md").read_text(encoding="utf-8")
    assert_zero_markers(sc_text, [PRIVATE_REPO, "cached-run", "Judge scores"])
    assert views.scorecard(hq, factory)["runs"] == []
    vis[PRIVATE_REPO] = "error"
    assert hq.main(["--root", str(factory), "scores", "--anonymous-counts"]) == 1
    cap = capsys.readouterr()
    assert_zero_markers(cap.out + cap.err, [PRIVATE_REPO, "cached-run", "Anonymous counts"])
    assert "error" in views.scorecard(hq, factory)

    # Defect 2: historical decision in tracked scores/decisions.jsonl filtered by current scope in views.decisions.
    rec = hq.decision_record(PRIVATE_REPO, "#42", "gate", "approve", PRIVATE_TEXT, "alice",
                             {"line": f"/approve {PRIVATE_TEXT}"}, "synthetic")
    hq.log_decisions(factory / hq.DECISIONS_LOG, [rec])
    vis[PRIVATE_REPO] = "private"
    res_priv = views.decisions(hq, factory, viewer="mallory")
    assert_zero_markers(json.dumps(res_priv), [PRIVATE_REPO, PRIVATE_TEXT])
    vis[PRIVATE_REPO] = "error"
    res_unk = views.decisions(hq, factory, viewer="mallory")
    assert_zero_markers(json.dumps(res_unk), [PRIVATE_REPO, PRIVATE_TEXT])
    assert "private_error" in res_unk
    (factory / hq.DECISIONS_LOG).unlink()

    # Defect 3: denied local reader cannot spoof --actor or bypass via --include-private --audience.
    vis[PRIVATE_REPO] = "private"
    hq.record_decisions(factory, [rec])
    make_gh_stub(monkeypatch, visibility=vis, collaborators=collabs, user_login="mallory",
                 access={(PRIVATE_REPO, "alice"): "read"})
    for argv in (
        ["decisions", "read", "--include-private", "--json"],
        ["decisions", "read", "--include-private", "--actor", "alice", "--json"],
        ["decisions", "read", "--include-private", "--audience", PRIVATE_REPO, "--json"],
        ["decisions", "read", "--audience", PRIVATE_REPO, "--json"],
    ):
        assert hq.main(["--root", str(factory), *argv]) == 1
        assert_zero_markers(capsys.readouterr().out, [PRIVATE_TEXT, PRIVATE_REPO])

    # Defect 4: gate suppresses restricted reply on stdout; trials route suppresses restricted repo/issue completely.
    make_gh_stub(monkeypatch, visibility=vis, collaborators=collabs, user_login="alice",
                 access={(PRIVATE_REPO, "alice"): "read"})
    body = tmp_path / "gate.md"
    body.write_text(f"/approve {PRIVATE_TEXT}", encoding="utf-8")
    assert hq.main(["--root", str(factory), "gate", "--event", "comment", "--actor", "alice", "--owner", "alice",
                    "--labels", "needs-human", "--repo", PRIVATE_REPO, "--number", "42",
                    "--body-file", str(body), "--log", str(factory / hq.DECISIONS_LOG)]) == 0
    gate_out = capsys.readouterr().out
    assert_zero_markers(gate_out, [PRIVATE_TEXT, PRIVATE_REPO])
    assert json.loads(gate_out)["reply"] is None and not (factory / hq.DECISIONS_LOG).exists()

    monkeypatch.setattr(hq, "active_trial", lambda _: {"trial_id": "synthetic"})
    assert hq.main(["--root", str(factory), "trials", "route", f"{PRIVATE_REPO}#42", "--json"]) == 0
    trials_out = capsys.readouterr().out
    assert json.loads(trials_out) == [] and PRIVATE_REPO not in trials_out and "42" not in trials_out

    # Defect 5: private source + public destination + collaborator API unavailable fails closed even with --anonymous-counts.
    make_gh_stub(monkeypatch, visibility=vis, collaborators={}, user_login="alice",
                 access={(PRIVATE_REPO, "alice"): "read"})
    for argv in (
        ["decisions", "sync", "--anonymous-counts"],
        ["sweep", "--now", NOW.isoformat(), "--anonymous-counts"],
        ["scores", "--live", "--anonymous-counts"],
    ):
        assert hq.main(["--root", str(factory), *argv]) == 1
        cap = capsys.readouterr()
        assert_zero_markers(cap.out + cap.err, [PRIVATE_REPO, PRIVATE_TEXT, "cached-run", "anonymous counts", "Anonymous counts"])


def test_check2_empty_membership_and_unknown_ci_destination(tmp_path, monkeypatch, capsys):
    """Regressions for check-2 defects 1-2: empty hq.yml repos drops removed repos; mismatched CI destination fails closed."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    factory = make_factory(tmp_path, FACTORY_REPO, [PUBLIC_REPO], owners=["alice"])
    pub = make_repo(tmp_path / "work" / "public-app", PUBLIC_REPO)
    seed_file_run(pub, "pub-run", "Fix public", "ok pub")
    (factory / "scores").mkdir(exist_ok=True)
    (factory / "scores" / "taste.jsonl").write_text(
        json.dumps({"repo": PUBLIC_REPO, "slug": "pub-run", "scorer": "taste", "scorer_version": "1",
                    "judge_model": "m", "score": 8.0, "at": "2026-12-10"}) + "\n",
        encoding="utf-8",
    )
    vis = {FACTORY_REPO: "public", PUBLIC_REPO: "public"}
    make_gh_stub(monkeypatch, visibility=vis, user_login="alice")

    assert hq.main(["--root", str(factory), "scores", "index"]) == 0
    rec = hq.decision_record(PUBLIC_REPO, "#42", "gate", "approve", PRIVATE_TEXT, "alice",
                             {"line": f"/approve {PRIVATE_TEXT}"}, "synthetic")
    hq.log_decisions(factory / hq.DECISIONS_LOG, [rec])
    capsys.readouterr()

    # Check-2 defect 2: mismatched GITHUB_REPOSITORY in CI yields unknown destination and fails closed.
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_REPOSITORY", "example-org/other-factory")
    assert hq.main(["--root", str(factory), "decisions", "read", "--json"]) == 1
    assert_zero_markers(capsys.readouterr().out, [PUBLIC_REPO, PRIVATE_TEXT])
    assert hq.main(["--root", str(factory), "scores"]) == 1
    assert_zero_markers(capsys.readouterr().out, [PUBLIC_REPO, "pub-run"])
    web_ci = views.decisions(hq, factory, viewer="alice")
    assert web_ci["records"] == [] and "private_error" in web_ci
    monkeypatch.delenv("GITHUB_REPOSITORY")
    # Remote-less local scores targets still fail closed under explicit GITHUB_ACTIONS=true.
    local_only = tmp_path / "local-only"
    local_only.mkdir()
    git(local_only, "init", "-q", "-b", "main")
    seed_file_run(local_only, "local-run", "Local fix", "ok local")
    assert hq.main(["scores", str(local_only)]) == 1
    assert_zero_markers(capsys.readouterr().out, ["local-run"])
    monkeypatch.delenv("GITHUB_ACTIONS")

    # Check-2 defect 1: removing the last connected repo (repos: []) drops it from scores, judges, decisions, and web views.
    cfg = yaml.safe_load((factory / "hq.yml").read_text(encoding="utf-8"))
    cfg["repos"] = []
    (factory / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    assert hq.main(["--root", str(factory), "scores"]) == 0
    assert_zero_markers(capsys.readouterr().out, [PUBLIC_REPO, "pub-run"])
    assert hq.main(["--root", str(factory), "scores", "scorecard"]) == 0
    capsys.readouterr()
    assert_zero_markers((factory / "docs" / "scorecard.md").read_text(encoding="utf-8"), [PUBLIC_REPO, "pub-run", "Judge scores"])
    assert hq.main(["--root", str(factory), "decisions", "read", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert views.decisions(hq, factory, viewer="alice")["records"] == []
    assert views.scorecard(hq, factory)["runs"] == []
