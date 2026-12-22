"""hq feed and hq queue: one read-only queue across the connected repos, from a fake gh."""
import json
import subprocess

import hq
import pytest
import yaml

TOKEN = "ghp_" + "a1" * 20


def issue(n, title, labels=(), assignees=(), body=""):
    return {"number": n, "title": title, "labels": [{"name": name} for name in labels], "body": body,
            "assignees": [{"login": who} for who in assignees], "user": {"login": "bob"},
            "html_url": f"https://github.com/x/{n}"}


def pull(n, title, author="bob", draft=False, body="", ref="topic", requested=()):
    return {"number": n, "title": title, "draft": draft, "body": body, "state": "open", "labels": [],
            "head": {"ref": ref}, "user": {"login": author}, "assignees": [],
            "requested_reviewers": [{"login": who} for who in requested], "requested_teams": []}


def record(step, at, model="claude-opus-5-5", **extra):
    body = json.dumps(dict(v=1, step=step, at=at, model=model, effort="medium", **extra))
    return f"<!-- jflow:record v1 sha=abc -->\n```json\n{body}\n```"


ISSUES = {
    "org/alpha": [
        issue(1, "Escalated thing", ["hold"], ["solo"]),
        issue(2, "Has a ready PR", ["ready-for-agent"], ["solo"]),
        issue(3, "Ready thing", ["ready-for-agent"]),
        issue(4, "Next third", ["next"], body="Problem: p\n- **Order:** 3\n"),
        issue(5, "Next first", ["next"], body="- **Order:** 1\n"),
        issue(6, "Next unordered", ["next"]),
        issue(7, "Backlog one"),
        issue(8, "Backlog two"),
        issue(9, "In review", ["status:review"], ["teammate"]),
        issue(11, "Running", ["ready-for-agent"]),
        {"number": 20, "title": "a PR as the issues endpoint lists it", "pull_request": {}, "labels": []},
    ],
    "org/beta": [issue(1, f"Next second {TOKEN}", ["next"], body="Order: 2"), issue(2, "Beta backlog")],
}
PULLS = {"org/alpha": [
    pull(20, "Fix it", body="Closes #2"),
    pull(21, "Standalone", author="solo"),
    pull(22, "Draft", author="solo", draft=True),
    pull(23, "Wants teammate", requested=["teammate"]),
    pull(30, "Run 11", draft=True, ref="jflow/11"),
]}
COMMENTS = {"org/alpha": [
    (11, "me", record("spec", "2026-11-28T09:00:00+00:00")),
    (30, "me", record("build", "2026-11-28T10:00:00+00:00")),
    (30, "me", record("check", "2026-11-28T11:00:00+00:00", "gpt-6.2-sol", n=1,
                      rows={"PROVED": 5, "BROKEN": 2}, defects=4, maybes=0)),
    (30, "stranger", record("done", "2026-11-28T12:00:00+00:00")),
]}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """An instance with org/alpha checked out (one open .jflow run, one conductor log) and org/beta not cloned."""
    root = tmp_path / "inst"
    root.mkdir()
    (root / "hq.yml").write_text(yaml.safe_dump({"schema_version": 1, "name": "inst", "gate_label": "hold",
                                                 "gate_column": "Waiting", "repos": ["org/alpha", "org/beta"]}))
    alpha = tmp_path / "alpha"
    subprocess.run(["git", "init", "-q", str(alpha)], check=True)
    (root / ".hq").mkdir()
    (root / ".hq" / "repos.yml").write_text(f"org/alpha: {alpha}\n")
    log = alpha / ".git" / "jflow" / "11" / "conductor.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"v": 1, "step": "conductor", "event": "stop", "at": "2026-11-28T11:05:00+00:00",
                               "exit": 2, "reason": f"Waiting for the human {TOKEN}"}) + "\n")
    run = alpha / ".jflow" / "local-run"
    run.mkdir(parents=True)
    (run / "run.jsonl").write_text("\n".join(json.dumps(r) for r in (
        {"v": 1, "step": "spec", "at": "2026-11-27T09:00:00+00:00", "model": "m", "effort": "high"},
        {"v": 1, "step": "build", "at": "2026-11-27T10:00:00+00:00", "model": "m", "effort": "medium",
         "exit": 1, "error": "tests broke"})) + "\n")
    done = alpha / ".jflow" / "finished"
    done.mkdir()
    (done / "run.jsonl").write_text(json.dumps({"v": 1, "step": "done", "at": "2026-11-26T09:00:00+00:00"}) + "\n")
    calls = []

    def gh_paged(path, *fields):
        parts = path.split("/")
        nwo = "/".join(parts[1:3])
        if len(parts) == 6 and parts[3] == "issues" and parts[5] == "comments":
            num = int(parts[4])
            return [dict(id=i, created_at=f"t{i:03}", body=body, user={"login": who},
                         issue_url=f"https://api.github.com/repos/{nwo}/issues/{n}")
                    for i, (n, who, body) in enumerate(COMMENTS.get(nwo, [])) if n == num]
        if path.endswith("/issues/comments"):
            return [dict(id=i, created_at=f"t{i:03}", body=body, user={"login": who},
                         issue_url=f"https://api.github.com/repos/{nwo}/issues/{n}")
                    for i, (n, who, body) in enumerate(COMMENTS.get(nwo, []))]
        return {"issues": ISSUES, "pulls": PULLS}[parts[3]].get(nwo, [])

    def gh(*args, parse_json=False):
        calls.append(args)
        if args[:2] == ("api", "user"):
            return {"login": "solo"}
        if args[1].endswith("/stranger/permission"):
            raise hq.HqError("gh api failed: Not Found (HTTP 404)")
        return {"permission": "write"}

    monkeypatch.setattr(hq, "gh_paged", gh_paged)
    monkeypatch.setattr(hq, "gh", gh)
    return root, calls


