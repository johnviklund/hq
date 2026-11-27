import json
import subprocess
from pathlib import Path

import hq
import pytest

REPO = Path(__file__).resolve().parent.parent


def write_run(repo, slug, records):
    path = repo / ".jflow" / slug / "run.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return path


@pytest.fixture
def scores(tmp_path):
    repo = tmp_path / "project"
    opus, sol = "claude-opus-5.5", "gpt-6.1-sol"
    cases = [
        ("alpha", "2026-10-01", "claude-opus-5-5", sol, [2, 1, 0, 0, True, 1.23456789, 1234567, 5]),
        ("beta", "2026-11-01", opus, sol, [3, 2, 1, 2, False, 2, -4, 0]),
        ("gamma", "2026-11-02", sol, opus, [4, 4, 2, 1, False, 3, 0, -1]),
        ("delta", "2026-11-03", opus, sol, [6, 1, 0, 0, True, 4, 12, 2]),
    ]
    keys = ["sessions", "checks", "fix_rounds", "defects", "first_check_clean",
            "hours_spec_to_end", "net_code", "tests"]
    for slug, date, builder, checker, values in cases:
        def event(step, model, date=date):
            return dict(step=step, model=model, effort="high", at=date + "T12:00:00+00:00")
        records = [event("spec", opus), event("build", builder), event("check", checker),
                   dict(event("done", builder), summary=dict(zip(keys, values)))]
        if slug == "delta":
            records = [r for r in records if r["step"] not in ("spec", "build")]
        write_run(repo, slug, records)
    write_run(repo, "open", [dict(step="build", model=sol, effort="high", at="2026-11-03")])
    return repo


def run_scores(repo, *args):
    return hq.main(["scores", *args, str(repo)])


def tables(output):
    sections = output.split("Seats\n")
    return [[tuple(cell.strip() for cell in line.strip("|").split("|"))
             for line in part.splitlines() if line.startswith("| ")][1:] for part in sections]


def test_scores_run_summaries_and_open_seats(scores, capsys):
    assert run_scores(scores) == 0
    runs, _ = tables(capsys.readouterr().out)
    assert runs == [
        ("project", "alpha", "done", "claude-opus-5.5 high", "gpt-6.1-sol high",
         "2", "1", "0", "0", "true", "1.23456789", "1234567", "5"),
        ("project", "beta", "done", "claude-opus-5.5 high", "gpt-6.1-sol high",
         "3", "2", "1", "2", "false", "2", "-4", "0"),
        ("project", "delta", "done", "claude-opus-5.5 high", "gpt-6.1-sol high",
         "6", "1", "0", "0", "true", "4", "12", "2"),
        ("project", "gamma", "done", "gpt-6.1-sol high", "claude-opus-5.5 high",
         "4", "4", "2", "1", "false", "3", "0", "-1"),
        ("project", "open", "open", "gpt-6.1-sol high", "", *[""] * 8),
    ]


def test_scores_seat_metrics(scores, capsys):
    assert run_scores(scores) == 0
    _, seats = tables(capsys.readouterr().out)
    assert seats == [
        ("builder", "claude-opus-5.5", "high", "3", "3", "0", "", ""),
        ("builder", "gpt-6.1-sol", "high", "1", "4", "2", "", ""),
        ("checker", "claude-opus-5.5", "high", "1", "4", "2", "0.25", "0"),
        ("checker", "gpt-6.1-sol", "high", "3", "3", "0", "0.5", "0.6666666666666666"),
    ]


def test_scores_model_spellings_merge_but_efforts_do_not(scores, capsys):
    path = scores / ".jflow" / "beta" / "run.jsonl"
    path.write_text(path.read_text().replace('"high"', '"medium"'))
    assert run_scores(scores) == 0
    _, seats = tables(capsys.readouterr().out)
    builders = [row for row in seats if row[:2] == ("builder", "claude-opus-5.5")]
    assert [row[2:4] for row in builders] == [("high", "2"), ("medium", "1")]


@pytest.mark.parametrize("args, count, expected", [((), 4, "3.5"), (("--since", "2026-11-01"), 3, "4")])
def test_scores_since_and_medians(scores, capsys, args, count, expected):
    (scores / ".jflow" / "open" / "run.jsonl").unlink()
    (scores / ".jflow" / "open").rmdir()
    path = scores / ".jflow" / "beta" / "run.jsonl"
    path.write_text('{"step":"check","at":"2026-10-01"}\n' + path.read_text())
    assert run_scores(scores, *args) == 0
    output = capsys.readouterr().out
    runs, _ = tables(output)
    assert len(runs) == count
    assert output.count(f"Median sessions: {expected}\n") == 2


def test_scores_default_list_and_explicit_override(scores, tmp_path, capsys):
    (tmp_path / "routing.yml").write_text("{}")
    (tmp_path / "learnings").mkdir()
    (tmp_path / ".hq").mkdir()
    (tmp_path / ".hq" / "scores-repos.txt").write_text(f"\n{scores}\n")
    assert run_scores(scores) == 0
    expected = capsys.readouterr().out
    assert hq.main(["--root", str(tmp_path), "scores"]) == 0
    assert capsys.readouterr().out == expected
    other = tmp_path / "other"
    other.mkdir()
    assert hq.main(["--root", str(tmp_path), "scores", str(other)]) == 0
    assert tables(capsys.readouterr().out) == [[], []]


