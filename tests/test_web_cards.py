"""hq web: A2UI v1.0 cards for conductor's stops (#160)."""
import json
import os
import sys
from pathlib import Path

import pytest
from test_web import finished, web  # noqa: F401 - web is a pytest fixture, used by name

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cli"))
from hq_web import cards

BASIC = {"Text", "Image", "Icon", "Video", "AudioPlayer", "Row", "Column", "List", "Card", "Tabs", "Modal", "Divider",
         "Button", "TextField", "CheckBox", "ChoicePicker", "Slider", "DateTimeInput"}
APPROVE = "To approve, rerun with --answer yes; conductor then posts a Yes: {} line to the pull request on GitHub."
ANSWER = "To answer, rerun with --answer TEXT; conductor then sends it to the builder session."


def stop(headline, options, point=None, details=()):
    lines = [f"The human decides: ⏸️ {headline}."] + ([""] + [f"- {d}" for d in details] if details else [])
    for i, (label, say) in enumerate(options):
        lines += ["", ("**➡️ " if i == 0 else "**") + f"{chr(65 + i)}. {label}**" + " (recommended)" * (i == 0)
                  + f": {say}"]
    letters = [chr(65 + i) for i in range(len(options))]
    lines += ["", f"Reply {', '.join(letters[:-1])} or {letters[-1]}.", APPROVE.format(point) if point else ANSWER]
    return "\n".join(lines)


TWO = [("Yes", "go on."), ("No", "stop.")]
STOPS = [  # conductor's stop text for each of the 9 stops, as jflow next and conductor word them
    ("approach", stop("Approve the approach in notes.md for Ask first: a new dependency", TWO, "approach"), True),
    ("gate", stop("Run the live gate, deploy to prod, or not", TWO, "gate"), True),
    ("done", stop("Answer these before done", TWO, "done", ["Human checks: look at it"]), True),
    ("edits", stop("Approve the proposed edits", TWO, "edits", ["DESIGN.md: add a line"]), True),
    ("carried", stop("Check-2: defect 1 carried unchanged across two checks", TWO), False),
    ("blocked", stop("Check-1 could not prove 1 row, and no fix can", TWO, None, ["Row 3, BLOCKED: needs a key"]),
     False),
    ("edge", stop("Check-1: every open defect is [edge]: defect 2", TWO), False),
    ("cap", stop("3 checks used of 3 and fix is next", [*TWO, ("Step back", "rethink.")]), False),
]


@pytest.mark.parametrize("kind,text,point", STOPS)
def test_each_stop_becomes_its_card(kind, text, point):
    c = cards.card(2, text)
    assert (c["kind"], c["wait_point"], c["state"]) == (kind, point, "waiting")
    assert [o["letter"] for o in c["options"]] == ["A", "B", "C"][:len(c["options"])] and c["options"][0]["label"]
    rejected = cards.card(2, "Not approved: the answer was not yes, so nothing was recorded. " + text)
    assert rejected["kind"] == kind and rejected["rejected"]


def test_missing_spec_finished_and_failed_stops():
    spec = cards.card(2, "Write the spec first: jflow spec #12. no spec.md, or it is not ready.")
    assert (spec["kind"], spec["command"], spec["state"]) == ("spec", "jflow spec #12", "readonly")
    assert cards.card(0, "Nothing next: spec.md says Status: done.")["kind"] == "results"
    assert cards.card(1, "jflow.py next failed") is None


def components(msgs):
    assert all(m["version"] == "1.0" and len(m) == 2 for m in msgs)
    assert msgs[0]["createSurface"]["catalogId"] == cards.CATALOG
    comps = {c["id"]: c for c in msgs[1]["updateComponents"]["components"]}
    assert len(comps) == len(msgs[1]["updateComponents"]["components"]) and "root" in comps
    for c in comps.values():
        assert c["component"] in BASIC and c["id"].isidentifier(), c  # A2UI v1.0 ids are UAX #31 identifiers
        refs = c.get("children", []) + [c[k] for k in ("child",) if k in c]
        assert all(r in comps for r in refs), c
    return comps


@pytest.mark.parametrize("text,code", [(s[1], 2) for s in STOPS] + [
    ("Write the spec first: jflow spec #1. why.", 2), ("Nothing next: done.", 0)])
def test_messages_use_the_basic_catalog_only(text, code):
    c = {"id": "card_x", **cards.card(code, text), **cards.combine(SPEC, [RECEIPT])}
    comps = components(cards.messages("card_x", c))
    buttons = [x for x in comps.values() if x["component"] == "Button"]
    assert bool(buttons) == (c["state"] == "waiting")
    for b in buttons:
        assert b["action"]["event"]["context"]["reason"] == {"@path": "/reason"}
    assert "row_2" in comps and "BROKEN" in comps["row_2"]["text"] and "defects_0" in comps
    c["state"] = "answered"
    assert not [x for x in components(cards.messages("card_x", c)).values() if x["component"] in ("Button", "TextField")]


SPEC = """# demo
Status: ready

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | the page loads | browser | open it | 200 | new | red |
| 2 | the card answers | browser | click | resumes | new | red |

## Human checks
- none
"""
RECEIPT = """# check-2 @ abc · m
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `curl` → 200 |
| 2 | BROKEN | defect 1 |

## Defects
- 1. [use] cards.py: blank reason → sends → should refuse. Evidence: run

## Maybes
- none
"""


