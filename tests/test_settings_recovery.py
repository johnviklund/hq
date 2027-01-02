"""One settings layer, and what each reader does with a fault and after its repair (#368). The six suites this one adds to
stay as they were: test_strict_reads.py, test_strict_launch.py, test_web_stop.py, test_hosts_web.py, test_web_chat.py and
test_web_config.py. Every case holds on Python 3.9 and 3.14."""
import argparse
import base64
import contextlib
import json
import os
import pwd
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import hq
import pytest
import settings_audit
import test_hosts_web
import test_review_state
import test_strict_launch
import test_strict_reads
import test_vault
import test_wake
import test_web
import test_web_chat
import test_web_config
import test_web_stop
import test_web_t3
import yaml
from conftest import STUB_JFLOW
from test_conduct import JFLOW, add_roster, stub_calls, target_repo
from test_hosts import A_KEY, org_at, register, seen, set_key, studio, vault_calls
from test_org import git, host
from test_strict_launch import GOOD
from test_strict_reads import NEW, RUN_KEY, edit, locked, loose, ref, start_web, stops
from test_vault import hq_cmd, sha
from test_web import finished, wait_until
from test_web_chat import seed_roster
from test_web_stop import CONFIG, OTHERS, REGISTRY, ask, both, changed, gone, text

import hq_web
from hq_engine import session_scope
from hq_web import chat, t3

ws, box = test_strict_reads.ws, test_strict_reads.box
org_a, cli, keyed = test_strict_reads.org_a, test_strict_reads.cli, test_strict_reads.keyed
ready, nightly = test_strict_launch.ready, test_strict_launch.nightly
web, chats, hosted, two_hqs = test_web_chat.web, test_web_chat.chats, test_hosts_web.hosted, test_web_stop.two_hqs
fac = test_web_config.fac
bridge, _bridge_template = test_web_t3.bridge, test_web_t3._bridge_template
pytestmark = test_strict_reads.pytestmark

NO_PATHS = {"an unknown user": "~no_such_user_hq/x", "a NUL byte": "a\0b"}


def fails(r, *words):
    """`stops` for a report: it still prints its result."""
    stops(r, *words)
    assert r.stdout
    return r


# ---------------------------------------------------------------- the registry, `paths:` and git

@pytest.mark.parametrize("name", NO_PATHS)
def test_a_path_this_host_cannot_use_stops_and_comes_back(org_a, cli, name):  # row 1
    _ws, a, inst = org_a
    good = hq.factories_file().read_text()
    context = ("context", "org/demo#1")
    host(None, hq=str(a), paths={"org/other": NO_PATHS[name]})
    stops(cli(inst, *context), "factories.yml", "org/other is not a path")
    assert json.loads(fails(cli(inst, "org", "list", "--json"), "org/other is not a path").stdout)["ok"] is False
    checks = {c["id"]: c for c in json.loads(fails(cli(inst, "check", "readiness", "--json")).stdout)["checks"]}
    assert checks["hq_policy"]["status"] == "fail" and "org/other is not a path" in checks["hq_policy"]["message"]
    hq.factories_file().write_text(good)
    with text(inst / ".hq" / "repos.yml", yaml.safe_dump({"org/demo": NO_PATHS[name]})):
        stops(cli(inst, *context), "repos.yml", "org/demo")
        checks = {c["id"]: c for c in json.loads(fails(cli(inst, "check", "readiness", "--json")).stdout)["checks"]}
        assert [c for c in checks.values() if c["status"] == "fail" and "repos.yml" in c["message"]], checks
    assert f"hq: {a}\n" in cli(inst, *context).stdout


def test_a_factory_known_by_its_origin_alone_stops_on_every_registry_fault(org_a, cli):  # row 1
    """Without the registry it would look standalone, so each fault stops context and vault set, and each repair helps."""
    ws, a, inst = org_a
    file, folder = hq.factories_file(), hq.factories_file().parent
    good, stored = file.read_text(), (ws / "store.json").read_bytes()
    vault_calls(ws)

    @contextlib.contextmanager
    def at(path, make):
        shutil.rmtree(folder) if path is folder else file.unlink()
        make(path)
        yield
        path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()
        folder.mkdir(exist_ok=True)
        file.write_text(good)

    makes = {"dangling": lambda p: p.symlink_to("gone"), "a loop": lambda p: p.symlink_to(p), "a pipe": os.mkfifo}
    faults = {"locked folder": locked(folder), "locked file": locked(file), "a folder": at(file, lambda p: p.mkdir()),
              "a file as folder": at(folder, lambda p: p.write_text("x")),
              **{f"{name} at {path.name}": at(path, make) for path in (file, folder) for name, make in makes.items()}}
    for name, fault in faults.items():
        with fault:
            for args in (("context", "org/demo#1"), ("vault", "set", "HQ_KEY")):
                r = cli(inst, *args)
                stops(r, "factories.yml: cannot read")
                assert "hq: (none)" not in r.stdout, name
        assert f"hq: {a}\n" in cli(inst, "context", "org/demo#1").stdout, name
    assert vault_calls(ws) == [] and (ws / "store.json").read_bytes() == stored


def test_git_gets_no_more_than_its_time(org_a, cli, monkeypatch, tmp_path):  # row 1
    """Whatever makes it wait, and none is left behind."""
    _ws, _a, inst = org_a
    slow = tmp_path / "slow"
    slow.mkdir()
    (slow / "git").write_text(f"#!/bin/sh\necho $$ >> {slow / 'pids'}\nexec sleep 60\n")
    (slow / "git").chmod(0o755)
    monkeypatch.setattr(hq.identity, "GIT_WAIT", 0.5)
    with monkeypatch.context() as m:
        m.setenv("PATH", f"{slow}{os.pathsep}{os.environ['PATH']}")
        began = time.monotonic()
        with pytest.raises(hq.HqError, match="git cannot read the repo"):
            hq.hosts.check_git(hq, inst)
        assert time.monotonic() - began < 10
    for pid in (slow / "pids").read_text().split():
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid), 0)
    assert cli(inst, "context", "org/demo#1").returncode == 0


NEEDS_CHECKOUT = [("feed",), ("sweep", "org/demo"), ("policy", "org/demo#1"), ("review-state", "org/demo#1"),
                  ("decisions", "sync", "org/demo"), ("worktrees", "prune"), ("scores", "--live")]


def test_a_broken_map_of_checkouts_is_not_a_repo_without_one(org_a, cli, monkeypatch):  # row 3
    """These go on for a repo that is not cloned here, and must not take one they cannot find for that."""
    ws, _a, inst = org_a
    monkeypatch.setattr(hq.privacy, "classify_flow", lambda *_: "permitted")
    monkeypatch.setattr(hq, "gh", lambda *_, parse_json=False, **__: [] if parse_json else "")
    (ws / "work" / "demo").rename(ws / "elsewhere")
    word = "repos.yml: must map each owner/repo once"
    for args in NEEDS_CHECKOUT:
        assert cli(inst, *args).returncode == 0, args
        with text(inst / ".hq" / "repos.yml", "demo: /x\n"):
            stops(cli(inst, *args), word)


def test_no_step_behind_a_command_reads_a_broken_map_as_no_checkout_either(org_a, cli, monkeypatch):  # row 3
    """Another check stops most of these commands first. The step itself must stop too, whoever calls it."""
    ws, _a, inst = org_a
    monkeypatch.setattr(hq, "gh", lambda *_, parse_json=False, **__: [] if parse_json else "")
    monkeypatch.setattr(hq.privacy, "read_authorized_decisions", lambda *_, **__: [])
    (ws / "work" / "demo").rename(ws / "elsewhere")
    skill, other = ({"category": c, "repo": "org/demo"} for c in ("skill", "other"))
    steps = {"brain": lambda: hq.repo_entries(inst, set(), False),
             "decisions": lambda: [collect() for _, collect in hq.decision_targets(inst, ["org/demo"])],
             "sweep": lambda: [list(runs()) for _, runs in hq.sweep_targets(inst, ["org/demo"])],
             "improve, its skills": lambda: hq.improve_docs(inst, other, "org/demo"),
             "improve, its repo": lambda: hq.improve_docs(inst, skill, None),
             "wake": lambda: hq.wake.has_active_conductor_lock(hq, inst, "org/demo", 1)}
    for name, step in steps.items():
        step()
        with text(inst / ".hq" / "repos.yml", "demo: /x\n"):
            with pytest.raises(hq.HqError) as e:
                step()
            assert "must map each owner/repo once" in str(e.value) and not isinstance(e.value, hq.NoCheckout), name
    assert cli(inst, "policy", "--repo", "org/demo").returncode == 0
    with text(inst / ".hq" / "repos.yml", "demo: /x\n"):
        stops(cli(inst, "policy", "--repo", "org/demo"), "must map each owner/repo once")


def test_an_empty_registry_list_selects_as_a_registry_and_an_absent_one_does_not(box, cli):  # row 1
    """The HQ of `hq:` needs a confirmed remote on a host that uses the registry, and only there."""
    a = org_at(box, "hq-a", ["org/inst"], "org/hq")
    inst = studio(box, "inst", "org/inst", repos=["org/demo"])
    target_repo(box / "work" / "demo", "org/demo")
    git(a, "remote", "set-url", "origin", "https://git.example.com/org/hq.git")
    for keys, want in (({}, 0), ({"hqs": []}, 1), ({"retired_scopes": []}, 1)):
        host(box, hq=str(a), **keys)
        assert (hq.hosts.registered(hq.org.read_host(hq)), cli(inst, "org", "list").returncode) == (bool(want), 0)
        assert f"hq: {a}\n" in cli(inst, "context", "org/demo#1").stdout
    for key in ("hqs", "retired_scopes"):
        host(box, hq=str(a), **{key: None})
        stops(cli(inst, "context", "org/demo#1"), f"{key} must be a list")
        host(box, hq=str(a))
        assert cli(inst, "context", "org/demo#1").returncode == 0


def test_hq_instance_finds_the_claimed_factory_past_folders_it_cannot_read(org_a, cli):  # row 1
    ws, _a, inst = org_a
    work = ws / "work"
    (work / "aaa").mkdir()
    for name in ("aab", "zzz"):
        (work / name).symlink_to(work / name)
    ask_it = ("instance", "--repo", str(work / "demo"))
    with locked(work / "aaa"):
        r = cli(ws, *ask_it)
        assert (r.returncode, r.stdout) == (0, f"{inst}\n"), r.stderr
    with locked(hq.factories_file()):
        stops(cli(inst, "context", "org/demo#1"), "factories.yml: cannot read")
    assert cli(ws, *ask_it).stdout == f"{inst}\n"


def test_a_symlink_to_a_readable_settings_file_is_that_file(org_a, cli):  # row 1
    ws, a, inst = org_a
    edit(a / "org.yml", different_vendors=True)
    (inst / ".hq").mkdir()
    (inst / ".hq" / "repos.yml").write_text(yaml.safe_dump({"org/demo": str(ws / "work" / "demo")}))
    (inst / "roster.yml").write_text("different_vendors: true\n")
    (ws / "aside").mkdir()
    for file in (hq.factories_file(), a / "org.yml", inst / "hq.yml", inst / ".hq" / "repos.yml", inst / "roster.yml"):
        file.rename(ws / "aside" / file.name)
        file.symlink_to(ws / "aside" / file.name)
        set_key(inst, "HQ_KEY", A_KEY)
        if file.name != "roster.yml":  # context also needs the roster's seats
            with text(inst / "roster.yml", None):
                assert f"hq: {a}\n" in cli(inst, "context", "org/demo#1").stdout, file
    (ws / "aside" / "roster.yml").write_text("different_vendors: false\n")  # and it is read through the link
    stops(cli(inst, "vault", "set", "HQ_KEY"), "different_vendors: false, but HQ")


def test_no_command_prints_the_raw_remote_of_an_hq(box, cli):  # row 1
    a = org_at(box, "hq-a", ["org/inst"])
    inst = studio(box, "inst", "org/inst", repos=["org/demo"])
    target_repo(box / "work" / "demo", "org/demo")
    entry = register(box, a)
    git(a, "remote", "add", "origin", f"https://user:{NEW}@git.example.com/changed.git")
    for args in (("context", "org/demo#1"), ("vault", "set", "HQ_KEY"), ("org", "list", "--json"), ("check", "all"),
                 ("org", "update", entry["id"], "--json"), ("check", "readiness", "--json")):
        r = cli(inst, *args)
        assert NEW not in r.stdout + r.stderr and "git.example.com/changed" not in r.stdout + r.stderr, args
        assert args[0] in ("check", "context") or args[1] == "list" or r.returncode, args


def test_a_missing_commit_is_told_from_a_blob_that_shares_its_folder(keyed, cli):  # row 1
    """The commit's exact object goes; one whose name starts with the same two digits stays, and stands in for nothing."""
    box, inst = keyed
    store = (box / "store.json").read_bytes()
    commit = git(inst, "rev-parse", "HEAD").strip()
    for n in range(9999):
        (box / "blob").write_text(f"{n}\n")
        blob = git(inst, "hash-object", str(box / "blob")).strip()
        if blob[:2] == commit[:2]:
            break
    git(inst, "hash-object", "-w", str(box / "blob"))
    kept, lost = loose(inst, blob).read_bytes(), loose(inst, commit).read_bytes()
    mode = loose(inst, commit).stat().st_mode
    loose(inst, commit).unlink()
    test_strict_reads.refuses_all(box, cli, inst, store)
    assert loose(inst, blob).read_bytes() == kept
    loose(inst, commit).write_bytes(lost)
    loose(inst, commit).chmod(mode)
    assert cli(inst, *RUN_KEY).returncode == 0


# ---------------------------------------------------------------- a blank hq.yml or org.yml

BLANK = {"empty": "", "spaces": " \n\n", "a comment": "# owners: [alice]\n"}


@pytest.mark.parametrize("name", BLANK)
def test_a_blank_hq_yml_is_no_factory_without_rules(org_a, cli, name):  # row 3
    ws, _a, inst = org_a
    (ws / "body.md").write_text("/approve\n")
    approve = ("gate", "--event", "comment", "--actor", "bob", "--owner", "bob", "--labels", "needs-human",
               "--body-file", str(ws / "body.md"))
    edit(inst / "hq.yml", owners=["alice"])
    assert json.loads(cli(inst, *approve).stdout)["action"] == "refuse"
    before = (ws / "store.json").read_bytes()
    vault_calls(ws)
    with text(inst / "hq.yml", BLANK[name]):
        for args in (approve, ("vault", "run", "HQ_KEY", "--", sys.executable, "tool.py"), ("vault", "set", "HQ_KEY"),
                     ("context", "org/demo#1")):
            r = cli(inst, *args)
            stops(r, "hq.yml: ")
            assert "approve" not in r.stdout
        assert not (ws / "tool.jsonl").exists() and vault_calls(ws) == [] and (ws / "store.json").read_bytes() == before
    assert seen(ws, inst, "HQ_KEY") == {"HQ_KEY": sha(A_KEY)}


@pytest.mark.parametrize("name", BLANK)
def test_a_blank_org_yml_stops_what_it_governs_and_is_reported(org_a, cli, name):  # row 3
    _ws, a, inst = org_a
    with text(a / "org.yml", BLANK[name]):
        for args in (("context", "org/demo#1"), ("vault", "set", "HQ_KEY"), ("brain", "dream", "--all-factories", "--mock")):
            stops(cli(inst, *args), "org.yml: ")
        for args in (("check", "all"), ("org", "check", str(a))):
            fails(cli(inst, *args), "org.yml: ")
        [org] = json.loads(cli(inst, "org", "list", "--json").stdout)["organizations"]
        assert (org["status"], org["reason"]) == ("unavailable", "invalid_org")
        checks = {c["id"]: c for c in json.loads(fails(cli(inst, "check", "readiness", "--json")).stdout)["checks"]}
        assert checks["hq_policy"]["status"] == "fail" and "org.yml" in checks["hq_policy"]["message"]
        gate = cli(inst, "gate", "--event", "unlabeled", "--label", "needs-human", "--actor", "alice", "--owner", "alice")
        assert gate.returncode == 0 and "Traceback" not in gate.stderr  # its owners are in the factory's own hq.yml
    assert f"hq: {a}\n" in cli(inst, "context", "org/demo#1").stdout


@pytest.mark.parametrize("fault", ["malformed", "locked"])
def test_a_gate_in_a_broken_inner_factory_never_uses_the_outer_ones_rules(org_a, cli, fault):  # row 3
    ws, _a, outer = org_a
    (ws / "body.md").write_text("/approve\n")
    edit(outer / "hq.yml", owners=["bob"])
    inner = outer / "inner"
    inner.mkdir()
    (inner / "hq.yml").write_text((outer / "hq.yml").read_text())
    edit(inner / "hq.yml", owners=["alice"])
    who = ("--actor", "bob", "--owner", "bob")
    asks = {"approve": ("gate", "--event", "comment", *who, "--labels", "needs-human", "--body-file", str(ws / "body.md")),
            "remove": ("gate", "--event", "unlabeled", *who, "--label", "needs-human")}
    assert json.loads(cli(outer, *asks["approve"]).stdout)["action"] == "approve"
    assert json.loads(cli(inner, *asks["approve"]).stdout)["action"] == "refuse"
    assert json.loads(cli(inner, *asks["remove"]).stdout)["action"] == "restore"
    with text(inner / "hq.yml", "owners: [") if fault == "malformed" else locked(inner / "hq.yml"):
        for args in asks.values():
            r = cli(inner, *args)
            stops(r, "inner/hq.yml")
            assert r.stdout == ""


# ---------------------------------------------------------------- one bad value, in each reader that uses it

