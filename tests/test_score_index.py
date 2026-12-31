"""Whether .hq/scores.db can be trusted (#312): its health, one refresh at a time, and the repos it may hold."""
import json
import shutil
import signal
import sqlite3
import subprocess
import sys
from datetime import timedelta

import hq
import pytest
from hq_engine import score_index
from test_scores import (  # noqa: F401 - fixed_now, github, instance and scores are pytest fixtures, used by name
    DONE,
    fixed_now,
    git,
    github,
    index,
    instance,
    scorecard,
    scores,
    step,
    write_run,
)

sys.path.insert(0, str(hq.Path(hq.__file__).resolve().parent))
from hq_web import views

NAMES = ("owner/", "project", "good", "mapped", "alpha", "#7")  # repos and runs of `instance`


def run(root, capsys, *args):
    """(exit code, stdout, stderr) of `hq scores ARGS`."""
    capsys.readouterr()
    code = hq.main(["--root", str(root), "scores", *map(str, args)])
    return (code, *capsys.readouterr())


def check(root, capsys, *args):
    """`hq scores scorecard --check`, whose exit code 2 is a SystemExit."""
    try:
        return run(root, capsys, "scorecard", "--check", *args)
    except SystemExit as e:
        return (e.code, *capsys.readouterr())


def state(root):
    return hq.read_index(root)[1]["state"]


def files(root):
    """The index and its status, byte for byte."""
    return [(root / ".hq" / name).read_bytes() for name in (score_index.DB, score_index.STATUS)]


def edit_meta(root, sql):
    con = sqlite3.connect(root / ".hq" / "scores.db")
    with con:
        con.execute(sql)
    con.close()


def bad_line(root, repo):
    path = repo / ".jflow" / "alpha" / "run.jsonl"
    path.write_text(path.read_text() + "{broken\n")
    return path


def fail_refresh(root, monkeypatch, error="gh api failed: HTTP 502"):
    def offline(*args):
        raise hq.HqError(error)

    with monkeypatch.context() as m:
        m.setattr(hq, "gh_paged", offline)
        assert index(root) == 1


def older(monkeypatch, hours):
    now = hq.utc_now() + timedelta(hours=hours)
    monkeypatch.setattr(hq, "utc_now", lambda: now)


def added_run(root, repo, monkeypatch):
    write_run(root, "added", [step("build")])


def partial_read(root, repo, monkeypatch):
    bad_line(root, repo)
    assert index(root) == 0


def failed_refresh(root, repo, monkeypatch):
    fail_refresh(root, monkeypatch)


def killed_refresh(root, repo, monkeypatch):
    score_index.write_status(root / ".hq", "running", hq.utc_now())


def old_refresh(root, repo, monkeypatch):
    older(monkeypatch, 25)


@pytest.mark.parametrize("fault", [added_run, partial_read, failed_refresh, killed_refresh, old_refresh])
def test_check_tells_a_matching_page_from_current_evidence(instance, scores, monkeypatch, capsys, fault):  # noqa: F811 - the fixtures, by name; row 1
    assert index(instance) == 0 and scorecard(instance) == 0
    page = instance / "docs" / "scorecard.md"
    text = page.read_text()
    code, out, _ = run(instance, capsys)
    assert code == 0 and "Score index: current." in out and "GitHub sources are as of then" in out
    assert "- good (GitHub): 2 runs, latest record 2026-11-27 10:00 UTC" in out
    assert "- mapped (local): 5 runs, latest record 2026-11-03 12:00 UTC, 4 runs without Slop" in out
    calls = []
    with monkeypatch.context() as m:
        for name in ("gh", "gh_paged"):
            m.setattr(hq, name, lambda *a, **kw: calls.append(a))
        code, out, err = check(instance, capsys)
        assert (code, err, calls) == (0, "", []) and "Score index: current." in out
    fault(instance, scores, monkeypatch)
    for name in ("gh", "gh_paged"):
        monkeypatch.setattr(hq, name, lambda *a, **kw: calls.append(a))
    code, out, err = check(instance, capsys)
    assert code == 2 and "Score index: outdated." in err and "`hq scores index`" in err
    assert not [n for n in NAMES if n in out + err]
    code, out, err = check(instance, capsys, "--parity-only")
    assert code == 0 and "up to date" in out and err.startswith("warning: Score index: outdated.")
    assert page.read_text() == text and not [w for w in ("Refreshed", "current", "UTC") if w in text]
    page.write_text(text + "edit\n")
    assert check(instance, capsys, "--parity-only")[0] == check(instance, capsys)[0] == 1
    assert calls == []


