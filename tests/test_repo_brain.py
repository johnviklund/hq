"""Repo brains (#282): a connected repo's own brain/, `--repo` on `hq brain`, and sibling isolation in recall,
search, read, dream and `hq conduct`. These run the brain.py bundled with the engine."""
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import hq
import pytest
import yaml

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, check=True).stdout.strip()


def write(base, files):
    for rel, text in files.items():
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_text(text)


def page(kind, title, body):
    """A wiki page that passes brain.py check, citing raw/src.md or, for a lesson, an issue."""
    source = "https://github.com/o/f/issues/1" if kind == "lesson" else "../../raw/src.md"
    return "---\n" + yaml.safe_dump({
        "title": title, "summary": f"{title} summary", "status": "active", "kind": kind, "scope": "global",
        "sources": [{"resource": source}], "generated": {"by": "agent:t", "at": "2026-12-12T00:00:00+00:00"}}) + \
        f"---\n\n# {title}\n\n## Body\n\n{body}\n"


def brain(prefix, pages, memory=None):
    """The files of a brain under prefix that passes brain.py check: raw/src.md, the wiki pages {rel: (kind, title,
    body)} listed in wiki/index.md, and memory/ pages {name: text}."""
    raw = "---\n" + yaml.safe_dump({"kind": "note", "title": "Src", "url": "https://example.org/src",
                                    "captured_at": "2026-12-12T00:00:00+00:00", "captured_by": "agent:t"}) + "---\n\ns\n"
    lessons = "".join(f"- [{t}]({rel}) — {t} summary\n" for rel, (k, t, _) in pages.items() if k == "lesson")
    other = "".join(f"- [{t}]({rel}) — {t} summary\n" for rel, (k, t, _) in pages.items() if k != "lesson")
    index = hq.BRAIN_INDEX_MD + lessons + (f"\n## Research\n\n{other}" if other else "")
    return {f"{prefix}raw/src.md": raw, f"{prefix}wiki/index.md": index, f"{prefix}wiki/log.md": hq.BRAIN_LOG_MD,
            **{f"{prefix}wiki/{rel}": page(*spec) for rel, spec in pages.items()},
            **{f"{prefix}memory/{n}": text for n, text in (memory or {}).items()}}


def brain_files(name):
    """A repo brain whose research and memory pages each name the repo."""
    return brain("brain/", {f"research/r-{name}.md": ("research", f"{name} research", f"pricing research of {name}")},
                 {f"m-{name}.md": f"# {name} memory\n\n## Pricing\n\npricing memory of {name}\n"})


def hq_cmd(*args, cwd, stdin=None):
    return subprocess.run([sys.executable, str(Path(hq.__file__)), *args], capture_output=True, text=True, cwd=cwd,
                          input=stdin)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """make(**repos) builds factory `f`, whose brain is f/brain with a pricing lesson and a factory-repo
    brain/memory/ note, and one committed connected repo o/<name> per keyword, holding the given files. With
    bare=True each repo, and the factory, pushes to a bare origin and is connected through .hq/repos.yml."""
    for key, value in {"XDG_CACHE_HOME": tmp_path / "cache", "XDG_CONFIG_HOME": tmp_path / "config",
                       "XDG_STATE_HOME": tmp_path / "state", **GIT_ENV}.items():
        monkeypatch.setenv(key, str(value))
    for key in ("HQ_ROOT", "HQ_BRAIN", "HQ_BRAIN_SCRIPT", "HQ_BRAIN_DREAM_STATE", "JFLOW_GH_LOCAL", "JFLOW_CONFIG"):
        monkeypatch.delenv(key, raising=False)

    def repo(path, name, files, bare):
        path.mkdir(parents=True, exist_ok=True)
        git(path, "init", "-q", "-b", "main")
        write(path, files)
        git(path, "add", "-A")
        git(path, "commit", "-qm", "init", "--allow-empty")
        if bare:
            git(tmp_path, "init", "-q", "--bare", "-b", "main", f"{path.name}.git")
            git(path, "remote", "add", "origin", str(tmp_path / f"{path.name}.git"))
            git(path, "push", "-q", "origin", "main")
        else:
            git(path, "remote", "add", "origin", f"https://github.com/{name}")
        return path

    def make(bare=False, **repos):
        f = tmp_path / "f"
        f.mkdir()
        (f / "hq.yml").write_text(yaml.safe_dump({"schema_version": 1, "name": "f", "gate_label": "g",
                                                  "gate_column": "c", "jev": True, "hosted_agents": True,
                                                  "brain": "brain",
                                                  "repos": [f"o/{n}" for n in repos]}))
        write(f / ".hq", {"repos.yml": "".join(f"o/{n}: {tmp_path / n}\n" for n in repos)})
        repo(f, "o/f", {".gitignore": ".hq/\n", "src/.gitkeep": "", **brain(
            "brain/", {"lessons/keep.md": ("lesson", "Pricing lesson", "pricing lesson of factory")},
            {"fnote.md": "# Factory note\n\n## Pricing\n\npricing memory of factory\n"})}, bare)
        return f, {n: repo(tmp_path / n, f"o/{n}", files, bare) for n, files in repos.items()}
    return make


