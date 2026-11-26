"""Render hq's steering docs as one navigable HTML page.

The Markdown stays the source that agents read and edit: PRODUCT.md, DESIGN.md and ROADMAP.md, the
roadmap in the format of the j-skills `roadmap` skill. This page is a view rebuilt from it
and published as a private claude.ai artifact (PAGE_URL), which only a Claude session can publish.

  python3 cli/roadmap_page.py build      write .hq/roadmap-page.html from the committed steering docs
  python3 cli/roadmap_page.py status     say whether the published page is behind the docs (exit 1)
  python3 cli/roadmap_page.py published  record that the last build was published

After `build`, publish .hq/roadmap-page.html to PAGE_URL with the Artifact tool, then run `published`.
"""
import argparse
import html
import re
import subprocess
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
PRODUCT = "PRODUCT.md"
DESIGN = "DESIGN.md"
ROADMAP = "ROADMAP.md"
SOURCES = (PRODUCT, DESIGN, ROADMAP)
PAGE_URL = "https://claude.ai/artifact/Sjp4KL1k4cnncwdeq7QvHS"
BLOB = "https://github.com/johnviklund/hq/blob/main/"
TREE_URL = "https://github.com/johnviklund/hq/tree/main"
ROADMAP_URL = BLOB + ROADMAP
OUT = ROOT / ".hq" / "roadmap-page.html"
MARK = ROOT / ".hq" / "roadmap-page.published"
TEMPLATE = Path(__file__).resolve().parent / "roadmap_page.html"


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
    h = re.sub(r'href="(?!https?:|#|mailto:)([^"]+)"', lambda m: f'href="{BLOB}{m.group(1)}"', h)
    h = re.sub(r'<a href="(https?:[^"]+)"', r'<a href="\1" target="_blank" rel="noopener"', h)
    h = h.replace("<table>", '<div class="tw"><table>').replace("</table>", "</table></div>")
    return h


def inline(md):
    return re.sub(r"^<p>|</p>$", "", render(md).strip())


def slugify(title):
    return re.sub(r"[\s]+", "-", re.sub(r"[^\w\s-]", "", title.lower())).strip("-")



def parse_roadmap(text):
    """Return (preamble, next_up, groups) from ROADMAP.md.

    next_up is a list of (slug, why); groups is a list of (name, items), each item a dict with slug, outcome,
    num and its fields. A field runs on over lines indented by two spaces.
    """
    parts = re.split(r"^## ", text, flags=re.M)
    preamble = parts[0].split("\n", 1)[1] if "\n" in parts[0] else ""
    preamble = re.sub(r"^Updated: .*\n", "", preamble.lstrip("\n"))
    next_up, groups = [], []
    for chunk in parts[1:]:
        title, _, body = chunk.partition("\n")
        title = title.strip()
        if title == "Next up":
            next_up = re.findall(r"^\d+\. (\S+) · (.+)$", body, flags=re.M)
            continue
        items = []
        for ichunk in re.split(r"^### ", body, flags=re.M)[1:]:
            head, _, ibody = ichunk.partition("\n")
            slug, _, rest = head.partition(" · ")
            bits = rest.split(" · ")
            num = bits.pop() if len(bits) > 1 else ""
            fields, last = {}, None
            for line in ibody.splitlines():
                m = re.match(r"^(?:- \*\*([A-Z][a-z]*(?: [a-z]+)*):\*\*|([A-Z][a-z]*(?: [a-z]+)*):) (.*)$", line)
                if m:
                    last = m.group(1) or m.group(2)
                    fields[last] = m.group(3).strip()
                elif line.startswith("  ") and last:
                    fields[last] += " " + line.strip()
            items.append({"slug": slug.strip(), "outcome": " · ".join(bits), "num": num, "fields": fields})
        groups.append((title, items))
    return preamble, next_up, groups


def split_sections(md):
    """Return (title, intro, {section title: body}) for a Markdown doc split at its ## headings."""
    parts = re.split(r"^## ", md, flags=re.M)
    head = parts[0].strip().split("\n", 1)
    sections = {}
    for chunk in parts[1:]:
        title, _, body = chunk.partition("\n")
        sections[title.strip()] = body
    return head[0].lstrip("# ").strip(), head[1] if len(head) > 1 else "", sections


