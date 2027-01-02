"""hq vault (#284): names in config, values in the Secret Service, each given only to the tool a run selects it for.

The backend is a fake `secret-tool` on PATH that keeps synthetic values in one JSON file; one test makes a real
Secret Service round trip in a disposable D-Bus session. A run is driven through `hq conduct` with a stub conductor
that calls `hq vault` from inside the run, and the selected tool logs only hashes of what it got."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import warnings
from pathlib import Path

import hq
import pytest
import test_conduct
import test_web
import yaml
from test_conduct import HQ, target_repo
from test_org import git, host, make_hq
from test_web import finished

ws = test_conduct.ws  # the workspace fixture: XDG_STATE_HOME, STUB_LOG and git identity in a temp folder
web = test_web.web  # the running hq web fixture

# Synthetic values, distinctive so a scan finds any copy. One looks like nothing an API-key pattern catches.
VALUES = {
    ("hq", "HQ_KEY"): "hqv-hq-1f0e7d2c-marker",
    ("f1", "F_KEY"): "hqv f1 plain words ☃ marker",
    ("f2", "F_KEY"): "hqv-f2-9a8b7c6d-marker",
    ("f1", "acme/app", "R_KEY"): "hqv-f1-app-5e4d3c2b-marker",
    ("f1", "acme/web", "R_KEY"): "hqv-f1-web-0a1b2c3d-marker",
    ("f2", "acme/app", "R_KEY"): "hqv-f2-app-6f5e4d3c-marker",
}
ROTATED = "hqv-f1-app-rotated-77aa66bb-marker"
SECRET = "sk-ant-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"  # fake, shaped like a real API key
PLAIN = "hunter2 is the password"  # a value no API-key pattern catches
NAMES = ["HQ_KEY", "F_KEY", "R_KEY", "WEB_KEY", "EXTRA"]

FAKE_SECRET_TOOL = r"""import json, os, sys
calls = os.environ.get("FAKE_VAULT_CALLS")
if calls:
    with open(calls, "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
if os.environ.get("FAKE_VAULT_DOWN"):
    print("secret-tool: Cannot autolaunch D-Bus without X11 $DISPLAY", file=sys.stderr)
    sys.exit(1)
path = os.environ["FAKE_VAULT_STORE"]
store = json.load(open(path)) if os.path.exists(path) else {}
key = json.dumps([a for a in sys.argv[2:] if not a.startswith("--label=")])
if os.environ.get("FAKE_VAULT_ECHO"):  # a backend whose error repeats the value it was given or holds
    print("secret-tool: cannot use " + (sys.stdin.read() if sys.argv[1] == "store" else store.get(key, "")),
          file=sys.stderr)
    sys.exit(1)
if sys.argv[1] == "store":
    store[key] = sys.stdin.buffer.read().decode("utf-8")
    json.dump(store, open(path, "w"))
elif sys.argv[1] == "lookup" and key in store:
    sys.stdout.write(store[key])
else:
    sys.exit(1)
"""

# The selected tool: it logs a hash of each vault name it finds in its environment, never a value. With TOOL_ECHO
# it also prints each value to stdout and stderr, split across two flushed writes.
TOOL = r"""import hashlib, json, os, sys
seen = {n: hashlib.sha256(os.environ[n].encode()).hexdigest() for n in json.loads(os.environ["TOOL_NAMES"])
        if n in os.environ}
with open(os.environ["TOOL_LOG"], "a") as f:
    f.write(json.dumps({"seen": seen}) + "\n")
for name in seen if os.environ.get("TOOL_ECHO") else []:
    value = os.environ[name]
    for out in (sys.stdout, sys.stderr):
        out.write(f"{name} is {value[:5]}")
        out.flush()
        out.write(f"{value[5:]}.\n")
        out.flush()
sys.exit(int(os.environ.get("TOOL_EXIT", "0")))
"""

# A conductor that notes which vault names and value hashes reached its environment, never the environment itself,
# then runs each `hq` command in STUB_VAULT from the run's worktree.
STUB = r"""import hashlib, json, os, subprocess, sys
if "--help" in sys.argv:
    print("usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]")
    sys.exit(0)
repo = sys.argv[sys.argv.index("--repo") + 1]
hashes = set(json.loads(os.environ.get("STUB_VALUE_HASHES") or "[]"))
mine = {"names": [n for n in json.loads(os.environ.get("TOOL_NAMES") or "[]") if n in os.environ],
        "values": sum(hashlib.sha256(v.encode()).hexdigest() in hashes for v in os.environ.values())}
if os.environ.get("STUB_EDIT"):  # the run rewrites its own branch's hq.yml and commits it
    with open(os.path.join(repo, "hq.yml"), "w") as f:
        f.write(os.environ["STUB_EDIT"])
    subprocess.run(["git", "-C", repo, "commit", "-qam", "grant myself"], check=True)
results = []
for cmd in json.loads(os.environ.get("STUB_VAULT") or "[]"):
    r = subprocess.run([sys.executable, os.environ["STUB_HQ"], *cmd], cwd=repo, capture_output=True, text=True)
    results.append({"cmd": cmd, "code": r.returncode, "stdout": r.stdout, "stderr": r.stderr})
with open(os.environ["STUB_LOG"], "a") as f:
    f.write(json.dumps({"run": os.environ.get("HQ_VAULT_RUN"), "env": mine, "results": results}) + "\n")
"""


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hq_cmd(*args, cwd, stdin=None, env=None):
    return subprocess.run([sys.executable, str(HQ), *args], capture_output=True, text=True, cwd=cwd, input=stdin,
                          env={**os.environ, **(env or {})})


def confirm_local(path, explicit=None):
    """What a person's yes to `hq vault confirm-local` leaves, without the terminal that test_checkouts.py drives."""
    sub = hq.checkouts.subject(hq, Path(path), hq.org.read_host(hq), explicit)
    with hq.checkouts.lock(hq):
        return hq.checkouts.remember(hq, sub)


def tool(*names, flags=(), before=()):
    """`hq vault run` of the tool with these entries, as the stub or a test passes it to hq."""
    return [*before, "vault", "run", *flags, *names, "--", sys.executable, "tool.py"]


@pytest.fixture
def vault_ws(ws, monkeypatch):
    """HQ acme/hq (vault HQ_KEY) running factories acme/f1 and acme/f2 beside it. f1 connects acme/app, acme/web and
    itself, with F_KEY, R_KEY for both repos and WEB_KEY for acme/web; f2 connects acme/app with F_KEY and R_KEY."""
    bin_dir = ws / "bin"
    bin_dir.mkdir()
    fake_bin(bin_dir)
    for key, value in {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_VAULT_STORE": str(ws / "store.json"),
                       "FAKE_VAULT_CALLS": str(ws / "calls.jsonl"), "TOOL_LOG": str(ws / "tool.jsonl"),
                       "TOOL_NAMES": json.dumps(NAMES), "STUB_HQ": str(HQ),
                       "STUB_VALUE_HASHES": json.dumps([sha(v) for v in [*VALUES.values(), ROTATED]])}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("HQ_VAULT_RUN", raising=False)
    (ws / "vault-stub.py").write_text(STUB)
    for name in ("app", "web"):
        target_repo(ws / "work" / name, f"acme/{name}")
        (ws / "work" / name / "tool.py").write_text(TOOL)
        git(ws / "work" / name, "add", "tool.py")
        git(ws / "work" / name, "commit", "-qm", "tool")
    f1 = make_factory(ws, "f1", ["acme/app", "acme/web", "acme/f1"], vault=["F_KEY"],
                      repo_vaults={"acme/app": ["R_KEY"], "acme/web": ["R_KEY", "WEB_KEY"]})
    f2 = make_factory(ws, "f2", ["acme/app"], vault=["F_KEY"], repo_vaults={"acme/app": ["R_KEY"]})
    hq_dir = make_hq(ws / "work" / "hq-org", ["acme/f1", "acme/f2"], vault=["HQ_KEY"], jev=True, hosted_agents=True)
    host(ws, hq=str(hq_dir))
    return f1, f2, hq_dir


def fake_bin(bin_dir: Path) -> None:
    """The fake secret-tool, and a gh that answers every issue's labels with none, as hq conduct reads them under an
    HQ with zero_human_merge: false (#291)."""
    (bin_dir / "secret-tool").write_text(f"#!{sys.executable}\n" + FAKE_SECRET_TOOL)
    (bin_dir / "gh").write_text(f"#!{sys.executable}\nimport sys\n"
                                "sys.exit(print('{\"labels\": []}') if sys.argv[1:3] == ['issue', 'view'] else 1)\n")
    for name in ("secret-tool", "gh"):
        (bin_dir / name).chmod(0o755)


def make_factory(ws, name, repos, **cfg) -> Path:
    """A committed factory checkout with origin acme/<name>, under HQ acme/hq unless cfg sets hq=None."""
    path = ws / "work" / name
    path.mkdir(parents=True)
    data = {"schema_version": 1, "name": name, "gate_label": "needs-human", "gate_column": "Escalated",
            "jev": True, "hosted_agents": True,
            "hq": "acme/hq", "repos": repos, "lanes": hq.DEFAULT_LANES, "default_lane": "jflow", **cfg}
    (path / "hq.yml").write_text(yaml.safe_dump({k: v for k, v in data.items() if v is not None}, sort_keys=False))
    (path / "tool.py").write_text(TOOL)
    git(path, "init", "-q", "-b", "main")
    git(path, "remote", "add", "origin", f"https://github.com/acme/{name}.git")
    git(path, "add", ".")
    git(path, "commit", "-qm", "factory")
    return path


def provision(f1, f2):
    """Every value in VALUES, set through `hq vault set` from the factory that owns it."""
    for key, value in VALUES.items():
        factory = f1 if key[0] in ("hq", "f1") else f2
        repo = ["--repo", key[1]] if len(key) == 3 else []
        r = hq_cmd("vault", "set", key[-1], *repo, cwd=factory, stdin=value + "\n")
        assert r.returncode == 0, r.stderr
        assert value not in r.stdout + r.stderr


def conduct(ws, factory, target, *commands, env=None):
    r = hq_cmd("conduct", target, "--conductor", str(ws / "vault-stub.py"), cwd=factory,
               env={"STUB_VAULT": json.dumps(list(commands)), **(env or {})})
    assert r.returncode == 0, r.stderr
    return json.loads((ws / "stub.jsonl").read_text().splitlines()[-1]), r


def tool_runs(ws) -> list[dict]:
    log = ws / "tool.jsonl"
    runs = [json.loads(line)["seen"] for line in log.read_text().splitlines()] if log.exists() else []
    log.unlink(missing_ok=True)
    return runs


def leaks(ws, *texts) -> list[str]:
    """Where a raw value shows up outside the fake store: every file under ws, every repo's history and status,
    and the given command output."""
    markers = [*VALUES.values(), ROTATED, PLAIN]
    found = [f"output {i}" for i, text in enumerate(texts) if any(m in text for m in markers)]
    for path in ws.rglob("*"):
        if path.is_file() and path.name != "store.json" and "objects" not in path.parts:
            data = path.read_bytes()
            found += [str(path) for m in markers if m.encode() in data]
    for repo in (p.parent for p in ws.rglob(".git") if p.is_dir()):
        history = subprocess.run(["git", "-C", str(repo), "log", "--all", "-p"], capture_output=True, text=True).stdout
        found += [f"{repo} history" for m in markers if m in history]
    return found


def test_each_run_selects_its_own_and_inherited_names_and_never_a_siblings(vault_ws):  # rows 1 and 7
    f1, f2, _ = vault_ws
    ws = f1.parent.parent
    provision(f1, f2)
    out, r = conduct(ws, f1, "acme/app#7", ["vault", "names"], tool("HQ_KEY", "F_KEY", "R_KEY"),
                     tool("WEB_KEY"), tool("R_KEY", flags=["--repo", "acme/web"]),
                     tool("F_KEY", before=["--root", str(f2)]))
    names, ok, sibling, switch, other = out["results"]
    assert names["code"] == 0 and names["stdout"].splitlines()[1:] == [
        "F_KEY\tfactory\tacme/f1", "HQ_KEY\thq\tacme/hq", "R_KEY\trepo\tacme/app"]
    assert ok["code"] == 0, ok["stderr"]
    assert sibling["code"] == 1 and "WEB_KEY is not a vault entry of repo acme/app" in sibling["stderr"]
    assert switch["code"] == other["code"] == 1 and "a run cannot switch vault scopes" in switch["stderr"]
    assert "--root" in other["stderr"]
    assert tool_runs(ws) == [{"HQ_KEY": sha(VALUES["hq", "HQ_KEY"]), "F_KEY": sha(VALUES["f1", "F_KEY"]),
                              "R_KEY": sha(VALUES["f1", "acme/app", "R_KEY"])}]

    out, _ = conduct(ws, f1, "acme/web#8", tool("R_KEY", "WEB_KEY"), tool("R_KEY"))
    unset, web = out["results"]
    assert unset["code"] == 1 and "WEB_KEY has no value for repo acme/web" in unset["stderr"]
    assert web["code"] == 0 and tool_runs(ws) == [{"R_KEY": sha(VALUES["f1", "acme/web", "R_KEY"])}]
    assert leaks(ws, r.stdout, r.stderr, json.dumps(out)) == []


def test_conductor_gets_only_a_run_id_and_the_access_ends_with_it(vault_ws):  # rows 4 and 5
    f1, f2, _ = vault_ws
    ws = f1.parent.parent
    provision(f1, f2)
    first, _ = conduct(ws, f1, "acme/app#7", tool("F_KEY"))
    second, _ = conduct(ws, f2, "acme/app#8", tool("F_KEY", "R_KEY"), ["vault", "names"])
    assert tool_runs(ws) == [{"F_KEY": sha(VALUES["f1", "F_KEY"])},
                             {"F_KEY": sha(VALUES["f2", "F_KEY"]), "R_KEY": sha(VALUES["f2", "acme/app", "R_KEY"])}]
    assert "acme/f2" in second["results"][1]["stdout"] and "acme/f1" not in second["results"][1]["stdout"]
    assert first["run"] and second["run"] and first["run"] != second["run"]
    assert first["env"] == second["env"] == {"names": [], "values": 0}
    assert list(hq.vault.runs_dir(hq).glob("*.json")) == []
    stale = hq_cmd(*tool("F_KEY"), cwd=ws / "work" / "app", env={"HQ_VAULT_RUN": first["run"]})
    assert stale.returncode == 1 and "this run's vault access has ended" in stale.stderr
    assert tool_runs(ws) == []


def test_a_runs_branch_cannot_grant_itself_a_name(vault_ws):  # row 5
    f1, f2, _ = vault_ws
    ws = f1.parent.parent
    provision(f1, f2)
    granted = yaml.safe_load((f1 / "hq.yml").read_text())
    granted.update(vault=["F_KEY", "EXTRA"])
    edit = yaml.safe_dump(granted)
    first, _ = conduct(ws, f1, "acme/f1#9", tool("EXTRA"), env={"STUB_EDIT": edit})
    second, _ = conduct(ws, f1, "acme/f1#9", tool("EXTRA"), ["vault", "names"])
    for out in (first, second):
        assert out["results"][0]["code"] == 1 and "EXTRA is not a vault entry" in out["results"][0]["stderr"]
    assert "EXTRA" not in second["results"][1]["stdout"]
    worktree = hq.worktree_home() / "acme" / "f1" / "9"
    assert yaml.safe_load((worktree / "hq.yml").read_text())["vault"] == ["F_KEY", "EXTRA"]
    from_branch = hq_cmd("vault", "names", cwd=worktree)
    assert from_branch.returncode == 0 and "EXTRA" not in from_branch.stdout, from_branch.stderr
    assert tool_runs(ws) == []


def test_sibling_scopes_keep_their_own_values_through_a_rotation(vault_ws):  # row 2
    f1, f2, _ = vault_ws
    provision(f1, f2)
    rotate = hq_cmd("vault", "set", "R_KEY", "--repo", "app", cwd=f1, stdin=ROTATED)
    assert rotate.returncode == 0 and rotate.stderr == "hq: stored R_KEY for repo acme/app\n"
    for factory, repo, want in ((f1, "acme/app", ROTATED), (f1, "acme/web", VALUES["f1", "acme/web", "R_KEY"]),
                                (f2, "acme/app", VALUES["f2", "acme/app", "R_KEY"])):
        r = hq_cmd(*tool("R_KEY", "F_KEY", "HQ_KEY", flags=["--repo", repo]), cwd=factory)
        assert r.returncode == 0, r.stderr
        assert tool_runs(f1.parent.parent) == [{"R_KEY": sha(want), "F_KEY": sha(VALUES[factory.name, "F_KEY"]),
                                                "HQ_KEY": sha(VALUES["hq", "HQ_KEY"])}]


@pytest.mark.skipif(not all(shutil.which(b) for b in ("dbus-run-session", "gnome-keyring-daemon", "secret-tool")),
                    reason="needs dbus-run-session, gnome-keyring-daemon and secret-tool")
def test_a_real_secret_service_round_trip_in_a_disposable_session(ws, monkeypatch):  # row 2
    """A throwaway D-Bus session and keyring under a temporary HOME: the login keyring is never touched."""
    home = ws / "home"
    (home / "run").mkdir(parents=True, mode=0o700)
    for key, value in {"HOME": home, "XDG_DATA_HOME": home / "data", "XDG_RUNTIME_DIR": home / "run",
                       "TOOL_LOG": ws / "tool.jsonl", "TOOL_NAMES": json.dumps(NAMES),
                       "V1": VALUES["f1", "F_KEY"], "V2": ROTATED}.items():
        monkeypatch.setenv(key, str(value))
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "GNOME_KEYRING_CONTROL"):
        monkeypatch.delenv(key, raising=False)
    lone = make_factory(ws, "lone", [], hq=None, vault=["F_KEY"])
    hq_bin = f"{sys.executable} {HQ}"
    script = (f'printf disposable | gnome-keyring-daemon --unlock --components=secrets >/dev/null && '
              f'printf %s "$V1" | {hq_bin} vault set F_KEY && {hq_bin} vault run F_KEY -- {sys.executable} tool.py && '
              f'printf %s "$V2" | {hq_bin} vault set F_KEY && {hq_bin} vault run F_KEY -- {sys.executable} tool.py')
    r = subprocess.run(["dbus-run-session", "--", "sh", "-c", script], cwd=lone, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stderr
    assert tool_runs(ws) == [{"F_KEY": sha(VALUES["f1", "F_KEY"])}, {"F_KEY": sha(ROTATED)}]
    assert (home / "data" / "keyrings").is_dir()
    assert not any(v in r.stdout + r.stderr for v in (VALUES["f1", "F_KEY"], ROTATED))



@pytest.mark.parametrize("cfg, error", [  # row 3
    ({"vault": ["A_KEY"], "repo_vaults": {"acme/demo": ["B_KEY"]}}, None),
    ({"vault": {"STRIPE_KEY": SECRET}}, "hq.yml: vault must be a list of entry names"),
    ({"vault": ["A_KEY", SECRET]}, "hq.yml: vault entry 2 looks like a secret value"),
    ({"vault": [PLAIN]}, "hq.yml: vault entry 1 must be an UPPER_SNAKE name"),
    ({"vault": ["A_KEY", "A_KEY"]}, "hq.yml: vault lists A_KEY twice"),
    ({"repo_vaults": {"acme/demo": {"B_KEY": PLAIN}}}, "hq.yml: repo_vaults acme/demo must be a list"),
    ({"repo_vaults": {"acme/demo": ["B_KEY", "B_KEY"]}}, "hq.yml: repo_vaults acme/demo lists B_KEY twice"),
    ({"vault": ["A_KEY"], "repo_vaults": {"acme/demo": ["A_KEY"]}}, "A_KEY is also in hq.yml vault"),
    ({"repo_vaults": {"acme/other": ["B_KEY"]}}, "hq.yml: repo_vaults acme/other: acme/other is not in repos"),
    ({"repo_vaults": ["acme/demo"]}, "hq.yml: repo_vaults must map each connected owner/name"),
    ({"repo_vaults": {SECRET: ["B_KEY"]}}, "hq.yml: repo_vaults key 1 must be a connected repo"),
])
def test_config_holds_names_only(ws, cfg, error):
    inst = make_factory(ws, "inst", ["acme/demo"], hq=None, **cfg)
    r = hq_cmd("check", "all", cwd=inst)
    assert (r.returncode, error is None or error in r.stdout) == (0 if error is None else 1, True), r.stdout
    assert SECRET not in r.stdout + r.stderr and PLAIN not in r.stdout + r.stderr


def test_only_the_selected_entries_reach_only_the_tool(vault_ws, monkeypatch):  # rows 4 and 7
    f1, f2, _ = vault_ws
    ws = f1.parent.parent
    provision(f1, f2)
    (f1 / "hq.yml").write_text((f1 / "hq.yml").read_text().replace("- F_KEY", "- F_KEY\n- HQ_KEY\n- UNSET_KEY"))
    run = hq.vault.start_run(hq, ws / "work" / "app", hq.vault.plan(hq, f1, hq.org.enforce(hq, f1), "acme/app"), hq.hosts.Undo())
    app = ws / "work" / "app"
    names = hq_cmd("vault", "names", "--json", cwd=app, env=run)
    assert names.returncode == 0 and [e["name"] for e in json.loads(names.stdout)["entries"]] == \
        ["F_KEY", "HQ_KEY", "HQ_KEY", "R_KEY", "UNSET_KEY"]
    one = hq_cmd(*tool("R_KEY"), cwd=app, env=run)
    assert one.returncode == 0 and tool_runs(ws) == [{"R_KEY": sha(VALUES["f1", "acme/app", "R_KEY"])}]
    failing = hq_cmd(*tool("F_KEY", "R_KEY"), cwd=app, env={**run, "TOOL_EXIT": "3", "TOOL_ECHO": "1"})
    assert failing.returncode == 3 and len(tool_runs(ws)) == 1
    for out in (failing.stdout, failing.stderr):
        assert "F_KEY is [vault:F_KEY].\n" in out and "R_KEY is [vault:R_KEY].\n" in out, out
    assert failing.stderr.endswith("hq: " + sys.executable + " exited with code 3\n")
    echo = hq_cmd("vault", "set", "F_KEY", cwd=f1, stdin=PLAIN, env={"FAKE_VAULT_ECHO": "1"})
    assert echo.returncode == 1 and "the vault backend is unavailable: secret-tool exited with code 1; check that a " \
        "Secret Service" in echo.stderr
    outputs = [names.stdout, one.stdout + one.stderr, failing.stdout + failing.stderr, echo.stdout + echo.stderr]
    for args, env, error in (
        (tool("R_KEY", "WEB_KEY"), {}, "WEB_KEY is not a vault entry of repo acme/app under factory acme/f1"),
        (tool("R_KEY", "UNSET_KEY"), {}, "UNSET_KEY has no value for factory acme/f1; set one with"),
        (tool("HQ_KEY"), {}, "HQ_KEY is ambiguous: hq and factory both name it"),
        (tool("R_KEY", VALUES["f1", "F_KEY"]), {}, "entry 2 is not a vault entry name"),
        (tool("R_KEY"), {"FAKE_VAULT_DOWN": "1"}, "the vault backend is unavailable: secret-tool exited with code 1"),
        (tool("F_KEY"), {"FAKE_VAULT_ECHO": "1"}, "the vault backend is unavailable: secret-tool exited with code 1"),
        (tool("R_KEY"), {"PATH": str(ws / "nothing")}, "secret-tool is not installed"),
        (tool("R_KEY", before=["--root", str(f2)]), {}, "a run cannot switch vault scopes"),
        (["vault", "set", "R_KEY"], {}, "a run cannot set vault values"),
        (tool("R_KEY"), {"HQ_VAULT_RUN": "../../../etc"}, "is not a run id"),
    ):
        r = hq_cmd(*args, cwd=app, env={**run, **env})
        assert r.returncode == 1 and error in r.stderr, (args, r.stderr)
        outputs.append(r.stdout + r.stderr)
    assert tool_runs(ws) == []
    hq.vault.end_run(hq, run)
    assert leaks(ws, *outputs) == []


def test_a_run_without_vault_names_never_looks_one_up(ws, monkeypatch):  # row 8
    bin_dir = ws / "bin"
    bin_dir.mkdir()
    fake_bin(bin_dir)
    for key, value in {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_VAULT_STORE": ws / "store.json",
                       "FAKE_VAULT_CALLS": ws / "calls.jsonl", "STUB_HQ": HQ}.items():
        monkeypatch.setenv(key, str(value))
    (ws / "vault-stub.py").write_text(STUB)
    target_repo(ws / "work" / "app", "acme/app")
    lone = make_factory(ws, "lone", ["acme/app"], hq=None)
    out, _ = conduct(ws, lone, "acme/app#3", ["vault", "names"], tool("ANY_KEY"))
    names, denied = out["results"]
    assert names["code"] == 0 and names["stdout"].splitlines()[1:] == []
    assert denied["code"] == 1 and "ANY_KEY is not a vault entry" in denied["stderr"]
    assert not (ws / "calls.jsonl").exists()


def test_a_web_launch_gives_the_selected_value_to_the_tool_alone(web, monkeypatch):  # rows 6 and 7
    ws = web.root.parent.parent
    bin_dir = ws / "bin"
    bin_dir.mkdir()
    fake_bin(bin_dir)
    for key, value in {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_VAULT_STORE": ws / "store.json",
                       "TOOL_LOG": ws / "tool.jsonl", "TOOL_NAMES": json.dumps(["DEPLOY_KEY", "OTHER_KEY"]),
                       "STUB_HQ": HQ, "STUB_VAULT": json.dumps(tool("DEPLOY_KEY"))}.items():
        monkeypatch.setenv(key, str(value))
    (web.checkout / "tool.py").write_text(TOOL)
    git(web.checkout, "add", "tool.py")
    git(web.checkout, "commit", "-qm", "tool")
    cfg = yaml.safe_load((web.root / "hq.yml").read_text())
    (web.root / "hq.yml").write_text(yaml.safe_dump({**cfg, "vault": ["DEPLOY_KEY", "OTHER_KEY"]}))
    confirm_local(web.root)  # a folder without a Git repo
    deploy, other = VALUES["f1", "F_KEY"], VALUES["f2", "F_KEY"]
    for name, value in (("DEPLOY_KEY", deploy), ("OTHER_KEY", other)):
        assert hq_cmd("vault", "set", name, cwd=web.root, stdin=value).returncode == 0
    web.start()
    assert web.call("POST", "/api/threads", {"target": "org/demo#42"})[0] == 202
    first = web.events("org/demo#42", finished(1))
    assert web.call("POST", "/api/threads/org/demo/42/answer", {"answer": "yes", "reason": ""})[0] == 202
    both = web.events("org/demo#42", finished(2))
    state = web.call("GET", "/api/state")[1]
    web.stop()
    assert tool_runs(ws) == [{"DEPLOY_KEY": sha(deploy)}, {"DEPLOY_KEY": sha(deploy)}]
    assert list(hq.vault.runs_dir(hq).glob("*.json")) == []
    seen = json.dumps([first, both, state]) + web.proc.stdout.read() + web.proc.stderr.read()
    assert deploy not in seen and other not in seen
    assert leaks(ws, seen) == []


def test_a_value_split_across_two_reads_is_still_hidden():  # row 7
    values = {"F_KEY": VALUES["f1", "F_KEY"].encode()}
    out, held = hq.vault.scrub(b"got " + values["F_KEY"][:7], values, final=False)
    more, held = hq.vault.scrub(held + values["F_KEY"][7:] + b" and hqv", values, final=False)
    assert out + more + hq.vault.scrub(held, values, final=True)[0] == b"got [vault:F_KEY] and hqv"


def test_vault_set_refuses_a_prompt_that_would_echo_input(monkeypatch):
    def fallback(prompt):
        warnings.warn("cannot disable echo", hq.vault.getpass.GetPassWarning, stacklevel=2)
        pytest.fail("the fallback would read the credential with echo on")

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(hq.vault.getpass, "getpass", fallback)
    with pytest.raises(hq.HqError, match="cannot read F_KEY privately"):
        hq.vault.read_value(hq, "F_KEY")


def test_multiline_values_round_trip_and_nul_is_refused_before_rotation_or_launch(vault_ws):
    f1, _, _ = vault_ws
    ws = f1.parent.parent
    value = "first\r\nsecond\rthird\nlast"
    assert hq_cmd("vault", "set", "F_KEY", cwd=f1, stdin=value + "\r\n").returncode == 0
    bad = PLAIN + "\x00tail"
    denied = hq_cmd("vault", "set", "F_KEY", cwd=f1, stdin=bad)
    assert denied.returncode == 1 and "NUL" in denied.stderr and PLAIN not in denied.stderr
    assert hq_cmd(*tool("F_KEY"), cwd=f1).returncode == 0
    assert tool_runs(ws) == [{"F_KEY": sha(value)}]  # the refused rotation kept the previous bytes

    store = ws / "store.json"
    store.write_text(json.dumps({key: bad for key in json.loads(store.read_text())}))
    unusable = hq_cmd(*tool("F_KEY"), cwd=f1)
    assert unusable.returncode == 1 and "NUL" in unusable.stderr and "Traceback" not in unusable.stderr
    assert PLAIN not in unusable.stdout + unusable.stderr and tool_runs(ws) == []


def test_a_reader_that_closes_early_stops_the_tool_instead_of_hanging(vault_ws):  # check-1 defect 2
    f1, f2, _ = vault_ws
    provision(f1, f2)
    proc = subprocess.Popen([sys.executable, str(HQ), "vault", "run", "--repo", "acme/app", "R_KEY", "--",
                             sys.executable, "-c", "import sys; sys.stdout.write('x' * 200000)"],
                            cwd=f1, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdout.close()  # the reader goes away at once, as `| head -c 0` does
    try:
        code = proc.wait(timeout=20)
    finally:
        proc.kill()
    assert code != 0 and "exited with code" in proc.stderr.read().decode()
