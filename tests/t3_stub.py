"""A stub T3 Code HTTP MCP endpoint for hq web's tests: JSON-RPC 2.0 over POST /mcp with a Bearer token, replies as
JSON or SSE, and an Mcp-Session-Id. Each sent message plays one scripted turn over three t3_thread_read polls.

`mode` picks the script: "reply" streams text, a tool call and the reply's text; "slow" never ends until interrupted;
"waiting" pauses on a pending question with status waiting, and "approval" on a pending tool approval
the way live T3 Code does, with status running, pendingRequestCount 1 and an approval_request whose title is null;
either pause holds until `answer()` or a POST to /stub/answer, then the reply streams. "background" waits on a
background command as live T3 Code does: status waiting, no active run and pendingBackgroundTasks for
`background_reads` reads, 3 by default, then a new run streams the reply. A message that says "needs approval", "needs answer" or "needs background" plays
that script in any mode, and one that says "fail turn" streams a reply that
echoes the token, then fails the run. "502" fails t3_thread_launch with HTTP 502; "401" refuses every request and
echoes the token; "never" accepts a message but starts no run; "failed" fails the thread before a run starts.
`say()`, or a POST to /stub/say with {"threadId", "text"}, sends a message as if typed in T3 Code itself; with
`done=True` its turn plays to the end before any read. `settle()`, or a POST to /stub/settle with {"threadId"},
settles a thread as T3 Code's own Settle does; t3_thread_list lists every thread, newest first, with its status,
latestRunId, settled and settledAt, and t3_thread_organize settles or unsettles one. `list_page` caps one list page, with nextCursor. `fail_organize` fails
t3_thread_organize with HTTP 502; a POST to /stub/set with {"mode"}, {"fail_organize"} or {"background_reads"} changes it while the stub
runs. A new message unsettles its thread. `page` caps the items one read returns, with hasMore; `launch_delay` slows t3_thread_launch. `calls` logs every
tools/call as (name, arguments), and `refused` counts 401 answers.

With `oauth=True` the stub is also its own OAuth 2.1 authorization server, as T3 Code is: RFC 9728 and RFC 8414
metadata, RFC 7591 registration, an authorize endpoint that consents at once and redirects with code, state and iss,
a token endpoint that checks PKCE S256, redirect_uri and resource, and RFC 7009 revocation, logged in `revoked`.
/mcp then takes only the access tokens it issued and has not expired; `expire()` expires them all. With
`refresh=False` it issues no refresh tokens."""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

