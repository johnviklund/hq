"""What starts a run or a dream checks every settings file it uses first (#368). Conductor's own settings and jflow's
layers are read apart, so a good file never hides a broken one, and nothing is claimed, granted or recorded before. The
nightly dream names each factory that is not in order and dreams the others."""
import json
import os

import hq
import pytest
import test_hosts
import test_strict_reads
import test_wake
import test_web_chat
from conftest import STUB_JFLOW
from test_conduct import STUB, stub_calls, target_repo
from test_hosts import org_at, studio
from test_org import git, host
from test_strict_reads import edit, stops
from test_vault import hq_cmd
from test_web import finished
from test_web_chat import SEAT, seed_roster, snapshots

from hq_engine import session_scope

ws, box, cli = test_strict_reads.ws, test_hosts.box, test_strict_reads.cli
web, chats = test_web_chat.web, test_web_chat.chats
pytestmark = test_strict_reads.pytestmark


# ---------------------------------------------------------------- conduct, wake

OFF, TEXT = '{"different_vendors": false}', '{"different_vendors": "false"}'
TWICE, NAN = '{"schema_version": 1, "jev": {}, "jev": {}}', '{"schema_version": 1, "jev": {"act_above": NaN}}'
GOOD = '{"schema_version": 1, "jev": {"enabled": false}}'
# file, its text, a word of the refusal, HQ different_vendors, and what else is set beside it.
LAUNCHES = {
    "worktree, broken": ("worktree", "{broken", ".jflow/config.json cannot be used", False, {}),
    "worktree, a quoted rule": ("worktree", TEXT, "different_vendors must be true or false", False, {}),
    "worktree, a repeated key": ("worktree", TWICE, "repeats a key", False, {}),
    "worktree, seats of another type": ("worktree", '{"seats": []}', "seats must be a map", False, {}),
    "worktree, no map of a seat": ("worktree", '{"seats": {"build": "me"}}', "must be a map", False, {}),
    "worktree, null": ("worktree", "null", "must be a map", True, {}),
    "JFLOW_CONFIG, broken": ("JFLOW_CONFIG", "{broken", "inherited JFLOW_CONFIG cannot be used", False, {"--config": GOOD}),
    "JFLOW_CONFIG, a quoted rule": ("JFLOW_CONFIG", TEXT, "must be true or false", True, {"--config": GOOD}),
    "JFLOW_CONFIG, the rule off": ("JFLOW_CONFIG", OFF, "different_vendors: false, but HQ", True,
                                   {"--config": '{"schema_version": 1, "different_vendors": true}'}),
    "CONDUCTOR_CONFIG, a repeated key": ("CONDUCTOR_CONFIG", TWICE, "repeats a key", False, {}),
    "CONDUCTOR_CONFIG, NaN": ("CONDUCTOR_CONFIG", NAN, "NaN is not JSON", False, {}),
    "--config, broken": ("--config", "{broken", "conductor config file cannot be used", False, {"CONDUCTOR_CONFIG": GOOD}),
    "--config, the rule off": ("--config", '{"schema_version": 1, "different_vendors": false}',
                               "different_vendors: false, but HQ", True, {}),
    "--config, routes of another type": ("--config", '{"schema_version": 1, "routes": []}', "routes must be a map", False, {}),
    "conductor's own default": ("conductor", "{broken", "installed conductor config.json cannot be used", False, {}),
    "jflow's own default": ("jflow", '{"seats": 1}', "installed jflow config.json: seats must be a map", False, {}),
}


