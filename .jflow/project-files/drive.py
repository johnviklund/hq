"""Driver for project-files rows 2-4: break a temp copy of hq, run hq against it with --root.

Run from the hq root: uv run python .jflow/project-files/drive.py
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HQ = Path(__file__).resolve().parents[2]
P = "projects/my-volvo-cars/project.yml"


def copy():
    tmp = Path(tempfile.mkdtemp(prefix="jflow-pf-"))
    root = tmp / "hq"
    shutil.copytree(HQ, root, ignore=shutil.ignore_patterns(".git", ".venv", "artifacts"))
    return root


def run(root, *args):
    r = subprocess.run([sys.executable, str(HQ / "cli/hq.py"), "--root", str(root), *args],
                       capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def edit(root, old, new, path=P):
    f = root / path
    text = f.read_text()
    assert old in text, (old, path)
    f.write_text(text.replace(old, new, 1))


CASES = {
    "missing field": lambda r: edit(r, "owners: [johnviklund]\n", ""),
    "name != folder": lambda r: edit(r, "name: my-volvo-cars", "name: volvo"),
    "repo in two projects": lambda r: edit(r, "repos: [johnviklund/my-volvo-cars]",
                                           "repos: [johnviklund/my-volvo-cars, johnviklund/oma-space-launch]"),
    "seat no reason": lambda r: edit(r, "seats: {}", "seats:\n  build: {model: claude-opus-5-5, effort: high}"),
    "seat model outside": lambda r: edit(r, "seats: {}",
                                         "seats:\n  build: {model: gpt-5, effort: high, reason: test}"),
}


def main(extra=None):
    cases = dict(CASES)
    cases.update(extra or {})
    for name, breakit in cases.items():
        root = copy()
        breakit(root)
        what = "all" if name.startswith("ALL:") else "projects"
        code, out = run(root, "check", what)
        print(f"[{name}] check {what} exit={code}\n  {out.replace(chr(10), chr(10) + '  ')}")
        shutil.rmtree(root.parent)


EXTRA = {
    "OK: seat with reason and allowed model": lambda r: edit(
        r, "seats: {}", "seats:\n  build: {model: claude-sonnet-5-5, effort: high, reason: cheaper}"),
    "ALL: missing field": lambda r: edit(r, "owners: [johnviklund]\n", ""),
}

if __name__ == "__main__":
    main(EXTRA)