@pytest.mark.parametrize("keys", [{"lanes": "nope"}, {"lanes": {"jflow": 3}}, {"default_lane": []}, {"default_lane": "gone"}])
def test_a_bad_lane_stops_what_reads_the_lanes(org_a, cli, monkeypatch, keys):  # row 3
    _ws, _a, inst = org_a
    monkeypatch.setattr(hq.privacy, "classify_flow", lambda *_: "permitted")
    monkeypatch.setattr(hq, "active_trial", lambda root: {"id": "t"})
    monkeypatch.setattr(hq, "route_trial", lambda trial, repo, number, facts: {"lane": facts["lane"], "arm": "x", "reason": ""})
    route = ("trials", "route", "org/demo#1", "--json")
    r = cli(inst, *route)
    assert r.returncode == 0 and hq.lane_effort(inst), r.stderr
    edit(inst / "hq.yml", **keys)
    stops(cli(inst, *route), "hq.yml: ", "lane")
    with pytest.raises((hq.HqError, PermissionError), match="lane"):
        hq.lane_effort(inst)
    fails(cli(inst, "check", "all"), "lane")


def test_a_comment_in_an_active_json_file_is_refused_and_an_unused_one_is_not_read(org_a, cli):  # row 3
    _ws, a, inst = org_a
    edit(a / "org.yml", different_vendors=True)
    seats = ("check", "routing")
    with text(inst / ".jflow" / "config.json", "# different_vendors: false\n"):
        for args in (("vault", "set", "HQ_KEY"), ("context", "org/demo#1"), seats, ("check", "all"), ("check", "readiness")):
            stops(cli(inst, *args), ".jflow/config.json")
        with text(inst / "roster.yml", "different_vendors: true\n"):
            set_key(inst, "HQ_KEY", A_KEY)
            stops(cli(inst, *seats), ".jflow/config.json")  # which checks this very file
    with text(inst / ".jflow" / "config.json", " \n"):
        set_key(inst, "HQ_KEY", A_KEY)
        assert "Traceback" not in cli(inst, *seats).stderr


ROUTES = {"agents": {"one": {"name": "One", "family": "a", "build": "m", "plan_review": "m"}},
          "task_types": {"code": {"label": "Code", "maker": "one"}}}
BAD_ROUTES = {"not a map": ["x"], "no map of agents": {**ROUTES, "agents": ["one"]},
              "a wip in words": {**ROUTES, "agents": {"one": {**ROUTES["agents"]["one"], "wip": "two"}}},
              "a list as maker": {**ROUTES, "task_types": {"code": {"label": "Code", "maker": ["one"]}}},
              "an empty list as maker": {**ROUTES, "task_types": {"code": {"label": "Code", "maker": []}}},
              "a number as rubrics": {**ROUTES, "task_types": {"code": {"label": "Code", "rubrics": 3}}},
              "a type without its label": {**ROUTES, "task_types": {"code": {"maker": "one"}}}}


@pytest.mark.parametrize("name", BAD_ROUTES)
def test_a_factory_with_an_hq_yml_still_checks_its_routing(org_a, cli, monkeypatch, name):  # row 3
    _ws, _a, inst = org_a
    issue = {"labels": [{"name": "agent:one"}], "html_url": "u"}
    writes = []
    monkeypatch.setattr(hq, "gh", lambda *args, **_: issue if args[:2] == ("api", "repos/org/demo/issues/1") else writes.append(args))
    monkeypatch.setattr(hq, "search_issues", lambda *_: [])
    (inst / "TEAM.md").write_text("\n".join(x for pair in hq.GENERATED.values() for x in pair) + "\n")
    commands = [("route", "code"), ("docs",), ("status", "org/demo#1", "doing"), ("check", "routing")]
    (inst / "routing.yml").write_text(yaml.safe_dump(ROUTES))
    for args in commands:
        r = cli(inst, *args)
        assert r.returncode == 0, (args, r.stdout + r.stderr)
    team, _ = (inst / "TEAM.md").read_bytes(), writes.clear()
    (inst / "routing.yml").write_text(yaml.safe_dump(BAD_ROUTES[name]))
    for args in (*commands, ("check", "all")):
        stops(cli(inst, *args), "routing.yml")
    assert (inst / "TEAM.md").read_bytes() == team and writes == []


def test_a_locked_jflow_folder_is_one_failed_check_of_a_full_report(org_a, cli):  # row 3
    _ws, _a, inst = org_a
    (inst / ".jflow").mkdir()
    (inst / ".jflow" / "config.json").write_text("{}")
    whole = {c["id"] for c in json.loads(cli(inst, "check", "readiness", "--json").stdout)["checks"]}
    with locked(inst / ".jflow"):
        fails(cli(inst, "check", "all"), ".jflow/config.json", "Permission denied")
        r = fails(cli(inst, "check", "readiness", "--json"))
        checks = json.loads(r.stdout)["checks"]
        assert {c["id"] for c in checks} == whole
        assert [c for c in checks if c["status"] == "fail" and ".jflow" in c["message"]], checks


@pytest.mark.parametrize("name", ["factories.yml", "org.yml", "hq.yml", ".hq/repos.yml"])
def test_no_session_is_given_to_a_factory_whose_settings_repeat_a_key(org_a, name):  # row 3
    """Nor to the folder beside it that would be guessed instead. The other factory keeps its sessions."""
    ws, a, inst = org_a
    other = studio(ws, "other", "org/other", repos=["org/two"], hq="org/hq")
    target_repo(ws / "work" / "two", "org/two")
    edit(a / "org.yml", factories=["org/inst", "org/other"])

    def owners():
        registry = session_scope.ScopeRegistry()
        registry.register_host_org()
        for root in (inst, other):
            registry.register_root_and_projects(root)
        return {(o.factory, o.checkout.name) for o in registry.owners}

    ours, theirs = {("org/inst", "inst"), ("org/inst", "demo")}, {("org/other", "other"), ("org/other", "two")}
    assert owners() >= ours | theirs
    file = {"factories.yml": hq.factories_file(), "org.yml": a / "org.yml"}.get(name, inst / name)
    with text(file, (file.read_text() if file.exists() else "") + "x: 1\nx: 2\n"):
        found = owners()
    if name in ("hq.yml", ".hq/repos.yml"):
        assert not {o for o in found if o in (ours if name == "hq.yml" else {("org/inst", "demo")})}, found
        assert found >= theirs
    assert owners() >= ours | theirs


# ---------------------------------------------------------------- what starts a run

SEATS = {"a list as seat": {"build": []}, "a list as fallback": {"build": {"model": "m", "fallback": []}},
         "a number as model": {"build": {"model": 3}}, "a pool of text": {"build": {"model": "m", "pool": ["m"]}}}
BAD_LAUNCH = {"schema_version true": ("--config", '{"schema_version": true}', "schema_version"),
              "a quoted jev switch": ("--config", '{"schema_version": 1, "jev": {"enabled": "false"}}', "jev.enabled"),
              "a comment": ("CONDUCTOR_CONFIG", "# none\n", "conductor config file"),
              "a blank one": ("--config", " \n", "conductor config file"),
              "a comment in jflow's": ("worktree", "# none\n", ".jflow/config.json"),
              "a blank JFLOW_CONFIG": ("JFLOW_CONFIG", "\n", "JFLOW_CONFIG"),
              "null as review policy": ("worktree", '{"done_policy": null}', "done_policy must be a map"),
              **{name: ("worktree", json.dumps({"seats": seats}), "seats.build") for name, seats in SEATS.items()}}


@pytest.mark.parametrize("name", BAD_LAUNCH)
def test_a_launch_refuses_a_value_that_is_only_nearly_right(ready, name):  # row 3
    _a, conduct, written = ready
    place, words, word = BAD_LAUNCH[name]
    before = written()
    stops(conduct({place: words}), word)
    assert written() == before


@pytest.mark.parametrize("override,want", [(None, 1), ('{"schema_version": 1}', 1),
                                           ('{"schema_version": 1, "different_vendors": true}', 0)])
def test_the_installed_conductors_vendor_rule_is_held_to_the_hqs(ready, box, override, want):  # row 3
    """conductor merges its --config over its own config.json, so only a key in the first replaces one in the second. The
    jflow settings, which are in order, say nothing about it."""
    a, conduct, written = ready
    edit(a / "org.yml", different_vendors=True)
    before = written()
    r = conduct({"conductor": '{"schema_version": 1, "different_vendors": false}', "jflow": '{"different_vendors": true}',
                 "worktree": '{"different_vendors": true}', **({"--config": override} if override else {})})
    if want:
        stops(r, "installed conductor config.json", "different_vendors: false, but HQ")
        assert written() == before
    else:
        assert r.returncode == 0 and len(stub_calls(box)) == 1, r.stderr


@contextlib.contextmanager
def no_way_in(folder, how):
    """A config path that is a loop, or lies in a locked folder."""
    folder.mkdir()
    file = folder / "set.json"
    if how == "a loop":
        file.symlink_to(file)
        yield file
    else:
        file.write_text(GOOD)
        with locked(folder):
            yield file


@pytest.mark.parametrize("how", ["a loop", "a locked folder"])
@pytest.mark.parametrize("place", ["--config", "CONDUCTOR_CONFIG"])
def test_a_config_path_with_no_way_in_denies_the_launch(ready, box, monkeypatch, place, how):  # row 3
    _a, _conduct, written = ready
    script = ["--conductor", str(box / "conductor" / "scripts" / "conductor.py")]
    before = written()
    with no_way_in(box / "deep", how) as file:
        flags = ["--config", str(file)] if place == "--config" else []
        env = {} if flags else {place: str(file)}
        run = lambda *args: hq_cmd("conduct", "org/demo#1", *script, *flags, *args, cwd=box / "work" / "inst", env=env)  # noqa: E731 - one call, many flags
        stops(run(), "conductor config")
        r = run("--dry-run", "--json")
        assert r.returncode and json.loads(r.stdout)["allowed"] is False and "Traceback" not in r.stderr, r.stdout + r.stderr
    assert written() == before


def test_what_looks_at_a_run_first_ignores_the_shells_jflow_config_too(ready, box, monkeypatch):  # row 3
    """A run that was started without one: `hq conduct --dry-run`, `hq policy` and hq wake's look before its lease."""
    _a, conduct, written = ready
    monkeypatch.setenv("STUB_EXIT", "2")
    assert conduct({}).returncode == 2
    before = written()
    script = box / "conductor" / "scripts" / "conductor.py"
    inst, demo = box / "work" / "inst", box / "work" / "demo"
    (box / "shell.json").write_text("{broken")
    monkeypatch.setenv("JFLOW_CONFIG", str(box / "shell.json"))
    for args in (("conduct", "org/demo#1", "--dry-run", "--json"), ("policy", "org/demo#1", "--json")):
        r = hq_cmd(*args, "--conductor", str(script), cwd=inst)
        assert r.returncode == 0 and json.loads(r.stdout)["allowed"] is True, (args, r.stdout + r.stderr)
    look = {"root": inst, "explicit_conductor": str(script)}
    assert hq.compat.preflight_wake(hq, demo, "org/demo", 1, **look)["allowed"] is True
    with pytest.raises(hq.policy.PolicyDenied, match="JFLOW_CONFIG"):  # which a new run would use
        hq.compat.preflight_wake(hq, demo, "org/demo", 2, **look)
    assert written() == before


@pytest.mark.parametrize("how", ["a loop", "a locked folder"])
def test_wake_refuses_such_a_path_before_it_takes_its_lease(tmp_path, how):  # row 3
    w = test_wake.WakeEnv(tmp_path, ["org/demo"])
    st = w.read_gh_state()
    st["repos"]["org/demo"].update(issues=[test_wake.make_issue(10, "Ready", ["ready-for-agent"])],
                                   comments=test_wake.make_spec_comments(100, "org/demo", 10))
    w.write_gh_state(st)
    with no_way_in(tmp_path / "deep", how) as file:
        for args, env in ((("--config", str(file)), {}), ((), {"CONDUCTOR_CONFIG": str(file)})):
            r = w.run("wake", "--force", "--json", *args, extra_env=env)
            assert r.returncode and "conductor config" in r.stderr and "Traceback" not in r.stderr, r.stderr
    assert [x for x in w.read_gh_state().get("writes", []) if "/issues/10/" in x["path"]] == [] == w.conductor_calls()


# ---------------------------------------------------------------- the review policy on the trusted default branch

OWNER = '{"schema_version": 1, "done_policy": {"exact_head": true}}'
BAD_REVIEW = {"a repeated key": '{"done_policy": {"exact_head": true, "exact_head": false}}', "a comment": f"# {OWNER}",
              "a list as policy": '{"done_policy": []}', "text as exact_head": '{"done_policy": {"exact_head": "true"}}',
              "a suite without its command": '{"done_policy": {"required_suites": [{"name": "unit"}]}}',
              "text as protected_paths": '{"done_policy": {"protected_paths": "docs/"}}', "null as policy": '{"done_policy": null}',
              "a list": "[]", "not JSON": "{", "NaN": '{"done_policy": {"exact_head": NaN}}'}


@pytest.mark.parametrize("source", ["git", "GitHub"])
def test_an_unusable_review_policy_never_becomes_a_looser_one(tmp_path, source):  # row 3
    """Nor does the pull request's own base branch, whose copy is in order, stand in for the trusted one."""
    root, repo, _base, run_cli = test_review_state._setup_env(tmp_path, done_policy={"exact_head": False})
    commit = test_review_state._git
    file = repo / ".jflow" / "config.json"
    commit(repo, "checkout", "-qb", "staging")
    commit(repo, "commit", "-q", "--allow-empty", "-m", "work")
    head = commit(repo, "rev-parse", "HEAD").strip()
    pr = test_review_state._pr("org/demo", 92, head)
    pr["base"] = {"ref": "staging", "repo": {"default_branch": "main"}}
    commit(repo, "checkout", "-q", "main")
    if source == "GitHub":  # no checkout here, so hq reads the file through gh
        gh = tmp_path / "bin" / "gh"
        gh.write_text(gh.read_text().replace('tail[0] == "contents":\n', 'tail[0] == "contents":\n    emit(state["file"])\n'))
        (root / ".hq" / "repos.yml").unlink()
        repo.rename(tmp_path / "bin" / "demo")  # out of the reach of a search beside the factory

    def assess(words):
        if source == "git":
            file.write_text(words)
            commit(repo, "commit", "-qam", "policy")
        state = {"pulls": {"org/demo": [pr]}, "check_runs": {"org/demo": {head: [test_review_state._check_run("ci")]}},
                 "comments": {"org/demo": []}, "statuses": {"org/demo": {head: []}},
                 "file": {"type": "file", "encoding": "base64", "content": base64.encodebytes(words.encode()).decode()}}
        r, _calls = run_cli("org/demo#92", "--json", state=state)
        assert "Traceback" not in r.stderr, r.stderr
        return json.loads(r.stdout)

    for name, words in BAD_REVIEW.items():
        got = assess(words)
        assert got["state"] == "unknown" and got["policy"]["sources"]["done_policy"] == "invalid", (name, got)
        [why] = got["unverified"]
        assert ".jflow/config.json" in why["message"] and "main" in why["message"] and why["code"] == "policy_invalid", (name, why)
        assert got["releases_dependents"] is False
    for want in (True, False):
        got = assess(json.dumps({"schema_version": 1, "done_policy": {"exact_head": want}}))
        assert got["policy"]["exact_head"] is want and got["policy"]["sources"]["done_policy"].startswith(source.casefold())


# ---------------------------------------------------------------- hq brain dream --all-factories

DREAM_FAULTS = {**{f"hq.yml, {name}": ("hq.yml", words, "hq.yml: ") for name, words in BLANK.items()},
                "a bad key": (".hq/repos.yml", "demo: /x\n", "repos.yml: "),
                **{f"repos.yml, {name}": (".hq/repos.yml", yaml.safe_dump({"org/demo": raw}), "repos.yml: ")
                   for name, raw in NO_PATHS.items()}}


@pytest.mark.parametrize("mode", test_strict_launch.MODES)
def test_a_factory_that_only_looks_empty_fails_and_the_next_one_dreams(nightly, mode):  # row 5
    _a, (bad, inst), dream = nightly
    moved = "seeded\n" + ("dreamt\n" if mode == "writing" else "")
    for name, (file, words, word) in DREAM_FAULTS.items():
        with text(bad / file, words):
            r, dreamt, calls, marks = dream(*test_strict_launch.MODES[mode])
        stops(r, "org/bad", str(bad), word)
        assert "no brain configured" not in r.stdout + r.stderr, name
        assert [c["root"] for c in dreamt] == [str(inst / "brain")] and marks == ["seeded\n", moved], name
        assert not [c for c in calls if str(bad) in c["root"]], name
    assert dream(*test_strict_launch.MODES[mode])[0].returncode == 0


OPENED = []  # every path this process opens or lists while a test asks for it
WATCH = [False]
ON_OPEN = []  # called with each path it opens


def _audit(event, args):
    if WATCH[0] and event in ("open", "os.listdir", "os.scandir"):
        OPENED.append(str(args[0]))
    if event == "open":
        for told in ON_OPEN:
            told(args[0])


sys.addaudithook(_audit)


@contextlib.contextmanager
def watched():
    OPENED.clear()
    WATCH[0] = True
    try:
        yield
    finally:
        WATCH[0] = False


HOW = {"a path": lambda own, theirs: edit(own / "hq.yml", brain="../bad/brain"),
       "a symlink": lambda own, theirs: (own / "brain").symlink_to(theirs / "brain"),
       "a link in it": lambda own, theirs: ((own / "brain" / "raw").mkdir(parents=True),
                                            (own / "brain" / ".hq").symlink_to(theirs / "brain" / ".hq"))}


@pytest.mark.parametrize("mode", test_strict_launch.MODES)
def test_a_factory_that_fails_late_in_the_list_keeps_its_brain_to_itself(nightly, box, mode):  # row 5
    """Its hq.yml is in order, and what its maps say comes up only when it is looked at before the first dream."""
    a, (bad, inst), dream = nightly
    via = studio(box, "via", "org/via", "via", repos=["org/demo"], brain="../bad/brain", hosted_agents=True)
    edit(a / "org.yml", factories=["org/via", "org/inst", "org/bad"])
    with text(bad / ".hq" / "repos.yml", "demo: /x\n"):
        r, dreamt, calls, _marks = dream(*test_strict_launch.MODES[mode])
    stops(r, "org/bad", "org/via", "repos.yml", "leads into the checkout of org/bad")
    assert [c["root"] for c in dreamt] == [str(inst / "brain")] and not [c for c in calls if str(via) in c["root"]]


