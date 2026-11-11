import html
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "cli"))
pytest.importorskip("markdown")
import roadmap_page  # noqa: E402

PRODUCT = (REPO / roadmap_page.PRODUCT).read_text(encoding="utf-8")
DESIGN = (REPO / roadmap_page.DESIGN).read_text(encoding="utf-8")
ROAD = (REPO / roadmap_page.ROADMAP).read_text(encoding="utf-8")


def text_of(page):
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", " ", body)))


def build(product=PRODUCT, design=DESIGN, road=ROAD):
    return roadmap_page.build(product, design, road, "abc1234", "2026-11-11")


def test_the_real_docs_build_with_every_section_item_and_anchor():
    page, warnings = build()
    assert warnings == []
    text = text_of(page)
    for doc in (PRODUCT, DESIGN):
        for title in re.findall(r"^## (.+)$", doc, flags=re.M):
            assert re.sub(r"\s+", "", title) in text, title
    items = re.findall(r"^### (\S+) · ", ROAD, flags=re.M)
    assert page.count('<li class="item"') == len(items) > 0
    for slug in items:
        assert f'id="item-{slug}"' in page, slug
    ids = set(re.findall(r'id="([^"]+)"', page))
    assert {a for a in re.findall(r'href="#([^"]+)"', page)} <= ids
    assert "abc1234" in page and "hq: the software factory" in page


def test_next_up_and_messages_come_from_the_roadmap():
    page, _ = build()
    next_up = re.findall(r"^\d+\. (\S+) · ", ROAD.split("## Next up", 1)[1].split("\n## ", 1)[0], flags=re.M)
    assert next_up
    for slug in next_up:
        assert page.count(f'href="#item-{slug}"') >= 2, slug  # the overview card and the roadmap list
    assert html.escape(f"jflow spec spec-why: roadmap item spec-why in {roadmap_page.ROADMAP_URL}") in page


def test_a_blocked_item_has_no_copy_button():
    road, n = re.subn(r"(^### spec-why · .*\n)Status: open", r"\1Status: blocked: waits for a test", ROAD, flags=re.M)
    assert n == 1
    page, _ = build(road=road)
    assert "roadmap item spec-why in" not in page
    assert 'data-status="blocked"' in page


def test_a_product_without_the_desired_state_fails():
    with pytest.raises(ValueError, match="The desired state"):
        build(product=PRODUCT.replace("## The desired state", "## Goals"))