@pytest.fixture
def ready(box, monkeypatch):
    """HQ A's factory connecting org/demo, and a conductor and jflow installed as skills, each with a config.json."""
    a = org_at(box, "hq-a", ["org/inst"], "org/hq", jev=True, hosted_agents=True, different_vendors=False)
    inst = studio(box, "inst", "org/inst", "inst", repos=["org/demo"], jev=True, hosted_agents=True)
    demo = target_repo(box / "work" / "demo", "org/demo")
    host(box, hq=str(a))
    for skill, name, text in (("conductor", "conductor.py", STUB), ("jflow", "jflow.py", STUB_JFLOW)):
        (box / skill / "scripts").mkdir(parents=True)
        (box / skill / "scripts" / name).write_text(text)
        (box / skill / "config.json").write_text(json.dumps({"schema_version": 1}))
    monkeypatch.setenv("CONDUCTOR_JFLOW", str(box / "jflow" / "scripts" / "jflow.py"))

    def conduct(files):
        """`hq conduct` with each setting in `files` in its place."""
        flags, env = [], {}
        for place, text in files.items():
            file = {"worktree": demo / ".jflow" / "config.json", "conductor": box / "conductor" / "config.json",
                    "jflow": box / "jflow" / "config.json"}.get(place, box / f"{place.strip('-')}.json")
            file.parent.mkdir(exist_ok=True)
            file.write_text(text)
            if place == "worktree" and (box / "state/hq/worktrees/org/demo/1").exists():
                (box / "state/hq/worktrees/org/demo/1/.jflow").mkdir(exist_ok=True)
                (box / "state/hq/worktrees/org/demo/1/.jflow/config.json").write_text(text)
            elif place == "--config":
                flags = ["--config", str(file)]
            elif place.isupper():
                env[place] = str(file)
        return hq_cmd("conduct", "org/demo#1", "--conductor", str(box / "conductor" / "scripts" / "conductor.py"),
                      *flags, cwd=inst, env=env)

    def written():
        """Everything a launch leaves: grants, ceilings, run records and what the conductor saw."""
        places = [box / "state", *(demo / ".git").glob("worktrees/*/jflow")]
        return {str(p): p.read_bytes() for place in places for p in place.rglob("*")
                if p.is_file() and "worktrees/org" not in str(p) and "jflow-locks" not in str(p)}, len(stub_calls(box))
    return a, conduct, written


@pytest.mark.parametrize("name", LAUNCHES)
def test_a_launch_stops_on_each_settings_file_it_uses(ready, name):  # row 3
    a, conduct, written = ready
    place, text, word, rule, beside = LAUNCHES[name]
    edit(a / "org.yml", different_vendors=rule)
    before = written()
    r = conduct({place: text, **beside})
    stops(r, word)
    assert written() == before


# JFLOW_CONFIG of the shell that resumes a run. It counts for no run that was started without one, and a run that was
# started with one keeps it unchanged.
RESUMES = {"JFLOW_CONFIG, broken, not the run's": "{broken", "JFLOW_CONFIG, a repeated key, not the run's": TWICE,
           "JFLOW_CONFIG, the rule off, not the run's": OFF, "JFLOW_CONFIG, the run's, changed": GOOD}


@pytest.mark.parametrize("name", ["worktree, broken", "worktree, a quoted rule", *RESUMES,
                                  "CONDUCTOR_CONFIG, NaN", "conductor's own default"])
def test_a_resumed_run_checks_them_again(ready, monkeypatch, box, name):  # row 3
    a, conduct, written = ready
    monkeypatch.setenv("STUB_EXIT", "2")
    if name in RESUMES:
        edit(a / "org.yml", different_vendors=True)
        pinned = not name.endswith("not the run's")
        assert conduct({"--config": GOOD, **({"JFLOW_CONFIG": '{"schema_version": 1}'} if pinned else {})}).returncode == 2
        [record] = (box / "work/demo/.git").glob("worktrees/*/jflow/1/release-compatibility.json")
        assert (json.loads(record.read_text())["jflow_config"]["path"] is not None) == pinned
        before = written()
        r = conduct({"--config": GOOD, "JFLOW_CONFIG": RESUMES[name]})
        if pinned:
            stops(r, "changed digest")
            assert written() == before
        else:  # the stub conductor's own exit
            assert (r.returncode, len(stub_calls(box))) == (2, 2), r.stderr
            assert stub_calls(box)[-1]["config"] == {"schema_version": 1, "different_vendors": True}  # hq's own, not the shell's
            assert str(box) + "/JFLOW_CONFIG.json" != stub_calls(box)[-1]["jflow_config"]
            assert json.loads(record.read_text())["jflow_config"] == {"path": None, "sha256": None}
        return
    assert conduct({}).returncode == 2
    before = written()
    place, text, word, _rule, beside = LAUNCHES[name]
    stops(conduct({place: text, **beside}), word)
    assert written() == before


def test_a_launch_needs_the_file_its_environment_names(ready, monkeypatch, box):  # row 3
    _a, conduct, written = ready
    before = written()
    for name, word in (("JFLOW_CONFIG", "it is missing"), ("CONDUCTOR_CONFIG", "conductor config override file cannot be read")):
        with monkeypatch.context() as m:
            m.setenv(name, str(box / "gone.json"))
            stops(conduct({}), word)
    assert written() == before