@pytest.mark.parametrize("mode", test_strict_launch.MODES)
@pytest.mark.parametrize("order", ["the failed one first", "the failed one last"])
@pytest.mark.parametrize("how", HOW)
def test_no_brain_of_a_failed_factory_is_opened_through_another(nightly, box, how, order, mode):  # row 5
    """The third factory still dreams. That a factory may name another's brain at all is #359."""
    a, (bad, inst), dream = nightly
    via = studio(box, "via", "org/via", "via", repos=["org/demo"], brain="brain", hosted_agents=True)
    (bad / "brain" / ".hq").mkdir()
    (bad / "brain" / ".hq" / "projects.yml").write_text("projects: {}\n")
    HOW[how](via, bad)
    names = ["org/bad", "org/via", "org/inst"]
    edit(a / "org.yml", factories=names if order.endswith("first") else names[::-1])
    mark = hq.dream_state_path(via)
    mark.write_text("seeded\n")
    flags, moved = test_strict_launch.MODES[mode], "seeded\n" + ("dreamt\n" if mode == "writing" else "")
    with locked(bad / "hq.yml"), watched():
        r, dreamt, calls, marks = dream(*flags)
    stops(r, "org/bad", "org/via", "Permission denied", "leads into the checkout of org/bad")
    assert [c["root"] for c in dreamt] == [str(inst / "brain")] and marks == ["seeded\n", moved]
    assert mark.read_text() == "seeded\n"
    exports = [c["root"] for c in calls if c["cmd"] == "export"]
    assert not [p for p in exports if "/inst/" not in p], exports
    real = [os.path.realpath(p) for p in OPENED if not p.isdigit()]
    assert real and not [p for p in real if p == str(bad / "brain") or p.startswith(f"{bad / 'brain'}/")]
    r, dreamt, _calls, _marks = dream(*flags)
    assert len(dreamt) == 3, r.stderr


# ---------------------------------------------------------------- hq web

HOSTED = "Factory inst: its {} cannot be read or is not valid."
SEAT_FILES = HOSTED.format("roster.yml or .jflow/config.json")
LIVE = {**{f"a registry path, {name}": ("factories.yml", {"paths": {"org/other": raw}}, REGISTRY) for name, raw in NO_PATHS.items()},
        "a chat permission": ("factories.yml", {"chat_permissions": "invalid"}, REGISTRY),
        "a list as t3": ("factories.yml", {"t3": []}, REGISTRY),
        "a list as roster seats": ("roster.yml", {"seats": []}, SEAT_FILES),
        "false as jflow seats": (".jflow/config.json", {"seats": False}, SEAT_FILES),
        "text as lanes": ("hq.yml", {"lanes": "nope"}, CONFIG.format(name="inst")),
        "a list as default lane": ("hq.yml", {"default_lane": []}, CONFIG.format(name="inst")),
        "a blank hq.yml": ("hq.yml", None, CONFIG.format(name="inst")),
        "a bad key in repos.yml": (".hq/repos.yml", {"demo": "/x"}, HOSTED.format(".hq/repos.yml"))}


def test_hq_web_stops_on_a_value_it_used_to_pass_over(web, tmp_path, monkeypatch):  # row 6
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (web.root / ".jflow").mkdir()
    (web.root / ".hq").mkdir(exist_ok=True)
    host(tmp_path, chat_permissions="ask")
    web.start()
    good = web.call("GET", "/api/state")[1]["factories"]

    def fault(file, keys):
        path = hq.factories_file() if file == "factories.yml" else web.root / file
        if keys is None:
            return text(path, "# nothing\n")
        return changed(path, **keys) if path.exists() else text(path, json.dumps(keys))  # which is YAML too

    for name, (file, keys, reason) in LIVE.items():
        etag = ask(web, "/api/state")[1]["ETag"]
        with fault(file, keys):
            code, _, body = ask(web, "/api/state", **{"If-None-Match": etag})
            assert (code, json.loads(body)) == (503, {"error": reason, "code": "hq_web_stopped"}), (name, code, body)
            assert web.call("POST", "/api/threads", {"target": "org/demo#8"})[0] == 503, name
        assert web.call("GET", "/api/state")[1]["factories"] == good, name
    web.stop()
    for name, (file, keys, _reason) in LIVE.items():
        with fault(file, keys):
            r = start_web(web.root, "--conductor", str(tmp_path / "stub.py"))
            assert r, name
            stops(r, file)
            assert not r.stdout, name
    assert not list((tmp_path / "state" / "hq").glob("worktrees/org/demo/*"))


def children(pid):
    """The commands of a process's living children."""
    out = subprocess.run(["ps", "-o", "ppid=,stat=,args=", "-A"], capture_output=True, text=True, check=True).stdout
    rows = [line.split(None, 2) for line in out.splitlines()]
    return [args for ppid, stat, args in rows if int(ppid) == pid and not stat.startswith("Z")]


def test_a_pipe_as_git_config_stops_hq_web_at_once(web, tmp_path, monkeypatch):  # row 6
    """git would open it and wait for a writer that never comes, with hq web's refresh waiting for git."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    root = web.root
    git(root, "init", "-q", "-b", "main")
    git(root, "remote", "add", "origin", "https://github.com/org/inst.git")
    git(root, "add", ".")
    git(root, "commit", "-qm", "inst")
    web.start()
    assert web.call("GET", "/api/state")[0] == 200
    file, away = root / ".git" / "config", tmp_path / "config-away"
    why = {"error": "Factory inst: hq cannot tell which repo its checkout is.", "code": "hq_web_stopped"}
    for _ in range(2):
        with gone(file, away):
            os.mkfifo(file)
            for ask_it in (("GET", "/api/state"), ("GET", "/api/factories/inst/overview"), ("GET", "/api/state"),
                           ("POST", "/api/threads", {"target": "org/demo#8"})):
                began = time.monotonic()
                assert web.call(*ask_it) == (503, why) and time.monotonic() - began < 3, ask_it
            assert not [c for c in children(web.proc.pid) if c.startswith("git")]
            file.unlink()
        wait_until(lambda: web.call("GET", "/api/state")[0] == 200)
    commit = loose(root, git(root, "rev-parse", "HEAD").strip())
    for path in (ref(root), commit):  # a write looks at git itself, however fresh the last look was
        assert web.call("GET", "/api/state")[0] == 200
        with locked(path):
            assert web.call("POST", "/api/threads", {"target": "org/demo#8"})[0] == 503
        wait_until(lambda: web.call("GET", "/api/state")[0] == 200)
    assert not list((tmp_path / "state" / "hq").glob("worktrees/org/demo/*"))


@pytest.mark.parametrize("how", ["a loop", "a locked folder"])
@pytest.mark.parametrize("place", ["--config", "CONDUCTOR_CONFIG"])
def test_hq_web_denies_only_the_launch_when_its_config_has_no_way_in(chats, tmp_path, monkeypatch, place, how):  # row 6
    folder, file = tmp_path / "deep", tmp_path / "deep" / "set.json"
    folder.mkdir()
    file.write_text(GOOD)
    monkeypatch.setenv("STUB_ACP_REPLY", "Next is org/demo#12.")
    if place == "CONDUCTOR_CONFIG":
        monkeypatch.setenv(place, str(file))
    chats.start(*(["--config", str(file)] if place == "--config" else []))
    assert chats.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202
    chats.events("org/demo#7", finished(1))
    cid = chats.call("POST", "/api/chats", {"text": "next?"})[1]["id"]
    [card] = test_web_chat.snapshots(chats.chat_events(cid, finished(1)))
    trees = tmp_path / "state" / "hq" / "worktrees" / "org" / "demo"
    left = lambda: ([p.read_bytes() for p in sorted((chats.checkout / ".git").glob("worktrees/*/jflow/*/*.jsonl"))],  # noqa: E731 - read before and after
                    sorted(p.name for p in trees.iterdir()))
    before, asks = left(), (("/api/threads", {"target": "org/demo#8"}), ("/api/threads/org/demo/7/answer", {"answer": "yes"}),
                            (f"/api/chats/{cid}/start", {"card": card}))
    file.unlink()
    folder.rmdir()
    with no_way_in(folder, how):
        for path, body in asks:
            code, got = chats.call("POST", path, body)
            assert code == 403 and "conductor config" in got["error"], (path, code, got)
            assert chats.call("GET", "/api/state")[0] == 200
        with text(chats.root / "hq.yml", "repos: ["):  # what hq web serves comes first
            assert {chats.call("POST", path, body)[0] for path, body in asks} == {503}
    assert left() == before
    file.unlink()
    file.write_text(GOOD)
    assert chats.call("POST", "/api/threads/org/demo/7/answer", {"answer": "yes"})[0] == 202


def test_a_stopped_pull_request_pushes_nothing_and_a_repaired_one_does(fac, tmp_path, monkeypatch):  # row 6
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    call, bare, log = test_web_config.serve(fac), tmp_path / "origin.git", tmp_path / "gh.jsonl"
    body = {"edits": {"hq.yml": {"gate_label": "other"}}, "mode": "pr"}
    refs = lambda repo: git(repo, "for-each-ref")  # noqa: E731 - read before and after
    before = refs(fac), refs(bare)
    with text(fac / ".hq" / "repos.yml", "demo: /x\n"):
        code, got = call("inst", body)
        assert (code, got["code"]) == (503, "hq_web_stopped")
    assert (refs(fac), refs(bare)) == before and not log.exists()
    code, got = call("inst", body)
    assert code == 200, got
    [name] = git(bare, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()
    assert name == got["branch"] and git(bare, "rev-parse", name).strip() == got["commit"]
    assert "gate_label: other" in git(bare, "show", f"{name}:hq.yml")
    [argv] = [json.loads(line) for line in log.read_text().splitlines()]
    assert argv[:4] == ["pr", "create", "--head", name]


def test_an_unmapped_factory_never_stands_in_for_a_mapped_one_that_is_gone(two_hqs):  # row 6
    """HQ A's inst is found beside its HQ, HQ B's Studio is mapped to a folder that is not there, and a folder that sorts
    before both is locked: Studio may be in there, so nobody can tell which repos are its own."""
    w = two_hqs
    w.start()
    with changed(hq.factories_file(), paths={"org-b/studio": str(w.studio), "org/empty": str(w.ws / "empty")}):
        assert [f["id"] for f in w.call("GET", "/api/state")[1]["factories"]] == ["inst", "inst2"]
        with both(gone(w.studio, w.ws / "away"), locked(w.sibling)):
            code, got = w.call("GET", "/api/state")
            assert code == 503 and w.entry["id"] in got["error"]
            r = start_web(w.root, "--conductor", str(w.ws / "stub.py"))
            assert r
            stops(r, "org-b/studio")
        assert w.call("GET", "/api/state")[0] == 200


def test_another_hqs_runs_in_a_shared_repo_stay_untouched_through_a_stop(two_hqs):  # row 6
    """acme/shared is connected by inst, first in every list, and by Studio, which owns the waiting #12 and the live #13."""
    w = two_hqs
    w.start()
    foreign = [("POST", f"/api/threads/acme/shared/{n}/{do}?factory=inst", {"answer": "yes"})
               for n in (12, 13) for do in ("answer", "cancel")]
    foreign += [("POST", "/api/threads", {"target": f"acme/shared#{n}", "factory": "inst"}) for n in (12, 13)]

    def kept():
        """The bytes of both runs, of their records and of every ledger."""
        runs = [p for n in (12, 13) for p in w.ws.glob(f"work/shared/.git/worktrees/*/jflow/{n}/**/*")]
        ledgers = [p for root in (w.root, w.two, w.studio) for p in (root / "scores").glob("*")]
        records = [p for p in (w.ws / "state" / "hq").rglob("*") if "worktrees" not in p.parts]
        assert len(runs) > 2 and records
        return {str(p): p.read_bytes() for p in (*runs, *ledgers, *records) if p.is_file()}

    def isolated(number):
        for n in (12, 13):
            code, got = w.call("GET", f"/api/threads/acme/shared/{n}?factory=inst")
            assert code == 200 and got["status"] == "new" and OTHERS not in json.dumps(got), got
            assert not [k for k, v in got.items() if v and (k in ("question", "wait_point") or k.endswith("_at"))], got
        for method, path, body in foreign:
            before = kept()
            assert w.call(method, path, body)[0] == 409, path
            assert kept() == before, path
        assert w.call("POST", "/api/threads", {"target": f"org/demo#{number}"})[0] == 202
        wait_until(lambda: w.state(f"org/demo#{number}")["status"] == "waiting")

    isolated(31)
    for file, number in ((w.root / "hq.yml", 32), (w.studio / "hq.yml", 33)):
        before = kept()
        with text(file, "repos: ["):
            for method, path, body in (("GET", "/api/state", None), *foreign, ("POST", "/api/threads", {"target": "org/demo#40"})):
                assert w.call(method, path, body)[0] == 503, (file, path)
        assert kept() == before
        isolated(number)
    w.stop()
    w.start()
    isolated(34)


# ---------------------------------------------------------------- the closing round, F-963fb9f6a77d

ON = GOOD_JFLOW = '{"schema_version": 1, "different_vendors": true}'


@pytest.mark.parametrize("name", ["override", "override.cfg", "override.JSON"])
def test_the_file_jflow_config_names_is_json_whatever_it_is_called(ready, box, name):  # fault 1
    """Nor does a roster.yml beside it, which is no factory's, say anything."""
    a, _conduct, written = ready
    edit(a / "org.yml", different_vendors=True)
    demo, inst, file = box / "work" / "demo", box / "work" / "inst", box / "own" / name
    (demo / ".jflow").mkdir()
    (demo / ".jflow" / "config.json").write_text('{"different_vendors": false}')
    git(demo, "add", ".")
    git(demo, "commit", "-qm", "off")
    file.parent.mkdir()
    run = lambda: hq_cmd("conduct", "org/demo#1", "--conductor", str(box / "conductor" / "scripts" / "conductor.py"),  # noqa: E731 - run again after each change
                         cwd=inst, env={"JFLOW_CONFIG": str(file)})
    before = written()
    for words, why in (('{"different_vendors": false}', "different_vendors: false, but HQ"), ("{broken", "cannot be used")):
        file.write_text(words)
        stops(run(), why)
    assert written() == before
    file.write_text(ON)
    for n, beside in enumerate((None, "different_vendors: [", "different_vendors: false\n"), 1):
        with text(file.parent / "roster.yml", beside):
            r = run()
        assert (r.returncode, len(stub_calls(box))) == (0, n) and stub_calls(box)[-1]["jflow_config"] == str(file), r.stderr
    with text(inst / "roster.yml", "different_vendors: false\n"):  # the factory's own is one
        stops(run(), "roster.yml: different_vendors: false, but HQ")


def by_settings(via, theirs, out):
    (via / "brain" / ".hq").symlink_to(out)
    (out / "projects.yml").symlink_to(theirs / "brain" / ".hq" / "projects.yml")


def by_child(via, theirs, out):
    (out / "deeper").mkdir()
    (via / "brain" / "notes").symlink_to(out)
    (out / "deeper" / "more").symlink_to(theirs / "brain")


def by_unlisted(via, theirs, out):
    by_settings(via, theirs, out)
    out.chmod(0o311)  # opens what it is asked for by name, and lists nothing


LINKED = {"its settings folder": by_settings, "a child folder": by_child, "a folder nobody may list": by_unlisted}


@pytest.mark.parametrize("order", ["the failed one first", "the failed one last"])
@pytest.mark.parametrize("how", LINKED)
def test_no_linked_folder_leads_into_the_brain_of_a_failed_factory(nightly, box, how, order):  # fault 2
    """A brain outside its factory, which links back into itself, is fine as long as nothing in it leads there."""
    a, (bad, inst), dream = nightly
    via = studio(box, "via", "org/via", "via", repos=["org/demo"], brain="brain", hosted_agents=True)
    (bad / "brain" / ".hq").mkdir()
    (bad / "brain" / ".hq" / "projects.yml").write_text("projects: {}\n")
    own, out = box / "own-brain", box / "outside"
    (own / "raw").mkdir(parents=True)
    out.mkdir()
    (via / "brain").symlink_to(own)
    (own / "raw" / "round").symlink_to(own)
    (own / "loop").symlink_to(own / "loop")
    names = ["org/bad", "org/via", "org/inst"]
    edit(a / "org.yml", factories=names if order.endswith("first") else names[::-1])
    with locked(bad / "hq.yml"):
        for mode in test_strict_launch.MODES.values():
            r, dreamt, _calls, _marks = dream(*mode)
            stops(r, "org/bad")
            assert sorted(c["root"] for c in dreamt) == [str(own), str(inst / "brain")], r.stderr
        LINKED[how](via, bad, out)
        try:
            for mode in test_strict_launch.MODES.values():
                with watched():
                    r, dreamt, calls, _marks = dream(*mode)
                stops(r, "org/bad", "org/via", "leads into the checkout of org/bad")
                assert [c["root"] for c in dreamt] == [str(inst / "brain")] and not [c for c in calls if c["root"] == str(own)]
                real = [os.path.realpath(p) for p in OPENED if not p.isdigit()]
                assert real and not [p for p in real if p.startswith(str(bad / "brain"))]
        finally:
            out.chmod(0o755)


def test_t3_code_may_number_its_environment(org_a, cli):  # fault 3
    _ws, a, inst = org_a
    from hq_web import t3
    for given, want in ((7, "7"), (0, "0"), ("E", "E"), ("", None), (None, None)):
        host(None, hq=str(a), t3={"url": "http://127.0.0.1:9/mcp", "environment_id": given})
        assert t3.settings(hq, None, hq.org.read_host(hq))["environment_id"] == want
        assert f"hq: {a}\n" in cli(inst, "context", "org/demo#1").stdout
    for given in (True, False, 1.5, [7]):
        host(None, hq=str(a), t3={"environment_id": given})
        stops(cli(inst, "context", "org/demo#1"), "t3.environment_id must be text or a whole number")


