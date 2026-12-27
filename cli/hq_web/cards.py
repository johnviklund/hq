"""A2UI v1.0 cards for conductor's stops: what the stop asks, the Proof table and the newest check's verdicts.

A card is built in two passes. `card(code, reason)` reads only conductor's stop text, so it never fails and needs no
network. `details(...)` then adds the spec's Proof rows and the newest receipt's verdicts, defects and Maybes, from the
worktree's `.jflow/` files or the issue's and pull request's trusted `jflow:` comments; any failure there leaves the
card as the stop text built it. `messages(...)` turns a card into A2UI v1.0 Basic Catalog messages.

Line-level matching on jflow's fixed templates only: the stop text from `jflow.py next`, the spec's `## Proof` table
and the receipt's `| # | Verdict | Evidence |` table, `## Defects` and `## Maybes`.
"""
from __future__ import annotations

import json
import re
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

VERSION = "1.0"
CATALOG = "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json"
GH_TIMEOUT = 15  # seconds for each gh call; an unreachable GitHub must not hold a card back for long
MARK = re.compile(r"<!-- jflow:(spec|receipt) v1(?: [a-z]+=[\w.#-]+)* -->\n?")
OPTION = re.compile(r"^\*\*(?:➡️ )?([A-Z])\. (.+?)\*\*(?: \(recommended\))?: (.*)$")
TO_APPROVE = "To approve, rerun with --answer yes"
TO_ANSWER = "To answer, rerun with --answer TEXT"

# The 9 stops: the 4 wait points, the 4 human blockers and the missing spec, by a phrase of jflow's fixed text.
KINDS = [
    ("approach", "Approve the approach", "Approve the approach"),
    ("gate", "Run the live gate", "Run the live gate"),
    ("done", "Answer these before done", "Before done"),
    ("edits", "Approve the proposed edits", "Approve the proposed edits"),
    ("carried", "carried unchanged across two checks", "Defects carried across two checks"),
    ("blocked", "could not prove", "Rows no fix can prove"),
    ("edge", "every open defect is [edge]", "Only [edge] defects open"),
    ("cap", "checks used of", "Check limit reached"),
]
WAIT_POINTS = ("approach", "gate", "done", "edits")


def card(code: int, reason: str) -> dict | None:
    """The card for one conductor stop, from its exit code and stop text alone; None for a stop with no card."""
    text = reason.strip()
    if code == 0:
        return {"kind": "results", "title": "Check results", "headline": text, "details": [], "options": [],
                "answer": None, "state": "readonly"}
    if code != 2:
        return None
    if text.startswith("Write the spec first:"):
        command = re.match(r"Write the spec first: (jflow spec \S+?)\.?(?:\s|$)", text)
        return {"kind": "spec", "title": "No spec yet", "headline": text, "details": [], "options": [],
                "command": command[1] if command else None, "answer": None, "state": "readonly"}
    _, found, ask = text.partition("The human decides:")
    if not found:
        return None
    lines = ask.strip().splitlines()
    headline = re.sub(r"^⏸️\s*", "", lines[0]).strip() if lines else ""
    kind, title = next(((k, t) for k, phrase, t in KINDS if phrase.lower() in headline.lower()), ("human", "You decide"))
    details, options = [], []
    for line in lines[1:]:
        line = line.strip()
        option = OPTION.match(line)
        if option:
            options.append({"letter": option[1], "label": option[2], "say": option[3]})
        elif line.startswith("- ") and not options:
            details.append(line[2:])
    point = TO_APPROVE in text
    return {"kind": kind if point or kind not in WAIT_POINTS else "human", "title": title, "headline": headline,
            "details": details, "options": options, "wait_point": point, "answer": None,
            "rejected": text.startswith("Not approved:"), "state": "waiting"}


# ---------------------------------------------------------------- the Proof table and the newest receipt

def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def section(text: str, heading: str) -> list[str]:
    m = re.search(rf"^## {heading}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return [line[2:].strip() for line in (m[1].splitlines() if m else []) if line.startswith("- ")
            and not re.match(r"- (none\.?|<none\b[^>]*>)\s*$", line, re.I)]


