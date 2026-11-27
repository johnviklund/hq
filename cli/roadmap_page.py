"""Render hq's steering docs as one navigable HTML page.

The sources stay where agents read and edit them: PRODUCT.md, DESIGN.md and hq's open GitHub issues,
which are its roadmap in the format of the j-skills `roadmap` skill. This page is a view rebuilt from them
and published as a private claude.ai artifact (PAGE_URL), which only a Claude session can publish.

  python3 cli/roadmap_page.py build      write .hq/roadmap-page.html from the committed steering docs
  python3 cli/roadmap_page.py status     say whether the published page is behind the docs or issues (exit 1)
  python3 cli/roadmap_page.py published  record that the last build was published

After `build`, publish .hq/roadmap-page.html to PAGE_URL with the Artifact tool, then run `published`.
"""
import argparse
import hashlib
import html
import json
import re
import subprocess
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
PRODUCT = "PRODUCT.md"
DESIGN = "DESIGN.md"
SOURCES = (PRODUCT, DESIGN)
REPO = "johnviklund/hq"
PAGE_URL = "https://claude.ai/artifact/Sjp4KL1k4cnncwdeq7QvHS"
BLOB = "https://github.com/johnviklund/hq/blob/main/"
TREE_URL = "https://github.com/johnviklund/hq/tree/main"
ISSUES_URL = "https://github.com/johnviklund/hq/issues"
BOARD_URL = "https://github.com/users/johnviklund/projects/4"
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


def safe(md):
    """Issue text comes from anyone who can open an issue: escape raw HTML outside code spans."""
    return "".join(p if p.startswith("`") else p.replace("&", "&amp;").replace("<", "&lt;")
                   for p in re.split(r"(`[^`]*`)", md))


def slugify(title):
    return re.sub(r"[\s]+", "-", re.sub(r"[^\w\s-]", "", title.lower())).strip("-")