def test_a_null_rule_for_each_repo_is_still_none(org_a, cli):  # fault 4
    """Unlike a null done_policy, which the tables above refuse."""
    _ws, _a, inst = org_a
    file = inst / "hq.yml"
    file.write_text(file.read_text() + "repo_rules: null\nrepo_review: null\n")
    assert cli(inst, "context", "org/demo#1").returncode == 0 and cli(inst, "check", "all").returncode in (0, 1)
    assert "repo_r" not in cli(inst, "check", "all").stdout


# The target's .jflow/config.json as it is committed and as it lies in the checkout, and whether a run may start.
TARGETS = {"off": ("false", "false", False), "on": ("true", "true", True), "off, an edit says on": ("false", "true", False),
           "on, an edit says off": ("true", "false", True)}
OPEN = {"not_checked": "target worktree not checked", "deferred": hq.policy.DEFERRED}  # what a preview says it left open


def waking(tmp_path, monkeypatch, make):
    """hq for org/demo#10, which is ready, under an HQ that requires different vendors, and all a launch of it leaves: what
    it wrote on GitHub, the conductor's calls, grants, and the files of the run. The factory's own file says on throughout:
    jflow never reads it in the target, so it overrides nothing there. `make` prepares the target's checkout."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for key in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(key, "t")
    w = test_wake.WakeEnv(tmp_path, ["org/demo"])
    a = org_at(tmp_path, "hq-a", ["org/inst"], "org/hq", jev=True, hosted_agents=True, different_vendors=True, zero_human_merge=True)
    host(None, hq=str(a))
    git(w.inst, "init", "-q", "-b", "main")
    git(w.inst, "remote", "add", "origin", "https://github.com/org/inst.git")
    (w.inst / ".jflow").mkdir()
    (w.inst / FILE).write_text(ON)
    demo = w.checkouts["org/demo"]
    make(demo)
    st = w.read_gh_state()
    st["repos"]["org/demo"].update(issues=[test_wake.make_issue(10, "Ready", ["ready-for-agent"])],
                                   comments=test_wake.make_spec_comments(100, "org/demo", 10))
    w.write_gh_state(st)

    def left():
        return {"claims": [x for x in w.read_gh_state().get("writes", []) if "/issues/10/" in x["path"]],
                "calls": w.conductor_calls(), "trees": git(demo, "worktree", "list"),
                "files": sorted(p.name for p in (demo / ".git").glob("worktrees/*/jflow/10/*")),
                "grants": sorted(str(p) for p in (tmp_path / "state/hq").rglob("*")
                                 if p.is_file() and not {"worktrees", "jflow-locks"} & {*p.parts})}  # a lock file is empty
    return w, demo, left


@pytest.mark.parametrize("name", TARGETS)
def test_the_dry_run_wake_and_the_launch_agree_on_the_vendor_rule(tmp_path, monkeypatch, name):  # fault 5
    """Without a worktree each preview says what it left open, and changes nothing. The launch makes the worktree and judges
    that. One it refuses stays there, is refused again before anything is claimed, and starts once it is repaired."""
    committed, edited, starts = TARGETS[name]

    def make(demo):
        commit_on(demo, "main", {FILE: f'{{"different_vendors": {committed}}}'})
        (demo / FILE).write_text(f'{{"different_vendors": {edited}}}')
    w, demo, left = waking(tmp_path, monkeypatch, make)
    before = left()

    got = json.loads(w.run("conduct", "org/demo#10", "--dry-run", "--json").stdout)
    woken = json.loads(w.run("wake", "--force", "--dry-run", "--json").stdout)
    assert got["allowed"] and woken["claimed"], (got, woken)
    for ev in (got, woken["policy"], json.loads(w.run("policy", "org/demo#10", "--json").stdout)):
        assert {k: ev[k] for k in OPEN} == OPEN
    for args in (("conduct", "org/demo#10", "--dry-run"), ("policy", "org/demo#10"), ("wake", "--force", "--dry-run")):
        said = w.run(*args).stdout
        assert all(f"not decided: {words}\n" in said for words in OPEN.values()), said
    assert left() == before
    if not starts:
        first = w.run("conduct", "org/demo#10")
        stops(first, RULE_OFF)
        after = left()
        tree = tmp_path / "state/hq/worktrees/org/demo/10"
        assert str(tree) in after["trees"] and git(tree, "branch", "--show-current") == "jflow/10\n"
        assert {**after, "trees": before["trees"]} == before  # no claim, record, ceiling, grant or conductor
        got = json.loads(w.run("conduct", "org/demo#10", "--dry-run", "--json").stdout)
        assert (got["allowed"], got["not_checked"], got["deferred"]) == (False, None, None)
        for args in (("conduct", "org/demo#10"), ("wake", "--force", "--json")):
            stops(w.run(*args), RULE_OFF)
        assert left() == after
        (demo / FILE).write_text(ON)  # the checkout is not what counts
        stops(w.run("conduct", "org/demo#10"), RULE_OFF)
        (tree / FILE).write_text(ON)
    r = w.run("wake", "--force", "--json")
    assert r.returncode == 0, r.stdout + r.stderr
    assert left()["claims"] and len(w.conductor_calls()) == 1


def test_the_override_of_a_finished_run_says_nothing_about_the_next(ready, box):  # fault 5
    """hq keeps the path in the run's record. A run still under way goes on with it, a new one does not."""
    a, _conduct, _written = ready
    edit(a / "org.yml", different_vendors=True)
    demo, inst, file = box / "work" / "demo", box / "work" / "inst", box / "on.json"
    (demo / ".jflow").mkdir()
    (demo / ".jflow" / "config.json").write_text('{"different_vendors": false}')
    git(demo, "add", ".")
    git(demo, "commit", "-qm", "off")
    file.write_text(ON)
    word = "different_vendors: false, but HQ"

    def run(*more, env):
        return hq_cmd("conduct", "org/demo#1", "--conductor", str(box / "conductor" / "scripts" / "conductor.py"), *more,
                      cwd=inst, env=env)

    agree = lambda env: (json.loads(run("--dry-run", "--json", env=env).stdout)["allowed"], run(env=env))  # noqa: E731 - asked for each state
    allowed, r = agree({"JFLOW_CONFIG": str(file), "STUB_EXIT": "2"})
    assert (allowed, r.returncode) == (True, 2), r.stderr
    allowed, r = agree({"STUB_EXIT": "0"})  # stopped, so it goes on
    assert (allowed, r.returncode) == (True, 0) and stub_calls(box)[-1]["jflow_config"] == str(file), r.stderr
    allowed, r = agree({})
    assert allowed is False
    stops(r, word)
    assert len(stub_calls(box)) == 2


@pytest.mark.parametrize("pinned", [False, True])
def test_a_roster_added_later_says_nothing_about_a_stopped_run(ready, box, pinned):  # check-7
    """The run goes on with the file its record names, or with none, so a new roster.yml cannot vouch for it."""
    a, _conduct, _written = ready
    edit(a / "org.yml", different_vendors=True)
    demo, inst, file = box / "work" / "demo", box / "work" / "inst", box / "on.json"
    if pinned:
        file.write_text(ON)

    def run(*more, env=None):
        return hq_cmd("conduct", "org/demo#1", "--conductor", str(box / "conductor" / "scripts" / "conductor.py"), *more,
                      cwd=inst, env=env)

    assert run(env={"STUB_EXIT": "2", **({"JFLOW_CONFIG": str(file)} if pinned else {})}).returncode == 2
    add_roster(inst)
    argv = stub_calls(box)[0]["argv"]
    tree = Path(argv[argv.index("--repo") + 1])
    (tree / ".jflow").mkdir()
    for rule, starts in (("false", pinned), ("true", True)):
        (tree / ".jflow" / "config.json").write_text(f'{{"different_vendors": {rule}}}')
        assert json.loads(run("--dry-run", "--json").stdout)["allowed"] is starts, rule
        before = len(stub_calls(box))
        try:
            hq.compat.preflight_wake(hq, demo, "org/demo", 1, root=inst, roster=hq.load_roster(inst),
                                     explicit_conductor=str(box / "conductor" / "scripts" / "conductor.py"))
            woken = True
        except hq.policy.PolicyDenied as e:
            woken = False
            assert "different_vendors: false, but HQ" in str(e)
        assert woken is starts
        r = run(env={"STUB_EXIT": "2"})
        if starts:
            got = stub_calls(box)[-1]
            assert r.returncode == 2 and (got["jflow_config"] == str(file)) is pinned, r.stderr
            assert got["config"] == {"schema_version": 1, "different_vendors": True}  # without a pin hq's own, not the roster's
        else:
            stops(r, "different_vendors: false, but HQ")
        assert len(stub_calls(box)) == before + starts


# ---------------------------------------------------------------- a new run is judged by its real worktree (F-29780de3526f)

OFF, MARK = '{"different_vendors": false}', "elsewhere-marker"  # MARK stands in files and links that no message may show
FILE, RULE_OFF = ".jflow/config.json", "different_vendors: false, but HQ"
UNUSABLE, OUTSIDE = f"{FILE} cannot be used", f"{FILE} is a link that leads out of its own checkout"


def commit_on(repo, branch, files):
    """`files` committed on `branch`, made from here when it is new, with the checkout back on main and clean. A value is
    the file's text, or `-> target` for a link."""
    git(repo, "checkout", "-q", *([] if git(repo, "branch", "--list", branch) else ["-b"]), branch)
    for name, words in files.items():
        file = repo / name
        file.parent.mkdir(parents=True, exist_ok=True)
        if words.startswith("-> "):
            file.symlink_to(words[3:])
        else:
            file.write_text(words)
        git(repo, "add", "--", name)
    git(repo, "commit", "-qm", "files")
    git(repo, "checkout", "-q", "main")
    return git(repo, "rev-parse", branch).strip()


def on_origin(demo):
    commit = commit_on(demo, "jflow/10", {FILE: OFF})
    git(demo, "update-ref", "refs/remotes/origin/jflow/10", commit)
    git(demo, "branch", "-qD", "jflow/10")
    commit_on(demo, "main", {FILE: ON})


def linked(on_branch, on_main, link="-> ../settings.json", to="settings.json"):
    def make(demo):
        commit_on(demo, "jflow/10", {FILE: link, to: on_branch})
        commit_on(demo, "main", {FILE: link, to: on_main})
    return make


def with_worktree(demo):
    commit_on(demo, "jflow/10", {FILE: OFF})
    git(demo, "worktree", "add", "-q", str(demo.parent / "tree"), "jflow/10")
    (demo.parent / "tree" / FILE).write_text(ON)


# What is committed and what lies in the checkout, when hq refuses, and why. None when the run starts.
STARTS = {
    "an older branch without the file": (lambda demo: (git(demo, "branch", "jflow/10"), commit_on(demo, "main", {FILE: OFF})), None, None),
    "a file no commit has": (lambda demo: ((demo / ".jflow").mkdir(), (demo / FILE).write_text(OFF)), None, None),
    "a link to a file with the rule off": (linked(OFF, ON), "late", RULE_OFF),
    "a link to a file with the rule on": (linked(ON, OFF), None, None),
    "a link that starts with ./": (linked(ON, OFF, "-> ./real.json", ".jflow/real.json"), None, None),
    "a dangling link": (lambda demo: (commit_on(demo, "jflow/10", {FILE: f"-> {MARK}"}), commit_on(demo, "main", {FILE: ON})), "late", UNUSABLE),
    "a branch that only origin has": (on_origin, "late", RULE_OFF),
    "a broken copy in the checkout": (lambda demo: (commit_on(demo, "main", {FILE: ON}), (demo / FILE).write_text("{broken")), "early", UNUSABLE),
    "a run with a worktree": (with_worktree, None, None),
}


@pytest.mark.parametrize("name", STARTS)
def test_a_new_run_is_judged_by_the_commit_it_starts_at(tmp_path, monkeypatch, name):
    """That is, by the worktree git makes from it. What is broken for certain refuses before that, and before a claim. wake
    has made its claim when its launch refuses late, but there is no record, ceiling or grant, and conductor never ran."""
    make, when, word = STARTS[name]
    w, _demo, left = waking(tmp_path, monkeypatch, make)
    before = left()

    r = w.run("conduct", "org/demo#10", "--dry-run", "--json")
    got = json.loads(r.stdout)
    assert (got["allowed"], r.returncode) == ((False, 1) if when == "early" else (True, 0)), r.stdout + r.stderr
    assert got["not_checked"] == (None if name == "a run with a worktree" else OPEN["not_checked"])
    planned = w.run("wake", "--force", "--dry-run", "--json")
    assert (json.loads(planned.stdout)["claimed"] is None) == (when == "early"), planned.stdout + planned.stderr
    assert left() == before
    r = w.run("wake", "--force", "--json")
    after = left()
    if when is None:
        assert r.returncode == 0 and after["claims"] and len(after["calls"]) == 1, r.stdout + r.stderr
        return
    stops(r, word)
    assert MARK not in r.stdout + r.stderr
    if when == "early":
        stops(w.run("conduct", "org/demo#10"), word)
        assert left() == before
    else:
        assert after["claims"] and "jflow/10" in after["trees"]
        assert {**after, "claims": [], "trees": before["trees"]} == before
        stops(w.run("conduct", "org/demo#10"), word)
        assert left() == after


SAYS = {"nothing": "{}", "true": ON, "false": OFF}
# The jflow layers of a new run, what the HQ asks, and the answer: whether it may start, and whether the rule was deferred.
LAYERS = {
    "no layer": ({}, True, (True, True)),
    "installed false": ({"jflow": "false"}, True, (True, True)),
    "installed and checkout false": ({"jflow": "false", "checkout": "false"}, True, (True, True)),
    "checkout false, $JFLOW_CONFIG says nothing": ({"checkout": "false", "env": "nothing"}, True, (True, True)),
    "checkout false, $JFLOW_CONFIG true": ({"checkout": "false", "env": "true"}, True, (True, False)),
    "checkout true, $JFLOW_CONFIG false": ({"checkout": "true", "env": "false"}, True, (False, False)),
    "checkout false, a roster": ({"checkout": "false", "roster": True}, True, (True, False)),
    "all false, an HQ without the rule": ({"jflow": "false", "checkout": "false", "env": "false"}, False, (True, False)),
    "all false, no HQ": ({"jflow": "false", "checkout": "false", "env": "false"}, None, (True, False)),
    "no checkout, the factory says true": ({"factory": "true", "jflow": "false", "checkout": None}, True, (True, True)),
    "no checkout, the factory's is broken": ({"factory": "{broken", "checkout": None}, False, (True, False)),
}


@pytest.mark.parametrize("name", LAYERS)
def test_only_the_layer_above_the_worktree_settles_the_vendor_rule_early(ready, box, monkeypatch, name):
    layers, rule, want = LAYERS[name]
    a, _conduct, _written = ready
    inst, demo = box / "work" / "inst", box / "work" / "demo"
    edit(a / "org.yml", different_vendors=bool(rule))
    if rule is None:
        hq.factories_file().unlink()
    files = {"jflow": box / "jflow" / "config.json", "checkout": demo / FILE, "env": box / "env.json", "factory": inst / FILE}
    for place, says in layers.items():
        if place in files and says:
            files[place].parent.mkdir(exist_ok=True)
            files[place].write_text(SAYS.get(says, says))
    if "env" in layers:
        monkeypatch.setenv("JFLOW_CONFIG", str(files["env"]))
    if "roster" in layers:
        add_roster(inst)
    look = {"repo": "org/demo", "explicit_conductor": str(box / "conductor" / "scripts" / "conductor.py"),
            "roster": hq.load_roster(inst) if "roster" in layers else None, "checkout": None if layers.get("checkout", 1) is None else demo}
    ev = hq.policy.evaluate_launch(hq, inst, number=1, **look)
    assert (ev["allowed"], ev["deferred"] is not None) == want and ev["not_checked"] == OPEN["not_checked"], ev["denials"]
    # A look at a repo or the factory, with no issue, is as before.
    ev = hq.policy.evaluate_launch(hq, inst, **look)
    assert ev["not_checked"] is None is ev["deferred"]
    off = rule and "true" not in (layers.get("env"), layers.get("factory")) and "roster" not in layers and "false" in layers.values()
    assert ev["allowed"] is not (off or name.endswith("is broken")), ev["denials"]


def test_an_installed_rule_yields_to_the_target_and_counts_without_it(ready, box):
    """Both starts look the same before there is a worktree."""
    a, conduct, written = ready
    edit(a / "org.yml", different_vendors=True)
    (box / "jflow" / "config.json").write_text(OFF)
    before = written()
    stops(conduct({}), "the installed jflow config.json: different_vendors: false, but HQ")
    assert written() == before
    demo = box / "work" / "demo"
    commit_on(demo, "main", {FILE: ON})
    git(demo, "worktree", "remove", "--force", str(box / "state/hq/worktrees/org/demo/1"))
    git(demo, "branch", "-qD", "jflow/1")
    r = conduct({})
    assert r.returncode == 0 and written()[1] == 1, r.stderr


LINKS = {"the file, an absolute link": lambda tree, theirs: (tree / FILE).symlink_to(theirs),
         "the file, a relative link": lambda tree, theirs: (tree / FILE).symlink_to(os.path.relpath(theirs, os.path.realpath(tree / ".jflow"))),
         "the folder": lambda tree, theirs: ((tree / ".jflow").rmdir(), (tree / ".jflow").symlink_to(theirs.parent)),
         "a chain": lambda tree, theirs: ((tree / "far").symlink_to(theirs), (tree / FILE).symlink_to("../far"))}


