"""The tests import the installed hq when there is one, else the checkout's cli/hq.py."""
import sys
from pathlib import Path

try:
    import hq  # noqa: F401 - imported only to test whether an installed hq exists
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cli"))
