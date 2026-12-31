import json
import shutil
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace

import hq
import pytest

REPO = Path(__file__).resolve().parent.parent
# (path, added line, "1" when it counts as Slop). Kept in a text file so this repo's own Slop stays honest.
SLOP = [tuple(line.split("\t")) for line in (REPO / "tests" / "slop_lines.txt").read_text().splitlines()[1:]]
SLOP_COUNT = sum(int(counts) for _, _, counts in SLOP)
UNKNOWN = ("unknown", "unknown")  # Active min and Cost, or their seat medians, for runs with no usage records


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    """The Sweep column reads the clock; these runs' fixed dates need a fixed one."""
    monkeypatch.setattr(hq, "utc_now", lambda: hq.parse_time("2026-11-28T00:00:00Z"))


def files_of(entries):
    files = {}
    for path, line, _ in entries:
        files[path] = files.get(path, "") + line + "\n"
    return files


def as_diff(files):
    """New files as a unified diff."""
    return "".join(f"diff --git a/{p} b/{p}\nnew file mode 100644\n--- /dev/null\n+++ b/{p}\n"
                   f"@@ -0,0 +1,{text.count(chr(10))} @@\n" + "".join("+" + line + "\n" for line in text.splitlines())
                   for p, text in files.items())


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
    sections = output.split("Repos\n")[0].split("Seats\n")
    return [[tuple(cell.strip() for cell in line.strip("|").split("|"))
             for line in part.splitlines() if line.startswith("| ")][1:] for part in sections]


def repos_table(output):
    return [tuple(cell.strip() for cell in line.strip("|").split("|"))
            for line in output.split("Repos\n")[1].split("Retrieval\n")[0].splitlines() if line.startswith("| ")][1:]


def test_scores_run_summaries_and_open_seats(scores, capsys):
    assert run_scores(scores) == 0
    runs, _ = tables(capsys.readouterr().out)
    assert runs == [
        ("project", "alpha", "done", "claude-opus-5.5 high", "gpt-6.1-sol high",
         "2", "1", "0", "0", "true", "1.23456789", "1234567", "5", "", "", "", "0", "0", "due", "unknown", "unknown"),
        ("project", "beta", "done", "claude-opus-5.5 high", "gpt-6.1-sol high",
         "3", "2", "1", "2", "false", "2", "-4", "0", "", "", "", "1", "0", "due", "unknown", "unknown"),
        ("project", "delta", "done", "claude-opus-5.5 high", "gpt-6.1-sol high",
         "6", "1", "0", "0", "true", "4", "12", "2", "", "", "", "0", "0", "due", "unknown", "unknown"),
        ("project", "gamma", "done", "gpt-6.1-sol high", "claude-opus-5.5 high",
         "4", "4", "2", "1", "false", "3", "0", "-1", "", "", "", "2", "0", "due", "unknown", "unknown"),
        ("project", "open", "open", "gpt-6.1-sol high", "", *[""] * 14, "unknown", "unknown"),
    ]


