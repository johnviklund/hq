"""verify-hq's browser side, run by `control` under `uv run --with playwright`: the generic drive verbs on an instance's
Chromium, and the `ui` scenarios. It connects over the DevTools port `control up` opened and starts no server.

Called as `browser.py '<job JSON>'`; prints one JSON line. Every saved text and printed line is masked."""
from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True  # no __pycache__ in the skill folder
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hqverify as hv  # noqa: E402 - after the bytecode switch and path above
from playwright.sync_api import expect, sync_playwright  # noqa: E402 - after the path above

TIMEOUT = 20_000  # ms for each wait on the page
DESKTOP, PHONE = {"width": 1440, "height": 900}, {"width": 390, "height": 844}


class Session:
    """The instance's page, with every console error and uncaught page error collected."""

    def __init__(self, pw, inst: dict):
        self.inst, self.url = inst, inst["url"]
        self.browser = pw.chromium.connect_over_cdp(inst["cdp"])
        self.context = self.browser.contexts[0] if self.browser.contexts else self.browser.new_context()
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.page.set_default_timeout(TIMEOUT)
        expect.set_options(timeout=TIMEOUT)
        self.errors: list[str] = []
        self.page.on("console", lambda m: m.type == "error" and self.errors.append(hv.mask(f"console: {m.text}")))
        self.page.on("pageerror", lambda e: self.errors.append(hv.mask(f"pageerror: {e}")))

    def go(self, route: str):
        self.page.goto(self.url + (route if route.startswith("/") else f"/#{route}"))
        self.page.wait_for_load_state()
        time.sleep(0.3)  # the app reads the hash and fetches its view


def locate(page, a: dict):
    if a.get("testid"):
        loc = page.get_by_test_id(a["testid"])
    elif a.get("role"):
        loc = page.get_by_role(a["role"], name=a.get("name"), exact=bool(a.get("exact")))
    elif a.get("text"):
        loc = page.get_by_text(a["text"], exact=bool(a.get("exact")))
    else:
        raise hv.Fail("name the element: --role R --name N, --testid T or --text T")
    return loc


def drive(pw, job: dict) -> dict:
    """One generic verb on the instance's open page."""
    s = Session(pw, job["instance"])
    page, verb, out = s.page, job["verb"], {"ok": True, "verb": job["verb"]}
    if verb == "open":
        if job.get("width"):
            page.set_viewport_size({"width": job["width"], "height": 844 if job["width"] < 600 else 900})
        s.go(job["route"])
    elif verb in ("click", "fill", "wait"):
        loc = locate(page, job)
        out["matches"] = loc.count()
        loc = loc.first
        loc.wait_for(state="visible", timeout=job.get("timeout", 15) * 1000)
        if verb == "click":
            loc.click()
        elif verb == "fill":
            loc.fill(job["value"])
            if job.get("submit"):
                loc.press("Enter")
        time.sleep(0.5)
    elif verb == "shot":
        path = Path(job["out"]) / f"{job.get('name') or 'shot'}.png"
        page.screenshot(path=str(path), full_page=bool(job.get("full")))
        out["file"] = str(path)
    elif verb == "snapshot":
        path = Path(job["out"]) / f"{job.get('name') or 'snapshot'}.txt"
        path.write_text(hv.mask(f"url: {page.url}\n\n{page.locator('body').aria_snapshot()}\n"))
        out["file"] = str(path)
    out.update(url=page.url, console_errors=s.errors)
    return out


# ---------------------------------------------------------------- scenarios

