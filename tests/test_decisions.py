"""The decision log: hq gate, hq decisions sync and hq check all on scores/decisions.jsonl (#86)."""
import json
import subprocess

import hq
import pytest

TOKEN = "ghp_" + "A1" * 18
NOTES = 'Some note\nYes: gate · "approved live step" · 2026-12-01\nChecks allowed: 4 · "option A" · 2026-12-02\n'
SPEC = "# demo\n\n## Accepted\n- Row 3 · 254 of 300 · \"fine for now\" · 2026-12-03 · abc\n"


@pytest.fixture
def inst(tmp_path, monkeypatch):
    root = tmp_path / "inst"
    hq.init_instance(root)
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(root), "remote", "add", "origin", "git@github.com:org/inst.git"], check=True)
    monkeypatch.setattr(hq, "gh", lambda *a, parse_json=False: {"visibility": "public", "private": False})
    monkeypatch.delenv("HQ_ROOT", raising=False)
    monkeypatch.chdir(root)
    return root


def checkout(tmp_path):
    repo = tmp_path / "demo"
    (repo / ".jflow" / "demo").mkdir(parents=True)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "git@github.com:org/demo.git"], check=True)
    (repo / ".jflow" / "demo" / "notes.md").write_text(NOTES)
    (repo / ".jflow" / "demo" / "spec.md").write_text(SPEC)
    return repo


def gate(tmp_path, body, *extra):
    (tmp_path / "body.md").write_text(body)
    return hq.main(["gate", "--event", "comment", "--actor", "owner", "--owner", "owner", "--labels", "needs-human",
                    "--repo", "org/demo", "--number", "7", "--body-file", str(tmp_path / "body.md"), *extra])


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_gate_bare_reject_is_refused_and_bare_approve_logs(inst, tmp_path, capsys):  # row 2
    log = tmp_path / "decisions.jsonl"
    assert gate(tmp_path, "/reject", "--log", str(log)) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["action"] == "refuse" and r["add"] == r["remove"] == [] and "reason" in r["reply"]
    assert not log.exists()
    assert gate(tmp_path, "/approve", "--log", str(log)) == 0
    assert json.loads(capsys.readouterr().out)["remove"] == ["needs-human"]
    [record] = lines(log)
    assert record["decision"] == "approve" and record["reason"] == "" and record["repo"] == "org/demo"


def test_every_source_writes_a_valid_line_with_its_reason(inst, tmp_path, monkeypatch, capsys):  # row 1
    log = inst / "scores" / "decisions.jsonl"
    assert gate(tmp_path, "/approve ship it", "--log", str(log)) == 0
    assert gate(tmp_path, "/reject too risky", "--log", str(log)) == 0
    assert hq.main(["decisions", "sync", str(checkout(tmp_path))]) == 0
    records = lines(log)
    assert [r["reason"] for r in records] == ["ship it", "too risky", "approved live step", "option A", "fine for now"]
    assert [r["kind"] for r in records[2:]] == ["wait-point", "wait-point", "accepted"]
    assert all(list(r) == list(hq.DECISION_FIELDS) and r["v"] == 1 for r in records)
    assert hq.check_decisions(inst) == []


def test_sync_is_idempotent_and_dry_run_writes_nothing(inst, tmp_path, capsys):  # row 4
    repo = checkout(tmp_path)
    assert hq.main(["decisions", "sync", "--dry-run", str(repo)]) == 0
    assert "would add org/demo .jflow/demo/notes.md Yes: gate" in capsys.readouterr().out
    assert not (inst / "scores").exists()
    assert hq.main(["decisions", "sync", str(repo)]) == 0
    assert hq.main(["decisions", "sync", str(repo)]) == 0
    assert "added 0 decisions; 3 already logged" in capsys.readouterr().out
    assert len(lines(inst / hq.DECISIONS_LOG)) == 3


def comment(cid, number, login, body, at):
    return {"id": cid, "issue_url": f"https://api.github.com/repos/org/demo/issues/{number}",
            "user": {"login": login}, "body": body, "created_at": at, "html_url": f"https://x/{cid}"}