def test_a_broken_file_on_the_runs_branch_stops_it_before_anything_is_written(ready, box):  # row 3
    """The checkout holds a good edit of the file, but the run's worktree gets the committed one."""
    _a, conduct, written = ready
    seed_roster(box / "work" / "inst")  # from which hq writes the run a jflow config of its own
    demo = box / "work" / "demo"
    (demo / ".jflow").mkdir()
    (demo / ".jflow" / "config.json").write_text(TWICE)
    git(demo, "add", ".")
    git(demo, "commit", "-qm", "config")
    stops(conduct({"worktree": "{}"}), ".jflow/config.json cannot be used")
    assert [p.name for p in (demo / ".git").glob("worktrees/1/jflow/*/*")] == [] and written()[1] == 0


def test_the_preflight_names_each_side_that_turns_the_vendor_rule_off(ready, box, monkeypatch):  # row 3
    a, _conduct, _written = ready
    edit(a / "org.yml", different_vendors=True)
    (box / "off.json").write_text('{"schema_version": 1, "different_vendors": false}')
    (box / "on.json").write_text('{"schema_version": 1, "different_vendors": true}')
    for jflow, conductor, want in (("off", "on", ["inherited JFLOW_CONFIG"]), ("on", "off", ["conductor config file"]),
                                   ("off", "off", ["conductor config file", "inherited JFLOW_CONFIG"]), ("on", "on", [])):
        monkeypatch.setenv("JFLOW_CONFIG", str(box / f"{jflow}.json"))
        ev = hq.policy.evaluate_launch(hq, box / "work" / "inst", repo="org/demo", number=1, checkout=box / "work" / "demo",
                                       explicit_config=str(box / f"{conductor}.json"),
                                       explicit_conductor=str(box / "conductor" / "scripts" / "conductor.py"))
        assert [d["reason"].split(":")[0] for d in ev["denials"] if "but HQ" in d["reason"]] == want


WEB_FILES = {"CONDUCTOR_CONFIG": "conductor config file", "JFLOW_CONFIG": "inherited JFLOW_CONFIG",
             "worktree": ".jflow/config.json"}


@pytest.mark.parametrize("name", WEB_FILES)
def test_hq_web_checks_a_launch_at_start_answer_and_chat_start(chats, tmp_path, monkeypatch, name):  # row 3
    (chats.root / "roster.yml").unlink()  # with one, hq gives jflow a file of its own and never reads JFLOW_CONFIG
    (chats.root / ".jflow").mkdir()
    (chats.root / ".jflow" / "config.json").write_text(json.dumps({"seats": SEAT["seats"]}))
    monkeypatch.setenv("STUB_ACP_REPLY", "Next is org/demo#12.")
    if name != "worktree":
        (tmp_path / "set.json").write_text('{"schema_version": 1}')
        monkeypatch.setenv(name, str(tmp_path / "set.json"))
    chats.start()
    assert chats.call("POST", "/api/threads", {"target": "org/demo#7"})[0] == 202
    chats.events("org/demo#7", finished(1))
    cid = chats.call("POST", "/api/chats", {"text": "next?"})[1]["id"]
    [card] = snapshots(chats.chat_events(cid, finished(1)))
    trees = tmp_path / "state" / "hq" / "worktrees" / "org" / "demo"

    def left():
        logs = sorted((chats.checkout / ".git").glob("worktrees/*/jflow/*/*.jsonl"))
        return [p.read_bytes() for p in logs], sorted(p.name for p in trees.iterdir()), \
            sum(x.get("method") == "session/prompt" for x in chats.acp())

    files = [chats.checkout / ".jflow" / "config.json", trees / "7" / ".jflow" / "config.json"] if name == "worktree" \
        else [tmp_path / "set.json"]
    good = [f.read_text() if f.exists() else None for f in files]
    before = left()
    for file in files:
        file.parent.mkdir(exist_ok=True)
        file.write_text(TWICE)
    for path, body in (("/api/threads", {"target": "org/demo#8"}), ("/api/threads/org/demo/7/answer", {"answer": "yes"}),
                       (f"/api/chats/{cid}/start", {"card": card})):
        code, got = chats.call("POST", path, body)
        if name == "JFLOW_CONFIG" and path.endswith("answer"):  # a run keeps the very file it started with
            assert code == 400 and "pinned jflow_config changed" in got["error"], got
        else:
            assert code == 403 and WEB_FILES[name] in got["error"] and "repeats a key" in got["error"], (path, code, got)
    assert left() == before
    for file, text in zip(files, good):
        file.unlink() if text is None else file.write_text(text)
    assert chats.call("POST", "/api/threads/org/demo/7/answer", {"answer": "yes"})[0] == 202