ENV = "env-1"
T3_ON = Path(__file__).with_name("t3_on.py")  # in place of hq.py, hq web as a process with T3 Code conversations on


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Stub:
    def __init__(self, token: str = "", mode: str = "reply", sse: bool = False, reply: str = "Next is org/demo#7.",
                 oauth: bool = False, refresh: bool = True, revocation: bool = True):
        self.token, self.mode, self.sse, self.reply = token, mode, sse, reply
        self.oauth, self.refresh, self.revocation = oauth, refresh, revocation
        self.clients: dict[str, dict] = {}
        self.codes: dict[str, dict] = {}
        self.access: set[str] = set()
        self.refresh_tokens: dict[str, str] = {}  # refresh token to client_id
        self.revoked: list[dict] = []
        self.revoke_echo = False  # revocation answers 401 with the token as its error
        self.token_requests: list[dict] = []
        self.page = None
        self.projects_page = None
        self.text_cap = None
        self.launch_delay = 0.0
        self.fail_organize = False
        self.background_reads = 3  # reads a "background" script waits on its background command
        self.settles = 0
        self.list_page = None  # caps the threads one t3_thread_list returns, as T3 Code's limit of 100 does
        self.calls: list[tuple[str, dict]] = []
        self.refused = 0  # requests answered 401
        self.sessions: set[str] = set()
        self.projects: list[dict] = [{"projectId": "p-other", "workspaceRoot": "/elsewhere", "title": "other"}]
        self.threads: dict[str, dict] = {}
        self.lock = threading.Lock()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                if urlsplit(self.path).path == "/stub/answer":
                    stub.answer()
                    return stub.send(self, 200, b"{}", "application/json")
                if urlsplit(self.path).path == "/stub/say":
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                    stub.say(str(body.get("text") or ""), str(body.get("threadId") or "t-1"))
                    return stub.send(self, 200, b"{}", "application/json")
                if urlsplit(self.path).path == "/stub/seed":
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                    out = stub.seed_from_request(body)
                    return stub.send(self, 200, json.dumps(out).encode(), "application/json")
                if urlsplit(self.path).path in ("/stub/settle", "/stub/set"):
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                    if urlsplit(self.path).path == "/stub/settle":
                        stub.settle(str(body.get("threadId") or "t-1"))
                    else:
                        stub.mode = str(body.get("mode") or stub.mode)
                        stub.fail_organize = bool(body.get("fail_organize", stub.fail_organize))
                        stub.background_reads = int(body.get("background_reads", stub.background_reads))
                    return stub.send(self, 200, b"{}", "application/json")
                if urlsplit(self.path).path.startswith("/auth/"):
                    return stub.oauth_post(self)
                stub.handle(self)

            def do_GET(self):
                stub.oauth_get(self)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.url, self.issuer = self.base + "/mcp", self.base + "/auth"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def names(self) -> list[str]:
        return [n for n, _ in self.calls]

    def args(self, name: str) -> list[dict]:
        return [a for n, a in self.calls if n == name]

    # ---------------------------------------------------------------- HTTP

    def handle(self, r):
        body = json.loads(r.rfile.read(int(r.headers.get("Content-Length") or 0)))
        presented = (r.headers.get("Authorization") or "").removeprefix("Bearer ")
        ok = presented in self.access if self.oauth else presented == self.token
        if not ok or self.mode == "401":
            self.refused += 1
            return self.send(r, 401, f"bad credentials {presented or self.token}".encode(), "text/plain", {
                "WWW-Authenticate": f'Bearer resource_metadata="{self.base}/.well-known/oauth-protected-resource/mcp"'})
        headers = {}
        if body.get("method") == "initialize":
            sid = uuid.uuid4().hex
            self.sessions.add(sid)
            headers["Mcp-Session-Id"] = sid
        elif r.headers.get("Mcp-Session-Id") not in self.sessions:
            return self.send(r, 400, b"no session", "text/plain")
        if "id" not in body:
            return self.send(r, 202, b"", "application/json")
        if body["method"] == "initialize":
            result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "stub"}}
        else:
            name, args = body["params"]["name"], body["params"].get("arguments") or {}
            with self.lock:
                self.calls.append((name, args))
            if name == "t3_thread_organize" and self.fail_organize:
                return self.send(r, 502, b"upstream T3 server is down", "text/plain")
            if name == "t3_thread_launch" and self.mode == "502":
                return self.send(r, 502, b"upstream T3 server is down", "text/plain")
            try:
                out = getattr(self, name)(args)
            except KeyError as e:
                result = {"isError": True, "content": [{"type": "text", "text": f"not found: {e}"}]}
            else:
                result = {"structuredContent": out, "content": [{"type": "text", "text": "ok"}]}
        message = {"jsonrpc": "2.0", "id": body["id"], "result": result}
        if self.sse:
            data = f"event: message\ndata: {json.dumps({'jsonrpc': '2.0', 'method': 'notifications/progress'})}\n\n" \
                   f"event: message\ndata: {json.dumps(message)}\n\n"
            return self.send(r, 200, data.encode(), "text/event-stream", headers)
        self.send(r, 200, json.dumps(message).encode(), "application/json", headers)

    @staticmethod
    def send(r, code, data, kind, headers=None):
        r.send_response(code)
        r.send_header("Content-Type", kind)
        r.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            r.send_header(k, v)
        r.end_headers()
        r.wfile.write(data)

    # ---------------------------------------------------------------- OAuth

    def expire(self):
        """Every access token issued so far stops working, as when they expire."""
        self.access.clear()

    def metadata(self) -> dict:
        found = {"issuer": self.issuer, "authorization_endpoint": self.issuer + "/authorize",
                 "token_endpoint": self.issuer + "/token", "registration_endpoint": self.issuer + "/register",
                 "code_challenge_methods_supported": ["S256"], "response_types_supported": ["code"],
                 "authorization_response_iss_parameter_supported": True}
        if self.revocation:
            found["revocation_endpoint"] = self.issuer + "/revoke"
        return found

    def oauth_get(self, r):
        parts = urlsplit(r.path)
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        if not self.oauth:
            return self.send(r, 404, b"not found", "text/plain")
        if parts.path == "/.well-known/oauth-protected-resource/mcp":
            return self.json(r, 200, {"resource": self.url, "authorization_servers": [self.issuer],
                                      "scopes_supported": ["mcp"], "bearer_methods_supported": ["header"]})
        if parts.path == "/.well-known/oauth-authorization-server/auth":
            return self.json(r, 200, self.metadata())
        if parts.path == "/auth/authorize":
            client = self.clients.get(q.get("client_id", ""))
            problems = [k for k, ok in (
                ("client_id", client is not None),
                ("redirect_uri", client is not None and q.get("redirect_uri") in client["redirect_uris"]),
                ("response_type", q.get("response_type") == "code"),
                ("code_challenge_method", q.get("code_challenge_method") == "S256"),
                ("code_challenge", len(q.get("code_challenge", "")) >= 43), ("state", bool(q.get("state"))),
                ("resource", q.get("resource") == self.url), ("scope", q.get("scope") == "mcp")) if not ok]
            if problems:
                return self.json(r, 400, {"error": "invalid_request", "error_description": ", ".join(problems)})
            code = secrets.token_urlsafe(16)
            self.codes[code] = q
            back = q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"], "iss": self.issuer})
            return self.send(r, 302, b"", "text/plain", {"Location": back})
        self.send(r, 404, b"not found", "text/plain")

    def oauth_post(self, r):
        raw = r.rfile.read(int(r.headers.get("Content-Length") or 0)).decode()
        path = urlsplit(r.path).path
        if path == "/auth/register":
            body = json.loads(raw)
            uris = body.get("redirect_uris") or []
            if not uris or not all(u.startswith("http://127.0.0.1:") for u in uris) or \
                    body.get("token_endpoint_auth_method") != "none":
                return self.json(r, 400, {"error": "invalid_client_metadata"})
            cid = f"client-{len(self.clients) + 1}"
            self.clients[cid] = {"redirect_uris": uris}
            return self.json(r, 201, {"client_id": cid, "redirect_uris": uris, "token_endpoint_auth_method": "none"})
        form = {k: v[0] for k, v in parse_qs(raw).items()}
        if path == "/auth/revoke":
            if self.revoke_echo:
                return self.json(r, 401, {"error": form.get("token")})
            self.revoked.append(form)
            self.access.discard(form.get("token"))
            self.refresh_tokens.pop(form.get("token"), None)
            return self.send(r, 200, b"", "application/json")
        if path != "/auth/token":
            return self.send(r, 404, b"not found", "text/plain")
        self.token_requests.append({k: v for k, v in form.items() if k == "grant_type"})
        if form.get("resource") != self.url or form.get("client_id") not in self.clients:
            return self.json(r, 400, {"error": "invalid_target"})
        if form.get("grant_type") == "authorization_code":
            q = self.codes.pop(form.get("code", ""), None)
            verifier = form.get("code_verifier", "")
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if not q or q["client_id"] != form["client_id"] or q["redirect_uri"] != form.get("redirect_uri") or \
                    q["code_challenge"] != challenge:
                return self.json(r, 400, {"error": "invalid_grant"})
        elif form.get("grant_type") == "refresh_token":
            if self.refresh_tokens.pop(form.get("refresh_token", ""), None) != form["client_id"]:
                return self.json(r, 400, {"error": "invalid_grant"})
        else:
            return self.json(r, 400, {"error": "unsupported_grant_type"})
        access = f"at-{secrets.token_urlsafe(24)}"
        self.access.add(access)
        reply = {"access_token": access, "token_type": "Bearer", "expires_in": 3600}
        if self.refresh:
            reply["refresh_token"] = f"rt-{secrets.token_urlsafe(24)}"
            self.refresh_tokens[reply["refresh_token"]] = form["client_id"]
        self.json(r, 200, reply)

    def json(self, r, code, body):
        self.send(r, code, json.dumps(body).encode(), "application/json")

    # ---------------------------------------------------------------- tools

    def t3_environment_read(self, args):
        return {"environmentId": ENV}

    def t3_project_list(self, args):
        start = int(args.get("cursor") or 0)
        if self.projects_page is None:
            return {"projects": self.projects[start:]}
        end = start + self.projects_page
        return {"projects": self.projects[start:end], "nextCursor": end if end < len(self.projects) else None}

    def t3_project_create(self, args):
        p = {"projectId": f"p-{len(self.projects)}", "workspaceRoot": args["workspaceRoot"], "title": args["title"]}
        self.projects.append(p)
        return {"project": p}

    def seed_project(self, workspace_root: str, title: str = "proj", project_id: str | None = None) -> str:
        with self.lock:
            for p in self.projects:
                if p.get("workspaceRoot") == workspace_root:
                    return p["projectId"]
            pid = project_id or f"p-{len(self.projects)}"
            self.projects.append({"projectId": pid, "workspaceRoot": workspace_root, "title": title})
            return pid

    def seed_thread(self, project_id: str, thread_id: str | None = None, *, title: str | None = None,
                    parent_thread_id: str | None = None, status: str = "idle", settled: bool = False,
                    settled_at: str | None = None, pending: int = 0, issues: list | None = None,
                    pull_request: dict | None = None, items: list[dict] | None = None, turns: int = 0,
                    run: str | None = None, script: list | None = None, runtime_mode: str = "full-access",
                    model_selection: dict | None = None, created_at: str | None = None,
                    updated_at: str | None = None, worktree_path: str | None = None) -> str:
        with self.lock:
            tid = thread_id or f"t-{len(self.threads) + 1}"
            ts = _now_iso()
            stored_items = [dict(i, position=idx) for idx, i in enumerate(items or [])]
            self.threads[tid] = {
                "projectId": project_id, "parentThreadId": parent_thread_id, "title": title or tid,
                "items": stored_items, "status": status, "run": run, "script": list(script or []),
                "turns": turns, "pending": pending, "settled": settled,
                "settledAt": settled_at or (ts if settled else None),
                "issues": list(issues or []), "pullRequest": pull_request, "runtimeMode": runtime_mode,
                "modelSelection": model_selection, "createdAt": created_at or ts, "updatedAt": updated_at or ts,
                "worktreePath": worktree_path,
            }
            return tid

    def seed_from_request(self, body: dict) -> dict:
        pid = body.get("projectId")
        if not pid and body.get("workspaceRoot"):
            pid = self.seed_project(str(body["workspaceRoot"]), str(body.get("projectTitle") or "proj"))
        tid = self.seed_thread(
            str(pid or "p-other"), body.get("threadId"), title=body.get("title"),
            parent_thread_id=body.get("parentThreadId"), status=str(body.get("status") or "idle"),
            settled=bool(body.get("settled", False)), settled_at=body.get("settledAt"),
            pending=int(body.get("pendingRequestCount") or 0), issues=body.get("issues"),
            pull_request=body.get("pullRequest"), items=body.get("items"), turns=int(body.get("turns") or 0),
            run=body.get("activeRunId"), script=body.get("script"),
            runtime_mode=str(body.get("runtimeMode") or "full-access"),
            created_at=body.get("createdAt"), updated_at=body.get("updatedAt"),
            worktree_path=body.get("worktreePath"),
        )
        return {"projectId": pid, "threadId": tid}

    def finish_turn(self, thread: str = "t-1", text: str | None = None):
        """Complete a slow running turn in the stub on the next read."""
        with self.lock:
            t = self.threads[thread]
            n = max(t["turns"], 1)
            msg = text or f"Turn {n}: {self.reply}"
            t["script"] = [[
                {"type": "command_execution", "status": "completed", "itemId": f"c{n}", "title": "sleep 600"},
                {"type": "assistant_message", "status": "completed", "itemId": f"a{n}", "text": msg},
                "done",
            ]]

    def t3_thread_launch(self, args):
        if "workspacePreparation" in args or "draft" in args:
            raise ValueError("t3_thread_launch accepts workspaceStrategy and no draft key")
        time.sleep(self.launch_delay)
        with self.lock:
            tid = f"t-{len(self.threads) + 1}"
            ts = _now_iso()
            ws = args.get("workspaceStrategy") if isinstance(args.get("workspaceStrategy"), dict) else {}
            self.threads[tid] = {
                "projectId": args.get("projectId"), "parentThreadId": args.get("parentThreadId"),
                "title": args.get("title") or tid, "items": [], "status": "idle", "run": None, "script": [],
                "turns": 0, "pending": 0, "settled": False, "settledAt": None, "issues": [], "pullRequest": None,
                "runtimeMode": args.get("runtimeMode") or "full-access", "modelSelection": args.get("modelSelection"),
                "createdAt": ts, "updatedAt": ts, "worktreePath": ws.get("worktreePath"),
            }
        return {"thread": {"threadId": tid, "link": f"[x](t3-thread://v2/{ENV}/{tid})"}}

    def link_issue(self, args):
        tid, url = args.get("threadId"), args.get("url")
        with self.lock:
            if tid in self.threads and url:
                issues = self.threads[tid].setdefault("issues", [])
                if not any((i.get("url") if isinstance(i, dict) else i) == url for i in issues):
                    issues.append({"url": url})
        return {"threadId": tid, "url": url}

    def list_thread_issues(self, args):
        tid = args["threadId"]
        t = self.threads[tid]
        return {"threadId": tid, "issues": list(t.get("issues") or [])}

    def t3_thread_send(self, args):
        t = self.threads[args["threadId"]]
        t["turns"] += 1
        t["run"], t["status"], t["settled"], t["settledAt"] = f"run-{t['turns']}", "running", False, None
        t["updatedAt"] = _now_iso()
        n = t["turns"]
        if self.mode in ("never", "failed"):  # the message is taken, but no run starts
            t["run"], t["status"], t["script"] = None, "failed" if self.mode == "failed" else "idle", []
            return {"threadId": args["threadId"]}
        user = {"type": "user_message", "status": "completed", "itemId": f"u{n}", "text": args["message"]}
        failing = "fail turn" in args["message"]
        text = f"Turn {n}: {self.token} broke" if failing else f"Turn {n}: {self.reply}"
        half = len(text) // 2
        reply = [  # the turn ends on the read that completes the reply, which comes last
            [user, {"type": "command_execution", "status": "in_progress", "itemId": f"c{n}", "title": "git status"},
             {"type": "assistant_message", "status": "in_progress", "itemId": f"a{n}", "text": text[:half]}],
            [{"type": "command_execution", "status": "completed", "itemId": f"c{n}", "title": "git status"},
             {"type": "assistant_message", "status": "completed", "itemId": f"a{n}", "text": text},
             "failed" if failing else "done"]]
        mode = "approval" if "needs approval" in args["message"] else "waiting" if "needs answer" in args["message"] \
            else "background" if "needs background" in args["message"] else self.mode
        t["answered"], t["pending"] = False, 0
        if mode == "slow":
            t["script"] = [[user, {"type": "command_execution", "status": "in_progress", "itemId": f"c{n}",
                                   "title": "sleep 600"}]] + [[]] * 10000
        elif mode == "waiting":
            t["script"] = [[user, {"type": "user_input_request", "status": "in_progress", "itemId": f"q{n}",
                                   "title": "Which branch?"}], "waiting", "hold", *reply]
        elif mode == "background":
            t["script"] = [[user, {"type": "command_execution", "status": "completed", "itemId": f"b{n}",
                                   "title": "sleep 60"}], *["background"] * self.background_reads, "resume", *reply]
        elif mode == "approval":
            t["pending"] = 1
            t["script"] = [[user, {"type": "approval_request", "status": "in_progress", "itemId": f"r{n}", "title": None,
                                   "text": "Run mcp_t3-code_read_issue"}], "hold", *reply]
        else:
            t["script"] = reply
        return {"threadId": args["threadId"], "runId": t["run"]}

    def _thread_meta(self, tid: str, t: dict) -> dict:
        out = {
            "threadId": tid, "projectId": t.get("projectId"), "parentThreadId": t.get("parentThreadId"),
            "title": t.get("title") or tid, "status": t["status"], "activeRunId": t["run"],
            "latestRunId": f"run-{t['turns']}" if t["turns"] else None,
            "settled": t["settled"], "settledAt": t["settledAt"],
            "pendingRequestCount": t["pending"], "runtimeMode": t.get("runtimeMode"),
            "pendingBackgroundTasks": list(t.get("background") or []), "blockedOnThreadWait": False,
            "modelSelection": t.get("modelSelection"),
            "createdAt": t.get("createdAt"), "updatedAt": t.get("updatedAt"),
            "link": f"[x](t3-thread://v2/{ENV}/{tid})",
        }
        if t.get("pullRequest"):
            out["pullRequest"] = t["pullRequest"]
        if t.get("worktreePath"):
            out["worktreePath"] = t["worktreePath"]
        return out

    def t3_thread_list(self, args):
        """Every thread, newest first, filtered by projectId unless allProjects is set."""
        pid = None if args.get("allProjects") else args.get("projectId")
        threads = [self._thread_meta(tid, t) for tid, t in reversed(self.threads.items())
                   if pid is None or t.get("projectId") == pid]
        start = int(args.get("cursor") or 0)
        end = start + min(int(args.get("limit") or 100), self.list_page or 100)
        return {"projectId": pid, "currentThreadId": None, "nextCursor": end if end < len(threads) else None,
                "total": len(threads), "threads": threads[start:end]}

    def t3_thread_organize(self, args):
        if args.get("action") == "settle":
            self.settle(args["threadId"])
        elif args.get("action") == "unsettle":
            self.threads[args["threadId"]].update(settled=False, settledAt=None)
        return {"sequence": len(self.calls)}

    def settle(self, thread: str = "t-1"):
        """Settle a thread, as T3 Code's Settle does; each settle has its own settledAt."""
        with self.lock:
            self.settles += 1
            self.threads[thread].update(settled=True, settledAt=f"2026-12-06T00:00:{self.settles:02d}Z")

    def t3_thread_configure(self, args):
        return {"threadId": args["threadId"], "runtimeMode": args["runtimeMode"]}

    def t3_thread_interrupt(self, args):
        t = self.threads[args["threadId"]]
        t["script"], t["run"], t["status"] = ["interrupted"], None, "interrupted"
        return {"interrupted": True}

    def say(self, text: str, thread: str = "t-1", done: bool = False):
        """A message sent in T3 Code itself, not through hq web: no call is logged. With done, its turn plays out."""
        with self.lock:
            self.t3_thread_send({"threadId": thread, "message": text})
        while done and self.threads[thread]["script"][:1] not in ([], ["hold"]):
            self.t3_thread_read({"threadId": thread})

    def answer(self):
        """The human answers every pending approval or question in T3 Code: each held turn goes on."""
        with self.lock:
            for t in self.threads.values():
                for i in t["items"]:
                    if i["type"] in ("approval_request", "user_input_request") and i["status"] == "in_progress":
                        i["status"] = "completed"
                if t["pending"] or t["status"] == "waiting":
                    t["pending"], t["status"], t["answered"] = 0, "running", True

    def t3_thread_read(self, args):
        """One poll: the script's next step updates items in place, then returns those after afterPosition."""
        t = self.threads[args["threadId"]]
        step = t["script"].pop(0) if t["script"] else None
        if step == "hold" and not t.get("answered"):
            t["script"].insert(0, "hold")
        elif step == "waiting":
            t["status"] = "waiting"
        elif step == "background":  # the agent's turn ended on a wait for its own background command
            t["status"], t["run"] = "waiting", None
            t["background"] = [{"taskId": "bg1", "kind": "command", "description": "sleep 60", "awaited": True}]
        elif step == "resume":  # the command finished, and T3 Code wakes the agent in a new run
            t["status"], t["run"], t["background"] = "running", f"run-{t['turns']}-resumed", []
        elif isinstance(step, list):
            if "done" in step or "failed" in step:
                t["run"], t["status"] = None, "completed" if "done" in step else "failed"
            for item in (i for i in step if isinstance(i, dict)):
                old = next((i for i in t["items"] if i["itemId"] == item["itemId"]), None)
                if old:
                    old.update(item)
                else:
                    t["items"].append(dict(item, position=len(t["items"])))
        after = args.get("afterPosition", -1)
        cap = self.text_cap or int(args.get("maxCharsPerItem") or 500)
        if args.get("itemId"):
            offset = int(args.get("textOffset") or 0)
            target = next((i for i in t["items"] if i["itemId"] == args["itemId"]), None)
            if not target:
                items = []
            else:
                full = str(target.get("text") or "")
                chunk = full[offset:offset + cap]
                trunc = offset + len(chunk) < len(full)
                items = [dict(target, text=chunk, textTruncated=trunc,
                              nextTextOffset=(offset + len(chunk)) if trunc else None)]
            return {"thread": self._thread_meta(args["threadId"], t),
                    "items": items, "nextPosition": len(t["items"]) - 1, "hasMore": False}
        items = [i for i in t["items"] if i["position"] > after]
        more = self.page is not None and len(items) > self.page
        items = items[:self.page] if more else items
        shaped = []
        for i in items:
            full = str(i.get("text") or "")
            if len(full) > cap:
                shaped.append(dict(i, text=full[:cap], textTruncated=True, nextTextOffset=cap))
            else:
                shaped.append(dict(i, textTruncated=False, nextTextOffset=None))
        return {"thread": self._thread_meta(args["threadId"], t),
                "items": shaped, "nextPosition": items[-1]["position"] if more else len(t["items"]) - 1,
                "hasMore": more}