def recall(where, step, kinds):
    req = {"v": 1, "step": step, "kinds": kinds, "query": "pricing", "budget": 4000, "repo": str(where)}
    r = hq_cmd("brain", "recall", cwd=where, stdin=json.dumps(req))
    assert r.returncode == 0, r.stderr
    return [(e["layer"], e["kind"], e["ref"].split("#")[0]) for e in json.loads(r.stdout)["entries"]]


def lock(root, writable=False):
    for p in [root, *root.rglob("*")]:
        p.chmod(p.stat().st_mode | stat.S_IWUSR if writable else p.stat().st_mode & ~0o222)


def test_init_repo_brain_moves_memory_and_refuses_twice(world, tmp_path):  # row 1
    f, repos = world(app={"memory/gotcha.md": "# Gotcha\n\n## Pricing\n\npricing gotcha\n",
                          "MEMORY.md": "- [gotcha](memory/gotcha.md) see [rules](AGENTS.md) and "
                                       "[site](https://x.org/a), [old](MEMORY_ARCHIVE.md#top), [guide]\n\n"
                                       "[guide]: AGENTS.md\n[ref]: ./memory/gotcha.md\n",
                          "MEMORY_ARCHIVE.md": "- [old](memory/gone.md)\n", "AGENTS.md": "a\n"})
    app, hq_yml = repos["app"], (f / "hq.yml").read_text()
    r = hq_cmd("brain", "init", "--repo", "o/app", cwd=f)
    assert r.returncode == 0, r.stderr
    brain_dir = app / "brain"
    assert {p.relative_to(app).as_posix() for p in brain_dir.rglob("*") if p.is_file()} == {
        "brain/raw/.gitkeep", "brain/wiki/index.md", "brain/wiki/log.md", "brain/memory/gotcha.md",
        "brain/MEMORY.md", "brain/MEMORY_ARCHIVE.md"}
    assert not any((app / n).exists() for n in ("memory", "MEMORY.md", "MEMORY_ARCHIVE.md"))
    assert (brain_dir / "MEMORY.md").read_text() == (  # check-1 defect 1: what moved along keeps its link
        "- [gotcha](memory/gotcha.md) see [rules](../AGENTS.md) and [site](https://x.org/a), "
        "[old](MEMORY_ARCHIVE.md#top), [guide]\n\n[guide]: ../AGENTS.md\n[ref]: ./memory/gotcha.md\n")
    assert (f / "hq.yml").read_text() == hq_yml
    note = tmp_path / "note.txt"
    note.write_text("pricing note\n")
    r = hq_cmd("brain", "add", "--repo", "app", "--type", "note", "--title", "Pricing note", "--url",
               "https://example.org/n", "--by", "agent:t", "--file", str(note), cwd=f)
    assert r.returncode == 0 and r.stdout.startswith("raw/"), r.stderr
    added = brain_dir / r.stdout.strip()
    write(brain_dir, {"wiki/research/r.md": page("research", "Pricing research", "pricing studies").replace(
        "../../raw/src.md", f"../../{added.relative_to(brain_dir).as_posix()}")})
    (brain_dir / "wiki/index.md").write_text(hq.BRAIN_INDEX_MD + "\n## Research\n\n- [r](research/r.md) — r\n")
    r = hq_cmd("brain", "check", "--repo", str(app), cwd=f)
    assert r.returncode == 0 and "brain check passed" in r.stdout, r.stderr
    before = {p: p.read_bytes() for p in brain_dir.rglob("*") if p.is_file()}
    r = hq_cmd("brain", "init", "--repo", "o/app", cwd=f)
    assert r.returncode == 1 and "refusing to overwrite" in r.stderr
    assert {p: p.read_bytes() for p in brain_dir.rglob("*") if p.is_file()} == before