def test_scores_seat_metrics(scores, capsys):
    assert run_scores(scores) == 0
    _, seats = tables(capsys.readouterr().out)
    assert seats == [
        ("builder", "claude-opus-5.5", "high", "3", "3", "0", "", "", "", *UNKNOWN),
        ("builder", "gpt-6.1-sol", "high", "1", "4", "2", "", "", "", *UNKNOWN),
        ("checker", "claude-opus-5.5", "high", "1", "4", "2", "0.25", "0", "", *UNKNOWN),
        ("checker", "gpt-6.1-sol", "high", "3", "3", "0", "0.5", "0.6666666666666666", "", *UNKNOWN),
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


def test_scores_keeps_route_and_scorecard_help(tmp_path, capsys):
    hq.init_instance(tmp_path / "inst")
    assert hq.main(["--root", str(tmp_path / "inst"), "route", "ui"]) == 0
    with pytest.raises(SystemExit) as result:
        hq.main(["scorecard", "--help"])
    assert result.value.code == 0


def record(step, at, model="claude-opus-5-5", **extra):
    body = json.dumps(dict(v=1, step=step, at=at, model=model, effort="medium", **extra))
    return f"<!-- jflow:record v1 sha=abc -->\n```json\n{body}\n```"


@pytest.fixture
def github(monkeypatch):
    """A fake gh: owner/good holds one finished run (#7, PR 8, replacing PR 6) and one open run (#9, PR 10)."""
    done = dict(summary=dict(sessions=3, checks=1, fix_rounds=2, defects=1, first_check_clean=False,
                             hours_spec_to_end=0.5, net_code=10, tests=2), sha="done7")
    comments = {"owner/good": [
        (7, "me", "<!-- jflow:spec v1 sha=abc -->\n# a spec\nBase: base7\n"),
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
    # The spec's Base and the done commit are scored, whatever base the pull request is retargeted to
    # and whatever is pushed to it after done.
    files = files_of(SLOP)
    reviews = {}  # pull request number -> its reviews
    calls, diffs = [], {"repos/owner/good/compare/base7...done7": as_diff(files),
                        **{f"repos/owner/good/contents/{path}?ref=done7": text for path, text in files.items()}}

    def gh_paged(path, *fields):
        calls.append(path)
        nwo = "/".join(path.split("/")[1:3])
        if nwo == "owner/broken":
            raise hq.HqError("gh api failed: HTTP 404")
        if path.endswith("/reviews"):
            found = reviews.get(int(path.split("/")[-2]), [])
            if isinstance(found, Exception):
                raise found
            return [dict(state=state, user={"login": who}) for who, state in found]
        if path.endswith("/pulls"):
            return [{"number": n, "state": state, "head": {"ref": f"jflow/{issue}"}, "base": {"sha": f"base{n}"}}
                    for n, state, issue in ((6, "closed", 7), (8, "closed", 7), (10, "open", 9))] + [
                {"number": 12, "state": "open", "head": {"ref": "jflow/7", "repo": {"full_name": "fork/good"}},
                 "body": "Closes #6"}]
        return [dict(id=i, created_at=f"t{i:03}", body=body, user={"login": who},
                     issue_url=f"https://api.github.com/repos/{nwo}/issues/{n}")
                for i, (n, who, body) in enumerate(comments.get(nwo, []))]

    def gh(*args, parse_json=False):
        if len(args) >= 2 and args[0] == "api" and args[1].startswith("repos/") and args[1].count("/") == 2:
            return {"visibility": "public", "private": False, "default_branch": "main"}
        if "/compare/" in args[1] or "/contents/" in args[1]:
            if args[1] not in diffs:
                raise hq.HqError("gh api failed: HTTP 406")
            return diffs[args[1]]
        if args[1].endswith("/stranger/permission"):
            raise hq.HqError("gh api failed: Not Found (HTTP 404)")
        if args[1].endswith("/flaky/permission"):
            raise hq.HqError("gh api failed: HTTP 503")
        return {"permission": "admin"}

    monkeypatch.setattr(hq, "gh_paged", gh_paged)
    monkeypatch.setattr(hq, "gh", gh)
    return SimpleNamespace(calls=calls, diffs=diffs, reviews=reviews)


def test_scores_github_runs_join_issue_and_pr(github, capsys):
    assert hq.main(["scores", "owner/good"]) == 0
    output = capsys.readouterr().out
    runs, seats = tables(output)
    assert runs == [
        ("good", "#7", "done", "claude-opus-5.5 medium", "gpt-6.2-sol medium", "3", "1", "2", "1", "false",
         "0.5", "10", "2", "", "", str(SLOP_COUNT), "2", "0", "open", *UNKNOWN),
        ("good", "#9", "open", "gpt-6.2-sol medium", "", *[""] * 14, *UNKNOWN),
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


def test_scores_list_overrides_hq_yml_repos_and_counts_repos_once(github, scores, tmp_path, capsys):
    git(tmp_path, "init", "-q")
    git(tmp_path, "remote", "add", "origin", "https://github.com/owner/inst")
    git(scores, "init", "-q")
    git(scores, "remote", "add", "origin", "https://github.com/owner/scores")
    (tmp_path / "routing.yml").write_text("{}")
    (tmp_path / "learnings").mkdir()
    (tmp_path / "hq.yml").write_text("schema_version: 1\nname: t\ngate_label: g\ngate_column: c\n"
                                   "repos: [owner/bad, owner/good, owner/scores]\n")
    (tmp_path / ".hq").mkdir()
    (tmp_path / ".hq" / "scores-repos.txt").write_text(f"{scores}\nowner/good\n{scores}\nOwner/Good\n")
    assert hq.main(["--root", str(tmp_path), "scores", "--live"]) == 0
    runs = tables(capsys.readouterr().out)[0]
    assert sorted(row[1] for row in runs) == ["#7", "#9", "alpha", "beta", "delta", "gamma", "open"]
    assert github.calls.count("repos/owner/good/issues/comments") == 1


def test_scores_default_reads_instance_and_hq_yml_repos(github, tmp_path, capsys, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "https://github.com/owner/bad"], check=True)
    root = tmp_path / "hq"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "remote", "add", "origin", "https://github.com/owner/hq"], check=True)
    (root / "hq.yml").write_text("schema_version: 1\nname: hq\ngate_label: g\ngate_column: c\n"
                                 "repos: [owner/good, work/fork]\n")
    (root / "projects" / "demo").mkdir(parents=True)  # a leftover projects/ file is ignored
    (root / "projects" / "demo" / "project.yml").write_text("name: demo\nrepos: [owner/demo]\n")
    write_run(root, "local", [dict(step="build", model="x", effort="high", at="2026-11-01")])
    for name, origin in (("good", "git@github.com:Owner/good.git"), ("fork", "https://github.com/personal/fork"),
                         ("demo", "https://github.com/owner/demo")):
        write_run(tmp_path / name, name, [dict(step="build", model="x", effort="high", at="2026-11-01")])
        subprocess.run(["git", "init", "-q", str(tmp_path / name)], check=True)
        subprocess.run(["git", "-C", str(tmp_path / name), "remote", "add", "origin", origin], check=True)
    monkeypatch.chdir(root)
    assert hq.main(["--root", ".", "scores", "--live"]) == 0
    output = capsys.readouterr()
    assert [row[:2] for row in tables(output.out)[0]] == [
        ("hq", "local"), ("good", "#7"), ("good", "#9"), ("good", "good")]
    assert output.err == ""
    assert "owner/demo" not in github.calls[0] and "demo" not in output.out


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, files):
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "change")
    return git(repo, "rev-parse", "HEAD")