def run_json(root, capsys, *args):
    assert hq.main(["--root", str(root), *args, "--json"]) == 0
    out = capsys.readouterr().out
    assert "ghp_" not in out
    return json.loads(out)


def refs(items):
    return [f"{i['repo'].split('/')[1]}{'#' if i['kind'] == 'issue' else ' PR '}{i['number']}" for i in items]


def test_feed_columns_fold_linked_prs_and_order_next(world, capsys):
    root, _ = world
    feed = run_json(root, capsys, "feed")
    assert feed["columns"] == ["Waiting", "Review", "In Progress", "Ready", "Next"]
    assert [(i["column"], ref) for i, ref in zip(feed["items"], refs(feed["items"]))] == [
        ("Waiting", "alpha#1"), ("Review", "alpha#2"), ("Review", "alpha#9"), ("Review", "alpha PR 21"),
        ("Review", "alpha PR 23"), ("In Progress", "alpha#11"), ("In Progress", "alpha PR 22"),
        ("Ready", "alpha#3"), ("Next", "alpha#5"), ("Next", "beta#1"), ("Next", "alpha#4"), ("Next", "alpha#6")]
    assert next(i for i in feed["items"] if i["number"] == 2)["pulls"] == [20]
    every = run_json(root, capsys, "feed", "--all")
    assert [r for r in refs(every["items"]) if r not in refs(feed["items"])] == ["alpha#7", "alpha#8", "beta#2"]
    assert refs(run_json(root, capsys, "feed", "--repo", "beta")["items"]) == ["beta#1"]


def test_feed_runs_report_stage_seat_counts_and_stops(world, capsys):
    root, _ = world
    feed = run_json(root, capsys, "feed")
    assert next(i for i in feed["items"] if i["number"] == 11)["run"] == {
        "stage": "check", "at": "2026-11-28T11:00:00+00:00", "seat": "gpt-6.2-sol medium",
        "check": {"PROVED": 5, "BROKEN": 2, "defects": 4, "maybes": 0},
        "reason": "conductor stop exit 2: Waiting for the human [redacted]"}
    assert [i["number"] for i in feed["items"] if i["run"]] == [11]
    assert [(r["slug"], r["run"]["stage"], r["run"]["reason"]) for r in feed["local_runs"]] == [
        ("local-run", "build", "build failed: tests broke")]
    assert hq.main(["--root", str(root), "feed"]) == 0
    text = capsys.readouterr().out
    assert "ghp_" not in text and "Local runs\n  org/alpha .jflow/local-run\n" in text
    assert "  org/alpha#2  Has a ready PR · PR #20\n" in text
    assert ("run: check · 2026-11-28T11:00:00+00:00 · gpt-6.2-sol medium · PROVED 5, BROKEN 2, defects 4, maybes 0"
            " · stop: conductor stop exit 2") in text


@pytest.mark.parametrize("args, expected, asks_gh", [
    ([], ["alpha#1", "alpha PR 20", "alpha PR 21"], True),
    (["--person", "@Teammate"], ["alpha#9", "alpha PR 23"], False),
    (["--all"], ["alpha#1", "alpha#9", "alpha PR 20", "alpha PR 21", "alpha PR 23"], False),
    (["--all", "--repo", "alpha"], ["alpha#1", "alpha#9", "alpha PR 20", "alpha PR 21", "alpha PR 23"], False),
    (["--all", "--repo", "org/beta"], [], False),
])
def test_queue_selects_what_waits_on_a_person(world, capsys, args, expected, asks_gh):
    root, calls = world
    assert refs(run_json(root, capsys, "queue", *args)["items"]) == expected
    assert (("api", "user") in calls) == asks_gh


def test_queue_text_and_bad_repo(world, capsys):
    root, _ = world
    assert hq.main(["--root", str(root), "queue"]) == 0
    assert capsys.readouterr().out.startswith("Queue for solo: 3 waiting\n  Waiting    org/alpha#1  Escalated thing\n")
    for cmd in ("feed", "queue"):
        assert hq.main(["--root", str(root), cmd, "--repo", "unknown"]) == 1
        assert capsys.readouterr().err == "hq: unknown repo 'unknown'; connected repos: org/alpha, org/beta\n"