def proof_rows(spec: str) -> list[dict]:
    """The spec's Proof rows as number and claim."""
    m = re.search(r"^## Proof\s*$(.*?)(?=^## |\Z)", spec, re.M | re.S)
    rows = []
    for line in (m[1].splitlines() if m else []):
        c = cells(line) if line.startswith("|") else []
        if len(c) >= 2 and c[0].isdigit():
            rows.append({"n": int(c[0]), "claim": c[1], "verdict": None})
    return rows


def receipt(text: str) -> dict:
    """A check receipt's number, verdicts by row, defects and Maybes."""
    head = re.match(r"# (check-\d+)", text)
    verdicts = {int(c[0]): c[1] for c in (cells(line) for line in text.splitlines() if line.startswith("|"))
                if len(c) >= 2 and c[0].isdigit() and re.fullmatch(r"[A-Z]+", c[1])}
    return {"name": head[1] if head else None, "verdicts": verdicts, "defects": section(text, "Defects"),
            "maybes": section(text, "Maybes")}


def combine(spec: str | None, receipts: list[str]) -> dict:
    """The card's details: Proof rows with the newest receipt's verdicts, and its open defects and Maybes."""
    rows = proof_rows(spec or "")
    newest = receipt(receipts[-1]) if receipts else {"name": None, "verdicts": {}, "defects": [], "maybes": []}
    for row in rows:
        row["verdict"] = newest["verdicts"].get(row["n"])
    return {"rows": rows, "check": newest["name"], "defects": newest["defects"], "maybes": newest["maybes"]}


def check_number(text: str) -> int:
    m = re.match(r"# check-(\d+)", text)
    return int(m[1]) if m else 0


def local_run(worktree: Path, owns=None) -> tuple[str | None, list[str]]:
    """The spec and receipts of the worktree's newest `.jflow/<slug>/` run that `owns` accepts, done or not, or
    nothing."""
    runs = [p.parent for p in worktree.glob(".jflow/*/spec.md") if owns is None or owns(p.parent)]
    if not runs:
        return None, []
    run = max(runs, key=lambda r: max(p.stat().st_mtime for p in [r / "spec.md", *r.glob("receipts/*.md")]))
    receipts = sorted((p.read_text("utf-8") for p in run.glob("receipts/check-*.md")), key=check_number)
    return (run / "spec.md").read_text("utf-8"), receipts


def gh(*args: str):
    out = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=GH_TIMEOUT, check=True).stdout
    return json.loads(out)


def gh_all(path: str) -> list:
    """Every page of a GitHub list endpoint, flattened."""
    return [item for page in gh("api", "--paginate", "--slurp", path) for item in page]


def github_run(repo: str, number: int) -> tuple[str | None, list[str]]:
    """The newest trusted `jflow:spec` comment on the issue and the `jflow:receipt` comments on its pull request.
    Trusted, as in jflow: written by someone with write access to the repo."""
    trust: dict[str, bool] = {}

    def trusted(login: str) -> bool:
        if login not in trust:
            try:
                perm = gh("api", f"repos/{repo}/collaborators/{login}/permission")
                trust[login] = perm.get("permission") in ("admin", "maintain", "write")
            except (subprocess.SubprocessError, OSError, ValueError):
                trust[login] = False
        return trust[login]

    def marked(issue: int, kind: str) -> list[str]:
        found = []
        for c in gh_all(f"repos/{repo}/issues/{issue}/comments?per_page=100"):
            body = (c.get("body") or "").replace("\r\n", "\n")
            mark = MARK.match(body)
            if mark and mark[1] == kind and trusted((c.get("user") or {}).get("login") or ""):
                found.append(body[mark.end():])
        return found

    specs = marked(number, "spec")
    owner = repo.split("/")[0]
    pulls = gh("api", f"repos/{repo}/pulls?head={owner}:jflow/{number}&state=all&per_page=10")
    receipts = marked(pulls[0]["number"], "receipt") if pulls else []
    return (specs[-1] if specs else None), sorted(receipts, key=check_number)