def test_details_from_local_jflow_files(tmp_path):
    run = tmp_path / ".jflow" / "demo"
    (run / "receipts").mkdir(parents=True)
    (run / "spec.md").write_text(SPEC.replace("Status: ready", "Status: done"))  # a finished run keeps its card
    (run / "receipts" / "check-1.md").write_text(RECEIPT.replace("check-2", "check-1").replace("BROKEN", "PROVED"))
    (run / "receipts" / "check-2.md").write_text(RECEIPT)
    d = cards.details("org/demo", 1, tmp_path)
    assert d["check"] == "check-2" and [(r["n"], r["verdict"]) for r in d["rows"]] == [(1, "PROVED"), (2, "BROKEN")]
    assert d["defects"][0].startswith("1. [use]") and d["maybes"] == []


def test_details_from_github_comments(tmp_path, monkeypatch):
    page2 = [{"body": f"<!-- jflow:receipt v1 n={n} -->\n" + RECEIPT.replace("check-2", f"check-{n}"),
              "user": {"login": "me"}} for n in range(3, 102)]  # check-101 is on the second page
    replies = {
        "repos/org/demo/issues/5/comments?per_page=100": [
            {"body": "<!-- jflow:spec v1 -->\n" + SPEC, "user": {"login": "me"}},
            {"body": "<!-- jflow:spec v1 -->\n# forged", "user": {"login": "stranger"}}],
        "repos/org/demo/pulls?head=org:jflow/5&state=all&per_page=10": [{"number": 6}],
        "repos/org/demo/issues/6/comments?per_page=100": [
            {"body": "<!-- jflow:receipt v1 sha=abc n=2 -->\n" + RECEIPT, "user": {"login": "me"}}],
        "repos/org/demo/collaborators/me/permission": {"permission": "write"},
        "repos/org/demo/collaborators/stranger/permission": {"permission": "read"},
    }

    def gh(*args):
        if args[1] == "--paginate":
            return [replies[args[3]], page2 if args[3].startswith("repos/org/demo/issues/6/") else []]
        return replies[args[1]]
    monkeypatch.setattr(cards, "gh", gh)
    d = cards.details("org/demo", 5, tmp_path / "missing")
    assert [r["verdict"] for r in d["rows"]] == ["PROVED", "BROKEN"] and d["check"] == "check-101"
    assert d["defects"][0].startswith("1. [use]")


def test_offline_github_leaves_the_card_from_stop_text(tmp_path, monkeypatch):
    offline_bin = tmp_path / "offline-bin"
    offline_bin.mkdir()
    (offline_bin / "gh").write_text("#!/bin/sh\necho 'gh: offline stub' >&2\nexit 1\n")
    (offline_bin / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{offline_bin}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("GH_HOST", raising=False)
    monkeypatch.setenv("GH_TOKEN", "")
    assert cards.details("org/demo", 5, tmp_path) is None


def snapshots(evs):
    return [e for e in evs if e["type"] == "ACTIVITY_SNAPSHOT"]


def in_runs(evs):
    """AG-UI's verifier ends the stream on any event between RUN_FINISHED and the next RUN_STARTED."""
    running = False
    for e in evs:
        assert running or e["type"] == "RUN_STARTED", e["type"]
        running = e["type"] not in ("RUN_FINISHED", "RUN_ERROR")
    return True


def enriched(evs):
    return finished(2)(evs) and any("row_2" in json.dumps(e) for e in snapshots(evs))


def test_cards_stream_settle_and_survive_a_restart(web):  # noqa: F811 - the fixture, by name
    web.start()
    web.call("POST", "/api/threads", {"target": "org/demo#21"})
    evs = web.events("org/demo#21", finished(1))
    [card] = snapshots(evs)
    assert card["activityType"] == "a2ui-surface" and card["content"]["state"] == "waiting"
    assert card["content"]["kind"] == "approach"
    comps = components(card["content"]["messages"])
    assert [c["action"]["event"]["context"]["approve"] for c in comps.values() if c["component"] == "Button"] == \
        [True, False]

    worktree = web.root.parent.parent / "state" / "hq" / "worktrees" / "org" / "demo" / "21"
    (worktree / ".jflow" / "demo" / "receipts").mkdir(parents=True)
    (worktree / ".jflow" / "demo" / "spec.md").write_text(SPEC)
    (worktree / ".jflow" / "demo" / "receipts" / "check-2.md").write_text(RECEIPT)
    assert web.call("POST", "/api/threads/org/demo/21/answer", {"answer": "yes"})[0] == 202
    evs = web.events("org/demo#21", enriched)
    assert in_runs(evs)
    settled = [e for e in snapshots(evs) if e["messageId"] == card["messageId"]][-1]
    assert settled["content"]["state"] == "answered"
    assert "Answered: yes" in json.dumps(settled["content"]["messages"])
    web.stop()
    web.start()
    evs = web.events("org/demo#21", enriched)
    assert in_runs(evs)
    last = {e["messageId"]: e["content"] for e in snapshots(evs)}
    first, results = list(last.values())
    assert first["state"] == "answered" and results["state"] == "readonly" and results["kind"] == "results"
    comps = components(results["messages"])
    assert "BROKEN" in comps["row_2"]["text"] and not any(c["component"] == "Button" for c in comps.values())