def test_pick_repo_rejects_an_ambiguous_short_name():
    with pytest.raises(hq.HqError, match="ambiguous: a/app, b/app"):
        hq.pick_repo(["a/app", "b/app"], "app")
    assert hq.pick_repo(["a/app", "b/web"], "A/App") == "a/app"


def test_gh_failure_is_one_hq_error(world, capsys, monkeypatch):
    root, _ = world

    def broken(path, *fields):
        raise hq.HqError("gh api -X GET failed: HTTP 502")
    monkeypatch.setattr(hq, "gh_paged", broken)
    assert hq.main(["--root", str(root), "feed"]) == 1
    assert capsys.readouterr().err == "hq: gh api -X GET failed: HTTP 502\n"


@pytest.mark.parametrize("body, top, expected", [
    ("- **Order:** 3\n", 5, 3), ("Order: 03", 5, 3), ("Order: -1", 5, None), ("Order: 0", 5, None), ("Order: 6", 5, None),
    ("Order: 6", 6, 6), ("Order: " + "9" * 5000, 5, None), ("Order: soon", 5, None), ("", 5, None),
])
def test_issue_order_matches_roadmap_range(body, top, expected):
    assert hq.issue_order(body, top) == expected


@pytest.mark.parametrize("value, order", [("0" * 5000 + "1", 1), ("0" * 5000, None)], ids=["zeros-then-1", "zeros"])
def test_feed_lists_every_issue_past_an_order_with_thousands_of_zeros(world, capsys, monkeypatch, value, order):
    root, _ = world
    before = run_json(root, capsys, "feed")["items"]
    monkeypatch.setitem(ISSUES, "org/beta", [issue(1, "Zeros", ["next"], body=f"Order: {value}"), *ISSUES["org/beta"][1:]])
    items = run_json(root, capsys, "feed")["items"]
    assert sorted(refs(items)) == sorted(refs(before))
    assert next(i for i in items if i["repo"] == "org/beta")["order"] == order


def step(name, at, **extra):
    return {"step": name, "at": f"2026-11-28T{at}:00+00:00", "model": "m", "effort": "medium", **extra}


@pytest.mark.parametrize("records, expected", [
    ([step("spec", "09"), step("done", "10")], None),
    ([step("spec", "09"), step("done", "10"), step("spec", "11"), step("build", "12")], ["spec", "build"]),
    ([step("conductor", "09", event="stop", exit=2)], ["conductor"]),
    ([step("build", "12"), step("spec", "09")], ["spec", "build"]),
    ([], None),
])
def test_current_run_starts_again_after_a_respec(records, expected):
    run = hq.current_run(records)
    assert (run and [r["step"] for r in run]) == expected


def test_run_state_takes_a_newer_conductor_start_as_the_stage():
    run = hq.run_state([step("check", "11", rows={"PROVED": 1}),
                        step("conductor", "12", event="start", **{"for": "fix"}, model="current", effort="high")])
    assert (run["stage"], run["at"], run["seat"], run["check"]) == ("fix", "2026-11-28T12:00+00:00", "current high",
                                                                     {"PROVED": 1})


def test_feed_skips_repo_history_and_zero_comment_issues(world, capsys, monkeypatch):
    root, _ = world
    seen = []

    def gh_paged(path, *fields):
        seen.append((path, fields))
        if path == "repos/org/alpha/issues":
            return [dict(issue(1, "Quiet", ["ready-for-agent"]), comments=0),
                    dict(issue(11, "Active", ["ready-for-agent"]), comments=1),
                    {"number": 30, "title": "Run 11", "pull_request": {}, "comments": 1, "labels": []}]
        if path == "repos/org/alpha/pulls":
            return [pull(30, "Run 11", draft=True, ref="jflow/11")]
        if path == "repos/org/alpha/issues/11/comments":
            return [dict(id=1, created_at="t001", body=record("spec", "2026-11-28T09:00:00+00:00"),
                         user={"login": "me"})]
        if path == "repos/org/alpha/issues/30/comments":
            return [dict(id=2, created_at="t002", body=record("build", "2026-11-28T10:00:00+00:00"),
                         user={"login": "me"})]
        return []

    monkeypatch.setattr(hq, "gh_paged", gh_paged)
    feed = run_json(root, capsys, "feed", "--repo", "alpha")
    assert next(i for i in feed["items"] if i["number"] == 11)["run"]["stage"] == "build"
    paths = [p for p, _ in seen]
    assert "repos/org/alpha/issues/comments" not in paths
    assert "repos/org/alpha/issues/1/comments" not in paths
    assert not any(p == "repos/org/alpha/pulls" and "state=all" in f for p, f in seen)
    assert set(paths) == {"repos/org/alpha/issues", "repos/org/alpha/pulls",
                          "repos/org/alpha/issues/11/comments", "repos/org/alpha/issues/30/comments"}
