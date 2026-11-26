import html
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "cli"))
pytest.importorskip("markdown")
import roadmap_page  # noqa: E402 - imported after sys.path points at cli/ and markdown is known to be installed

PRODUCT = (REPO / roadmap_page.PRODUCT).read_text(encoding="utf-8")
DESIGN = (REPO / roadmap_page.DESIGN).read_text(encoding="utf-8")
ROAD = (REPO / roadmap_page.ROADMAP).read_text(encoding="utf-8")
# An open jflow item gets a copy button; the first one stands in for all.
SLUG = next(m[1] for m in re.finditer(r"^### (\S+) · [^\n]*\n(.*?)(?=^### |\Z)", ROAD, re.M | re.S)
            if re.search(r"^(?:- \*\*Status:\*\*|Status:) open$", m[2], re.M)
            and re.search(r"^(?:- \*\*Run:\*\*|Run:) jflow\b", m[2], re.M))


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
    assert html.escape(f"jflow spec {SLUG}: roadmap item {SLUG} in {roadmap_page.ROADMAP_URL}") in page


def test_a_blocked_item_has_no_copy_button():
    road, n = re.subn(rf"(^### {SLUG} · .*?\n(?:- \*\*Status:\*\*|Status:) )open", r"\1blocked: waits for a test",
                      ROAD, count=1, flags=re.M | re.S)
    assert n == 1
    page, _ = build(road=road)
    assert f"roadmap item {SLUG} in" not in page
    assert 'data-status="blocked"' in page


def test_a_product_without_the_desired_state_fails():
    with pytest.raises(ValueError, match="The desired state"):
        build(product=PRODUCT.replace("## The desired state", "## Goals"))


def test_a_plain_item_starts_with_jflow_spec():
    road, n = re.subn(rf"(^### {SLUG} · .*?\n(?:- \*\*Run:\*\*|Run:) )\w+", r"\1plain", ROAD, count=1, flags=re.M | re.S)
    assert n == 1
    page, _ = build(road=road)
    assert html.escape(f"jflow spec {SLUG}: roadmap item {SLUG} in {roadmap_page.ROADMAP_URL}") in page
    assert f"Roadmap item {SLUG} in" not in page


def test_a_conductor_item_copies_the_conductor_command():
    road, n = re.subn(rf"(^### {SLUG} · .*?\n(?:- \*\*Run:\*\*|Run:) )\w+", r"\1conductor", ROAD, count=1, flags=re.M | re.S)
    assert n == 1
    page, _ = build(road=road)
    assert f'data-msg="conductor {SLUG}"' in page
    assert f"Roadmap item {SLUG} in" not in page


def test_an_eval_issue_item_has_no_copy_button():
    road, n = re.subn(rf"(^### {SLUG} · .*?\n(?:- \*\*Run:\*\*|Run:) )\w+", r"\1eval issue", ROAD, count=1, flags=re.M | re.S)
    assert n == 1
    page, _ = build(road=road)
    assert f'aria-label="Copy the message that starts {SLUG}"' not in page
    assert "Roadmap item " not in page
