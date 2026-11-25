"""Run the kanban-queue CLI checks and reproduce board preview failures."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import yaml


ROOT = Path(__file__).resolve().parents[2]
HQ = [sys.executable, str(ROOT / "cli" / "hq.py")]
CASES = {
    "1": (
        ("",),
        ("ready-for-agent",),
        ("in-progress",),
        ("", "--pr", "--draft"),
        ("", "--pr"),
        ("needs-human",),
        ("", "--closed"),
    ),
    "2": (
        ("status:todo",),
        ("status:doing",),
        ("status:review",),
        ("status:blocked",),
        ("needs-human,status:doing",),
        ("status:blocked,ready-for-agent",),
        ("status:review,in-progress",),
        ("needs-human", "--closed"),
    ),
}


def status(*args, cwd="/tmp"):
    command = [*HQ, "board", "--labels", *args]
    return json.loads(subprocess.check_output(command, cwd=cwd, text=True))["Status"]


def check_workflows():
    for directory in (ROOT, ROOT / "templates/business-repo"):
        source = (directory / ".github/workflows/board.yml").read_text()
        assert all(name not in source for name in ("needs-john", "Needs John", "johnviklund"))
        workflow = yaml.load(source, Loader=yaml.BaseLoader)
        assert {"assigned", "unassigned"} <= set(workflow["on"]["issues"]["types"])
        job = workflow["jobs"]["sync"]
        assert job["if"] == "vars.HQ_BOARD != ''"
        step, = (step for step in job["steps"] if step.get("name") == "Sync to the board")
        for key in ("BOARD", "GATE_LABEL", "GATE_COLUMN"):
            assert step["env"][key] == f"${{{{ vars.HQ_{key} }}}}"
        result = subprocess.run(
            ["bash", "-e", "-c", step["run"]],
            env={"BOARD": ""},
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stdout == "HQ_BOARD isn't set; skipping\n"
    print("Both workflows are generic, trigger on assignment changes, and exit 0 with BOARD empty")


def check_init():
    with TemporaryDirectory() as tmp:
        instance = Path(tmp) / "inst"
        subprocess.run(
            [*HQ, "init", str(instance), "--kind", "work"],
            capture_output=True,
            text=True,
            check=True,
        )
        config = (instance / "hq.yml").read_text().splitlines()
        workflow = instance / ".github" / "workflows" / "board.yml"
        assert workflow.read_bytes() == (ROOT / ".github/workflows/board.yml").read_bytes()
        print(", ".join([line for line in config if line.startswith("gate_")] + ["generic board.yml"]))


if __name__ == "__main__":
    check = sys.argv[1]
    if check in CASES:
        print(" / ".join(status(*case) for case in CASES[check]))
    elif check == "3":
        check_workflows()
    elif check == "4":
        check_init()
    elif check == "draft":
        print(status("", "--draft"))
    elif check == "business-gate":
        with TemporaryDirectory() as tmp:
            business = Path(tmp) / "business"
            shutil.copytree(ROOT / "templates/business-repo", business)
            print(status("needs-john", cwd=business))