@pytest.mark.parametrize("name", LINKS)
@pytest.mark.parametrize("state", ["fresh", "fresh, not in the checkout", "a worktree", "resumed"])
def test_no_run_opens_a_config_that_leads_out_of_its_worktree(ready, box, cli, monkeypatch, name, state):
    """Another factory's file, which is in order and would let the run start. The checks before the launch do not open it
    either. A link that stays inside works, and so does the run once the link is gone."""
    _a, _conduct, written = ready
    inst, demo, theirs = box / "work" / "inst", box / "work" / "demo", box / "work" / "theirs" / FILE
    theirs.parent.mkdir(parents=True)
    theirs.write_text(ON)
    tool = ("--conductor", str(box / "conductor" / "scripts" / "conductor.py"))
    tree = box / "state/hq/worktrees/org/demo/1"
    if state.startswith("fresh"):
        git(demo, "checkout", "-q", "-b", "jflow/1")
        (demo / ".jflow").mkdir()
        LINKS["the file, an absolute link" if "relative" in name else name](demo, theirs)
        git(demo, "add", ".")
        git(demo, "commit", "-qm", "link")
        git(demo, "checkout", "-q", "main")
        if state == "fresh":
            git(demo, "merge", "-q", "jflow/1")
    else:
        monkeypatch.setenv("STUB_EXIT", "2" if state == "resumed" else "0")
        assert cli(inst, "conduct", "org/demo#1", *tool).returncode == (2 if state == "resumed" else 0)
        (tree / ".jflow").mkdir()
        LINKS[name](tree, theirs)
        monkeypatch.setenv("STUB_EXIT", "0")
    before = written()
    with watched():
        dry = cli(inst, "conduct", "org/demo#1", *tool, "--dry-run", "--json")
        late = state == "fresh, not in the checkout"
        assert json.loads(dry.stdout)["allowed"] is late and (OUTSIDE in dry.stdout) is not late, dry.stdout
        if not late:
            with pytest.raises(hq.policy.PolicyDenied, match="leads out"):
                hq.compat.preflight_wake(hq, demo, "org/demo", 1, root=inst, explicit_conductor=tool[1])
        stops(cli(inst, "conduct", "org/demo#1", *tool), OUTSIDE)
        stops(cli(inst, "conduct", "org/demo#1", *tool), OUTSIDE)  # and again, now that a worktree may be there
    opened = [os.path.realpath(p) for p in OPENED if not p.isdigit()]
    assert opened and str(theirs) not in opened
    assert written() == before and tree.exists() is (state != "fresh")
    for place in (demo, tree):
        if (place / ".jflow").is_symlink():
            (place / ".jflow").unlink()
            (place / ".jflow").mkdir()
        if (place / ".jflow").exists():
            (place / FILE).unlink(missing_ok=True)
            (place / ".jflow" / "real.json").write_text(ON)
            (place / FILE).symlink_to("./real.json")
    if state == "fresh":
        git(demo, "branch", "-qD", "jflow/1")
        git(demo, "add", ".jflow")
        git(demo, "commit", "-qm", "inside")
    r = cli(inst, "conduct", "org/demo#1", *tool)
    assert r.returncode == 0 and written()[1] == before[1] + 1, r.stderr


# A conductor that notes what it finds in its worktree, and what one `hq vault run` in there gives its tool.
PROBE = """import json, os, subprocess, sys
if "--help" in sys.argv:
    print("usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]")
    sys.exit(0)
repo = sys.argv[sys.argv.index("--repo") + 1]
def git(*args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True).stdout.strip()
found = {"marker": git("show", "HEAD:marker"), "file": open(os.path.join(repo, "marker")).read(),
         "common": git("rev-parse", "--path-format=absolute", "--git-common-dir"), "branch": git("branch", "--show-current"),
         "run": os.path.isfile(os.path.join(git("rev-parse", "--absolute-git-dir"), "jflow", "10", "release-compatibility.json")),
         "vars": sorted(k for k in os.environ if k in json.loads(os.environ["PROBE_VARS"])),
         "kept": [git("config", "--get", "probe.count"), git("config", "--get", "probe.parameters"), os.environ.get("GIT_NO_REPLACE_OBJECTS")],
         "vault": subprocess.run([sys.executable, os.environ["PROBE_HQ"], "vault", "run", "F_KEY", "--", sys.executable,
                                  os.environ["PROBE_TOOL"]], cwd=repo, capture_output=True, text=True).returncode}
with open(os.environ["STUB_CONDUCTOR_LOG"], "a") as f:
    f.write(json.dumps(found) + "\\n")
"""
DROPPED = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_INDEX_FILE",
           "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_IMPLICIT_WORK_TREE", "GIT_PREFIX", "GIT_REPLACE_REF_BASE", "GIT_CONFIG")
KEPT = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "probe.count", "GIT_CONFIG_VALUE_0": "kept",
        "GIT_CONFIG_PARAMETERS": "'probe.parameters'='kept'", "GIT_NO_REPLACE_OBJECTS": "1"}
AIMS = {"nothing": lambda git_dir: {}, "GIT_DIR": lambda git_dir: {"GIT_DIR": str(git_dir)},
        "index and objects": lambda git_dir: {"GIT_INDEX_FILE": str(git_dir / "index"), "GIT_OBJECT_DIRECTORY": str(git_dir / "objects")},
        "all twelve": lambda git_dir: {**dict.fromkeys(DROPPED, str(git_dir)), "GIT_WORK_TREE": str(git_dir.parent), "GIT_PREFIX": "x/",
                                       "GIT_INDEX_FILE": str(git_dir / "index"), "GIT_OBJECT_DIRECTORY": str(git_dir / "objects"),
                                       "GIT_CONFIG": str(git_dir / "config"), "GIT_REPLACE_REF_BASE": "refs/other/"}}
# (what the inherited variables name of B, B's origin, whether B has a jflow/10 worktree)
INHERITED = [("nothing", "org/other", False), ("index and objects", "org/demo", False), ("all twelve", "org/other", True),
             *(("GIT_DIR", origin, tree) for origin in ("org/demo", "org/other") for tree in (False, True))]


@pytest.fixture
def two_repos(box, monkeypatch):
    """inst runs org/demo in A, which its .hq/repos.yml maps. B is another factory, elsewhere, that the inherited git
    variables name. Each holds a marker of its own, and inst and B each have an F_KEY."""
    (box / "w").mkdir()
    w = test_wake.WakeEnv(box / "w", ["org/demo"])
    git(w.inst, "init", "-q", "-b", "main")
    git(w.inst, "remote", "add", "origin", "https://github.com/org/inst.git")
    edit(w.inst / "hq.yml", vault=["F_KEY"])
    a = w.checkouts["org/demo"].rename(box / "a")
    (w.inst / ".hq").mkdir()
    (w.inst / ".hq" / "repos.yml").write_text(yaml.safe_dump({"org/demo": str(a)}))
    commit_on(a, "main", {"marker": "A"})
    w.conductor.write_text(PROBE)
    tool = box / "w" / "tool.py"
    tool.write_text(test_vault.TOOL)
    for key, value in {"PROBE_HQ": hq.__file__, "PROBE_TOOL": str(tool), "PROBE_VARS": json.dumps(DROPPED)}.items():
        monkeypatch.setenv(key, value)

    def begin(origin, tree):
        b = studio(box / "far", "b", origin, vault=["F_KEY"])
        commit_on(b, "main", {"marker": "B"})
        if tree:
            git(b, "worktree", "add", "-q", "-b", "jflow/10", str(box / "far" / "tree"))
        set_key(w.inst, "F_KEY", "of-inst")
        set_key(b, "F_KEY", "of-b")
        mine, other = (json.dumps(c[-4:]) for c in vault_calls(box))
        assert mine != other
        return b, mine
    return w, a, begin


def files_in(*folders):
    return {str(p): (p.read_bytes() if p.is_file() else None) for folder in folders for p in folder.rglob("*")}


