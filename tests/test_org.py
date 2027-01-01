"""The HQ repo (#283): org.yml, `hq org init` and `hq org check`, and every run under an HQ keeping its rules."""
import json
import os
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import test_conduct
import yaml
from test_conduct import HQ, add_roster, conduct, instance, run, stub_calls, target_repo

ws = test_conduct.ws  # the workspace fixture: an instance folder, a stub conductor and its log

SECRET = "sk-ant-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"  # fake, shaped like a real API key
# gh: logs each call to $STUB_GH_LOG; `issue view N` prints $STUB_ISSUES[N], as JSON unless it is a string, and an
# issue not there has no labels. $STUB_GH_FAIL fails every call with that text, as gh does offline.
GH = """import json, os, sys
with open(os.environ["STUB_GH_LOG"], "a") as out:
    out.write(json.dumps(sys.argv[1:]) + "\\n")
if os.environ.get("STUB_GH_FAIL"):
    sys.exit(os.environ["STUB_GH_FAIL"])
if sys.argv[1:2] == ["api"] and len(sys.argv) >= 3 and sys.argv[2].startswith("repos/") and sys.argv[2].count("/") == 2:
    print(json.dumps({"visibility": "public", "private": False, "default_branch": "main"}))
    sys.exit(0)
if sys.argv[1:3] != ["issue", "view"]:
    sys.exit("gh stub: only issue view")
got = json.loads(os.environ.get("STUB_ISSUES", "{}")).get(sys.argv[3], {"labels": []})
print(got if isinstance(got, str) else json.dumps(got))
"""


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, check=True).stdout


def make_hq(path: Path, factories: list[str], **org) -> Path:
    """An HQ checkout with origin acme/hq: org.yml over `hq org init`'s strict defaults, BRAND.md as its doc, a vault
    entry name and owners, all committed."""
    assert hq.main(["org", "init", str(path), "--name", "acme", *[a for f in factories for a in ("--factory", f)]]) == 0
    git(path, "remote", "add", "origin", "https://github.com/acme/hq.git")
    (path / "BRAND.md").write_text("# Brand voice\n\nPlain words.\n")
    data = {**yaml.safe_load((path / "org.yml").read_text()), "owners": ["alice"], "docs": ["BRAND.md"],
            "vault": ["STRIPE_KEY"], **org}
    (path / "org.yml").write_text(yaml.safe_dump(data, sort_keys=False))
    git(path, "add", ".")
    git(path, "commit", "-qm", "hq")
    return path


def factory(ws):
    """inst connecting acme/demo, with lanes, so `hq check all` passes on it as it stands."""
    inst = instance(ws, repos=["acme/demo"])
    cfg = yaml.safe_load((inst / "hq.yml").read_text())
    cfg.pop("jev", None)
    cfg.pop("hosted_agents", None)
    (inst / "hq.yml").write_text(yaml.safe_dump({**cfg, "lanes": hq.DEFAULT_LANES, "default_lane": "jflow"}))
    return inst


def host(ws, **config):
    file = hq.factories_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(yaml.safe_dump(config))
    return file


def gh_calls(ws):
    log = ws / "gh.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


