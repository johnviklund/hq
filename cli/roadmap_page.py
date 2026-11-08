"""Render the jflow and hq plan as a navigable HTML page.

The Markdown in docs/ stays the source that agents read and edit. This page is a view rebuilt from it
and published as a private claude.ai artifact (PAGE_URL), which only a Claude session can publish.

  python3 cli/roadmap_page.py build      write .hq/roadmap-page.html from the committed plan
  python3 cli/roadmap_page.py status     say whether the published page is behind the plan (exit 1)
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
SRC = "docs/jflow-standalone-and-hq-roadmap.md"
PAGE_URL = "https://claude.ai/artifact/Sjp4KL1k4cnncwdeq7QvHS"
BLOB = "https://github.com/johnviklund/hq/blob/main/docs/"
MD_URL = BLOB + "jflow-standalone-and-hq-roadmap.md"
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



def build(text, sha, date):
    """Return (page, warnings) for the plan's Markdown text at commit sha."""
    warnings = []
    # Split into the preamble and ## sections.
    parts = re.split(r"^## ", text, flags=re.M)
    preamble, sections = parts[0], {}
    for chunk in parts[1:]:
        title, _, body = chunk.partition("\n")
        sections[title.strip()] = body

    title_line = preamble.splitlines()[0].lstrip("# ").strip()
    intro_md, _, inputs_md = preamble.split("\n", 1)[1].partition("Inputs:")

    GROUPS = [
        ("overview", "Overview", ["Short answer"]),
        ("target", "Target state", ["Target state: many projects, one conductor"]),
        ("roadmap", "Roadmap", ["Roadmap"]),
        ("design", "How it works", ["Code owns the flow, markdown owns the craft",
                                    "The interfaces between jflow, conductor and hq", "Lanes", "Projects",
                                    "Scoreboard", "Skills as parts with a lifecycle", "Jev",
                                    "How a jflow run maps onto hq"]),
        ("decisions", "Decisions and limits", ["Decisions taken", "Open questions", "Not building", "Risks"]),
        ("background", "Background", ["What Warp's factory shows", "Where things stand",
                                      "Corrections to the Grok draft", "What to take from the old jflow repo"]),
    ]
    # Match a group's titles by prefix, so a renamed heading keeps its place. A new section lands in
    # Background with a warning, so the page never drops text.
    def find(prefix):
        return next((t for t in sections if t == prefix or t.startswith(prefix.split(":")[0])), None)
    GROUPS = [(gid, gname, [find(p) for p in ts if find(p)]) for gid, gname, ts in GROUPS]
    placed = {t for _, _, ts in GROUPS for t in ts}
    for title in sections:
        if title not in placed:
            warnings.append(f"section '{title}' is not in a group; shown under Background")
            GROUPS[-1][2].append(title)
    for need in ("Short answer", "Roadmap"):
        if need not in placed:
            raise ValueError(f"the plan has no '## {need}' section")

    # ---------- roadmap items ----------
    road = sections["Roadmap"]
    road_parts = re.split(r"^### ", road, flags=re.M)
    road_intro = road_parts[0]
    howto_md, phases = "", []
    for chunk in road_parts[1:]:
        ptitle, _, body = chunk.partition("\n")
        if ptitle.startswith("How to run"):
            howto_md = body
            continue
        lines = body.strip().splitlines()
        rows = [l for l in lines if l.startswith("|")]
        notes = "\n".join(l for l in lines if not l.startswith("|")).strip()
        header = [c.strip() for c in rows[0].strip("|").split("|")]
        items = []
        for r in rows[2:]:
            cells = [c.strip() for c in r.strip().strip("|").split("|")]
            assert len(cells) == len(header), (ptitle, r)
            row = dict(zip(header, cells))
            run = row.get("Run", "")
            kind, _, rest = run.partition(" · ")
            where = re.split(r",|;", rest)[0].strip() if rest else row.get("Where", "")
            deps = re.findall(r"\d+\.\d+", rest.split(" after ", 1)[1]) if " after " in rest else []
            extra = rest.split(";", 1)[1].strip() if ";" in rest else ""
            slug = row.get("Slug", "").strip("`")
            status = row.get("Status", "open")
            items.append({
                "num": row["#"], "item": inline(row["Item"]), "budget": inline(row["Budget"]) if row.get("Budget") else "",
                "where_note": inline(row["Where"]) if row.get("Where") else "", "slug": slug,
                "copyable": bool(re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug)), "kind": kind.strip(),
                "repo": where, "deps": deps, "extra": extra, "status": inline(status),
                "done": status.lower().startswith("done"),
            })
        m = re.match(r"Phase (\d+): (.*)", ptitle)
        phases.append({"n": m.group(1), "title": m.group(2), "notes": render(notes) if notes else "", "items": items})


    def message(it):
        if it["kind"] == "jflow":
            return f"jflow spec {it['slug']}: roadmap item {it['num']} in {MD_URL}"
        return f"Roadmap item {it['num']} in {MD_URL}. Slug: {it['slug']}."


    def item_html(it):
        deps = "".join(f'<a class="dep" href="#item-{d}">{d}</a>' for d in it["deps"])
        copy = (f'<button class="copy" type="button" data-msg="{html.escape(message(it))}" '
                f'aria-label="Copy the message that starts item {it["num"]}">Copy message</button>') if it["copyable"] and not it["done"] else ""
        meta = []
        if it["budget"]:
            meta.append(f'<span class="meta-k">Budget</span> {it["budget"]}')
        if it["where_note"]:
            meta.append(f'<span class="meta-k">Touches</span> {it["where_note"]}')
        if it["extra"]:
            meta.append(f'<span class="meta-k">Note</span> {html.escape(it["extra"])}')
        status = f'<span class="pill {"done" if it["done"] else "open"}">{"done" if it["done"] else "open"}</span>'
        status_note = f'<div class="status-note">{it["status"]}</div>' if it["done"] or it["status"] != "open" else ""
        return f'''<li class="item" id="item-{it["num"]}" data-repo="{html.escape(it["repo"])}" data-status="{"done" if it["done"] else "open"}">
      <div class="item-num">{it["num"]}</div>
      <div class="item-body">
        <div class="item-text">{it["item"]}</div>
        {status_note}
        <div class="item-meta">{"".join(f"<span>{m}</span>" for m in meta)}</div>
      </div>
      <div class="item-side">
        {status}
        <div class="run"><span class="kind kind-{slugify(it["kind"])}">{html.escape(it["kind"])}</span><span class="repo">{html.escape(it["repo"])}</span></div>
        {f'<code class="slug">{html.escape(it["slug"])}</code>' if it["slug"] else ""}
        {f'<div class="deps"><span class="meta-k">After</span> {deps}</div>' if deps else ""}
        {copy}
      </div>
    </li>'''


    repos = []
    for p in phases:
        for it in p["items"]:
            if it["repo"] and it["repo"] not in repos:
                repos.append(it["repo"])

    roadmap_html = f'''<div class="lead">{render(road_intro)}</div>
    <div class="howto">
      <h3 id="how-to-run-an-item">How to run an item</h3>
      {render(howto_md)}
    </div>
    <div class="filters" role="group" aria-label="Filter roadmap items">
      <div class="filter-row"><span class="meta-k">Repo</span>
        <button type="button" class="chip on" data-filter="repo" data-value="">All</button>
        {"".join(f'<button type="button" class="chip" data-filter="repo" data-value="{html.escape(r)}">{html.escape(r)}</button>' for r in repos)}
      </div>
      <div class="filter-row"><span class="meta-k">Status</span>
        <button type="button" class="chip on" data-filter="status" data-value="">All</button>
        <button type="button" class="chip" data-filter="status" data-value="open">Open</button>
        <button type="button" class="chip" data-filter="status" data-value="done">Done</button>
      </div>
    </div>
    ''' + "".join(f'''<section class="phase" aria-labelledby="phase-{p["n"]}">
      <h3 id="phase-{p["n"]}"><span class="phase-n">Phase {p["n"]}</span> {html.escape(p["title"])}</h3>
      {f'<div class="phase-notes">{p["notes"]}</div>' if p["notes"] else ""}
      <ol class="items">{"".join(item_html(it) for it in p["items"])}</ol>
      <p class="empty" hidden>No items in this phase match the filter.</p>
    </section>''' for p in phases)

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

    open_now = [it for it in phases[0]["items"] if not it["done"]] + [
        it for p in phases[1:] for it in p["items"] if re.match(r"(now|in progress)\b", it["status"])]
    next_html = "".join(
        f'<li><a href="#item-{it["num"]}"><span class="item-num sm">{it["num"]}</span></a> '
        f'<span>{it["item"]}</span> <code class="slug">{html.escape(it["slug"])}</code></li>' for it in open_now)
    trial = next(it for it in phases[0]["items"] if it["num"] == "0.1")

    overview_html = f'''<div class="lead">{render(sections["Short answer"])}</div>
    {DIAGRAM}
    <div class="cards">
      <div class="card"><h3>Trial</h3><p>{trial["status"]}. Verdict on 14 Nov or later.</p></div>
      <div class="card"><h3>Next</h3><ol class="next">{next_html}</ol></div>
    </div>'''

    # ---------- assemble ----------
    body, nav = [], []
    for gid, gname, titles in GROUPS:
        nav_links = []
        out = [f'<section class="group" id="{gid}" aria-labelledby="{gid}-h"><p class="eyebrow" id="{gid}-h">{gname}</p>']
        for t in titles:
            sid = slugify(t)
            label = t.split(":")[0] if t.startswith("Target state") else t
            if t.startswith("Target state"):
                nav_links.append(f'<a href="#{sid}">Overview of the target</a>')
                for sub in re.findall(r"^### (.+)$", sections[t], flags=re.M):
                    nav_links.append(f'<a href="#{slugify(sub)}">{html.escape(sub.split(":")[0])}</a>')
            elif t == "Roadmap":
                nav_links.append('<a href="#how-to-run-an-item">How to run an item</a>')
                nav_links += [f'<a href="#phase-{p["n"]}">Phase {p["n"]}: {html.escape(p["title"].split(",")[0])}</a>' for p in phases]
            else:
                nav_links.append(f'<a href="#{sid}">{html.escape(label)}</a>')
            if t == "Short answer":
                out.append(f'<h2 id="{sid}">Short answer</h2>{overview_html}')
            elif t == "Roadmap":
                out.append(f'<h2 id="{sid}">Roadmap</h2>{roadmap_html}')
            elif t.startswith("Target state"):
                rendered = render(sections[t])
                # The overview just above already draws this as a diagram.
                rendered = re.sub(r"<pre><code[^>]*>human\n.*?</code></pre>", "", rendered, count=1, flags=re.S)
                out.append(f'<h2 id="{sid}">{html.escape(t)}</h2>{rendered}')
            else:
                out.append(f'<h2 id="{sid}">{html.escape(t)}</h2>{render(sections[t])}')
        if gid == "background":
            out.append(f'<h2 id="inputs">Inputs</h2>{render(inputs_md)}')
            nav_links.append('<a href="#inputs">Inputs</a>')
        out.append("</section>")
        body.append("".join(out))
        nav.append(f'<div class="nav-group"><a class="nav-head" href="#{gid}">{gname}</a>{"".join(nav_links)}</div>')

    page = (TEMPLATE.read_text(encoding="utf-8").replace("{{NAV}}", "".join(nav)).replace("{{BODY}}", "".join(body))
            .replace("{{INTRO}}", render(intro_md)).replace("{{SHA}}", sha).replace("{{DATE}}", date)
            .replace("{{SRC_URL}}", MD_URL))
    return page, warnings


def plan_commit():
    out = subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%h %cs", "--", SRC],
                         capture_output=True, text=True, check=True).stdout.split()
    return out[0], out[1]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the plan page from the Markdown plan.")
    parser.add_argument("cmd", choices=("build", "status", "published"))
    a = parser.parse_args(argv)
    sha, date = plan_commit()
    if a.cmd == "build":
        text = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{SRC}"], capture_output=True, text=True,
                              check=True).stdout
        page, warnings = build(text, sha, date)
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_text(page, encoding="utf-8")
        for w in warnings:
            print(f"warning: {w}", file=sys.stderr)
        print(f"built {OUT} from {SRC} at {sha}. Publish it to {PAGE_URL}, then run: python3 cli/roadmap_page.py published")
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
        print(f"current: the page shows the plan at {sha}")
        return 0
    print(f"stale: the plan is at {sha}, the page was last published from {published}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
