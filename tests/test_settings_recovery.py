"""One settings layer, and what each reader does with a fault and after its repair (#368). The six suites this one adds to
stay as they were: test_strict_reads.py, test_strict_launch.py, test_web_stop.py, test_hosts_web.py, test_web_chat.py and
test_web_config.py. Every case holds on Python 3.9 and 3.14."""
import base64
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time

import hq
import pytest
import test_hosts_web
import test_review_state
import test_strict_launch
import test_strict_reads
import test_wake
import test_web_chat
import test_web_config
import test_web_stop
import yaml
from test_conduct import stub_calls, target_repo
from test_hosts import A_KEY, org_at, register, seen, set_key, studio, vault_calls
from test_org import git, host
from test_strict_launch import GOOD
from test_strict_reads import NEW, RUN_KEY, edit, locked, loose, ref, start_web, stops
from test_vault import hq_cmd, sha
from test_web import finished, wait_until
from test_web_stop import CONFIG, OTHERS, REGISTRY, ask, both, changed, gone, text

from hq_engine import session_scope

ws, box = test_strict_reads.ws, test_strict_reads.box
org_a, cli, keyed = test_strict_reads.org_a, test_strict_reads.cli, test_strict_reads.keyed
ready, nightly = test_strict_launch.ready, test_strict_launch.nightly
web, chats, hosted, two_hqs = test_web_chat.web, test_web_chat.chats, test_hosts_web.hosted, test_web_stop.two_hqs
fac = test_web_config.fac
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
    monkeypatch.setattr(hq.privacy, "classify_flow", lambda *_: "allowed")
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
        run = lambda *args: hq_cmd("conduct", "org/demo#1", *script, *flags, *args, cwd=box / "work" / "inst", env=env)  # noqa: E731
        stops(run(), "conductor config")
        r = run("--dry-run", "--json")
        assert r.returncode and json.loads(r.stdout)["allowed"] is False and "Traceback" not in r.stderr, r.stdout + r.stderr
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
sys.addaudithook(lambda event, args: OPENED.append(str(args[0])) if WATCH[0] and event in ("open", "os.listdir", "os.scandir")
                 else None)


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
    left = lambda: ([p.read_bytes() for p in sorted((chats.checkout / ".git").glob("worktrees/*/jflow/*/*.jsonl"))],  # noqa: E731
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
