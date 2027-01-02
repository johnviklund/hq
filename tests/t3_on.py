"""hq.py with T3 Code conversations switched on, for the tests that start the dormant integration as a process (#397)."""
import runpy
import sys
from pathlib import Path

HQ = str(Path(__file__).resolve().parent.parent / "cli" / "hq.py")
sys.path.insert(0, str(Path(HQ).parent))
from hq_web import t3  # noqa: E402 - found through the line above

t3.CONVERSATIONS = True
sys.argv[0] = HQ
runpy.run_path(HQ, run_name="__main__")