def test_max_age_sets_the_limit(instance, monkeypatch, capsys):  # noqa: F811 - the fixtures, by name; row 1
    assert index(instance) == 0 and scorecard(instance) == 0
    older(monkeypatch, 25)
    assert check(instance, capsys, "--max-age", "26")[0] == 0 and check(instance, capsys)[0] == 2
    assert "older than 0.5 hours" in run(instance, capsys, "--max-age", "0.5")[1]
    for bad in ("0", "-1", "nan", "soon"):
        assert run(instance, capsys, "--max-age", bad)[0] == 1
    older(monkeypatch, -50)  # a clock set back: the refresh is in the future
    assert state(instance) == "unknown"


def unreadable(path):
    """A run file hq cannot read, whoever runs the tests: a folder in its place."""
    path.unlink()
    path.mkdir()


def refresh_unreadable(root, repo):
    unreadable(repo / ".jflow" / "alpha" / "run.jsonl")
    assert index(root) == 0


def refresh_malformed(root, repo):
    bad_line(root, repo)
    assert index(root) == 0


def later_unreadable(root, repo):
    unreadable(repo / ".jflow" / "alpha" / "run.jsonl")


@pytest.mark.parametrize("fault, want, tables", [
    (lambda root, repo: write_run(root, "added", [step("build")]), "outdated", True),
    (refresh_unreadable, "outdated", True),
    (refresh_malformed, "outdated", True),
    (later_unreadable, "unknown", True),
    (lambda root, repo: edit_meta(root, "DELETE FROM meta WHERE key != 'skipped'"), "unknown", True),
    (lambda root, repo: edit_meta(root, "UPDATE meta SET value = '[1]' WHERE key = 'sources'"), "unknown", True),
    (lambda root, repo: (root / ".hq" / score_index.STATUS).write_text("{"), "unknown", True),
    (lambda root, repo: edit_meta(root, "ALTER TABLE runs DROP COLUMN docs"), "unknown", False),
    (lambda root, repo: (root / ".hq" / "scores.db").write_text("not a database"), "unknown", False),
    (lambda root, repo: (root / ".hq" / "scores.db").unlink(), "unknown", False),
], ids=["added-run", "refresh-unreadable", "malformed", "later-unreadable", "pre-change", "bad-coverage", "bad-status",
        "dropped-column", "corrupt", "missing"])
def test_each_fault_shows_its_state_and_tables(instance, scores, capsys, fault, want, tables):  # noqa: F811 - the fixtures, by name; row 3
    assert index(instance) == 0 and state(instance) == "current"
    if fault is not None:
        fault(instance, scores)
    code, out, err = run(instance, capsys)
    assert f"Score index: {want}." in out + err and "`hq scores index`" in out + err
    assert (code, "Seats" in out) == ((0, True) if tables else (1, False))
    quality = views.quality(hq, instance)
    assert (quality["index"]["state"], "tables" in quality["scorecard"]) == (want, tables)
    assert quality["index"]["recovery"] == "hq scores index" and str(instance) not in json.dumps(quality["index"])


def test_a_fixed_record_brings_current_back(instance, scores, capsys):  # noqa: F811 - the fixtures, by name; row 3
    path = bad_line(instance, scores)
    good = path.read_text().replace("{broken\n", "")
    (instance / "scores" / "sweeps.jsonl").write_text("{bad\n")
    code, out, err = run(instance, capsys, "index")
    assert code == 0 and f"{path}:{len(good.splitlines()) + 1}" in err and "sweeps.jsonl:1" in err  # where, here only
    assert "Score index: outdated." in out
    out = run(instance, capsys)[1]
    assert "- mapped (local): 5 runs, latest record 2026-11-03 12:00 UTC, 4 runs without Slop, 1 malformed record" in out
    assert "- scores/ files: 1 malformed sweep line" in out and "run.jsonl:" not in out
    path.write_text(good)
    (instance / "scores" / "sweeps.jsonl").write_text("")
    (scores / ".jflow" / "legacy").mkdir()  # a run from before run.jsonl is no fault
    assert index(instance) == 0 and state(instance) == "current"