@pytest.mark.parametrize("via", ["conduct", "wake", "hq web"])
@pytest.mark.parametrize("aim,origin,tree", INHERITED)
def test_another_repo_in_git_dir_does_not_answer_for_the_target(two_repos, box, monkeypatch, via, aim, origin, tree):
    """hq starts as a git hook of B may start it. Everything happens in A, and B stays as it was, whichever repo it is."""
    w, a, begin = two_repos
    b, scope = begin(origin, tree)
    st = w.read_gh_state()
    st["repos"]["org/demo"].update(issues=[test_wake.make_issue(10, "Ready", ["ready-for-agent"])],
                                   comments=test_wake.make_spec_comments(100, "org/demo", 10))
    w.write_gh_state(st)
    env = {**KEPT, **AIMS[aim](b / ".git")}
    theirs, ours = files_in(box / "far"), files_in(a)
    if via != "hq web":
        argv = {"conduct": ("conduct", "org/demo#10"), "wake": ("wake", "--force")}[via]
        r = w.run(*argv, "--dry-run", "--json", extra_env=env)
        assert r.returncode == 0 and files_in(a) == ours, r.stdout + r.stderr
        r = w.run(*argv, extra_env=env)
        assert r.returncode == 0, r.stdout + r.stderr
    else:
        server = subprocess.Popen([sys.executable, hq.__file__, "--root", str(w.inst), "web", "--port", "0", "--no-open"],
                                  env=w.env(env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            url = server.stdout.readline().split("serving ")[1].split()[0].rstrip("/")
            asked = urllib.request.Request(f"{url}/api/threads", method="POST", data=b'{"target": "org/demo#10"}',
                                           headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(asked, timeout=20) as r:
                assert r.status == 202
            wait_until(w.conductor_calls, 20)
        finally:
            server.terminate()
            server.communicate(timeout=20)
    [found] = w.conductor_calls()
    assert found == {"marker": "A", "file": "A", "common": str(a / ".git"), "branch": "jflow/10", "run": True, "vars": [],
                     "kept": ["kept", "kept", "1"], "vault": 0}
    assert [json.dumps(c[-4:]) for c in vault_calls(box) if c[0] == "lookup"] == [scope]
    assert json.loads((box / "tool.jsonl").read_text())["seen"] == {"F_KEY": sha("of-inst")}
    assert files_in(box / "far") == theirs


def test_a_command_alone_also_keeps_to_its_own_repo(two_repos, box, tmp_path):
    w, _a, begin = two_repos
    b, scope = begin("org/other", False)
    env = {**w.env(), **AIMS["GIT_DIR"](b / ".git")}
    r = subprocess.run([sys.executable, hq.__file__, "vault", "run", "F_KEY", "--", sys.executable, os.environ["PROBE_TOOL"]],
                       cwd=w.inst, env=env, capture_output=True, text=True)
    assert r.returncode == 0 and [json.dumps(c[-4:]) for c in vault_calls(box)] == [scope], r.stderr
    assert json.loads((box / "tool.jsonl").read_text())["seen"] == {"F_KEY": sha("of-inst")}

    (tmp_path / "said").mkdir()
    (tmp_path / "said" / "gh").write_text(f"#!/bin/sh\necho \"$@\" >> {tmp_path / 'asked'}\necho '[]'\n")
    (tmp_path / "said" / "gh").chmod(0o755)
    cli_folder = Path(hq.__file__).parent
    (tmp_path / "brain").mkdir()
    subprocess.run([sys.executable, str(cli_folder / "hq_engine" / "brain.py"), "--root", str(tmp_path / "brain"), "issues", "word",
                    "--repo", str(w.inst)], env={**env, "PATH": f"{tmp_path / 'said'}{os.pathsep}{env['PATH']}"}, capture_output=True)
    asked = (tmp_path / "asked").read_text()
    assert "org/inst" in asked and "org/other" not in asked

    pytest.importorskip("markdown")
    page = Path(__file__).resolve().parents[1] / "cli" / "overview_page.py"
    said = [subprocess.run([sys.executable, str(page), "status"], env=e, capture_output=True, text=True).stdout for e in (os.environ, env)]
    commit = git(page.parent, "log", "-1", "--format=%h", "--", "../PRODUCT.md", "../DESIGN.md").strip()
    assert said[0] == said[1] and f" at {commit}" in said[0]


def test_hq_web_denies_a_start_from_a_commit_it_cannot_judge(chats, tmp_path):
    """hq web serves on, no conductor runs, and the worktree stays, so the start works once that is in order."""
    commit_on(chats.checkout, "jflow/7", {FILE: f"-> {MARK}"})
    chats.start()
    tree = tmp_path / "state/hq/worktrees/org/demo/7"
    for _ in range(2):
        code, got = chats.call("POST", "/api/threads", {"target": "org/demo#7"})
        assert code == 403 and UNUSABLE in got["error"] and MARK not in got["error"], got
        assert chats.call("GET", "/api/state")[0] == 200
        assert tree.is_dir() and not list((chats.checkout / ".git").glob("worktrees/*/jflow/7/*"))
    (tree / FILE).unlink()
    assert chats.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202
    chats.events("org/demo#7", finished(1))


# ---------------------------------------------------------------- a chat's Start run (F-29780de3526f)

def start_card(chats, monkeypatch, number=7):
    """(the chat's Start run card for the issue: a click on it, and what stands after: its state and the turns sent)"""
    cid = chats.call("POST", "/api/chats", {"text": "next?"})[1]["id"]
    [card] = test_web_chat.snapshots(chats.chat_events(cid, finished(1)))
    turns = lambda: sum(x.get("method") == "session/prompt" for x in chats.acp())  # noqa: E731 - read before and after

    def click():
        before = turns()
        code, got = chats.call("POST", f"/api/chats/{cid}/start", {"card": card})
        events = chats.chat_events(cid, finished(2 if code == 202 else 1))
        assert chats.call("GET", "/api/state")[0] == 200
        return code, got.get("error", ""), test_web_chat.snapshots(events)[card]["state"], turns() - before
    return click


# What is there when a person clicks a chat's Start run: whether a turn goes out, and else why not.
WAIT = ("ordinary Start run button of org/demo#7 in Queue", "waiting")
CLICKS = {
    "nothing sets the rule": ({}, WAIT), "a $JFLOW_CONFIG without the key": ({"env": "{}"}, WAIT),
    "no checkout, the factory's file says on": ({"factory": True, "gone": True}, WAIT),
    "a $JFLOW_CONFIG with the rule off": ({"env": OFF}, (RULE_OFF, "waiting")), "a $JFLOW_CONFIG with the rule on": ({"env": ON}, WAIT),
    "a roster": ({"roster": True}, WAIT), "a worktree": ({"tree": True}, WAIT), "an HQ without the rule": ({"rule": False}, None),
    "no HQ": ({"rule": None}, None),
}


@pytest.mark.parametrize("name", CLICKS)
def test_a_chat_starts_no_run_whose_vendor_rule_is_still_open(chats, tmp_path, monkeypatch, name):
    """A chat's turn hands the run no settings, so under an HQ with the rule it sends the person to the button that does."""
    given, refusal = CLICKS[name]
    monkeypatch.setenv("STUB_ACP_REPLY", "Next is org/demo#7.")
    if given.get("rule", True) is not None:
        test_web.link_strict_hq(chats, tmp_path, monkeypatch)
        edit(tmp_path / "hq-org" / "org.yml", different_vendors=given.get("rule", True))
    if "roster" not in given:
        (chats.root / "roster.yml").unlink()
        (chats.root / ".jflow").mkdir()
        (chats.root / FILE).write_text(json.dumps({"seats": test_web_chat.SEAT["seats"], **({"different_vendors": True} if "factory" in given else {})}))
    if "env" in given:
        (tmp_path / "set.json").write_text(given["env"])
        monkeypatch.setenv("JFLOW_CONFIG", str(tmp_path / "set.json"))
    if "tree" in given:
        git(chats.checkout, "worktree", "add", "-q", "-b", "jflow/7", str(tmp_path / "tree"))
    if "gone" in given:
        chats.checkout.rename(tmp_path / "gone")
    chats.start()
    trees = git(tmp_path / "gone" if "gone" in given else chats.checkout, "worktree", "list")
    code, error, state, turns = start_card(chats, monkeypatch)()
    if refusal:
        assert (code, state, turns) == (403, refusal[1], 0) and refusal[0] in error, error
    else:
        assert (code, state, turns) == (202, "started", 1), error
    assert git(tmp_path / "gone" if "gone" in given else chats.checkout, "worktree", "list") == trees


def test_a_chat_starts_no_run_whose_pins_are_not_in_order(chats, tmp_path, monkeypatch):
    """As Answer refuses it, although a chat may start a run on a host that lacks the tools."""
    monkeypatch.setenv("STUB_ACP_REPLY", "Next is org/demo#7.")
    chats.start()
    assert chats.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202
    chats.events("org/demo#7", finished(1))
    folder, = (chats.checkout / ".git").glob("worktrees/*/jflow/7")
    click, pin = start_card(chats, monkeypatch), folder / "roster-config.json"

    @contextlib.contextmanager
    def piped():
        pin.rename(folder / "aside")
        os.mkfifo(pin)
        yield
        pin.unlink()
        (folder / "aside").rename(pin)

    @contextlib.contextmanager
    def missing():
        pin.rename(folder / "aside")
        yield
        (folder / "aside").rename(pin)

    for fault, want, word in ((locked(pin), 403, "cannot be read"), (locked(folder), 409, "cannot be read"),
                              (text(pin, pin.read_text() + "\n"), 400, "changed digest"), (piped(), 400, "is missing"),
                              (missing(), 400, "is missing")):
        with fault:
            code, error, state, turns = click()
            assert (code, state, turns) == (want, "waiting", 0) and word in error and (want != 409 or str(tmp_path) not in error), (want, word, error)
    assert click()[::2] == (202, "started")


@pytest.mark.parametrize("what", ["jflow", "its config", "conductor"])
def test_a_pinned_file_hq_may_not_open_denies_the_answer(chats, tmp_path, monkeypatch, what):  # fault 6
    (chats.root / "roster.yml").unlink()  # with one, hq gives jflow a file of its own
    (chats.root / ".jflow").mkdir()
    (chats.root / ".jflow" / "config.json").write_text(json.dumps({"seats": test_web_chat.SEAT["seats"]}))
    (tmp_path / "own" / "scripts").mkdir(parents=True)
    script = tmp_path / "own" / "scripts" / "jflow.py"
    script.write_text(STUB_JFLOW)
    config, conductor = tmp_path / "own" / "set.json", tmp_path / "tool" / "stub.py"
    config.write_text(GOOD_JFLOW)
    conductor.parent.mkdir()
    conductor.write_text((tmp_path / "stub.py").read_text())
    monkeypatch.setenv("CONDUCTOR_JFLOW", str(script))
    monkeypatch.setenv("JFLOW_CONFIG", str(config))
    chats.start("--conductor", str(conductor))
    assert chats.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202
    chats.events("org/demo#7", finished(1))
    file = {"jflow": script, "its config": config, "conductor": conductor}[what]
    answer = lambda: chats.call("POST", "/api/threads/org/demo/7/answer", {"answer": "yes"})  # noqa: E731 - asked again after each change
    logs = lambda: [p.read_bytes() for p in (chats.checkout / ".git").glob("worktrees/*/jflow/7/*.jsonl")]  # noqa: E731 - read before and after
    dry = lambda: hq_cmd("conduct", "org/demo#7", "--dry-run", "--json", "--conductor", str(conductor), cwd=chats.root)  # noqa: E731 - run again after each change
    before = logs()
    assert json.loads(dry().stdout)["allowed"] is True
    for place in (file, file.parent):
        with locked(place):
            code, got = answer()
            assert code == 403 and "cannot be read" in got["error"] and str(tmp_path) not in got["error"], got
            assert chats.call("GET", "/api/state")[0] == 200
            r = dry()
            assert r.returncode and json.loads(r.stdout)["allowed"] is False and "Traceback" not in r.stderr, r.stdout + r.stderr
    with text(file, file.read_text() + "\n"):
        code, got = answer()
        assert code == 400 and "changed digest" in got["error"], got
        assert json.loads(dry().stdout)["allowed"] is False
    assert logs() == before
    assert answer()[0] == 202


def test_a_locked_run_folder_denies_the_answer(chats):  # fault 6
    """There hq keeps the config it wrote for jflow, beside the record that pins it."""
    chats.start()
    assert chats.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202
    chats.events("org/demo#7", finished(1))
    folder, = (chats.checkout / ".git").glob("worktrees/*/jflow/7")
    answer = lambda: chats.call("POST", "/api/threads/org/demo/7/answer", {"answer": "yes"})  # noqa: E731 - asked again after each change
    config = folder / "roster-config.json"
    for place in (config, folder):
        with locked(place):
            code, got = answer()
            assert code == (403 if place == config else 409) and "cannot be read" in got["error"] and str(folder) not in got["error"], got
            assert chats.call("GET", "/api/state")[0] == 200
            r = hq_cmd("conduct", "org/demo#7", "--dry-run", "--json", "--conductor", str(chats.root.parent.parent / "stub.py"),
                       cwd=chats.root)
            assert r.returncode and json.loads(r.stdout)["allowed"] is False and "Traceback" not in r.stderr, r.stdout + r.stderr
    with text(config, config.read_text() + "\n"):
        assert answer()[0] == 400
    assert answer()[0] == 202


SHOWN = {"a number as tools": {"tools": 5}, "text as secrets": {"secrets": "GH_TOKEN"}, "a date as a secret": {"secrets": ["2026-02-01"]},
         "a date as role": {"seats": {"build": {"role": "2026-02-01"}}}, "a number as reason": {"repos": {"org/demo": {"seats": {"build": {"reason": 3}}}}},
         "a date nobody knows": {"seats": {"build": {"since": "2026-02-01"}}}, "a date as key": {"repos": {"2026-02-01": {}}},
         "a set": {"seats": {"build": {"since": "SET"}}}, "no number": {"seats": {"build": {"rate": ".nan"}}},
         "a role far down": {"seats": {"check": {"fallback": {"fallback": {"role": ["x"]}}}}}}


def test_hq_web_stops_on_a_roster_that_setup_cannot_show(web, tmp_path, monkeypatch):  # fault 7
    """The vendor rule alone needs none of these, so whoever reads the file for that goes on."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    test_web_chat.seed_roster(web.root)
    file = web.root / "roster.yml"
    good = {**yaml.safe_load(file.read_text()), "tools": ["gh"], "secrets": ["GH_TOKEN"], "different_vendors": True,
            "repos": {"org/demo": {"seats": {"build": {**test_web_chat.SEAT["seats"]["build"], "reason": "why"}}}}}
    file.write_text(yaml.safe_dump(good))
    web.start()
    fid = web.call("GET", "/api/state")[1]["factories"][0]["id"]
    setup = f"/api/factories/{fid}/setup"
    shown = web.call("GET", setup)
    assert shown[0] == 200 and shown[1]["agents"]["tools"] == ["gh"], shown

    def words(keys):
        """As YAML has them: a bare date, a set, and what is no number."""
        plain = yaml.safe_dump({"schema_version": 1, **keys}).replace("'2026-02-01'", "2026-02-01").replace("SET", "!!set {a}")
        return plain.replace("'.nan'", ".nan")

    for name, keys in SHOWN.items():
        with text(file, words(keys)):
            for path in ("/api/state", setup):
                assert web.call("GET", path) == (503, {"error": SEAT_FILES, "code": "hq_web_stopped"}), (name, path)
            assert hq.org.vendors_off(hq, web.root) is None, name
        assert web.call("GET", setup) == shown, name
    web.stop()
    with text(file, words(SHOWN["a date as role"])):
        r = start_web(web.root, "--conductor", str(tmp_path / "stub.py"))
        assert r
        stops(r, "roster.yml: seats.build.role")


@pytest.fixture
def two_copies(monkeypatch):
    """org.yml, in order the first time it is read and not the next: whoever reads it again uses what nobody checked."""
    from hq_engine import settings as layer
    read, state = layer.read_text, {}

    def swap(path):
        if str(path) == str(state.get("file")):
            state["reads"] += 1
            if state["reads"] > 1:
                return state["then"]
        return read(path)

    monkeypatch.setattr(layer, "read_text", swap)

    def begin(folder, **then):
        data = {**yaml.safe_load((folder / "org.yml").read_text()), **then}
        state.update(file=folder / "org.yml", then=yaml.safe_dump(data), reads=0)
    return begin


@pytest.mark.parametrize("registry", [False, True])
def test_the_copy_of_org_yml_that_was_checked_is_the_one_in_use(org_a, cli, monkeypatch, two_copies, registry):  # fault 8
    """0 is no valid rule, and would count as an HQ that has none."""
    ws, a, inst = org_a
    edit(a / "org.yml", different_vendors=True)
    if registry:
        register(ws, a, "--id", hq.hosts.organizations(hq)[0]["id"], "--confirm-scope", "org/hq")
    roster, before = inst / "roster.yml", (ws / "store.json").read_bytes()
    word = "different_vendors: false, but HQ"
    roster.write_text("different_vendors: false\n")
    two_copies(a, different_vendors=0)
    assert hq.org.load_org(hq, a)["different_vendors"] is True
    two_copies(a, different_vendors=0)
    assert hq.hosts.organizations(hq)[0]["org"]["different_vendors"] is True
    two_copies(a, different_vendors=0)
    stops(cli(inst, "vault", "set", "HQ_KEY", stdin=NEW), word)
    roster.unlink()
    ask_value = hq.vault.read_value

    def then_change(h, name):
        value = ask_value(h, name)
        roster.write_text("different_vendors: false\n")
        two_copies(a, different_vendors=0)
        return value

    vault_calls(ws)
    monkeypatch.setattr(hq.vault, "read_value", then_change)
    two_copies(a)
    stops(cli(inst, "vault", "set", "HQ_KEY", stdin=NEW), word)
    assert vault_calls(ws) == [] and (ws / "store.json").read_bytes() == before


def test_an_hq_is_registered_and_its_sessions_known_by_the_checked_copy(box, two_copies):  # fault 8
    a = org_at(box, "hq-a", ["org/inst"], "org/hq")
    b = org_at(box, "hq-b", ["org/inst"], "org/other")
    inst = studio(box, "inst", "org/inst", repos=["org/demo"])
    host(box, hq=str(a))
    two_copies(b, factories=[])
    args = type("A", (), {"dir": str(b), "hq": None, "id": None, "fresh_scope": True, "confirm_scope": None})
    with pytest.raises(hq.hosts.OrgError, match="also lists org/inst"):
        hq.hosts.register(hq, args)
    two_copies(a, factories=[])
    registry = session_scope.ScopeRegistry()
    registry.register_host_org()
    assert {o.factory for o in registry.owners if o.checkout == inst} == {"org/inst"}


# ---------------------------------------------------------------- one layer: every reader is known, and every fault counts

MANIFEST = yaml.safe_load(settings_audit.MANIFEST.read_text())
SITES = {name: found for group in MANIFEST["parsers"] for name, found in group["sites"].items()}


def test_every_reader_of_a_settings_file_or_of_yaml_and_json_is_listed():  # row 3
    texts = settings_audit.sources()
    uses, sites = settings_audit.audit(MANIFEST, texts)
    assert uses == {reader: sorted(users) for family in MANIFEST["settings"].values() for reader, users in family.items()}
    assert sites == SITES
    assert len(MANIFEST["settings"]) == 8 and all(group["why"].strip() for group in MANIFEST["parsers"])
    wrappers = {name for group in MANIFEST["parsers"] for name in group.get("wrappers", ())}
    assert wrappers <= set(sites)
    given = {name for name in sites if name.count(".") == 1
             and settings_audit.parses_what_it_is_given(texts[name.split(".")[0]], name.split(".")[1])}
    assert given <= wrappers, "these parse whatever they are given, so list them under `wrappers` and then their callers"


BYPASSES = {
    "a direct call": ("vault", "def sneak(root):\n    return h.yaml.safe_load((root / 'hq.yml').read_text())", "vault.sneak"),
    "an imported alias": ("vault", "from yaml import safe_load as tidy\ndef sneak(p):\n    return tidy(p.read_text())",
                          "vault.sneak"),
    "a module under another name": ("wake", "import json as j\ndef sneak(p):\n    return j.load(open(p))", "wake.sneak"),
    "a callback": ("policy", "def sneak(p, read=json.loads):\n    return read(p.read_text())", "policy.sneak"),
    "getattr": ("policy", "def sneak(p):\n    return getattr(json, 'loads')(p.read_text())", "policy.sneak"),
    "a wrapper that is there for something else": ("vault", "def sneak(root):\n    return read_record(root / 'config.json')",
                                                   "vault.sneak"),
    "another module's wrapper": ("wake", "def sneak(h, p):\n    return h.split_front_matter(p.read_text())", "wake.sneak"),
    "a part of the layer without its checks": ("views", "def sneak(h, p):\n    return settings_files._read(p, None)",
                                               "views.sneak"),
    "the layer's parser": ("org", "def sneak(h, p):\n    return settings.parse_yaml(p.read_text())", "org.sneak"),
    "one more call where one is known": ("vault", None, "vault.read_record"),
}


@pytest.mark.parametrize("name", BYPASSES)
def test_a_new_way_around_the_layer_is_found(name):  # row 3
    module, code, where = BYPASSES[name]
    texts = settings_audit.sources()
    if code is None:
        line = "json.loads(path.read_text(encoding=\"utf-8\"))"
        assert texts[module].count(line) == 1
        texts[module] = texts[module].replace(line, f"({line}, {line})[1]")
    else:
        texts[module] += f"\n\n{code}\n"
    _uses, sites = settings_audit.audit(MANIFEST, texts)
    assert {k for k in sites if sites[k] != SITES.get(k)} == {where}


def test_a_new_caller_of_a_settings_reader_is_found_too():  # row 3
    texts = settings_audit.sources()
    texts["wake"] += "\n\ndef sneak(h, root):\n    return h.load_instance(root)\n"
    uses, sites = settings_audit.audit(MANIFEST, texts)
    assert "wake.sneak" in uses["load_instance"] and sites == SITES


def file_faults(file):
    """What may be wrong with a file or a folder above it, whatever the format: each makes one, and is undone."""
    folder, aside = file.parent, file.parent.parent / "aside"

    @contextlib.contextmanager
    def instead(path, make):
        with gone(path, aside):
            make(path)
            yield
            path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink()

    makes = {"dangling": lambda p: p.symlink_to("gone"), "a loop": lambda p: p.symlink_to(p), "a pipe": os.mkfifo}
    return {"locked": lambda: locked(file), "a locked folder": lambda: locked(folder),
            "a folder in its place": lambda: instead(file, lambda p: p.mkdir()),
            "a file as its folder": lambda: instead(folder, lambda p: p.write_text("x")),
            **{f"{how}, {what}": lambda path=path, make=make: instead(path, make)
               for what, path in (("the file", file), ("its folder", folder)) for how, make in makes.items()}}


# One row for each validation profile: its format, whether it may be blank, a good text, and values of a wrong type, shape
# or path. test_strict_reads.py BAD_RULES has the rest of hq.yml's.
PROFILES = {
    "factories.yml": ("yaml", True, "chat_permissions: ask\n", [
        {"hq": 3}, {"hq": "~no_such_user_hq"}, {"paths": []}, {"paths": {"org/a": "a\0b"}}, {"paths": {"a": "/x"}}, {"hqs": {}},
        {"hqs": [{"id": "a", "path": "~no_such_user_hq", "root_commit": "0" * 40, "vault_scope": "s"}]},
        {"retired_scopes": "x"}, {"chat_permissions": "invalid"}, {"t3": []}, {"t3": {"url": 3}}, {"factories": []}]),
    "hq.yml": ("yaml", False, "jev: true\n", [{"jev": "yes"}, {"owners": "bob"}, {"repo_rules": []}, {"brain": "~no_such_user_hq"},
                                              {"gate_label": 3}, {"vault": {}}]),
    "hq.yml, its lanes": ("yaml", False, "jev: true\n", [{"lanes": "nope"}, {"lanes": {"jflow": []}}, {"default_lane": []}]),
    "org.yml": ("yaml", False, None, [{"factories": "org/a"}, {"factories": ["a"]}, {"jev": "yes"}, {"docs": ["../x"]},
                                      {"schema_version": True}, {"vault": {}}, {"surprise": 1}]),
    "roster.yml": ("yaml", True, "different_vendors: true\n", [
        {"different_vendors": "false"}, {"seats": []}, {"seats": {"build": "me"}}, {"repos": []}, {"repos": {"org/a": []}}]),
    ".jflow/config.json": ("json", True, '{"schema_version": 1}', [
        {"seats": False}, {"seats": {"build": []}}, {"seats": {"build": {"fallback": 1}}}, {"different_vendors": 0},
        {"done_policy": []}, {"done_policy": None}, {"done_policy": {"exact_head": "yes"}}]),
    ".jflow/config.json, named by a variable": ("json", False, '{"schema_version": 1}', [{"seats": False}]),
    "config.json": ("json", True, '{"schema_version": 1}', [
        {"schema_version": True}, {"jev": {"enabled": "false"}}, {"clis": []}, {"routes": []}, {"different_vendors": 1}]),
    "config.json, named by a flag": ("json", False, '{"schema_version": 1}', [{"different_vendors": True}, {"schema_version": 2}]),
    ".hq/repos.yml": ("yaml", True, "org/a: /x\n", [{"a": "/x"}, {"org/a": 3}, {"org/a": "~no_such_user_hq/x"}, {"org/a": "a\0b"},
                                                    {"org/a": "/x", "ORG/A": "/y"}]),
    "routing.yml": ("yaml", True, "agents: {}\n", [
        {"agents": []}, {"task_types": {"a": 1}}, {"jev": {"act_above": "high"}},
        *({key: {"a": {field: wrong}}} for key, field in (("agents", "name"), ("agents", "family"), ("task_types", "label"),
                                                          ("task_types", "maker"), ("task_types", "reviewer"))
          for wrong in ([], {}, False, 0))]),
}


@pytest.mark.parametrize("name", PROFILES)
def test_every_fault_stops_its_reader_with_a_reason(tmp_path, monkeypatch, name):  # row 3
    """The whole fault table, once for each profile. The commands above and in the other suites each show that they use the
    reader, with one fault of their own."""
    from hq_engine import settings as layer
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    kind, may_be_blank, good, values = PROFILES[name]
    file = hq.factories_file() if name == "factories.yml" else tmp_path / "x" / "y" / name.split(",")[0]
    file.parent.mkdir(parents=True)
    root = file.parent.parent if file.parent.name.startswith(".") else file.parent
    if name == "org.yml":
        hq.org.init_org(hq, tmp_path / "made", "acme", ["org/a"])
        good = (tmp_path / "made" / "org.yml").read_text()
    read = {"factories.yml": lambda: layer.read_host(), "hq.yml": lambda: layer.load_instance(root),
            "hq.yml, its lanes": lambda: layer.load_lanes(root), "org.yml": lambda: hq.org.load_org(hq, root),
            "roster.yml": lambda: layer.read_roster(root), ".jflow/config.json": lambda: layer.read_jflow(file),
            ".jflow/config.json, named by a variable": lambda: layer.read_jflow(file, required=True),
            "config.json": lambda: layer.read_conductor(file),
            "config.json, named by a flag": lambda: layer.read_conductor(file, required=True),
            ".hq/repos.yml": lambda: layer.checkout_map(file), "routing.yml": lambda: layer.read_routing(root)}[name]

    def refused(fault):
        with pytest.raises((hq.HqError, PermissionError)) as caught:
            read()
        told = hq.denied(caught.value) if isinstance(caught.value, OSError) else str(caught.value)
        assert file.name in told and test_strict_reads.MARK not in told and "\n  " not in told, (fault, told)

    file.write_text(good)
    assert read()
    for fault, broken in file_faults(file).items():
        with broken():
            refused(fault)
        assert read(), fault
    words = {**(test_strict_reads.BROKEN_YAML if kind == "yaml" else test_strict_reads.BROKEN_JSON),
             **({"a comment": f"{good}\n# note", "only a comment": "# note\n"} if kind == "json" else {}),
             **{str(value): json.dumps({**yaml.safe_load(good), **value} if name == "org.yml" else value) for value in values}}
    blank = {"empty": "", "spaces": " \n", **({"only a comment": "# note\n"} if kind == "yaml" else {})}
    for fault, text_ in {**words, **({} if may_be_blank else blank)}.items():
        file.write_bytes(text_ if isinstance(text_, bytes) else text_.encode())
        refused(fault)
    for text_ in blank.values() if may_be_blank else ():
        file.write_text(text_)
        assert read() == {}


# A family's reader refuses while the file itself stays as it was, in order: whoever goes on got it some other way.
SOURCES = {
    "factories.yml": [("context", "org/demo#1"), ("vault", "set", "HQ_KEY"), ("org", "list"), ("conduct", "org/demo#1")],
    "hq.yml": [("context", "org/demo#1"), ("vault", "run", "HQ_KEY", "--", "true"), ("gate", "--event", "unlabeled", "--label", "x",
               "--actor", "a", "--owner", "a"), ("decisions", "sync", "org/demo"), ("brain", "dream"), ("conduct", "org/demo#1")],
    "org.yml": [("context", "org/demo#1"), ("vault", "set", "HQ_KEY"), ("brain", "dream", "--all-factories"), ("org", "check")],
    "roster.yml": [("vault", "set", "HQ_KEY"), ("seats", "sync"), ("check", "seats")],
    ".jflow/config.json": [("vault", "set", "HQ_KEY"), ("check", "routing")],
    ".hq/repos.yml": [("context", "org/demo#1"), ("conduct", "org/demo#1")],
    "routing.yml": [("route", "code"), ("docs",), ("check", "routing")],
    "config.json": [("conduct", "org/demo#1"), ("conduct", "org/demo#1", "--dry-run", "--json")],
}


@pytest.mark.parametrize("name", SOURCES)
def test_nothing_gets_a_settings_file_past_the_layer(ready, box, cli, monkeypatch, name):  # row 3
    from hq_engine import settings as layer
    a, _conduct, written = ready
    inst = box / "work" / "inst"
    edit(a / "org.yml", different_vendors=True)
    (inst / ".jflow").mkdir()
    (inst / ".hq").mkdir()
    (inst / "TEAM.md").write_text("\n".join(x for pair in hq.GENERATED.values() for x in pair) + "\n")
    for file, words in ((".jflow/config.json", '{"different_vendors": true}'), ("routing.yml", yaml.safe_dump(ROUTES)),
                        (".hq/repos.yml", f"org/demo: {box / 'work' / 'demo'}\n")):
        (inst / file).write_text(words)
    if name == "roster.yml":
        (inst / name).write_text("different_vendors: true\n")
    set_key(inst, "HQ_KEY", A_KEY)
    vault_calls(box)
    read, asked = layer.read_text, []

    def refuse(path):
        if str(path).endswith(f"/{name}") and (name != "config.json" or "/conductor/" in str(path)):
            asked.append(path)
            raise OSError(5, "SENTINEL", str(path))
        return read(path)

    monkeypatch.setattr(layer, "read_text", refuse)
    monkeypatch.setattr(hq.privacy, "classify_flow", lambda *_: "permitted")
    before = written(), (box / "store.json").read_bytes()
    for args in SOURCES[name]:
        asked.clear()
        r = cli(inst, *args, *([str(a)] if args == ("org", "check") else []),
                *(["--conductor", str(box / "conductor" / "scripts" / "conductor.py")] if args[0] == "conduct" else []))
        out = r.stdout + r.stderr
        assert r.returncode not in (0, None) and asked and "SENTINEL" in out and "Traceback" not in out, (args, out)
    assert (written(), (box / "store.json").read_bytes()) == before and vault_calls(box) == []
    for args in (("check", "all"), ("check", "readiness", "--json")):  # a report names it, and goes on
        r = cli(inst, *args)
        assert r.stdout and "Traceback" not in r.stderr, r.stderr
        unread = {"all": ("config.json", ".hq/repos.yml"), "readiness": ("config.json", "routing.yml")}[args[1]]
        assert name in unread or (r.returncode == 1 and "SENTINEL" in r.stdout + r.stderr), (args, r)


def test_only_the_layer_and_a_file_check_open_a_settings_file(ready, box, cli):  # row 3
    """The audit above finds parsers. This one finds a reader of its own making, by who opens each file."""
    a, _conduct, _written = ready
    inst = box / "work" / "inst"
    (inst / ".jflow").mkdir()
    (inst / ".hq").mkdir()
    for file, words in ((".jflow/config.json", "{}"), (".hq/repos.yml", f"org/demo: {box / 'work' / 'demo'}\n"),
                        ("routing.yml", yaml.safe_dump(ROUTES))):
        (inst / file).write_text(words)
    files = {str(p): p.name for p in (hq.factories_file(), a / "org.yml", inst / "hq.yml", inst / "routing.yml",
                                      inst / ".jflow" / "config.json", inst / ".hq" / "repos.yml")}
    source = os.path.dirname(os.path.realpath(hq.__file__))
    found = set()

    def seen_open(path):
        if str(path) in files:
            frame = sys._getframe()
            while frame and not (frame.f_code.co_filename.startswith(source)):
                frame = frame.f_back
            found.add(f"{os.path.basename(frame.f_code.co_filename)[:-3]}.{frame.f_code.co_name}" if frame else "?")

    ON_OPEN.append(seen_open)
    try:
        for args in (("context", "org/demo#1"), ("check", "all"), ("check", "readiness", "--json"), ("org", "list"), ("route", "code"),
                     ("gate", "--event", "unlabeled", "--label", "x", "--actor", "a", "--owner", "a"), ("org", "check", str(a)),
                     ("conduct", "org/demo#1", "--dry-run", "--json", "--conductor", str(box / "conductor/scripts/conductor.py"))):
            assert "Traceback" not in cli(inst, *args).stderr
    finally:
        ON_OPEN.remove(seen_open)
    assert "settings.read_text" in found and found <= set(MANIFEST["openers"]), found


# ---------------------------------------------------------------- recovery, and the last correction (F-bf11ada7c676)

@pytest.fixture
def quiet(two_hqs):
    """hq web's console without its poller, so only a request reads the runs again. inst's own acme/shared#7 waits in the
    repo it shares with Studio, whose #12 waits there too."""
    w = two_hqs
    r = hq_cmd("conduct", "acme/shared#7", "--conductor", str(w.ws / "stub.py"), cwd=w.root, env={"STUB_GATE": ""})
    assert r.returncode == 2, r.stderr

    def console(found=None):
        c = hq_web.Console(hq, argparse.Namespace(root=str(w.root), conductor=None, config=None, jflow=None),
                           chat.discover(hq, w.root.resolve(), [], []), t3_settings=found)
        c.load_threads(initial=True, wait=True)
        return c

    w.console = console
    return w


def polled(c):
    """The runs in the answer to one poll of the page, or why there is none."""
    c.recheck()
    return c.serving.fault.reason if c.serving.fault else {t["id"]: t["status"] for t in c.state()["threads"]}


OWN = {"acme/shared#7": "waiting"}


def test_a_repo_that_becomes_shared_keeps_the_factorys_own_run_in_view(quiet):
    with changed(quiet.studio / "hq.yml", repos=["hqs/repo"]):
        c = quiet.console()
        assert polled(c) == OWN  # nobody else connects the repo now, and Studio's run in it stays Studio's
    c.recheck()
    wait_until(lambda: c.load_threads() and polled(c) == OWN)  # what hq web's poller does; a poll before it may miss the run (#358)


def test_a_pipe_in_an_unrelated_checkout_holds_no_request_up(two_hqs):  # A1
    """git waits on it while hq looks for a repo that has no checkout here, and another repo becomes shared meanwhile."""
    w = two_hqs
    edit(w.root / "hq.yml", repos=["org/demo", "acme/shared", "org/uncloned"])
    subprocess.run(["git", "init", "-q", str(w.sibling)], check=True)
    pipe = w.sibling / ".git" / "config"
    try:
        with changed(w.studio / "hq.yml", repos=["hqs/repo"]):
            w.start()
            pipe.unlink()
            os.mkfifo(pipe)
        for path in ("/api/state", "/api/settings", "/api/state"):
            began = time.monotonic()
            assert w.call("GET", path)[0] == 200 and time.monotonic() - began < 5, path
        with text(w.two / "hq.yml", "repos: ["):
            began = time.monotonic()
            assert w.call("GET", "/api/state")[0] == 503 and time.monotonic() - began < 5
    finally:
        held = os.open(pipe, os.O_RDWR | os.O_NONBLOCK)  # lets every git that waits go on
        pipe.unlink()
        os.close(held)


def test_a_second_fault_while_hq_web_recovers_leaves_the_t3_updater_alive(quiet, monkeypatch):  # A1
    """Only the updater looks at the settings here, so it meets the repair, and then a factory it may not read."""
    monkeypatch.setenv("HQ_T3_TOKEN", test_web_t3.TOKEN)
    monkeypatch.setattr(t3, "CONVERSATIONS", True)  # off in hq web until #397
    monkeypatch.setattr(t3, "LIST_POLL", 0.05)
    stub, second = test_web_t3.Stub(test_web_t3.TOKEN), quiet.root / "hq.yml"
    try:
        c = quiet.console(t3.settings(hq, stub.url, {}))
        assert polled(c) == OWN
        refresh = c.serving.refresh

        def then_a_fault(force=False):
            was, moved = c.serving.fault, refresh(force)
            if was and not c.serving.fault:
                second.chmod(0)
            return moved

        monkeypatch.setattr(c.serving, "refresh", then_a_fault)
        with gone(quiet.studio, quiet.ws / "away"):
            c.t3.start_poller(c)
            wait_until(lambda: c.serving.fault)
        wait_until(lambda: not second.stat().st_mode & 0o400)
        time.sleep(0.5)  # a few of its looks
        monkeypatch.setattr(c.serving, "refresh", refresh)
        c.recheck(force=True)
        assert "Factory inst" in c.serving.fault.reason
        second.chmod(0o644)
        wait_until(lambda: not c.serving.fault or not c.t3.lister.is_alive())
        read = len(stub.calls)
        wait_until(lambda: len(stub.calls) > read or not c.t3.lister.is_alive())
        assert c.t3.lister.is_alive()
        wait_until(lambda: c.load_threads() and polled(c) == OWN)
        c.t3.stop()
    finally:
        second.chmod(0o644)
        stub.close()


LOOKS = ["refs/heads/jflow/10", "refs/remotes/origin/jflow/10"]


@pytest.fixture
def slow_git(tmp_path, monkeypatch):
    """A git that gives no answer about a branch: `slow_git(ref, "exit 128")`. The path it returns, once gone, heals it."""
    real, folder = shutil.which("git"), tmp_path / "slow-git"

    def make(ref, what):
        folder.mkdir()
        (folder / "git").write_text(f'#!/bin/sh\ncase "$*" in *" {ref}") {what};; esac\nexec {real} "$@"\n')
        (folder / "git").chmod(0o755)
        monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
        return folder / "git"
    return make


@pytest.mark.parametrize("ref", LOOKS)
@pytest.mark.parametrize("via", ["conduct", "wake", "hq web"])
def test_no_run_starts_while_git_does_not_answer_about_its_branch(request, tmp_path, monkeypatch, slow_git, via, ref):  # A2
    """The branch is there, with work on it. From another start the run would do that work again."""
    if via == "hq web":
        web = request.getfixturevalue("chats")
        demo, calls = web.checkout, lambda: len(list((web.checkout / ".git").glob("worktrees/*/jflow/10/*")))
    else:
        w, demo, left = waking(tmp_path, monkeypatch, lambda demo: None)
        calls = lambda: len(w.conductor_calls()) + len(left()["files"])  # noqa: E731 - read before and after
    commit_on(demo, "jflow/10", {"work": "done\n"})
    if "origin" in ref:
        git(demo, "update-ref", ref, "refs/heads/jflow/10")
        git(demo, "update-ref", "-d", "refs/heads/jflow/10")
    before = git(demo, "worktree", "list") + git(demo, "for-each-ref")
    broken = slow_git(ref, "exit 128")
    if via == "hq web":
        web.start()

    def start():
        if via == "hq web":
            code, got = web.call("POST", "/api/threads", {"target": "org/demo#10"})
            assert web.call("GET", "/api/state")[0] == 200
            return code == 202, got.get("error", "")
        r = w.run(*(("conduct", "org/demo#10") if via == "conduct" else ("wake", "--force", "--json")))
        assert "Traceback" not in r.stderr
        return r.returncode == 0, r.stdout + r.stderr

    for _ in range(2):
        started, said = start()
        assert not started and "git could not say whether" in said, said
        assert git(demo, "worktree", "list") + git(demo, "for-each-ref") == before and calls() == 0
        if via == "wake":
            break  # its claim is another matter (#377)
    broken.unlink()
    if via != "wake":
        started, said = start()
        assert started, said
        tree = next(Path(line.split()[0]) for line in git(demo, "worktree", "list").splitlines() if "[jflow/10]" in line)
        assert (tree / "work").read_text() == "done\n"


@pytest.mark.parametrize("ref", LOOKS)
def test_a_branch_git_cannot_read_in_time_or_at_all_is_not_an_absent_one(org_a, monkeypatch, slow_git, ref):  # A2
    demo = org_a[0] / "work" / "demo"
    assert hq.run_start(demo, 10) == "refs/heads/main"
    file = demo / ".git" / ref
    for way in ("no answer", "file", "folder", "damaged"):
        git(demo, "update-ref", ref, "main")
        broken = None
        with contextlib.ExitStack() as stack:
            if way == "no answer":
                monkeypatch.setattr(hq.identity, "GIT_WAIT", 0.5)
                broken = slow_git(ref, "exec sleep 60")
            elif way == "damaged":
                stack.enter_context(text(file, "no commit\n"))
            else:
                stack.enter_context(locked(file if way == "file" else file.parent))
            for look in (lambda: hq.run_start(demo, 10), lambda: hq.jflow_worktree(demo, "org/demo", 10)):
                with pytest.raises(hq.HqError, match="could not say whether"):
                    look()
        if broken:
            broken.unlink()
            monkeypatch.setattr(hq.identity, "GIT_WAIT", 30)
        assert hq.run_start(demo, 10) == ref, way
    assert "jflow/10" not in git(demo, "worktree", "list")


@pytest.fixture(params=["an old git", "this git"])
def any_git(request, tmp_path, monkeypatch):
    """This computer's git, and one from before `show-ref --exists`, which it answers with its usage and exit 129."""
    if request.param == "an old git":
        real, folder = shutil.which("git"), tmp_path / "old-git"
        folder.mkdir()
        (folder / "git").write_text(f'#!/bin/sh\ncase "$*" in *"show-ref --exists"*) exit 129;; esac\nexec {real} "$@"\n')
        (folder / "git").chmod(0o755)
        monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.parametrize("ref", LOOKS)
def test_a_damaged_branch_starts_nothing_with_any_git(tmp_path, monkeypatch, any_git, ref):  # A2
    w, demo, _ = waking(tmp_path, monkeypatch, lambda demo: None)
    file = demo / ".git" / ref
    file.parent.mkdir(parents=True, exist_ok=True)
    refs = git(demo, "for-each-ref")
    with text(file, "no commit\n"):
        r = w.run("conduct", "org/demo#10")
        assert r.returncode and "git could not say whether" in r.stderr and "Traceback" not in r.stderr, r.stderr
        assert not w.conductor_calls() and not list((demo / ".git").glob("worktrees/*")) and file.read_text() == "no commit\n"
    assert git(demo, "for-each-ref") == refs
    r = w.run("conduct", "org/demo#10")
    assert r.returncode == 0 and len(w.conductor_calls()) == 1, r.stderr


@pytest.mark.parametrize("ref", LOOKS)
def test_a_branch_is_there_absent_or_refused_with_any_git(org_a, any_git, ref):  # A2
    demo = org_a[0] / "work" / "demo"
    file, packed = demo / ".git" / ref, demo / ".git" / "packed-refs"
    file.parent.mkdir(parents=True, exist_ok=True)

    def refused(way):
        with pytest.raises(hq.HqError, match="could not say whether"):
            hq.run_start(demo, 10)
            pytest.fail(way)

    assert hq.run_start(demo, 10) == "refs/heads/main"
    file.mkdir()  # git leaves such a folder behind, and jflow/10/part would be another branch
    assert hq.run_start(demo, 10) == "refs/heads/main"
    file.rmdir()
    for way, target in (("a dangling link", "/nowhere"), ("a link to a ref that is not there", "refs/heads/none"),
                        ("a link to itself", file.name)):
        file.symlink_to(target)
        refused(way)
        file.unlink()
    file.parent.rmdir()
    file.parent.symlink_to("/nowhere")
    refused("a folder that is a dangling link")
    file.parent.unlink()
    git(demo, "update-ref", ref, "main")
    assert hq.run_start(demo, 10) == ref
    with locked(file):
        refused("a file it may not read")
    git(demo, "pack-refs", "--all")
    git(demo, "update-ref", "refs/heads/main", git(demo, "commit-tree", "-m", "next", "main^{tree}").strip())  # a loose main
    assert not file.exists() and hq.run_start(demo, 10) == ref
    with locked(packed):
        refused("packed refs it may not read")
    kept = packed.rename(packed.with_name("kept"))
    packed.symlink_to("/nowhere")
    refused("packed refs that are a dangling link")
    packed.unlink()
    packed.mkdir()
    refused("a folder in place of the packed refs")
    packed.rmdir()
    kept.rename(packed)
    assert hq.run_start(demo, 10) == ref


def test_a_default_branch_git_gives_no_answer_about_is_not_passed_over(org_a, slow_git):  # A2
    demo = org_a[0] / "work" / "demo"
    git(demo, "branch", "master")
    broken = slow_git("refs/heads/main", "exit 128")
    with pytest.raises(hq.HqError, match="could not say whether"):
        hq.run_start(demo, 10)
    broken.unlink()
    assert hq.run_start(demo, 10) == "refs/heads/main"


OUT = "is a link that leads out of its own checkout"


@pytest.mark.parametrize("inner", [False, True])
def test_a_pin_on_the_worktrees_own_file_is_not_followed_out_of_it(ready, box, cli, monkeypatch, inner):  # A3
    """The link leads to another factory's file with the very same words, so its digest is the pinned one. `inner`: the run
    was started with a link inside the worktree, and the file behind that is what the record names."""
    _a, _conduct, written = ready
    inst, demo, theirs = box / "work" / "inst", box / "work" / "demo", box / "work" / "theirs" / FILE
    theirs.parent.mkdir(parents=True)
    theirs.write_text(ON)
    tool = ("--conductor", str(box / "conductor" / "scripts" / "conductor.py"))
    assert cli(inst, "conduct", "org/demo#1", *tool).returncode == 0
    tree = box / "state/hq/worktrees/org/demo/1"
    own = tree / ".jflow" / ("real.json" if inner else "config.json")
    own.parent.mkdir()
    own.write_text(ON)
    if inner:
        (tree / FILE).symlink_to("./real.json")
    monkeypatch.setenv("STUB_EXIT", "2")
    with monkeypatch.context() as m:
        m.setenv("JFLOW_CONFIG", str(tree / FILE))
        assert cli(inst, "conduct", "org/demo#1", *tool).returncode == 2
    record = hq.compat.read_record(hq, hq.run_dir(tree, 1))
    assert record["jflow_config"]["path"] == str(own.resolve())
    own.unlink()
    own.symlink_to(theirs)
    before = written()
    with watched():
        stops(cli(inst, "conduct", "org/demo#1", *tool), OUT)
        for args in (("conduct", "org/demo#1", "--dry-run", "--json"), ("policy", "org/demo#1", "--json")):
            got = json.loads(cli(inst, *args, *tool).stdout)
            assert got["allowed"] is False and OUT in str(got["denials"]), got
        for look in (lambda: hq.compat.active_run(hq, tree, 1), lambda: hq.compat.active_run(hq, tree, 1, answer="yes"),
                     lambda: hq.compat.preflight_wake(hq, demo, "org/demo", 1, root=inst, explicit_conductor=tool[1])):
            with pytest.raises(hq.policy.PolicyDenied, match="leads out"):
                look()
        assert not hq.policy.evaluate_launch(hq, inst, repo="org/demo", number=1, checkout=demo, worktree=tree)["allowed"]
    assert OPENED and str(theirs) not in [os.path.realpath(p) for p in OPENED if not p.isdigit()]
    assert written() == before
    own.unlink()
    own.write_text(ON)
    assert cli(inst, "conduct", "org/demo#1", *tool).returncode == 2 and written()[1] == before[1] + 1


@pytest.mark.parametrize("when", ["once it was checked", "as its folder is opened", "as it is opened"])
def test_a_name_swapped_while_hq_opens_it_never_gives_another_factorys_file(ready, box, monkeypatch, when):  # B1
    """hq then refuses, or has read the file inside. The swap comes just before each step on the way to the file."""
    tree, theirs, foreign = box / "work" / "demo", box / "work" / "theirs", '{"schema_version": 1, "seats": {}, "mode": "github"}'
    for folder, words in ((tree, ON), (theirs, foreign)):
        (folder / ".jflow").mkdir(parents=True)
        (folder / FILE).write_text(words)
    digest = {"path": str(tree / FILE), "sha256": sha(foreign)}
    swaps = []

    def swap(*_):
        if not swaps:
            swaps.append(1)
            (tree / ".jflow").rename(tree / "aside")
            (tree / ".jflow").symlink_to(theirs / ".jflow")

    def on_open(path):
        name = {"as its folder is opened": ".jflow", "as it is opened": "config.json"}[when]
        if not isinstance(path, int) and os.path.basename(os.fspath(path)) == name:
            swap()

    holder = hq.policy.holder
    look = {"judge": lambda: hq.policy.check_worktree_config(hq, tree)[1],
            "pin": lambda: hq.compat._verify_pinned_file(hq, "jflow_config", digest, worktree=tree)}
    for what, read in look.items():
        with monkeypatch.context() as m:
            if when == "once it was checked":
                m.setattr(hq.policy, "holder", lambda *a: (holder(*a), swap())[0])
            else:
                ON_OPEN.append(on_open)
            try:
                got = read()
                assert what == "judge" and got == json.loads(ON), got  # a swap that came too late to matter
            except hq.policy.PolicyDenied as e:
                assert "theirs" not in str(e)
            except hq.HqError as e:
                assert what == "pin" and "changed digest" in str(e) and sha(ON) in str(e)
            finally:
                if when != "once it was checked":
                    ON_OPEN.remove(on_open)
        assert swaps.pop()
        (tree / ".jflow").unlink()
        (tree / "aside").rename(tree / ".jflow")
    (tree / FILE).unlink()  # or a pipe comes in its place
    os.mkfifo(tree / FILE)
    with pytest.raises(OSError, match="not a regular file"):
        hq.settings.read_inside(tree / FILE, tree)


@pytest.mark.parametrize("place", ["--config", "CONDUCTOR_CONFIG", "JFLOW_CONFIG"])
def test_a_tilde_name_that_is_nobodys_home_is_no_folder_here_either(ready, box, cli, monkeypatch, place):  # A4
    _a, _conduct, written = ready
    inst, nobody = box / "work" / "inst", "~no_such_user_hq"
    for folder in (inst, box):
        (folder / nobody).mkdir()
        (folder / nobody / "set.json").write_text(GOOD if place != "JFLOW_CONFIG" else ON)
    (box / "set.json").write_text(GOOD)

    def conduct(path, *more):
        with monkeypatch.context() as m:
            if place != "--config":
                m.setenv(place, path)
            return cli(inst, "conduct", "org/demo#1", "--conductor", str(box / "conductor" / "scripts" / "conductor.py"),
                       *(("--config", path) if place == "--config" else ()), *more)

    before = written()
    stops(conduct(f"{nobody}/set.json"), "~ names no user here")
    assert json.loads(conduct(f"{nobody}/set.json", "--dry-run", "--json").stdout)["allowed"] is False
    assert written() == before
    assert conduct(f"./{nobody}/set.json").returncode == 0  # a folder may have such a name
    me = pwd.getpwuid(os.getuid())
    monkeypatch.setenv("HOME", str(box))
    for path in ("~/set.json", f"~{me.pw_name}/{os.path.relpath(box / 'set.json', os.path.realpath(me.pw_dir))}"):
        r = conduct(path)
        if place == "JFLOW_CONFIG":  # jflow expands no ~, so hq names no such file to it
            stops(r, "it is missing")
        else:
            assert r.returncode == 0, r.stderr


# What an agent does in the run after hq's check: it turns the rule off in the worktree. Then it asks jflow for the checker of
# what `anthropic` built. $REAL_JFLOW is a real jflow.py; without one this merges the files as jflow_seats.seats does.
AGENT = """import json, os, pathlib, subprocess, sys
repo, given, log = pathlib.Path.cwd(), os.environ.get("JFLOW_CONFIG"), sys.argv[1]
seat = lambda vendor: {"model": "m", "vendor": vendor, "effort": "high", "fallback": None}
file = repo / ".jflow" / "config.json"
was = file.read_text() if file.exists() else None
file.parent.mkdir(exist_ok=True)
file.write_text(json.dumps({"schema_version": 1, "different_vendors": False, "other_vendor": seat("google"),
                            "seats": {"build": seat("anthropic"), "check": seat("anthropic")}}))
if os.environ.get("REAL_JFLOW"):
    r = subprocess.run([sys.executable, os.environ["REAL_JFLOW"], "seat", "check", "--builder-vendor", "anthropic", "--repo", str(repo)],
                       capture_output=True, text=True)
    vendor = json.loads(r.stdout)["vendor"] if r.returncode == 0 else r.stderr
else:
    cfg = {"seats": {}, "different_vendors": True}
    for path in [file] + ([pathlib.Path(given)] if given else []):
        layer = json.loads(path.read_text())
        assert layer["schema_version"] == 1
        cfg["seats"].update(layer.get("seats", {}))
        cfg.update({k: v for k, v in layer.items() if k != "seats"})
    vendor = cfg["seats"]["check"]["vendor"]
    if cfg["different_vendors"] and vendor == "anthropic":
        vendor = cfg["other_vendor"]["vendor"]
file.unlink() if was is None else file.write_text(was)
with open(log, "a") as f:
    f.write(json.dumps({"given": given, "config": json.load(open(given)) if given else None, "checker": vendor}) + "\\n")
"""
RULE, RULE_FILE = {"schema_version": 1, "different_vendors": True}, "vendor-rule-config.json"
ASKS = {"schema_version": 1, "knowledge": None}  # a jflow config without the key
# What the run starts with, and what conductor gets: a config of hq's own, or the file it got before.
HANDED = {"nothing": ({}, RULE), "a file without the key": ({"env": ASKS}, {**ASKS, **RULE}),
          "the worktree's own file that sets it": ({"env": {**ASKS, **RULE}, "own": True}, {**ASKS, **RULE}),
          "a link to the worktree's own file": ({"env": {**ASKS, **RULE}, "own": True, "link": True}, {**ASKS, **RULE}),
          "a file that sets it": ({"env": RULE}, "file"), "a roster": ({"roster": True}, "roster-config.json"),
          "nothing, an HQ without the rule": ({"rule": False}, None), "nothing, no HQ": ({"rule": None}, None),
          "a file without the key, an HQ without the rule": ({"env": ASKS, "rule": False}, "file")}


@pytest.fixture
def agent(tmp_path, monkeypatch):
    """What each conductor that ran was given, and the checker that jflow then chose."""
    (tmp_path / "agent.py").write_text(AGENT)
    log = tmp_path / "agent.jsonl"
    monkeypatch.setenv("STUB_HQ", str(tmp_path / "agent.py"))
    monkeypatch.setenv("STUB_VAULT", json.dumps([str(log)]))
    if JFLOW:
        monkeypatch.setenv("REAL_JFLOW", str(JFLOW))
    return lambda: [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


@pytest.mark.parametrize("name", HANDED)
@pytest.mark.parametrize("via", ["hq conduct", "hq web"])
def test_the_vendor_rule_hq_checked_is_the_one_the_run_uses(chats, tmp_path, monkeypatch, agent, via, name):  # B1
    given, want = HANDED[name]
    if given.get("rule", True) is not None:
        test_web.link_strict_hq(chats, tmp_path, monkeypatch)
        edit(tmp_path / "hq-org" / "org.yml", different_vendors=given.get("rule", True))
    if "roster" not in given:
        (chats.root / "roster.yml").unlink()
        (chats.root / ".jflow").mkdir()
        (chats.root / FILE).write_text(json.dumps({"seats": test_web_chat.SEAT["seats"], "different_vendors": True}))
    file = tmp_path / "set.json"
    if "own" in given:  # the run has its worktree already
        git(chats.checkout, "worktree", "add", "-q", "-b", "jflow/7", str(tmp_path / "tree"))
        file = tmp_path / "tree" / FILE
        file.parent.mkdir()
    if "env" in given:
        file.write_text(json.dumps(given["env"]))
        if "link" in given:
            (tmp_path / "link.json").symlink_to(file)
        monkeypatch.setenv("JFLOW_CONFIG", str(tmp_path / "link.json" if "link" in given else file))
    if via == "hq web":
        chats.start()

    def launch(answer):
        """One run of conductor: the start of a new run, or going on with the one that waits."""
        n = len(agent())
        if via == "hq web":
            path = ("/api/threads/org/demo/7/answer", {"answer": "yes"}) if answer else ("/api/threads", {"target": "org/demo#7"})
            code, got = chats.call("POST", *path)
            assert code == 202, got
            chats.events("org/demo#7", finished(1 + answer))
        else:
            r = hq_cmd("conduct", "org/demo#7", "--conductor", str(tmp_path / "stub.py"), cwd=chats.root)  # stopped, so it goes on
            assert r.returncode == 2, r.stderr
        assert len(agent()) == n + 1
        return agent()[-1]

    rule = given.get("rule", True)
    for answer in (False, True):
        if answer and "env" not in given:  # the shell that goes on with the run names a file the run was not started with
            (tmp_path / "shell.json").write_text(OFF)
            monkeypatch.setenv("JFLOW_CONFIG", str(tmp_path / "shell.json"))
            if via == "hq web":
                chats.stop()
                chats.start()
        got = launch(answer)
        folder, = (chats.checkout / ".git").glob("worktrees/*/jflow/7")
        pin = json.loads((folder / "release-compatibility.json").read_text())["jflow_config"]
        if isinstance(want, dict):
            assert got["config"] == want and Path(got["given"]).parent == folder and not got["given"].endswith("roster-config.json")
        else:
            path = {"file": str(file), "roster-config.json": str(folder / "roster-config.json"), None: None}[want]
            assert got["given"] == path and not (folder / RULE_FILE).exists()
        assert pin["path"] == (str(file) if "env" in given else str(folder / want) if "roster" in given else None)
        assert "env" not in given or pin["sha256"] == sha(json.dumps(given["env"]))
        if rule:
            assert got["checker"] not in (None, "anthropic") and " " not in got["checker"], got
        elif want is None:
            assert got["checker"] == "anthropic", got
        if isinstance(want, dict) and not answer:  # an older hq left no such file, and one that is there counts for nothing
            own = folder / RULE_FILE
            own.unlink() if name == "nothing" else own.write_text(OFF)


def test_hq_wake_hands_the_vendor_rule_over_too(tmp_path, monkeypatch, agent):  # B1
    w, _demo, _left = waking(tmp_path, monkeypatch, lambda demo: commit_on(demo, "main", {FILE: ON}))
    script = w.conductor.read_text()
    assert script.count("sleep_s = ") == 1
    w.conductor.write_text(script.replace("sleep_s = ", "import subprocess\nsubprocess.run([sys.executable, os.environ['STUB_HQ'], "
                                          "*json.loads(os.environ['STUB_VAULT'])], cwd=sys.argv[sys.argv.index('--repo') + 1], "
                                          "check=True)\nsleep_s = "))
    r = w.run("wake", "--force", "--json")
    assert r.returncode == 0, r.stdout + r.stderr
    [got] = agent()
    assert got["config"] == RULE and got["checker"] == "google", got


def test_a_chats_refusal_names_its_own_factory_and_comes_after_the_pins(chats, tmp_path, monkeypatch):  # B2
    """Two factories are served, and the chat goes on. A run whose pins are not in order says that first."""
    monkeypatch.setenv("STUB_ACP_REPLY", "Next is org/two#42.")
    test_web.link_strict_hq(chats, tmp_path, monkeypatch)
    edit(tmp_path / "hq-org" / "org.yml", factories=["org/inst", "org/two"])
    edit(hq.factories_file(), paths={"org/inst": str(chats.root), "org/two": str(chats.two)})
    git(chats.two, "init", "-q", "-b", "main")
    git(chats.two, "remote", "add", "origin", "https://github.com/org/two.git")
    edit(chats.two / "hq.yml", name="Second studio")
    seed_roster(chats.two)
    chats.start()
    [fid] = [f["id"] for f in chats.call("GET", "/api/state")[1]["factories"] if f["name"] == "Second studio"]
    cid = chats.call("POST", "/api/chats", {"text": "next?", "factory": fid})[1]["id"]
    [card] = test_web_chat.snapshots(chats.chat_events(cid, finished(1)))
    click = lambda: chats.call("POST", f"/api/chats/{cid}/start", {"card": card})  # noqa: E731 - clicked again below
    code, got = click()
    assert code == 403 and str(tmp_path) not in got["error"], got
    for words in ("requires a checker from another vendor", "org/two#42 in Queue, under the factory Second studio"):
        assert words in got["error"], got
    assert chats.call("POST", f"/api/chats/{cid}/messages", {"text": "and then?"})[0] == 202
    assert test_web_chat.snapshots(chats.chat_events(cid, finished(2)))[card]["state"] == "waiting"
    assert chats.call("GET", "/api/state")[0] == 200


def test_a_t3_chat_is_refused_as_well_and_a_changed_pin_says_so_first(bridge, tmp_path, monkeypatch):  # B2
    seed_roster(bridge.root)
    test_web.link_strict_hq(bridge, tmp_path, monkeypatch)
    edit(tmp_path / "hq-org" / "org.yml", zero_human_merge=True)  # else hq asks gh for the labels
    (tmp_path / "stub.py").write_text(test_web.STUB)
    r = hq_cmd("conduct", "org/demo#7", "--conductor", str(tmp_path / "stub.py"), cwd=bridge.root)
    assert r.returncode == 2, r.stderr
    stub = bridge.stub()
    bridge.start("--t3-url", stub.url)
    cid = bridge.call("POST", "/api/chats", {"text": "next?"})[1]["id"]
    [card] = test_web_chat.snapshots(bridge.chat_events(cid, finished(1)))
    click = lambda: bridge.call("POST", f"/api/chats/{cid}/start", {"card": card})  # noqa: E731 - clicked again below
    pin, = (bridge.checkout / ".git").glob("worktrees/*/jflow/7/roster-config.json")
    sent = lambda: [a for n, a in stub.calls if n in ("t3_thread_send", "t3_thread_launch")]  # noqa: E731 - read before and after
    before = sent()
    with text(pin, pin.read_text() + "\n"):
        code, got = click()
        assert code == 400 and "changed digest" in got["error"], got
    code, got = click()
    assert code == 403 and WAIT[0] in got["error"], got
    assert sent() == before and bridge.call("GET", "/api/state")[0] == 200
    assert bridge.call("POST", f"/api/chats/{cid}/messages", {"text": "and then?"})[0] == 202
    assert test_web_chat.snapshots(bridge.chat_events(cid, finished(2)))[card]["state"] == "waiting"
