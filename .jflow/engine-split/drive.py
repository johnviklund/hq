"""Run the engine-split proof at HEAD. Pass row numbers or an attack name to rerun a check."""

import importlib.metadata
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import tomllib
import zipfile


ROOT = Path(__file__).resolve().parents[2]
ENV = os.environ.copy()
ENV.pop("HQ_ROOT", None)
ENV.pop("PYTHONPATH", None)
PRIVATE_NAMES = (
    b"john", b"johnviklund", b"my-volvo-cars", b"oma-space-launch", b"cx-intelligence",
    b"business-inspector", b"roadmap_page", b"business-repo", b"needs-john", b"needs john", b"volvo",
)
SECRET_PATTERNS = {
    "private key": rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    "GitHub token": rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b",
    "AWS access key": rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "API token": rb"\b(?:sk-[A-Za-z0-9_-]{20,}|xai-[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[A-Za-z0-9_-]{35})\b",
    "credential assignment": rb"(?im)^\s*(?:[A-Z0-9_]*API_KEY|[A-Z0-9_]*TOKEN|PASSWORD|SECRET)\s*[:=]\s*['\"]?[A-Z0-9_+/=-]{12,}['\"]?\s*$",
}


def run(*args, cwd, input=None, expected=0, env=ENV):
    result = subprocess.run(args, cwd=cwd, env=env, input=input, text=True, capture_output=True)
    if expected is None:
        assert result.returncode != 0, f"{args}: expected failure, got {result.stdout!r}"
    else:
        assert result.returncode == expected, f"{args}: {result.returncode}\n{result.stdout}{result.stderr}"
    return result


def scan(files):
    findings = []
    for path, contents in files:
        for value in (path.encode(), contents):
            findings.extend((path, name.decode()) for name in PRIVATE_NAMES if name in value.lower())
            findings.extend((path, name) for name, pattern in SECRET_PATTERNS.items() if re.search(pattern, value))
    assert not findings, f"Flagged file and pattern: {findings}"


def installed_files():
    distribution = importlib.metadata.distribution("hq-cli")
    return [(str(entry), entry.locate().read_bytes().hex()) for entry in distribution.files]