def test_good_and_unused_settings_start_the_run(ready, box):  # row 3
    """A flag still wins over the environment, whose file is then never read. Blank files hold no setting."""
    a, conduct, _written = ready
    edit(a / "org.yml", different_vendors=True)
    for n, files in enumerate(({"--config": GOOD, "JFLOW_CONFIG": '{"different_vendors": true}', "worktree": OFF},
                               {"--config": GOOD, "CONDUCTOR_CONFIG": "{broken", "worktree": ""},
                               {"CONDUCTOR_CONFIG": GOOD, "worktree": "{}", "conductor": "", "jflow": "{}"}), 1):
        r = conduct(files)
        assert r.returncode == 0 and len(stub_calls(box)) == n, r.stderr


@pytest.mark.parametrize("where", ["target", "CONDUCTOR_CONFIG", "JFLOW_CONFIG"])
def test_wake_checks_a_launch_before_it_claims_the_issue(tmp_path, where):  # row 3
    w = test_wake.WakeEnv(tmp_path, ["org/demo"])
    st = w.read_gh_state()
    st["repos"]["org/demo"].update(issues=[test_wake.make_issue(10, "Ready", ["ready-for-agent"])],
                                   comments=test_wake.make_spec_comments(100, "org/demo", 10))
    w.write_gh_state(st)
    file = w.checkouts["org/demo"] / ".jflow" / "config.json" if where == "target" else tmp_path / "broken.json"
    file.parent.mkdir(exist_ok=True)
    file.write_text(TWICE)
    r = w.run("wake", "--force", "--json", extra_env={} if where == "target" else {where: str(file)})
    assert r.returncode != 0 and "repeats a key" in r.stderr and "Traceback" not in r.stderr, r.stderr
    claims = [x for x in w.read_gh_state().get("writes", []) if "/issues/10/" in x["path"]]
    assert claims == [] and w.conductor_calls() == []  # only the heartbeat issue was written


# ---------------------------------------------------------------- hq brain dream --all-factories

DREAM_STUB = """import json, os, sys
a = sys.argv[1:]
state = a[a.index("--state") + 1] if "--state" in a else None
with open(os.environ["BRAIN_LOG"], "a") as f:
    f.write(json.dumps({"root": a[a.index("--root") + 1], "cmd": a[2], "state": state}) + "\\n")
if a[2] == "dream" and "--dry-run" not in a:
    with open(state, "a") as f:
        f.write("dreamt\\n")
"""


def relink(make):
    def change(bad):
        (bad / "hq.yml").unlink()
        make(bad / "hq.yml")
    return change


# What breaks the factory listed first, and a word of why. "mapped" also names it under `paths:`.
DREAMS = {
    "missing checkout": (lambda bad: bad.rename(bad.parent.parent / "gone"), "no local checkout"),
    "missing hq.yml": (lambda bad: (bad / "hq.yml").unlink(), "no hq.yml found"),
    "mapped, a dangling checkout": (lambda bad: (bad.rename(bad.parent.parent / "gone"), bad.symlink_to("nowhere")),
                                    "no local checkout"),
    "mapped, git cannot read it": (lambda bad: (bad / ".git" / "HEAD").unlink(), "git cannot read the repo"),
    "malformed": (lambda bad: (bad / "hq.yml").write_text("repos: ["), "hq.yml: cannot read"),
    "an impossible date": (lambda bad: (bad / "hq.yml").write_text("name: 2026-02-31\n"), "2026-02-31"),
    "a repeated key": (lambda bad: (bad / "hq.yml").write_text("brain: a\nbrain: b\n"), "repeats a key"),
    "locked": (lambda bad: (bad / "hq.yml").chmod(0), "Permission denied"),
    "dangling": (relink(lambda f: f.symlink_to("gone")), "symlink to a missing file"),
    "a folder": (relink(lambda f: f.mkdir()), "not a regular file"),
    "a pipe": (relink(os.mkfifo), "not a regular file"),
    "a rule of another type": (lambda bad: edit(bad / "hq.yml", jev="yes"), "jev must be true or false"),
    "a dream of another type": (lambda bad: edit(bad / "hq.yml", dream=[]), "dream"),
    "an HQ rule broken": (lambda bad: (bad / "roster.yml").write_text("different_vendors: false\n"), "different_vendors: false"),
    "a vendor file broken": (lambda bad: (bad / "roster.yml").write_text("different_vendors: ["), "roster.yml"),
    "a map of checkouts broken": (lambda bad: ((bad / ".hq").mkdir(), (bad / ".hq" / "repos.yml").write_text("a: [")),
                                  "repos.yml"),
}


