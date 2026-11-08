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


def text_of(page):
    body = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", " ", body)))


def test_the_real_plan_builds_with_every_section_item_and_anchor():
    page, warnings = roadmap_page.build(PLAN, "abc1234", "2026-11-08")
    assert warnings == []
    text = text_of(page)
    for title in re.findall(r"^## (.+)$", PLAN, flags=re.M):
        assert re.sub(r"\s+", "", title.split(":")[0]) in text, title
    roadmap = PLAN.split("\n## Roadmap\n", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| \d+\.\d+ \|", roadmap, flags=re.M)
    assert page.count('<li class="item"') == len(rows) > 0
    ids = set(re.findall(r'id="([^"]+)"', page))
    assert {a for a in re.findall(r'href="#([^"]+)"', page)} <= ids
    assert "abc1234" in page


def test_a_new_section_is_kept_under_background_with_a_warning():
    page, warnings = roadmap_page.build(PLAN + "\n## Something new\n\nA paragraph nobody grouped.\n", "abc1234", "d")
    assert warnings == ["section 'Something new' is not in a group; shown under Background"]
    assert "A paragraph nobody grouped." in page


def test_a_plan_without_a_roadmap_fails():
    with pytest.raises(ValueError, match="Roadmap"):
        roadmap_page.build(PLAN.replace("\n## Roadmap\n", "\n## Plan\n"), "abc1234", "d")
