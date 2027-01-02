"""Effective data rules enforcement across CLI, wake, web, chats, improve, and dream (#315)."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import hq
import hq_web
import pytest
import t3_stub
import test_conduct
import test_org
import test_wake
import yaml
from hq_web import chat

HQ = Path(hq.__file__).resolve()
REPO = Path(__file__).resolve().parent.parent


POLICY_CONDUCTOR = """import json, os, sys
argv = sys.argv[1:]
if "--help" in argv:
    print("usage: conductor [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}] [--lane L] [--selection-policy P] [--policy F]")
    sys.exit(0)
policy_path = argv[argv.index("--policy") + 1] if "--policy" in argv else None
policy_data = json.load(open(policy_path, encoding="utf-8")) if policy_path and os.path.isfile(policy_path) else None
entry = {
    "argv": argv,
    "policy_path": policy_path,
    "policy": policy_data,
    "jflow_config": os.environ.get("JFLOW_CONFIG"),
}
with open(os.environ["POLICY_CALLS"], "a", encoding="utf-8") as f:
    f.write(json.dumps(entry) + "\\n")
sys.exit(int(os.environ.get("POLICY_EXIT", "0")))
"""

LEGACY_CONDUCTOR = POLICY_CONDUCTOR.replace(" [--policy F]", "")


@pytest.fixture(autouse=True)
def _policy_env(tmp_path, monkeypatch):
    bins = tmp_path / "policy-gh-bin"
    bins.mkdir()
    (bins / "gh").write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "a = sys.argv[1:]\n"
        "if a[:1] == ['api'] and len(a) >= 2 and a[1].startswith('repos/') and a[1].count('/') == 2:\n"
        "    print(json.dumps({'visibility': 'public', 'private': False, 'default_branch': 'main'}))\n"
        "    sys.exit(0)\n"
        "if a[:2] == ['issue', 'view']:\n"
        "    print(json.dumps({'labels': []}))\n"
        "    sys.exit(0)\n"
        "sys.exit('gh: offline stub')\n",
        encoding="utf-8",
    )
    (bins / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bins}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


class _LoopbackServer:
    """Minimal local HTTP server supporting HEAD/GET, optional redirect, and Jev POST request counting."""

    def __init__(self, *, redirect_to: str | None = None):
        self.redirect_to = redirect_to
        self.requests: list[tuple[str, str, bytes]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _record(self, method: str) -> bytes:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                outer.requests.append((method, self.path, body))
                return body

            def do_HEAD(self):
                self._record("HEAD")
                if outer.redirect_to:
                    self.send_response(302)
                    self.send_header("Location", outer.redirect_to)
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()

            def do_GET(self):
                self._record("GET")
                if outer.redirect_to:
                    self.send_response(302)
                    self.send_header("Location", outer.redirect_to)
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()

            def do_POST(self):
                self._record("POST")
                payload = json.dumps({
                    "answers": {
                        "forward": {"choice": "jflow", "confidence": 0.95, "probabilities": {"jflow": 0.95}},
                        "reverse": {"choice": "jflow", "confidence": 0.95, "probabilities": {"jflow": 0.95}},
                    },
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def _write_conductor(path: Path, *, legacy: bool = False) -> Path:
    path.write_text(LEGACY_CONDUCTOR if legacy else POLICY_CONDUCTOR, encoding="utf-8")
    return path


def _read_calls(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _make_factory(
    ws: Path,
    name: str,
    repos: list[str],
    *,
    jev: bool,
    hosted_agents: bool,
    repo_rules: dict | None = None,
    hq_repo: str | None = None,
    build_seat: dict | None = None,
    check_seat: dict | None = None,
    spec_seat: dict | None = None,
) -> Path:
    root = ws / "work" / name
    root.mkdir(parents=True, exist_ok=True)
    cfg: dict = {
        "schema_version": 1,
        "name": name,
        "gate_label": "needs-human",
        "gate_column": "Escalated",
        "jev": jev,
        "hosted_agents": hosted_agents,
        "repos": repos,
        "lanes": hq.DEFAULT_LANES,
        "default_lane": "jflow",
    }
    if repo_rules is not None:
        cfg["repo_rules"] = repo_rules
    if hq_repo is not None:
        cfg["hq"] = hq_repo
    (root / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    (root / "AGENTS.md").write_text(f"# {name}\n", encoding="utf-8")
    for sub in ("agents", "harnesses"):
        dst = root / sub
        if not dst.exists():
            import shutil

            shutil.copytree(REPO / sub, dst)
    b = build_seat or {
        "role": "builder", "harness": "claude-code", "model": "claude-opus-5-5",
        "vendor": "anthropic", "effort": "high", "fallback": None,
    }
    c = check_seat or {
        "role": "checker", "harness": "codex", "model": "gpt-6.1-sol",
        "vendor": "openai", "effort": "high", "fallback": None,
    }
    s = spec_seat or {
        "role": "builder", "harness": "claude-code", "model": "claude-opus-5-5",
        "vendor": "anthropic", "effort": "high", "fallback": None,
    }
    roster = {
        "schema_version": 1,
        "different_vendors": True,
        "seats": {"spec": s, "build": b, "check": c},
    }
    (root / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
    if not (root / ".git").exists():
        test_org.git(root, "init", "-q", "-b", "main")
        test_org.git(root, "remote", "add", "origin", f"https://github.com/acme/{name}.git")
        test_org.git(root, "add", ".")
        test_org.git(root, "commit", "-qm", "init")
    return root


def _run_hq(*args: str, cwd: Path, env: dict[str, str] | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    merged = dict(os.environ)
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, str(HQ), *args],
        capture_output=True, text=True, cwd=cwd, env=merged, input=stdin,
    )


def _http(url: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


# ---------------------------------------------------------------- Proof row 1

def test_two_factories_enforce_opposite_rules_and_match_inspection(tmp_path, monkeypatch):
    """Proof row 1: two factories with opposite jev/hosted_agents rules match inspection and enforce on launch."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")

    demo = test_conduct.target_repo(tmp_path / "work" / "demo", "acme/demo")
    perm = _make_factory(tmp_path, "perm", ["acme/demo"], jev=True, hosted_agents=True)
    rest = _make_factory(tmp_path, "rest", ["acme/demo"], jev=False, hosted_agents=False)
    for f in (perm, rest):
        (f / ".hq").mkdir(exist_ok=True)
        (f / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")

    cond = _write_conductor(tmp_path / "conductor.py")
    calls = tmp_path / "calls.jsonl"
    host_cfg = tmp_path / "conductor-config.json"
    host_cfg.write_text(json.dumps({
        "schema_version": 1,
        "jev": {"enabled": True, "model": "jev-1.13.0", "act_above": 0.7, "vendor": None},
    }), encoding="utf-8")
    env = {"POLICY_CALLS": str(calls), "CONDUCTOR_CONFIG": str(host_cfg), "TYPESAFE_API_KEY": "fake-key-value"}

    p_ins = _run_hq("policy", "acme/demo#1", "--conductor", str(cond), "--json", cwd=perm, env=env)
    r_ins = _run_hq("policy", "acme/demo#1", "--conductor", str(cond), "--json", cwd=rest, env=env)
    assert p_ins.returncode == 0 and r_ins.returncode == 0, p_ins.stderr + r_ins.stderr
    p_data, r_data = json.loads(p_ins.stdout), json.loads(r_ins.stdout)
    assert p_data["allowed"] is True
    assert p_data["conductor_policy"]["permissions"]["jev"] is True
    assert p_data["conductor_policy"]["permissions"]["hosted_agents"] is True
    assert r_data["allowed"] is False
    assert r_data["conductor_policy"]["permissions"]["jev"] is False
    assert r_data["conductor_policy"]["permissions"]["hosted_agents"] is False

    p_dry = _run_hq("conduct", "acme/demo#1", "--conductor", str(cond), "--dry-run", "--json", cwd=perm, env=env)
    r_dry = _run_hq("conduct", "acme/demo#1", "--conductor", str(cond), "--dry-run", "--json", cwd=rest, env=env)
    assert p_dry.returncode == 0 and json.loads(p_dry.stdout)["allowed"] is True
    assert r_dry.returncode == 1 and json.loads(r_dry.stdout)["allowed"] is False

    p_run = _run_hq("conduct", "acme/demo#1", "--conductor", str(cond), cwd=perm, env=env)
    assert p_run.returncode == 0, p_run.stderr
    launched = _read_calls(calls)
    assert len(launched) == 1
    assert launched[0]["policy"] == p_data["conductor_policy"]
    assert not Path(launched[0]["policy_path"]).resolve().is_relative_to(demo.resolve())

    r_run = _run_hq("conduct", "acme/demo#2", "--conductor", str(cond), cwd=rest, env=env)
    assert r_run.returncode == 1 and "policy denied" in r_run.stderr
    assert len(_read_calls(calls)) == 1


# ---------------------------------------------------------------- Proof row 2

def test_jev_disabled_blocks_route_conduct_wake_and_web(tmp_path, monkeypatch):
    """Proof row 2: disabling jev blocks hq route --suggest and passes permissions.jev: false on conduct/wake/web."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")

    jev_srv = _LoopbackServer()
    try:
        demo = test_conduct.target_repo(tmp_path / "work" / "demo", "acme/demo")
        jev_off = _make_factory(tmp_path, "jev-off", ["acme/demo"], jev=False, hosted_agents=True)
        jev_on = _make_factory(tmp_path, "jev-on", ["acme/demo"], jev=True, hosted_agents=True)
        for f in (jev_off, jev_on):
            (f / ".hq").mkdir(exist_ok=True)
            (f / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")

        cond = _write_conductor(tmp_path / "conductor.py")
        calls = tmp_path / "calls.jsonl"
        host_cfg = tmp_path / "cond.json"
        host_cfg.write_text(json.dumps({
            "schema_version": 1,
            "jev": {"enabled": True, "model": "jev-1.13.0", "act_above": 0.7, "vendor": None},
        }), encoding="utf-8")
        env = {
            "POLICY_CALLS": str(calls),
            "CONDUCTOR_CONFIG": str(host_cfg),
            "TYPESAFE_API_KEY": "fake-jev-key",
            "HQ_JEV_URL": jev_srv.url,
        }

        # 1. hq route --suggest blocked with 0 HTTP requests on jev-off, succeeds on jev-on
        r_off = _run_hq("route", "--suggest", "--title", "t", "--body-file", "-", cwd=jev_off, env=env, stdin="body")
        assert r_off.returncode == 1 and "jev" in r_off.stderr.lower()
        assert len(jev_srv.requests) == 0

        r_on = _run_hq("route", "--suggest", "--title", "t", "--body-file", "-", cwd=jev_on, env=env, stdin="body")
        assert r_on.returncode == 0, r_on.stderr
        assert len(jev_srv.requests) == 1

        # 2. hq conduct on jev-off passes --policy outside repo/.git with permissions.jev: false
        c_off = _run_hq("conduct", "acme/demo#10", "--conductor", str(cond), cwd=jev_off, env=env)
        assert c_off.returncode == 0, c_off.stderr
        [call] = _read_calls(calls)
        assert call["policy"]["permissions"]["jev"] is False
        assert call["policy"]["permissions"]["hosted_agents"] is True
        pp = Path(call["policy_path"]).resolve()
        assert not pp.is_relative_to(demo.resolve()) and ".git" not in pp.parts

        # 3. hq web POST /api/threads passes --policy with permissions.jev: false
        monkeypatch.setenv("POLICY_CALLS", str(calls))
        monkeypatch.setenv("CONDUCTOR_CONFIG", str(host_cfg))
        a = argparse.Namespace(root=str(jev_off), conductor=str(cond), config=None, jflow=None,
                               chat_permissions=None, hq=None)
        console = hq_web.Console(hq, a, chat.discover(hq, jev_off.resolve(), [], []))
        server = ThreadingHTTPServer(("127.0.0.1", 0), hq_web.Handler)
        server.console, server.allowed_hosts = console, set()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            port = server.server_address[1]
            status, _ = _http(f"http://127.0.0.1:{port}/api/threads", "POST", {"target": "acme/demo#11"})
            assert status == 202
            for _ in range(50):
                if len(_read_calls(calls)) >= 2:
                    break
                import time

                time.sleep(0.05)
            web_calls = _read_calls(calls)
            assert len(web_calls) == 2
            assert web_calls[1]["policy"]["permissions"]["jev"] is False
            assert not Path(web_calls[1]["policy_path"]).resolve().is_relative_to(demo.resolve())
        finally:
            server.shutdown()
            server.server_close()
            console.stop_all()

        # 4. hq wake on jev-off passes --policy with permissions.jev: false
        wake_dir = tmp_path / "wake"
        wake_dir.mkdir()
        w = test_wake.WakeEnv(wake_dir, ["org/demo"], wake_cfg={"enabled": True, "max_active": 1})
        w_cfg = yaml.safe_load((w.inst / "hq.yml").read_text(encoding="utf-8"))
        w_cfg.update(jev=False, hosted_agents=True)
        (w.inst / "hq.yml").write_text(yaml.safe_dump(w_cfg, sort_keys=False), encoding="utf-8")
        w.conductor.write_text(POLICY_CONDUCTOR, encoding="utf-8")
        st = w.read_gh_state()
        st["repos"]["org/demo"]["issues"].append(test_wake.make_issue(1, "Fix bug", labels=["ready-for-agent"]))
        st["repos"]["org/demo"]["comments"].extend(test_wake.make_spec_comments(10, "org/demo", 1))
        w.write_gh_state(st)
        w_calls = tmp_path / "wake-calls.jsonl"
        w_res = w.run("wake", "--json", extra_env={"POLICY_CALLS": str(w_calls), "CONDUCTOR_CONFIG": str(host_cfg)})
        assert w_res.returncode == 0, w_res.stdout + w_res.stderr
        [w_call] = _read_calls(w_calls)
        assert w_call["policy"]["permissions"]["jev"] is False
    finally:
        jev_srv.close()


# ---------------------------------------------------------------- Proof row 3

def test_hosted_agents_false_local_loopback_route_vs_disallowed(tmp_path, monkeypatch):
    """Proof row 3: verified loopback local_only route succeeds while hosted, fallback, redirecting, and antigravity fail."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")

    ok_srv = _LoopbackServer()
    redir_srv = _LoopbackServer(redirect_to="https://api.example.com/v1")
    try:
        demo = test_conduct.target_repo(tmp_path / "work" / "demo", "acme/demo")
        cond = _write_conductor(tmp_path / "conductor.py")
        calls = tmp_path / "calls.jsonl"

        fac = _make_factory(tmp_path, "local-fac", ["acme/demo"], jev=False, hosted_agents=False)
        (fac / ".hq").mkdir(exist_ok=True)
        (fac / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")

        # Verified loopback routes for both claude (ANTHROPIC_BASE_URL) and codex (config-bound) -> succeeds
        good_cfg = tmp_path / "good-routes.json"
        good_cfg.write_text(json.dumps({
            "schema_version": 1,
            "routes": {
                "anthropic": {"local_only": True, "cli": "claude", "endpoint": ok_srv.url,
                              "endpoint_env": "ANTHROPIC_BASE_URL"},
                "openai": {"local_only": True, "cli": "codex", "endpoint": ok_srv.url},
            },
        }), encoding="utf-8")
        r_ok = _run_hq(
            "conduct", "acme/demo#1", "--conductor", str(cond), "--config", str(good_cfg),
            cwd=fac, env={"POLICY_CALLS": str(calls)},
        )
        assert r_ok.returncode == 0, r_ok.stderr
        assert len(_read_calls(calls)) == 1 and _read_calls(calls)[0]["policy"]["permissions"]["hosted_agents"] is False

        # Hosted primary (no local routes) -> fails with 0 conductor calls
        r_hosted = _run_hq("conduct", "acme/demo#2", "--conductor", str(cond), cwd=fac, env={"POLICY_CALLS": str(calls)})
        assert r_hosted.returncode == 1 and "hosted_agents" in r_hosted.stderr
        assert len(_read_calls(calls)) == 1

        # Redirecting loopback route -> fails
        redir_cfg = tmp_path / "redir-routes.json"
        redir_cfg.write_text(json.dumps({
            "schema_version": 1,
            "routes": {
                "anthropic": {"local_only": True, "cli": "claude", "endpoint": redir_srv.url,
                              "endpoint_env": "ANTHROPIC_BASE_URL"},
                "openai": {"local_only": True, "cli": "codex", "endpoint": ok_srv.url},
            },
        }), encoding="utf-8")
        r_redir = _run_hq(
            "conduct", "acme/demo#3", "--conductor", str(cond), "--config", str(redir_cfg),
            cwd=fac, env={"POLICY_CALLS": str(calls)},
        )
        assert r_redir.returncode == 1 and "redirect" in r_redir.stderr
        assert len(_read_calls(calls)) == 1

        # Non-loopback route -> fails
        remote_cfg = tmp_path / "remote-routes.json"
        remote_cfg.write_text(json.dumps({
            "schema_version": 1,
            "routes": {
                "anthropic": {"local_only": True, "cli": "claude", "endpoint": "https://api.example.com",
                              "endpoint_env": "ANTHROPIC_BASE_URL"},
                "openai": {"local_only": True, "cli": "codex", "endpoint": ok_srv.url},
            },
        }), encoding="utf-8")
        r_remote = _run_hq(
            "conduct", "acme/demo#4", "--conductor", str(cond), "--config", str(remote_cfg),
            cwd=fac, env={"POLICY_CALLS": str(calls)},
        )
        assert r_remote.returncode == 1 and "loopback" in r_remote.stderr
        assert len(_read_calls(calls)) == 1

        # Local primary with hosted fallback (antigravity) -> fails before launch
        roster = yaml.safe_load((fac / "roster.yml").read_text(encoding="utf-8"))
        roster["seats"]["build"]["fallback"] = {
            "harness": "antigravity", "model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None,
        }
        (fac / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
        r_fb = _run_hq(
            "conduct", "acme/demo#5", "--conductor", str(cond), "--config", str(good_cfg),
            cwd=fac, env={"POLICY_CALLS": str(calls)},
        )
        assert r_fb.returncode == 1 and "build.fallback" in r_fb.stderr
        assert len(_read_calls(calls)) == 1

        # Wake refuses before claiming any lease when hosted_agents: false has no local route
        wake_dir = tmp_path / "wake-local"
        wake_dir.mkdir()
        w = test_wake.WakeEnv(wake_dir, ["org/demo"], wake_cfg={"enabled": True, "max_active": 1})
        w_cfg = yaml.safe_load((w.inst / "hq.yml").read_text(encoding="utf-8"))
        w_cfg.update(jev=False, hosted_agents=False)
        (w.inst / "hq.yml").write_text(yaml.safe_dump(w_cfg, sort_keys=False), encoding="utf-8")
        w.conductor.write_text(POLICY_CONDUCTOR, encoding="utf-8")
        w.write_gh_state({
            **w.read_gh_state(),
            "repos": {"org/demo": {
                "issues": [{"number": 1, "title": "Fix", "state": "open", "body": "",
                            "labels": [{"name": "ready-for-agent"}]}],
                "pulls": [],
                "comments": {"1": [{"id": 10, "user": {"login": "tester"},
                                    "body": "<!-- jflow:spec v1 -->\n# s\nStatus: ready\n## Proof\n| # | Claim | Surface | Check | Pass signal | Kind | Base |\n|---|---|---|---|---|---|---|\n| 1 | c | s | k | p | new | red |\n"}]},
                "default_branch": "main",
            }},
        })
        w_calls = tmp_path / "wake-local-calls.jsonl"
        w_res = w.run("wake", "--json", extra_env={"POLICY_CALLS": str(w_calls)})
        assert w_res.returncode == 1
        assert _read_calls(w_calls) == []
        # Zero wake leases written to gh state
        issue_comments = w.read_gh_state()["repos"]["org/demo"]["comments"]["1"]
        assert not any("hq-wake:lease" in (c.get("body") or "") for c in issue_comments)
    finally:
        ok_srv.close()
        redir_srv.close()


# ---------------------------------------------------------------- Proof row 4

def test_web_chats_t3_open_and_start_run_enforce_policy_and_mid_session_tightening(tmp_path, monkeypatch):
    """Proof row 4: direct ACP chats, T3 chats, Open in T3, and Start run enforce hosted_agents on creation and every turn."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")

    demo_a = test_conduct.target_repo(tmp_path / "work" / "repo-a", "acme/repo-a")
    demo_b = test_conduct.target_repo(tmp_path / "work" / "repo-b", "acme/repo-b")
    perm = _make_factory(tmp_path, "perm", ["acme/repo-a"], jev=True, hosted_agents=True)
    rest = _make_factory(tmp_path, "rest", ["acme/repo-b"], jev=False, hosted_agents=False)
    (perm / ".hq").mkdir(exist_ok=True)
    (perm / ".hq" / "repos.yml").write_text(f"acme/repo-a: {demo_a}\n", encoding="utf-8")
    (rest / ".hq").mkdir(exist_ok=True)
    (rest / ".hq" / "repos.yml").write_text(f"acme/repo-b: {demo_b}\n", encoding="utf-8")

    # Fake ACP binary that logs every launch
    acp_log = tmp_path / "acp.jsonl"
    bins = tmp_path / "bin"
    bins.mkdir()
    (bins / "claude-agent-acp").write_text(
        f"#!/bin/sh\n"
        f"echo spawned >> {acp_log}\n"
        f"exec {sys.executable} {REPO / 'tests' / 'acp_stub.py'} \"$@\"\n",
        encoding="utf-8",
    )
    (bins / "claude-agent-acp").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bins}{os.pathsep}{os.environ['PATH']}")
    cond = _write_conductor(tmp_path / "conductor.py")

    # Part A: Direct ACP server with both factories
    a = argparse.Namespace(root=str(perm), factory=[str(rest)], conductor=str(cond), config=None,
                           jflow=None, chat_permissions="auto", hq=None)
    console = hq_web.Console(hq, a, chat.discover(hq, perm.resolve(), [str(rest)], []))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), hq_web.Handler)
    srv.console, srv.allowed_hosts = console, set()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        # Restricted factory rejected before spawning ACP
        code, body = _http(f"{base}/api/chats", "POST", {"factory": "rest", "text": "hello"})
        assert code == 403 and body.get("capability") == "hosted_agents"
        assert not acp_log.exists()

        # Permissive factory creates chat
        code, created = _http(f"{base}/api/chats", "POST", {"factory": "perm", "text": "hello"})
        assert code == 201
        cid = created["id"]
        # Wait for first turn to settle
        for _ in range(60):
            _, cur = _http(f"{base}/api/chats/{cid}")
            if cur["status"] in ("idle", "failed"):
                break
            import time

            time.sleep(0.05)
        before_spawns = len(acp_log.read_text().splitlines()) if acp_log.exists() else 0
        assert before_spawns == 1

        # Tighten permissive factory to hosted_agents: false mid-session -> next turn returns 403 with 0 new calls
        p_cfg = yaml.safe_load((perm / "hq.yml").read_text(encoding="utf-8"))
        p_cfg["hosted_agents"] = False
        (perm / "hq.yml").write_text(yaml.safe_dump(p_cfg, sort_keys=False), encoding="utf-8")
        code, body = _http(f"{base}/api/chats/{cid}/messages", "POST", {"text": "second turn"})
        assert code == 403 and body.get("capability") == "hosted_agents"
        assert len(acp_log.read_text().splitlines()) == before_spawns
    finally:
        srv.shutdown()
        srv.server_close()
        console.stop_all()

    # Restore perm to hosted_agents: true for Part B: T3 Code backend
    p_cfg = yaml.safe_load((perm / "hq.yml").read_text(encoding="utf-8"))
    p_cfg["hosted_agents"] = True
    (perm / "hq.yml").write_text(yaml.safe_dump(p_cfg, sort_keys=False), encoding="utf-8")

    t3 = t3_stub.Stub(token="test-t3-tok")
    try:
        monkeypatch.setenv("HQ_T3_TOKEN", "test-t3-tok")
        found = hq_web.t3.settings(hq, t3.url, {})
        monkeypatch.setattr(hq_web.t3, "CONVERSATIONS", True)  # off in hq web until #397
        console2 = hq_web.Console(hq, a, chat.discover(hq, perm.resolve(), [str(rest)], []), "auto", found)
        srv2 = ThreadingHTTPServer(("127.0.0.1", 0), hq_web.Handler)
        srv2.console, srv2.allowed_hosts = console2, set()
        threading.Thread(target=srv2.serve_forever, daemon=True).start()
        try:
            base2 = f"http://127.0.0.1:{srv2.server_address[1]}"
            # Restricted factory denied before calling t3_thread_launch or t3_thread_send
            code, _ = _http(f"{base2}/api/chats", "POST", {"factory": "rest", "text": "hello"})
            assert code == 403
            code, _ = _http(f"{base2}/api/threads/acme/repo-b/5/t3", "POST", {"factory": "rest"})
            assert code == 403
            assert not any(name in ("t3_thread_launch", "t3_thread_send") for name in t3.names())

            # Permissive factory succeeds
            code, c2 = _http(f"{base2}/api/chats", "POST", {"factory": "perm", "text": "hello"})
            assert code == 201
            cid2 = c2["id"]
            for _ in range(60):
                _, cur = _http(f"{base2}/api/chats/{cid2}")
                if cur["status"] in ("idle", "failed"):
                    break
                import time

                time.sleep(0.05)
            sends_before = t3.names().count("t3_thread_send")
            assert sends_before == 1

            # Tighten perm to hosted_agents: false -> next T3 turn returns 403 with 0 new t3_thread_send calls
            p_cfg["hosted_agents"] = False
            (perm / "hq.yml").write_text(yaml.safe_dump(p_cfg, sort_keys=False), encoding="utf-8")
            code, _ = _http(f"{base2}/api/chats/{cid2}/messages", "POST", {"text": "after tighten"})
            assert code == 403
            assert t3.names().count("t3_thread_send") == sends_before

            # Start run card also blocked when tightened
            live = console2.chat(cid2)
            with live.cond:
                live.cards["start_1"] = {
                    "id": "start_1", "kind": "start", "state": "waiting",
                    "target": "acme/repo-a#5", "factory_name": "perm",
                }
            code, _ = _http(f"{base2}/api/chats/{cid2}/start", "POST", {"card": "start_1"})
            assert code == 403
            assert t3.names().count("t3_thread_send") == sends_before
        finally:
            srv2.shutdown()
            srv2.server_close()
            console2.stop_all()
    finally:
        t3.close()


# ---------------------------------------------------------------- Proof row 5

def test_improve_and_dream_enforce_hosted_agents_across_modes(tmp_path, monkeypatch):
    """Proof row 5: hq improve and hq brain dream enforce hosted_agents per factory, --repo, --mock, and --all-factories."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")

    bin_calls = tmp_path / "cli-calls.jsonl"
    bins = tmp_path / "bins"
    bins.mkdir()
    for name in ("claude", "codex", "agy", "copilot"):
        (bins / name).write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            f"with open({str(bin_calls)!r}, 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps({{'bin': {name!r}, 'argv': sys.argv[1:]}}) + '\\n')\n"
            "sys.exit(0)\n",
            encoding="utf-8",
        )
        (bins / name).chmod(0o755)
    env = {"PATH": f"{bins}{os.pathsep}{os.environ['PATH']}"}

    # 1. hq improve refuses restricted factory with 0 binary calls
    demo = test_conduct.target_repo(tmp_path / "work" / "demo", "acme/demo")
    rest = _make_factory(tmp_path, "rest-imp", ["acme/demo"], jev=False, hosted_agents=False)
    (rest / ".hq").mkdir(exist_ok=True)
    (rest / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")
    r_imp = _run_hq("improve", cwd=rest, env=env)
    assert r_imp.returncode == 1 and "hosted_agents" in r_imp.stderr
    assert _read_calls(bin_calls) == []

    # 2. hq brain dream across single-factory, --repo, --mock, and --all-factories
    stub_brain = tmp_path / "stub_brain.py"
    dream_log = tmp_path / "dream.jsonl"
    stub_brain.write_text(
        "import json, os, subprocess, sys\n"
        f"with open({str(dream_log)!r}, 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if 'dream' in sys.argv and '--mock' not in sys.argv and '--dry-run' not in sys.argv:\n"
        "    subprocess.run(['claude', '-p', 'dream'], check=True)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )

    # Two factories under an HQ that allows hosted_agents: true; factory A tightens to false, factory B keeps true
    fac_a = _make_factory(tmp_path, "fac-a", ["acme/demo"], jev=True, hosted_agents=False)
    fac_b = _make_factory(tmp_path, "fac-b", ["acme/demo"], jev=True, hosted_agents=True,
                          repo_rules={"acme/demo": {"hosted_agents": False}})
    for f in (fac_a, fac_b):
        (f / "brain" / "raw").mkdir(parents=True)
        cfg = yaml.safe_load((f / "hq.yml").read_text(encoding="utf-8"))
        cfg["brain"] = "brain"
        (f / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        (f / ".hq").mkdir(exist_ok=True)
        (f / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")
    (demo / "brain" / "raw").mkdir(parents=True)

    # Single-factory restricted -> refuses with 0 calls
    r_a = _run_hq("brain", "--brain-script", str(stub_brain), "dream", cwd=fac_a, env=env)
    assert r_a.returncode == 1 and "hosted_agents" in r_a.stderr
    assert _read_calls(bin_calls) == []

    # --mock on restricted factory -> runs without hosted binary calls
    r_mock = _run_hq("brain", "--brain-script", str(stub_brain), "dream", "--mock", cwd=fac_a, env=env)
    assert r_mock.returncode == 0, r_mock.stderr
    assert _read_calls(bin_calls) == []

    # --repo with repo_rules hosted_agents: false on permissive factory -> refuses with 0 calls
    r_repo = _run_hq("brain", "--brain-script", str(stub_brain), "dream", "--repo", "acme/demo", cwd=fac_b, env=env)
    assert r_repo.returncode == 1 and "hosted_agents" in r_repo.stderr
    assert _read_calls(bin_calls) == []

    # --all-factories enforces each factory independently: fac-a denied, fac-b runs
    hq_dir = test_org.make_hq(tmp_path / "work" / "hq-org", ["acme/fac-a", "acme/fac-b"], jev=True, hosted_agents=True)
    fcfg = hq.factories_file()
    fcfg.parent.mkdir(parents=True, exist_ok=True)
    fcfg.write_text(yaml.safe_dump({
        "hq": str(hq_dir),
        "paths": {"acme/fac-a": str(fac_a), "acme/fac-b": str(fac_b)},
    }), encoding="utf-8")
    r_all = _run_hq("brain", "--brain-script", str(stub_brain), "dream", "--all-factories", cwd=fac_b, env=env)
    assert r_all.returncode == 1 and "fac-a" in r_all.stderr
    # Only fac-b invoked claude (once); fac-a had 0 calls
    assert len(_read_calls(bin_calls)) == 1


# ---------------------------------------------------------------- Proof row 6

def test_repo_rules_tightening_inheritance_and_validation(tmp_path, monkeypatch):
    """Proof row 6: repo_rules tightens Repo A, inherits on Repo B, and fails check all / runtime on widening/unconnected."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")

    jev_srv = _LoopbackServer()
    try:
        repo_a = test_conduct.target_repo(tmp_path / "work" / "repo-a", "acme/repo-a")
        repo_b = test_conduct.target_repo(tmp_path / "work" / "repo-b", "acme/repo-b")
        fac = _make_factory(
            tmp_path, "multi", ["acme/repo-a", "acme/repo-b"],
            jev=True, hosted_agents=True,
            repo_rules={"acme/repo-a": {"jev": False, "hosted_agents": False}},
        )
        (fac / ".hq").mkdir(exist_ok=True)
        (fac / ".hq" / "repos.yml").write_text(f"acme/repo-a: {repo_a}\nacme/repo-b: {repo_b}\n", encoding="utf-8")

        cond = _write_conductor(tmp_path / "conductor.py")
        calls = tmp_path / "calls.jsonl"
        env = {"POLICY_CALLS": str(calls), "TYPESAFE_API_KEY": "fake-key", "HQ_JEV_URL": jev_srv.url}

        assert _run_hq("check", "all", cwd=fac).returncode == 0

        # Repo A denied, Repo B inherits true and succeeds
        assert _run_hq("conduct", "acme/repo-a#1", "--conductor", str(cond), cwd=fac, env=env).returncode == 1
        assert _read_calls(calls) == []
        assert _run_hq("conduct", "acme/repo-b#1", "--conductor", str(cond), cwd=fac, env=env).returncode == 0
        assert len(_read_calls(calls)) == 1

        # hq route --suggest --repo enforces repo_rules
        assert _run_hq("route", "--suggest", "--repo", "acme/repo-a", "--title", "t", "--body-file", "-",
                       cwd=fac, env=env, stdin="b").returncode == 1
        assert len(jev_srv.requests) == 0
        assert _run_hq("route", "--suggest", "--repo", "acme/repo-b", "--title", "t", "--body-file", "-",
                       cwd=fac, env=env, stdin="b").returncode == 0
        assert len(jev_srv.requests) == 1

        # Widening, unconnected, and malformed repo_rules fail check all and never widen runtime policy
        base_cfg = yaml.safe_load((fac / "hq.yml").read_text(encoding="utf-8"))
        for bad_patch, expected in (
            ({"jev": False, "repo_rules": {"acme/repo-a": {"jev": True}}}, "cannot widen"),
            ({"repo_rules": {"acme/unconnected": {"jev": False}}}, "is not in hq.yml repos"),
            ({"repo_rules": {"acme/repo-a": {"jev": "no"}}}, "must be true or false"),
            ({"repo_rules": ["acme/repo-a"]}, "must be a map"),
        ):
            (fac / "hq.yml").write_text(yaml.safe_dump({**base_cfg, **bad_patch}, sort_keys=False), encoding="utf-8")
            chk = _run_hq("check", "all", cwd=fac)
            assert chk.returncode == 1 and expected in chk.stdout, chk.stdout + chk.stderr
            rt = _run_hq("conduct", "acme/repo-a#2", "--conductor", str(cond), cwd=fac, env=env)
            assert rt.returncode == 1
    finally:
        jev_srv.close()


# ---------------------------------------------------------------- Proof row 7

def test_inherited_config_pinned_trials_and_monotonic_run_ceiling(tmp_path, monkeypatch):
    """Proof row 7: inherited configs, repo-local --config, pinned hosted trials, mid-run tightening & non-widening loosening."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")

    demo = test_conduct.target_repo(tmp_path / "work" / "demo", "acme/demo")
    cond = _write_conductor(tmp_path / "conductor.py")
    calls = tmp_path / "calls.jsonl"
    fac = _make_factory(tmp_path, "fac", ["acme/demo"], jev=True, hosted_agents=True)
    (fac / ".hq").mkdir(exist_ok=True)
    (fac / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")

    # 1. Repo-local --config (inside repo and inside .git) rejected before launch
    in_repo = demo / "cond.json"
    in_repo.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    in_git = demo / ".git" / "cond.json"
    in_git.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    for bad_cfg in (in_repo, in_git):
        r = _run_hq("conduct", "acme/demo#1", "--conductor", str(cond), "--config", str(bad_cfg),
                    cwd=fac, env={"POLICY_CALLS": str(calls)})
        assert r.returncode == 1 and "inside repository or git directory" in r.stderr
        assert _read_calls(calls) == []

    # 2. Inherited $JFLOW_CONFIG and repo .jflow/config.json cannot bypass hosted_agents: false
    fac_no_roster = _make_factory(tmp_path, "noroster", ["acme/demo"], jev=False, hosted_agents=False)
    (fac_no_roster / "roster.yml").unlink()
    (fac_no_roster / ".hq").mkdir(exist_ok=True)
    (fac_no_roster / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")
    inh = tmp_path / "inherited-jflow.json"
    inh.write_text(json.dumps({
        "schema_version": 1,
        "seats": {"build": {"model": "claude-opus-5-5", "vendor": "anthropic", "effort": "high", "fallback": None}},
    }), encoding="utf-8")
    r_inh = _run_hq("conduct", "acme/demo#2", "--conductor", str(cond),
                    cwd=fac_no_roster, env={"POLICY_CALLS": str(calls), "JFLOW_CONFIG": str(inh)})
    assert r_inh.returncode == 1 and "hosted_agents" in r_inh.stderr
    assert _read_calls(calls) == []

    # 3. Pinned hosted challenger trial cannot bypass hosted_agents: false
    wt, _ = hq.jflow_worktree(demo, "acme/demo", 3)
    folder = hq.run_dir(wt, 3)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / hq.TRIAL_PIN).write_text(json.dumps({
        "trial_id": "t1", "arm": "challenger", "reason": "r", "lane": "jflow", "selection_policy": "challenger",
    }), encoding="utf-8")
    (folder / hq.TRIAL_CONFIG).write_text(json.dumps({
        "schema_version": 1, "different_vendors": True,
        "seats": {
            "build": {"model": "gemini-4-neon", "vendor": "google", "effort": "high", "fallback": None},
            "check": {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high", "fallback": None},
        },
    }), encoding="utf-8")
    r_pin = _run_hq("conduct", "acme/demo#3", "--conductor", str(cond),
                    cwd=fac_no_roster, env={"POLICY_CALLS": str(calls)})
    assert r_pin.returncode == 1 and "hosted_agents" in r_pin.stderr
    assert _read_calls(calls) == []

    # 4. Mid-run tightening between stop (exit 2) and --answer
    r_stop = _run_hq("conduct", "acme/demo#4", "--conductor", str(cond),
                     cwd=fac, env={"POLICY_CALLS": str(calls), "POLICY_EXIT": "2"})
    assert r_stop.returncode == 2, r_stop.stderr
    assert _read_calls(calls)[-1]["policy"]["permissions"]["jev"] is True

    # Tighten jev -> false: resume passes tighter --policy with jev: false
    cfg = yaml.safe_load((fac / "hq.yml").read_text(encoding="utf-8"))
    cfg["jev"] = False
    (fac / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    r_ans = _run_hq("conduct", "acme/demo#4", "--conductor", str(cond), "--answer", "yes",
                    cwd=fac, env={"POLICY_CALLS": str(calls), "POLICY_EXIT": "2"})
    assert r_ans.returncode == 2, r_ans.stderr
    assert _read_calls(calls)[-1]["policy"]["permissions"]["jev"] is False

    # Now loosen jev back to true: saved run ceiling keeps jev: false!
    cfg["jev"] = True
    (fac / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    r_loose = _run_hq("conduct", "acme/demo#4", "--conductor", str(cond), "--answer", "yes",
                      cwd=fac, env={"POLICY_CALLS": str(calls), "POLICY_EXIT": "2"})
    assert r_loose.returncode == 2, r_loose.stderr
    assert _read_calls(calls)[-1]["policy"]["permissions"]["jev"] is False

    # And if Conductor lacks --policy, resuming the loosened run still fails closed because saved ceiling is restricted!
    legacy_cond = _write_conductor(tmp_path / "legacy-conductor.py", legacy=True)
    wt_dir = hq.compat._existing_worktree(hq, demo, 4)
    assert wt_dir is not None
    rec_path = hq.compat.record_path(hq.run_dir(wt_dir, 4))
    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    rec["conductor"]["path"] = str(legacy_cond)
    rec["conductor"]["sha256"] = hq.compat._sha256_file(legacy_cond)
    rec_path.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    r_nopol_pinned = _run_hq("conduct", "acme/demo#4", "--conductor", str(legacy_cond), "--answer", "yes",
                             cwd=fac, env={"POLICY_CALLS": str(calls)})
    assert r_nopol_pinned.returncode == 1 and "conductor_policy" in r_nopol_pinned.stderr

    # Restore pinned conductor to `cond` and tighten hosted_agents -> false on stopped run -> resume denied with 0 new calls
    rec["conductor"]["path"] = str(cond)
    rec["conductor"]["sha256"] = hq.compat._sha256_file(cond)
    rec_path.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")

    # Tighten hosted_agents -> false on stopped run -> resume denied with 0 new calls
    before = len(_read_calls(calls))
    cfg["hosted_agents"] = False
    (fac / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    r_host_tight = _run_hq("conduct", "acme/demo#4", "--conductor", str(cond), "--answer", "yes",
                           cwd=fac, env={"POLICY_CALLS": str(calls)})
    assert r_host_tight.returncode == 1 and "hosted_agents" in r_host_tight.stderr
    assert len(_read_calls(calls)) == before


# ---------------------------------------------------------------- Proof row 8

def test_unrecognized_adapters_and_legacy_conductor_without_policy(tmp_path, monkeypatch):
    """Proof row 8: legacy Conductor fails closed on restricted, warns on unrestricted; unrecognized adapters fail closed."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")

    demo = test_conduct.target_repo(tmp_path / "work" / "demo", "acme/demo")
    cond = _write_conductor(tmp_path / "legacy-conductor.py", legacy=True)
    calls = tmp_path / "calls.jsonl"

    unrest = _make_factory(tmp_path, "unrest", ["acme/demo"], jev=True, hosted_agents=True)
    rest = _make_factory(tmp_path, "rest", ["acme/demo"], jev=False, hosted_agents=True)
    for f in (unrest, rest):
        (f / ".hq").mkdir(exist_ok=True)
        (f / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")

    legacy_env = {"POLICY_CALLS": str(calls)}

    # Restricted factory on legacy Conductor without --policy -> fails closed, 0 calls
    r_rest = _run_hq("conduct", "acme/demo#1", "--conductor", str(cond), cwd=rest, env=legacy_env)
    assert r_rest.returncode == 1 and "conductor_policy" in r_rest.stderr
    assert _read_calls(calls) == []

    # Unrestricted factory on legacy Conductor without --policy -> succeeds with explicit stderr warning
    r_ok = _run_hq("conduct", "acme/demo#2", "--conductor", str(cond), cwd=unrest, env=legacy_env)
    assert r_ok.returncode == 0, r_ok.stderr
    assert "does not advertise --policy" in r_ok.stderr
    assert len(_read_calls(calls)) == 1 and "--policy" not in _read_calls(calls)[0]["argv"]

    # Inspection lists --policy under unsupported_restrictions
    ins = json.loads(_run_hq("policy", "acme/demo#2", "--conductor", str(cond), "--json",
                             cwd=unrest, env=legacy_env).stdout)
    assert ins["allowed"] is True
    assert any(u.get("flag") == "--policy" for u in ins["unsupported_restrictions"])

    # Unrecognized dream adapter fails closed before brain.py
    r_dream = _run_hq("brain", "dream", "--writer-harness", "mystery-cli", cwd=unrest)
    assert r_dream.returncode == 1 and "adapter" in r_dream.stderr

    # Unrecognized harness in improve fails closed
    r_imp = _run_hq("improve", "--harness", "mystery-cli", "--model", "m", "--effort", "high", cwd=unrest)
    assert r_imp.returncode == 1 and "adapter" in r_imp.stderr


# ---------------------------------------------------------------- Proof row 9

def test_dry_run_matches_launch_and_emits_zero_sensitive_data(tmp_path, monkeypatch):
    """Proof row 9: dry-run verdicts match launches and zero secrets, URL auth, accounts, or prompts leak."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")

    secrets = {
        "SYNTH_TOKEN": "ghp_" + "AbCdEfGh1234567890",
        "SYNTH_API_KEY": "sk-ant-secret9876543210abcdef",
        "SYNTH_URL": "https://alice_user:superSecretPass@proxy.corp.invalid:8443/v1",
        "SYNTH_EMAIL": "alice.secret@corp.invalid",
        "SYNTH_PROMPT": "TOP_SECRET_PROMPT_PAYLOAD_42",
    }
    demo = test_conduct.target_repo(tmp_path / "work" / "demo", "acme/demo")
    fac = _make_factory(tmp_path, "sec-fac", ["acme/demo"], jev=False, hosted_agents=False)
    (fac / ".hq").mkdir(exist_ok=True)
    (fac / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")

    cond = _write_conductor(tmp_path / "conductor.py")
    calls = tmp_path / "calls.jsonl"
    bad_routes = tmp_path / "bad-routes.json"
    bad_routes.write_text(json.dumps({
        "schema_version": 1,
        "routes": {
            "anthropic": {"local_only": True, "cli": "claude", "endpoint": secrets["SYNTH_URL"],
                          "endpoint_env": "ANTHROPIC_BASE_URL"},
        },
    }), encoding="utf-8")
    env = {
        "POLICY_CALLS": str(calls),
        "TYPESAFE_API_KEY": secrets["SYNTH_API_KEY"],
        "GH_TOKEN": secrets["SYNTH_TOKEN"],
        "HTTP_PROXY": secrets["SYNTH_URL"],
        "USER": secrets["SYNTH_EMAIL"],
        "PROMPT_MARKER": secrets["SYNTH_PROMPT"],
    }

    p_out = _run_hq("policy", "acme/demo#9", "--conductor", str(cond), "--config", str(bad_routes), "--json",
                    cwd=fac, env=env)
    d_out = _run_hq("conduct", "acme/demo#9", "--conductor", str(cond), "--config", str(bad_routes),
                    "--dry-run", "--json", cwd=fac, env=env)
    l_out = _run_hq("conduct", "acme/demo#9", "--conductor", str(cond), "--config", str(bad_routes),
                    cwd=fac, env=env)
    assert p_out.returncode == 0 and d_out.returncode == 1 and l_out.returncode == 1
    assert json.loads(p_out.stdout)["allowed"] is False
    assert json.loads(d_out.stdout) == json.loads(p_out.stdout)

    # hq wake --dry-run reports matching denial without claiming or leaking secrets
    wake_dir = tmp_path / "wake-sec"
    wake_dir.mkdir()
    w = test_wake.WakeEnv(wake_dir, ["org/demo"], wake_cfg={"enabled": True, "max_active": 1})
    w_cfg = yaml.safe_load((w.inst / "hq.yml").read_text(encoding="utf-8"))
    w_cfg.update(jev=False, hosted_agents=False)
    (w.inst / "hq.yml").write_text(yaml.safe_dump(w_cfg, sort_keys=False), encoding="utf-8")
    w.conductor.write_text(POLICY_CONDUCTOR, encoding="utf-8")
    st = w.read_gh_state()
    st["repos"]["org/demo"]["issues"].append(
        test_wake.make_issue(9, "Fix bug", labels=["ready-for-agent"], body=secrets["SYNTH_PROMPT"]),
    )
    st["repos"]["org/demo"]["comments"].extend(test_wake.make_spec_comments(10, "org/demo", 9))
    w.write_gh_state(st)
    w_dry = w.run("wake", "--dry-run", "--json", extra_env={**env, "CONDUCTOR_CONFIG": str(bad_routes)})
    w_live = w.run("wake", "--json", extra_env={**env, "CONDUCTOR_CONFIG": str(bad_routes)})
    assert w_dry.returncode == 1 and w_live.returncode == 1, w_dry.stdout + w_dry.stderr + w_live.stdout + w_live.stderr
    wd_json = json.loads(w_dry.stdout)
    wl_json = json.loads(w_live.stdout)
    assert wd_json["claimed"] is None and wl_json["claimed"] is None
    assert wd_json["policy"]["allowed"] is False
    assert any(r["reason"] == "policy_denied" for r in wd_json["refused"])
    assert any(r["reason"] == "policy_denied" for r in wl_json["refused"])

    # Scan all emitted text and any written policy state files for leaked strings
    blobs = [
        p_out.stdout, p_out.stderr, d_out.stdout, d_out.stderr, l_out.stdout, l_out.stderr,
        w_dry.stdout, w_dry.stderr, w_live.stdout, w_live.stderr,
    ]
    blobs.extend(f.read_text(encoding="utf-8", errors="replace") for f in (tmp_path / "state").rglob("*.json"))
    combined = "\n".join(blobs)
    for marker in (*secrets.values(), "alice_user", "superSecretPass"):
        assert marker not in combined, f"leaked sensitive string {marker!r}"

    # Check-1#1: unrestricted factory with missing/broken Conductor or JFlow is denied by policy, dry-run, and launch
    perm = _make_factory(tmp_path, "perm-tools", ["acme/demo"], jev=True, hosted_agents=True)
    (perm / ".hq").mkdir(exist_ok=True)
    (perm / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")
    broken_cond = tmp_path / "broken-conductor.py"
    broken_cond.write_text("import sys; sys.exit(1)\n", encoding="utf-8")
    broken_jflow = tmp_path / "broken-jflow.py"
    broken_jflow.write_text("import sys; sys.exit(1)\n", encoding="utf-8")
    for extra_args, cap in (
        (["--conductor", str(tmp_path / f"missing-{secrets['SYNTH_TOKEN']}-conductor.py")], "conductor"),
        (["--conductor", str(broken_cond)], "conductor"),
        (["--conductor", str(cond), "--jflow", str(tmp_path / "missing-jflow.py")], "jflow"),
        (["--conductor", str(cond), "--jflow", str(broken_jflow)], "jflow"),
    ):
        pol = _run_hq("policy", "acme/demo#3", *extra_args, "--json", cwd=perm, env=env)
        dry = _run_hq("conduct", "acme/demo#3", *extra_args, "--dry-run", "--json", cwd=perm, env=env)
        run_res = _run_hq("conduct", "acme/demo#3", *extra_args, cwd=perm, env=env)
        assert pol.returncode == 0 and dry.returncode == 1 and run_res.returncode == 1
        pol_json = json.loads(pol.stdout)
        dry_json = json.loads(dry.stdout)
        assert pol_json == dry_json and pol_json["allowed"] is False
        assert any(d["capability"] == cap for d in pol_json["denials"])
        assert secrets["SYNTH_TOKEN"] not in (pol.stdout + pol.stderr + dry.stdout + dry.stderr)

    # Check-2#1: stopped run inspects pinned tools, not a changed/missing host default, and denies altered pins
    pinned_jflow = tmp_path / "pinned-jflow.py"
    pinned_jflow.write_text(Path(os.environ["CONDUCTOR_JFLOW"]).read_text(encoding="utf-8"), encoding="utf-8")
    pin_env = {**env, "POLICY_EXIT": "2", "CONDUCTOR_JFLOW": str(pinned_jflow)}
    started = _run_hq("conduct", "acme/demo#44", "--conductor", str(cond), cwd=perm, env=pin_env)
    assert started.returncode == 2, started.stderr

    # Changed host CONDUCTOR_JFLOW to missing path: intact pinned JFlow still allows policy, dry-run, and --answer
    missing_env = {**env, "POLICY_EXIT": "2", "CONDUCTOR_JFLOW": str(tmp_path / "missing-new-jflow.py")}
    p_res = _run_hq("policy", "acme/demo#44", "--conductor", str(cond), "--json", cwd=perm, env=missing_env)
    d_res = _run_hq("conduct", "acme/demo#44", "--conductor", str(cond), "--dry-run", "--json", cwd=perm, env=missing_env)
    a_res = _run_hq("conduct", "acme/demo#44", "--conductor", str(cond), "--answer", "yes", cwd=perm, env=missing_env)
    assert p_res.returncode == 0 and d_res.returncode == 0 and a_res.returncode == 2
    assert json.loads(p_res.stdout)["allowed"] is True and json.loads(d_res.stdout)["allowed"] is True

    # Tampered pinned JFlow denied by policy, dry-run, and --answer even when host CONDUCTOR_JFLOW is valid
    pinned_jflow.write_text(pinned_jflow.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
    p_bad = _run_hq("policy", "acme/demo#44", "--conductor", str(cond), "--json", cwd=perm, env=env)
    d_bad = _run_hq("conduct", "acme/demo#44", "--conductor", str(cond), "--dry-run", "--json", cwd=perm, env=env)
    a_bad = _run_hq("conduct", "acme/demo#44", "--conductor", str(cond), "--answer", "yes", cwd=perm, env=env)
    assert p_bad.returncode == 0 and d_bad.returncode == 1 and a_bad.returncode == 1
    assert json.loads(p_bad.stdout)["allowed"] is False and json.loads(d_bad.stdout)["allowed"] is False


# ---------------------------------------------------------------- Proof row 11 (API + save)

def test_factory_settings_data_rules_and_repo_rules_save(tmp_path):
    """Proof row 11 backend: Factory Settings reports effective data rules, repo_rules, and validates tightening saves."""
    demo = test_conduct.target_repo(tmp_path / "work" / "demo", "acme/demo")
    fac = _make_factory(tmp_path, "web-fac", ["acme/demo"], jev=True, hosted_agents=True)
    (fac / ".hq").mkdir(exist_ok=True)
    (fac / ".hq" / "repos.yml").write_text(f"acme/demo: {demo}\n", encoding="utf-8")

    # Save tightening repo_rules via hq_web.config.save
    res = hq_web.config.save(hq, fac, {"hq.yml": {"repo_rules": {"acme/demo": {"jev": False}}}}, "commit")
    assert "hq.yml" in res["files"]

    # Widening repo_rules rejected by hq_web.config.save
    with pytest.raises(hq_web.config.Invalid, match="cannot widen"):
        hq_web.config.save(hq, fac, {"hq.yml": {"jev": False, "repo_rules": {"acme/demo": {"jev": True}}}}, "commit")

    # views.settings returns effective data rules, winning sources, and repo_rules
    got = hq_web.views.settings(hq, fac, wake_live={"enabled": False, "heartbeat": {"status": "uninitialized", "consecutive_failures": 0}, "leases": [], "followups": [], "errors": []}, workflows_live={"repo": None, "writable": False, "warning": None, "states": {}})
    assert got["repo_rules"] == {"acme/demo": {"jev": False}}
    assert got["data_rules"]["effective"]["jev"]["allowed"] is True
    assert got["data_rules"]["effective"]["hosted_agents"]["allowed"] is True
    [repo_entry] = got["data_rules"]["repos"]
    assert repo_entry["repo"] == "acme/demo"
    assert repo_entry["effective"]["jev"]["allowed"] is False
    assert "repo_rules" in repo_entry["effective"]["jev"]["source"]
