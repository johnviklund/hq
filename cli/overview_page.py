"""Render hq's steering docs as one navigable HTML page.

The sources stay where agents read and edit them: PRODUCT.md and DESIGN.md. This page is a view rebuilt
from them and kept in the repo as docs/overview.html, so anyone with the repo can open it in a browser and
the file can be shared on its own. It shows no issues: the roadmap stays in hq's open GitHub issues.

  python3 cli/overview_page.py build      write docs/overview.html from the committed steering docs
  python3 cli/overview_page.py status     say whether docs/overview.html is behind the docs (exit 1)

After `build`, commit docs/overview.html.
"""
import argparse
import html
import re
import subprocess
import sys
from pathlib import Path

import markdown

from hq_engine.git_env import drop_repo_vars

ROOT = Path(__file__).resolve().parent.parent
PRODUCT = "PRODUCT.md"
DESIGN = "DESIGN.md"
SOURCES = (PRODUCT, DESIGN)
BLOB = "https://github.com/johnviklund/hq/blob/main/"
TREE_URL = "https://github.com/johnviklund/hq/tree/main"
OUT = ROOT / "docs" / "overview.html"
TEMPLATE = Path(__file__).resolve().parent / "overview_page.html"


def normalize(md):
    """hq's lint allows lists and tables right after a paragraph; python-markdown needs a blank line."""
    out, prev, fence = [], "", False
    for line in md.splitlines():
        if line.startswith("```"):
            fence = not fence
        starts_block = re.match(r"(\s{0,3}[-*] |\s{0,3}\d+\. |\|)", line)
        prev_block = re.match(r"(\s*[-*] |\s*\d+\. |\||\s+\S)", prev)
        if not fence and starts_block and prev.strip() and not prev_block:
            out.append("")
        out.append(line)
        prev = line
    return "\n".join(out)


def render(md):
    h = markdown.markdown(normalize(md), extensions=["tables", "fenced_code", "toc", "sane_lists"],
                          extension_configs={"toc": {"permalink": False}})
    h = re.sub(r'href="(PRODUCT|DESIGN)\.md"', lambda m: f'href="#{m.group(1).lower()}"', h)
    h = re.sub(r'href="(?!https?:|#|mailto:)([^"]+)"', lambda m: f'href="{BLOB}{m.group(1)}"', h)
    h = re.sub(r'<a href="(https?:[^"]+)"', r'<a href="\1" target="_blank" rel="noopener"', h)
    h = h.replace("<table>", '<div class="tw"><table>').replace("</table>", "</table></div>")
    return h


def inline(md):
    return re.sub(r"^<p>|</p>$", "", render(md).strip())


def slugify(title):
    return re.sub(r"[\s]+", "-", re.sub(r"[^\w\s-]", "", title.lower())).strip("-")



def split_sections(md):
    """Return (title, intro, {section title: body}) for a Markdown doc split at its ## headings."""
    parts = re.split(r"^## ", md, flags=re.M)
    head = parts[0].strip().split("\n", 1)
    sections = {}
    for chunk in parts[1:]:
        title, _, body = chunk.partition("\n")
        sections[title.strip()] = body
    return head[0].lstrip("# ").strip(), head[1] if len(head) > 1 else "", sections