def test_scores_counts_slop_added_by_finished_runs(tmp_path, capsys):
    repo = tmp_path / "project"
    git(tmp_path, "init", "-q", str(repo))
    old = {"src/old.py": [line for p, line, c in SLOP if p == "src/app.py"],
           "src/old.ts": [line for p, line, c in SLOP if p == "src/web.ts" and c == "1"]}
    base = commit(repo, {path: "\n".join(lines) + "\n" for path, lines in old.items()})
    added = files_of(SLOP)
    slop = commit(repo, added)
    # Edits files that already hold slop, deletes a type-ignore line, and adds nothing that counts.
    clean = commit(repo, {"src/old.py": "\n".join([*(line for line in old["src/old.py"] if "type:" not in line), "z = 3"]),
                          "src/old.ts": "\n".join([*old["src/old.ts"], "const z = 3;"]),
                          "README.md": added["README.md"] * 2, ".jflow/run/notes.md": added[".jflow/run/notes.md"] * 2})
    for slug, start, end in (("a-slop", base, slop), ("b-clean", slop, clean), ("c-broken", "0000000", clean),
                             ("d-open", base, None)):
        (repo / ".jflow" / slug).mkdir(parents=True)
        (repo / ".jflow" / slug / "spec.md").write_text(f"# {slug}\nBase: {start}\n")
        records = [dict(step="build", model="claude-opus-5-5", effort="medium", at="2026-11-27")]
        write_run(repo, slug, records + [dict(step="done", sha=end, model="claude-opus-5-5", effort="medium",
                                             at="2026-11-27", summary={})] * bool(end))
    before = git(repo, "status", "--porcelain")
    assert run_scores(repo) == 0
    output = capsys.readouterr()
    runs, seats = tables(output.out)
    assert [(row[1], row[-6]) for row in runs] == [("a-slop", str(SLOP_COUNT)), ("b-clean", "0"),
                                                   ("c-broken", ""), ("d-open", "")]
    assert seats == [("builder", "claude-opus-5.5", "medium", "3", "", "", "", "", f"{SLOP_COUNT / 2:g}", *UNKNOWN)]
    assert "warning: project c-broken: no Slop, diff unreadable: fatal:" in output.err
    assert "a-slop" not in output.err and "d-open" not in output.err
    assert git(repo, "status", "--porcelain") == before


@pytest.mark.parametrize("break_it", ["diffs", "base"])
def test_scores_github_diff_failure_leaves_slop_blank(github, capsys, monkeypatch, break_it):
    if break_it == "diffs":
        github.diffs.clear()
    else:  # a run whose spec comment is missing fails alone
        paged = hq.gh_paged
        monkeypatch.setattr(hq, "gh_paged", lambda path, *f: [c for c in paged(path, *f)
                                                                if "jflow:spec" not in c.get("body", "")])
    assert hq.main(["scores", "owner/good"]) == 0
    output = capsys.readouterr()
    runs, seats = tables(output.out)
    assert [(row[1], row[-6]) for row in runs] == [("#7", ""), ("#9", "")]
    assert [row[-3] for row in seats] == ["", ""]
    assert "warning: good #7: no Slop, diff unreadable: " in output.err


def test_scores_slop_ignores_the_repos_diff_settings(tmp_path, capsys):
    """Rename detection off or limited, a -diff Python file and a cached textconv neither change Slop nor write to
    the repo."""
    repo = tmp_path / "project"
    git(tmp_path, "init", "-q", str(repo))
    line = next(line for path, line, counts in SLOP if path == "src/app.py" and counts == "1")
    for key, value in (("diff.renames", "false"), ("diff.renameLimit", "1"), ("diff.hide.textconv", "tr -d '#'"),
                       ("diff.hide.cachetextconv", "true")):
        git(repo, "config", key, value)
    body = "".join(f"a{n} = {n}\n" for n in range(20))
    base = commit(repo, {".gitattributes": "src/bin.py -diff\nsrc/conv.py diff=hide\n", "src/old.py": line + "\n",
                         "src/one.py": line + "\n" + body, "src/two.py": line + "\n" + body,
                         "src/bin.py": "a = 1\n", "src/conv.py": "a = 1\n"})
    for name in ("old", "one", "two"):
        git(repo, "mv", f"src/{name}.py", f"src/{name}-moved.py")
    done = commit(repo, {"src/bin.py": "a = 1\n" + line + "\n", "src/conv.py": "a = 1\n" + line + "\n",
                         "src/one-moved.py": line + "\n" + body + "b = 1\n",
                         "src/two-moved.py": line + "\n" + body + "b = 1\n"})
    (repo / ".jflow" / "run").mkdir(parents=True)
    (repo / ".jflow" / "run" / "spec.md").write_text(f"Base: {base}\n")
    write_run(repo, "run", [dict(step="done", sha=done, model="m", effort="high", at="2026-11-27", summary={})])
    refs = git(repo, "for-each-ref")
    assert run_scores(repo) == 0
    assert tables(capsys.readouterr().out)[0][0][-6] == "2"
    assert git(repo, "for-each-ref") == refs