def build(product_text, design_text, roadmap_text, sha, date):
    """Return (page, warnings) for the three steering docs' Markdown at commit sha."""
    warnings = []
    title, intro_md, product = split_sections(product_text)
    _, design_intro, design = split_sections(design_text)
    if "The desired state" not in product:
        raise ValueError("PRODUCT.md has no '## The desired state' section")

    # ---------- roadmap items ----------
    preamble, next_up, groups = parse_roadmap(roadmap_text)
    slugs = {it["slug"] for _, items in groups for it in items}

    def message(it):
        kind = it["fields"].get("Run", "").partition(" · ")[0].strip()
        if kind in ("jflow", "plain"):
            return f"jflow spec {it['slug']}: roadmap item {it['slug']} in {ROADMAP_URL}"
        if kind == "conductor":
            return f"conductor {it['slug']}"
        return ""  # an eval issue starts as an hq issue, not a message

    def item_html(it):
        f = it["fields"]
        kind, _, repo = f.get("Run", "").partition(" · ")
        after = [] if f.get("After", "none") == "none" else [d.strip() for d in f["After"].split(",")]
        deps = "".join(f'<a class="dep" href="#item-{d}">{d}</a>' if d in slugs else f'<code class="dep">{d}</code>'
                       for d in after)
        status = f.get("Status", "open")
        state = status.split(":")[0].split(" ")[0]
        copy = (f'<button class="copy" type="button" data-msg="{html.escape(message(it))}" '
                f'aria-label="Copy the message that starts {it["slug"]}">Copy message</button>') \
            if state != "blocked" and message(it) and re.fullmatch(r"[a-z0-9][a-z0-9-]*", it["slug"]) else ""
        meta = []
        for key, label in (("Serves", "Serves"), ("Impact", "Impact"), ("Solved when", "Solved when"),
                           ("Why now", "Why now"), ("Budget", "Budget"), ("Out of scope", "Out of scope"),
                           ("Open for spec", "Open for spec")):
            if f.get(key):
                meta.append(f'<span class="meta-k">{label}</span> {inline(f[key])}')
        status_note = f'<div class="status-note">{inline(status)}</div>' if state != "open" else ""
        return f'''<li class="item" id="item-{it["slug"]}" data-repo="{html.escape(repo.strip())}" data-status="{state}">
      <div class="item-num">{html.escape(it["num"])}</div>
      <div class="item-body">
        <div class="item-text"><strong>{inline(it["outcome"])}</strong></div>
        {status_note}
        <div class="item-problem">{inline(f.get("Problem", ""))}</div>
        <div class="item-meta">{"".join(f"<span>{m}</span>" for m in meta)}</div>
      </div>
      <div class="item-side">
        <span class="pill {state}">{state}</span>
        <div class="run"><span class="kind kind-{slugify(kind)}">{html.escape(kind.strip())}</span><span class="repo">{html.escape(repo.strip())}</span></div>
        <code class="slug">{html.escape(it["slug"])}</code>
        {f'<div class="deps"><span class="meta-k">After</span> {deps}</div>' if deps else ""}
        {copy}
      </div>
    </li>'''

    repos, states = [], []
    for _, items in groups:
        for it in items:
            repo = it["fields"].get("Run", "").partition(" · ")[2].strip()
            state = it["fields"].get("Status", "open").split(":")[0].split(" ")[0]
            if repo and repo not in repos:
                repos.append(repo)
            if state not in states:
                states.append(state)

    next_list = "".join(f'<li><a href="#item-{s}"><code class="slug">{html.escape(s)}</code></a> {inline(why)}</li>'
                        for s, why in next_up)
    roadmap_html = f'''<h3 id="next-up">Next up</h3>
    <ol class="next">{next_list}</ol>
    <div class="howto">
      <h3 id="how-to-run-an-item">How to run an item</h3>
      {render(preamble)}
    </div>
    <div class="filters" role="group" aria-label="Filter roadmap items">
      <div class="filter-row"><span class="meta-k">Repo</span>
        <button type="button" class="chip on" data-filter="repo" data-value="">All</button>
        {"".join(f'<button type="button" class="chip" data-filter="repo" data-value="{html.escape(r)}">{html.escape(r)}</button>' for r in repos)}
      </div>
      <div class="filter-row"><span class="meta-k">Status</span>
        <button type="button" class="chip on" data-filter="status" data-value="">All</button>
        {"".join(f'<button type="button" class="chip" data-filter="status" data-value="{s}">{s.capitalize()}</button>' for s in states)}
      </div>
    </div>
    ''' + "".join(f'''<section class="phase" aria-labelledby="group-{slugify(g)}">
      <h3 id="group-{slugify(g)}">{html.escape(g)}</h3>
      <ol class="items">{"".join(item_html(it) for it in items)}</ol>
      <p class="empty" hidden>No items in this group match the filter.</p>
    </section>''' for g, items in groups)

    # ---------- overview extras ----------
    DIAGRAM = '''<figure class="diagram" aria-label="The conductor talks to one foreman per project; some things are shared by all projects, others kept per project">
    <svg viewBox="0 0 720 300" role="img" xmlns="http://www.w3.org/2000/svg">
      <title>Conductor, foremen and what is shared</title>
      <rect class="d-human" x="300" y="8" width="120" height="34" rx="17"/>
      <text class="d-t" x="360" y="30" text-anchor="middle">you</text>
      <line class="d-l" x1="360" y1="42" x2="360" y2="66"/>
      <text class="d-s" x="372" y="58">one chat, one queue, one feed</text>
      <rect class="d-cond" x="230" y="66" width="260" height="48" rx="8"/>
      <text class="d-tb" x="360" y="88" text-anchor="middle">conductor</text>
      <text class="d-s" x="360" y="105" text-anchor="middle">T3 Code, Herdr, VS Code or any CLI</text>
      <path class="d-l" d="M360 114 V134 H120 V150 M360 134 V150 M360 134 H600 V150"/>
      <g>
        <rect class="d-fore" x="30" y="150" width="180" height="62" rx="8"/>
        <text class="d-tb" x="120" y="172" text-anchor="middle">foreman</text>
        <text class="d-s" x="120" y="189" text-anchor="middle">my-volvo-cars</text>
        <text class="d-s" x="120" y="204" text-anchor="middle">builder · checker · designer</text>
        <rect class="d-fore" x="270" y="150" width="180" height="62" rx="8"/>
        <text class="d-tb" x="360" y="172" text-anchor="middle">foreman</text>
        <text class="d-s" x="360" y="189" text-anchor="middle">oma-space-launch</text>
        <text class="d-s" x="360" y="204" text-anchor="middle">its own roster</text>
        <rect class="d-fore dashed" x="510" y="150" width="180" height="62" rx="8"/>
        <text class="d-tb" x="600" y="172" text-anchor="middle">foreman</text>
        <text class="d-s" x="600" y="189" text-anchor="middle">next project</text>
      </g>
      <rect class="d-shared" x="30" y="232" width="660" height="30" rx="6"/>
      <text class="d-s strong" x="44" y="252">Shared</text>
      <text class="d-s" x="110" y="252">scoreboard · benchmarks · roles · skills · lessons · hq-brain research</text>
      <text class="d-s strong" x="44" y="288">Per project</text>
      <text class="d-s" x="130" y="288">config · roster and seats · tools · secret names · project memory · project evals</text>
    </svg>
    </figure>'''

    next_html = "".join(f'<li><a href="#item-{s}"><code class="slug">{html.escape(s)}</code></a> <span>{inline(why)}</span></li>'
                        for s, why in next_up)
    trial = next((part[len("Trial: "):] for part in preamble.split("\n\n") if part.startswith("Trial: ")), "")
    trial = trial[:1].upper() + trial[1:]

    product_rest = "".join(f'<h2 id="{slugify(st)}">{html.escape(st)}</h2>{render(sb)}'
                           for st, sb in product.items())
    overview_html = f'''{DIAGRAM}
    <div class="cards">
      <div class="card"><h3>Trial</h3><p>{inline(trial)}</p></div>
      <div class="card"><h3>Next up</h3><ol class="next">{next_html}</ol></div>
    </div>{product_rest}'''

    # ---------- assemble ----------
    design_html = f'<div class="lead">{render(design_intro)}</div>' + "".join(
        f'<h2 id="{slugify(st)}">{html.escape(st)}</h2>'
        + re.sub(r"<pre><code[^>]*>human\n.*?</code></pre>", "", render(sb), count=1, flags=re.S)
        for st, sb in design.items())
    groups_out = [
        ("product", "Product", overview_html, [(slugify(st), st) for st in product]),
        ("roadmap", "Roadmap", f'<h2 id="roadmap-h2">Roadmap</h2>{roadmap_html}',
         [("next-up", "Next up"), ("how-to-run-an-item", "How to run an item")]
         + [(f"group-{slugify(g)}", g) for g, _ in groups]),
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


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the roadmap page from the steering docs.")
    parser.add_argument("cmd", choices=("build", "status", "published"))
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
        print(f"built {OUT} from {', '.join(SOURCES)} at {sha}. Publish it to {PAGE_URL}, then run this command again with published")
        return 0
    if a.cmd == "published":
        built = re.search(r"at <code>([0-9a-f]+)</code>", OUT.read_text(encoding="utf-8")) if OUT.exists() else None
        if not built:
            raise SystemExit("no build to mark; run build first")
        MARK.write_text(built.group(1) + "\n", encoding="utf-8")
        print(f"recorded {built.group(1)} as published")
        return 0
    published = MARK.read_text(encoding="utf-8").strip() if MARK.exists() else "none"
    if published == sha:
        print(f"current: the page shows the steering docs at {sha}")
        return 0
    print(f"stale: the steering docs are at {sha}, the page was last published from {published}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