def fetch_issues():
    """Return hq's open roadmap issues from gh: no stage:idea or learning, `next` first, then by number."""
    try:
        out = subprocess.run(["gh", "issue", "list", "--repo", REPO, "--state", "open", "--limit", "500",
                              "--json", "number,title,labels,body"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SystemExit(f"error: gh could not list hq's issues ({e}); the last page is left as it was") from None
    if out.returncode:
        why = (out.stderr.strip().splitlines() or ["no output"])[0]
        raise SystemExit(f"error: gh could not list hq's issues ({why}); the last page is left as it was")
    issues = []
    for i in json.loads(out.stdout):
        labels = sorted(lab["name"] for lab in i["labels"])
        if not {"stage:idea", "learning"} & set(labels):
            issues.append({"number": i["number"], "title": i["title"], "labels": labels, "body": i["body"]})
    return sorted(issues, key=lambda i: ("next" not in i["labels"], i["number"]))


def digest(issues):
    return hashlib.sha256(json.dumps(issues, sort_keys=True).encode()).hexdigest()[:12]


def parse_issue(issue):
    """Return an item dict: number, slug and outcome from the title, fields from the body's `- **Key:**` lines."""
    slug, _, outcome = issue["title"].partition(": ")
    if not outcome:
        slug, outcome = "", issue["title"]
    fields, last = {}, None
    for line in issue["body"].splitlines():
        m = re.match(r"^- \*\*([A-Z][a-z]*(?: [a-z]+)*):\*\*(?: (.*))?$", line)
        if m:
            last = m.group(1)
            fields.setdefault(last, (m.group(2) or "").strip())
        elif line.startswith("  ") and last:
            fields[last] = (fields[last] + "\n" + line[2:]).strip("\n")
        else:
            last = None
    return {"num": issue["number"], "slug": slug.strip(), "outcome": outcome, "fields": fields,
            "next": "next" in issue["labels"]}


def split_sections(md):
    """Return (title, intro, {section title: body}) for a Markdown doc split at its ## headings."""
    parts = re.split(r"^## ", md, flags=re.M)
    head = parts[0].strip().split("\n", 1)
    sections = {}
    for chunk in parts[1:]:
        title, _, body = chunk.partition("\n")
        sections[title.strip()] = body
    return head[0].lstrip("# ").strip(), head[1] if len(head) > 1 else "", sections


def build(product_text, design_text, issues, sha, date):
    """Return (page, warnings) for PRODUCT.md and DESIGN.md at commit sha and hq's roadmap issues."""
    warnings = []
    title, intro_md, product = split_sections(product_text)
    _, design_intro, design = split_sections(design_text)
    if "The desired state" not in product:
        raise ValueError("PRODUCT.md has no '## The desired state' section")

    # ---------- roadmap items ----------
    items = [parse_issue(i) for i in issues]
    numbers = {it["slug"]: it["num"] for it in items if it["slug"]}
    groups = [(g, [it for it in items if it["next"] == nxt])
              for g, nxt in (("Next up", True), ("Other open issues", False))]
    groups = [(g, its) for g, its in groups if its]

    def run_of(it):
        kind, _, repo = it["fields"].get("Run", "jflow · hq").partition(" · ")
        return kind.strip(), repo.strip()

    def message(it):
        kind = run_of(it)[0]
        if kind in ("jflow", "plain"):
            return f"jflow spec #{it['num']}"
        if kind == "conductor":
            return f"conductor #{it['num']}"
        return ""  # an eval issue is run by hand, per WORKFLOW.md

    def dep_html(d):
        n = numbers.get(d.split(" ")[0])
        return f'<a class="dep" href="#item-{n}">{html.escape(d)}</a>' if n else f'<code class="dep">{html.escape(d)}</code>'

    def item_html(it):
        f = it["fields"]
        kind, repo = run_of(it)
        after = [] if f.get("After", "none") == "none" else [d.strip() for d in f["After"].split(",")]
        deps = "".join(dep_html(d) for d in after)
        status = f.get("Status", "open")
        state = html.escape(status.split(":")[0].split(" ")[0])
        copy = (f'<button class="copy" type="button" data-msg="{html.escape(message(it))}" '
                f'aria-label="Copy the message that starts #{it["num"]}">Copy message</button>') \
            if message(it) else ""
        meta = [f'<span class="meta-k">{key}</span> {inline(safe(f[key]))}'
                for key in ("Serves", "Impact", "Solved when", "Why now", "Budget", "Out of scope", "Open for spec")
                if f.get(key)]
        status_note = f'<div class="status-note">{inline(safe(status))}</div>' if state != "open" else ""
        return f'''<li class="item" id="item-{it["num"]}" data-repo="{html.escape(repo)}" data-status="{state}">
      <div class="item-num"><a href="{ISSUES_URL}/{it["num"]}" target="_blank" rel="noopener">#{it["num"]}</a></div>
      <div class="item-body">
        <div class="item-text"><strong>{inline(safe(it["outcome"]))}</strong></div>
        {status_note}
        <div class="item-problem">{inline(safe(f.get("Problem", "")))}</div>
        <div class="item-meta">{"".join(f"<div>{m}</div>" for m in meta)}</div>
      </div>
      <div class="item-side">
        <span class="pill {state}">{state}</span>
        <div class="run"><span class="kind kind-{slugify(kind)}">{html.escape(kind)}</span><span class="repo">{html.escape(repo)}</span></div>
        <code class="slug">{html.escape(it["slug"])}</code>
        {f'<div class="deps"><span class="meta-k">After</span> {deps}</div>' if deps else ""}
        {copy}
      </div>
    </li>'''

    repos, states = [], []
    for it in items:
        repo = run_of(it)[1]
        state = html.escape(it["fields"].get("Status", "open").split(":")[0].split(" ")[0])
        if repo and repo not in repos:
            repos.append(repo)
        if state not in states:
            states.append(state)

    roadmap_html = f'''<div class="howto">
      <p>hq's roadmap is its <a href="{ISSUES_URL}" target="_blank" rel="noopener">open issues</a>, with the
      <code>next</code> label first. Items for conductor, hq-brain and other repos are on the
      <a href="{BOARD_URL}" target="_blank" rel="noopener">Software Factory board</a>. How to start an item is in the
      <a href="{BLOB}README.md#roadmap" target="_blank" rel="noopener">README</a>.</p>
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
      <ol class="items">{"".join(item_html(it) for it in its)}</ol>
      <p class="empty" hidden>No items in this group match the filter.</p>
    </section>''' for g, its in groups)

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

    next_html = "".join(f'<li><a href="#item-{it["num"]}"><code class="slug">#{it["num"]} {html.escape(it["slug"])}</code></a>'
                        f' <span>{inline(safe(it["outcome"]))}</span></li>' for it in items if it["next"])

    product_rest = "".join(f'<h2 id="{slugify(st)}">{html.escape(st)}</h2>{render(sb)}'
                           for st, sb in product.items())
    overview_html = f'''{DIAGRAM}
    <div class="cards">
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
         [(f"group-{slugify(g)}", g) for g, _ in groups]),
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
            .replace("{{SHA}}", sha).replace("{{DATE}}", date).replace("{{SRC_URL}}", TREE_URL)
            .replace("{{ISSUES_URL}}", ISSUES_URL).replace("{{ISSUES}}", digest(issues)))
    return page, warnings


def plan_commit():
    out = subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%h %cs", "--", *SOURCES],
                         capture_output=True, text=True, check=True).stdout.split()
    return out[0], out[1]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the roadmap page from the steering docs and issues.")
    parser.add_argument("cmd", choices=("build", "status", "published"))
    a = parser.parse_args(argv)
    sha, date = plan_commit()
    if a.cmd == "published":
        built = re.search(r"at <code>([0-9a-f]+)</code> and <a [^>]*>open issues</a> <code>([0-9a-f]+)</code>",
                          OUT.read_text(encoding="utf-8")) if OUT.exists() else None
        if not built:
            raise SystemExit("no build to mark; run build first")
        MARK.write_text(f"{built.group(1)} {built.group(2)}\n", encoding="utf-8")
        print(f"recorded {built.group(1)} with issues {built.group(2)} as published")
        return 0
    issues = fetch_issues()
    if a.cmd == "build":
        docs = [subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{f}"], capture_output=True, text=True,
                               check=True).stdout for f in SOURCES]
        page, warnings = build(*docs, issues, sha, date)
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_text(page, encoding="utf-8")
        for w in warnings:
            print(f"warning: {w}", file=sys.stderr)
        print(f"built {OUT} from {', '.join(SOURCES)} at {sha} and {len(issues)} issues. "
              f"Publish it to {PAGE_URL}, then run this command again with published")
        return 0
    now = f"{sha} {digest(issues)}"
    published = MARK.read_text(encoding="utf-8").strip() if MARK.exists() else "none"
    if published == now:
        print(f"current: the page shows the steering docs at {sha} and the issues as they are")
        return 0
    print(f"stale: the steering docs and issues are at {now}, the page was last published from {published}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