@pytest.fixture
def org(ws, monkeypatch):
    """Factory `inst` (origin acme/inst) connecting acme/demo, listed in HQ acme/hq beside it, which this host's
    factories.yml `hq:` points at, and a stub gh first on PATH."""
    (ws / "bin").mkdir()
    (ws / "bin" / "gh").write_text(f"#!{sys.executable}\n{GH}")
    (ws / "bin" / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{ws / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("STUB_GH_LOG", str(ws / "gh.jsonl"))
    for key in ("STUB_ISSUES", "STUB_GH_FAIL", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(key, raising=False)
    inst = factory(ws)
    git(inst, "init", "-q", "-b", "main")
    git(inst, "remote", "add", "origin", "https://github.com/acme/inst.git")
    target_repo(ws / "work" / "demo", "acme/demo")
    hq_dir = make_hq(ws / "work" / "hq-org", ["acme/inst"])
    host(ws, hq=str(hq_dir), chat_permissions="ask")
    return inst, hq_dir


def test_a_factory_loads_its_hq_read_only_on_every_run(ws, org):  # row 1
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    inst, hq_dir = org
    assert run("org", "check", str(hq_dir), cwd=ws).returncode == 0
    ctx = run("context", "acme/demo#42", cwd=inst)
    assert ctx.returncode == 0, ctx.stderr
    assert f"hq: {hq_dir}\n" in ctx.stdout and f"hq BRAND.md: {hq_dir / 'BRAND.md'}\n" in ctx.stdout

    class _Ok(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Ok)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ep = f"http://127.0.0.1:{srv.server_address[1]}"
        pstub = ws / "policy-stub.py"
        pstub.write_text((ws / "stub.py").read_text().replace("--selection-policy P]", "--selection-policy P] [--policy F]"))
        ccfg = ws / "conductor-local.json"
        ccfg.write_text(json.dumps({
            "schema_version": 1,
            "routes": {"anthropic": {"local_only": True, "cli": "claude", "endpoint": ep,
                                     "endpoint_env": "ANTHROPIC_BASE_URL"}},
        }))
        jcfg = ws / "jflow-local.json"
        jcfg.write_text(json.dumps({
            "schema_version": 1, "different_vendors": False,
            "seats": {"build": {"model": "m", "vendor": "anthropic", "effort": "high", "fallback": None}},
        }))
        env = {**os.environ, "JFLOW_CONFIG": str(jcfg)}
        # Allow different_vendors: true with a second local route on openai (codex)
        ccfg.write_text(json.dumps({
            "schema_version": 1,
            "routes": {
                "anthropic": {"local_only": True, "cli": "claude", "endpoint": ep, "endpoint_env": "ANTHROPIC_BASE_URL"},
                "openai": {"local_only": True, "cli": "codex", "endpoint": ep},
            },
        }))
        jcfg.write_text(json.dumps({
            "schema_version": 1, "different_vendors": True,
            "seats": {
                "build": {"model": "m", "vendor": "anthropic", "effort": "high", "fallback": None},
                "check": {"model": "c", "vendor": "openai", "effort": "high", "fallback": None},
            },
        }))
        result = subprocess.run(
            [sys.executable, str(HQ), "conduct", "acme/demo#42", "--conductor", str(pstub), "--config", str(ccfg)],
            capture_output=True, text=True, cwd=inst, env=env,
        )
    finally:
        srv.shutdown()
        srv.server_close()
    assert result.returncode == 0, result.stderr
    [call] = stub_calls(ws)
    assert "--policy" in call["argv"]
    worktree = Path(call["argv"][call["argv"].index("--repo") + 1])
    record = json.loads((Path(git(worktree, "rev-parse", "--absolute-git-dir").strip()) / "jflow" / "42" /
                         hq.org.CONTEXT_FILE).read_text())
    assert record == {"repo": "acme/hq", "path": str(hq_dir), "hq_id": None, "source": f"{hq.factories_file()} hq",
                      "head": git(hq_dir, "rev-parse", "HEAD").strip(), "name": "acme", "factory": "acme/inst",
                      "policy": {"jev": False, "hosted_agents": False, "different_vendors": True,
                                 "zero_human_merge": False},
                      "owners": ["alice"], "docs": {"BRAND.md": str(hq_dir / "BRAND.md")}, "vault": ["STRIPE_KEY"]}
    assert git(hq_dir, "status", "--porcelain") == ""


@pytest.mark.parametrize("change, rule", [  # row 2
    (lambda d, data: (d / "brain" / "raw").mkdir(parents=True), "brain/: an HQ has no brain"),
    (lambda d, data: data.update(brain="brain"), "org.yml: brain: an HQ has no brain"),
    (lambda d, data: data.update(vault=["STRIPE_KEY", SECRET]), "org.yml: vault entry 2 looks like a secret value"),
    (lambda d, data: data.update(vault=["stripe key"]), "org.yml: vault entry 1 must be an UPPER_SNAKE name"),
    (lambda d, data: data.update(docs=["../outside.md"]), "org.yml: docs entry ../outside.md leaves the HQ repo"),
    (lambda d, data: data.update(docs=["/etc/passwd.md"]), "org.yml: docs entry /etc/passwd.md leaves the HQ repo"),
    (lambda d, data: data.update(docs=["MISSING.md"]), "org.yml: docs entry MISSING.md does not exist"),
    (lambda d, data: data.update(factories=["acme"]), "org.yml: factories entry 'acme' must be owner/name"),
    (lambda d, data: data.update(jev="no"), "org.yml: jev must be true or false"),
    (lambda d, data: data.pop("zero_human_merge"), "org.yml: zero_human_merge must be true or false"),
    (lambda d, data: data.update(upstream_brains=["x"]), "org.yml: unknown key upstream_brains"),
])
def test_org_check_names_each_broken_rule_and_never_a_secret(ws, change, rule):
    hq_dir = make_hq(ws / "hq-org", ["acme/inst"])
    (ws / "outside.md").write_text("# outside\n")
    data = yaml.safe_load((hq_dir / "org.yml").read_text())
    change(hq_dir, data)
    (hq_dir / "org.yml").write_text(yaml.safe_dump(data, sort_keys=False))
    result = run("org", "check", str(hq_dir), cwd=ws)
    assert result.returncode == 1 and rule in result.stdout, result.stdout + result.stderr
    assert SECRET not in result.stdout + result.stderr


def test_org_init_scaffolds_a_valid_hq_and_never_overwrites(ws):
    assert run("org", "init", str(ws / "acme-hq"), cwd=ws).returncode == 0
    assert (ws / "acme-hq" / ".git").is_dir() and run("org", "check", str(ws / "acme-hq"), cwd=ws).returncode == 0
    again = run("org", "init", str(ws / "acme-hq"), cwd=ws)
    assert again.returncode == 1 and "exists" in again.stderr


@pytest.mark.parametrize("hq_yml, roster, flags, rule", [  # row 3
    ({"jev": True}, None, [], "hq.yml: jev: true, but HQ acme/hq sets jev: false"),
    ({"hosted_agents": True}, None, [], "hq.yml: hosted_agents: true, but HQ acme/hq sets hosted_agents: false"),
    ({"owners": ["alice", "mallory"]}, None, [], "hq.yml: owners mallory are not owners of HQ acme/hq"),
    ({"hq": "other/hq"}, None, [], "hq.yml says hq: other/hq, but this host's HQ"),
    ({}, {"different_vendors": False}, [], "roster.yml: different_vendors: false, but HQ acme/hq sets"),
    ({}, None, ["--zero-human-merge"], "--zero-human-merge: HQ acme/hq sets zero_human_merge: false"),
])
def test_a_factory_cannot_loosen_its_hq(ws, org, hq_yml, roster, flags, rule):
    inst, _ = org
    (inst / "hq.yml").write_text(yaml.safe_dump({**yaml.safe_load((inst / "hq.yml").read_text()), **hq_yml}))
    if roster:
        (inst / "roster.yml").write_text(yaml.safe_dump({"schema_version": 1, **roster}))
    commands = [run("--hq", str(org[1]), "conduct", "acme/demo#3", "--conductor", str(ws / "stub.py"), *flags, cwd=inst)]
    if not flags:
        commands += [run("check", "all", cwd=inst),
                     subprocess.run([sys.executable, str(HQ), "route", "--suggest", "--title", "t", "--body-file", "-"],
                                    input="body", capture_output=True, text=True, cwd=inst)]
    for result in commands:
        out = result.stdout + result.stderr
        assert result.returncode != 0 and rule in out, out
    assert stub_calls(ws) == []  # conductor never started
    assert not (ws / "state" / "hq" / "worktrees").exists()  # nor did its worktree


@pytest.mark.parametrize("where", ["factory", "target", "branch", "flag"])  # check-1 defect 2
def test_no_jflow_config_a_run_reads_may_turn_different_vendors_off(ws, org, where):
    inst, hq_dir = org
    if where != "factory":
        for p in (hq_dir / "org.yml", inst / "hq.yml"):
            d = yaml.safe_load(p.read_text())
            p.write_text(yaml.safe_dump({**d, "jev": True, "hosted_agents": True}, sort_keys=False))
    demo = ws / "work" / "demo"
    off = json.dumps({"schema_version": 1, "different_vendors": False})
    extra = []
    if where == "factory":  # the factory's own config: what `hq check all` checks
        (inst / ".jflow").mkdir()
        (inst / ".jflow" / "config.json").write_text(off)
        result = run("check", "all", cwd=inst)
    else:
        if where == "flag":
            (ws / "off.json").write_text(off)
            extra = ["--config", str(ws / "off.json")]
        else:  # committed on main, or only on the run's jflow/5 branch, which its worktree checks out
            if where == "branch":
                git(demo, "checkout", "-q", "-b", "jflow/5")
            (demo / ".jflow").mkdir()
            (demo / ".jflow" / "config.json").write_text(off)
            git(demo, "add", ".")
            git(demo, "commit", "-qm", "vendors off")
            if where == "branch":
                git(demo, "checkout", "-q", "main")
        result = conduct(ws, inst, "acme/demo#5", *extra)
        assert stub_calls(ws) == []
    out = result.stdout + result.stderr
    assert result.returncode == 1 and "different_vendors: false, but HQ acme/hq sets different_vendors: true" in out, out


@pytest.mark.parametrize("pinned, code", [(None, 0), (False, 1), (True, 0)])  # check-2 defect 1
def test_a_run_is_judged_by_the_config_hq_hands_it(ws, org, pinned, code):
    """Under roster.yml, hq's own JFLOW_CONFIG sets different_vendors, so a stale repo config of false never counts;
    a pinned trial config that says false does, even after the roster says true."""
    inst, hq_dir = org
    for p in (hq_dir / "org.yml", inst / "hq.yml"):
        d = yaml.safe_load(p.read_text())
        p.write_text(yaml.safe_dump({**d, "jev": True, "hosted_agents": True}, sort_keys=False))
    add_roster(inst)  # different_vendors unset: the runtime config hq writes says true
    demo = ws / "work" / "demo"
    (demo / ".jflow").mkdir()
    (demo / ".jflow" / "config.json").write_text(json.dumps({"schema_version": 1, "different_vendors": False}))
    git(demo, "add", ".")
    git(demo, "commit", "-qm", "stale repo config")
    assert run("check", "all", cwd=inst).returncode == 0
    if pinned is not None:  # a trial pinned this run before; its config is what conductor gets on a rerun
        worktree, _ = hq.jflow_worktree(demo, "acme/demo", 5)
        folder = hq.run_dir(worktree, 5)
        folder.mkdir(parents=True)
        (folder / hq.TRIAL_PIN).write_text(json.dumps({"trial_id": "t1", "arm": "challenger", "reason": "r",
                                                       "lane": "jflow", "selection_policy": "challenger"}))
        config = hq.runtime_jflow_config(yaml.safe_load((inst / "roster.yml").read_text()), "acme/demo", inst)
        (folder / hq.TRIAL_CONFIG).write_text(json.dumps({**config, "different_vendors": pinned}))
    result = conduct(ws, inst, "acme/demo#5")
    out = result.stdout + result.stderr
    assert result.returncode == code, out
    if code:
        assert f"{hq.TRIAL_CONFIG}: different_vendors: false, but HQ acme/hq" in out and stub_calls(ws) == []
    else:
        assert len(stub_calls(ws)) == 1


def test_a_linked_worktree_beside_the_hq_is_a_factory_checkout(ws, org):  # check-1 defect 3
    _, hq_dir = org
    two = target_repo(ws / "two-main", "acme/two")
    git(two, "worktree", "add", "-q", "--detach", str(ws / "work" / "two"))
    assert hq.org.factory_checkout(hq, hq_dir, "acme/two", {}) == (ws / "work" / "two").resolve()
    assert hq.org.factory_checkout(hq, hq_dir, "acme/inst", {}) == (ws / "work" / "inst").resolve()


def test_a_declared_hq_checks_syntax_alone_and_runs_need_the_checkout(ws):  # row 7
    inst = factory(ws)
    target_repo(ws / "work" / "demo", "acme/demo")
    cfg = yaml.safe_load((inst / "hq.yml").read_text())
    (inst / "hq.yml").write_text(yaml.safe_dump({**cfg, "hq": "acme/hq"}))
    assert run("check", "all", cwd=inst).returncode == 0
    for command in (["context", "acme/demo#1"], ["conduct", "acme/demo#1", "--conductor", str(ws / "stub.py")]):
        result = run(*command, cwd=inst)
        assert result.returncode == 1 and "factories.yml" in result.stderr and "--hq" in result.stderr, result.stderr
    assert stub_calls(ws) == []
    (inst / "hq.yml").write_text(yaml.safe_dump({**cfg, "hq": "not a repo"}))
    bad = run("check", "all", cwd=inst)
    assert bad.returncode == 1 and "hq.yml: hq must be your HQ repo as owner/name" in bad.stdout


def test_hq_comes_from_the_flag_then_env_then_factories_yml(ws, org, monkeypatch):
    _, hq_dir = org
    other = make_hq(ws / "other-hq", [])
    assert hq.org.host_hq(hq, None) == (hq_dir, f"{hq.factories_file()} hq")
    monkeypatch.setenv("HQ_ORG", str(other))
    assert hq.org.host_hq(hq, None) == (other, "$HQ_ORG")
    assert hq.org.host_hq(hq, str(hq_dir)) == (hq_dir, "--hq")
    monkeypatch.setenv("HQ_ORG", str(ws / "nowhere"))
    with pytest.raises(hq.HqError, match="not an HQ checkout"):
        hq.org.host_hq(hq, None)


@pytest.mark.usefixtures("org")
def test_a_standalone_factory_ignores_an_hq_that_does_not_list_it(ws):  # row 9's other side
    lone = factory(ws / "lone")
    assert hq.org.enforce(hq, lone) is None and run("check", "all", cwd=lone).returncode == 0


LABELLED = {"labels": [{"name": "bug"}, {"name": "zero-human-merge"}]}


def no_run_started(ws):
    assert stub_calls(ws) == []  # conductor never started
    assert not (ws / "state" / "hq" / "worktrees").exists()  # nor did its worktree


@pytest.mark.parametrize("issues, flags, rule", [  # #291 rows 1 and 2
    ({"3": LABELLED}, [], "acme/demo#3 has the zero-human-merge label, but HQ acme/hq sets zero_human_merge: false"),
    ({"3": LABELLED}, ["--lane", "jflow"], "acme/demo#3 has the zero-human-merge label"),
    ({}, ["--zero-human-merge"], "--zero-human-merge: HQ acme/hq sets zero_human_merge: false"),
])
def test_a_strict_hq_refuses_zero_human_merge_by_label_or_flag(ws, org, monkeypatch, issues, flags, rule):
    monkeypatch.setenv("STUB_ISSUES", json.dumps(issues))
    result = conduct(ws, org[0], "acme/demo#3", *flags)
    assert result.returncode == 1 and rule in result.stderr and "Traceback" not in result.stderr, result.stderr
    no_run_started(ws)


@pytest.mark.parametrize("answer, why", [  # #291 row 5
    ("FAIL", "it could not read the issue: gh issue view 3 failed: HTTP 502"),
    ("not json", "gh's answer was not JSON"),
    ({}, "gh's answer had no list of labels"),
    ({"labels": None}, "gh's answer had no list of labels"),
    ({"labels": ["zero-human-merge"]}, "gh's answer had no list of labels"),
    ({"labels": [{"name": 7}]}, "gh's answer had no list of labels"),
    ({"labels": [{"name": "  "}]}, "gh's answer had no list of labels"),
    ([], "gh's answer had no list of labels"),
])
def test_labels_hq_cannot_read_refuse_the_run(ws, org, monkeypatch, answer, why):
    if answer == "FAIL":
        monkeypatch.setenv("STUB_GH_FAIL", "HTTP 502: Bad Gateway")
    else:
        monkeypatch.setenv("STUB_ISSUES", json.dumps({"3": answer}))
    result = conduct(ws, org[0], "acme/demo#3")
    assert result.returncode == 1 and "Traceback" not in result.stderr, result.stderr
    assert "zero_human_merge: false" in result.stderr and why in result.stderr, result.stderr
    no_run_started(ws)


def test_a_label_added_while_stopped_blocks_the_answer(ws, org, monkeypatch):  # #291 row 4, CLI
    inst, hq_dir = org
    for p in (hq_dir / "org.yml", inst / "hq.yml"):
        d = yaml.safe_load(p.read_text())
        p.write_text(yaml.safe_dump({**d, "jev": True, "hosted_agents": True}, sort_keys=False))
    monkeypatch.setenv("STUB_EXIT", "2")  # conductor stops at a question
    assert conduct(ws, inst, "acme/demo#4").returncode == 2
    monkeypatch.setenv("STUB_ISSUES", json.dumps({"4": LABELLED}))
    result = conduct(ws, inst, "acme/demo#4", "--answer", "yes")
    assert result.returncode == 1 and "acme/demo#4 has the zero-human-merge label" in result.stderr, result.stderr
    assert len(stub_calls(ws)) == 1 and not (inst / "scores" / "decisions.jsonl").exists()


def test_permitted_work_still_starts(ws, org, monkeypatch):  # #291 row 6
    inst, hq_dir = org
    for p in (hq_dir / "org.yml", inst / "hq.yml"):
        d = yaml.safe_load(p.read_text())
        p.write_text(yaml.safe_dump({**d, "jev": True, "hosted_agents": True}, sort_keys=False))
    assert conduct(ws, inst, "acme/demo#5").returncode == 0  # ordinary work under the ban, empty label list
    assert gh_calls(ws) == [["issue", "view", "5", "--repo", "acme/demo", "--json", "labels"]]
    monkeypatch.setenv("STUB_ISSUES", json.dumps({"6": LABELLED}))
    data = yaml.safe_load((hq_dir / "org.yml").read_text())
    (hq_dir / "org.yml").write_text(yaml.safe_dump({**data, "zero_human_merge": True}))
    assert conduct(ws, inst, "acme/demo#6").returncode == 0  # a permissive HQ
    host(ws, chat_permissions="ask")  # no HQ: a standalone factory
    assert conduct(ws, inst, "acme/demo#8").returncode == 0  # not #6, a run under an HQ
    assert len(stub_calls(ws)) == 3 and len(gh_calls(ws)) == 1  # neither looked the labels up
    host(ws, hq=str(hq_dir))
    (hq_dir / "org.yml").write_text(yaml.safe_dump(data))
    monkeypatch.setenv("STUB_GH_FAIL", "error connecting to api.github.com")
    offline = conduct(ws, inst, "acme/demo#7", "--zero-human-merge")
    assert offline.returncode == 1 and "--zero-human-merge: HQ acme/hq sets zero_human_merge: false" in offline.stderr
    assert len(stub_calls(ws)) == 3