def test_add_and_check_need_the_repo_brain(world):  # row 1, goal 2: fails cleanly without brain/
    f, _ = world(app={"memory/m.md": "# M\n"})
    r = hq_cmd("brain", "check", "--repo", "app", cwd=f)
    assert r.returncode == 1 and "has no brain/ yet" in r.stderr and "Traceback" not in r.stderr


def test_recall_reads_its_own_repo_and_the_factory_alone(world, tmp_path):  # row 2
    _, repos = world(alpha=brain_files("alpha"), beta=brain_files("beta"))
    alpha = repos["alpha"]
    tree = tmp_path / "alpha-tree"
    git(alpha, "worktree", "add", "-q", str(tree))
    want_spec = {("repo", "research", "alpha:brain/wiki/research/r-alpha.md"),
                 ("repo", "memory", "alpha:brain/memory/m-alpha.md"),
                 ("factory", "lesson", "wiki/lessons/keep.md")}
    want_build = want_spec - {("repo", "research", "alpha:brain/wiki/research/r-alpha.md")}
    assert set(recall(alpha, "spec", ["preference", "lesson", "memory", "research"])) == want_spec
    assert set(recall(alpha, "build", ["lesson", "memory"])) == want_build
    lock(tmp_path / "cache")
    try:
        assert set(recall(tree, "spec", ["preference", "lesson", "memory", "research"])) == want_spec
        assert set(recall(tree, "build", ["lesson", "memory"])) == want_build
    finally:
        lock(tmp_path / "cache", writable=True)
    assert git(alpha, "status", "--porcelain") == git(repos["beta"], "status", "--porcelain") == ""
    assert git(tree, "status", "--porcelain") == ""


def test_a_worktree_reads_its_own_pages(world, tmp_path):  # check-1 defect 2
    _, repos = world(alpha=brain_files("alpha"))
    alpha, tree = repos["alpha"], tmp_path / "alpha-tree"
    recall(alpha, "spec", ["research"])  # warms main's index
    git(alpha, "worktree", "add", "-q", str(tree))
    write(tree, {"brain/wiki/research/tree-only.md": page("research", "Tree only", "pricing tree only")})
    git(tree, "add", "-A")
    git(tree, "commit", "-qm", "tree page")
    ref = "alpha:brain/wiki/research/tree-only.md"
    assert ("repo", "research", ref) in recall(tree, "spec", ["research"])
    lock(tmp_path / "cache")
    try:  # read-only, as in conductor's sandbox, with no index of this worktree
        assert ("repo", "research", ref) in recall(tree, "spec", ["research"])
    finally:
        lock(tmp_path / "cache", writable=True)
    assert ("repo", ref) in search(tree)
    r = hq_cmd("brain", "read", f"{ref}#Body", cwd=tree)
    assert r.returncode == 0 and "pricing tree only" in r.stdout, r.stderr
    assert ref not in {h for _, h in search(alpha)}


def test_a_worktree_finds_its_first_brain(world, tmp_path):  # check-2 defect 1
    _, repos = world(alpha={"README.md": "no brain, no memory\n"})
    alpha, tree = repos["alpha"], tmp_path / "alpha-tree"
    git(alpha, "worktree", "add", "-q", str(tree))
    r = hq_cmd("brain", "init", cwd=tree)
    assert r.returncode == 0 and not (alpha / "brain").exists(), r.stderr
    write(tree, {"brain/wiki/research/first.md": page("research", "First", "pricing first brain")})
    ref = "alpha:brain/wiki/research/first.md"
    assert ("repo", "research", ref) in recall(tree, "spec", ["research"])
    assert ("repo", ref) in search(tree)
    r = hq_cmd("brain", "read", f"{ref}#Body", cwd=tree)
    assert r.returncode == 0 and "pricing first brain" in r.stdout, r.stderr


