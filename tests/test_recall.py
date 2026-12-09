"""hq brain recall, jflow's knowledge provider, and the brain lookup from connected repos (#207). These run the real
brain.py, from $HQ_BRAIN_SCRIPT or the hq-brain checkout beside this repo, since recall reads the index it builds."""
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from types import SimpleNamespace

import hq
import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
BRAIN_PY = next((p for p in (Path(os.environ.get("HQ_BRAIN_SCRIPT") or "/nonexistent"),
                             REPO.parent / "hq-brain" / "scripts" / "brain.py",
                             Path.home() / "Work" / "hq-brain" / "scripts" / "brain.py") if p.is_file()), None)
BRAIN_HAS_CUTOFF = BRAIN_PY is not None and "OR_BM25_RATIO" in BRAIN_PY.read_text(encoding="utf-8")
JFLOW = Path.home() / ".claude" / "skills" / "jflow" / "scripts" / "jflow.py"
pytestmark = pytest.mark.skipif(BRAIN_PY is None, reason="needs hq-brain's scripts/brain.py")


def page(kind, title, body, status="active", **fm):
    return "---\n" + yaml.safe_dump({"title": title, "kind": kind, "scope": "global", "status": status, **fm}) + \
        f"---\n\n# {title}\n\n{body}\n"


def write(base, files):
    for rel, text in files.items():
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_text(text)


def git_repo(path, origin):
    path.mkdir(parents=True, exist_ok=True)
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", f"https://github.com/{origin}"]):
        subprocess.run(["git", "-C", str(path), *args], check=True)
    return path


@pytest.fixture
def fac(tmp_path, monkeypatch):
    """Factory `f` with its own brain, connected repo o/app with memory/, an upstream brain `up`, people
    {alicegh: alice}, and an unconnected sibling repo o/other whose memory must never show."""
    for key, value in {"XDG_CACHE_HOME": tmp_path / "cache", "XDG_CONFIG_HOME": tmp_path / "config",
                       "XDG_STATE_HOME": tmp_path / "state", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(key, str(value))
    for key in ("HQ_ROOT", "HQ_BRAIN", "HQ_BRAIN_SCRIPT", "JFLOW_GH_LOCAL", "JFLOW_CONFIG"):
        monkeypatch.delenv(key, raising=False)
    own, up = tmp_path / "brain", tmp_path / "up"
    write(own, {"raw/src.md": page("raw", "Raw pricing", "pricing from a raw source"),
                "wiki/lessons/keep.md": page("lesson", "Pricing lesson", "## Fix\n\npricing tables need a test"),
                "wiki/lessons/old.md": page("lesson", "Retired pricing", "pricing once", status="retired"),
                "wiki/research/r.md": page("research", "Pricing research", "pricing studies"),
                "wiki/people/alice.md": page("preference", "alice's preferences",
                                             "## plain-tables\n\n- **Rule:** keep pricing tables plain\n\n"
                                             "## short-names\n\n- **Rule:** short names", person="alice"),
                "wiki/people/bob.md": page("preference", "bob's", "## b\n\n- **Rule:** pricing for bob", person="bob")})
    write(up, {"raw/r.md": "r\n", "wiki/lessons/u.md": page("lesson", "Upstream pricing", "pricing upstream")})
    (own / "scripts").mkdir()
    shutil.copy(BRAIN_PY, own / "scripts" / "brain.py")
    app = git_repo(tmp_path / "app", "o/app")
    write(app, {"memory/m.md": "# App memory\n\n## Pricing\n\npricing lives in app\n", "README.md": "app\n"})
    subprocess.run(["git", "-C", str(app), "add", "."], check=True)
    subprocess.run(["git", "-C", str(app), "commit", "-qm", "init"], check=True)
    other = git_repo(tmp_path / "other", "o/other")
    write(other, {"memory/secret.md": "# Secret\n\n## Pricing\n\nprivate pricing\n"})
    f = tmp_path / "f"
    f.mkdir()
    (f / "hq.yml").write_text(yaml.safe_dump({
        "schema_version": 1, "name": "f", "gate_label": "g", "gate_column": "c", "brain": str(own),
        "repos": ["o/app"], "upstream_brains": [str(up)], "people": {"alicegh": "alice"}}))
    return f, own, up, app


def hq_cmd(*args, cwd, stdin=None):
    return subprocess.run([sys.executable, str(Path(hq.__file__)), *args], capture_output=True, text=True, cwd=cwd,
                          input=stdin)


def recall(app, step, kinds, person=None, query="pricing"):
    req = {"v": 1, "step": step, "kinds": kinds, "query": query, "budget": 1500, "repo": str(app), "person": person}
    r = hq_cmd("brain", "recall", cwd=app, stdin=json.dumps(req))
    assert r.returncode == 0, r.stderr
    entries = json.loads(r.stdout)["entries"]
    assert all(set(e) == set(hq.RECALL_FIELDS) and all(isinstance(v, str) for v in e.values()) for e in entries)
    return entries


SPEC_KINDS = ["preference", "lesson", "memory", "research"]


def test_recall_spec_and_build(fac):  # row 1
    _, _, _, app = fac
    spec = recall(app, "spec", SPEC_KINDS, person="alicegh")
    assert [(e["kind"], e["ref"]) for e in spec[:2]] == [("preference", "wiki/people/alice.md#plain-tables"),
                                                         ("preference", "wiki/people/alice.md#short-names")]
    refs = {(e["layer"], e["ref"].split("#")[0]) for e in spec[2:]}
    assert refs == {("factory", "wiki/lessons/keep.md"), ("factory", "wiki/research/r.md"),
                    ("repo", "app:memory/m.md"), ("upstream:up", "upstream:up:wiki/lessons/u.md")}
    build = recall(app, "build", ["lesson", "memory"])
    assert {e["kind"] for e in build} == {"lesson", "memory"} and len(build) == 3


def snapshot(*roots):
    return {p: (p.stat().st_mtime_ns, p.stat().st_size) for r in roots for p in [r, *r.rglob("*")]}


def lock(*roots, mode=False):
    for r in roots:
        for p in [r, *r.rglob("*")]:
            p.chmod(p.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH) if not mode
                    else p.stat().st_mode | stat.S_IWUSR)