@pytest.fixture
def nightly(box, cli, monkeypatch):
    """HQ A listing org/bad, then org/inst, each with a brain and a bookmark, and a brain.py that logs its calls."""
    a = org_at(box, "hq-a", ["org/bad", "org/inst"], "org/hq", hosted_agents=True, different_vendors=True)
    roots = [studio(box, n, f"org/{n}", n, repos=["org/demo"], brain="brain", hosted_agents=True) for n in ("bad", "inst")]
    target_repo(box / "work" / "demo", "org/demo")
    for root in roots:
        (root / "brain" / "raw").mkdir(parents=True)
    host(box, hq=str(a))
    (box / "brain.py").write_text(DREAM_STUB)
    monkeypatch.setenv("BRAIN_LOG", str(box / "brain.log"))
    marks = [hq.dream_state_path(root) for root in roots]

    def dream(*mode):
        for mark in marks:
            mark.write_text("seeded\n")
        (box / "brain.log").write_text("")
        r = cli(box, "brain", "--brain-script", str(box / "brain.py"), "dream", "--all-factories", *mode)
        calls = [json.loads(line) for line in (box / "brain.log").read_text().splitlines()]
        return r, [c for c in calls if c["cmd"] == "dream"], calls, [m.read_text() for m in marks]
    return a, roots, dream


MODES = {"dry run": ("--mock", "--dry-run"), "writing": ()}


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("name", DREAMS)
def test_a_broken_factory_never_stops_the_others_dreams(nightly, name, mode):  # row 5
    a, (bad, inst), dream = nightly
    if name.startswith("mapped"):
        host(None, hq=str(a), paths={"org/bad": str(bad)})
    r, dreamt, _calls, marks = dream(*MODES[mode])
    moved = "seeded\n" + ("dreamt\n" if mode == "writing" else "")
    assert r.returncode == 0 and len(dreamt) == 2 and marks == [moved, moved], r.stderr
    change, word = DREAMS[name]
    change(bad)
    r, dreamt, calls, marks = dream(*MODES[mode])
    stops(r, "org/bad", word)
    assert [c["root"] for c in dreamt] == [str(inst / "brain")] and marks == ["seeded\n", moved]
    assert not [c for c in calls if c["root"].startswith(str(bad))] and "no brain configured" not in r.stderr


@pytest.mark.parametrize("fault", ["an impossible date", "locked", "a folder", "folder locked", "mapped to a loop"])
def test_a_broken_factory_never_stops_the_brains_own_look_at_the_others(nightly, fault):  # row 5
    """brain.py itself reads each factory's hq.yml, to tell whose a session is. The stub above does not."""
    a, (bad, inst), _dream = nightly
    if fault == "mapped to a loop":
        host(None, hq=str(a), paths={"org/bad": str(bad)})
        bad.rename(bad.parent.parent / "gone")
        bad.symlink_to(bad)
    elif fault == "folder locked":
        bad.chmod(0)
    else:
        DREAMS[fault][0](bad)
    registry = session_scope.ScopeRegistry()
    try:
        registry.register_host_org()
    finally:
        if fault == "folder locked":
            bad.chmod(0o755)
    assert {o.factory for o in registry.owners if o.checkout == inst} == {"org/inst"}
    assert not [o for o in registry.owners if o.factory == "org/bad"]


def test_only_a_valid_factory_without_a_brain_is_skipped_and_a_broken_org_stops_all(nightly):  # row 5
    a, (bad, inst), dream = nightly
    edit(bad / "hq.yml", brain=None)
    r, dreamt, _calls, _marks = dream()
    assert r.returncode == 0 and "skipping bad" in r.stderr and [c["root"] for c in dreamt] == [str(inst / "brain")]
    edit(bad / "hq.yml", brain="brain", hosted_agents=False)  # denies only a dream that would call a model
    r, dreamt, _calls, _marks = dream()
    stops(r, "org/bad", "policy denied (hosted_agents)")
    assert [c["root"] for c in dreamt] == [str(inst / "brain")]
    assert len(dream("--mock", "--dry-run")[1]) == 2
    (a / "org.yml").write_text("factories: [")
    for mode in MODES.values():
        r, _dreamt, calls, marks = dream(*mode)
        stops(r, "org.yml: cannot read")
        assert calls == [] and marks == ["seeded\n"] * 2