def test_unwarmed_recall_keeps_search_cutoffs(world, tmp_path):  # check-1 defect 3
    _, repos = world(alpha={"brain/wiki/research/noise.md": page("research", "Noise", "alpha unrelated"),
                            "brain/wiki/research/hit.md": page("research", "Hit", "alpha beta gamma"),
                            **{f"brain/wiki/research/o{n}.md": page("research", f"O{n}", f"pad{n}") for n in range(4)}})
    alpha, query = repos["alpha"], "alpha beta gamma delta"
    (tmp_path / "cache").mkdir()
    lock(tmp_path / "cache")
    try:
        req = {"v": 1, "step": "spec", "kinds": ["research"], "query": query, "repo": str(alpha)}
        r = hq_cmd("brain", "recall", cwd=alpha, stdin=json.dumps(req))
        assert r.returncode == 0, r.stderr
        got = [e["ref"] for e in json.loads(r.stdout)["entries"]]
    finally:
        lock(tmp_path / "cache", writable=True)
    index = tmp_path / "scratch"
    index.mkdir()
    out = subprocess.run([sys.executable, "-B", str(hq.BUNDLED_BRAIN_SCRIPT), "--root", str(index), "search", "--json",
                          f"--project=alpha={alpha}", "--kind", "research", "--limit", str(hq.RECALL_LIMIT), "--",
                          query], capture_output=True, text=True, check=True).stdout
    assert got == [h["ref"] for h in json.loads(out)] == ["alpha:brain/wiki/research/hit.md#Body"]
    assert git(alpha, "status", "--porcelain") == ""


def search(cwd, *flags):
    r = hq_cmd("brain", "search", "--json", *flags, "pricing", cwd=cwd)
    assert r.returncode == 0, r.stderr
    return {(h["layer"], h["ref"].split("#")[0]) for h in json.loads(r.stdout)}


def test_search_and_read_keep_to_one_repo(world):  # row 3
    f, repos = world(alpha=brain_files("alpha"), beta=brain_files("beta"))
    factory = {("factory", "wiki/lessons/keep.md"), ("factory", "memory/fnote.md")}
    alpha = {("repo", "alpha:brain/wiki/research/r-alpha.md"), ("repo", "alpha:brain/memory/m-alpha.md")}
    assert search(f) == factory
    assert search(f, "--repo", "alpha") == search(repos["alpha"]) == factory | alpha
    r = hq_cmd("brain", "read", "--repo", "alpha", "alpha:brain/memory/m-alpha.md#Pricing", cwd=f)
    assert r.returncode == 0 and "pricing memory of alpha" in r.stdout, r.stderr
    r = hq_cmd("brain", "read", "--repo", "alpha", "beta:brain/memory/m-beta.md#Pricing", cwd=f)
    assert r.returncode == 1 and "not o/alpha" in r.stderr and "beta" not in r.stdout
    r = hq_cmd("brain", "read", "beta:brain/memory/m-beta.md#Pricing", cwd=repos["alpha"])
    assert r.returncode == 1 and not r.stdout
    assert all(git(p, "status", "--porcelain") == "" for p in repos.values())


def test_legacy_and_mixed_repos_read_both_folders(world):  # row 4
    _, repos = world(legacy={"memory/old.md": "# Old\n\n## Pricing\n\npricing legacy\n"},
                     mixed={"brain/wiki/research/r.md": page("research", "Mixed research", "pricing mixed"),
                            "memory/new.md": "# New\n\n## Pricing\n\npricing new\n"})
    want = {"legacy": {"legacy:memory/old.md"}, "mixed": {"mixed:brain/wiki/research/r.md", "mixed:memory/new.md"}}
    for name, refs in want.items():
        assert {ref for layer, ref in search(repos[name], "--repo", name) if layer == "repo"} == refs
        got = recall(repos[name], "spec", ["lesson", "memory", "research"])
        assert {ref for layer, _, ref in got if layer == "repo"} == refs