def test_recall_reads_warm_indexes_read_only(fac, tmp_path):  # row 4
    _, own, up, app = fac
    warm = recall(app, "build", ["lesson", "memory"])
    cache = tmp_path / "cache" / "hq"
    read_only = (own, up, cache)
    lock(*read_only)
    try:
        before = snapshot(*read_only)
        assert recall(app, "build", ["lesson", "memory"]) == warm
        assert snapshot(*read_only) == before  # no lock file, no journal, no cache write
        assert not any("other" in e["ref"] or "private" in e["text"] for e in warm)
    finally:
        lock(*read_only, mode=True)


def test_recall_without_an_index_reads_the_worktree_memory(fac, tmp_path):
    _, _, _, app = fac
    (app / "memory" / "plain.md").write_text("# Plain\n\nApplies when: pricing, with no sections\n")  # check-1 defect 4
    (app / "memory" / "gone.md").write_text("---\nstatus: retired\n---\n# Gone\n\npricing once\n\n## Pricing\n\npricing\n")
    (tmp_path / "cache").mkdir()
    lock(tmp_path / "cache")  # nothing warmed and nothing can be: the repo layer comes from the worktree itself
    try:
        found = recall(app, "build", ["memory"])
        assert [(e["layer"], e["ref"]) for e in found] == [("repo", "app:memory/m.md#Pricing"),
                                                           ("repo", "app:memory/plain.md")]
    finally:
        lock(tmp_path / "cache", mode=True)


def test_brain_and_learn_find_the_factory_from_a_connected_repo(fac):  # row 3
    _, _, _, app = fac
    tree = app.parent / "app-tree"
    subprocess.run(["git", "-C", str(app), "worktree", "add", "-q", str(tree)], check=True)
    for cwd in (app, tree):
        search = hq_cmd("brain", "search", "pricing", cwd=cwd)
        assert search.returncode == 0 and "wiki/lessons/keep.md" in search.stdout, search.stderr
        learn = hq_cmd("learn", "search", "pricing", cwd=cwd)
        assert learn.returncode == 0 and "keep.md" in learn.stdout, learn.stderr


