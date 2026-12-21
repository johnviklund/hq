"""Pre-dispatch release compatibility checks, pinning across stop/upgrade/resume, and fail-closed dispatch (#313)."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import hq
import hq_web
import pytest
import test_conduct
import test_wake
import yaml
from hq_web import chat

HQ = Path(hq.__file__).resolve()

COMPAT_CONDUCTOR = """import json, os, sys
if "--help" in sys.argv:
    print("usage: conductor [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}] [--lane L] [--selection-policy P]")
    sys.exit(0)
cfg = os.environ.get("JFLOW_CONFIG")
entry = {
    "tag": __TAG__,
    "script": os.path.abspath(__file__),
    "argv": sys.argv[1:],
    "conductor_jflow": os.environ.get("CONDUCTOR_JFLOW"),
    "jflow_config": cfg,
    "build_model": json.load(open(cfg))["seats"]["build"]["model"] if cfg and os.path.isfile(cfg) else None,
}
with open(os.environ["COMPAT_CALLS"], "a", encoding="utf-8") as f:
    f.write(json.dumps(entry) + "\\n")
sys.exit(int(os.environ.get("COMPAT_EXIT", "0")))
"""

COMPAT_JFLOW = """import hashlib, json, sys
from pathlib import Path
argv = sys.argv[1:]
if argv[:1] == ["seat"]:
    print(json.dumps({"model": "stub-model", "vendor": "anthropic", "effort": "high", "fallback": None, "tag": __TAG__}))
    sys.exit(0)
if argv[:1] == ["next"] and "--json" in argv and "--meta" in argv:
    repo = Path(argv[argv.index("--repo") + 1]) if "--repo" in argv else Path.cwd()
    slug = argv[1] if len(argv) > 1 else "probe"
    spec = repo / ".jflow" / slug / "spec.md"
    digest = hashlib.sha256(spec.read_bytes()).hexdigest() if spec.is_file() else hashlib.sha256(b"stub").hexdigest()
    print(json.dumps({"schema_version": 1, "slug": slug, "step": "build", "meta": {"spec_sha256": digest}}))
    sys.exit(0)
