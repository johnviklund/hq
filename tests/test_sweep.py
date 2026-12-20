import datetime as dt
import json
import os
import sqlite3
import subprocess
from pathlib import Path

import hq
import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
NOW = hq.utc_now().replace(microsecond=0)
TOKEN = "ghp_" + "A1" * 18


def ago(days):
    return (NOW - dt.timedelta(days=days)).isoformat()


def git(repo, *args, at=None):
    env = dict(os.environ, **({"GIT_AUTHOR_DATE": at, "GIT_COMMITTER_DATE": at} if at else {}))
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


def commit(repo, message, days, *paths):
    for path in paths:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        with (repo / path).open("a") as f:
            f.write(message + "\n")
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message, at=ago(days))
    return git(repo, "rev-parse", "HEAD")


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture
def project(tmp_path):
    """An instance that is also a checkout: alpha (done 10 days ago; a revert, a slug reference and a fix
    merged in from an older branch reach its file in the window, while another run's jflow fix is skipped),
    clean (done 10 days ago; a fix touches only a file whose name shares its words) and fresh (done 3 days
    ago)."""
    repo = tmp_path / "project"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "hq.yml").write_text("schema_version: 1\nname: t\ngate_label: g\ngate_column: c\nrepos: []\n")
    commit(repo, "start", 20, "src/app.py", "src/other.py", "src/clean file.py", "src/fresh.py")
    shas = {}
    for slug, days, path in (("alpha", 10, "src/app.py"), ("clean", 10, "src/clean file.py"), ("fresh", 3, "src/fresh.py")):
        base = git(repo, "rev-parse", "HEAD")
        done = commit(repo, f"build {slug}", days + 0.5, path)
        run = repo / ".jflow" / slug
        run.mkdir(parents=True)
        (run / "spec.md").write_text(f"# {slug}\nBase: {base}\n")
        (run / "run.jsonl").write_text(json.dumps(dict(v=1, step="done", at=ago(days), sha=done, model="m",
                                                       effort="high", summary={})) + "\n")
        commit(repo, f"jflow done {slug}", days - 0.1, f".jflow/{slug}/notes.md")
    shas["check"] = commit(repo, "Fix check-1 defects in app", 9, "src/app.py")
    shas["unrelated"] = commit(repo, "Fix the other module", 9, "src/other.py")
    shas["plain"] = commit(repo, "Tidy app", 8.5, "src/app.py")
    shas["spaced"] = commit(repo, "Fix the clean other module", 8.5, "src/clean other.py")
    shas["revert"] = commit(repo, "Revert the cache tweak in app", 8, "src/app.py")
    shas["beta"] = commit(repo, "jflow fix beta", 7, "src/app.py")
    shas["beta_build"] = commit(repo, "jflow build beta: docs, -I import fix", 6.5, "src/app.py")
    shas["slug"] = commit(repo, f"Tidy app for alpha, token {TOKEN}", 6, "src/app.py")
    main = git(repo, "branch", "--show-current")
    git(repo, "checkout", "-qb", "hotfix")
    shas["merged"] = commit(repo, "Fix an app crash", 12, "src/app.py")  # written before done, merged after
    git(repo, "checkout", "-q", main)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "merge", "-q", "--no-ff", "-m", "Merge hotfix", "hotfix",
        at=ago(5))
    shas["late"] = commit(repo, "Fix app after the window", 2, "src/app.py")
    return repo, shas


def sweep(repo, *args):
    return hq.main(["--root", str(repo), "sweep", "--now", NOW.isoformat(), *args, str(repo)])


