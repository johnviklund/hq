import html
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "cli"))
pytest.importorskip("markdown")
import roadmap_page  # noqa: E402 - imported after sys.path points at cli/ and markdown is known to be installed

PRODUCT = (REPO / roadmap_page.PRODUCT).read_text(encoding="utf-8")
DESIGN = (REPO / roadmap_page.DESIGN).read_text(encoding="utf-8")


def issue(n, run="jflow · hq", status="open", labels=(), after="none"):
    body = (f"- **Status:** {status}\n- **Problem:** item {n} is\n  missing.\n- **Run:** {run}\n"
            f"- **After:** {after}\n")
    return {"number": n, "title": f"item-{n}: outcome {n}", "labels": sorted(labels), "body": body}


ISSUES = [issue(3, labels=["next"]), issue(1, after="item-3 (#3), other-repo-thing"), issue(2, run="conductor · hq")]


def text_of(page):
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", " ", body)))


def build(product=PRODUCT, design=DESIGN, issues=ISSUES):
    return roadmap_page.build(product, design, issues, "abc1234", "2026-11-11")


def test_the_real_docs_build_with_every_section_issue_and_anchor():
    page, warnings = build()
    assert warnings == []
    text = text_of(page)
    for doc in (PRODUCT, DESIGN):
        for title in re.findall(r"^## (.+)$", doc, flags=re.M):
            assert re.sub(r"\s+", "", title) in text, title
    assert re.findall(r'<li class="item" id="item-(\d+)"', page) == ["3", "1", "2"]
    ids = set(re.findall(r'id="([^"]+)"', page))
    assert {a for a in re.findall(r'href="#([^"]+)"', page)} <= ids
    assert 'href="#item-3">item-3 (#3)</a>' in page and '<code class="dep">other-repo-thing</code>' in page
    assert "abc1234" in page and roadmap_page.digest(ISSUES) in page and "projects/4" in page
    assert "item1ismissing." in text


@pytest.mark.parametrize("run, status, msg", [
    ("jflow · hq", "open", "jflow spec #7"),
    ("plain · hq", "open", "jflow spec #7"),
    ("conductor · hq", "open", "conductor #7"),
    ("eval issue · hq", "open", None),
    ("jflow · hq", "blocked: waits for a test", "jflow spec #7"),
])
def test_the_copy_button_starts_the_issue(run, status, msg):
    page, _ = build(issues=[issue(7, run=run, status=status)])
    assert re.findall(r'data-msg="([^"]*)"', page) == ([msg] if msg else [])


def test_a_field_that_starts_on_the_next_line_keeps_its_list():
    it = dict(issue(7), body="- **Solved when:**\n  - one thing\n  - another\n- **Budget:** small\n")
    page, _ = build(issues=[it])
    assert re.search(r"Solved when</span>\s*<ul>\s*<li>one thing</li>\s*<li>another</li>", page)


def test_raw_html_in_an_issue_is_escaped_but_code_spans_stay():
    it = dict(issue(7, status="<b>x</b>: y"), title='item-7: <img src=x onerror="alert(1)"> and `<tag>`')
    page, _ = build(issues=[it])
    assert "<img" not in page and "<b>x" not in page and "<code>&lt;tag&gt;</code>" in page


def test_a_product_without_the_desired_state_fails():
    with pytest.raises(ValueError, match="The desired state"):
        build(product=PRODUCT.replace("## The desired state", "## Goals"))


def gh(monkeypatch, returncode=0, stdout="[]", stderr=""):
    monkeypatch.setattr(roadmap_page.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, returncode, stdout, stderr))


def test_fetch_skips_ideas_and_learning_and_puts_next_first(monkeypatch):
    raw = [dict(issue(n, labels=lab), labels=[{"name": x} for x in lab])
           for n, lab in ((9, ["p3"]), (8, ["stage:idea"]), (7, ["learning"]), (6, ["next"]), (5, []))]
    gh(monkeypatch, stdout=json.dumps(raw))
    assert [i["number"] for i in roadmap_page.fetch_issues()] == [6, 5, 9]


def test_a_gh_failure_stops_build_before_the_page_is_written(monkeypatch, tmp_path):
    out = tmp_path / "page.html"
    out.write_text("marker", encoding="utf-8")
    monkeypatch.setattr(roadmap_page, "OUT", out)
    gh(monkeypatch, returncode=4, stderr="To get started with GitHub CLI, please run:  gh auth login\nmore")
    monkeypatch.setattr(roadmap_page, "plan_commit", lambda: ("abc1234", "2026-11-11"))
    with pytest.raises(SystemExit, match=r"^error: gh could not list hq's issues \(To get started.*login\)"):
        roadmap_page.main(["build"])
    assert out.read_text(encoding="utf-8") == "marker"


def test_status_goes_stale_when_an_issue_changes(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(roadmap_page, "OUT", tmp_path / "roadmap.html")
    monkeypatch.setattr(roadmap_page, "plan_commit", lambda: ("abc1234", "2026-11-11"))
    issues = [issue(1)]
    monkeypatch.setattr(roadmap_page, "fetch_issues", lambda: issues)
    assert roadmap_page.main(["status"]) == 1
    (tmp_path / "roadmap.html").write_text(roadmap_page.build(PRODUCT, DESIGN, issues, "abc1234", "2026-11-11")[0],
                                           encoding="utf-8")
    assert roadmap_page.main(["status"]) == 0
    issues[0] = issue(1, labels=["p3"])
    assert roadmap_page.main(["status"]) == 1
    assert "stale" in capsys.readouterr().out
