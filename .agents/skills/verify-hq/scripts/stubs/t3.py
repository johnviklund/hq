"""A local T3 Code MCP endpoint for `control up --t3`: the repo's own test stub (tests/t3_stub.py) as a process. It
prints its /mcp URL, logs every tools/call to $VERIFY_HQ_T3_LOG as [name, arguments] and runs until SIGTERM. With
$VERIFY_HQ_T3_OAUTH set it is also T3 Code's OAuth server and takes only the tokens it issued (`control up --t3-oauth`)."""
import json
import os
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "tests"))
from t3_stub import Stub


class Logged(list):
    def append(self, item):
        super().append(item)
        with open(os.environ["VERIFY_HQ_T3_LOG"], "a") as out:
            out.write(json.dumps(item) + "\n")


stub = Stub(os.environ.get("HQ_T3_TOKEN", ""), oauth=bool(os.environ.get("VERIFY_HQ_T3_OAUTH")))
stub.calls = Logged()
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
print(stub.url, flush=True)
signal.pause()