@pytest.mark.parametrize("from_list", [False, True])
def test_scores_counts_repo_aliases_once(scores, tmp_path, capsys, monkeypatch, from_list):
    assert run_scores(scores) == 0
    expected = capsys.readouterr().out
    alias = tmp_path / "linked-project"
    alias.symlink_to(scores, target_is_directory=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    repos = [str(scores), str(scores) + "/", "project", "~/project",
             str(scores / ".." / "project"), str(alias)]
    if from_list:
        (tmp_path / "routing.yml").write_text("{}")
        (tmp_path / "learnings").mkdir()
        (tmp_path / ".hq").mkdir()
        (tmp_path / ".hq" / "scores-repos.txt").write_text("\n".join(repos))
        args = ["--root", str(tmp_path), "scores"]
    else:
        args = ["scores", *repos]
    assert hq.main(args) == 0
    assert capsys.readouterr().out == expected


def test_scores_skips_runs_without_records(scores, capsys):
    for i in range(4):
        (scores / ".jflow" / f"legacy-{i}").mkdir()
    assert run_scores(scores) == 0
    assert "Skipped 4 runs with no run.jsonl" in capsys.readouterr().out


def test_scores_bad_lines_warn_and_unknown_fields_are_ignored(scores, capsys):
    assert run_scores(scores) == 0
    expected = capsys.readouterr().out
    path = scores / ".jflow" / "alpha" / "run.jsonl"
    with path.open("ab") as f:
        f.write(b'garbage\n[]\n\xff\n{"step":"done","summary":[]}\n')
        f.write(b'{"step":"decision","unknown":{"anything":true}}\n')
        f.write(b'{"step":"check","model":[],"effort":"high"}\n')
    path.write_bytes(path.read_bytes().replace(b'"sessions": 2', b'"ignored": 99, "sessions": 2'))
    missing = scores.parent / "missing"
    assert run_scores(scores, str(missing)) == 0
    output = capsys.readouterr()
    assert output.out == expected
    assert str(missing) in output.err
    for n in (5, 6, 7, 8, 10):
        assert f"{path}:{n}:" in output.err


def test_scores_reads_without_writing(scores, tmp_path, capsys):
    (tmp_path / "routing.yml").write_text("{}")
    (tmp_path / "learnings").mkdir()
    (tmp_path / ".hq").mkdir()
    (tmp_path / ".hq" / "scores-repos.txt").write_text(str(scores))
    before = {str(p): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert run_scores(scores) == 0
    assert hq.main(["--root", str(tmp_path), "scores"]) == 0
    assert {str(p): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_scores_keeps_route_and_scorecard_help(capsys):
    assert hq.main(["route", "ui"]) == 0
    with pytest.raises(SystemExit) as result:
        hq.main(["scorecard", "--help"])
    assert result.value.code == 0


def record(step, at, model="claude-opus-5-5", **extra):
    body = json.dumps(dict(v=1, step=step, at=at, model=model, effort="medium", **extra))
    return f"<!-- jflow:record v1 sha=abc -->\n```json\n{body}\n```"


@pytest.fixture
def github(monkeypatch):
    """A fake gh: owner/good holds one finished run (#7, PR 8, replacing PR 6) and one open run (#9, PR 10)."""
    done = dict(summary=dict(sessions=3, checks=1, fix_rounds=0, defects=1, first_check_clean=False,
                             hours_spec_to_end=0.5, net_code=10, tests=2))
    comments = {"owner/good": [
        (7, "me", record("spec", "2026-11-26T09:00:00Z", "gemini-4-neon")),
        (8, "me", record("build", "2026-11-26T10:00:00Z")),
        (8, "me", record("check", "2026-11-26T11:00:00Z", "gpt-6.2-sol")),
        (8, "me", record("done", "2026-11-26T12:00:00Z", **done)),
        (9, "me", record("spec", "2026-11-27T09:00:00Z")),
        (10, "me", record("build", "2026-11-27T10:00:00Z", "gpt-6.2-sol")),
        (10, "me", "not a record"),
        (6, "me", record("done", "2026-11-26T08:00:00Z", **done).replace('"sessions": 3', '"sessions": 99')),
    ], "owner/bad": [
        (7, "me", "<!-- jflow:record v1 -->\n```json\n{broken\n```"),
        (7, "stranger", record("done", "2026-11-26T12:00:00Z", **done)),
        (7, "me", record("build", "2026-11-26T10:00:00Z")),
        (7, "me", record("done", "2026-11-26T12:00:00Z", **done).replace(" -->", "")),
        (7, "flaky", record("done", "2026-11-26T12:00:00Z", **done)),
    ]}
    calls = []

    def gh_paged(path, *fields):
        calls.append(path)
        nwo = "/".join(path.split("/")[1:3])
        if nwo == "owner/broken":
            raise hq.HqError("gh api failed: HTTP 404")
        if path.endswith("/pulls"):
            return [{"number": n, "state": state, "head": {"ref": f"jflow/{issue}"}}
                    for n, state, issue in ((6, "closed", 7), (8, "closed", 7), (10, "open", 9))] + [
                {"number": 12, "state": "open", "head": {"ref": "jflow/7", "repo": {"full_name": "fork/good"}},
                 "body": "Closes #6"}]
        return [dict(id=i, created_at=f"t{i:03}", body=body, user={"login": who},
                     issue_url=f"https://api.github.com/repos/{nwo}/issues/{n}")
                for i, (n, who, body) in enumerate(comments.get(nwo, []))]

    def gh(*args, parse_json=False):
        if args[1].endswith("/stranger/permission"):
            raise hq.HqError("gh api failed: Not Found (HTTP 404)")
        if args[1].endswith("/flaky/permission"):
            raise hq.HqError("gh api failed: HTTP 503")
        return {"permission": "admin"}

    monkeypatch.setattr(hq, "gh_paged", gh_paged)
    monkeypatch.setattr(hq, "gh", gh)
    return calls


def test_scores_github_runs_join_issue_and_pr(github, capsys):
    assert hq.main(["scores", "owner/good"]) == 0
    output = capsys.readouterr().out
    runs, seats = tables(output)
    assert runs == [
        ("good", "#7", "done", "claude-opus-5.5 medium", "gpt-6.2-sol medium", "3", "1", "0", "1", "false",
         "0.5", "10", "2"),
        ("good", "#9", "open", "gpt-6.2-sol medium", "", *[""] * 8),
    ]
    assert [row[:4] for row in seats] == [("builder", "claude-opus-5.5", "medium", "1"),
                                          ("checker", "gpt-6.2-sol", "medium", "1")]
    assert output.count("Median sessions: 3\n") == 2
    assert hq.main(["scores", "--since", "2026-11-27", "owner/good"]) == 0
    assert [row[1] for row in tables(capsys.readouterr().out)[0]] == ["#9"]


def test_scores_github_failures_and_strangers_leave_healthy_runs(github, scores, capsys):
    assert run_scores(scores) == 0
    healthy = tables(capsys.readouterr().out)[0]
    assert hq.main(["scores", "owner/broken", "owner/bad", str(scores)]) == 0
    output = capsys.readouterr()
    runs = tables(output.out)[0]
    assert runs[1:] == healthy
    assert runs[0][:3] == ("bad", "#7", "open")
    assert "owner/broken: gh api failed" in output.err
    assert "owner/bad#7 comment 0" in output.err
    assert "owner/bad#7 comment 3: holds no marked JSON record" in output.err
    assert "owner/bad permission for flaky: gh api failed: HTTP 503" in output.err
    assert "stranger" not in output.err


def test_scores_list_overrides_projects_and_counts_repos_once(github, scores, tmp_path, capsys):
    (tmp_path / "routing.yml").write_text("{}")
    (tmp_path / "learnings").mkdir()
    (tmp_path / "projects" / "other").mkdir(parents=True)
    (tmp_path / "projects" / "other" / "project.yml").write_text("name: other\nrepos: [owner/bad]\n")
    (tmp_path / ".hq").mkdir()
    (tmp_path / ".hq" / "scores-repos.txt").write_text(f"{scores}\nowner/good\n{scores}\nOwner/Good\n")
    assert hq.main(["--root", str(tmp_path), "scores"]) == 0
    runs = tables(capsys.readouterr().out)[0]
    assert sorted(row[1] for row in runs) == ["#7", "#9", "alpha", "beta", "delta", "gamma", "open"]
    assert github.count("repos/owner/good/issues/comments") == 1


def test_scores_default_reads_instance_and_projects(github, tmp_path, capsys, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "https://github.com/owner/bad"], check=True)
    root = tmp_path / "hq"
    (root / "learnings").mkdir(parents=True)
    (root / "routing.yml").write_text("{}")
    (root / "projects" / "good").mkdir(parents=True)
    (root / "projects" / "good" / "project.yml").write_text("name: good\nrepos: [owner/good, typo]\n")
    (root / "projects" / "fork").mkdir()
    (root / "projects" / "fork" / "project.yml").write_text("name: fork\nrepos: [work/fork]\n")
    write_run(root, "local", [dict(step="build", model="x", effort="high", at="2026-11-01")])
    for name, origin in (("good", "git@github.com:Owner/good.git"), ("fork", "https://github.com/personal/fork")):
        write_run(tmp_path / name, name, [dict(step="build", model="x", effort="high", at="2026-11-01")])
        subprocess.run(["git", "init", "-q", str(tmp_path / name)], check=True)
        subprocess.run(["git", "-C", str(tmp_path / name), "remote", "add", "origin", origin], check=True)
    monkeypatch.chdir(root)
    assert hq.main(["--root", ".", "scores"]) == 0
    output = capsys.readouterr()
    assert [row[:2] for row in tables(output.out)[0]] == [
        ("hq", "local"), ("good", "#7"), ("good", "#9"), ("good", "good")]
    assert output.err == "warning: projects/good: repo 'typo' must be owner/name\n"