def test_count_slop_will_not_score_a_binary_code_file():
    with pytest.raises(ValueError, match=r"src/app\.py is binary"):
        hq.count_slop("diff --git a/src/app.py b/src/app.py\nBinary files a/src/app.py and b/src/app.py differ\n", None)
    for diff in ("diff --git a/logo.png b/logo.png\nBinary files a/logo.png and b/logo.png differ\n",
                 "diff --git a/src/gone.py b/src/gone.py\ndeleted file mode 100644\n"
                 "Binary files a/src/gone.py and /dev/null differ\n"):
        assert hq.count_slop(diff, None) == 0


def test_scores_corrections_add_writers_change_requests(github, scores, capsys):
    github.reviews[8] = [("me", "CHANGES_REQUESTED"), ("me", "APPROVED"), ("me", "COMMENTED"),
                         ("stranger", "CHANGES_REQUESTED"), ("me", "CHANGES_REQUESTED")]
    github.reviews[6] = [("me", "CHANGES_REQUESTED")]  # a replaced pull request is not the run's
    assert hq.main(["scores", "owner/good", str(scores)]) == 0
    output = capsys.readouterr().out
    assert [(row[1], row[-5]) for row in tables(output)[0]] == [
        ("#7", "4"), ("#9", ""), ("alpha", "0"), ("beta", "1"), ("delta", "0"), ("gamma", "2"), ("open", "")]
    assert repos_table(output) == [("good", "1", "4", "4"), ("project", "4", "3", "0.75"), ("Total", "5", "7", "1.4")]
    assert hq.main(["scores", "--since", "2026-11-01", "owner/good", str(scores)]) == 0
    assert repos_table(capsys.readouterr().out)[-1] == ("Total", "4", "7", "1.75")


@pytest.mark.parametrize("fix_rounds, cells, total", [
    (["open", None, "missing", 1, 3], ["", "", "", "1", "3"], ("Total", "2", "4", "2")),
    (["open"], [""], ("Total", "0", "0", "")),
    ([], [], ("Total", "0", "0", "")),
])
def test_scores_corrections_skip_unscored_runs(tmp_path, capsys, fix_rounds, cells, total):
    repo = tmp_path / "project"
    repo.mkdir()
    for n, value in enumerate(fix_rounds):
        records = [dict(step="build", model="m", effort="high", at="2026-11-27")]
        if value != "open":
            records.append(dict(step="done", model="m", effort="high", at="2026-11-27",
                                summary={} if value == "missing" else dict(fix_rounds=value)))
        write_run(repo, f"run{n}", records)
    assert run_scores(repo) == 0
    output = capsys.readouterr().out
    assert [row[-5] for row in tables(output)[0]] == cells
    assert repos_table(output)[-1] == total


@pytest.mark.parametrize("reviews", [hq.HqError("gh api failed: HTTP 502"), [("flaky", "CHANGES_REQUESTED")]])
def test_scores_unreadable_reviews_leave_corrections_blank(github, tmp_path, capsys, reviews):
    github.reviews[8] = reviews
    repo = tmp_path / "project"
    write_run(repo, "healthy", [dict(step="done", model="m", effort="high", at="2026-11-27", summary=dict(fix_rounds=2))])
    assert hq.main(["scores", "owner/good", str(repo)]) == 0
    output = capsys.readouterr()
    assert [(row[1], row[-5]) for row in tables(output.out)[0]] == [("#7", ""), ("#9", ""), ("healthy", "2")]
    assert repos_table(output.out) == [("good", "0", "0", ""), ("project", "1", "2", "2"), ("Total", "1", "2", "2")]
    assert "warning: good #7: no Corrections, pull request reviews unreadable: " in output.err


def test_scores_repos_rows_split_same_names_and_keep_empty_repos(tmp_path, capsys):
    a, b, empty = tmp_path / "team-a" / "service", tmp_path / "team-b" / "service", tmp_path / "new"
    empty.mkdir()
    for repo, fix_rounds in ((a, 1), (b, 5)):
        write_run(repo, "run", [dict(step="done", model="m", effort="high", at="2026-11-27",
                                     summary=dict(fix_rounds=fix_rounds))])
    assert hq.main(["scores", str(a), str(b), str(empty)]) == 0
    assert repos_table(capsys.readouterr().out) == [
        (str(a), "1", "1", "1"), (str(b), "1", "5", "5"), ("new", "0", "0", ""), ("Total", "2", "6", "3")]


def test_scores_open_fork_pull_request_does_not_displace_the_runs_own(github, capsys, monkeypatch):
    paged = hq.gh_paged

    def gh_paged(path, *fields):
        found = paged(path, *fields)
        if path.endswith("/pulls"):
            found = [dict(pr, state="open") if pr["number"] == 8 else pr for pr in found] + [
                {"number": 14, "state": "open", "head": {"ref": "jflow/7", "repo": {"full_name": "fork/good"}},
                 "body": "Closes #7"}]
        return found

    monkeypatch.setattr(hq, "gh_paged", gh_paged)
    github.reviews[8] = [("me", "CHANGES_REQUESTED")]
    assert hq.main(["scores", "owner/good"]) == 0
    assert [row[1:3] + row[-5:-4] for row in tables(capsys.readouterr().out)[0]] == [
        ("#7", "done", "3"), ("#9", "open", "")]


