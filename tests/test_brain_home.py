"""A factory whose brain is a git submodule at brain/, as the hq factory's is (#285). These run the brain.py bundled
with the engine against local bare remotes and a stub gh, so nothing reaches GitHub."""
import json
import os

import hq
import pytest
import yaml
from test_repo_brain import DREAM, GIT_ENV, brain, git, hq_cmd, note, session, write


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Factory hq/ with memory/, connected to itself, whose brain/ is a submodule of the bare hq-brain.git with
    ignore = all. Both push to bare origins. A decoy brain sits at ../hq-brain and in $HQ_BRAIN."""
    for key, value in {"XDG_CACHE_HOME": tmp_path / "cache", "XDG_CONFIG_HOME": tmp_path / "config",
                       "XDG_STATE_HOME": tmp_path / "state", **GIT_ENV}.items():
        monkeypatch.setenv(key, str(value))
    for key in ("HQ_ROOT", "HQ_BRAIN_SCRIPT", "HQ_BRAIN_DREAM_STATE", "JFLOW_GH_LOCAL", "JFLOW_CONFIG"):
        monkeypatch.delenv(key, raising=False)
    decoy = tmp_path / "hq-brain"
    write(decoy, brain("", {"lessons/decoy.md": ("lesson", "Decoy lesson", "pricing lesson of decoy")}))
    monkeypatch.setenv("HQ_BRAIN", str(decoy))
    src = tmp_path / "brain-src"
    write(src, brain("", {"lessons/keep.md": ("lesson", "Pricing lesson", "pricing lesson of factory")}))
    for name in ("hq-brain.git", "hq.git"):
        git(tmp_path, "init", "-q", "--bare", "-b", "main", name)
    git(src, "init", "-q", "-b", "main")
    git(src, "add", "-A")
    git(src, "commit", "-qm", "brain")
    git(src, "push", "-q", str(tmp_path / "hq-brain.git"), "main")
    f = tmp_path / "hq"
    write(f, {"hq.yml": yaml.safe_dump({"schema_version": 1, "name": "hq", "gate_label": "g", "gate_column": "c",
                                         "brain": "brain", "repos": ["o/hq"]}),
              ".gitignore": ".hq/\n", ".hq/repos.yml": f"o/hq: {f}\n", "memory/.gitkeep": ""})
    git(f, "init", "-q", "-b", "main")
    git(f, "remote", "add", "origin", str(tmp_path / "hq.git"))
    git(f, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(tmp_path / "hq-brain.git"), "brain")
    git(f, "config", "-f", ".gitmodules", "submodule.brain.ignore", "all")
    git(f, "add", "-A")
    git(f, "commit", "-qm", "hq")
    git(f, "push", "-q", "origin", "main")
    return f


def refs(path):
    return git(path, "for-each-ref", "--format=%(refname) %(objectname)")


def test_a_run_worktree_finds_the_main_checkouts_brain(home, tmp_path):  # row 2
    run = tmp_path / "worktrees" / "1"
    git(home, "worktree", "add", "-q", str(run))
    assert not any((run / "brain").iterdir())  # a worktree has no submodule checkout
    for where in (home, run):
        assert hq.find_brain(None, where) == (home / "brain").resolve()
        r = hq_cmd("brain", "search", "--json", "pricing", cwd=where)
        assert r.returncode == 0, r.stderr
        assert {(h["layer"], h["ref"].split("#")[0]) for h in json.loads(r.stdout)} == {
            ("factory", "wiki/lessons/keep.md")}


@pytest.fixture
def gh(tmp_path, monkeypatch):
    """A stub gh on PATH that logs its folder and arguments and prints a pull request URL."""
    log, bin_dir = tmp_path / "gh.log", tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text("#!/bin/sh\nprintf '%s %s\\n' \"$PWD\" \"$*\" >> " + str(log) +
                                "\necho https://github.com/o/x/pull/1\n")
    (bin_dir / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return log


def test_dream_opens_its_brain_pull_request_in_hq_brain(home, tmp_path, gh):  # row 6
    sessions = tmp_path / "sessions"
    session(sessions, "s1", home / "brain", note("brain-note"))
    before = (refs(home), refs(tmp_path / "hq.git"))
    r = hq_cmd("brain", "dream", *DREAM, "--open-prs", "--sessions", str(sessions), cwd=home)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "refs/heads/dream/brain-note" in refs(tmp_path / "hq-brain.git")
    assert gh.read_text().startswith(f"{(home / 'brain').resolve()} pr create --head dream/brain-note --base main")
    assert (refs(home), refs(tmp_path / "hq.git")) == before


def test_dream_keeps_hq_memory_out_of_the_brain(home, tmp_path, gh):  # row 7
    sessions = tmp_path / "sessions"
    session(sessions, "s1", home, note("hq-note"))
    r = hq_cmd("brain", "dream", *DREAM, "--open-prs", "--sessions", str(sessions), cwd=home)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(home, "diff", "--name-only", "main", "dream/hq-note").split() == ["MEMORY.md", "memory/hq-note.md"]
    assert "dream/" not in refs(tmp_path / "hq-brain.git") and not (home / "brain" / "memory").exists()


def test_the_old_brain_clone_keeps_its_bookmarks(home, tmp_path):  # row 5: nothing dreamt twice
    """The old clone of the brain, still connected as o/hq-brain, and a symlink into brain/ both count as the
    brain itself, so their sessions keep the hq-brain bookmarks instead of turning into a new project's."""
    old, link = tmp_path / "old-brain", tmp_path / "link"
    git(tmp_path, "clone", "-q", str(tmp_path / "hq-brain.git"), str(old))
    link.symlink_to(home / "brain")
    for checkout in (old, home / "brain"):
        git(checkout, "remote", "set-url", "origin", "https://github.com/o/hq-brain")
    cfg = yaml.safe_load((home / "hq.yml").read_text())
    (home / "hq.yml").write_text(yaml.safe_dump({**cfg, "repos": ["o/hq", "o/hq-brain"]}))
    (home / ".hq" / "repos.yml").write_text(f"o/hq: {home}\no/hq-brain: {old}\n")
    sessions = tmp_path / "sessions"
    session(sessions, "s1", old)
    session(sessions, "s2", link / "raw")
    r = hq_cmd("brain", "dream", *DREAM, "--dry-run", "--sessions", str(sessions), cwd=home)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "sessions/claude-code@hq-brain: 2 new items" in r.stdout and "o/hq-brain" not in r.stdout