def test_files_read_live_leave_the_index_current(instance):  # noqa: F811 - the fixtures, by name
    assert index(instance) == 0
    for name in ("trials", "decisions", "improvements"):
        (instance / "scores" / f"{name}.jsonl").write_text("{}\n")
    (instance / "prices.yml").write_text("{}\n")
    assert state(instance) == "current"
    (instance / "scores" / "sweeps.jsonl").write_text("{}\n")
    assert state(instance) == "outdated"


HELD_REFRESH = """
import sys, time
sys.path.insert(0, sys.argv[1])
import hq
from hq_engine import score_index
def stop(**kw):
    print("writing", flush=True)
    time.sleep(60)
score_index.coverage_meta = stop
hq.main(["--root", sys.argv[2], "scores", "index"])
"""


def test_a_second_refresh_waits_its_turn_and_a_kill_keeps_the_index(tmp_path, monkeypatch, capsys):  # row 4
    monkeypatch.setattr(hq, "utc_now", lambda: hq.dt.datetime.now(hq.dt.timezone.utc))  # as the child's clock
    root = tmp_path / "solo"
    root.mkdir()
    (root / "hq.yml").write_text("schema_version: 1\nname: t\ngate_label: g\ngate_column: c\n")
    write_run(root, "one", [step("spec"), step("build"), DONE])
    assert index(root) == 0
    db = files(root)[0]
    write_run(root, "two", [step("spec"), step("build"), DONE])
    child = subprocess.Popen([sys.executable, "-c", HELD_REFRESH, str(hq.Path(hq.__file__).parent), str(root)],
                             stdout=subprocess.PIPE, text=True)
    try:
        lines = iter(child.stdout.readline, "")
        assert any("writing" in line for line in lines)  # its new database is half written
        before = files(root)
        code, _, err = run(root, capsys, "index")
        assert code == 1 and f"another `hq scores index` is running in this factory (pid {child.pid})" in err
        code, out, _ = run(root, capsys)
        assert code == 0 and "| one |" in out.replace("  ", " ") and "A refresh is running now." in out
        assert files(root) == before and before[0] == db
    finally:
        child.send_signal(signal.SIGKILL)
        child.wait()
        child.stdout.close()
    assert files(root)[0] == db and list((root / ".hq").glob("*.tmp"))
    assert "outdated. The last refresh was stopped before it finished." in run(root, capsys)[1]
    assert index(root) == 0 and state(root) == "current" and not list((root / ".hq").glob("*.tmp"))
    assert "two" in run(root, capsys)[1]


def test_a_failed_refresh_keeps_the_index_and_a_fixed_code(instance, monkeypatch, capsys):  # noqa: F811 - the fixtures, by name; row 4
    assert index(instance) == 0
    db = files(instance)[0]
    fail_refresh(instance, monkeypatch, "gh api https://secret.example/path failed: HTTP 502")
    assert ".hq/scores.db is unchanged" in capsys.readouterr().err
    status = json.loads(files(instance)[1])
    assert files(instance)[0] == db and (status["state"], status["code"]) == ("failed", "source_unreadable")
    assert "secret" not in files(instance)[1].decode()
    assert "The last refresh failed: a source could not be read." in run(instance, capsys)[1]
    assert index(instance) == 0 and state(instance) == "current"


def move_mapped(root, repo):
    repo.rename(repo.with_name("moved"))


def map_another_repo(root, repo):
    git(repo, "remote", "set-url", "origin", "https://github.com/else/where")


def lock_out_a_sibling(root, repo):
    """owner/absent's folder beside the instance, its git data damaged: it may hold runs."""
    (root.parent / "absent" / ".git").mkdir(parents=True)
    (root.parent / "absent" / ".git" / "HEAD").symlink_to("gone")
    (root.parent / "absent" / ".git" / "config").symlink_to("gone")


def dangling_sweeps(root, repo):
    (root / "scores" / "sweeps.jsonl").symlink_to("gone.jsonl")


def dangling_scores(root, repo):
    (root / "scores").rename(root / "kept")
    (root / "scores").symlink_to("gone")


