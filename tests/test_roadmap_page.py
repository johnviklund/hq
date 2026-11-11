import html
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "cli"))
pytest.importorskip("markdown")
import roadmap_page  # noqa: E402

PLAN = (REPO / roadmap_page.SRC).read_text(encoding="utf-8")
ROAD = (REPO / roadmap_page.ROADMAP).read_text(encoding="utf-8")


def text_of(page):
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", " ", body)))


def test_the_real_plan_builds_with_every_section_item_and_anchor():
    page, warnings = roadmap_page.build(PLAN, "abc1234", "2026-11-08", ROAD)
    assert warnings == []
    text = text_of(page)
    for title in re.findall(r"^## (.+)$", PLAN, flags=re.M):
        assert re.sub(r"\s+", "", title.split(":")[0]) in text, title
    items = re.findall(r"^### (\S+) · ", ROAD, flags=re.M)
    assert page.count('<li class="item"') == len(items) > 0
    for slug in items:
        assert f'id="item-{slug}"' in page, slug
    ids = set(re.findall(r'id="([^"]+)"', page))
    assert {a for a in re.findall(r'href="#([^"]+)"', page)} <= ids
    assert "abc1234" in page


def test_a_new_section_is_kept_under_background_with_a_warning():
    page, warnings = roadmap_page.build(PLAN + "\n## Something new\n\nA paragraph nobody grouped.\n", "abc1234", "d", ROAD)
    assert warnings == ["section 'Something new' is not in a group; shown under Background"]
    assert "A paragraph nobody grouped." in page


def test_a_plan_without_a_roadmap_fails():
    with pytest.raises(ValueError, match="Roadmap"):
        roadmap_page.build(PLAN.replace("\n## Roadmap\n", "\n## Plan\n"), "abc1234", "d", ROAD)


def test_next_up_and_messages_come_from_the_roadmap():
    page, _ = roadmap_page.build(PLAN, "abc1234", "d", ROAD)
    next_up = re.findall(r"^\d+\. (\S+) · ", ROAD.split("## Next up", 1)[1].split("\n## ", 1)[0], flags=re.M)
    assert next_up
    for slug in next_up:
        assert page.count(f'href="#item-{slug}"') >= 2, slug  # the overview card and the roadmap list
    assert html.escape(f"jflow spec spec-why: roadmap item spec-why in {roadmap_page.ROADMAP_URL}") in page


def test_a_blocked_item_has_no_copy_button():
    road = ROAD.replace("### spec-why · ", "### spec-why · ", 1).replace(
        "### spec-why · jflow spec starts from the why · new\nStatus: open",
        "### spec-why · jflow spec starts from the why · new\nStatus: blocked: waits for a test", 1)
    page, _ = roadmap_page.build(PLAN, "abc1234", "d", road)
    assert "roadmap item spec-why in" not in page
    assert 'data-status="blocked"' in page