def details(repo: str, number: int, worktree: Path | None, owns=None) -> dict | None:
    """The card details from local files first, less the run folders that `owns` turns down, then GitHub; None when
    neither has a spec or a receipt."""
    sources = [lambda: local_run(worktree, owns)] if worktree and worktree.is_dir() else []
    sources.append(lambda: github_run(repo, number))
    for source in sources:
        try:
            spec, receipts = source()
        except (subprocess.SubprocessError, OSError, ValueError, KeyError, IndexError, TypeError):
            continue
        if spec or receipts:
            return combine(spec, receipts)
    return None


# ---------------------------------------------------------------- A2UI v1.0 messages

VERDICT_MARK = {"PROVED": "✅", "BROKEN": "❌", "BLOCKED": "⛔", "UNREACHABLE": "⛔", "WAITING": "⏳",
                "ACCEPTED": "☑️"}


def surface_id(*parts: str | int) -> str:
    """An A2UI surface id from its parts: a UAX #31 identifier, as v1.0 requires."""
    return re.sub(r"\W", "_", "_".join(str(p) for p in parts))


def envelope(surface: str, comps: list[dict], data: dict) -> list[dict]:
    return [{"version": VERSION, "createSurface": {"surfaceId": surface, "catalogId": CATALOG}},
            {"version": VERSION, "updateComponents": {"surfaceId": surface, "components": comps}},
            {"version": VERSION, "updateDataModel": {"surfaceId": surface, "path": "/", "value": data}}]


def chat_messages(surface: str, c: dict) -> list[dict]:
    """A live chat's cards. A permission card has one Button per ACP option, whose action is the event `permission`
    with the card and the option id; a waiting Start run card has one Button, the event `start` with the card and
    the issue. A settled card says what happened and has no Button."""
    comps: list[dict] = []
    body: list[str] = []

    def text(cid: str, value, variant: str = "body") -> str:
        comps.append({"id": cid, "component": "Text", "text": value, "variant": variant})
        return cid

    def button(cid: str, label: str, primary: bool, name: str, context: dict) -> str:
        text(f"{cid}_label", label)
        comps.append({"id": cid, "component": "Button", "child": f"{cid}_label",
                      "variant": "primary" if primary else "default",
                      "action": {"event": {"name": name, "context": context}}})
        return cid

    if c["kind"] == "permission":
        body.append(text("title", "### Permission asked"))
        body.append(text("headline", f"The agent asks to run: {c['title']}"))
        if c["state"] == "waiting":
            buttons = [button(f"opt_{i}", o["name"], o["kind"].startswith("allow") and i == 0, "permission",
                              {"card": surface, "option": o["id"]}) for i, o in enumerate(c["options"])]
            comps.append({"id": "buttons", "component": "Row", "children": buttons, "justify": "start"})
            body += ["buttons", text("error", {"@path": "/error"}, "caption")]
        else:
            picked = next((o["name"] for o in c["options"] if o["id"] == c.get("picked")), None)
            body.append(text("answered", f"Answered: {picked}" if picked else
                             "Cancelled: the turn ended before an answer.", "caption"))
    else:
        body.append(text("title", f"### Start run for {c['target']}"))
        if c["state"] == "waiting":
            body.append(text("headline", f"Continue this session with conductor for {c['target']} in the "
                                         f"{c['factory_name']} factory."))
            body.append(button("start", "Start run", True, "start", {"card": surface, "target": c["target"]}))
            body.append(text("error", {"@path": "/error"}, "caption"))
        else:
            body.append(text("answered", f"Started: conductor for {c['target']} continues in this session.", "caption"))
    comps.append({"id": "body", "component": "Column", "children": body})
    comps.append({"id": "root", "component": "Card", "child": "body"})
    return envelope(surface, comps, {"error": ""})