def test_scores_repos_row_joins_a_checkout_and_its_github_origin(github, scores, capsys):
    github.reviews[8] = [("me", "CHANGES_REQUESTED")]
    git(scores.parent, "init", "-q", str(scores))
    git(scores, "remote", "add", "origin", "git@github.com:Owner/Good.git")
    assert hq.main(["scores", str(scores), "owner/good"]) == 0
    assert repos_table(capsys.readouterr().out) == [("good", "5", "6", "1.2"), ("Total", "5", "6", "1.2")]


def judge(**fields):
    return json.dumps({"repo": "owner/good", "slug": "#7", "scorer": "taste", "scorer_version": "1",
                       "judge_model": "opus", "score": 7.5, "at": "2026-11-27", **fields})


@pytest.fixture
def instance(github, scores, tmp_path):
    """An instance connected to owner/good (GitHub runs), owner/mapped (a checkout far from it) and owner/absent."""
    root = tmp_path / "far" / "inst"
    root.mkdir(parents=True)
    git(root, "init", "-q")
    git(root, "remote", "add", "origin", "https://github.com/owner/inst")
    (root / "hq.yml").write_text("schema_version: 1\nname: t\ngate_label: g\ngate_column: c\n"
                                 "repos: [owner/good, owner/mapped, owner/absent]\n")
    git(tmp_path, "init", "-q", str(scores))
    git(scores, "remote", "add", "origin", "https://github.com/owner/mapped")
    (root / ".hq").mkdir()
    (root / ".hq" / "repos.yml").write_text(f"owner/mapped: {scores}\n")
    (root / "scores").mkdir()
    (root / "scores" / "taste.jsonl").write_text(judge(details={"why": "x"}) + "\n" + judge(judge_model="gpt") + "\n")
    return root


def index(root):
    return hq.main(["--root", str(root), "scores", "index"])


def test_scores_index_matches_live_without_gh(instance, scores, monkeypatch, capsys):
    write_run(scores, "noat", [dict(step="spec", model="x", effort="high", at="2026-11-05"),
                               dict(step="build", model="y", effort="high"), DONE])
    assert hq.main(["--root", str(instance), "scores"]) == 1
    first = capsys.readouterr()
    assert first.out == "" and "No .hq/scores.db yet. Run `hq scores index`" in first.err
    assert sorted(p.name for p in (instance / ".hq").iterdir()) == ["repos.yml"]
    live = {args: (hq.main(["--root", str(instance), "scores", "--live", *args]), capsys.readouterr().out)[1]
            for args in ((), ("--since", "2026-11-02"))}
    assert {"#7", "#9", "alpha", "open"} <= {row[1] for row in tables(live[()])[0]}
    assert "| noat | done | y high |" in live[("--since", "2026-11-02")]
    assert index(instance) == 0
    assert "indexed 8 runs from 4 repos and 2 judge scores" in capsys.readouterr().out
    assert sorted(p.name for p in (instance / ".hq").iterdir()) == [
        "repos.yml", "scores-status.json", "scores.db", "scores.lock"]

    def no_gh(*args, **kwargs):
        if len(args) >= 2 and args[0] == "api" and args[1].startswith("repos/") and args[1].count("/") == 2:
            return {"visibility": "public", "private": False, "default_branch": "main"}
        raise AssertionError(f"gh called for run data: {args}")

    def no_gh_paged(*args, **kwargs):
        raise AssertionError(f"gh_paged called: {args}")

    monkeypatch.setattr(hq, "gh", no_gh)
    monkeypatch.setattr(hq, "gh_paged", no_gh_paged)
    for args, expected in live.items():
        assert hq.main(["--root", str(instance), "scores", *args]) == 0
        output = capsys.readouterr()
        assert output.out.split("\nScore index: ")[0] == expected and output.err == ""


def test_scores_index_stores_runs_and_judges(instance, capsys):
    assert index(instance) == 0
    con = sqlite3.connect(instance / ".hq" / "scores.db")
    runs = {r[0]: r[1:] for r in con.execute("SELECT slug, repo, slop, corrections, healthy FROM runs")}
    assert runs["#7"] == ("good", SLOP_COUNT, 2, 1) and runs["alpha"][0] == "project"
    assert con.execute("SELECT * FROM judge_scores").fetchall() == [
        ("owner/good", "#7", "taste", "1", "opus", 7.5, "2026-11-27", '{"why": "x"}'),
        ("owner/good", "#7", "taste", "1", "gpt", 7.5, "2026-11-27", None)]


def test_scores_live_and_repo_args_leave_the_index(instance, capsys):
    assert index(instance) == 0
    db = instance / ".hq" / "scores.db"
    before = (db.read_bytes(), db.stat().st_mtime_ns)
    assert hq.main(["--root", str(instance), "scores", "--live"]) == 0
    assert hq.main(["--root", str(instance), "scores", "owner/good"]) == 0
    assert (db.read_bytes(), db.stat().st_mtime_ns) == before