def dangling_spec(root, repo):
    (repo / ".jflow" / "alpha" / "spec.md").symlink_to("gone.md")


@pytest.mark.parametrize("fault, kept", [  # check-1 defects 1 and 3
    (move_mapped, True), (map_another_repo, True), (lock_out_a_sibling, True), (dangling_sweeps, True),
    (dangling_scores, True), (dangling_spec, False)])
def test_a_refresh_never_passes_over_an_input_it_cannot_reach(instance, scores, capsys, fault, kept):  # noqa: F811 - the fixtures, by name; row 3
    assert index(instance) == 0
    db = files(instance)[0]
    fault(instance, scores)
    code, _, err = run(instance, capsys, "index")
    assert code == (1 if kept else 0) and (files(instance)[0] == db) is kept, err
    assert state(instance) == "outdated"
    assert "| alpha |" in run(instance, capsys)[1]
    if not kept:
        assert views.quality(hq, instance)["index"]["problems"] == []  # it may be a hidden repo's file
        assert "gone.md" in err or "spec.md" in err
        (scores / ".jflow" / "alpha" / "spec.md").unlink()
        assert index(instance) == 0 and state(instance) == "current"


def test_a_named_subset_is_not_the_whole_factory(instance, capsys):  # noqa: F811 - the fixtures, by name
    assert run(instance, capsys, "index", "owner/good")[0] == 0 and state(instance) == "outdated"
    assert "read only the repos it was given" in run(instance, capsys)[1]
    assert run(instance, capsys, "index", *hq.scores_repos(instance))[0] == 0 and state(instance) == "current"


def test_hidden_sources_leave_no_name_and_no_count(instance, scores, monkeypatch, tmp_path, capsys):  # noqa: F811 - the fixtures, by name; row 6
    (scores / ".jflow" / "legacy").mkdir()
    two = tmp_path / "two"
    shutil.copytree(instance, two)
    other = {p: p.read_bytes() for p in two.rglob("*") if p.is_file()}
    assert index(instance) == 0
    whole = views.quality(hq, instance)
    assert (whole["index"]["runs"], whole["scorecard"]["skipped"]) == (7, 1)
    out = run(instance, capsys)[1]
    assert all(f"- {s['name']} (" in out and f": {s['runs']} run" in out for s in whole["index"]["sources"])
    gh, paged = hq.gh, hq.gh_paged

    def private(*args, **kwargs):
        if args[1] == "repos/owner/mapped":
            return {"visibility": "private", "private": True, "default_branch": "main"}
        return gh(*args, **kwargs)

    monkeypatch.setattr(hq, "gh", private)
    monkeypatch.setattr(hq, "gh_paged", lambda path, *fields: [{"login": "someone"}] if path.endswith("/collaborators")
                        else paged(path, *fields))
    code, out, err = run(instance, capsys)
    quality = views.quality(hq, instance)
    assert code == 0 and quality["index"]["runs"] == 2 and quality["scorecard"]["skipped"] == 0
    assert not [n for n in ("project", "mapped", "alpha", "legacy") if n in out + err + json.dumps(quality)]
    assert "Skipped 0 runs" in out and quality["index"]["latest"] == "2026-11-27T10:00:00+00:00"
    edit_meta(instance, "DELETE FROM meta WHERE key != 'skipped'")  # check-1 defect 2: only one total, of every source
    assert scorecard(instance) == 0 and "Skipped" not in (instance / "docs" / "scorecard.md").read_text()
    assert "Skipped" not in run(instance, capsys)[1] and views.quality(hq, instance)["scorecard"]["skipped"] is None
    monkeypatch.setattr(hq, "gh", gh)
    assert "Skipped 1 runs" in run(instance, capsys)[1]
    assert {p: p.read_bytes() for p in two.rglob("*") if p.is_file()} == other


@pytest.mark.parametrize("part, error, kept", [
    ("/compare/", "HTTP 404", True), ("/contents/", "HTTP 404", True),
    ("/compare/", "HTTP 502", False), ("/contents/", "HTTP 502", False), ("/compare/", "HTTP 403", False),
    ("/contents/", "HTTP 429 after HTTP 404", False)])