@pytest.mark.parametrize("manual", [False, True])
def test_sweep_logs_in_window_fixes_on_the_runs_files_once(project, capsys, manual):
    repo, shas = project
    log, state = repo / ".jflow" / "alpha" / "run.jsonl", repo / "scores" / "sweeps.jsonl"
    if manual:  # jflow.py escaped, run by hand at the revert
        with log.open("a") as f:
            f.write(json.dumps(dict(v=1, step="escaped", at=ago(1), sha=shas["revert"], text="by hand")) + "\n")
    before = lines(log)
    assert sweep(repo) == 0
    out = capsys.readouterr()
    escaped = lines(log)[len(before):]
    found = [shas[k] for k in ("merged", "slug", "revert")]
    assert [r["sha"] for r in escaped] == found[:-1] if manual else found
    assert all(set(r) == {"v", "step", "at", "sha", "text", "ref"} and r["step"] == "escaped" for r in escaped)
    assert {(e["slug"], tuple(e["escaped"])) for e in lines(state)} == {
        ("alpha", tuple(found)), ("clean", ())}
    assert lines(repo / ".jflow" / "clean" / "run.jsonl")[1:] == []
    assert "swept 2 runs" in out.out and "1 still inside 7 days" in out.out
    for text in (log.read_text(), state.read_text(), out.out, out.err):
        assert TOKEN not in text
    assert "[redacted]" in log.read_text()

    snapshot = (log.read_text(), state.read_text())
    assert sweep(repo) == 0
    assert (log.read_text(), state.read_text()) == snapshot
    assert "swept 0 runs and logged 0 escaped defects; 1 still inside 7 days of done, 2 already swept" in \
        capsys.readouterr().out


def test_sweep_dry_run_writes_nothing(project, capsys):
    repo, _ = project
    before = git(repo, "status", "--porcelain")
    assert sweep(repo, "--dry-run") == 0
    assert "would log hq sweep: Revert the cache tweak in app" in capsys.readouterr().out
    assert git(repo, "status", "--porcelain") == before and not (repo / "scores").exists()


@pytest.fixture
def github(tmp_path, monkeypatch):
    """owner/r: #10 (pull request 20, merged as m1) and #11 (no pull request) changed a.py, #12 changed z.py; all
    done 10 days ago. A fix to a.py naming pull request 20 landed 5 days ago, merge m2 brought in an older one,
    and merge m3, a day ago and after the window, brought in one dated inside it."""
    root = tmp_path / "inst"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "remote", "add", "origin", "git@github.com:owner/inst.git")
    (root / "hq.yml").write_text("schema_version: 1\nname: t\ngate_label: g\ngate_column: c\nrepos: [owner/r]\n")
    comments = []
    for issue, target in ((10, 20), (11, 11), (12, 12)):
        done = json.dumps(dict(v=1, step="done", at=ago(10), sha=f"d{issue}", model="m", effort="high"))
        comments += [(issue, f"<!-- jflow:spec v1 sha=x -->\n# s\nBase: b{issue}\n"),
                     (target, f"<!-- jflow:record v1 sha=x -->\n```json\n{done}\n```")]
    posts = []
    late = {"sha": "late", "parents": [{"sha": "m1"}],
            "commit": {"message": "Fix a.py late", "committer": {"date": ago(5)}}}

    def gh_paged(path, *fields):
        if path.endswith("/pulls"):
            return [{"number": 20, "state": "closed", "head": {"ref": "jflow/10"}, "merge_commit_sha": "m1"}]
        if path.endswith("/issues/comments"):
            return [dict(id=i, created_at=f"t{i:03}", body=body, user={"login": "me"},
                         issue_url=f"https://api.github.com/repos/owner/r/issues/{n}")
                    for i, (n, body) in enumerate(comments)]
        assert path == "repos/owner/r/commits" and "sha=m3" in fields
        return [commit("m3", "Merge branch late", 1, parents=["m2", "late"]), late,
                commit("m2", "Merge branch edge", 4, parents=["f1", "old"]),
                commit("f1", "Fix regression introduced in #20", 5, parents=["m1"]),
                commit("m1", "Merge pull request #20 (fix)", 9, parents=["p1", "c10"])]

    def commit(sha, message, days, parents=("p",)):
        return {"sha": sha, "parents": [{"sha": p} for p in parents],
                "commit": {"message": message, "committer": {"date": ago(days)}}}

    def gh(*args, parse_json=False):
        path = args[1]
        if path.endswith("/comments"):
            body = args[3].removeprefix("body=")
            posts.append((int(path.split("/")[-2]), body))
            comments.append((int(path.split("/")[-2]), body))
            return ""
        if path.endswith("/permission"):
            return {"permission": "write"}
        if path == "repos/owner/r":
            return {"default_branch": "main", "visibility": "public", "private": False}
        if path == "repos/owner/inst":
            return {"default_branch": "main", "visibility": "public", "private": False}
        if path == "repos/owner/r/branches/main":
            return {"commit": {"sha": "m3", "commit": {"committer": {"date": ago(1)}}}}
        if path.endswith("...m1"):
            return {"commits": [commit("c10", "Build the run", 11)]}
        if path.endswith("...m2"):
            return {"commits": [commit("old", "Fix an a.py edge", 12)]}
        if path.endswith("...m3"):
            return {"commits": [late]}
        if "/compare/" in path:
            issue = path.split("/compare/b")[1].split("...")[0]
            return {"files": [{"filename": "z.py" if issue == "12" else "a.py"}], "commits": [{"sha": f"c{issue}"}]}
        assert path in ("repos/owner/r/commits/f1", "repos/owner/r/commits/old")
        return {"files": [{"filename": "a.py"}]}

    monkeypatch.setattr(hq, "gh_paged", gh_paged)
    monkeypatch.setattr(hq, "gh", gh)
    return root, posts


