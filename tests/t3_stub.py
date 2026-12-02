"""A stub T3 Code HTTP MCP endpoint for hq web's tests: JSON-RPC 2.0 over POST /mcp with a Bearer token, replies as
JSON or SSE, and an Mcp-Session-Id. Each sent message plays one scripted turn over three t3_thread_read polls.

`mode` picks the script: "reply" streams text, a tool call and the reply's text; "slow" never ends until interrupted;
"waiting" stops on a pending question; "502" fails t3_thread_launch with HTTP 502; "401" refuses every request and
echoes the token. `page` caps the items one read returns, with hasMore; `launch_delay` slows t3_thread_launch.
`calls` logs every tools/call as (name, arguments)."""
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ENV = "env-1"


class Stub:
    def __init__(self, token: str, mode: str = "reply", sse: bool = False, reply: str = "Next is org/demo#7."):
        self.token, self.mode, self.sse, self.reply = token, mode, sse, reply
        self.page = None
        self.projects_page = None
        self.text_cap = None
        self.launch_delay = 0.0
        self.calls: list[tuple[str, dict]] = []
        self.sessions: set[str] = set()
        self.projects: list[dict] = [{"projectId": "p-other", "workspaceRoot": "/elsewhere", "title": "other"}]
        self.threads: dict[str, dict] = {}
        self.lock = threading.Lock()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                stub.handle(self)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/mcp"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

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
        if r.headers.get("Authorization") != f"Bearer {self.token}" or self.mode == "401":
            return self.send(r, 401, f"bad credentials {self.token}".encode(), "text/plain")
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
            if name == "t3_thread_launch" and self.mode == "502":
                return self.send(r, 502, b"upstream T3 server is down", "text/plain")
            result = {"structuredContent": getattr(self, name)(args), "content": [{"type": "text", "text": "ok"}]}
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

    def t3_thread_launch(self, args):
        if "workspacePreparation" in args or "draft" in args:
            raise ValueError("t3_thread_launch accepts workspaceStrategy and no draft key")
        time.sleep(self.launch_delay)
        tid = f"t-{len(self.threads) + 1}"
        self.threads[tid] = {"items": [], "status": "idle", "run": None, "script": [], "turns": 0}
        return {"thread": {"threadId": tid, "link": f"[x](t3-thread://v2/{ENV}/{tid})"}}

    def link_issue(self, args):
        return {"threadId": args.get("threadId"), "url": args.get("url")}

    def t3_thread_send(self, args):
        t = self.threads[args["threadId"]]
        t["turns"] += 1
        t["run"], t["status"] = f"run-{t['turns']}", "running"
        n = t["turns"]
        user = {"type": "user_message", "status": "completed", "itemId": f"u{n}", "text": args["message"]}
        text = f"Turn {n}: {self.reply}"
        half = len(text) // 2
        if self.mode == "slow":
            t["script"] = [[user, {"type": "command_execution", "status": "in_progress", "itemId": f"c{n}",
                                   "title": "sleep 600"}]] + [[]] * 10000
        elif self.mode == "waiting":
            t["script"] = [[user, {"type": "user_input_request", "status": "in_progress", "itemId": f"q{n}",
                                   "title": "Which branch?"}], "waiting"]
        else:
            t["script"] = [  # the turn ends on the read that completes the reply, which comes last
                [user, {"type": "command_execution", "status": "in_progress", "itemId": f"c{n}", "title": "git status"},
                 {"type": "assistant_message", "status": "in_progress", "itemId": f"a{n}", "text": text[:half]}],
                [{"type": "command_execution", "status": "completed", "itemId": f"c{n}", "title": "git status"},
                 {"type": "assistant_message", "status": "completed", "itemId": f"a{n}", "text": text}, "done"]]
        return {"threadId": args["threadId"], "runId": t["run"]}

    def t3_thread_configure(self, args):
        return {"threadId": args["threadId"], "runtimeMode": args["runtimeMode"]}

    def t3_thread_interrupt(self, args):
        t = self.threads[args["threadId"]]
        t["script"], t["run"], t["status"] = ["interrupted"], None, "interrupted"
        return {"interrupted": True}

    def t3_thread_read(self, args):
        """One poll: the script's next step updates items in place, then returns those after afterPosition."""
        t = self.threads[args["threadId"]]
        step = t["script"].pop(0) if t["script"] else None
        if step == "waiting":
            t["status"] = "waiting"
        elif isinstance(step, list):
            if "done" in step:
                t["run"], t["status"] = None, "completed"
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
            return {"thread": {"threadId": args["threadId"], "status": t["status"], "activeRunId": t["run"],
                               "link": f"[x](t3-thread://v2/{ENV}/{args['threadId']})"},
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
        return {"thread": {"threadId": args["threadId"], "status": t["status"], "activeRunId": t["run"],
                           "link": f"[x](t3-thread://v2/{ENV}/{args['threadId']})"},
                "items": shaped, "nextPosition": items[-1]["position"] if more else len(t["items"]) - 1,
                "hasMore": more}
