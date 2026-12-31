"""The tests import the installed hq when there is one, else the checkout's cli/hq.py."""
import sys
from pathlib import Path

import pytest

try:
    import hq  # noqa: F401 - imported only to test whether an installed hq exists
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cli"))

# The seat the tests were written against. The factory's own roster.yml changes whenever someone swaps a model
# in hq web, so fixtures copy it with this build seat pinned instead of depending on the live choice.
BUILD_SEAT = {"role": "builder", "harness": "claude-code", "model": "claude-opus-5-5", "vendor": "anthropic",
              "effort": "medium", "fallback": {"harness": "antigravity", "model": "gemini-4-neon", "vendor": "google",
                                               "effort": "medium", "fallback": None}}


def copy_roster(src, dest):
    """Copy roster.yml from src to dest with seats.build pinned to BUILD_SEAT."""
    import yaml

    roster = yaml.safe_load(Path(src).read_text())
    roster["seats"]["build"] = {**BUILD_SEAT, "fallback": dict(BUILD_SEAT["fallback"])}
    Path(dest).write_text(yaml.safe_dump(roster, sort_keys=False))


def write_index(root, rows, repo_rows, skipped=0, **coverage):
    """Write .hq/scores.db from ready-made rows, as a `hq scores index` that just read every source would leave it.
    `coverage` overrides what it covers. Edit hq.yml or a local run after this and the index is outdated."""
    import hq
    from hq_engine import score_index

    now = coverage.get("started") or hq.utc_now()
    sources = [{**score_index.new_source("github"), "key": r["key"], "runs": sum(x["grp"] == r["key"] for x in rows)}
               for r in repo_rows]
    hq.scores_write(root, rows, repo_rows, skipped, coverage={
        "started": now, "inputs": score_index.local_inputs(hq, root)[0], "sources": sources, "codes": {},
        "subset": False, **coverage})
    score_index.write_status(root / ".hq", "ok", now, now)


@pytest.fixture(scope="session", autouse=True)
def _no_conductor_git_hooks():
    """Keep outer conductor hooks and CI destination env out of disposable test repos (including module-scoped templates)."""
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("GIT_CONFIG_PARAMETERS", raising=False)
        mp.delenv("GIT_CONFIG_COUNT", raising=False)
        mp.delenv("CONDUCTOR_STEP_COMMITS", raising=False)
        mp.delenv("GITHUB_ACTIONS", raising=False)
        mp.delenv("GITHUB_REPOSITORY", raising=False)
        yield


STUB_JFLOW = """import hashlib, json, sys
from pathlib import Path
argv = sys.argv[1:]
if argv[:1] == ["seat"]:
    print(json.dumps({"model": "stub-model", "vendor": "anthropic", "effort": "high", "fallback": None}))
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


@pytest.fixture(scope="session")
def stub_jflow_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("jflow-stub") / "jflow.py"
    path.write_text(STUB_JFLOW, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _no_host_config(monkeypatch, tmp_path_factory, stub_jflow_path):
    """Each test starts with an empty ~/.config/hq and local context: this machine's factories.yml, its HQ, its paths,
    any outer hq conduct vault run, and outer GitHub Actions CI env never reach a test. A test that sets
    XDG_CONFIG_HOME, GITHUB_ACTIONS, or GITHUB_REPOSITORY itself overrides this."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("config")))
    monkeypatch.setenv("CONDUCTOR_JFLOW", str(stub_jflow_path))
    monkeypatch.delenv("CONDUCTOR_CONFIG", raising=False)
    monkeypatch.delenv("HQ_JEV_URL", raising=False)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.delenv("HQ_ORG", raising=False)
    monkeypatch.delenv("HQ_VAULT_RUN", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