def test_sweep_github_runs_post_on_the_pull_request_or_issue(github, capsys):
    root, posts = github
    state = root / "scores" / "sweeps.jsonl"
    assert hq.main(["--root", str(root), "sweep", "--dry-run"]) == 0
    assert posts == [] and not state.exists()
    out = capsys.readouterr().out
    assert out.count("would log hq sweep: Fix regression introduced in #20 (f1)") == 2
    assert out.count("would log hq sweep: Fix an a.py edge (old)") == 2
    assert "Fix a.py late" not in out  # dated inside the window, merged after it
    for _ in range(2):
        assert hq.main(["--root", str(root), "sweep"]) == 0
    assert [n for n, _ in posts] == [20, 20, 11, 11]
    for (_, body), sha in zip(posts, ["old", "f1"] * 2):
        assert body.startswith(f"<!-- jflow:record v1 sha={sha} -->\n```json\n")
        record = json.loads(body.split("```json\n")[1].split("\n```")[0])
        assert (record["step"], record["sha"], record["ref"]) == ("escaped", sha,
                                                                  f"https://github.com/owner/r/commit/{sha}")
    assert [(e["repo"], e["slug"], e["escaped"]) for e in lines(state)] == [
        ("owner/r", "#10", ["old", "f1"]), ("owner/r", "#11", ["old", "f1"]), ("owner/r", "#12", [])]