CONDUCTOR = """import json, os, subprocess, sys
paths = json.loads(os.environ["WARM_PATHS"])
assert all(os.path.isfile(p) for p in paths), [p for p in paths if not os.path.isfile(p)]
for top in json.loads(os.environ["LOCK_DIRS"]):
    for d, dirs, files in os.walk(top):
        for name in files + [""]:
            os.chmod(os.path.join(d, name), os.stat(os.path.join(d, name)).st_mode & ~0o222)
repo = sys.argv[sys.argv.index("--repo") + 1]
req = {"v": 1, "step": "build", "kinds": ["lesson", "memory"], "query": "pricing", "budget": 1500, "repo": repo}
out = subprocess.run([sys.executable, os.environ["HQ_PY"], "brain", "recall"], input=json.dumps(req), cwd=repo,
                     capture_output=True, text=True, check=True).stdout
open(os.environ["RECALL_OUT"], "w").write(out)
"""


def test_conduct_warms_the_indexes_first(fac, tmp_path, monkeypatch):  # row 5
    f, own, up, _ = fac
    layers = hq.BrainLayers(SimpleNamespace(brain=None, brain_script=None), f)
    dbs = [own / ".hq" / "brain.db", layers.repo_root(create=False) / ".hq" / "brain.db",
           hq.mirror_path(up.resolve()) / ".hq" / "brain.db"]
    assert not any(p.exists() for p in dbs)
    (tmp_path / "conductor.py").write_text(CONDUCTOR)
    monkeypatch.setenv("WARM_PATHS", json.dumps([str(p) for p in dbs]))
    monkeypatch.setenv("LOCK_DIRS", json.dumps([str(own), str(tmp_path / "cache" / "hq")]))
    monkeypatch.setenv("HQ_PY", str(Path(hq.__file__)))
    monkeypatch.setenv("RECALL_OUT", str(tmp_path / "recall.json"))
    try:
        r = hq_cmd("conduct", "o/app#5", "--conductor", str(tmp_path / "conductor.py"), cwd=f)
        assert r.returncode == 0, r.stdout + r.stderr
    finally:
        lock(own, tmp_path / "cache" / "hq", mode=True)
    entries = json.loads((tmp_path / "recall.json").read_text())["entries"]
    assert {(e["layer"], e["ref"].split("#")[0]) for e in entries} == {
        ("factory", "wiki/lessons/keep.md"), ("repo", "app:memory/m.md"), ("upstream:up", "upstream:up:wiki/lessons/u.md")}


@pytest.mark.skipif(not JFLOW.is_file(), reason="needs the installed jflow skill")
def test_jflow_recall_runs_hq_brain_recall(fac, tmp_path, monkeypatch):  # row 9
    f, _, _, app = fac
    shutil.copy(REPO / "roster.yml", f / "roster.yml")
    for directory in ("agents", "harnesses"):
        shutil.copytree(REPO / directory, f / directory)
    (f / ".hq").mkdir()
    (f / ".hq" / "repos.yml").write_text(f"o/app: {app}\n")
    assert hq_cmd("seats", "sync", cwd=f).returncode == 0
    assert json.loads((app / ".jflow" / "config.json").read_text())["knowledge"] == {"command": ["hq", "brain", "recall"]}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "hq").write_text(f"#!{sys.executable}\nimport runpy, sys\nsys.path.insert(0, {str(REPO / 'cli')!r})\n"
                                f"runpy.run_path({str(Path(hq.__file__))!r}, run_name='__main__')\n")
    (bin_dir / "hq").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    r = subprocess.run([sys.executable, str(JFLOW), "recall", "test-slug", "--step", "spec", "--query", "pricing",
                        "--person", "alicegh", "--repo", str(app)], capture_output=True, text=True, cwd=app)
    assert r.returncode == 0 and r.stdout.startswith("# Knowledge for spec:"), r.stdout + r.stderr
    assert r.stdout.split("\n## ", 2)[1].startswith("alice: plain-tables")
    [record] = [json.loads(line) for line in (app / ".jflow" / "test-slug" / "run.jsonl").read_text().splitlines()]
    assert record["step"] == "retrieval" and record["status"] == "ok" and record["entries"]


def test_recall_refuses_a_repo_two_factories_list(fac, tmp_path, monkeypatch):  # check-1 defect 1
    f, own, _, app = fac
    (tmp_path / "g").mkdir()
    shutil.copy(f / "hq.yml", tmp_path / "g" / "hq.yml")
    monkeypatch.setenv("HQ_BRAIN", str(own))
    r = hq_cmd("brain", "recall", cwd=app, stdin=json.dumps({"v": 1, "step": "build", "kinds": ["lesson"],
                                                              "query": "pricing", "repo": str(app)}))
    assert r.returncode == 1 and "more than one hq instance" in r.stderr and not r.stdout