sys.exit(1)
"""

DUMMY_SECRETS = {
    "DUMMY_API_TOKEN": "tok-super-secret-value-98765",
    "GH_TOKEN": "ghp_" + "SECRET99" * 5,
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_tool_pair(base: Path, tag: str) -> tuple[Path, Path]:
    base.mkdir(parents=True, exist_ok=True)
    cond = base / "conductor.py"
    jf = base / "jflow.py"
    cond.write_text(COMPAT_CONDUCTOR.replace("__TAG__", repr(tag)), encoding="utf-8")
    jf.write_text(COMPAT_JFLOW.replace("__TAG__", repr(tag)), encoding="utf-8")
    return cond.resolve(), jf.resolve()


def _compat_record_path(checkout: Path, issue_num: int) -> Path:
    matches = list((checkout / ".git").glob(f"worktrees/*/jflow/{issue_num}/release-compatibility.json"))
    assert len(matches) == 1, matches
    return matches[0]


def _make_faulty_tools(base: Path, fault: str, secret_marker: str) -> tuple[Path, Path]:
    good_cond, good_jf = _write_tool_pair(base / "good", "good")
    if fault == "jflow_no_meta":
        bad_jf = base / "bad-jflow-nometa.py"
        bad_jf.write_text(
            "import json, sys\n"
            "if sys.argv[1:2] == ['seat']:\n"
            "    print(json.dumps({'model': 'm', 'vendor': 'anthropic', 'effort': 'high'}))\n"
            "    sys.exit(0)\n"
            f"print('unrecognized arguments: --meta secret={secret_marker}', file=sys.stderr)\n"
            "sys.exit(2)\n",
            encoding="utf-8",
        )
        return good_cond, bad_jf.resolve()
    if fault == "jflow_bad_seat":
        bad_jf = base / "bad-jflow-seat.py"
        bad_jf.write_text(
            "import sys\n"
            f"print('seat failed with {secret_marker}', file=sys.stderr)\n"
            "sys.exit(2)\n",
            encoding="utf-8",
        )
        return good_cond, bad_jf.resolve()
    bad_cond = base / "bad-conductor-flags.py"
    bad_cond.write_text(
        "import json, os, sys\n"
        "if '--help' in sys.argv:\n"
        f"    print('usage: old-conductor [--repo REPO] leak={secret_marker}')\n"
        "    sys.exit(0)\n"
        "with open(os.environ['COMPAT_CALLS'], 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps({'dispatched': True}) + '\\n')\n",
        encoding="utf-8",
    )
    return bad_cond.resolve(), good_jf


def test_compat_record_stop_upgrade_resume_and_pin_failures(tmp_path, monkeypatch):
    """Proof rows 1 & 4: full redacted compatibility record, original pins preserved across stop/upgrade/resume,
    fresh run adopts upgraded versions, and changed-digest or missing pins fail closed before dispatch."""
    for key, val in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                     ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(key, val)
    ws = tmp_path / "ws"
    bins = ws / "gh-bin"
    bins.mkdir(parents=True)
    (bins / "gh").write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "if sys.argv[1:2] == ['api'] and len(sys.argv) >= 3 and sys.argv[2].startswith('repos/'):\n"
        "    print(json.dumps({'visibility': 'public', 'private': False, 'default_branch': 'main'}))\n"
        "    sys.exit(0)\n"
        "sys.exit('gh: offline stub')\n",
        encoding="utf-8",
    )
    (bins / "gh").chmod(0o755)
    calls_log = ws / "calls.jsonl"
    env = {
        **os.environ,
        **DUMMY_SECRETS,
        "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}",
        "XDG_STATE_HOME": str(ws / "state"),
        "COMPAT_CALLS": str(calls_log),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
        "GITHUB_REPOSITORY": "org/inst",
    }
    env.pop("HQ_ROOT", None)
    env.pop("HQ_CONDUCTOR", None)
    env.pop("JFLOW_CONFIG", None)

    inst = test_conduct.instance(ws, repos=["org/demo"])
    test_conduct.add_roster(inst, build_model="claude-opus-5-5", build_harness="claude-code", build_vendor="anthropic")
    demo = test_conduct.target_repo(ws / "work" / "demo", "org/demo")

    cond_v1, jf_v1 = _write_tool_pair(ws / "tools" / "v1", "v1")
    cond_v2, jf_v2 = _write_tool_pair(ws / "tools" / "v2", "v2")

    def run_conduct(*args, exit_code="0"):
        return subprocess.run(
            [sys.executable, str(HQ), "conduct", *args],
            cwd=inst, capture_output=True, text=True,
            env={**env, "COMPAT_EXIT": exit_code},
        )

    def calls():
        return [json.loads(line) for line in calls_log.read_text(encoding="utf-8").splitlines()] if calls_log.exists() else []

    # 1. Start issue #1 on v1 and stop at a wait point (exit 2).
    r1 = run_conduct("org/demo#1", "--conductor", str(cond_v1), "--jflow", str(jf_v1), exit_code="2")
    assert r1.returncode == 2, r1.stderr
    rec1_path = _compat_record_path(demo, 1)
    rec1_raw = rec1_path.read_text(encoding="utf-8")
    for secret in DUMMY_SECRETS.values():
        assert secret not in rec1_raw and secret not in r1.stderr
    rec1 = json.loads(rec1_raw)
    assert rec1["schema_version"] == 1
    assert rec1["state"] == "active" and rec1["last_exit_code"] == 2
    assert rec1["recorded_at"].endswith("Z")
    assert rec1["python"]["version"] == ".".join(map(str, sys.version_info[:3]))
    assert rec1["hq"]["version"] == hq.version() and rec1["hq"]["install_identity"] and len(rec1["hq"]["sha256"]) == 64
    assert rec1["conductor"]["path"] == str(cond_v1) and rec1["conductor"]["sha256"] == _sha256(cond_v1)
    assert rec1["jflow"]["path"] == str(jf_v1) and rec1["jflow"]["sha256"] == _sha256(jf_v1)
    assert rec1["jflow"]["capabilities"] == {"seat": True, "next_meta": True}
    assert len(rec1["jflow_config"]["sha256"]) == 64
    # Compatibility record lives outside tracked git files.
    wt1 = Path(calls()[-1]["argv"][calls()[-1]["argv"].index("--repo") + 1])
    assert subprocess.run(["git", "-C", str(wt1), "status", "--porcelain"], capture_output=True, text=True).stdout == ""

    # 2. Upgrade roster.yml and point CLI at v2 alongside v1; resume #1 -> keeps v1 pins and original config.
    roster = yaml.safe_load((inst / "roster.yml").read_text(encoding="utf-8"))
    roster["seats"]["build"]["model"] = "claude-sonnet-5-5"
    (inst / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False), encoding="utf-8")
    r1_resume = run_conduct("org/demo#1", "--answer", "yes", "--conductor", str(cond_v2), "--jflow", str(jf_v2), exit_code="0")
    assert r1_resume.returncode == 0, r1_resume.stderr
    resumed_call = calls()[-1]
    assert resumed_call["tag"] == "v1"
    assert resumed_call["conductor_jflow"] == str(jf_v1)
    assert resumed_call["build_model"] == "claude-opus-5-5"
    rec1_after = json.loads(rec1_path.read_text(encoding="utf-8"))
    assert rec1_after["state"] == "completed"
    assert rec1_after["conductor"]["path"] == str(cond_v1)
    assert rec1_after["jflow"]["path"] == str(jf_v1)
    assert rec1_after["jflow_config"]["sha256"] == rec1["jflow_config"]["sha256"]

    # 3. Fresh run on issue #2 picks up upgraded v2 tools and upgraded roster config.
    r2 = run_conduct("org/demo#2", "--conductor", str(cond_v2), "--jflow", str(jf_v2), exit_code="0")
    assert r2.returncode == 0, r2.stderr
    fresh_call = calls()[-1]
    assert fresh_call["tag"] == "v2" and fresh_call["conductor_jflow"] == str(jf_v2)
    assert fresh_call["build_model"] == "claude-sonnet-5-5"
    rec2 = json.loads(_compat_record_path(demo, 2).read_text(encoding="utf-8"))
    assert rec2["conductor"]["path"] == str(cond_v2) and rec2["conductor"]["sha256"] == _sha256(cond_v2)
    assert rec2["jflow"]["path"] == str(jf_v2) and rec2["jflow"]["sha256"] == _sha256(jf_v2)
    assert rec2["jflow_config"]["sha256"] != rec1["jflow_config"]["sha256"]

    # 4. In-place digest change and missing pinned tool both stop before dispatch with safe recovery guidance.
    mut_cond, mut_jf = _write_tool_pair(ws / "tools" / "mut", "mut")
    r3 = run_conduct("org/demo#3", "--conductor", str(mut_cond), "--jflow", str(mut_jf), exit_code="2")
    assert r3.returncode == 2, r3.stderr
    before_count = len(calls())

    orig_bytes = mut_cond.read_bytes()
    old_sha = hashlib.sha256(orig_bytes).hexdigest()
    mut_cond.write_bytes(orig_bytes + b"\n# modified in place\n")
    new_sha = _sha256(mut_cond)
    r3_tamper = run_conduct("org/demo#3", "--answer", "yes")
    assert r3_tamper.returncode != 0
    assert len(calls()) == before_count
    assert old_sha in r3_tamper.stderr and new_sha in r3_tamper.stderr
    assert "recovery" in r3_tamper.stderr.lower()

    mut_cond.write_bytes(orig_bytes)
    mut_jf.unlink()
    r3_missing = run_conduct("org/demo#3", "--answer", "yes")
    assert r3_missing.returncode != 0
    assert len(calls()) == before_count
    assert "missing" in r3_missing.stderr.lower() and "recovery" in r3_missing.stderr.lower()


@pytest.mark.parametrize("fault", ["jflow_no_meta", "jflow_bad_seat", "conductor_bad_flags"])
def test_incompatible_tools_fail_before_dispatch_across_conduct_wake_and_web(tmp_path, monkeypatch, fault):
    """Proof row 5: conduct, wake, and web POST /api/threads all refuse incompatible Conductor or JFlow before
    dispatching any Conductor run or executing worker steps, with zero leaked secrets."""
    for key, val in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                     ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(key, val)
    secret_marker = DUMMY_SECRETS["DUMMY_API_TOKEN"]
    cond_path, jf_path = _make_faulty_tools(tmp_path / f"tools-{fault}", fault, secret_marker)
    calls_log = tmp_path / "calls.jsonl"

    # 1. hq conduct
    ws = tmp_path / "conduct-ws"
    bins = ws / "gh-bin"
    bins.mkdir(parents=True)
    (bins / "gh").write_text(f"#!{sys.executable}\nimport sys; sys.exit('gh: offline stub')\n", encoding="utf-8")
    (bins / "gh").chmod(0o755)
    inst = test_conduct.instance(ws, repos=["org/demo"])
    test_conduct.target_repo(ws / "work" / "demo", "org/demo")
    base_env = {
        **os.environ,
        **DUMMY_SECRETS,
        "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}",
        "XDG_STATE_HOME": str(ws / "state"),
        "COMPAT_CALLS": str(calls_log),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    base_env.pop("HQ_ROOT", None)
    base_env.pop("HQ_CONDUCTOR", None)
    c_res = subprocess.run(
        [sys.executable, str(HQ), "conduct", "org/demo#7", "--conductor", str(cond_path), "--jflow", str(jf_path)],
        cwd=inst, capture_output=True, text=True, env=base_env,
    )
    assert c_res.returncode != 0
    assert not calls_log.exists()
    for secret in DUMMY_SECRETS.values():
        assert secret not in c_res.stdout and secret not in c_res.stderr

    # 2. hq wake
    wake_dir = tmp_path / "wake-ws"
    wake_dir.mkdir()
    wake_ws = test_wake.WakeEnv(wake_dir, ["org/app"], wake_cfg={"enabled": True})
    st = wake_ws.read_gh_state()
    st["repos"]["org/app"]["issues"].append(test_wake.make_issue(1, "Ready task", ["ready-for-agent"]))
    st["repos"]["org/app"]["comments"].extend(test_wake.make_spec_comments(10, "org/app", 1))
    wake_ws.write_gh_state(st)
    w_res = wake_ws.run(
        "wake", "--json", "--conductor", str(cond_path), "--jflow", str(jf_path),
        extra_env={**DUMMY_SECRETS, "COMPAT_CALLS": str(calls_log)},
    )
    assert w_res.returncode != 0
    assert not calls_log.exists()
    assert wake_ws.conductor_calls() == []
    for secret in DUMMY_SECRETS.values():
        assert secret not in w_res.stdout and secret not in w_res.stderr
    wake_data = json.loads(w_res.stdout)
    assert wake_data["claimed"] is None and wake_data["errors"]

    # 3. hq web POST /api/threads
    for k, v in DUMMY_SECRETS.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("XDG_STATE_HOME", str(ws / "web-state"))
    monkeypatch.setenv("COMPAT_CALLS", str(calls_log))
    a = argparse.Namespace(root=str(inst), conductor=str(cond_path), config=None, jflow=str(jf_path),
                           chat_permissions=None, hq=None)
    console = hq_web.Console(hq, a, chat.discover(hq, inst.resolve(), [], []))
    server = ThreadingHTTPServer(("127.0.0.1", 0), hq_web.Handler)
    server.console, server.allowed_hosts = console, set()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/threads", method="POST",
            data=json.dumps({"target": "org/demo#7"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req, timeout=15)
        assert exc.value.code == 400
        err_text = exc.value.read().decode("utf-8")
        err_body = json.loads(err_text)
        assert err_body.get("error")
        for secret in DUMMY_SECRETS.values():
            assert secret not in err_text
        # Server stays up and no run started.
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=15) as resp:
            assert resp.status == 200
            state = json.loads(resp.read().decode("utf-8"))
            assert state["threads"] == []
        assert not calls_log.exists()
    finally:
        server.shutdown()
        server.server_close()