def test_only_a_gone_diff_leaves_slop_blank(instance, monkeypatch, capsys, part, error, kept):  # noqa: F811 - the fixtures, by name; row 7
    assert index(instance) == 0
    db, gh = files(instance)[0], hq.gh

    def broken(*args, **kwargs):
        if part in args[1]:
            raise hq.HqError(f"gh api failed: {error}")
        return gh(*args, **kwargs)

    monkeypatch.setattr(hq, "gh", broken)
    assert index(instance) == (0 if kept else 1)
    assert state(instance) == ("current" if kept else "outdated") and (files(instance)[0] == db) is not kept
    if kept:
        out = run(instance, capsys)[1]
        assert "- good (GitHub): 2 runs, latest record 2026-11-27 10:00 UTC, 1 run without Slop" in out
    for name in (score_index.DB, score_index.STATUS):  # no index, as in the daily workflow: the live trial read
        (instance / ".hq" / name).unlink()
    if kept:
        assert {r["slug"]: r["slop"] for r in hq.trial_rows(instance)}["#7"] is None
    else:
        with pytest.raises(hq.IndexStop):
            hq.trial_rows(instance)


def test_a_live_trial_read_refuses_malformed_records(instance, scores):  # noqa: F811 - the fixtures, by name; row 7
    assert hq.trial_rows(instance)
    bad_line(instance, scores)
    with pytest.raises(hq.HqError, match="some records could not be read"):
        hq.trial_rows(instance)


@pytest.mark.parametrize("how", ["named", "listed", "no-origin"])
def test_a_foreign_source_stops_the_refresh(instance, tmp_path, capsys, how):  # noqa: F811 - the fixtures, by name; row 8
    assert index(instance) == 0
    db = files(instance)[0]
    foreign = tmp_path / "elsewhere"
    write_run(foreign, "theirs", [step("build")])
    if how != "no-origin":
        git(foreign, "init", "-q")
        git(foreign, "remote", "add", "origin", "https://github.com/else/where")
    listed = instance / ".hq" / "scores-repos.txt"
    if how == "listed":
        listed.write_text(f"owner/good\n{foreign}\n")
    code, out, err = run(instance, capsys, "index", *([] if how == "listed" else [foreign]))
    assert code == 1 and f"{foreign}: " in err and "elsewhere" not in out
    assert files(instance)[0] == db and state(instance) == "outdated"
    assert "elsewhere" not in files(instance)[1].decode() + run(instance, capsys)[1]
    listed.write_text(f"{foreign}\n")
    (instance / ".hq" / "scores.db").unlink()
    assert run(instance, capsys, "--live")[0] == 1 and state(instance) == "unknown"
    with pytest.raises(hq.ForeignSource):
        hq.trial_rows(instance)
    assert run(instance, capsys, foreign)[0] == 0  # a one-off report saves nothing


def test_a_repo_that_left_hq_yml_leaves_every_view(instance, capsys):  # noqa: F811 - the fixtures, by name; row 8
    assert index(instance) == 0 and scorecard(instance) == 0
    path = instance / "hq.yml"
    path.write_text(path.read_text().replace("owner/good, ", ""))
    code, out, _ = run(instance, capsys)
    assert code == 0 and "outdated. Local runs, scores or the repo list changed" in out
    quality = views.quality(hq, instance)
    assert not [n for n in ("good", "#7", "taste") if n in out + json.dumps(quality)] and "alpha" in out
    edit_meta(instance, "DELETE FROM meta WHERE key != 'skipped'")  # an index from before coverage, holding it
    assert "#7" not in run(instance, capsys)[1]
    assert check(instance, capsys)[0] == 1  # the page still has it
    assert index(instance) == 0 and state(instance) == "current"


def test_a_folder_without_hq_yml_works_as_before(scores, tmp_path, monkeypatch, capsys):  # noqa: F811 - the fixtures, by name; row 8
    root = tmp_path / "plain"
    write_run(root, "mine", [step("spec"), step("build"), DONE])
    (root / "routing.yml").write_text("{}")
    (root / "learnings").mkdir()
    monkeypatch.chdir(root)
    code, out, err = run(root, capsys)
    assert code == 0 and "mine" in out and "hint: reading live" in err
    assert run(root, capsys, "index", root, scores)[0] == 0
    code, out, _ = run(root, capsys)
    assert code == 0 and "mine" in out and "alpha" in out
    assert index(root) == 0 and state(root) == "current"