def session(folder, sid, cwd, *mocks, pad=0):
    """An exported session with one dream-mock line per candidate, and pad turns of about 4,000 characters each."""
    path = folder / "claude-code" / f"{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in [
        {"type": "session", "schema": 1, "harness": "claude-code", "session_id": sid, "cwd": str(cwd)},
        *({"type": "assistant", "text": "dream-mock: " + json.dumps(m)} for m in mocks),
        *[{"type": "assistant", "text": "x" * 3985}] * pad]))


def note(topic):
    return {"topic": topic, "kind": "memory", "title": f"{topic} title", "summary": "s", "symptom": "s", "cause": "c",
            "fix": "f"}


def heads(*repos):
    return {p: (git(p, "rev-parse", "main"), git(p, "ls-remote", "origin", "main")) for p in repos}


DREAM = ["--mock", "--include-routine", "--no-github"]


def test_dream_writes_repo_brain_memory_or_legacy_memory(world, tmp_path):  # row 5
    f, repos = world(bare=True, **{"with-brain": brain_files("wb"), "no-brain": {"memory/.gitkeep": ""}})
    sessions = tmp_path / "sessions"
    session(sessions, "s1", repos["with-brain"], note("wb-note"))
    session(sessions, "s2", repos["no-brain"], note("nb-note"))
    before = heads(f, *repos.values())
    r = hq_cmd("brain", "dream", *DREAM, "--sessions", str(sessions), cwd=f)
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(repos["with-brain"], "diff", "--name-only", "main", "dream/wb-note").split() == [
        "brain/MEMORY.md", "brain/memory/wb-note.md"]
    assert "](memory/wb-note.md)" in git(repos["with-brain"], "show", "dream/wb-note:brain/MEMORY.md")
    assert git(repos["no-brain"], "diff", "--name-only", "main", "dream/nb-note").split() == [
        "MEMORY.md", "memory/nb-note.md"]
    assert heads(f, *repos.values()) == before


STUB_HARNESS = """#!{python}
import json, os, pathlib, re, sys
work = pathlib.Path.cwd()
index = json.loads((work / "items/index.json").read_text())
with open(os.environ["STAGE_LOG"], "a") as log:
    log.write(json.dumps(sorted({{e["source"].rsplit("@", 1)[1] for e in index}})) + "\\n")
if (work / "candidates.json").is_file():
    print((work / "candidates.json").read_text())
else:
    found = [dict(items=[e["id"]], **json.loads(m[1])) for e in index
             for m in re.finditer(r"dream-mock:\\s*(\\{{.*\\}})", (work / "items" / e["file"]).read_text())]
    print(json.dumps({{"candidates": found}}))
"""