def test_scores_index_rebuilds_and_survives_a_failed_build(instance, monkeypatch, capsys):
    assert index(instance) == 0
    write_run(instance, "gone", [dict(step="build", model="x", effort="high", at="2026-11-01")])
    assert index(instance) == 0
    db = instance / ".hq" / "scores.db"
    shutil.rmtree(instance / ".jflow" / "gone")
    assert index(instance) == 0
    slugs = [r[0] for r in sqlite3.connect(db).execute("SELECT slug FROM runs")]
    assert "gone" not in slugs and "alpha" in slugs
    before = db.read_bytes()

    def broken(root, note):
        yield from ()
        raise RuntimeError("disk full")

    paged = hq.gh_paged

    def offline(path, *fields):
        if "/issues/comments" in path:
            raise hq.HqError("gh api failed: HTTP 502")
        return paged(path, *fields)

    monkeypatch.setattr(hq, "gh_paged", offline)
    assert index(instance) == 1
    assert "HTTP 502" in capsys.readouterr().err
    assert db.read_bytes() == before and not (instance / ".hq" / "scores.db.tmp").exists()
    monkeypatch.setattr(hq, "gh_paged", paged)
    monkeypatch.setattr(hq, "judge_rows", broken)
    with pytest.raises(RuntimeError):
        index(instance)
    assert db.read_bytes() == before and not (instance / ".hq" / "scores.db.tmp").exists()


def test_scores_judge_lines_need_judge_model_and_scorer_version(instance, capsys):
    path = instance / "scores" / "taste.jsonl"
    path.write_text(path.read_text() + judge(judge_model=None) + "\n" + judge(scorer_version="") + "\n{bad\n"
                    + judge(score=float("nan")) + "\n")
    assert index(instance) == 0
    err = capsys.readouterr().err
    assert all(f"{path}:{n}" in err for n in (3, 4, 5, 6)) and f"{path}:1" not in err and f"{path}:2" not in err
    assert "judge_model" in err and "scorer_version" in err and "finite" in err
    rows = sqlite3.connect(instance / ".hq" / "scores.db").execute("SELECT judge_model FROM judge_scores").fetchall()
    assert rows == [("opus",), ("gpt",)]


def step(name, **extra):
    return {"step": name, "model": "m", "effort": "high", "at": "2026-11-01", **extra}


def conductor(event, code, **extra):
    return dict(step="conductor", event=event, exit=code, at="2026-11-01", **extra)


DONE = step("done", summary=dict(sessions=1))


@pytest.mark.parametrize("records, reason", [
    ([step("build"), conductor("stop", 2), step("check", turns=3, tokens=10)], None),
    ([step("build"), conductor("stop", 1), DONE], None),
    ([step("build"), conductor("end", 0), conductor("stop", 0), DONE], None),
    ([step("build", model="unknown"), DONE], "build model unknown"),
    ([step("build", model=""), DONE], "build model empty"),
    ([step("build", model="unknown")], None),
    ([step("build", tokens=0), DONE], "build has zero turns or tokens"),
    ([step("build", turns=0), DONE], "build has zero turns or tokens"),
    ([step("build"), step("check", error="boom", exit=1)], "check failed"),
    ([step("build", exit_code=3), DONE], "build failed"),
    ([step("build"), conductor("end", 1)], "conductor end exit 1"),
    ([step("build"), conductor("stop", 1), conductor("stop", 2)], None),
    ([step("build"), DONE, conductor("stop", 1)], "conductor stop exit 1"),
])
def test_run_health(records, reason):
    health = hq.run_health(records, any(r["step"] == "done" for r in records))
    assert (health["healthy"], health["health_reason"]) == (reason is None, reason)


def test_run_health_keeps_a_clean_exit_code():
    assert hq.run_health([step("build", exit_code=0), DONE], True)["exit_code"] == 0


def test_run_health_counts():
    health = hq.run_health([step("build", turns=2, tokens=5), step("check", turns=3, tool_calls=1, error="x", exit=4)],
                           False)
    assert health == dict(healthy=False, health_reason="check failed", exit_code=4, error="x",
                          turns=5, tool_calls=1, tokens=5)


def test_scores_flags_broken_runs_and_leaves_them_out_of_seats(scores, capsys):
    write_run(scores, "zbroken", [step("build", model="unknown"), step("check", model="claude-opus-5-5"), DONE])
    assert run_scores(scores) == 0
    runs, seats = tables(capsys.readouterr().out)
    assert [row[2] for row in runs] == ["done"] * 4 + ["open", "done (unhealthy: build model unknown)"]
    assert all(len(row) == 21 for row in runs)
    assert sum(int(row[3]) for row in seats if row[0] == "checker") == 4


def test_real_hq_runs_are_healthy():
    for path in sorted(REPO.glob(".jflow/*/run.jsonl")):
        records = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        assert hq.run_health(records, any(r["step"] == "done" for r in records))["healthy"], path


def scorecard(root, *args):
    return hq.main(["--root", str(root), "scores", "scorecard", *args])


