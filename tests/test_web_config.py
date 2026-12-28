"""hq web edits a factory's hq.yml and roster.yml only through `hq check all` and git: a local commit or a pull
request (#167)."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import hq
import pytest
import yaml
from conftest import copy_roster
from test_conduct import target_repo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cli"))
import hq_web
from hq_web import chat, config

REPO = Path(__file__).resolve().parent.parent
TOKEN = "ghp_" + "c3" * 20
LANES = {"jflow": {"description": "code", "steps": ["spec", "build", "check", "done"], "effort": "medium"},
         "direct": {"description": "small", "steps": ["one session"]}}
# Logs each call's argv to $STUB_GH_LOG; `pr create` prints a URL, or fails with $STUB_GH_FAIL on stderr.
GH = """import json, os, sys
with open(os.environ["STUB_GH_LOG"], "a") as out:
    out.write(json.dumps(sys.argv[1:]) + "\\n")
if os.environ.get("STUB_GH_FAIL"):
    sys.exit(print(os.environ["STUB_GH_FAIL"], file=sys.stderr) or 1)
print("https://github.com/org/inst/pull/7")
"""


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def fac(tmp_path, monkeypatch):
    """A git-backed factory, org/inst, that connects itself and org/demo, with REPO's roster, roles, harnesses and
    benchmarks, and its own .jflow/config.json in sync. origin fetches from GitHub and pushes to a local bare repo;
    a stub gh is on PATH."""
    for key, value in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                       "GIT_COMMITTER_EMAIL": "t@t", "STUB_GH_LOG": str(tmp_path / "gh.jsonl")}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("HQ_ROOT", raising=False)
    monkeypatch.delenv("STUB_GH_FAIL", raising=False)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(f"#!{sys.executable}\n{GH}")
    (bin_dir / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    work = tmp_path / "work"
    demo = target_repo(work / "demo", "org/demo")
    (demo / ".jflow").mkdir()
    (demo / ".jflow" / "config.json").write_text('{"sibling": true}\n')
    root = work / "inst"
    root.mkdir()
    (root / "hq.yml").write_text(yaml.safe_dump({"schema_version": 1, "name": "inst", "gate_label": "needs-human",
                                                 "gate_column": "Escalated", "jev": True, "hosted_agents": True,
                                                 "repos": ["org/inst", "org/demo"],
                                                 "default_lane": "jflow", "lanes": LANES}, sort_keys=False))
    for name in ("agents", "harnesses", "benchmarks"):
        (shutil.copytree if (REPO / name).is_dir() else shutil.copy)(REPO / name, root / name)
    copy_roster(REPO / "roster.yml", root / "roster.yml")
    (root / ".jflow").mkdir()
    (root / ".jflow" / "config.json").write_text(
        json.dumps(hq.jflow_config(hq.load_roster(root), "org/inst", root), indent=2) + "\n")
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", "git@github.com:org/inst.git"],
                 ["remote", "set-url", "--push", "origin", str(bare)], ["add", "."], ["commit", "-qm", "init"]):
        git(root, *args)
    assert hq.check_root(root, "all")[0] == []
    return root


def roster_edit(root, step="build", **seat):
    seats = yaml.safe_load((root / "roster.yml").read_text())["seats"]
    seats[step] = {**seats[step], **seat}
    return {"roster.yml": {"seats": seats}}


def state(root):
    return git(root, "rev-parse", "HEAD"), git(root, "status", "--porcelain"), git(root, "worktree", "list")


def serve(root, *extra):
    a = argparse.Namespace(root=str(root), conductor=None, config=None, jflow=None, chat_permissions=None)
    c = hq_web.Console(hq, a, chat.discover(hq, root.resolve(), [str(p) for p in extra], []))
    server = ThreadingHTTPServer(("127.0.0.1", 0), hq_web.Handler)
    server.console, server.allowed_hosts = c, set()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def call(fid, body, headers=None, raw=None):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/factories/{fid}/config", method="POST",
                                     data=raw if raw is not None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    call.server = server
    return call


@pytest.mark.parametrize("edits", [
    {"hq.yml": {"gate_label": "waits-on-human", "jev": False, "brain": "../brain",
                "repos": ["org/inst", "org/demo", "org/extra"], "hq": "acme/hq"}},  # #283: no local HQ, syntax only
    {"hq.yml": {"lanes": {**LANES, "design": {"description": "UI only", "steps": ["design"], "effort": "low"}},
                "default_lane": "design"}},
    {"roster.yml": {"tools": ["gh", "git"], "secrets": ["PROJECT_TOKEN"]}},
    {"hq.yml": {"people": {"octo-cat": "octo", "Jane2": "jane_d"}}},
], ids=["switches-and-repos", "lanes", "tools-and-secret-names", "people"])
def test_a_valid_save_is_one_local_commit_that_passes_check_all(fac, edits):
    before = git(fac, "rev-parse", "HEAD")
    result = config.save(hq, fac, edits, "commit")
    [name] = edits
    synced = "brain" in edits[name]  # #207: a brain in hq.yml adds jflow's knowledge provider to the own config
    want = [name, *([".jflow/config.json"] * synced)]
    assert result["files"] == want and result["branch"] == "main"
    assert git(fac, "rev-parse", "HEAD^") == before and result["commit"] == git(fac, "rev-parse", "HEAD")
    assert sorted(git(fac, "show", "--name-only", "--format=", "HEAD").split()) == sorted(want)
    assert ("knowledge" in json.loads((fac / ".jflow" / "config.json").read_text())) == synced
    data = yaml.safe_load((fac / name).read_text())
    assert all(data[k] == v for k, v in edits[name].items())
    assert state(fac)[1] == "" and hq.check_root(fac, "all")[0] == []
    assert git(fac, "ls-remote", str(fac.parent.parent / "origin.git")) == ""  # never pushed
    assert len(state(fac)[2].splitlines()) == 1 and not (fac / ".hq").exists()  # no worktree left, no store


def test_a_seat_edit_syncs_the_factorys_own_jflow_config_and_no_sibling(fac):
    sibling = (fac.parent / "demo" / ".jflow" / "config.json").read_text()
    result = config.save(hq, fac, roster_edit(fac, model="claude-sonnet-5-5"), "commit")
    assert result["files"] == ["roster.yml", ".jflow/config.json"] and "reminder" not in result
    assert "hq seats sync" not in json.dumps(result)
    assert sorted(git(fac, "show", "--name-only", "--format=", "HEAD").split()) == [".jflow/config.json", "roster.yml"]
    assert json.loads((fac / ".jflow" / "config.json").read_text())["seats"]["build"]["model"] == "claude-sonnet-5-5"
    assert hq.check_root(fac, "all")[0] == [] and state(fac)[1] == ""
    assert (fac.parent / "demo" / ".jflow" / "config.json").read_text() == sibling


def override(fac, **seat):
    build = yaml.safe_load((fac / "roster.yml").read_text())["seats"]["build"]
    return {"roster.yml": {"repos": {"org/demo": {"seats": {"build": {**build, **seat}}}}}}


@pytest.mark.parametrize("edits, error", [
    (lambda f: {"hq.yml": {"default_lane": None}}, "hq.yml: default_lane must name one of lanes"),
    (lambda f: {"hq.yml": {"repos": 2}}, "hq.yml: repos must be a list of owner/name"),
    (lambda f: {"hq.yml": {"hq": "not a repo"}}, "hq.yml: hq must be your HQ repo as owner/name"),
    (lambda f: override(f), "roster.yml repos.org/demo.seats.build: a per-repo seat needs a reason"),
    (lambda f: roster_edit(f, model="claude-nope-9"), "harness 'claude-code' does not offer model 'claude-nope-9'"),
    (lambda f: {"roster.yml": {"secrets": ["PROJECT_TOKEN", TOKEN]}}, "looks like it contains a secret"),
    (lambda f: {"hq.yml": {"gate_label": TOKEN}}, "hq.yml:"),
    (lambda f: roster_edit(f, "check", model="gpt-6.2-sol"),
     "roster.yml seats.check: check seat openai:gpt-6.2-sol:high fails the benchmark gate"),
    (lambda f: {"hq.yml": {"people": {"-bad login": "octo"}}}, "hq.yml: people entry"),
    (lambda f: {"hq.yml": {"people": {"octo": "Octo"}}}, "hq.yml: people entry 'octo'"),
    (lambda f: {"hq.yml": {"people": {"octo": TOKEN.lower()}}}, "hq.yml: people entry 'octo'"),
    (lambda f: {"hq.yml": {"people": {TOKEN: "octo"}}}, "hq.yml: people entry"),
], ids=["no-default-lane", "repos-not-a-list", "malformed-hq", "override-without-reason", "model-not-offered", "token-secret-name", "token-switch",
        "failing-check-seat", "people-bad-login", "people-uppercase-handle", "people-token-handle", "people-token-login"])
def test_a_failing_check_is_400_and_writes_nothing(fac, edits, error):
    call = serve(fac)
    before = state(fac)
    jflow = (fac / ".jflow" / "config.json").read_text()
    for mode in ("commit", "pr"):
        code, body = call("inst", {"edits": edits(fac), "mode": mode})
        assert code == 400 and any(error in e for e in body["errors"]), body
        assert TOKEN not in json.dumps(body)
        assert state(fac) == before and (fac / ".jflow" / "config.json").read_text() == jflow
    assert git(fac, "branch", "--list", "hq-config/*") == "" and not (fac.parent.parent / "gh.jsonl").exists()


def test_removing_every_person_drops_people_from_hq_yml(fac):
    config.save(hq, fac, {"hq.yml": {"people": {"octo": "octo"}}}, "commit")
    before = yaml.safe_load(git(fac, "show", "HEAD:hq.yml"))
    config.save(hq, fac, {"hq.yml": {"people": None}}, "commit")
    after = yaml.safe_load(git(fac, "show", "HEAD:hq.yml"))
    assert "people" not in after and after == {k: v for k, v in before.items() if k != "people"}
    assert hq.check_root(fac, "all")[0] == [] and state(fac)[1] == ""
    assert hq_web.views.settings(hq, fac)["people"] == []


def test_owners_save_rejects_bad_login_and_clears_when_removed(fac):  # #75 row 10
    (fac / ".github").mkdir(exist_ok=True)
    (fac / ".github" / "CODEOWNERS").write_text(
        "/hq.yml @alice\n/roster.yml @alice\n/routing.yml @alice\n/.github/ @alice\n")
    git(fac, "add", ".github/CODEOWNERS")
    git(fac, "commit", "-qm", "codeowners")
    call = serve(fac)
    code, body = call("inst", {"edits": {"hq.yml": {"owners": ["alice", "bob"]}}, "mode": "commit"})
    assert code == 200 and body["files"] == ["hq.yml"], body
    assert hq_web.views.settings(hq, fac)["owners"] == ["alice", "bob"]
    before = state(fac)
    code, body = call("inst", {"edits": {"hq.yml": {"owners": ["alice", "not a login!"]}}, "mode": "commit"})
    assert code == 400 and any("owners" in e for e in body["errors"]), body
    assert state(fac) == before
    code, body = call("inst", {"edits": {"hq.yml": {"owners": None}}, "mode": "commit"})
    assert code == 200 and "owners" not in yaml.safe_load(git(fac, "show", "HEAD:hq.yml"))
    assert hq_web.views.settings(hq, fac)["owners"] == []


def test_a_factory_without_roster_yml_cannot_get_one(fac):
    git(fac, "rm", "-q", "roster.yml")
    git(fac, "commit", "-qm", "seats from .jflow/config.json only")
    jflow, before = (fac / ".jflow" / "config.json").read_text(), state(fac)
    code, body = serve(fac)("inst", {"edits": {"roster.yml": {"tools": ["gh"]}}})
    assert code == 400 and "no committed roster.yml" in body["error"]
    assert not (fac / "roster.yml").exists() and (fac / ".jflow" / "config.json").read_text() == jflow
    assert state(fac) == before


@pytest.mark.parametrize("dirty", ["edit", "stage"])
def test_a_local_commit_refuses_dirty_config_or_a_staged_index(fac, dirty):
    if dirty == "edit":
        (fac / "hq.yml").write_text((fac / "hq.yml").read_text() + "# mine\n")
    else:
        (fac / "notes.txt").write_text("mine\n")
        git(fac, "add", "notes.txt")
    before, text = state(fac), (fac / "hq.yml").read_text()
    code, body = serve(fac)("inst", {"edits": {"hq.yml": {"gate_label": "other"}}, "mode": "commit"})
    assert code == 409 and ("hq.yml has uncommitted edits" if dirty == "edit" else "staged changes (notes.txt)") \
        in body["error"]
    assert state(fac) == before and (fac / "hq.yml").read_text() == text


def test_a_pull_request_comes_from_a_temporary_worktree(fac):
    (fac / "hq.yml").write_text((fac / "hq.yml").read_text() + "# an unrelated edit\n")
    before, text = state(fac), (fac / "hq.yml").read_text()
    code, body = serve(fac)("inst", {"edits": roster_edit(fac, model="claude-sonnet-5-5"), "mode": "pr"})
    assert code == 200 and body["url"] == "https://github.com/org/inst/pull/7", body
    assert state(fac) == before and (fac / "hq.yml").read_text() == text and git(fac, "branch", "--show-current") == "main"
    bare = fac.parent.parent / "origin.git"
    [ref] = git(bare, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()
    assert ref == body["branch"] and git(bare, "rev-parse", ref) == body["commit"]
    assert sorted(git(bare, "show", "--name-only", "--format=", ref).split()) == [".jflow/config.json", "roster.yml"]
    assert "claude-sonnet-5-5" in git(bare, "show", f"{ref}:roster.yml")
    [argv] = [json.loads(line) for line in (fac.parent.parent / "gh.jsonl").read_text().splitlines()]
    assert argv[:4] == ["pr", "create", "--head", ref] and argv[argv.index("--base") + 1] == "main"
    assert "reminder" not in body and "hq seats sync" not in argv[argv.index("--body") + 1]
    assert git(fac, "branch", "--list", "hq-config/*") == ""


def test_config_writes_keep_the_local_guards_and_redact_errors(fac, monkeypatch):
    call = serve(fac)
    edits, before = {"hq.yml": {"gate_label": "other"}}, state(fac)
    assert call("inst", {"edits": edits}, {"Origin": "http://evil.example"})[0] == 403
    assert call("inst", {"edits": edits}, {"Host": "evil.example"})[0] == 403
    assert call("inst", None, {"Content-Type": "text/plain"}, raw=json.dumps({"edits": edits}).encode())[0] == 415
    assert call("nope", {"edits": edits})[0] == 404
    assert state(fac) == before
    monkeypatch.setenv("STUB_GH_FAIL", f"auth failed for {TOKEN}")
    code, body = call("inst", {"edits": edits, "mode": "pr"})
    assert code == 400 and "gh pr create failed" in body["error"] and TOKEN not in json.dumps(body)
    assert state(fac) == before


def test_a_failed_local_commit_puts_the_files_back(fac):
    hook = fac / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho refused by the hook >&2\nexit 1\n")
    hook.chmod(0o755)
    before, text = state(fac), (fac / "hq.yml").read_text()
    code, body = serve(fac)("inst", {"edits": {"hq.yml": {"gate_label": "other"}}, "mode": "commit"})
    assert code == 400 and "refused by the hook" in body["error"]
    assert state(fac) == before and (fac / "hq.yml").read_text() == text


def test_a_renamed_factory_shows_its_new_name(fac):
    call = serve(fac)
    assert call("inst", {"edits": {"hq.yml": {"name": "renamed"}}})[0] == 200
    [f] = call.server.console.state()["factories"]
    assert (f["id"], f["name"]) == ("inst", "renamed")


def test_web_run_launch_passes_roster_jflow_config(fac, monkeypatch):  # #238 row 4
    tmp = fac.parent.parent
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp / "state"))
    log = tmp / "conductor.jsonl"
    stub = tmp / "conductor.py"
    stub.write_text(
        "import json, os, sys\n"
        "if '--help' in sys.argv:\n"
        "    print('usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]')\n"
        "    sys.exit(0)\n"
        "cfg = os.environ.get('JFLOW_CONFIG')\n"
        f"with open({str(log)!r}, 'a') as f:\n"
        "    f.write(json.dumps({'path': cfg, 'config': json.load(open(cfg)) if cfg else None}) + '\\n')\n"
    )
    roster = yaml.safe_load((fac / "roster.yml").read_text())
    roster["seats"]["build"].update(harness="antigravity", model="gemini-4-neon", vendor="google", effort="high")
    (fac / "roster.yml").write_text(yaml.safe_dump(roster, sort_keys=False))
    demo = fac.parent / "demo"
    stale = {"schema_version": 1, "seats": {"build": {"model": "claude-opus-5-5", "vendor": "anthropic",
                                                      "effort": "medium", "fallback": None}}}
    (demo / ".jflow" / "config.json").write_text(json.dumps(stale) + "\n")
    git(demo, "add", ".jflow/config.json")
    git(demo, "commit", "-qm", "stale config")

    a = argparse.Namespace(root=str(fac), conductor=str(stub), config=None, jflow=None, chat_permissions=None)
    c = hq_web.Console(hq, a, chat.discover(hq, fac.resolve(), [], []))
    server = ThreadingHTTPServer(("127.0.0.1", 0), hq_web.Handler)
    server.console, server.allowed_hosts = c, set()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/threads", method="POST",
                                     data=json.dumps({"target": "org/demo#7"}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            assert r.status == 202
        t = c.threads["org/demo#7"]
        import time
        deadline = time.time() + 15
        while t.proc is not None and time.time() < deadline:
            time.sleep(0.05)
    finally:
        server.shutdown()
        c.stop_all()
    [entry] = [json.loads(line) for line in log.read_text().splitlines()]
    assert entry["config"]["seats"]["build"]["model"] == "gemini-4-neon"
    assert json.loads((demo / ".jflow" / "config.json").read_text()) == stale


def commit_hq_yml(fac: Path, patch: dict) -> None:
    cfg = yaml.safe_load((fac / "hq.yml").read_text())
    cfg.update(patch)
    (fac / "hq.yml").write_text(yaml.safe_dump(cfg, sort_keys=False))
    git(fac, "add", "hq.yml")
    git(fac, "commit", "-qm", "update hq.yml")


def test_settings_save_preserves_vault_scopes_and_blocks_direct_vault_edits(fac):  # #299 row 2
    commit_hq_yml(fac, {"vault": ["FACTORY_KEY"], "repo_vaults": {"org/demo": ["R_KEY", "DEMO_KEY"]}})
    assert hq.check_root(fac, "all")[0] == []
    view = hq_web.views.settings(hq, fac, wake_live={}, workflows_live={})
    assert "vault" not in view["switches"] and "repo_vaults" not in view["switches"]

    call = serve(fac)
    try:
        code, body = call("inst", {"edits": {"hq.yml": {"gate_label": "waits-on-human",
                                                        "repos": ["org/inst", "org/demo", "org/extra"]}},
                                   "mode": "commit"})
        assert code == 200 and body["files"] == ["hq.yml"], body
        saved = yaml.safe_load(git(fac, "show", "HEAD:hq.yml"))
        assert saved["gate_label"] == "waits-on-human" and saved["repos"] == ["org/inst", "org/demo", "org/extra"]
        assert saved["vault"] == ["FACTORY_KEY"] and saved["repo_vaults"] == {"org/demo": ["R_KEY", "DEMO_KEY"]}
        assert hq.check_root(fac, "all")[0] == []

        before = state(fac)
        for direct in ({"vault": [TOKEN]}, {"repo_vaults": {"org/demo": [TOKEN]}}):
            code, body = call("inst", {"edits": {"hq.yml": direct}, "mode": "commit"})
            assert code == 400 and "hq web cannot edit" in body["error"], body
            assert TOKEN not in json.dumps(body) and state(fac) == before
    finally:
        call.server.shutdown()
        call.server.server_close()


PLAIN_SECRET = "hunter2 is the password"


@pytest.mark.parametrize(("patch", "edits", "error", "hidden"), [
    ({"vault": ["FACTORY_KEY"], "repo_vaults": {"org/demo": ["DEMO_KEY"]}},
     {"hq.yml": {"repos": ["org/inst"]}},
     "hq.yml: repo_vaults org/demo: org/demo is not in repos", None),
    ({"vault": ["bad-name"]},
     {"hq.yml": {"gate_label": "waits-on-human"}},
     "hq.yml: vault entry 1 must be an UPPER_SNAKE name", "bad-name"),
    ({"repo_vaults": {"org/demo": ["bad-repo-entry"]}},
     {"hq.yml": {"gate_label": "waits-on-human"}},
     "hq.yml: repo_vaults org/demo entry 1 must be an UPPER_SNAKE name", "bad-repo-entry"),
    ({"vault": [TOKEN]},
     {"hq.yml": {"gate_label": "waits-on-human"}},
     "looks like a secret value ([redacted])", TOKEN),
    ({"vault": PLAIN_SECRET, "repo_vaults": PLAIN_SECRET},
     {"hq.yml": {"gate_label": "waits-on-human"}},
     "hq.yml: vault must be a list of entry names", PLAIN_SECRET),
    ({"repo_vaults": {"org/other": ["OTHER_KEY"]}},
     {"hq.yml": {"gate_label": "waits-on-human"}},
     "hq.yml: repo_vaults org/other: org/other is not in repos", None),
    ({"repo_vaults": {"not a repo": ["OTHER_KEY"]}},
     {"hq.yml": {"gate_label": "waits-on-human"}},
     "hq.yml: repo_vaults key 1 must be a connected repo as owner/name", "not a repo"),
    ({"vault": ["SHARED_KEY"], "repo_vaults": {"org/demo": ["SHARED_KEY"]}},
     {"hq.yml": {"gate_label": "waits-on-human"}},
     "name an entry at one level", None),
], ids=["remove-scoped-repo", "malformed-vault-name", "malformed-repo-vault-name", "secret-vault-value",
        "scalar-vault-value", "unconnected-repo-vault", "malformed-repo-key", "duplicate-vault-level"])
def test_settings_save_rejects_invalid_vault_config_without_leaking_values(fac, patch, edits, error, hidden):
    valid = patch == {"vault": ["FACTORY_KEY"], "repo_vaults": {"org/demo": ["DEMO_KEY"]}}
    call = None if valid else serve(fac)  # hq web starts on a valid hq.yml, then the bad one is committed (#368)
    commit_hq_yml(fac, patch)
    if valid:
        view = hq_web.views.settings(hq, fac, wake_live={}, workflows_live={})
        assert "vault" not in view["switches"] and "repo_vaults" not in view["switches"]
    else:
        with pytest.raises(hq.HqError) as exc:
            hq_web.views.settings(hq, fac, wake_live={}, workflows_live={})
        assert error in str(exc.value)
        if hidden:
            assert hidden not in str(exc.value)
        assert any(error in e for e in hq.check_root(fac, "all")[0])
        with pytest.raises(hq.HqError) as cold:
            serve(fac)
        assert error in str(cold.value) and (not hidden or hidden not in str(cold.value))
    before = state(fac)
    call = call or serve(fac)
    try:
        code, body = call("inst", {"edits": edits, "mode": "commit"})
        if valid:
            assert code == 400 and any(error in e for e in body["errors"]), body
        else:
            assert code == 503 and body["code"] == "hq_web_stopped" and "hq.yml" in body["error"], body
            assert error not in body["error"]
        if hidden:
            assert hidden not in json.dumps(body)
        assert state(fac) == before
    finally:
        call.server.shutdown()
        call.server.server_close()