def messages(surface: str, c: dict) -> list[dict]:
    """The card as A2UI v1.0 server-to-client messages, Basic Catalog components only. Ids are UAX #31
    identifiers, as v1.0 requires: no hyphens. A waiting card has a reason
    field bound to /reason, an error line bound to /error and one Button per option; each Button's action is the
    event `answer` with the option's letter, its answer word and the reason. A settled or read-only card has no
    field and no Button."""
    comps: list[dict] = []
    body: list[str] = []

    def text(cid: str, value, variant: str = "body") -> str:
        comps.append({"id": cid, "component": "Text", "text": value, "variant": variant})
        return cid

    def group(cid: str, kind: str, children: list[str], **props) -> str:
        comps.append({"id": cid, "component": kind, "children": children, **props})
        return cid

    def items(prefix: str, heading: str, lines: list[str]):
        if lines:
            body.append(group(f"{prefix}", "Column", [text(f"{prefix}_h", f"**{heading}**")] +
                              [text(f"{prefix}_{i}", f"- {line}") for i, line in enumerate(lines)]))

    if c["kind"] in ("permission", "start"):
        return chat_messages(surface, c)
    body.append(text("title", f"### {c['title']}"))
    if c.get("headline"):
        body.append(text("headline", c["headline"]))
    if c.get("command"):
        body.append(text("command", f"Write the spec in a session here, or run `{c['command']}` in a terminal, "
                                    "then start conductor again."))
        if c.get("target"):  # the thread's own card; a Button needs the issue it opens a chat for
            comps.append({"id": "spec_chat_label", "component": "Text", "text": "Spec in session"})
            comps.append({"id": "spec_chat", "component": "Button", "child": "spec_chat_label", "variant": "primary",
                          "action": {"event": {"name": "spec_chat", "context": {"target": c["target"]}}}})
            body.append(group("spec_buttons", "Row", ["spec_chat"], justify="start"))
            body.append(text("error", {"@path": "/error"}, "caption"))
    items("details", "Details", c.get("details") or [])
    rows = c.get("rows") or []
    if rows:
        heading = "Proof" + (f" · {c['check']}" if c.get("check") else " · no check yet")
        body.append(group("proof", "List", [text("proof_h", f"**{heading}**")] + [
            text(f"row_{r['n']}", f"{VERDICT_MARK.get(r['verdict'] or '', '·')} **{r['n']}** "
                                  f"{r['verdict'] or 'not checked'}: {r['claim']}") for r in rows]))
    items("defects", "Open defects", c.get("defects") or [])
    items("maybes", "Maybes", c.get("maybes") or [])
    if c["state"] == "waiting":
        items("options", "Options", [f"{o['letter']}. {o['label']}: {o['say']}" for o in c.get("options") or []])
        body.append(text("reason_help", "A reason is required for any answer but approve, and goes to the record."
                         if c.get("wait_point") else "Your reply goes to the builder with the option you pick.",
                         "caption"))
        comps.append({"id": "reason", "component": "TextField", "label": "Reason" if c.get("wait_point") else "Reply",
                      "value": {"@path": "/reason"}, "variant": "longText"})
        body.append("reason")
        body.append(text("error", {"@path": "/error"}, "caption"))
        buttons = []
        options = c.get("options") or ([{"letter": "A", "label": "It fits"}, {"letter": "B", "label": "Reject"}]
                                       if c.get("wait_point") else [{"letter": "A", "label": "Send reply"}])
        for i, o in enumerate(options):
            yes = bool(c.get("wait_point")) and i == 0
            comps.append({"id": f"opt_{o['letter']}_label", "component": "Text",
                          "text": ("Approve: " if yes else f"{o['letter']}. ") + o["label"]})
            comps.append({"id": f"opt_{o['letter']}", "component": "Button", "child": f"opt_{o['letter']}_label",
                          "variant": "primary" if i == 0 else "default",
                          "action": {"event": {"name": "answer", "context": {
                              "letter": o["letter"], "approve": yes, "reason": {"@path": "/reason"}}}}})
            buttons.append(f"opt_{o['letter']}")
        body.append(group("buttons", "Row", buttons, justify="start"))
    elif c["state"] == "answered":
        body.append(text("answered", f"Answered: {c['answer']}" if c.get("answer") else
                         "Closed: conductor ran again after this stop.", "caption"))
    group("body", "Column", body)
    comps.append({"id": "root", "component": "Card", "child": "body"})
    return envelope(surface, comps, {"reason": "", "error": ""})