def test_github_sync_takes_only_applied_owner_gate_comments(monkeypatch):  # row 4
    bot = "github-actions[bot]"
    comments = [
        comment(1, 2, "org", "/approve gate test", "2026-01-01T00:00:00Z"),
        comment(2, 2, bot, "Approved by @org: gate test.", "2026-01-01T00:00:01Z"),
        comment(3, 2, "stranger", "/approve ok", "2026-01-01T00:00:02Z"),
        comment(4, 2, bot, "Only @org can `/approve`. Nothing changed.", "2026-01-01T00:00:03Z"),
        comment(5, 3, "org", "/approve too late", "2026-01-01T00:00:04Z"),
        comment(6, 3, bot, "There's no `needs-human` label here, so there's nothing to approve.", "2026-01-01T00:00:05Z"),
        comment(7, 2, "org", "/reject", "2026-01-01T00:00:06Z"),
        comment(8, 2, "org", "/reject test only", "2026-01-01T00:00:07Z"),
        comment(9, 112, "org", '<!-- jflow:notes v1 -->\nYes: approach · "go" · 2026-11-01\nother', "2026-01-02T00:00:00Z"),
        comment(10, 112, "stranger", '<!-- jflow:notes v1 -->\nYes: gate · "mine" · 2026-11-01', "2026-01-02T00:00:01Z"),
        # check-1 defect 3: two quick approvals; the gate approved the first and refused the second
        comment(12, 5, "org", "/approve first", "2026-01-03T00:00:00Z"),
        comment(13, 5, "org", "/approve second", "2026-01-03T00:00:01Z"),
        comment(14, 5, bot, "Approved by @org: first.", "2026-01-03T00:00:02Z"),
        comment(15, 5, bot, "There's no `needs-human` label here, so there's nothing to approve.", "2026-01-03T00:00:03Z"),
        # check-2 defect 1: an old approval the gate never answered, then a refused one
        comment(16, 6, "org", "/approve old", "2026-01-04T00:00:00Z"),
        comment(17, 6, "org", "/approve refused", "2026-01-04T00:00:01Z"),
        comment(18, 6, bot, "There's no `needs-human` label here, so there's nothing to approve.", "2026-01-04T00:00:02Z"),
        comment(11, 86, "org", '<!-- jflow:accepted v1 -->\n- Defect 1 · edge · "fine" · 2026-11-02 · abc',
                "2026-01-02T00:00:02Z"),
    ]
    monkeypatch.setattr(hq, "gh_paged", lambda *a: comments)

    def gh(*args, **kw):
        if args[1].endswith("/stranger/permission"):
            raise hq.HqError("gh: Not Found (HTTP 404)")
        return {"permission": "admin"}
    monkeypatch.setattr(hq, "gh", gh)
    got = [(r["target"], r["kind"], r["decision"], r["reason"]) for r in hq.github_decisions("org/demo")]
    assert got == [("#2", "gate", "approve", "gate test"), ("#2", "gate", "reject", "test only"),
                   ("#112", "wait-point", "approve", "go"), ("#86", "accepted", "accept", "fine"), ("#5", "gate", "approve", "first"),
                   ("#6", "gate", "approve", "old")]


def test_partial_sync_failure_keeps_healthy_targets(inst, tmp_path, capsys):  # row 7
    assert hq.main(["decisions", "sync", str(checkout(tmp_path)), str(tmp_path / "missing")]) == 1
    assert "warning:" in capsys.readouterr().err and len(lines(inst / hq.DECISIONS_LOG)) == 3


def test_secrets_are_redacted_and_check_all_rejects_bad_lines(inst, tmp_path, capsys):  # row 5
    log = inst / hq.DECISIONS_LOG
    assert gate(tmp_path, f"/reject leaked {TOKEN}", "--log", str(log)) == 0
    assert TOKEN not in log.read_text() and "[redacted]" in log.read_text()
    assert hq.main(["check", "all"]) == 0
    with log.open("a") as f:
        f.write(json.dumps({**lines(log)[0], "reason": TOKEN}) + "\n{not json\n")
    capsys.readouterr()
    assert hq.main(["check", "all"]) == 1
    out = capsys.readouterr()
    assert "decisions.jsonl:2: looks like it contains a secret" in out.out
    assert "decisions.jsonl:3: not valid JSON" in out.out and TOKEN not in out.out + out.err


def test_judge_scores_skip_the_decision_log(inst, tmp_path, capsys):  # row 6
    assert gate(tmp_path, "/approve ok", "--log", str(inst / hq.DECISIONS_LOG)) == 0
    assert list(hq.judge_rows(inst)) == [] and "decisions" not in capsys.readouterr().err


def test_decisions_sync_logs_every_named_owner_and_old_replies(inst, monkeypatch):  # #75 row 6
    (inst / "hq.yml").write_text((inst / "hq.yml").read_text() + "owners: [alice, bob]\n")
    bot = "github-actions[bot]"
    comments = [
        comment(1, 10, "bob", "/approve ship it", "2026-01-01T00:00:00Z"),
        comment(2, 10, bot, "Approved by @bob: ship it. The gated action may run now.", "2026-01-01T00:00:01Z"),
        comment(3, 11, "carol", "/approve me too", "2026-01-01T00:00:02Z"),
        comment(4, 11, bot, "Only @alice or @bob can `/approve`. Nothing changed.", "2026-01-01T00:00:03Z"),
        comment(5, 12, "alice", "/approve legacy", "2026-01-01T00:00:04Z"),
        comment(6, 12, bot, "Approved by @alice: legacy.", "2026-01-01T00:00:05Z"),
    ]
    monkeypatch.setattr(hq, "gh_paged", lambda *a: comments)
    assert hq.main(["decisions", "sync", "alice/demo"]) == 0
    records = lines(inst / hq.DECISIONS_LOG)
    assert [(r["actor"], r["target"], r["decision"], r["reason"]) for r in records] == [
        ("bob", "#10", "approve", "ship it"),
        ("alice", "#12", "approve", "legacy"),
    ]