def build(product_text, design_text, sha, date):
    """Return (page, warnings) for PRODUCT.md and DESIGN.md at commit sha."""
    warnings = []
    title, intro_md, product = split_sections(product_text)
    _, design_intro, design = split_sections(design_text)
    if "The desired state" not in product:
        raise ValueError("PRODUCT.md has no '## The desired state' section")

    # ---------- overview extras ----------
    DIAGRAM = '''<figure class="diagram" aria-label="You talk to one conductor per factory; it reads the instance config and works across every connected repo">
    <svg viewBox="0 0 720 300" role="img" xmlns="http://www.w3.org/2000/svg">
      <title>One factory: a conductor, its config and the connected repos</title>
      <rect class="d-human" x="300" y="8" width="120" height="34" rx="17"/>
      <text class="d-t" x="360" y="30" text-anchor="middle">you</text>
      <line class="d-l" x1="360" y1="42" x2="360" y2="66"/>
      <text class="d-s" x="372" y="58">a terminal, an editor or a chat assistant</text>
      <rect class="d-cond" x="230" y="66" width="260" height="48" rx="8"/>
      <text class="d-tb" x="360" y="88" text-anchor="middle">conductor</text>
      <text class="d-s" x="360" y="105" text-anchor="middle">one per factory</text>
      <line class="d-l" x1="490" y1="90" x2="520" y2="90"/>
      <rect class="d-human" x="520" y="66" width="180" height="48" rx="8"/>
      <text class="d-tb" x="610" y="88" text-anchor="middle">instance config</text>
      <text class="d-s" x="610" y="105" text-anchor="middle">purpose · repos · rules</text>
      <path class="d-l" d="M360 114 V134 H120 V150 M360 134 V150 M360 134 H600 V150"/>
      <g>
        <rect class="d-fore" x="30" y="150" width="180" height="62" rx="8"/>
        <text class="d-tb" x="120" y="172" text-anchor="middle">repo A</text>
        <text class="d-s" x="120" y="189" text-anchor="middle">runs in worktrees</text>
        <text class="d-s" x="120" y="204" text-anchor="middle">spec · build · check · done</text>
        <rect class="d-fore" x="270" y="150" width="180" height="62" rx="8"/>
        <text class="d-tb" x="360" y="172" text-anchor="middle">repo B</text>
        <text class="d-s" x="360" y="189" text-anchor="middle">the same flow</text>
        <rect class="d-fore dashed" x="510" y="150" width="180" height="62" rx="8"/>
        <text class="d-tb" x="600" y="172" text-anchor="middle">next repo</text>
        <text class="d-s" x="600" y="189" text-anchor="middle">added in the config</text>
      </g>
      <rect class="d-shared" x="30" y="232" width="660" height="30" rx="6"/>
      <text class="d-s strong" x="44" y="252">Shared in the factory</text>
      <text class="d-s" x="196" y="252">board and queue · scoreboard · benchmarks · knowledge base · roles · skills</text>
      <text class="d-s strong" x="44" y="288">Kept in each repo</text>
      <text class="d-s" x="174" y="288">code · steering docs · repo memory · run records · tools and secret names</text>
    </svg>
    </figure>'''

    product_rest = "".join(f'<h2 id="{slugify(st)}">{html.escape(st)}</h2>{render(sb)}'
                           for st, sb in product.items())
    overview_html = f"{DIAGRAM}{product_rest}"

    # ---------- assemble ----------
    design_html = f'<div class="lead">{render(design_intro)}</div>' + "".join(
        f'<h2 id="{slugify(st)}">{html.escape(st)}</h2>'
        + re.sub(r"<pre><code[^>]*>human\n.*?</code></pre>", "", render(sb), count=1, flags=re.S)
        for st, sb in design.items())
    groups_out = [
        ("product", "Product", overview_html, [(slugify(st), st) for st in product]),
        ("design", "Design", design_html, [(slugify(st), st.split(":")[0]) for st in design]),
    ]
    body, nav = [], []
    for gid, gname, inner, links in groups_out:
        body.append(f'<section class="group" id="{gid}" aria-labelledby="{gid}-h">'
                    f'<p class="eyebrow" id="{gid}-h">{gname}</p>{inner}</section>')
        nav.append(f'<div class="nav-group"><a class="nav-head" href="#{gid}">{gname}</a>'
                   + "".join(f'<a href="#{i}">{html.escape(text)}</a>' for i, text in links) + "</div>")

    page = (TEMPLATE.read_text(encoding="utf-8").replace("{{NAV}}", "".join(nav)).replace("{{BODY}}", "".join(body))
            .replace("{{TITLE}}", html.escape(title)).replace("{{INTRO}}", render(intro_md))
            .replace("{{SHA}}", sha).replace("{{DATE}}", date).replace("{{SRC_URL}}", TREE_URL))
    return page, warnings


def plan_commit():
    out = subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%h %cs", "--", *SOURCES],
                         capture_output=True, text=True, check=True).stdout.split()
    return out[0], out[1]


def built_from():
    """The docs commit the committed page says it was built from, or "none"."""
    built = re.search(r"DESIGN\.md</a> at <code>([0-9a-f]+)</code>",
                      OUT.read_text(encoding="utf-8")) if OUT.exists() else None
    return built.group(1) if built else "none"


def main(argv=None):
    drop_repo_vars()
    parser = argparse.ArgumentParser(description="Build the overview page from the steering docs.")
    parser.add_argument("cmd", choices=("build", "status"))
    a = parser.parse_args(argv)
    sha, date = plan_commit()
    if a.cmd == "build":
        docs = [subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{f}"], capture_output=True, text=True,
                               check=True).stdout for f in SOURCES]
        page, warnings = build(*docs, sha, date)
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_text(page, encoding="utf-8")
        for w in warnings:
            print(f"warning: {w}", file=sys.stderr)
        print(f"built {OUT} from {', '.join(SOURCES)} at {sha}. Commit it")
        return 0
    published = built_from()
    if published == sha:
        print(f"current: the page shows the steering docs at {sha}")
        return 0
    print(f"stale: the steering docs are at {sha}, the page was last built from {published}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