def test_dream_never_mixes_two_repos_in_one_prompt(world, tmp_path, monkeypatch):  # row 6
    f, repos = world(bare=True, **{"client-a": brain_files("a"), "client-b": brain_files("b")})
    sessions = tmp_path / "sessions"
    for n in range(3):  # several items per repo, all small enough to share one chunk if nothing kept them apart
        session(sessions, f"a{n}", repos["client-a"], note(f"a-marker-{n}"))
        session(sessions, f"b{n}", repos["client-b"], note(f"b-marker-{n}"))
    lesson = {**note("factory-lesson"), "kind": "lesson", "tags": ["x"]}
    session(sessions, "fac", f / "src", lesson)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("claude", "codex"):
        (bin_dir / name).write_text(STUB_HARNESS.format(python=sys.executable))
        (bin_dir / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STAGE_LOG", str(tmp_path / "stages.jsonl"))
    before = heads(f)
    r = hq_cmd("brain", "dream", "--include-routine", "--no-github", "--sessions", str(sessions), cwd=f)
    assert r.returncode == 0, r.stdout + r.stderr
    stages = [json.loads(line) for line in (tmp_path / "stages.jsonl").read_text().splitlines()]
    assert len(stages) == 6 and all(len(origins) == 1 for origins in stages), stages  # 3 analyzer, 3 pruner
    assert heads(f) == before
    assert git(f, "diff", "--name-only", "main", "dream/factory-lesson").split() == [
        "brain/wiki/index.md", "brain/wiki/lessons/" + next(
            p for p in git(f, "ls-tree", "-r", "--name-only", "dream/factory-lesson").split()
            if p.startswith("brain/wiki/lessons/") and "factory-lesson" in p).split("/")[-1], "brain/wiki/log.md"]


def test_dream_repo_writes_only_that_repos_brain(world, tmp_path):  # row 7
    f, repos = world(bare=True, alpha=brain_files("alpha"), beta=brain_files("beta"))
    sessions = tmp_path / "sessions"
    session(sessions, "a", repos["alpha"], note("alpha-note"))
    session(sessions, "b", repos["beta"], note("beta-note"))
    session(sessions, "f", f / "src", note("factory-note"))
    before = heads(f, *repos.values())
    r = hq_cmd("brain", "dream", "--repo", "alpha", *DREAM, "--sessions", str(sessions), cwd=f)
    assert r.returncode == 0, r.stdout + r.stderr
    branches = {p.name: git(p, "branch", "--list", "dream/*", "--format=%(refname:short)").split()
                for p in (f, *repos.values())}
    assert branches == {"f": [], "alpha": ["dream/alpha-note"], "beta": []}
    assert git(repos["alpha"], "diff", "--name-only", "main", "dream/alpha-note").split() == [
        "brain/MEMORY.md", "brain/memory/alpha-note.md"]
    assert [p.name for p in (tmp_path / "state" / "hq" / "dream").glob("*.json")] == [
        f"{hq.dream_state_stem(f)}--o__alpha.json"]
    assert heads(f, *repos.values()) == before


CONDUCTOR = """import json, os, subprocess, sys
if "--help" in sys.argv:
    print("usage: [--repo R] [--config C] [--jflow J] [--answer A] [--events {plain,json}]")
    sys.exit(0)
for top in json.loads(os.environ["LOCK_DIRS"]):
    for d, dirs, files in os.walk(top):
        for name in files + [""]:
            os.chmod(os.path.join(d, name), os.stat(os.path.join(d, name)).st_mode & ~0o222)
repo = sys.argv[sys.argv.index("--repo") + 1]
req = {"v": 1, "step": "spec", "kinds": ["lesson", "memory", "research"], "query": "pricing", "repo": repo}
out = subprocess.run([sys.executable, os.environ["HQ_PY"], "brain", "recall"], input=json.dumps(req), cwd=repo,
                     capture_output=True, text=True, check=True).stdout
open(os.environ["RECALL_OUT"], "w").write(out)
"""


def test_conduct_warms_the_target_repo_alone(world, tmp_path, monkeypatch):  # row 8
    f, repos = world(alpha=brain_files("alpha"), beta=brain_files("beta"))
    write(repos["alpha"], {"brain/wiki/research/new.md": page("research", "New", "pricing new page")})
    git(repos["alpha"], "add", "-A")
    git(repos["alpha"], "commit", "-qm", "new page")
    (tmp_path / "conductor.py").write_text(CONDUCTOR)
    monkeypatch.setenv("LOCK_DIRS", json.dumps([str(tmp_path / "cache")]))
    monkeypatch.setenv("HQ_PY", str(Path(hq.__file__)))
    monkeypatch.setenv("RECALL_OUT", str(tmp_path / "recall.json"))
    try:
        r = hq_cmd("conduct", "o/alpha#5", "--conductor", str(tmp_path / "conductor.py"), cwd=f)
        assert r.returncode == 0, r.stdout + r.stderr
    finally:
        lock(tmp_path / "cache", writable=True)
    refs = {e["ref"].split("#")[0] for e in json.loads((tmp_path / "recall.json").read_text())["entries"]}
    assert "alpha:brain/wiki/research/new.md" in refs and not any("beta" in ref for ref in refs)
    assert not list((tmp_path / "cache").rglob("o__beta-*"))  # no index of beta written
    assert git(repos["beta"], "status", "--porcelain") == ""