class Proof:
    def __init__(self, directory):
        self.directory = directory
        self.outside = directory / "outside"
        self.outside.mkdir()
        self.bin = directory / "venv/bin"
        self.python = self.bin / "python3"
        if "UV_CACHE_DIR" not in ENV:
            ENV["UV_CACHE_DIR"] = str(directory / "cache")
        self.source = directory / "source"
        self.source.mkdir()
        archive = directory / "source.tar"
        run("git", "archive", "-o", archive, "HEAD", cwd=ROOT)
        with tarfile.open(archive) as snapshot:
            snapshot.extractall(self.source, filter="data")
        self.version = tomllib.loads((self.source / "pyproject.toml").read_text())["project"]["version"]
        dist = directory / "dist"
        run("uv", "build", "--wheel", self.source, "--out-dir", dist, cwd=self.outside)
        self.wheel, = dist.glob("*.whl")
        run("uv", "venv", "--python", sys.executable, self.bin.parent, cwd=self.outside)
        run("uv", "pip", "install", "--python", self.python, self.wheel, cwd=self.outside)

    def hq(self, *args, **kwargs):
        return run(self.bin / "hq", *args, cwd=self.outside, **kwargs)

    def init(self, kind):
        target = self.directory / kind
        if not target.exists():
            self.hq("init", target, "--kind", kind)
        return target

    def row_1(self):
        reported = self.hq("--version").stdout.strip()
        assert reported.split()[-1] == self.version, reported
        for kind in ("work", "personal"):
            instance = self.init(kind)
            assert {"hq.yml", "projects", "routing.yml", "learnings", "DECISIONS.md", "AGENTS.md", ".gitignore"} <= {
                entry.name for entry in instance.iterdir()
            }
            files = [entry for entry in instance.rglob("*") if entry.is_file()]
            assert all(entry.suffix in {".md", ".yml"} or entry.name == ".gitignore" for entry in files)
            self.hq("--root", instance, "check", "all")
        return f"{reported}. Work and personal contain declarative files and both check all runs exit 0."

    def row_2(self):
        with zipfile.ZipFile(self.wheel) as wheel:
            members = [entry for entry in wheel.infolist() if not entry.is_dir()]
            scan((entry.filename, wheel.read(entry)) for entry in members)
        listed = run(self.python, __file__, "installed-files", cwd=self.outside).stdout
        installed = json.loads(listed)
        scan((path, bytes.fromhex(contents)) for path, contents in installed)
        return f"0 matches in {len(members)} wheel files and {len(installed)} installed files."

    def check_starter(self, kind, enabled):
        instance = self.init(kind)
        settings, routing = json.loads(run(
            self.python, "-c",
            "import json, pathlib, yaml; print(json.dumps([yaml.safe_load(pathlib.Path(name).read_text()) for name in ('hq.yml', 'routing.yml')]))",
            cwd=instance,
        ).stdout)
        assert settings["kind"] == kind, settings
        assert settings["gate_label"] == "needs-human" and settings["gate_column"] == "Needs Human", settings
        assert settings["jev"] is enabled and settings["hosted_agents"] is enabled, settings
        assert (instance / "rubrics").exists() is enabled
        scan((str(path.relative_to(instance)), path.read_bytes()) for path in instance.rglob("*") if path.is_file())
        return instance, routing["agents"]

    def row_3(self):
        instance, agents = self.check_starter("work", False)
        assert agents and all(agent["runs_on"] == "Copilot CLI" for agent in agents.values()), agents
        assert not (instance / "WORKFLOW.md").exists()
        team = "present" if (instance / "TEAM.md").exists() else "absent"
        return f"Copilot CLI, human gate, both services false, no rubrics or workflow, TEAM.md {team}, 0 scan matches."

    def row_4(self):
        _, agents = self.check_starter("personal", True)
        assert {"claude", "codex", "antigravity"} <= agents.keys(), agents
        return "Claude, Codex and Antigravity, human gate, both services true, rubrics present, 0 scan matches."

    def row_5(self):
        existing = self.directory / "existing"
        existing.mkdir()
        keep = existing / "keep.txt"
        keep.write_text("keep this\n")
        result = self.hq("init", existing, "--kind", "work", expected=None)
        assert "empty" in result.stderr.lower(), result.stderr
        assert list(existing.iterdir()) == [keep] and keep.read_text() == "keep this\n"
        return f"Exit {result.returncode} with non-empty directory error. Only keep.txt remains, unchanged."

    def row_6(self):
        for args in (("projects",), ("route", "--list")):
            result = self.hq(*args, expected=None)
            assert "no hq instance found" in result.stderr.lower(), result.stderr
            assert not result.stdout, result.stdout
        return "Both commands report no hq instance found and print no data."

    def row_7(self):
        for root, flags, label, column in (
            (["--root", self.init("work")], [], "needs-human", "Needs Human"),
            (["--root", ROOT], [], "needs-john", "Needs John"),
            ([], ["--gate-label", "needs-john", "--gate-column", "Needs John"], "needs-john", "Needs John"),
        ):
            gate = self.hq(*root, "gate", "--event", "comment", "--actor", "owner", "--owner", "owner",
                           "--labels", label, *flags, input="/approve\n")
            assert json.loads(gate.stdout)["action"] == "approve", gate.stdout
            assert label in json.loads(gate.stdout)["remove"], gate.stdout
            board = self.hq(*root, "board", "--labels", label, *flags)
            assert json.loads(board.stdout)["Status"] == column, board.stdout
        return "Work approves and maps Needs Human. This repo and explicit flags approve and map Needs John."

    def row_8(self):
        work = self.init("work")
        config = work / "hq.yml"
        original = config.read_text()
        assert "kind: work" in original, original
        config.write_text(original.replace("kind: work", "kind: invalid", 1))
        try:
            result = self.hq("--root", work, "check", "all", expected=1)
            diagnostics = result.stdout + result.stderr
            assert "hq.yml" in diagnostics and "kind" in diagnostics, diagnostics
        finally:
            config.write_text(original)
        project = work / "projects/demo/project.yml"
        project.parent.mkdir()
        project.write_text(
            "name: demo\nrepos: [example/demo]\nowners: [owner]\nmodels: []\nlanes: []\n"
            "data: {jev: false, hosted_agents: false, notes: ''}\nseats: {}\n"
        )
        self.hq("--root", work, "check", "all")
        return "Invalid kind names hq.yml and exits 1. Restored work instance with demo project exits 0."

    def row_9(self):
        env = {**ENV, "PATH": os.pathsep.join((str(self.bin), ENV.get("PATH", "")))}
        results = [run("python3", "cli/hq.py", *args, cwd=ROOT, env=env).stdout for args in (
            ("check", "all"), ("projects",), ("route", "ui"), ("docs", "--check"),
        )]
        assert all(name in results[1] for name in ("my-volvo-cars", "oma-space-launch")), results[1]
        assert json.loads(results[2])["type"] == "ui", results[2]
        return "All four commands exit 0. Both personal projects appear and route ui returns ui JSON."

    def business(self, use_workflow_flags=False):
        fetched = self.outside / ".hq"
        (fetched / "cli").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.source / "cli/hq.py", fetched / "cli/hq.py")
        shutil.copyfile(self.source / "pyproject.toml", fetched / "pyproject.toml")
        call = (self.python, ".hq/cli/hq.py")
        flags = {"needs-john": [], "board": []}
        if use_workflow_flags:
            workflows = self.source / "templates/business-repo/.github/workflows"
            for name in flags:
                line = next(line for line in (workflows / f"{name}.yml").read_text().splitlines()
                            if line.lstrip().startswith("--gate-label"))
                flags[name] = shlex.split(line)
        gate = run(*call, "gate", "--event", "unlabeled", "--actor", "member", "--owner", "owner",
                   "--label", "needs-john", *flags["needs-john"], cwd=self.outside)
        board = run(*call, "board", "--labels", "needs-john", *flags["board"], cwd=self.outside)
        print(f"gate action {json.loads(gate.stdout)['action']}, board status {json.loads(board.stdout)['Status']}")

    def business_flags(self):
        self.business(use_workflow_flags=True)

    def jev(self, omit_setting=False):
        script = '''
import json
import os
import sys
from unittest.mock import patch
import hq

def stop_before_network(request, **kwargs):
    title = json.loads(request.data)["state"]["title"]
    raise hq.HqError(f"outbound request intercepted with title {title!r}")

with patch.dict(os.environ, {"TYPESAFE_API_KEY": "fixture"}), patch.object(hq, "urlopen", stop_before_network):
    raise SystemExit(hq.main(["--root", sys.argv[1], "route", "--suggest", "--title", "Demo work item"]))
'''
        work = self.init("work")
        config = work / "hq.yml"
        original = config.read_text()
        if omit_setting:
            config.write_text(original.replace("jev: false\n", ""))
        try:
            check = self.hq("--root", work, "check", "all")
            result = run(self.python, "-c", script, work, input="Fixture body\n", cwd=self.outside, expected=None)
            print(f"{check.stdout.strip()}. {result.stderr.strip()}")
        finally:
            config.write_text(original)

    def jev_default(self):
        self.jev(omit_setting=True)

    def review_parse(self):
        comment = "REVIEW round:1 rubric:none maker:a reviewer:b verdict:PASS\n"
        result = self.hq("review", "parse", input=comment)
        print(f"exit {result.returncode}. Review verdict: {json.loads(result.stdout)[0]['verdict']}")

    def name(self):
        instance = self.directory / "blank-name"
        result = self.hq("init", instance, "--kind", "work", "--name", " ", expected=1)
        assert not instance.exists()
        print(f"init exit {result.returncode}. {result.stderr.strip()}. Directory untouched.")

    def blank_dir(self):
        instance = self.directory / " "
        self.hq("init", instance, "--kind", "work")
        result = self.hq("--root", instance, "check", "all", expected=1)
        print(f"init exits 0, check exits 1. {result.stdout.strip()}")

    def schema(self):
        instance = self.init("work")
        config = instance / "hq.yml"
        original = config.read_text()
        config.write_text(original.replace("schema_version: 1", "schema_version: true", 1))
        try:
            result = self.hq("--root", instance, "check", "all", expected=1)
        finally:
            config.write_text(original)
        print(f"schema_version: true exits {result.returncode}. {result.stdout.strip()}")

    def routing(self):
        instance = self.init("work")
        routing = instance / "routing.yml"
        original = routing.read_bytes()
        routing.unlink()
        try:
            result = self.hq("--root", instance, "check", "all", expected=1)
        finally:
            routing.write_bytes(original)
        print(result.stdout.strip() or result.stderr.splitlines()[-1])

    def empty_routing(self):
        instance = self.init("work")
        routing = instance / "routing.yml"
        original = routing.read_bytes()
        routing.write_text("")
        try:
            result = self.hq("--root", instance, "check", "all", expected=1)
        finally:
            routing.write_bytes(original)
        print(result.stdout.strip() or result.stderr.strip().splitlines()[-1])

    def brain(self, inherit_brain=False):
        work = self.init("work")
        (work / "DECISIONS.md").write_text("# Synthetic work decision\n")
        personal_brain = self.directory / "hq-brain"
        (personal_brain / "raw").mkdir(parents=True, exist_ok=True)
        env = {**ENV, "HQ_BRAIN": "", "HQ_CODE_DIRS": ""}
        if not inherit_brain:
            result = self.hq("--root", work, "brain", "index", env=env, expected=1)
            assert not (personal_brain / ".hq/brain.db").exists()
            print(result.stderr.strip())
            return
        env["HQ_BRAIN"] = str(personal_brain)
        self.hq("--root", work, "brain", "index", env=env)
        with sqlite3.connect(personal_brain / ".hq/brain.db") as index:
            entry = index.execute("SELECT body FROM docs WHERE path = 'work/DECISIONS.md'").fetchone()
        assert entry == ("# Synthetic work decision\n",), entry
        print("Work DECISIONS.md indexed in the sibling hq-brain database.")

    def brain_env(self):
        self.brain(inherit_brain=True)

    def brain_bad_kind(self):
        work = self.init("work")
        config = work / "hq.yml"
        personal_brain = self.directory / "personal-brain"
        (personal_brain / "raw").mkdir(parents=True)
        env = {**ENV, "HQ_BRAIN": str(personal_brain), "HQ_CODE_DIRS": ""}
        original = config.read_text()
        try:
            config.write_text(original.replace("kind: work", "kind: works", 1))
            self.hq("--root", work, "brain", "index", env=env)
        finally:
            config.write_text(original)
        with sqlite3.connect(personal_brain / ".hq/brain.db") as index:
            entry = index.execute("SELECT path FROM docs WHERE path = 'work/DECISIONS.md'").fetchone()
        assert entry == ("work/DECISIONS.md",), entry
        print("With kind: works, brain index copies the work decision into $HQ_BRAIN.")

    def brain_code_dirs(self):
        work = self.init("work")
        brain = self.directory / "work-brain"
        (brain / "raw").mkdir(parents=True)
        source = self.directory / "personal-code"
        source.mkdir()
        run("git", "init", "-q", cwd=source)
        (source / "fixture.py").write_text("# Personal fixture\n")
        run("git", "add", "fixture.py", cwd=source)
        env = {**ENV, "HQ_CODE_DIRS": str(source)}
        self.hq("--root", work, "brain", "--brain", brain, "index", env=env)
        with sqlite3.connect(brain / ".hq/brain.db") as index:
            entry = index.execute("SELECT body FROM docs WHERE path = 'personal-code/fixture.py'").fetchone()
        assert entry == ("# Personal fixture\n",), entry
        print("Work brain contains personal-code/fixture.py from inherited $HQ_CODE_DIRS.")

    def routing_empty_map(self):
        work = self.init("work")
        config = work / "routing.yml"
        original = config.read_bytes()
        try:
            config.write_text("{}\n")
            check = self.hq("--root", work, "check", "all")
            route = self.hq("--root", work, "route", "--list", expected=1)
        finally:
            config.write_bytes(original)
        print(f"{check.stdout.strip()}. route --list: {route.stderr.strip().splitlines()[-1]}")

    def previous_hq(self):
        script = self.directory / "previous-hq.py"
        script.write_text(run("git", "show", "3fe2113:cli/hq.py", cwd=ROOT).stdout)
        return self.python, script

    def brain_cached_code(self):
        work = self.init("work")
        brain = self.directory / "work-brain"
        (brain / "raw").mkdir(parents=True)
        source = self.directory / "personal-code"
        source.mkdir()
        run("git", "init", "-q", cwd=source)
        (source / "fixture.py").write_text("# CachedPersonalFixture\n")
        run("git", "add", "fixture.py", cwd=source)
        env = {**ENV, "HQ_CODE_DIRS": str(source)}
        flags = ("--root", work, "brain", "--brain", brain)
        run(*self.previous_hq(), *flags, "index", cwd=self.outside, env=env)
        search = (*flags, "search", "CachedPersonalFixture", "--json")
        cached = json.loads(self.hq(*search, env=env).stdout)
        rebuilt = json.loads(self.hq(*search, "--reindex", env=env).stdout)
        print(f"Personal code hits after upgrade: {len(cached)} on search, {len(rebuilt)} after --reindex.")

    def brain_bad_root(self):
        work = self.init("work")
        brain = self.directory / "personal-brain"
        (brain / "raw").mkdir(parents=True)
        env = {**ENV, "HQ_BRAIN": str(brain)}
        result = subprocess.run(
            (self.bin / "hq", "--root", work / "typo", "brain", "add", "--title", "Synthetic work note",
             "--type", "note", "--url", "https://example.invalid/fixture", "--by", "fixture"),
            cwd=work, env=env, input="Synthetic work body\n", text=True, capture_output=True,
        )
        written = sum("Synthetic work body" in path.read_text() for path in (brain / "raw").rglob("*.md"))
        print(f"Invalid --root exits {result.returncode}. Work notes written into $HQ_BRAIN: {written}.")

    def routing_no_types(self):
        work = self.init("work")
        routing = work / "routing.yml"
        routing.write_text(routing.read_text().split("\ntask_types:\n")[0] + "\ntask_types: {}\n")
        (work / "hq.yml").unlink()
        for args in (("check", "all"), ("route", "--list")):
            command = ("--root", work, *args)
            old = run(*self.previous_hq(), *command, cwd=self.outside)
            new = self.hq(*command, expected=1)
            print(f"{' '.join(args)}: previous exit {old.returncode}, current exit {new.returncode}.")


if __name__ == "__main__":
    if sys.argv[1:] == ["installed-files"]:
        print(json.dumps(installed_files()))
    else:
        with TemporaryDirectory(prefix="engine-split-proof-") as directory:
            proof = Proof(Path(directory))
            failed = False
            for check in sys.argv[1:] or map(str, range(1, 10)):
                try:
                    if check.isdecimal():
                        print(f"{check}: {getattr(proof, f'row_{check}')()}", flush=True)
                    elif check in {"business", "business_flags", "jev", "jev_default", "review_parse", "name",
                                   "blank_dir", "schema", "routing", "empty_routing", "brain", "brain_env",
                                   "brain_bad_kind", "brain_code_dirs", "routing_empty_map", "brain_cached_code",
                                   "brain_bad_root", "routing_no_types"}:
                        getattr(proof, check)()
                    else:
                        raise SystemExit(f"Unknown check: {check}")
                except AssertionError as error:
                    print(f"{check}: {error}", flush=True)
                    failed = True
            sys.exit(int(failed))
