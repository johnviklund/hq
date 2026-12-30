"""Several HQs on one host (#357): `hq org list`, `register`, `update` and `unregister`, stable ids, who owns a factory,
and vault scopes that follow a confirmed move or remote change and nothing else."""
import json
import os
import re
import shutil
import subprocess
import sys

import hq
import pytest
import test_conduct
import yaml
from test_org import git, host, make_hq
from test_vault import TOOL, fake_bin, hq_cmd, sha

ws = test_conduct.ws  # the workspace fixture: git identity and XDG_STATE_HOME in a temp folder
SAFE = {"id", "name", "repo", "path", "default", "status", "reason", "factories"}
A_KEY, B_KEY = "hqv-org-a-marker", "hqv-org-b-marker"  # synthetic


@pytest.fixture
def box(ws, monkeypatch):
    """The workspace with a fake secret-tool, whose store and calls are files, and a tool that logs value hashes."""
    (ws / "bin").mkdir()
    fake_bin(ws / "bin")
    for key, value in {"PATH": f"{ws / 'bin'}{os.pathsep}{os.environ['PATH']}", "TOOL_LOG": str(ws / "tool.jsonl"),
                       "FAKE_VAULT_STORE": str(ws / "store.json"), "FAKE_VAULT_CALLS": str(ws / "calls.jsonl"),
                       "TOOL_NAMES": json.dumps(["HQ_KEY", "F_KEY", "R_KEY"])}.items():
        monkeypatch.setenv(key, value)
    for key in ("HQ_ORG", "HQ_VAULT_RUN", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(key, raising=False)
    return ws


def org_at(ws, folder, factories, repo=None, **org):
    """A committed HQ checkout, local-only unless `repo` names its GitHub remote."""
    path = make_hq(ws / "work" / folder, factories, **{"vault": ["HQ_KEY"], "name": folder, **org})
    git(path, "commit", "-q", "--amend", "-m", folder)  # a root commit of its own, even within one second
    git(path, "remote", "remove", "origin")
    if repo:
        git(path, "remote", "add", "origin", f"https://github.com/{repo}.git")
    return path


def studio(ws, folder, repo, name="Studio", **cfg):
    """A committed factory checkout beside the HQs, with no `hq:` in its hq.yml unless cfg gives one."""
    path = ws / "work" / folder
    path.mkdir(parents=True)
    data = {"schema_version": 1, "name": name, "gate_label": "needs-human", "gate_column": "Escalated",
            "repos": [repo], "lanes": hq.DEFAULT_LANES, "default_lane": "jflow", **cfg}
    (path / "hq.yml").write_text(yaml.safe_dump(data, sort_keys=False))
    (path / "tool.py").write_text(TOOL)
    git(path, "init", "-q", "-b", "main")
    git(path, "remote", "add", "origin", f"https://github.com/{repo}.git")
    git(path, "add", ".")
    git(path, "commit", "-qm", folder)
    return path


def cli(ws, *args, ok=True, **env):
    r = hq_cmd("org", *map(str, args), "--json", cwd=ws, env=env)
    out = json.loads(r.stdout)
    assert (r.returncode == 0) is out["ok"] is ok, r.stdout + r.stderr
    return out


def listing(ws, **env):
    return cli(ws, "list", **env)["organizations"]


def register(ws, path, *args):
    return cli(ws, "register", path, *args)["organization"]


def refused(ws, *args):
    """The refusal of an `hq org` command, which left factories.yml as it was."""
    file = hq.factories_file()
    before = file.read_bytes() if file.exists() else None
    out = cli(ws, *args, ok=False)
    assert (file.read_bytes() if file.exists() else None) == before and out["message"] and out["next_step"]
    return out


def vault_calls(ws):
    log = ws / "calls.jsonl"
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    log.unlink(missing_ok=True)
    return calls


def set_key(cwd, name, value, *args):
    r = hq_cmd("vault", "set", name, *args, cwd=cwd, stdin=value + "\n")
    assert r.returncode == 0, r.stderr


def seen(ws, cwd, *names, flags=()):
    """The value hashes the tool got through `hq vault run`."""
    r = hq_cmd("vault", "run", *flags, *names, "--", sys.executable, "tool.py", cwd=cwd)
    assert r.returncode == 0, r.stderr
    log = ws / "tool.jsonl"
    got = json.loads(log.read_text())["seen"]
    log.unlink()
    return got


def blocked(ws, cwd, *before, **env):
    """`hq vault run` and `hq vault set` both stop, without one secret-tool call or a byte of a value."""
    vault_calls(ws)
    for args, stdin in ((("run", "HQ_KEY", "--", sys.executable, "tool.py"), None), (("set", "HQ_KEY"), "stolen\n")):
        r = hq_cmd(*map(str, before), "vault", *args, cwd=cwd, stdin=stdin, env=env)
        assert r.returncode != 0 and A_KEY not in r.stdout + r.stderr
    assert vault_calls(ws) == [] and not (ws / "tool.jsonl").exists()
    assert "stolen" not in (ws / "store.json").read_text()


def write(data):
    hq.factories_file().write_text(yaml.safe_dump(data, sort_keys=False))


def config():
    return yaml.safe_load(hq.factories_file().read_text())


def test_the_inventory_lists_every_hq_and_factory_with_ids_that_never_move(box):  # row 1
    a = org_at(box, "hq-a", ["org-a/studio", "org-a/missing"])
    b = org_at(box, "hq-b", ["org-b/studio"], "org-b/hq")
    c = org_at(box, "hq-c", ["org-c/app"])
    studio(box, "studio-a", "org-a/studio")
    studio(box, "studio-b", "org-b/studio")
    host(box, hq=str(a))
    before = listing(box)
    kept = register(box, a, "--id", before[0]["id"], "--confirm-scope", str(a))
    assert kept["id"] == before[0]["id"] and kept["vault_scope"] == str(a)  # registering changes no id or scope
    register(box, b)
    gone = register(box, c)
    shutil.rmtree(c)

    first = listing(box)
    assert [o["default"] for o in first] == [True, False, False] and first[0]["factories"] == before[0]["factories"]
    assert all({*o} == SAFE | {"vault_scope"} for o in first)
    by_id = {o["id"]: o for o in first}
    assert (by_id[gone["id"]]["status"], by_id[gone["id"]]["reason"]) == ("unavailable", "missing_checkout")
    found = {f["repo"]: f for o in first for f in o["factories"]}
    assert (found["org-a/missing"]["status"], found["org-a/missing"]["path"]) == ("unavailable", None)
    assert found["org-a/studio"]["name"] == found["org-b/studio"]["name"] == "Studio"
    ids = [*by_id, *(f["id"] for f in found.values())]
    assert len({*ids}) == len(ids) == 6 and all(re.fullmatch(r"[\w-]+", i) for i in ids)

    write({**config(), "hqs": config()["hqs"][::-1]})
    data = yaml.safe_load((a / "org.yml").read_text())
    (a / "org.yml").write_text(yaml.safe_dump({**data, "factories": data["factories"][::-1]}))
    assert listing(box) == first


def test_registering_needs_a_commit_and_keeps_the_credentials_the_owner_confirms(box):  # row 2
    fresh = box / "work" / "fresh"
    assert hq.main(["org", "init", str(fresh), "--name", "fresh"]) == 0
    assert refused(box, "register", fresh)["reason"] == "no_commits"
    assert subprocess.run(["git", "-C", str(fresh), "log"], capture_output=True).returncode != 0
    git(fresh, "add", ".")
    git(fresh, "commit", "-qm", "hq")
    entry = register(box, fresh)
    assert re.fullmatch(r"hq-[0-9a-f]{32}", entry["vault_scope"]) and "repo" not in entry
    hq.factories_file().unlink()

    a = org_at(box, "hq-a", ["org-a/app"])
    app = studio(box, "app", "org-a/app", vault=["F_KEY"], repo_vaults={"org-a/app": ["R_KEY"]})
    host(box, hq=str(a))
    values = {"HQ_KEY": A_KEY, "F_KEY": "hqv-f-marker", "R_KEY": "hqv-r-marker"}
    for name, value in values.items():
        set_key(app, name, value, *(["--repo", "org-a/app"] if name == "R_KEY" else []))
    asked = refused(box, "register", a)
    assert asked["reason"] == "confirmation_required" and asked["vault_scope"] == str(a)
    assert refused(box, "register", a, "--id", "org-other", "--confirm-scope", a)["reason"] == "confirmation_mismatch"
    register(box, a, "--id", asked["id"], "--confirm-scope", asked["vault_scope"])
    assert seen(box, app, *values, flags=["--repo", "org-a/app"]) == {k: sha(v) for k, v in values.items()}


@pytest.fixture
def two(box):
    """Local-only HQs A and B, registered with no `hq:`, each running one factory, and a value of its own for each."""
    a, b = org_at(box, "hq-a", ["org-a/app"]), org_at(box, "hq-b", ["org-b/app"])
    app_a, app_b = studio(box, "app-a", "org-a/app"), studio(box, "app-b", "org-b/app")
    entry, other = register(box, a), register(box, b)
    set_key(app_a, "HQ_KEY", A_KEY)
    set_key(app_b, "HQ_KEY", B_KEY)
    return a, app_a, entry, app_b, other


def confirm(ws, entry, *args):
    return cli(ws, "update", entry["id"], *args, "--confirm-scope", entry["vault_scope"])["organization"]


def test_a_confirmed_move_and_remote_keep_the_id_and_the_credentials(box, two):  # row 2
    a, app, entry, app_b, _ = two
    ids = [(o["id"], [f["id"] for f in o["factories"]]) for o in listing(box)]
    moved = box / "work" / "elsewhere"
    a.rename(moved)
    blocked(box, app)
    assert refused(box, "update", entry["id"], "--path", moved)["reason"] == "confirmation_required"
    confirm(box, entry, "--path", moved)
    assert seen(box, app, "HQ_KEY") == {"HQ_KEY": sha(A_KEY)}

    for verb, name in (("add", "org-a/hq"), ("set-url", "org-a/hq-renamed")):
        git(moved, "remote", verb, "origin", f"https://github.com/{name}.git")
        assert refused(box, "update", entry["id"])["reason"] == "confirmation_required"
        blocked(box, app)
        assert confirm(box, entry)["repo"] == name
        assert seen(box, app, "HQ_KEY") == {"HQ_KEY": sha(A_KEY)}
    assert [(o["id"], [f["id"] for f in o["factories"]]) for o in listing(box)] == ids
    assert seen(box, app_b, "HQ_KEY") == {"HQ_KEY": sha(B_KEY)}


def test_another_hq_at_the_old_path_gets_nothing(box, two):  # row 3
    a, app, entry, *_ = two
    a.rename(box / "elsewhere")
    org_at(box, "hq-a", ["org-a/app"], vault=["HQ_KEY"], owners=["mallory"])
    assert next(o for o in listing(box) if o["id"] == entry["id"])["reason"] == "path_reused"
    blocked(box, app)
    blocked(box, app, "--hq", a)
    blocked(box, app, HQ_ORG=str(a))
    write({**config(), "hq": str(a)})
    blocked(box, app)


def test_a_retired_id_and_scope_come_back_only_to_the_same_hq(box, two):  # row 3
    a, app, entry, *_ = two
    write({**config(), "hq": str(a)})
    assert refused(box, "unregister", entry["id"])["reason"] == "is_default_hq"
    write({k: v for k, v in config().items() if k != "hq"})
    cli(box, "unregister", entry["id"])
    thief = org_at(box, "hq-thief", ["org-a/app"])
    for args in (["--id", entry["id"]], ["--id", entry["id"], "--confirm-scope", entry["vault_scope"]],
                 ["--confirm-scope", entry["vault_scope"]]):
        refused(box, "register", thief, *args)
    assert refused(box, "register", a, "--id", entry["id"])["reason"] == "id_retired"
    write({**config(), "hqs": [*config()["hqs"], {"id": "org-thief", "path": str(thief), "vault_scope":
                                                  entry["vault_scope"], "root_commit": hq.hosts.root_commit(thief)}]})
    blocked(box, app)  # a hand-written entry cannot claim it either
    write({**config(), "hqs": config()["hqs"][:-1]})
    register(box, a, "--id", entry["id"], "--confirm-scope", entry["vault_scope"])
    assert seen(box, app, "HQ_KEY") == {"HQ_KEY": sha(A_KEY)} and "retired_scopes" not in config()


def test_a_copy_a_claimed_remote_and_rewritten_history_get_nothing(box, two):  # row 3
    a, app, entry, app_b, other = two
    copy = box / "work" / "copy"
    subprocess.run(["cp", "-r", str(a), str(copy)], check=True)
    update = ["update", entry["id"], "--confirm-scope", entry["vault_scope"]]
    assert refused(box, *update, "--path", copy)["reason"] == "original_exists"
    blocked(box, app, "--hq", copy)
    shutil.rmtree(copy)

    git(a.parent / "hq-b", "remote", "add", "origin", "https://github.com/org-b/hq.git")
    confirm(box, other)
    git(a, "remote", "add", "origin", "https://github.com/org-b/hq.git")
    assert refused(box, *update)["reason"] == "repo_claimed"
    blocked(box, app)

    git(a, "remote", "set-url", "origin", "https://github.com/org-a/hq.git")
    git(a, "commit", "-q", "--amend", "-m", "rewritten")
    assert refused(box, *update)["reason"] == "root_changed"
    blocked(box, app)
    assert seen(box, app_b, "HQ_KEY") == {"HQ_KEY": sha(B_KEY)}


def test_an_unregistered_hq_cannot_use_a_claimed_scope(box):  # row 3
    a = org_at(box, "hq-a", ["org-a/app"], "org-a/hq")
    app = studio(box, "app", "org-a/app")
    register(box, a)
    set_key(app, "HQ_KEY", A_KEY)
    clone = org_at(box, "clone", ["org-a/app"], "org-a/hq")  # another history with the same remote, so the same scope
    blocked(box, app, "--hq", clone)
    write({**config(), "hq": str(clone)})
    blocked(box, app)


def test_conflicts_are_named_and_leave_healthy_hqs_working(box):  # row 4
    one = org_at(box, "hq-1", ["healthy/app"], "healthy/hq")
    strict = org_at(box, "hq-2", ["org2/f2"], jev=False)
    work = box / "work"
    app = studio(box, "app", "healthy/app", repos=["healthy/app", "healthy/repo"])
    test_conduct.target_repo(work / "repo", "healthy/repo")
    f2 = studio(box, "f2", "org2/f2", jev=True)
    shared = studio(box, "shared", "shared/studio", repos=["shared/studio", "shared/repo"])
    test_conduct.target_repo(work / "shared-repo", "shared/repo")
    host(box, hq=str(one))
    register(box, one, "--id", listing(box)[0]["id"], "--confirm-scope", "healthy/hq")
    register(box, strict)
    git(app, "worktree", "add", "-q", str(work / "app-wt"))

    def add(folder, path=None, **over):
        """A hand-written entry, as an owner's edit could leave it."""
        path = path or work / folder
        row = {"id": f"org-{folder}", "path": str(path), "root_commit": hq.hosts.root_commit(path),
               "vault_scope": f"scope-{folder}", "repo": hq.git_origin(path), **over}
        write({**config(), "hqs": [*config()["hqs"], {k: v for k, v in row.items() if v}]})

    for name in ("claims-1", "claims-2"):
        org_at(box, name, ["shared/studio"])
        add(name)
    links = org_at(box, "links", ["links/app"], "links/hq")
    (work / "link").symlink_to(links)
    git(links, "worktree", "add", "-q", str(work / "links-wt"))
    for name in ("links", "link", "links-wt"):
        add(name)
    twin = org_at(box, "twin", ["twin/app"], "twin/hq")
    subprocess.run(["git", "clone", "-q", str(twin), str(work / "twin-2")], check=True)
    git(work / "twin-2", "remote", "set-url", "origin", "https://github.com/twin/hq.git")
    for name in ("twin", "twin-2"):
        add(name)
    local = org_at(box, "local", ["local/app"])
    subprocess.run(["cp", "-r", str(local), str(work / "local-copy")], check=True)
    for name in ("local", "local-copy"):
        add(name)
    pinned = hq.hosts.root_commit(org_at(box, "rewritten", ["rewritten/app"], "rewritten/hq"))
    git(work / "rewritten", "commit", "-q", "--amend", "-m", "again")
    add("rewritten", root_commit=pinned)
    add("reused", app, root_commit=pinned, repo=None)

    found = {o["id"]: o for o in listing(box)}
    assert {k: v["reason"] for k, v in found.items() if k in {f"org-{n}" for n in (
        "links", "link", "links-wt", "twin", "twin-2", "local", "local-copy", "rewritten", "reused")}} == {
        "org-links": None, "org-link": "symlink_alias", "org-links-wt": "worktree_alias", "org-twin": "second_clone",
        "org-twin-2": "second_clone", "org-local": "copied_root", "org-local-copy": "copied_root",
        "org-rewritten": "root_changed", "org-reused": "path_reused"}
    assert [f["reason"] for i in ("org-claims-1", "org-claims-2") for f in found[i]["factories"]] == ["claimed_twice"] * 2
    assert [(f["path"], f["status"]) for o in found.values() if o["default"] for f in o["factories"]] == [(str(app), "ok")]

    ok = hq_cmd("context", "healthy/repo#1", cwd=app)
    assert ok.returncode == 0 and f"hq: {one}\n" in ok.stdout, ok.stderr
    twice = hq_cmd("context", "shared/repo#1", cwd=shared)
    assert twice.returncode != 0 and "more than one HQ" in twice.stderr
    rules = hq_cmd("check", "all", cwd=f2)
    assert rules.returncode != 0 and "jev: false" in rules.stdout + rules.stderr
    assert hq_cmd("--hq", str(one), "context", "org2/f2#1", cwd=f2).returncode != 0  # its own HQ's rules, no other's


def test_a_factory_nobody_lists_waits_for_a_missing_hq(box, two):  # approach point 4
    _, app, _, _, other = two
    alone = studio(box, "alone", "free/alone")
    assert hq_cmd("context", "free/alone#1", cwd=alone).returncode == 0
    shutil.rmtree(box / "work" / "hq-b")
    r = hq_cmd("context", "free/alone#1", cwd=alone)
    assert r.returncode != 0 and other["id"] in r.stderr
    assert hq_cmd("context", "org-a/app#1", cwd=app).returncode == 0
    cli(box, "unregister", other["id"])
    assert hq_cmd("context", "free/alone#1", cwd=alone).returncode == 0


@pytest.mark.parametrize("registered", [True, False])
def test_vault_set_checks_its_scope_again_after_the_value(box, monkeypatch, capsys, registered):  # #365 row 2
    a = org_at(box, "hq-a", ["org-a/app"])
    app = studio(box, "app-a", "org-a/app")
    if registered:
        register(box, a)
    else:
        host(box, hq=str(a))
    set_key(app, "HQ_KEY", A_KEY)
    vault_calls(box)
    before = (box / "store.json").read_text()

    def slow(h, name):
        git(a, "remote", "add", "origin", "https://github.com/synthetic/changed.git")
        return "stolen"

    monkeypatch.setattr(hq.vault, "read_value", slow)
    monkeypatch.chdir(app)
    with pytest.raises(SystemExit) as stopped:
        raise SystemExit(hq.main(["vault", "set", "HQ_KEY"]))
    err = capsys.readouterr().err
    assert stopped.value.code not in (0, None) and ("hq org update" if registered else "changed while") in err
    assert "stolen" not in err and vault_calls(box) == [] and (box / "store.json").read_text() == before


@pytest.mark.parametrize("kind", ["symlink", "worktree"])
def test_an_hq_known_only_by_an_alias_stops_its_factories(box, kind):  # #365 row 6
    a, b = org_at(box, "hq-a", ["org-a/app"]), org_at(box, "hq-b", ["org-b/studio"], jev=False)
    app = studio(box, "app-a", "org-a/app")
    ruled = studio(box, "studio-b", "org-b/studio", repos=["org-b/demo"], jev=True)
    alone = studio(box, "alone", "free/alone")
    test_conduct.target_repo(box / "work" / "demo", "org-b/demo")
    host(box, hq=str(a))
    entry, alias = register(box, b), box / "work" / "alias"
    if kind == "symlink":
        alias.symlink_to(b)
    else:
        git(b, "worktree", "add", "-q", str(alias))
    write({**config(), "hqs": [{**entry, "path": str(alias)}]})
    for args in (["context", "org-b/demo#1"], ["check", "all"]):
        r = hq_cmd(*args, cwd=ruled)
        assert r.returncode != 0 and entry["id"] in r.stdout + r.stderr and "hq: (none)" not in r.stdout
    assert hq_cmd("context", "org-a/app#1", cwd=app).returncode == 0

    write({**config(), "hqs": [entry, {**entry, "id": "org-alias", "path": str(alias)}]})
    for cwd, target in ((alone, "free/alone#1"), (app, "org-a/app#1")):
        r = hq_cmd("context", target, cwd=cwd)
        assert r.returncode == 0, r.stderr
    rules = hq_cmd("check", "all", cwd=ruled)
    assert rules.returncode != 0 and "jev: false" in rules.stdout + rules.stderr


@pytest.mark.parametrize("rows", [{}, "x", [1], [{"id": "a b", "path": "/x", "root_commit": "0" * 40, "vault_scope": "s"}],
                                  [{"id": "a", "path": "/x", "root_commit": "0" * 40}]])
def test_a_broken_registry_stops_with_its_reason(box, rows):
    host(box, hqs=rows)
    out = refused(box, "list")
    assert out["reason"] == "invalid_host" and "hqs" in out["message"]


def test_dreaming_covers_only_the_one_selected_hq(box):  # row 8
    log = box / "brain.log"
    (box / "brain.py").write_text("import os, sys\nopen(os.environ['BRAIN_LOG'], 'a').write(' '.join(sys.argv) + '\\n')\n")
    a, b = org_at(box, "hq-a", ["org-a/app"], "org-a/hq"), org_at(box, "hq-b", ["org-b/app"], "org-b/hq")
    for name in ("a", "b"):
        path = studio(box, f"app-{name}", f"org-{name}/app", name=f"app-{name}", brain="brain")
        (path / "brain" / "raw").mkdir(parents=True)
    host(box, hq=str(a))
    register(box, a, "--id", listing(box)[0]["id"], "--confirm-scope", "org-a/hq")
    register(box, b)
    dream = ["brain", "--brain-script", str(box / "brain.py"), "dream", "--all-factories", "--mock", "--dry-run"]
    r = hq_cmd(*dream, cwd=box, env={"BRAIN_LOG": str(log)})
    assert r.returncode == 0, r.stderr
    assert "app-a" in log.read_text() and "app-b" not in log.read_text() + r.stdout + r.stderr
    log.unlink()
    rest = {k: v for k, v in config().items() if k != "hq"}
    for data, why in ((rest, "no HQ is configured"), ({**rest, "hq": str(a), "factories": []}, "retired")):
        write(data)
        r = hq_cmd(*dream, cwd=box, env={"BRAIN_LOG": str(log)})
        assert r.returncode != 0 and why in r.stderr and not log.exists()


@pytest.mark.parametrize("kind", ["remote", "local", "standalone"])
def test_a_host_without_a_registry_keeps_its_scopes_and_its_file(box, kind):  # row 9
    app = studio(box, "app", "acme/app", vault=["F_KEY"], repos=["acme/app", "acme/demo"], jev=True, hosted_agents=True)
    test_conduct.target_repo(box / "work" / "demo", "acme/demo")
    flags, top = [], []
    file = host(box, chat_permissions="ask")
    if kind != "standalone":
        org = org_at(box, "hq", ["acme/app"], "acme/hq" if kind == "remote" else None, jev=True, hosted_agents=True)
        assert hq_cmd("org", "check", str(org), cwd=box).returncode == 0
        top = [("hq", "acme/hq" if kind == "remote" else str(org))]
        flags = ["--hq", str(org)] if kind == "local" else []
        if kind == "remote":
            file = host(box, hq=str(org), chat_permissions="ask")
    before = file.read_bytes()
    for args in (["context", "acme/demo#1"], ["check", "all"]):
        r = hq_cmd(*flags, *args, cwd=app)
        assert r.returncode == 0 and (f"hq: {org}" in r.stdout if top and args[0] == "context" else True), r.stderr
    levels = {"F_KEY": [*top, ("factory", "acme/app")], **({"HQ_KEY": top} if top else {})}
    for name, parts in levels.items():
        assert hq_cmd(*flags, "vault", "set", name, cwd=app, stdin=f"{name}-marker\n").returncode == 0
        assert ["scope", hq.vault.scope_key(parts)] == next(c for c in vault_calls(box) if c[0] == "store")[-4:-2]
    r = hq_cmd(*flags, "vault", "run", *levels, "--", sys.executable, "tool.py", cwd=app)
    assert r.returncode == 0, r.stderr
    assert json.loads((box / "tool.jsonl").read_text())["seen"] == {n: sha(f"{n}-marker") for n in levels}
    assert file.read_bytes() == before
