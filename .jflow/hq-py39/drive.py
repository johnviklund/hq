"""Run a numbered hq-py39 proof row. Put Python 3.9 on PATH for rows 1–3."""

from email.parser import BytesParser
from pathlib import Path
import json
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile


ROOT = Path(__file__).resolve().parents[2]


def run(*args, cwd=ROOT):
    return subprocess.run(args, cwd=cwd, check=True, text=True, stdout=subprocess.PIPE).stdout


def prove_py39(row, scratch):
    source = scratch / "source"
    source.mkdir()
    archive = scratch / "head.tar"
    with archive.open("wb") as output:
        subprocess.run(["git", "archive", "HEAD"], cwd=ROOT, stdout=output, check=True)
    with tarfile.open(archive) as snapshot:
        snapshot.extractall(source, filter="data")

    env = scratch / "venv"
    subprocess.run(["python3.9", "-m", "venv", str(env)], check=True)
    python = env / "bin/python"
    version = run(python, "-V", cwd=scratch).strip()
    assert version.startswith("Python 3.9."), version
    print(version, flush=True)

    if row == 1:
        subprocess.run([python, "-m", "pip", "install", source], cwd=scratch, check=True)
        project = tomllib.loads((source / "pyproject.toml").read_text())["project"]
        hq = env / "bin/hq"
        work = scratch / "work"
        version_output = run(hq, "--version", cwd=scratch).strip()
        assert project["version"] in version_output, version_output
        print(version_output)
        print(run(hq, "init", work, "--kind", "work", cwd=scratch))
        print(run(hq, "--root", work, "check", "all", cwd=scratch))
        print(run(hq, "--root", work, "route", "--list", cwd=scratch))
        board = run(hq, "--root", work, "board", "--labels", "status:review,needs-human", cwd=scratch)
        print(board)
        assert '"Status": "Needs Human"' in board, board
        print(f"{version}: install and five CLI commands passed, {version_output}, Needs Human")
    elif row == 2:
        subprocess.run([python, "-m", "pip", "install", ".[test]"], cwd=source, check=True)
        subprocess.run([python, "-m", "pytest", "-q", "tests/"], cwd=source, check=True)
    else:
        subprocess.run([python, "-m", "pip", "wheel", "--no-deps", "--wheel-dir", scratch, source],
                       cwd=scratch, check=True)
        project = tomllib.loads((source / "pyproject.toml").read_text())["project"]
        wheel_path, = scratch.glob("*.whl")
        with zipfile.ZipFile(wheel_path) as wheel:
            metadata_path, = [name for name in wheel.namelist() if name.endswith(".dist-info/METADATA")]
            metadata = BytesParser().parsebytes(wheel.read(metadata_path))
        assert project["requires-python"] == metadata["Requires-Python"] == ">=3.9"
        print(f"{version}: wheel built, pyproject.toml and METADATA both declare >=3.9")


def inspect_ci():
    import yaml

    steps = yaml.safe_load((ROOT / ".github/workflows/checks.yml").read_text())["jobs"]["tests"]["steps"]
    current, setup, py39 = steps[-3:]
    assert "python3 -m pytest -q" in current["run"]
    assert setup["uses"].startswith("actions/setup-python@") and setup["with"]["python-version"] == "3.9"
    assert "python -m pytest -q" in py39["run"]
    for step in (current, setup, py39):
        print(step)
    print("Valid YAML: default Python runs pytest, then setup-python 3.9 and pytest")


def prove_current_cli():
    assert sys.version_info[:2] == (3, 14), sys.version
    for args in (("check", "all"), ("projects",), ("route", "ui"), ("docs", "--check")):
        output = run(sys.executable, "cli/hq.py", *args)
        print(output)
        if args[0] == "projects":
            assert "my-volvo-cars" in output and "oma-space-launch" in output, output
        elif args[0] == "route":
            assert "ui" in json.loads(output).values(), output
    print(f"Python {sys.version.split()[0]}: four CLI commands passed, both projects listed, ui route JSON")


if __name__ == "__main__":
    row = int(sys.argv[1])
    if row in (1, 2, 3):
        with tempfile.TemporaryDirectory(prefix=f"hq-py39-row{row}-") as directory:
            prove_py39(row, Path(directory))
    elif row == 4:
        inspect_ci()
    elif row == 5:
        prove_current_cli()
    else:
        sys.exit("Choose a proof row from 1 to 5")
