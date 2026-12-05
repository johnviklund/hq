"""`hq check web`: hq web parity with the engine's config keys and CLI contracts, its allowlist, and drift since a
base revision (cli/web_parity.py)."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
HQ = Path(hq.__file__)
VIEWS = "web/src/components/views/"


def run(root, *args, what="web"):
    env = {k: v for k, v in os.environ.items() if k != "HQ_ROOT" and not k.startswith("GIT_")}
    return subprocess.run([sys.executable, str(HQ), "--root", str(root), "check", what, *args],
                          capture_output=True, text=True, env=env)


def edit(root: Path, rel: str, old: str, new: str, count: int = 1):
    path = root / rel
    text = path.read_text(encoding="utf-8")
    assert old in text, (rel, old)
    path.write_text(text.replace(old, new, count), encoding="utf-8")


@pytest.fixture
def engine(tmp_path):
    """The engine files hq check web reads, copied so a test can break them."""
    root = tmp_path / "hq"
    shutil.copytree(REPO / "cli", root / "cli", ignore=shutil.ignore_patterns("dist", "__pycache__", "hq_templates"))
    shutil.copytree(REPO / "web" / "src", root / "web" / "src")
    shutil.copyfile(REPO / "hq.yml", root / "hq.yml")
    return root


def test_repo_passes(tmp_path):
    result = run(REPO)
    assert result.returncode == 0 and result.stdout.strip() == "web check passed", result.stdout + result.stderr
    env = {k: v for k, v in os.environ.items() if k != "HQ_ROOT"}
    env["XDG_CONFIG_HOME"] = str(tmp_path)  # no factories.yml of this machine's
    result = subprocess.run([sys.executable, str(HQ), "--root", str(REPO), "check", "all"], capture_output=True,
                            text=True, env=env)
    assert result.returncode == 0 and result.stdout.strip().endswith("all check passed"), result.stdout


@pytest.mark.parametrize(("schema", "rel", "old", "new", "key"), [
    ("factories.yml", "cli/hq_web/chat.py", 'raw = data.get("chat_permissions")',
     'raw = data.get("chat_permissions") or data.get("zz_new")', "zz_new"),
    ("t3", "cli/hq_web/t3.py", 'KEYS = ("url",', 'KEYS = ("zz_new", "url",', "zz_new"),
    ("hq.yml", "cli/hq.py", 'if "people" in data:', 'if "zz_new" in data or "people" in data:', "zz_new"),
    ("lanes", "cli/hq.py", 'if "effort" in lane', 'if "zz_new" in lane or "effort" in lane', "zz_new"),
    ("roster.yml", "cli/hq.py", 'allowed = {"schema_version",', 'allowed = {"zz_new", "schema_version",', "zz_new"),
    ("seats", "cli/hq.py", 'allowed = {"harness",', 'allowed = {"zz_new", "harness",', "zz_new"),
    ("agents/*.yml", "cli/hq.py", 'if "skill" in data', 'if "zz_new" in data or "skill" in data', "zz_new"),
    ("harnesses/*.yml", "cli/hq.py", 'for key in ("name", "command", "pays_from")',
     'for key in ("name", "command", "pays_from", "zz_new")', "zz_new"),
    ("scores_tables", "cli/hq.py", '"footer": f"Median sessions', '"Zz new": ([], []),\n        "footer": f"Median sessions',
     "Zz new"),
    ("hq web flags", "cli/hq.py", 'sp.add_argument("--port",', 'sp.add_argument("--zz-new")\n    sp.add_argument("--port",',
     "--zz-new"),
])
def test_unlisted_key_fails(engine, schema, rel, old, new, key):
    edit(engine, rel, old, new)
    result = run(engine)
    assert result.returncode == 1 and f"{schema} key {key!r} is not handled" in result.stdout, result.stdout


@pytest.mark.parametrize(("page", "key", "schema"), [
    ("config-forms.tsx", "upstream_brains", "hq.yml"),
    ("global.tsx", "brains", "factories.yml"),
])
def test_web_page_must_handle_key(engine, page, key, schema):
    """cli/hq_web/ alone is not enough: the schema's web/src page must name the key too."""
    edit(engine, VIEWS + page, key, "removed", count=-1)
    result = run(engine)
    assert result.returncode == 1 and f"{schema} key {key!r} is not handled by {VIEWS}{page}" in result.stdout, \
        result.stdout


def test_live_drifts_are_deferred():
    entries = {(e["schema"], e["key"]): e for e in yaml.safe_load((REPO / "cli/web_parity.yml").read_text())["allow"]}
    for key in (("hq.yml", "people"), ("scores_tables", "Retrieval")):
        assert entries[key]["category"] == "deferred" and "PR #211" in entries[key]["reason"]  # not cut at a # comment


