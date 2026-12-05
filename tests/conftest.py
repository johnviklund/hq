"""The tests import the installed hq when there is one, else the checkout's cli/hq.py."""
import sys
from pathlib import Path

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
