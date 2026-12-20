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


@pytest.fixture(scope="session", autouse=True)
def _no_conductor_git_hooks():
    """Keep outer conductor hooks and CI destination env out of disposable test repos (including module-scoped templates)."""
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("GIT_CONFIG_PARAMETERS", raising=False)
        mp.delenv("CONDUCTOR_STEP_COMMITS", raising=False)
        mp.delenv("GITHUB_ACTIONS", raising=False)
        mp.delenv("GITHUB_REPOSITORY", raising=False)
        yield


@pytest.fixture(autouse=True)
def _no_host_config(monkeypatch, tmp_path_factory):
    """Each test starts with an empty ~/.config/hq and local context: this machine's factories.yml, its HQ, its paths,
    any outer hq conduct vault run, and outer GitHub Actions CI env never reach a test. A test that sets
    XDG_CONFIG_HOME, GITHUB_ACTIONS, or GITHUB_REPOSITORY itself overrides this."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("config")))
    monkeypatch.delenv("HQ_ORG", raising=False)
    monkeypatch.delenv("HQ_VAULT_RUN", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