class Scenario(Session):
    """A scenario's checks and evidence: each check names what it proved; each capture saves a screenshot and an
    ARIA text snapshot named after the scenario and the step."""

    def __init__(self, pw, inst: dict, name: str, out: str):
        super().__init__(pw, inst)
        self.name, self.out = name, Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.checks: list[dict] = []
        self.evidence: list[str] = []
        self.page.set_viewport_size(DESKTOP)
        self.scratch = Path(inst["scratch"])

    def check(self, name: str, ok, detail=None) -> bool:
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    def attempt(self, name: str, fn) -> bool:
        """A check that passes when fn() returns without raising and does not return False."""
        try:
            value = fn()
        except Exception as e:  # noqa: BLE001 - any failure is this check's failure, reported with its first line
            return self.check(name, False, hv.mask(str(e).strip().splitlines()[0][:400] if str(e).strip() else repr(e)))
        return self.check(name, value is not False, value if isinstance(value, (str, int, list, dict)) else None)

    def capture(self, step: str):
        stem = f"{len(self.evidence) + 1:02d}-{self.name}-{step}"
        self.page.screenshot(path=str(self.out / f"{stem}.png"))
        (self.out / f"{stem}.txt").write_text(hv.mask(
            f"feature: {self.name}\nstep: {step}\nurl: {self.page.url}\n\n{self.page.locator('body').aria_snapshot()}\n"))
        self.evidence.append(stem)

    # the server and its files, read beside the page
    def api(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        req = urllib.request.Request(self.url + path, method=method, headers={"Content-Type": "application/json"},
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def thread(self, tid: str) -> dict:
        return next((t for t in self.api("GET", "/api/state")[1]["threads"] if t["id"] == tid), {})

    def chat_summary(self, cid: str) -> dict:
        return next((c for c in self.api("GET", "/api/state")[1]["chats"] if c["id"] == cid), {})

    def events(self, path: str, runs: int, timeout: float = 20) -> list[dict]:
        """A thread's or chat's AG-UI events over SSE, read until `runs` runs have finished."""
        got, deadline = [], time.time() + timeout
        with urllib.request.urlopen(self.url + path, timeout=timeout) as r:
            for raw in r:
                if raw.startswith(b"data: "):
                    got.append(json.loads(raw[6:]))
                    if sum(e["type"] in ("RUN_FINISHED", "RUN_ERROR") for e in got) >= runs:
                        return got
                if time.time() > deadline:
                    break
        raise AssertionError(f"{runs} finished runs not seen in {timeout}s at {path}")

    def jsonl(self, rel: str) -> list:
        path = self.scratch / rel
        return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []

    def decisions(self) -> list[dict]:
        return self.jsonl("work/inst/scores/decisions.jsonl")

    def wait_until(self, fn, timeout: float = 20):
        deadline = time.time() + timeout
        while time.time() < deadline:
            value = fn()
            if value:
                return value
            time.sleep(0.2)
        raise AssertionError("timed out")

    # the page's own handles
    def status(self, text: str):
        expect(self.page.get_by_test_id("status")).to_contain_text(text)

    def start_from_queue(self, target: str, route: str, factory: str = "inst"):
        """Start a run the way a user does: the factory Queue's `Issue to run in this factory` field, then Enter."""
        self.go(f"f/{factory}/queue")
        field = self.page.get_by_role("textbox", name="Issue to run in this factory", exact=True)
        field.fill(target)
        field.press("Enter")
        self.page.wait_for_url(re.compile(rf"#{re.escape(route)}$"))

    def card(self, kind: str):
        return self.page.locator(f'[data-kind="card"][data-card="{kind}"]').last

    def send_message(self, text: str):
        self.page.get_by_role("textbox", name="Your message").fill(text)
        self.page.get_by_role("button", name="Send message").click()

    def chat_id(self) -> str:
        self.page.wait_for_url(re.compile(r"#chat/chat_[0-9a-f]+$"))
        return self.page.url.rsplit("/", 1)[1]

    def set_issue(self, repo: str, number: int, labels: list[str]):
        """Relabel an issue in the stub gh's seed, as if someone changed it on GitHub."""
        seed = self.scratch / "gh-seed.json"
        data = json.loads(seed.read_text())
        for i in data["issues"][repo]:
            if i["number"] == number:
                i["labels"] = [{"name": n} for n in labels]
        seed.write_text(json.dumps(data))

    def result(self) -> dict:
        ok = all(c["ok"] for c in self.checks) and not self.errors and bool(self.checks)
        return {"ok": ok, "checks": self.checks, "console_errors": self.errors, "evidence": self.evidence,
                "out": str(self.out)}


def runs(s: Scenario):
    """Start, watch, answer at a wait point, refuse a blank reason, answer no with a reason, cancel, and the log."""
    page = s.page
    s.go("inbox")
    s.attempt("Inbox loads", lambda: expect(page.get_by_role("heading", name="Decide 1", exact=True)).to_be_visible())
    s.attempt("start org/demo#7 from the inst Queue", lambda: s.start_from_queue("demo#7", "org/demo/7"))
    s.attempt("the build step streams with its tool call",
              lambda: (expect(page.locator('[data-kind="step"][data-step="build"]')).to_be_visible(),
                       expect(page.locator('[data-kind="tool"]', has_text="Read 7").first).to_be_visible()))
    s.attempt("the run stops at the approach wait point", lambda: s.status("waiting"))
    evs = s.events("/api/threads/org/demo/7/events", 1)
    kinds = [e["type"] for e in evs]
    s.check("AG-UI stream has step, tool call and result events",
            {"STEP_STARTED", "TOOL_CALL_START", "TOOL_CALL_RESULT", "STEP_FINISHED"} <= set(kinds), kinds[:12])
    s.check("the stop is a wait point", evs[-1].get("result", {}).get("wait_point") is True, evs[-1].get("result"))
    s.capture("waiting")

    before = len(s.decisions())
    card = s.card("approach")
    s.attempt("a blank reason is refused on the card",
              lambda: (card.get_by_role("button", name="B. No").click(),
                       expect(card).to_contain_text("Write a reason first")))
    composer = page.get_by_role("form", name="Answer")
    s.attempt("the composer needs a reason for no",
              lambda: (composer.get_by_role("textbox", name="Your answer").fill("no"),
                       expect(composer.get_by_role("textbox", name="Reason")).to_be_visible(),
                       expect(composer.get_by_role("button", name="Send answer")).to_be_disabled()))
    code, body = s.api("POST", "/api/threads/org/demo/7/answer", {"answer": "no", "reason": "  "})
    s.check("the server refuses a blank reason with 400", code == 400, body)
    s.check("nothing is logged for a refused answer", len(s.decisions()) == before, len(s.decisions()))
    s.capture("blank-reason-refused")
    composer.get_by_role("textbox", name="Your answer").fill("")

    s.attempt("approve on the card runs check and finishes",
              lambda: (card.get_by_role("button", name="Approve: Yes").click(), s.status("finished")))
    approve = [d for d in s.decisions() if d.get("target") == "#7"]
    s.check("scores/decisions.jsonl records the approve", [(d["decision"], d["source"]) for d in approve] ==
            [("approve", "hq web")], approve)
    s.capture("approved")

    s.attempt("start org/demo#8 and stop at its wait point",
              lambda: (s.start_from_queue("demo#8", "org/demo/8"), s.status("waiting")))
    s.attempt("answer no with a reason from the composer",
              lambda: (composer.get_by_role("textbox", name="Your answer").fill("no"),
                       composer.get_by_role("textbox", name="Reason").fill("the approach is too big"),
                       composer.get_by_role("button", name="Send answer").click(),
                       expect(page.locator('[data-kind="run"]')).to_have_count(2), s.status("waiting")))
    reject = s.wait_until(lambda: [d for d in s.decisions() if d.get("target") == "#8"])
    s.check("scores/decisions.jsonl records the reject with its reason",
            [(d["decision"], d["reason"], d["context"]["answer"]) for d in reject] ==
            [("reject", "the approach is too big", "no")], reject)
    s.capture("rejected-with-reason")

    s.attempt("start the slow org/demo#91 and watch its tool call",
              lambda: (s.start_from_queue("demo#91", "org/demo/91"),
                       expect(page.locator('[data-kind="tool"]', has_text="Read 91").first).to_be_visible()))
    s.capture("slow-running")

    def signal_lines() -> dict:
        """The slow stub's `PID n` and `SIGTERM n` lines, by word."""
        log = s.scratch / "logs" / "signals.log"
        return {k: int(v) for k, v in (line.split() for line in log.read_text().splitlines())} if log.is_file() else {}
    pid = s.wait_until(lambda: signal_lines().get("PID"))
    s.attempt("Cancel stops the run", lambda: (page.get_by_role("button", name="Cancel", exact=True).click(),
                                               s.status("cancelled")))
    s.attempt("the stub conductor got SIGTERM and its process is gone",
              lambda: (s.wait_until(lambda: signal_lines().get("SIGTERM") == pid and not hv.alive(pid), 15),
                       {"pid": pid}))
    s.capture("cancelled")

    page.reload()
    s.attempt("after a reload the cancelled run still shows", lambda: s.status("cancelled"))
    statuses = {t: s.thread(t).get("status") for t in ("org/demo#7", "org/demo#8", "org/demo#91")}
    s.check("the server keeps each run's status", statuses ==
            {"org/demo#7": "finished", "org/demo#8": "waiting", "org/demo#91": "cancelled"}, statuses)
    s.check("the decision log holds the seed, the approve and the reject", len(s.decisions()) == before + 2,
            len(s.decisions()))

    procs: list[subprocess.Popen] = []

    def conduct(target: str, **extra_env: str) -> subprocess.Popen:
        proc = subprocess.Popen(
            [*hv.server_python(), str(hv.HQ), "conduct", target,
             "--conductor", str(hv.SCRIPTS / "stubs" / "conductor.py")],
            cwd=s.scratch / "work" / "inst", env={**hv.child_env(s.scratch, None), **extra_env},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        )
        procs.append(proc)
        return proc

    gate = s.scratch / "tmp" / "ext-10.gate"
    try:
        s.go("inbox")
        gate.write_text("hold")
        ext = conduct("demo#10", VERIFY_HQ_STUB_GATE=str(gate))
        active_sessions = page.get_by_test_id("active-sessions")
        s.attempt("external hq conduct run shows as Running under Active sessions without restart",
                  lambda: (expect(active_sessions).to_contain_text("org/demo#10"),
                           s.wait_until(lambda: s.thread("org/demo#10").get("status") == "running"
                                        and s.thread("org/demo#10").get("active"))))
        s.capture("external-running")
        gate.unlink(missing_ok=True)
        s.check("external hq conduct stops at exit 2", ext.wait(15) == 2, ext.returncode)

        inbox_row = page.get_by_test_id("waiting-session").filter(has_text="org/demo#10")
        s.attempt("external run moves to Waiting in Inbox with its question and stop card",
                  lambda: (expect(inbox_row).to_be_visible(),
                           expect(inbox_row).to_contain_text("Approve the approach"),
                           inbox_row.click(),
                           expect(s.card("approach")).to_contain_text("issue #10"),
                           expect(s.card("approach")).to_contain_text("The health endpoint answers 200")))
        s.capture("external-waiting-inbox")

        s.attempt("answering the external run from the page finishes it",
                  lambda: (s.card("approach").get_by_role("button", name="Approve: Yes").click(),
                           s.status("finished"),
                           expect(s.card("results")).to_contain_text("check-1")))
        ext_approve = s.wait_until(lambda: [d for d in s.decisions() if d.get("target") == "#10"])
        s.check("scores/decisions.jsonl records the external run's approve",
                [(d["decision"], d["source"]) for d in ext_approve] == [("approve", "hq web")], ext_approve)
        s.check("external run is finished and inactive",
                s.wait_until(lambda: s.thread("org/demo#10").get("status") == "finished"
                             and not s.thread("org/demo#10").get("active")))
        s.capture("external-finished")

        killed = conduct("demo#92")
        s.attempt("slow external run appears under Active sessions while holding conductor.lock",
                  lambda: (expect(active_sessions).to_contain_text("org/demo#92"),
                           s.wait_until(lambda: s.thread("org/demo#92").get("status") == "running"
                                        and s.thread("org/demo#92").get("active"))))
        s.capture("external-killed-running")
        lock = s.wait_until(lambda: next((s.scratch / "work" / "demo" / ".git")
                                         .glob("worktrees/*/jflow/92/conductor.lock"), None))
        ext_pid = json.loads(lock.read_text())["pid"]
        os.kill(ext_pid, signal.SIGKILL)
        killed.wait(15)
        s.attempt("SIGKILLed external run leaves Active sessions and reports stale/inactive",
                  lambda: (expect(active_sessions).not_to_contain_text("org/demo#92"),
                           s.wait_until(lambda: s.thread("org/demo#92").get("status") == "stale"
                                        and not s.thread("org/demo#92").get("active"))))
        s.go("new")
        recent_row = page.get_by_test_id("recent-sessions").locator("li", has_text="org/demo#92")
        s.attempt("SIGKILLed external run shows as Stopped on Home",
                  lambda: (expect(recent_row).to_contain_text("Stopped"),
                           expect(recent_row).not_to_contain_text("Stale"),
                           expect(recent_row).not_to_contain_text("Running")))
        s.capture("external-killed-stopped")
        s.go("org/demo/92")
        s.attempt("SIGKILLed external run thread shows stopped with updated copy",
                  lambda: (s.status("stopped"),
                           expect(page.locator("main")).not_to_contain_text("may still run in a terminal")))
        s.capture("external-killed-thread")
    finally:
        gate.unlink(missing_ok=True)
        for proc in procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait(5)


def cards(s: Scenario):
    """A2UI stop cards: a wait point with Proof rows, a human blocker, no spec yet, check results, settlement."""
    page = s.page
    s.go("inbox")
    s.attempt("start org/demo#7", lambda: (s.start_from_queue("demo#7", "org/demo/7"), s.status("waiting")))
    card = s.card("approach")
    s.attempt("the approach card waits with its Proof rows and two buttons",
              lambda: (expect(card).to_have_attribute("data-state", "waiting"),
                       expect(card).to_contain_text("Approve the approach"),
                       expect(card).to_contain_text("The health endpoint answers 200"),
                       expect(card.get_by_role("button")).to_have_count(2)))
    s.capture("wait-point-card")
    s.attempt("approving shows the finished check's results card",
              lambda: (card.get_by_role("button", name="Approve: Yes").click(), s.status("finished"),
                       expect(s.card("results")).to_contain_text("PROVED"),
                       expect(s.card("results")).to_contain_text("check-1")))
    page.reload()
    s.attempt("after a reload the approved card is settled with no buttons",
              lambda: (expect(s.card("approach")).to_have_attribute("data-state", "answered"),
                       expect(s.card("approach")).to_contain_text("Answered: yes"),
                       expect(s.card("approach").get_by_role("button")).to_have_count(0),
                       expect(s.card("results").get_by_role("button")).to_have_count(0)))
    s.capture("settled-after-reload")

    s.attempt("start org/demo#51 and stop at a human blocker",
              lambda: (s.start_from_queue("demo#51", "org/demo/51"), s.status("waiting")))
    blocker = s.card("blocked")
    s.attempt("the blocker card shows the BLOCKED row and its options",
              lambda: (expect(blocker).to_contain_text("Rows no fix can prove"),
                       expect(blocker).to_contain_text("BLOCKED"),
                       expect(blocker.get_by_role("button", name="A. Supply the key")).to_be_visible()))
    s.capture("blocker-card")
    s.attempt("the blocker needs a reply before any option",
              lambda: (blocker.get_by_role("button", name="A. Supply the key").click(),
                       expect(blocker).to_contain_text("Write a reason first")))
    s.attempt("a reply answers the blocker and the fix finishes",
              lambda: (blocker.get_by_role("textbox").fill("the key is in the vault"),
                       blocker.get_by_role("button", name="A. Supply the key").click(), s.status("finished"),
                       expect(s.card("results")).to_contain_text("check-2")))
    logged = [d for d in s.decisions() if d.get("target") == "#51"]
    s.check("the blocker answer is logged with its reason",
            [d["reason"] for d in logged] == ["the key is in the vault"], logged)
    page.reload()
    s.attempt("after a reload the blocker card is settled",
              lambda: (expect(s.card("blocked")).to_have_attribute("data-state", "answered"),
                       expect(s.card("blocked").get_by_role("button")).to_have_count(0)))
    s.capture("blocker-settled")

    s.attempt("start org/demo#61, which has no spec", lambda: (s.start_from_queue("demo#61", "org/demo/61"),
                                                               s.status("waiting")))
    spec = s.card("spec")
    s.attempt("the No spec yet card offers Spec in session",
              lambda: (expect(spec).to_contain_text("No spec yet"), expect(spec).to_contain_text("jflow spec #61"),
                       expect(spec.get_by_role("button", name="Spec in session")).to_be_visible()))
    s.capture("no-spec-card")
    s.attempt("Spec in session opens a session that asks for the spec",
              lambda: (spec.get_by_role("button", name="Spec in session").click(), s.chat_id(),
                       expect(page.locator('[data-role="user"]').first)
                       .to_have_text("jflow spec https://github.com/org/demo/issues/61")))
    cid = page.url.rsplit("/", 1)[1]
    s.check("the chat is bound to the issue", s.chat_summary(cid).get("issue") == "org/demo#61",
            s.chat_summary(cid))
    s.capture("spec-in-chat")


MARKDOWN = ("Render **bold** and `code` <img src=x onerror=\"window.__xss=1\"> "
            "[bad](javascript:window.__xss=2) and [docs](https://example.com/docs)")


def start_sends_to_the_queue(s: Scenario, target: str):
    """While the HQ requires different vendors, a chat's Start run says which Queue starts the issue (#377). Then the HQ drops
    the rule, for the rest of the scenario."""
    page, card = s.page, s.card("start")
    for size in (PHONE, DESKTOP):
        at = f"at {size['width']} px"
        page.set_viewport_size(size)
        s.attempt(f"Start run in the chat names the Queue that can start it {at}", lambda: (
            card.get_by_role("button", name="Start run").click(),
            expect(card).to_contain_text(f"Start run button of {target} in Queue, under the factory inst"),
            expect(card).to_have_attribute("data-state", "waiting"),
            expect(card.get_by_role("button", name="Start run")).to_be_enabled(), card.scroll_into_view_if_needed()))
        s.check(f"the refusal fits {at}", not too_wide(page), too_wide(page))
        s.capture(f"{size['width']}-start-refused")
    s.errors[:] = [e for e in s.errors if "403" not in e]  # the refusals this step asked for
    org = s.scratch / "work" / "hq-org" / "org.yml"
    org.write_text(org.read_text().replace("different_vendors: true", "different_vendors: false"))


def chat(s: Scenario):
    """Factory switching, safe Markdown, literal user text, Start run gating across turns, permission cards, and
    Start run continuing conductor in the same chat."""
    page = s.page
    s.go("new")
    s.attempt("pick the two factory on Home",
              lambda: (page.get_by_role("combobox", name="Factory").click(),
                       page.get_by_role("option", name="two", exact=True).click(),
                       expect(page.get_by_role("combobox", name="Factory")).to_contain_text("two")))
    s.attempt("send a Markdown message", lambda: s.send_message(MARKDOWN))
    cid = s.chat_id()
    s.attempt("the reply streams and the chat goes idle", lambda: s.status("idle"))
    s.check("the chat runs in the two factory", s.chat_summary(cid).get("factory") == "two", s.chat_summary(cid))
    cwd = {line.get("cwd") for line in s.jsonl("logs/acp.jsonl")}
    s.check("its ACP server ran in the two factory's folder", cwd == {str(Path(s.inst["factories"]["two"]).resolve())}
            or cwd == {s.inst["factories"]["two"]}, sorted(c for c in cwd if c))
    reply = page.locator('[data-role="assistant"] [data-markdown]').last
    s.attempt("the reply renders Markdown tags",
              lambda: (expect(reply.locator("strong", has_text="bold")).to_have_count(1),
                       expect(reply.locator("code", has_text="code")).to_have_count(1)))
    s.attempt("raw HTML and javascript: links are blocked",
              lambda: (expect(reply.locator("img")).to_have_count(0),
                       expect(reply.locator('a[href^="javascript"]')).to_have_count(0),
                       expect(reply.get_by_role("link", name="docs")).to_have_attribute("rel", "noopener noreferrer")))
    s.check("no injected script ran", page.evaluate("typeof window.__xss") == "undefined")
    s.attempt("the human's message stays literal text",
              lambda: (expect(page.locator('[data-role="user"]').first).to_contain_text("**bold**"),
                       expect(page.locator('[data-role="user"]').first).to_contain_text("<img src=x")))
    s.capture("markdown-two-factory")

    s.go("new")
    s.attempt("switch back to the inst factory, pick Ask each time and ask about #11",
              lambda: (page.get_by_role("combobox", name="Factory").click(),
                       page.get_by_role("option", name="inst", exact=True).click(),
                       page.get_by_role("combobox", name="Permissions").click(),
                       page.get_by_role("option", name="Ask each time").click(),
                       s.send_message("look at #11")))
    cid2 = s.chat_id()
    s.attempt("the first turn ends with no Start run card for the unready #11",
              lambda: (s.status("idle"), expect(page.locator('[data-card="start"]')).to_have_count(0)))
    s.check("the second chat runs in inst", s.chat_summary(cid2).get("factory") == "inst", s.chat_summary(cid2))
    s.capture("not-ready-no-start")
    s.set_issue("org/demo", 11, ["ready-for-agent"])
    s.attempt("once #11 is open and ready-for-agent, a later turn offers Start run",
              lambda: (s.send_message("anything else?"), s.status("idle"),
                       expect(s.card("start")).to_contain_text("org/demo#11")))
    s.capture("ready-start-run")
    start_sends_to_the_queue(s, "org/demo#11")

    s.attempt("a permission request shows a waiting card with its options",
              lambda: (s.send_message("needs permission"),
                       expect(s.card("permission")).to_have_attribute("data-state", "waiting"),
                       expect(s.card("permission").get_by_role("button", name="Allow")).to_be_visible(),
                       expect(s.card("permission").get_by_role("button", name="Reject")).to_be_visible()))
    s.capture("permission-waiting")
    s.attempt("Start run while the chat answers shows the error on the card and keeps it waiting",
              lambda: (s.card("start").get_by_role("button", name="Start run").click(),
                       expect(s.card("start")).to_contain_text("already answering"),
                       expect(s.card("start")).to_have_attribute("data-state", "waiting"),
                       expect(s.card("start").get_by_role("button", name="Start run")).to_be_enabled()))
    s.capture("start-while-answering")
    refused = "console: Failed to load resource: the server responded with a status of 409 (Conflict)"
    if refused in s.errors:  # the 409 this step asked for; Chromium logs every 4xx response as an error
        s.errors.remove(refused)
    s.attempt("Allow answers the card and the turn ends",
              lambda: (s.card("permission").get_by_role("button", name="Allow").click(), s.status("idle"),
                       page.get_by_test_id("activity-group").filter(has_text="approval").last
                       .get_by_role("button").first.click(),  # the settled card folds into the turn's activity
                       expect(s.card("permission")).to_have_attribute("data-state", "answered"),
                       expect(s.card("permission").get_by_role("button")).to_have_count(0)))
    picked = [line["permission"] for line in s.jsonl("logs/acp.jsonl") if "permission" in line]
    s.check("the agent heard allow", {"outcome": "selected", "optionId": "allow"} in
            [p.get("outcome") for p in picked], picked)
    s.capture("permission-answered")
    threads = [t["id"] for t in s.api("GET", "/api/state")[1]["threads"]]
    s.attempt("Start run on the card continues conductor in this chat",
              lambda: (s.card("start").get_by_role("button", name="Start run").click(),
                       expect(page.locator('[data-role="user"]').last)
                       .to_have_text("conductor https://github.com/org/demo/issues/11"),
                       s.status("idle"),
                       expect(page.locator('[data-role="assistant"]').last)
                       .to_contain_text("You said: conductor https://github.com/org/demo/issues/11")))
    s.check("the page stays on the chat", page.url.endswith(f"#chat/{cid2}"), page.url)
    s.check("no separate run thread started",
            [t["id"] for t in s.api("GET", "/api/state")[1]["threads"]] == threads, threads)
    prompts = [line["params"] for line in s.jsonl("logs/acp.jsonl") if line.get("method") == "session/prompt"
               and line.get("params", {}).get("prompt", [{}])[0].get("text", "").startswith("conductor ")]
    s.check("the chat's ACP session got the conductor prompt", len(prompts) == 1, prompts)
    s.capture("started-in-chat")
    for when in ("before", "after"):
        if when == "after":
            page.reload()
            s.status("idle")
        s.attempt(f"{when} a reload the Start run card is settled with no button",
                  lambda: (expect(page.locator('[data-card="start"]')).to_have_count(1),
                           expect(s.card("start")).to_have_attribute("data-state", "started"),
                           expect(s.card("start")).to_contain_text("Started"),
                           expect(s.card("start").get_by_role("button")).to_have_count(0)))
    card_id = next(e["messageId"] for e in s.events(f"/api/chats/{cid2}/events", 4)
                   if e["type"] == "ACTIVITY_SNAPSHOT" and e["content"]["kind"] == "start")
    code, _ = s.api("POST", f"/api/chats/{cid2}/start", {"card": card_id})
    s.check("a repeat start for the card is refused with 409", code == 409, code)
    s.capture("started-after-reload")


VIEWS = {  # route: texts the seeded instance shows there
    "new": ["Start a session", "Needs you", "org/demo#7", "Decide the release date"],
    "inbox": ["Answer", "org/demo#7", "Decide the release date"],
    "activity": ["Today", "org/demo#7", "Approve the approach"],
    "settings": ["Factories", "two", "Listed in your HQ's org.yml", "HQ checkout", "acme/hq", "Steering docs",
                 "BRAND.md", "STRIPE_KEY", "Server"],
    "f/inst/overview": ["A factory that ships the demo app.", "Needs you", "Connects org/demo", "Health"],
    "f/inst/queue": ["Decide the release date", "Add a health endpoint"],
    "f/inst/setup": ["m-spec"],
    "f/inst/quality": ["How we know it works", "No .hq/scores.db yet", "Check-seat gate"],
    "f/inst/improvement": ["No brain for this factory"],
    "f/inst/settings": ["org/demo", "HQ in use", "acme (acme/hq)", "BRAND.md", "STRIPE_KEY", "inst CI"],
    "f/two/overview": ["A second factory for the two app.", "Needs you", "Connects org/two"],
    "f/two/queue": ["Review the release notes", "Ship the second factory's first task"],
    "f/two/setup": ["m-spec"],
    "f/two/quality": ["How we know it works", "No .hq/scores.db yet", "Check-seat gate"],
    "f/two/improvement": ["No brain for this factory"],
    "f/two/settings": ["org/two", "HQ in use", "BRAND.md", "STRIPE_KEY", "two CI"],
}


def views(s: Scenario):
    """Home, Inbox, Activity, Settings and the six views of both factories, at 1440 px and 390 px."""
    page = s.page
    code, _ = s.api("POST", "/api/threads", {"target": "demo#7"})
    s.check("seed a waiting run", code == 202 and s.wait_until(lambda: s.thread("org/demo#7").get("status") ==
                                                               "waiting"), code)
    for size in (DESKTOP, PHONE):
        page.set_viewport_size(size)
        for route, texts in VIEWS.items():
            s.go(route)
            main = page.locator("main")
            s.attempt(f"{route} at {size['width']} px shows {texts}",
                      lambda main=main, texts=texts: [expect(main).to_contain_text(t) for t in texts] and True)
            if route.endswith("/improvement"):
                s.attempt(f"{route} Decisions at {size['width']} px lists the seeded decision under its day",
                          lambda main=main: (expect(main.get_by_role("heading", name="Decisions")).to_be_visible(),
                                   expect(main.get_by_test_id("decision").filter(has_text="seeded decision"))
                                   .to_have_count(1)))
            if route.endswith("settings"):  # #283: the HQ replaced the host's and the factory's upstream brains
                s.attempt(f"{route} at {size['width']} px has no Host brains or Upstream brains",
                          lambda main=main: (expect(main).not_to_contain_text("Host brains"),
                                             expect(main).not_to_contain_text("Upstream brains")))
            s.capture(f"{size['width']}-{route.replace('/', '-')}")


# A desktop notification the scenario can read back, in a tab that counts as hidden.
NOTIFY = """() => {
  if (!location.host) return
  localStorage.setItem('hq-notifications', 'on')
  Object.defineProperty(document, 'hidden', {get: () => true})
  window.notes = []
  window.Notification = class {
    static permission = 'granted'
    constructor(title, {tag}) { this.note = {title, tag, open: true}; window.notes.push(this.note) }
    close() { this.note.open = false }
  }
}"""


def too_wide(page) -> list:
    """What sticks out of the page to the right, as HTML."""
    return page.evaluate("[...(document.documentElement.scrollWidth > innerWidth ? ['the page scrolls sideways'] : []), "
                         "...[...document.querySelectorAll('main, main *')].filter(e => e.getBoundingClientRect().right > "
                         "innerWidth + 1 && !e.closest('.sr-only')).map(e => e.outerHTML.slice(0, 120))]")


def stops_and_returns(s: Scenario, size: dict, route: str, shown: str, private: list[str], repairs: int):
    """In an open tab: a factory of another HQ goes missing, hq web stops as a whole, and the repair brings it back (#368).
    `repairs` counts them in this tab, this one included."""
    page, at, studio, away = s.page, f"at {size['width']} px", s.scratch / "work" / "studio", s.scratch / "studio-away"
    title = "() => /^\\(\\d+\\) hq web$/.test(document.title)"
    polls: list[dict] = []
    page.set_viewport_size(size)
    s.go(route)
    s.attempt(f"the healthy page shows its work and a count {at}", lambda: (
        expect(page.get_by_text(shown).filter(visible=True).first).to_be_visible(), page.wait_for_function(title)) and True)
    s.capture(f"{size['width']}-before-fault")
    page.evaluate("() => { window.kept = true }")
    studio.rename(away)  # hq finds a checkout by its remote, so a new name beside its HQ would not hide it
    try:
        s.attempt(f"the open tab says what to fix {at}", lambda: expect(page.get_by_test_id("stopped-reason")).to_have_text(
            "A factory of HQ globex/hq is missing on this host, or cannot be read."))
        see = lambda r: r.url.endswith("/api/state") and polls.append(r.headers)  # noqa: E731 - removed again below
        page.on("request", see)
        text = page.evaluate("() => document.title + document.body.innerText")
        s.check(f"no view, count or action is left {at}", page.title() == "hq web" and not [w for w in private if w in text]
                and page.locator("a, button, input, textarea, nav").count() == 0, text)
        s.check(f"the stopped page fits {at}", not too_wide(page), too_wide(page))
        s.check(f"its notification is taken back {at}", not page.evaluate("() => window.notes.some(n => n.open)"))
        s.check(f"the API answers 503 {at}", s.api("GET", "/api/state") == (
            503, {"error": "A factory of HQ globex/hq is missing on this host, or cannot be read.", "code": "hq_web_stopped"}))
        s.wait_until(lambda: page.wait_for_timeout(100) or len(polls) > 1)
        s.check(f"it polls on without the old ETag {at}", not [h for h in polls if "if-none-match" in h], len(polls))
        page.remove_listener("request", see)
        s.capture(f"{size['width']}-fault")
    finally:
        away.rename(studio)
    s.attempt(f"the repair brings everything back without a reload {at}", lambda: (
        expect(page.get_by_text(shown).filter(visible=True).first).to_be_visible(), page.wait_for_function(title),
        expect(page.get_by_test_id("stopped")).to_have_count(0),
        expect(page.locator('[data-slot="skeleton"]')).to_have_count(0)) and page.evaluate("() => window.kept"))
    # Until #358 a repair may repeat the notification about inst's own run, whose repo Studio shares, and brings no other.
    notes = page.evaluate("() => window.notes")
    s.check(f"old news gives no new notification {at}", 1 <= len(notes) <= 1 + repairs
            and {n["tag"] for n in notes} == {"hq-waiting:org/demo#7"}, notes)
    s.capture(f"{size['width']}-after-repair")


def hosts(s: Scenario):
    """Two HQs on the host (#357), at 1440 px and 390 px: Settings with the default one's two long-named factories and a
    second one whose private names stay out, then hq web stopping as a whole while a factory of the second is missing."""
    page, work, env = s.page, s.scratch / "work", hv.child_env(s.scratch, None)

    def org(*args: str) -> dict:
        r = subprocess.run([*hv.server_python(), str(hv.HQ), "org", *args, "--json"], capture_output=True, text=True, env=env,
                           cwd=s.scratch)
        return json.loads(r.stdout or "{}")

    def git(path: Path, *args: str):
        subprocess.run(["git", "-C", str(path), *args], check=True, env=env, capture_output=True)

    long = "A factory with a deliberately long display name that has to wrap on a phone"
    for folder in ("inst", "factory-two"):
        file = work / folder / "hq.yml"
        file.write_text(re.sub(r"(?m)^name: .*$", f"name: {long} {folder}", file.read_text()))
    ours = org("list")["organizations"][0]
    org("register", str(work / "hq-org"), "--id", ours["id"], "--confirm-scope", ours["vault_scope"])
    hv.factory(work / "studio", "Studio", "org/demo", "ZQ-PRIVATE purpose", env)
    git(work / "studio", "remote", "add", "origin", "https://github.com/globex/studio.git")
    path = work / "hq-globex"
    path.mkdir()
    (path / "org.yml").write_text(
        "schema_version: 1\nname: globex\nfactories: [globex/studio]\njev: true\nhosted_agents: true\n"
        "different_vendors: true\nzero_human_merge: false\nowners: [zq-private-owner]\ndocs: [ZQ-PRIVATE.md]\n"
        "vault: [ZQ_PRIVATE_KEY]\n")
    (path / "ZQ-PRIVATE.md").write_text("ZQ-PRIVATE\n")
    for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-qm", "globex"],
                 ["remote", "add", "origin", "https://github.com/globex/hq.git"]):
        git(path, *args)
    s.check("register globex", org("register", str(path)).get("ok"))

    for size in (DESKTOP, PHONE):
        at = f"at {size['width']} px"
        page.set_viewport_size(size)
        s.go("settings")
        rows = page.get_by_test_id("host-hq")
        s.attempt(f"every HQ and its factories show {at}", lambda rows=rows: (
            expect(rows).to_have_count(2), expect(rows.get_by_test_id("host-factory").first).to_be_visible()))
        for name, words in (("acme", ["Default", "OK", long]), ("globex", ["OK", "Studio", "globex/studio"])):
            row = rows.filter(has_text=f"{name}/hq")
            s.attempt(f"{name} says {words} {at}", lambda row=row, words=words: [
                expect(row).to_contain_text(w) for w in words] and True)
        s.check(f"nothing private of another HQ shows {at}", not re.search(r"zq.private", page.content(), re.I))
        s.check(f"nothing is wider than the page {at}", not too_wide(page), too_wide(page)[:5])
        wanted = page.evaluate("""() => [...document.querySelectorAll('main a[href], main button, main input, main select')]
            .filter(e => !e.disabled && e.tabIndex >= 0 && e.getClientRects().length)
            .map((e, n) => (e.dataset.stop = n, e.textContent.trim() || e.getAttribute('aria-label') || e.id))""")
        page.evaluate("() => { document.activeElement?.blur(); window.scrollTo(0, 0) }")
        seen = set()
        for _ in range(len(wanted) + 60):
            page.keyboard.press("Tab")
            seen.add(page.evaluate("() => document.activeElement?.dataset.stop ?? null"))
        missed = [w for n, w in enumerate(wanted) if str(n) not in seen]
        s.check(f"Tab reaches every control {at}", wanted and not missed, {"controls": len(wanted), "missed": missed})
        page.get_by_role("heading", name="HQs on this host").scroll_into_view_if_needed()
        page.get_by_role("heading", name="HQs on this host").evaluate("e => e.scrollIntoView()")
        s.capture(f"{size['width']}-settings-hqs")
        rows.last.scroll_into_view_if_needed()
        s.capture(f"{size['width']}-settings-hqs-end")

    page.set_viewport_size(DESKTOP)  # globex's Studio connects org/demo too, so only a request that names inst runs it
    s.check("a bare start in the shared repo is refused",
            s.api("POST", "/api/threads", {"target": "org/demo#7"})[0] == 400 and not s.thread("org/demo#7"))
    page.add_init_script(f"({NOTIFY})()")
    page.reload()
    page.wait_for_load_state("networkidle")  # the page has seen that nothing waits yet
    code, _ = s.api("POST", "/api/threads", {"target": "org/demo#7", "factory": "inst"})
    s.check("inst starts it", code == 202 and s.wait_until(lambda: s.thread("org/demo#7").get("status") == "waiting"), code)
    s.attempt("a hidden tab notifies once", lambda: page.wait_for_function("() => window.notes.length === 1") and True)
    # The tab stays the same one, so the second stop also shows that the first left nothing behind.
    private = ["org/demo", "ZQ-", str(s.scratch), "studio", "inst", "factory-two", long]
    stops_and_returns(s, DESKTOP, "inbox", "org/demo#7", private, 1)
    stops_and_returns(s, PHONE, "org/demo/7", "Approve: Yes", private, 2)
    s.errors[:] = [e for e in s.errors if "503" not in e]
    page.set_viewport_size(DESKTOP)
    s.attempt("the page watches and answers it", lambda: (
        page.get_by_role("button", name="org/demo#7").first.click(), s.status("waiting"),
        page.get_by_role("button", name="Approve: Yes").click(), s.status("finished")))
    s.capture("shared-repo-answered")
    page.goto("about:blank")
    s.go("org/demo/7")
    s.attempt("a direct link finds the factory too", lambda: s.status("finished"))
    s.errors[:] = [e for e in s.errors if "404" not in e]  # the server first refuses the bare link, then the page names inst


def t3(s: Scenario):
    """T3-backed live chat, Open in T3 Code on a chat and on an issue run, Settings naming the T3 backend and
    changing Default chat permissions, and a T3 approval pause that streams on once answered in T3 Code."""
    page = s.page
    base = s.inst["t3_url"].rsplit("/", 1)[0]
    s.context.route(re.compile(rf"^{re.escape(base)}/threads/.*"),
                    lambda r: r.fulfill(status=200, content_type="text/html", body="<title>T3 stub</title>ok"))
    s.go("new")
    s.attempt("Home defaults to Auto-allow all", lambda: expect(
        page.get_by_role("combobox", name="Permissions")).to_contain_text("Auto-allow all"))
    s.attempt("send a chat message", lambda: s.send_message("what next?"))
    cid = s.chat_id()
    s.attempt("the T3 thread's reply streams in", lambda: (
        expect(page.locator('[data-role="assistant"]').last).to_contain_text("Turn 1: Next is org/demo#7."),
        s.status("idle")))
    s.attempt("the chat shows the T3 backend", lambda: expect(page.get_by_test_id("chat-backend"))
              .to_contain_text("T3 Code"))
    s.attempt("a second turn streams in the same thread", lambda: (
        s.send_message("and then?"), s.status("idle"),
        expect(page.locator('[data-role="assistant"]').last).to_contain_text("Turn 2: Next is org/demo#7.")))
    calls = s.jsonl("logs/t3.jsonl")
    sends = [a["threadId"] for n, a in calls if n == "t3_thread_send"]
    s.check("both turns went to one T3 thread", len(sends) == 2 and len(set(sends)) == 1, sends)
    s.capture("t3-chat")
    start_sends_to_the_queue(s, "org/demo#7")
    s.attempt("Start run on the card continues conductor in the same T3 thread", lambda: (
        s.card("start").get_by_role("button", name="Start run").click(),
        expect(page.locator('[data-role="user"]').last).to_have_text("conductor https://github.com/org/demo/issues/7"),
        expect(page.locator('[data-role="assistant"]').last).to_contain_text("Turn 3: Next is org/demo#7."),
        s.status("idle"), expect(s.card("start")).to_have_attribute("data-state", "started"),
        expect(page.locator('[data-card="start"]')).to_have_count(1)))
    calls = s.jsonl("logs/t3.jsonl")
    sends = [a for n, a in calls if n == "t3_thread_send"]
    s.check("conductor went to the chat's T3 thread, launched once",
            [a["message"] for a in sends][-1] == "conductor https://github.com/org/demo/issues/7"
            and len({a["threadId"] for a in sends}) == 1 and [n for n, _ in calls].count("t3_thread_launch") == 1,
            sends)
    s.check("the page stays on the chat with no run thread", page.url.endswith(f"#chat/{cid}")
            and s.api("GET", "/api/state")[1]["threads"] == [], page.url)
    s.capture("t3-started-in-chat")
    summary = s.chat_summary(cid)
    want_chat = (summary.get("t3") or {}).get("url")
    s.check("the chat has a T3 link", bool(want_chat) and want_chat.startswith(base + "/threads/"), summary.get("t3"))
    with s.context.expect_page() as popup:
        page.get_by_test_id("open-in-t3").click()
    tab = popup.value
    tab.wait_for_load_state()
    s.check("Open in T3 Code on the chat opens its thread", tab.url == want_chat, tab.url)
    tab.close()

    s.go("inbox")
    s.attempt("start org/demo#7", lambda: (s.start_from_queue("demo#7", "org/demo/7"), s.status("waiting")))
    with s.context.expect_page() as popup:
        page.get_by_test_id("open-in-t3").click()
    tab = popup.value
    tab.wait_for_url(re.compile(r"/threads/"), timeout=TIMEOUT)
    code, again = s.api("POST", "/api/threads/org/demo/7/t3", {})
    s.check("Open in T3 Code on the run opens the issue's own thread",
            code == 200 and again.get("reused") and tab.url == again.get("url") and tab.url != want_chat,
            {"opened": tab.url, "server": again, "chat": want_chat})
    tab.close()
    s.capture("t3-issue-run")

    s.go("settings")
    endpoint = base.split("//", 1)[1]
    s.attempt("Settings names the T3 backend and its endpoint",
              lambda: (expect(page.locator("main")).to_contain_text("T3 Code"),
                       expect(page.locator("main")).to_contain_text(endpoint)))
    s.check("no token on the page", all(v not in page.content() for v in hv.secrets()))
    s.capture("t3-settings")

    s.attempt("Settings sets Default chat permissions to Ask each time",
              lambda: (page.get_by_role("combobox", name="Default session permissions").click(),
                       page.get_by_role("option", name="Ask each time").click(),
                       expect(page.get_by_role("combobox", name="Default session permissions"))
                       .to_contain_text("Ask each time")))
    saved = s.scratch / "config" / "hq" / "factories.yml"
    s.check("factories.yml holds chat_permissions: ask", s.wait_until(
        lambda: saved.is_file() and "chat_permissions: ask" in saved.read_text()), str(saved))
    s.capture("t3-settings-ask")
    s.go("new")
    s.attempt("Home now starts with Ask each time, with no restart", lambda: expect(
        page.get_by_role("combobox", name="Permissions")).to_contain_text("Ask each time"))
    s.attempt("a T3 approval pause shows one Open in T3 Code notice while the chat waits",
              lambda: (s.send_message("needs approval"),
                       expect(page.locator('[data-kind="notice"]')).to_contain_text("Run mcp_t3-code_read_issue"),
                       expect(page.locator('[data-kind="notice"]')).to_contain_text("Open in T3 Code"),
                       s.status("waiting")))
    cid = s.chat_id()
    launch = [a for n, a in s.jsonl("logs/t3.jsonl") if n == "t3_thread_launch"][-1]
    s.check("the ask chat launched its T3 thread as approval-required",
            launch.get("runtimeMode") == "approval-required" and s.chat_summary(cid).get("permissions") == "ask",
            launch.get("runtimeMode"))
    s.check("the approval is no tool call", page.locator('[data-kind="tool"]', has_text="approval").count() == 0)
    s.capture("t3-waiting")
    urllib.request.urlopen(urllib.request.Request(base + "/stub/answer", data=b"{}", method="POST"), timeout=5)
    s.attempt("approving in T3 Code streams the rest of the reply in the same turn",
              lambda: (expect(page.locator('[data-role="assistant"]').last).to_contain_text("Next is org/demo#7."),
                       s.status("idle"), expect(page.locator('[data-kind="notice"]')).to_have_count(1)))
    s.capture("t3-approved")


def t3_auth(s: Scenario):
    """Settings signs hq web in to an OAuth T3 Code stub without a restart, a chat runs, then Sign out forgets it."""
    page = s.page
    file = Path(s.inst["scratch"]) / "config" / "hq" / "t3-auth.json"
    state = page.get_by_test_id("t3-auth-state")
    s.go("settings")
    s.attempt("Settings starts signed out", lambda: expect(state).to_have_text("Signed out"))
    s.capture("t3-signed-out")
    with s.context.expect_page() as popup:
        page.get_by_test_id("t3-sign-in").click()
    tab = popup.value
    s.attempt("the sign-in tab comes back to hq web signed in",
              lambda: expect(tab.locator("body")).to_contain_text("signed in to T3 Code"))
    tab.close()
    s.attempt("Settings shows the OAuth sign-in", lambda: expect(state).to_have_text("Signed in with OAuth"))
    s.capture("t3-signed-in")
    entries = json.loads(file.read_text()) if file.is_file() else {}
    tokens = [v for e in entries.values() for k, v in e.items() if k in ("access_token", "refresh_token")]
    s.check("the tokens are in t3-auth.json, mode 0600", bool(tokens) and file.stat().st_mode & 0o777 == 0o600,
            sorted(entries))
    s.go("new")
    s.attempt("a chat streams its reply with no restart", lambda: (
        s.send_message("what next?"), s.status("idle"),
        expect(page.locator('[data-role="assistant"]').last).to_contain_text("Turn 1: Next is org/demo#7.")))
    seen = page.content() + json.dumps([s.api("GET", "/api/settings"), s.api("GET", "/api/state")])
    s.go("settings")
    seen += page.content()
    s.check("no token on the page or in the API", bool(tokens) and not any(t in seen for t in tokens))
    s.attempt("Sign out signs out", lambda: (page.get_by_test_id("t3-sign-out").click(),
                                             expect(state).to_have_text("Signed out")))
    s.go("settings")
    page.reload()
    s.attempt("a reload still shows signed out", lambda: expect(state).to_have_text("Signed out"))
    s.check("Sign out cleared t3-auth.json", json.loads(file.read_text()) == {})
    s.capture("t3-signed-out-again")


SCENARIO = {"runs": runs, "cards": cards, "chat": chat, "views": views, "hosts": hosts, "t3": t3, "t3-auth": t3_auth}


def ui(pw, job: dict) -> dict:
    s = Scenario(pw, job["instance"], job["scenario"], job["out"])
    try:
        SCENARIO[job["scenario"]](s)
    except Exception as e:  # noqa: BLE001 - a crash fails the scenario with what it got to, and its last screen
        s.check("scenario ran to the end", False, hv.mask(f"{type(e).__name__}: {e}"[:600]))
        with contextlib.suppress(Exception):  # the page may be gone; the failed check already says why
            s.capture("crash")
    return s.result()


def main() -> int:
    job = json.loads(sys.argv[1])
    try:
        with sync_playwright() as pw:
            out = ui(pw, job) if job["verb"] == "ui" else drive(pw, job)
    except hv.Fail as e:
        out = {"ok": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001 - one JSON line, whatever broke
        out = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:800]}"}
    print(json.dumps(hv.mask_data(out)))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