@pytest.mark.parametrize(("entry", "error"), [
    ({"schema": "hq.yml", "key": "people", "category": "deferred", "reason": " "},
     "hq.yml key 'people': reason must be non-empty text"),
    ({"schema": "hq.yml", "key": "no_such_key", "category": "deferred", "reason": "r"},
     "hq.yml key 'no_such_key' is stale: hq.yml no longer has it"),
    ({"schema": "hq.yml", "key": "upstream_brains", "category": "deferred", "reason": "r"},
     "hq.yml key 'upstream_brains' is stale: cli/hq_web/ and web/src/ both handle it"),
    ({"schema": "hq.yml", "key": "jev", "category": "later", "reason": "r"},
     "category must be permanent or deferred"),
])
def test_allowlist_entry_is_checked(engine, entry, error):
    path = engine / "cli/web_parity.yml"
    data = yaml.safe_load(path.read_text())
    data["allow"] = [e for e in data["allow"] if (e["schema"], e["key"]) != (entry["schema"], entry["key"])] + [entry]
    path.write_text(yaml.safe_dump(data))
    result = run(engine)
    assert result.returncode == 1 and error in result.stdout, result.stdout


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                    "-c", "core.hooksPath=/dev/null", *args], check=True, capture_output=True, env=env)


DEFERRED = "  - schema: hq.yml\n    key: zz_new\n    category: deferred\n    reason: Testing a new key.\n"


@pytest.mark.parametrize(("edits", "code", "names"), [
    ([("cli/hq.py", 'if "people" in data:', 'if "zz_new" in data or "people" in data:'),
      ("cli/web_parity.yml", "allow:\n", "allow:\n" + DEFERRED)],
     2, ["`hq.yml` key `zz_new` is deferred", "check_instance (hq.yml)", VIEWS + "config-forms.tsx"]),
    ([("cli/hq_web/views.py", "def scorecard(h, root: Path) -> dict:", "def scorecard(h, root: Path) -> dict:\n    pass")],
     2, ["`cli/hq_web/views.py` `scorecard` changed", VIEWS + "quality.tsx"]),
    ([("cli/hq_web/views.py", "def scorecard(h, root: Path) -> dict:", "def scorecard(h, root: Path) -> dict:\n    pass"),
      (VIEWS + "quality.tsx", "\n", "\n// follows scorecard\n")], 0, ["web check passed"]),
    ([("cli/hq_web/views.py", '"hours_spec_to_end", ', "")],  # a module-level contract scorecard returns
     2, ["`cli/hq_web/views.py` `RUN_FIELDS` changed", VIEWS + "quality.tsx"]),
    ([("cli/hq_web/views.py", "\n\n\ndef gate(", '\nRUN_FIELDS += ("retrieval",)\n\n\ndef gate(')],
     2, ["`cli/hq_web/views.py` `RUN_FIELDS` changed", VIEWS + "quality.tsx"]),
    ([("cli/hq_web/chat.py", '"auto-read", ', "")],  # read through validate_permissions, a helper
     2, ["`cli/hq_web/chat.py` `PERMISSION_MODES` changed", VIEWS + "global.tsx"]),
    ([("tests/x.py", "", "x = 1\n"), ("README.md", "", "more\n")], 0, ["web check passed"]),
])
def test_drift_since_base(engine, edits, code, names):
    (engine / "README.md").write_text("readme\n")
    (engine / "tests").mkdir()
    (engine / "tests/x.py").write_text("")
    git(engine, "init", "-q", "--object-format=sha1")
    git(engine, "add", "-A")
    git(engine, "commit", "-qm", "base")
    for rel, old, new in edits:
        edit(engine, rel, old, new) if old else (engine / rel).write_text(new)
    git(engine, "commit", "-qam", "change")
    result = run(engine, "--base", "HEAD~1")
    assert result.returncode == code, result.stdout + result.stderr
    assert all(n in result.stdout for n in names), result.stdout
    if code == 2:
        assert "After merge, tell an agent:\n```md\nFile a Backlog issue labelled `todo`" in result.stdout


def test_bad_base(engine):
    git(engine, "init", "-q", "--object-format=sha1")
    git(engine, "add", "-A")
    git(engine, "commit", "-qm", "base")
    result = run(engine, "--base", "nonexistent-ref-xyz")
    assert result.returncode == 1 and "'nonexistent-ref-xyz' is not a git revision" in result.stdout, result.stdout


def test_instance_repo_skips_web(tmp_path):
    dest = tmp_path / "factory"
    subprocess.run([sys.executable, str(HQ), "init", str(dest)], check=True, capture_output=True)
    assert run(dest, what="all").stdout.strip().endswith("all check passed")
    result = run(dest)
    assert result.returncode == 1 and "is not the hq engine source" in result.stdout and "Traceback" not in result.stderr