def test_read_only_recall_skips_a_remapped_repos_old_rows(fac, tmp_path):  # check-1 defect 2
    f, own, _, app = fac
    assert any("pricing lives in app" in e["text"] for e in recall(app, "build", ["memory"]))
    new = git_repo(tmp_path / "app2", "else/app")
    write(new, {"memory/n.md": "# New\n\n## Pricing\n\npricing NEW_REPO\n"})
    (f / "hq.yml").write_text((f / "hq.yml").read_text().replace("o/app", "else/app"))
    (f / ".hq").mkdir()
    (f / ".hq" / "repos.yml").write_text(f"else/app: {new}\n")
    lock(own, tmp_path / "cache" / "hq")
    try:
        texts = [e["text"] for e in recall(new, "build", ["memory"])]
    finally:
        lock(own, tmp_path / "cache" / "hq", mode=True)
    assert any("NEW_REPO" in t for t in texts) and not any("pricing lives in app" in t for t in texts)


def test_relative_upstream_resolves_in_a_factory_worktree(fac, tmp_path):  # check-1 defect 3
    f, _, up, _ = fac
    (f / "hq.yml").write_text((f / "hq.yml").read_text().replace(str(up), "../up"))
    git_repo(f, "o/f")
    subprocess.run(["git", "-C", str(f), "add", "."], check=True)
    subprocess.run(["git", "-C", str(f), "commit", "-qm", "f"], check=True)
    tree = tmp_path / "elsewhere" / "tree"
    subprocess.run(["git", "-C", str(f), "worktree", "add", "-q", "-b", "run", str(tree)], check=True)
    assert "upstream:up" in {e["layer"] for e in recall(tree, "build", ["lesson"])}


@pytest.mark.parametrize("layer, kind", [("factory", "lesson"), ("repo", "memory"), ("upstream:up", "lesson")])
def test_recall_cutoff_matches_brain_search_in_each_layer(fac, layer, kind):  # #277 row 2
    f, own, up, app = fac
    # Four topic words (alpha, beta, gamma, delta; delta is OOV) plus expanded stopwords (how, does, about, because):
    # strong matches 3 of 4; noise_one matches 1 (fails IDF floor); low_bm25 matches 2 diluted by filler (fails 55%
    # BM25 ratio); noise_stop matches only expanded stopwords.
    filler = " ".join(f"pad{i}" for i in range(90))
    docs = {
        "strong.md": ("Strong", "## Strong\n\nalpha beta gamma"),
        "noise_one.md": ("Noise one", "## One\n\nalpha zeta eta theta"),
        "low_bm25.md": ("Low bm25", f"## Diluted\n\nalpha beta {filler}"),
        "noise_stop.md": ("Stopwords", "## Stop\n\nhow does about because"),
        "other1.md": ("Other 1", "## A\n\nomega sigma"),
        "other2.md": ("Other 2", "## B\n\ntau upsilon"),
    }
    if layer == "repo":
        write(app, {f"memory/{name}": f"# {title}\n\n{body}\n" for name, (title, body) in docs.items()})
    else:
        target = own if layer == "factory" else up
        write(target, {f"wiki/lessons/{name}": page("lesson", title, body) for name, (title, body) in docs.items()})
    query = "how does about because alpha beta gamma delta"
    got = [e["ref"].removeprefix(f"{layer}:") if layer.startswith("upstream:") else e["ref"]
           for e in recall(app, "build", [kind], query=query) if e["layer"] == layer]
    assert len(got) == 1 and got[0].endswith("strong.md#Strong"), got
    if BRAIN_HAS_CUTOFF:
        layers = hq.BrainLayers(SimpleNamespace(brain=None, brain_script=None), f)
        if layer == "repo":
            root, extra = layers.repo_root(), layers.projects()
        else:
            root, extra = (own if layer == "factory" else up), ["--no-projects"]
        r = subprocess.run([sys.executable, "-B", str(BRAIN_PY), "--root", str(root), "search", "--json", *extra,
                            "--kind", kind, "--limit", str(hq.RECALL_LIMIT), "--", query],
                           capture_output=True, text=True, check=True)
        assert got == [h["ref"] for h in json.loads(r.stdout)]