def one_run_github(tmp_path, monkeypatch, head, head_days, listed, files):
    """owner/r with #100, done 10 days ago, which changed docs/scorecard.md and cli/hq.py. `listed` is what the
    commits call returns as (sha, message, days); `files` maps a sha to the files it touched."""
    root = tmp_path / "inst"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "remote", "add", "origin", "git@github.com:owner/inst.git")
    (root / "hq.yml").write_text("schema_version: 1\nname: t\ngate_label: g\ngate_column: c\nrepos: [owner/r]\n")
    done = json.dumps(dict(v=1, step="done", at=ago(10), sha="d100", model="m", effort="high"))
    comments = [(100, "<!-- jflow:spec v1 sha=x -->\n# s\nBase: b100\n"),
                (100, f"<!-- jflow:record v1 sha=x -->\n```json\n{done}\n```")]
    calls, posts = [], []

    def gh_paged(path, *fields):
        if path.endswith("/pulls"):
            return []
        if path.endswith("/issues/comments"):
            return [dict(id=i, created_at=f"t{i:03}", body=body, user={"login": "me"},
                         issue_url=f"https://api.github.com/repos/owner/r/issues/{n}")
                    for i, (n, body) in enumerate(comments)]
        calls.append((path, fields))
        return [{"sha": sha, "parents": [{"sha": "p"}], "commit": {"message": m, "committer": {"date": ago(days)}}}
                for sha, m, days in listed]

    def gh(*args, parse_json=False):
        path = args[1]
        calls.append((path, ()))
        if path.endswith("/comments"):
            posts.append(args[3])
            return ""
        if path.endswith("/permission"):
            return {"permission": "write"}
        if path == "repos/owner/r":
            return {"default_branch": "main", "visibility": "public", "private": False}
        if path == "repos/owner/inst":
            return {"default_branch": "main", "visibility": "public", "private": False}
        if path == "repos/owner/r/branches/main":
            return {"commit": {"sha": head, "commit": {"committer": {"date": ago(head_days)}}}}
        if "/compare/" in path:
            return {"files": [{"filename": "docs/scorecard.md"}, {"filename": "cli/hq.py"}], "commits": []}
        return {"files": [{"filename": f} for f in files[path.rsplit("/", 1)[1]]]}

    monkeypatch.setattr(hq, "gh_paged", gh_paged)
    monkeypatch.setattr(hq, "gh", gh)
    return root, calls, posts


def test_sweep_github_reads_the_head_first_and_skips_refresh_commits(tmp_path, monkeypatch, capsys):
    listed = [("h", "Fix a crash in hq", 5), ("r", "Refresh scorecard and roadmap page after merging #100", 6)]
    root, calls, posts = one_run_github(tmp_path, monkeypatch, "h", 5, listed, {
        "h": ["cli/hq.py"], "r": ["docs/scorecard.md", "docs/roadmap.html"]})
    assert hq.main(["--root", str(root), "sweep"]) == 0
    paths = [p for p, _ in calls]
    assert paths.index("repos/owner/r/branches/main") < paths.index("repos/owner/r/commits")
    assert "sha=h" in dict(calls)["repos/owner/r/commits"]
    assert len(posts) == 1 and "sha=h " in posts[0] and "Refresh" not in capsys.readouterr().out
    assert [e["escaped"] for e in lines(root / "scores" / "sweeps.jsonl")] == [["h"]]


@pytest.mark.parametrize("head_days, listed, ok", [
    (2, [("old", "Fix a crash in hq", 5)], False),  # main moved: the head is in the window but not listed
    (12, [], True),  # a quiet repo whose head predates done
])
def test_sweep_github_leaves_a_run_unswept_when_the_head_is_missing(tmp_path, monkeypatch, capsys, head_days,
                                                                    listed, ok):
    root, _, posts = one_run_github(tmp_path, monkeypatch, "h_missing", head_days, listed, {"old": ["cli/hq.py"]})
    state = root / "scores" / "sweeps.jsonl"
    if ok:
        assert hq.main(["--root", str(root), "sweep"]) == 0
        assert capsys.readouterr().err == "" and [e["escaped"] for e in lines(state)] == [[]]
    else:
        assert hq.main(["--root", str(root), "sweep"]) != 0
        assert "owner/r#100" in (err := capsys.readouterr().err) and "not swept" in err
        assert not state.exists()
    assert posts == []


