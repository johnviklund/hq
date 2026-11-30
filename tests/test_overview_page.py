import html
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "cli"))
pytest.importorskip("markdown")
import overview_page  # noqa: E402 - imported after sys.path points at cli/ and markdown is known to be installed

PRODUCT = (REPO / overview_page.PRODUCT).read_text(encoding="utf-8")
DESIGN = (REPO / overview_page.DESIGN).read_text(encoding="utf-8")


def text_of(page):
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", " ", body)))


def build(product=PRODUCT, design=DESIGN):
    return overview_page.build(product, design, "abc1234", "2026-11-11")


def test_the_real_docs_build_with_every_section_and_anchor():
    page, warnings = build()
    assert warnings == []
    text = text_of(page)
    for doc in (PRODUCT, DESIGN):
        for title in re.findall(r"^## (.+)$", doc, flags=re.M):
            assert re.sub(r"\s+", "", title) in text, title
    ids = set(re.findall(r'id="([^"]+)"', page))
    assert {a for a in re.findall(r'href="#([^"]+)"', page)} <= ids
    assert "abc1234" in page


def test_the_page_has_no_roadmap_section():
    page, _ = build()
    assert 'id="roadmap"' not in page and 'class="item"' not in page and "Next up" not in page
    assert "projects/4" not in page and "Copy message" not in page


def test_links_to_the_two_docs_stay_on_the_page():
    page, _ = build(product="# T\n\nSee [DESIGN.md](DESIGN.md) and [the log](DECISIONS.md).\n\n## The desired state\n\nx\n",
                    design="# D\n\nBack to [PRODUCT.md](PRODUCT.md).\n\n## One\n\ny\n")
    assert 'href="#design"' in page and 'href="#product"' in page
    assert f'href="{overview_page.BLOB}DECISIONS.md"' in page


def test_a_product_without_the_desired_state_fails():
    with pytest.raises(ValueError, match="The desired state"):
        build(product=PRODUCT.replace("## The desired state", "## Goals"))


def test_status_follows_the_docs_commit_only(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(overview_page, "OUT", tmp_path / "overview.html")
    monkeypatch.setattr(overview_page, "plan_commit", lambda: ("abc1234", "2026-11-11"))
    assert overview_page.main(["status"]) == 1
    (tmp_path / "overview.html").write_text(build()[0], encoding="utf-8")
    assert overview_page.main(["status"]) == 0
    monkeypatch.setattr(overview_page, "plan_commit", lambda: ("def5678", "2026-11-12"))
    assert overview_page.main(["status"]) == 1
    assert "stale: the steering docs are at def5678, the page was last built from abc1234" in capsys.readouterr().out