def no_gh(monkeypatch):
    def refuse(*args, **kwargs):
        if len(args) >= 2 and args[0] == "api" and args[1].startswith("repos/") and args[1].count("/") == 2:
            return {"visibility": "public", "private": False, "default_branch": "main"}
        raise AssertionError(f"gh called for run data: {args}")

    def refuse_paged(*args, **kwargs):
        raise AssertionError(f"gh_paged called: {args}")

    monkeypatch.setattr(hq, "gh", refuse)
    monkeypatch.setattr(hq, "gh_paged", refuse_paged)


def test_scorecard_is_the_index_tables_and_judges_apart(instance, scores, monkeypatch, capsys):
    write_run(scores, "zbroken", [step("build", model="unknown"), step("check", model="broke-model"), DONE])
    (instance / "scores" / "taste.jsonl").write_text(judge() + "\n" + judge(judge_model="gpt", score=9.5) + "\n")
    assert index(instance) == 0
    no_gh(monkeypatch)
    page = instance / "docs" / "scorecard.md"
    assert scorecard(instance) == 0
    first = page.read_bytes()
    assert scorecard(instance) == 0 and page.read_bytes() == first
    text = first.decode()
    assert text.startswith(hq.SCORECARD_NOTICE)
    assert "REVIEW" not in text and "Knowledge health" not in text and "Routing changes" not in text
    capsys.readouterr()
    assert hq.main(["--root", str(instance), "scores"]) == 0
    report = capsys.readouterr().out
    for title in ("Seats", "Repos", "Runs"):
        section = text.split(f"## {title}\n\n")[1].split("\n\n")[0]
        assert section in report
    assert "| project | zbroken | done (unhealthy: build model unknown) |" in text
    assert "broke-model" not in text.split("## Seats")[1].split("## Repos")[0]
    judges = text.split("## Judge scores\n\n")[1]
    assert "| taste | 1 | gpt | 1 | 9.5 |" in judges and "| taste | 1 | opus | 1 | 7.5 |" in judges
    assert "8.5" not in judges


def test_scorecard_docs_and_tests_per_row(instance, scores, capsys):
    summary = dict(sessions=1, tests=10, docs=4)
    for slug, extra in [("rzero", dict(rows=0)), ("rnone", {}), ("tnull", dict(rows=5, tests=None)),
                        ("third", dict(rows=3))]:
        write_run(scores, slug, [step("build"), step("done", summary={**summary, **extra})])
    shutil.copytree(REPO / ".jflow", instance / ".jflow")
    assert hq.main(["--root", str(instance), "scores", "index"]) == 0
    con = sqlite3.connect(instance / ".hq" / "scores.db")
    assert con.execute("SELECT docs, rows FROM runs WHERE slug = 'rzero'").fetchone() == (4, 0)
    capsys.readouterr()
    assert hq.main(["--root", str(instance), "scores"]) == 0 and scorecard(instance) == 0
    report = capsys.readouterr().out
    page = (instance / "docs" / "scorecard.md").read_text()
    for out in (report, page):
        section = out.split("Runs\n")[-1].split("Judge scores")[0]
        runs = {row[1]: (row[13], row[14]) for row in tables(section)[0]}
        assert [runs[s] for s in ("rzero", "rnone", "tnull", "third")] == [("4", "")] * 3 + [("4", "3.33")]
        assert [runs[s] for s in ("engine-split", "hq-py39", "kanban-queue", "project-files", "scores-v0")] == [
            ("103", "18.11"), ("0", "5.8"), ("0", "3.43"), ("1", "15"), ("30", "18.6")]


def test_scorecard_check_writes_nothing(instance, scores, capsys):
    assert index(instance) == 0
    page = instance / "docs" / "scorecard.md"
    assert scorecard(instance, "--check") == 1 and not page.exists()
    assert "`hq scores scorecard`" in capsys.readouterr().err
    assert scorecard(instance) == 0 and scorecard(instance, "--check") == 0
    page.write_text(page.read_text() + "hand edit\n")
    edited = page.read_bytes()
    assert scorecard(instance, "--check") == 1 and page.read_bytes() == edited
    assert scorecard(instance) == 0
    write_run(scores, "alpha", [step("build"), step("done", summary=dict(sessions=9))])
    assert index(instance) == 0
    stale = page.read_bytes()
    assert scorecard(instance, "--check") == 1 and page.read_bytes() == stale
    assert "`hq scores scorecard`" in capsys.readouterr().err
    assert scorecard(instance, "--since", "2026-11-02") == 0
    assert scorecard(instance, "--check", "--since", "2026-11-02") == 0
    assert scorecard(instance, "--check") == 1


@pytest.mark.parametrize("args", [["--live"], ["extra-repo"], ["--check", "--live"]])
def test_scorecard_refuses_live_and_repos(instance, args, capsys):
    assert index(instance) == 0
    page = instance / "docs" / "scorecard.md"
    page.parent.mkdir()
    page.write_text("sentinel\n")
    assert scorecard(instance, *args) == 1
    assert "takes no REPO and no --live" in capsys.readouterr().err
    assert page.read_text() == "sentinel\n"