def test_sweep_skips_generated_pages_refreshes_and_retros(tmp_path, capsys):
    repo = tmp_path / "project"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "hq.yml").write_text("schema_version: 1\nname: t\ngate_label: g\ngate_column: c\nrepos: []\n")
    pages = ("docs/scorecard.md", "docs/overview.html", "docs/roadmap.html")
    commit(repo, "start", 20, *pages, "cli/hq.py", "AGENTS.md", "TODO.md")
    base = git(repo, "rev-parse", "HEAD")
    done = commit(repo, "build demo-run", 10.5, *pages, "cli/hq.py", "AGENTS.md", "TODO.md")
    (repo / ".jflow" / "demo-run").mkdir(parents=True)
    (repo / ".jflow" / "demo-run" / "spec.md").write_text(f"# demo-run\nBase: {base}\n")
    log = repo / ".jflow" / "demo-run" / "run.jsonl"
    log.write_text(json.dumps(dict(v=1, step="done", at=ago(10), sha=done, model="m", effort="high")) + "\n")
    for page in pages:
        commit(repo, f"Fix {page} for demo-run", 9, page)
    for subject, path in (("Refresh scorecard and roadmap page after merging demo-run", "AGENTS.md"),
                          ("Run hq sweep and refresh docs/scorecard.md after demo-run", "TODO.md"),
                          ("Rebuild overview page after demo-run", "AGENTS.md"),
                          ("retro demo-run: carve out conductor", "TODO.md")):
        commit(repo, subject, 8, path)
    fix = commit(repo, "Fix crash after merging demo-run", 7, "cli/hq.py")
    assert sweep(repo) == 0
    assert [r["sha"] for r in lines(log)[1:]] == [fix]
    assert capsys.readouterr().out.count("logged hq sweep:") == 1


def test_scores_show_escaped_and_sweep_status(project, capsys):
    repo, _ = project
    (repo / "scores").mkdir()
    (repo / "scores" / "judge.jsonl").write_text(json.dumps(dict(
        repo=repo.name, slug="alpha", scorer="s", scorer_version="1", judge_model="j", score=7, at="2026-11-27")) + "\n")
    assert sweep(repo) == 0
    capsys.readouterr()
    assert hq.main(["--root", str(repo), "scores", "index"]) == 0
    assert "1 judge scores" in capsys.readouterr().out
    con = sqlite3.connect(repo / ".hq" / "scores.db")
    assert sorted(con.execute("SELECT slug, escaped, sweep, healthy FROM runs")) == [
        ("alpha", 3, "swept", 1), ("clean", 0, "swept", 1), ("fresh", 0, "open", 1)]
    assert hq.main(["--root", str(repo), "scores"]) == 0
    assert hq.main(["--root", str(repo), "scores", "scorecard"]) == 0
    out = capsys.readouterr()
    assert out.err == ""
    page = (repo / "docs" / "scorecard.md").read_text()
    for text in (out.out, page):
        assert "| Corrections | Escaped | Sweep |" in text
        assert "|  | 3 | swept |" in text and "|  | 0 | open |" in text


def test_defect_sweep_workflow_runs_daily_and_skips_without_its_token():
    flow = yaml.safe_load((REPO / ".github" / "workflows" / "defect-sweep.yml").read_text())
    assert flow[True]["schedule"][0]["cron"].endswith("* * *")  # PyYAML reads the `on` key as True
    job = flow["jobs"]["sweep"]
    assert job["env"]["GH_TOKEN"] == "${{ secrets.HQ_SWEEP_TOKEN }}"
    steps = job["steps"]
    assert steps[0]["if"] == "env.GH_TOKEN == ''" and all("GH_TOKEN != ''" in s["if"] for s in steps[1:])
    assert any("hq.py sweep" in s.get("run", "") for s in steps)
    assert any("hq.py decisions sync" in s.get("run", "") for s in steps)  # queue-decisions row 7
    assert "scores/decisions.jsonl" in steps[-1]["run"]
    checkout = next(s for s in steps if s.get("uses", "").startswith("actions/checkout"))
    assert checkout["with"]["token"] == "${{ secrets.HQ_SWEEP_TOKEN }}"  # github.token cannot push to protected main
    push = steps[-1]["run"]
    assert "git pull --rebase" in push and push.index("git pull --rebase") < push.index("git push")