def test_scorecard_needs_a_current_index(instance, capsys):
    page = instance / "docs" / "scorecard.md"
    page.parent.mkdir()
    page.write_text("sentinel\n")
    assert scorecard(instance) == 1
    assert "`hq scores index`" in capsys.readouterr().err
    assert index(instance) == 0
    con = sqlite3.connect(instance / ".hq" / "scores.db")
    with con:  # an index built before Docs and Tests per row
        old = [c for c in hq.RUN_COLUMNS if c not in ("docs", "rows")]
        con.execute(f"CREATE TABLE old AS SELECT {', '.join(old)} FROM runs")
        con.execute("DROP TABLE runs")
        con.execute("ALTER TABLE old RENAME TO runs")
    con.close()
    for args in ([], ["--check"]):
        assert scorecard(instance, *args) == 1
        assert "`hq scores index`" in capsys.readouterr().err
    assert hq.main(["--root", str(instance), "scores"]) == 1
    assert page.read_text() == "sentinel\n"


def lookup(status, tokens, entries=()):
    return {"v": 1, "step": "retrieval", "at": "2026-11-01T12:00:00+00:00", "for_step": "build", "query": "q",
            "status": status, "tokens": tokens, "entries": [{"ref": r, "kind": "lesson", "layer": "factory",
                                                            "tokens": tokens} for r in entries]}


LOOKUPS = {"on": [lookup("ok", 250, ["a.md"])], "empty": [lookup("ok", 0)], "error": [lookup("error", 0)], "off": []}


def retrieval_factory(tmp_path, runs):
    """An instance scoring one file-mode repo whose finished runs each have (slug, retrieval state, fix rounds, clean)."""
    root = tmp_path / "inst"
    root.mkdir()
    (root / "hq.yml").write_text("schema_version: 1\nname: t\ngate_label: g\ngate_column: c\n")
    (root / ".hq").mkdir()
    (root / ".hq" / "scores-repos.txt").write_text(f"{root}\n")
    for slug, state, fix_rounds, clean in runs:
        write_run(root, slug, [step("spec"), *LOOKUPS[state], step("build", tokens=100), step("check", tokens=10),
                               step("done", summary=dict(sessions=1, fix_rounds=fix_rounds, first_check_clean=clean))])
    return root


def retrieval_table(text, title="Retrieval\n"):
    lines = text.split(title, 1)[1].strip().splitlines()
    table = lines[:next((i for i, line in enumerate(lines) if not line.startswith("|")), len(lines))]
    return [tuple(c.strip() for c in line.strip("|").split("|")) for line in table[2:]]


@pytest.mark.parametrize("runs, want", [  # rows 6
    ([("a", "on", 0, True), ("b", "on", 2, False), ("c", "empty", 1, False), ("d", "error", 3, False),
      ("e", "off", 1, True), ("f", "off", 2, False), ("g", "off", 4, False)],
     [("on", "2", "1", "0.5", "1"), ("empty", "1", "1", "0", "1"), ("error", "1", "3", "0", "3"),
      ("off", "3", "2.33", "0.33", "2")]),
    ([("a", "on", 1, True), ("e", "off", 2, False)],
     [("on", "1", "1", "1", "1"), ("off", "1", "2", "0", "2")]),
])
def test_scores_retrieval_table(tmp_path, capsys, runs, want):
    root = retrieval_factory(tmp_path, runs)
    assert hq.main(["--root", str(root), "scores", "--live"]) == 0
    assert retrieval_table(capsys.readouterr().out) == want
    assert index(root) == 0 and hq.main(["--root", str(root), "scores"]) == 0
    assert retrieval_table(capsys.readouterr().out) == want
    assert scorecard(root) == 0
    assert retrieval_table((root / "docs" / "scorecard.md").read_text(), "## Retrieval\n") == want


def test_retrieval_records_leave_health_and_tokens_alone(tmp_path, capsys):  # row 7
    root = retrieval_factory(tmp_path, [("a", "off", 0, True)])
    path = root / ".jflow" / "a" / "run.jsonl"
    lines = path.read_text().splitlines()
    path.write_text("\n".join([lines[0], json.dumps(lookup("error", 0)), json.dumps(lookup("ok", 250, ["x.md"])),
                               *lines[1:]]) + "\n")
    assert index(root) == 0 and hq.main(["--root", str(root), "scores"]) == 0
    out = capsys.readouterr().out
    assert "| a | done |" in out and "unhealthy" not in out and retrieval_table(out)[0][:2] == ("on", "1")
    con = sqlite3.connect(root / ".hq" / "scores.db")
    assert con.execute("SELECT healthy, retrieval, tokens FROM runs").fetchall() == [(1, "on", 110)]


def test_gh_api_retries_with_allow_escape_sequences(monkeypatch):
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        if "--allow-escape-sequences" not in cmd:
            raise subprocess.CalledProcessError(
                1, cmd, stderr="the response contains terminal escape sequences; pass --allow-escape-sequences")
        return subprocess.CompletedProcess(cmd, 0, stdout="diff \x1b[31mred\x1b[0m\n", stderr="")

    monkeypatch.setattr(hq.subprocess, "run", fake_run)
    assert hq.gh("api", "repos/o/r/compare/a...b") == "diff \x1b[31mred\x1b[0m\n"
    assert seen == [["gh", "api", "repos/o/r/compare/a...b"],
                    ["gh", "api", "--allow-escape-sequences", "repos/o/r/compare/a...b"]]
