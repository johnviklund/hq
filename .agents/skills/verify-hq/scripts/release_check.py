"""Offline release-compatibility verification for `verify-hq` `control release` (#313).

Standard library only. Archives HEAD of `hq` into one wheel, extracts explicit isolated revisions of
Conductor and JFlow from local git repositories (never host skill installs), installs the wheel into fresh
virtual environments on host Python and Python 3.9 by default, and executes three offline layers:
  1. JFlow alone, including UTC `Z` timestamp handling in `summary`.
  2. Conductor + JFlow via Conductor's `verify.py` (non-zero executed checks, zero skips).
  3. Installed HQ across two differently configured factories with disposable bare git remotes:
     stop at a wait point, fixture upgrade alongside, resume on original pins, independent check,
     fresh run on upgraded pins, changed-digest and missing-pin refusal, and incompatible-tool refusal.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import hqverify as hv

OFFLINE_GH_SCRIPT = r"""#!/usr/bin/env python3
import json
import os
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path

state_path = Path(os.environ["GH_STATE"])
args = sys.argv[1:]
if os.environ.get("GH_LOG"):
    with open(os.environ["GH_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps([args, os.environ.get("JFLOW_GH_LOCAL")]) + "\n")

if args[:2] == ["auth", "status"]:
    print("github.com\n  Logged in to github.com account tester")
    sys.exit(0)

state = json.loads(state_path.read_text(encoding="utf-8"))
repos = state.setdefault("repos", {})


def save():
    state_path.write_text(json.dumps(state, indent=1), encoding="utf-8")


def origin_ref_sha(repo_data, ref):
    remote = repo_data.get("bare_remote")
    if remote and Path(remote).is_dir():
        rev = subprocess.run(["git", "-C", remote, "rev-parse", "--verify", "-q", f"refs/heads/{ref}"],
                             capture_output=True, text=True)
        if rev.returncode == 0 and rev.stdout.strip():
            return rev.stdout.strip()
    rev = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], capture_output=True, text=True)
    return rev.stdout.strip() if rev.returncode == 0 else None


def pr_view(nwo, repo_data, p):
    head = p.get("head")
    if isinstance(head, dict):
        head_out = dict(head)
        head_out.setdefault("sha", origin_ref_sha(repo_data, head_out.get("ref") or ""))
        head_out.setdefault("repo", {"full_name": nwo})
    else:
        ref = str(head or "")
        head_out = {"ref": ref, "sha": origin_ref_sha(repo_data, ref), "repo": {"full_name": nwo}}
    base = p.get("base")
    base_out = dict(base) if isinstance(base, dict) else {"ref": str(base or "main"), "repo": {"full_name": nwo}}
    base_out.setdefault("repo", {"full_name": nwo})
    return {
        **p,
        "state": p.get("state", "open"),
        "merged": bool(p.get("merged") or p.get("merged_at")),
        "merged_at": p.get("merged_at"),
        "draft": p.get("draft", True),
        "head": head_out,
        "base": base_out,
    }


def current_repo_nwo():
    if "--repo" in args:
        return args[args.index("--repo") + 1]
    res = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True)
    url = res.stdout.strip() if res.returncode == 0 else ""
    for nwo, data in repos.items():
        if data.get("bare_remote") and Path(data["bare_remote"]).resolve() == Path(url).resolve():
            return nwo
    return next(iter(repos), "org/alpha")


if args[:2] == ["pr", "ready"]:
    num = int(args[2])
    nwo = current_repo_nwo()
    repo_data = repos[nwo]
    for p in repo_data.setdefault("pulls", []):
        if p["number"] == num:
            p["draft"] = False
            save()
            sys.exit(0)
    sys.exit(print(f"gh: pull request #{num} not found", file=sys.stderr) or 1)

if args[:2] == ["issue", "view"]:
    num = str(args[2])
    nwo = current_repo_nwo()
    issue = repos.get(nwo, {}).get("issues", {}).get(num)
    if not issue:
        sys.exit(print("gh: Not Found (HTTP 404)", file=sys.stderr) or 1)
    out = {"number": int(num), "title": issue.get("title", ""), "body": issue.get("body", ""),
           "labels": [{"name": lbl} if isinstance(lbl, str) else lbl for lbl in issue.get("labels", [])]}
    print(json.dumps(out))
    sys.exit(0)

if args[:1] != ["api"]:
    sys.exit(print(f"gh: unsupported offline command {args}", file=sys.stderr) or 1)

raw_path = args[1]
path = raw_path.split("?")[0]
query = dict(q.split("=", 1) for q in (raw_path.split("?") + [""])[1].split("&") if q and "=" in q)
if "{owner}/{repo}" in path:
    path = path.replace("{owner}/{repo}", current_repo_nwo())
method = args[args.index("-X") + 1] if "-X" in args else "GET"
body = json.loads(sys.stdin.read()) if "--input" in args else None

if path == "user":
    print(json.dumps({"login": state.get("user", "tester")}))
    sys.exit(0)

m = re.fullmatch(r"repos/([^/]+/[^/]+)(?:/(issues|pulls)(?:/(\d+)(/comments|/timeline|/labels(?:/(.+))?)?)?)?", path)
if not m or m[1] not in repos:
    sys.exit(print(f"gh: Not Found (HTTP 404): {path}", file=sys.stderr) or 1)

nwo = m[1]
repo_data = repos[nwo]
if not m[2]:
    out = {"full_name": nwo, "private": bool(repo_data.get("private", True)),
           "visibility": "private" if repo_data.get("private", True) else "public", "default_branch": "main"}
elif m[2] == "pulls" and method == "POST":
    pulls = repo_data.setdefault("pulls", [])
    num = max([6, *(p["number"] for p in pulls)]) + 1
    rec = dict(body or {}, number=num, head=str((body or {}).get("head", "")).split(":")[-1])
    pulls.append(rec)
    out = pr_view(nwo, repo_data, rec)
elif m[2] == "pulls" and m[3]:
    p = next((x for x in repo_data.setdefault("pulls", []) if x["number"] == int(m[3])), None)
    if p is None:
        sys.exit(print("gh: Not Found (HTTP 404)", file=sys.stderr) or 1)
    if method == "PATCH" and isinstance(body, dict):
        p.update(body)
    out = pr_view(nwo, repo_data, p)
elif m[2] == "pulls":
    out = []
    for p in repo_data.setdefault("pulls", []):
        view = pr_view(nwo, repo_data, p)
        head_repo = view["head"].get("repo")
        owner = head_repo["full_name"].split("/")[0] if isinstance(head_repo, dict) and head_repo.get("full_name") else ""
        if not query.get("head") or f"{owner}:{view['head']['ref']}" == query.get("head"):
            out.append(view)
elif m[4] == "/timeline":
    out = repo_data.get("timeline", {}).get(m[3], [])
elif m[4] and m[4].startswith("/labels"):
    issue = repo_data["issues"][m[3]]
    labels = issue.setdefault("labels", [])
    if method == "POST":
        for name in (body or {}).get("labels", []):
            if name not in labels:
                labels.append(name)
    elif method == "DELETE" and m[5]:
        name = urllib.parse.unquote(m[5])
        if name in labels:
            labels.remove(name)
    out = [{"name": lbl} for lbl in labels]
elif m[4] == "/comments":
    comments = repo_data.setdefault("comments", {}).setdefault(m[3], [])
    if body is not None:
        cid = sum(len(v) for v in repo_data.setdefault("comments", {}).values()) + 1
        item = {"id": cid, "created_at": f"2026-12-21T00:{cid:02d}:00Z", "body": body["body"],
                "user": {"login": state.get("user", "tester")}}
        comments.append(item)
        out = item
    else:
        out = comments
elif m[3]:
    issue = repo_data.get("issues", {}).get(m[3])
    if not issue:
        sys.exit(print("gh: Not Found (HTTP 404)", file=sys.stderr) or 1)
    out = {**issue, "number": int(m[3]),
           "labels": [{"name": lbl} if isinstance(lbl, str) else lbl for lbl in issue.get("labels", [])]}
else:
    out = [{**v, "number": int(k)} for k, v in repo_data.get("issues", {}).items()]

save()
print(json.dumps(out))
"""

PROOF_TABLE = (
    "## Proof\n"
    "| # | Claim | Surface | Check | Pass signal | Kind | Base |\n"
    "|---|---|---|---|---|---|---|\n"
    "| 1 | one | cli | echo one | one | new | red |\n"
    "| 2 | two | cli | echo two | two | new | red |\n"
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _parse_repos_yml(path: Path) -> dict[str, Path]:
    """Minimal key: path parser for `.hq/repos.yml` (standard library only)."""
    if not path.is_file():
        return {}
    out: dict[str, Path] = {}
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, val = line.split(":", 1)
        key, val = key.strip().strip("'\""), val.strip().strip("'\"")
        if key and val:
            out[key.casefold()] = (path.parent.parent / Path(val).expanduser()).resolve()
    return out


def _main_repo_checkout() -> Path:
    res = subprocess.run(
        ["git", "-C", str(hv.REPO), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    if res.returncode == 0 and res.stdout.strip():
        common = Path(res.stdout.strip())
        if common.name == ".git":
            return common.parent
    return hv.REPO.resolve()


def _resolve_skill_repo(kind: str, explicit: str | None) -> Path:
    """Locate the local git repository for Conductor or JFlow without ever falling back to host skills."""
    nwo = "johnviklund/conductor" if kind == "conductor" else "johnviklund/j-skills"
    dirname = "conductor" if kind == "conductor" else "j-skills"
    if explicit:
        cand = Path(explicit).expanduser().resolve()
        if not (cand / ".git").exists():
            raise hv.Fail(f"--{kind}-repo does not point to a git checkout: {explicit}")
        return cand
    bases = list(dict.fromkeys([hv.REPO.resolve(), _main_repo_checkout()]))
    for base in bases:
        mapped = _parse_repos_yml(base / ".hq" / "repos.yml").get(nwo)
        if mapped and (mapped / ".git").exists():
            return mapped
    for base in bases:
        for cand in (base.parent / dirname, Path.home() / dirname):
            if (cand / ".git").exists():
                return cand.resolve()
    raise hv.Fail(f"cannot find local {nwo} git checkout; pass --{kind}-repo PATH")


def _resolve_git_commit(repo: Path, rev: str, label: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", f"{rev}^{{commit}}"],
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    sha = proc.stdout.strip()
    if proc.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", sha):
        detail = hv.mask((proc.stderr or proc.stdout).strip())
        raise hv.Fail(f"{label} revision {rev!r} not found in {repo}: {detail}")
    return sha


def _extract_skill_revision(repo: Path, commit: str, dest: Path, kind: str) -> dict:
    """Extract an explicit git revision of Conductor or JFlow into an isolated folder outside every source tree."""
    dest.mkdir(parents=True, exist_ok=True)
    tar_path = dest.parent / f"{dest.name}.tar"
    arch = subprocess.run(
        ["git", "-C", str(repo), "archive", "--format=tar", "-o", str(tar_path), commit],
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    if arch.returncode != 0:
        raise hv.Fail(f"git archive failed for {kind}@{commit}: {hv.mask((arch.stderr or arch.stdout).strip())}")
    with tarfile.open(tar_path, "r:") as tf:
        for member in tf.getmembers():
            # Skip symlinks (such as skills/conductor -> ../.github/skills/conductor) so extraction stays strictly isolated.
            if member.issym() or member.islnk():
                continue
            extra = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
            tf.extract(member, dest, **extra)
    tar_path.unlink(missing_ok=True)

    script_name = "conductor.py" if kind == "conductor" else "jflow.py"
    candidates = [
        dest / ".github" / "skills" / kind / "scripts" / script_name,
        dest / "skills" / kind / "scripts" / script_name,
        dest / kind / "scripts" / script_name,
        dest / "scripts" / script_name,
    ]
    script = next((p for p in candidates if p.is_file()), None)
    if script is None:
        raise hv.Fail(f"isolated {kind}@{commit} missing {script_name} under expected skill paths")
    skill_root = script.parent.parent
    out = {
        "commit": commit,
        "skill_root": skill_root,
        "scripts_dir": script.parent,
        "script": script.resolve(),
        "sha256": _sha256(script),
    }
    if kind == "conductor":
        verify_py = script.parent / "verify.py"
        if not verify_py.is_file():
            raise hv.Fail(f"isolated conductor@{commit} is missing required verify.py at {verify_py}")
        out["verify_py"] = verify_py.resolve()
        fake_cli = script.parent / "tests" / "fake_cli.py"
        if not fake_cli.is_file():
            raise hv.Fail(f"isolated conductor@{commit} is missing tests/fake_cli.py needed for offline release verification")
        out["fake_cli"] = fake_cli.resolve()
    return out


def _make_upgraded_copy(src_skill_root: Path, dst_dir: Path, script_name: str, marker: str) -> Path:
    """Copy an isolated skill folder alongside and append an inert comment so its path and SHA-256 differ."""
    shutil.copytree(src_skill_root, dst_dir)
    script = (dst_dir / "scripts" / script_name).resolve()
    script.write_text(script.read_text(encoding="utf-8") + f"\n# {marker}\n", encoding="utf-8")
    return script


def _run_layer1_jflow(venv_py: Path, jflow_script: Path, run_dir: Path, env: dict) -> dict:
    """Layer 1: JFlow alone with `seat`, `next --json --meta`, and UTC `Z` `summary`."""
    l1 = run_dir / "layer1"
    repo = l1 / "repo"
    repo.mkdir(parents=True)
    utc_env = {**env, "TZ": "UTC", "GIT_AUTHOR_DATE": "2026-12-21T12:00:00Z", "GIT_COMMITTER_DATE": "2026-12-21T12:00:00Z"}
    utc_env.pop("JFLOW_CONFIG", None)
    utc_env.pop("JFLOW_GH_LOCAL", None)

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                              env=utc_env, stdin=subprocess.DEVNULL, timeout=30)

    git("init", "-q", "-b", "main")
    (repo / "README.md").write_text("layer1\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "init")
    head = git("rev-parse", "HEAD").stdout.strip()
    spec_dir = repo / ".jflow" / "demo"
    spec_dir.mkdir(parents=True)
    (spec_dir / "spec.md").write_text(
        f"# demo\nStatus: ready\nBase: {head}\n\n## Constraints\n\n{PROOF_TABLE}",
        encoding="utf-8",
    )
    git("add", "-A")
    git("commit", "-q", "-m", "spec")
    commit_iso = git("log", "-1", "--format=%cI", "--", ".jflow/demo/spec.md").stdout.strip()

    checks: dict[str, dict] = {}
    seat_p = subprocess.run([str(venv_py), str(jflow_script), "seat", "build", "--repo", str(repo)],
                            capture_output=True, text=True, cwd=l1, env=utc_env, stdin=subprocess.DEVNULL, timeout=60)
    seat_ok = False
    if seat_p.returncode == 0:
        try:
            seat_data = json.loads(seat_p.stdout)
            seat_ok = all(isinstance(seat_data.get(k), str) and seat_data[k].strip() for k in ("model", "vendor", "effort"))
        except ValueError:
            seat_data = {}
    else:
        seat_data = {}
    checks["seat"] = {"ok": seat_ok, "model": seat_data.get("model"), "vendor": seat_data.get("vendor")}

    next_p = subprocess.run([str(venv_py), str(jflow_script), "next", "demo", "--json", "--meta", "--repo", str(repo)],
                            capture_output=True, text=True, cwd=l1, env=utc_env, stdin=subprocess.DEVNULL, timeout=60)
    next_ok = False
    spec_sha = None
    if next_p.returncode == 0:
        try:
            next_data = json.loads(next_p.stdout)
            meta = next_data.get("meta") if isinstance(next_data, dict) else None
            spec_sha = meta.get("spec_sha256") if isinstance(meta, dict) else None
            next_ok = next_data.get("step") == "build" and isinstance(spec_sha, str) and bool(spec_sha.strip())
        except ValueError:
            pass
    checks["next_meta"] = {"ok": next_ok, "spec_sha256": spec_sha}

    sum_p = subprocess.run([str(venv_py), str(jflow_script), "summary", "demo", "--json", "--repo", str(repo)],
                           capture_output=True, text=True, cwd=l1, env=utc_env, stdin=subprocess.DEVNULL, timeout=60)
    sum_ok = False
    sum_hours = None
    if sum_p.returncode == 0:
        try:
            sum_data = json.loads(sum_p.stdout)
            sum_hours = sum_data.get("hours_spec_to_end")
            sum_ok = isinstance(sum_data, dict) and commit_iso.endswith("Z") and isinstance(sum_hours, (int, float))
        except ValueError:
            pass
    checks["summary_utc_z"] = {
        "ok": sum_ok,
        "commit_iso": commit_iso,
        "hours": sum_hours,
        **({} if sum_ok else {"returncode": sum_p.returncode, "stderr": sum_p.stderr.strip()[-400:]}),
    }
    return {"ok": all(c["ok"] for c in checks.values()), "checks": checks}


def _run_layer2_conductor(venv_py: Path, verify_py: Path, jflow_script: Path, run_dir: Path, env: dict) -> dict:
    """Layer 2: Conductor + JFlow via verify.py, requiring non-zero executed checks and zero skips."""
    l2 = run_dir / "layer2"
    l2.mkdir(parents=True)
    l2_env = {**env, "CONDUCTOR_JFLOW": str(jflow_script)}
    l2_env.pop("JFLOW_CONFIG", None)
    l2_env.pop("JFLOW_GH_LOCAL", None)
    cmd = [str(venv_py), str(verify_py), "--jflow", str(jflow_script)]
    if (verify_py.parent / "tests" / "test_verify.py").is_file():
        cmd += ["--pattern", "test_verify.py"]
    else:
        cmd += ["--standalone"]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, cwd=l2, env=l2_env, stdin=subprocess.DEVNULL, timeout=300,
    )
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    m = re.search(r"Summary:\s*executed_integration=(\d+),\s*skipped=(\d+)", combined)
    executed = int(m.group(1)) if m else 0
    skipped = int(m.group(2)) if m else -1
    ok = proc.returncode == 0 and m is not None and executed > 0 and skipped == 0
    out = {"ok": ok, "returncode": proc.returncode, "executed_integration": executed, "skipped": skipped}
    if not ok:
        out["tail"] = combined.strip()[-1000:]
    return out


def _seed_factory(hq_bin: Path, root: Path, *, name: str, repo: str, repo_checkout: Path,
                  gate_label: str, gate_column: str, owner: str, build_model: str, build_effort: str,
                  with_brain: bool, env: dict) -> None:
    subprocess.run([str(hq_bin), "init", str(root)], check=True, capture_output=True, text=True,
                   env=env, stdin=subprocess.DEVNULL, timeout=60)
    (root / "hq.yml").write_text(
        f"schema_version: 1\nname: {name}\ngate_label: {gate_label}\ngate_column: {gate_column}\n"
        f"jev: false\nhosted_agents: false\nowners: [{owner}]\nrepos:\n- {repo}\n"
        "lanes:\n  jflow:\n    description: code changes\n    steps: [spec, build, check, done]\n"
        "default_lane: jflow\n",
        encoding="utf-8",
    )
    (root / "agents").mkdir(exist_ok=True)
    (root / "agents" / "builder.yml").write_text("job: Builds\nskill: jflow\nsteps: [spec, build, done]\n", encoding="utf-8")
    (root / "agents" / "checker.yml").write_text("job: Checks\nskill: jflow\nsteps: [check]\n", encoding="utf-8")
    (root / "harnesses").mkdir(exist_ok=True)
    (root / "harnesses" / "claude-code.yml").write_text(
        "name: Claude Code\nwake: [session]\ncommand: claude -p\nruns_on: local\npays_from: sub\n"
        "models:\n  anthropic: [claude-opus-5-5, claude-sonnet-5-5]\nsecrets: []\n",
        encoding="utf-8",
    )
    (root / "harnesses" / "codex.yml").write_text(
        "name: Codex\nwake: [session]\ncommand: codex exec\nruns_on: local\npays_from: sub\n"
        "models:\n  openai: [gpt-6.1-sol]\nsecrets: []\n",
        encoding="utf-8",
    )
    (root / "roster.yml").write_text(
        "schema_version: 1\ndifferent_vendors: true\nseats:\n"
        f"  spec:\n    role: builder\n    harness: claude-code\n    model: {build_model}\n"
        f"    vendor: anthropic\n    effort: {build_effort}\n    fallback: null\n"
        f"  build:\n    role: builder\n    harness: claude-code\n    model: {build_model}\n"
        f"    vendor: anthropic\n    effort: {build_effort}\n    fallback: null\n"
        f"  check:\n    role: checker\n    harness: codex\n    model: gpt-6.1-sol\n"
        f"    vendor: openai\n    effort: {build_effort}\n    fallback: null\n",
        encoding="utf-8",
    )
    (root / ".github" / "CODEOWNERS").parent.mkdir(parents=True, exist_ok=True)
    (root / ".github" / "CODEOWNERS").write_text(
        f"/hq.yml @{owner}\n/roster.yml @{owner}\n/routing.yml @{owner}\n/.github/ @{owner}\n",
        encoding="utf-8",
    )
    (root / ".hq").mkdir(exist_ok=True)
    (root / ".hq" / "repos.yml").write_text(f"{repo}: {repo_checkout}\n", encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin", f"git@github.com:org/{name}-factory.git"],
                 ["add", "."], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
                       env=env, stdin=subprocess.DEVNULL, timeout=30)
    if with_brain:
        subprocess.run([str(hq_bin), "--root", str(root), "brain", "init"], check=True, capture_output=True,
                       text=True, env=env, stdin=subprocess.DEVNULL, timeout=60)


def _create_repo_with_bare_remote(remote: Path, checkout: Path, env: dict) -> str:
    remote.parent.mkdir(parents=True, exist_ok=True)
    checkout.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(remote)], check=True,
                   capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30)
    subprocess.run(["git", "init", "-q", "-b", "main", str(checkout)], check=True,
                   capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30)
    subprocess.run(["git", "-C", str(checkout), "remote", "add", "origin", str(remote)], check=True,
                   capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30)
    (checkout / "AGENTS.md").write_text("# demo repo\n", encoding="utf-8")
    (checkout / "README.md").write_text("demo\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(checkout), "add", "-A"], check=True, capture_output=True, text=True,
                   env=env, stdin=subprocess.DEVNULL, timeout=30)
    subprocess.run(["git", "-C", str(checkout), "commit", "-qm", "init"], check=True, capture_output=True, text=True,
                   env=env, stdin=subprocess.DEVNULL, timeout=30)
    subprocess.run(["git", "-C", str(checkout), "push", "-q", "-u", "origin", "main"], check=True,
                   capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30)
    return subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30).stdout.strip()


def _record_spec_offline(venv_py: Path, jflow_script: Path, checkout: Path, issue_num: int,
                         base_sha: str, ask_first: str, env: dict) -> None:
    spec_file = checkout.parent / f"spec-{issue_num}.md"
    spec_file.write_text(
        f"# issue-{issue_num}\nStatus: ready\nBase: {base_sha}\n\n"
        f"## Problem\nRelease verification issue #{issue_num}.\n\n"
        f"## Goals\n1. Complete offline issue #{issue_num}.\n\n"
        f"## Non-goals\n- Live network calls.\n\n"
        f"## Constraints\n- Ask first: {ask_first}\n- Gate: none\n\n"
        f"{PROOF_TABLE}\n"
        f"## Human checks\n- none\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [str(venv_py), str(jflow_script), "record", f"#{issue_num}", "spec",
         "--file", str(spec_file), "--model", "claude-opus-5-5", "--effort", "high", "--repo", str(checkout)],
        capture_output=True, text=True, cwd=checkout.parent, env=env, stdin=subprocess.DEVNULL, timeout=60,
    )
    if proc.returncode != 0:
        raise hv.Fail(f"failed to seed spec for #{issue_num}: {hv.mask((proc.stderr or proc.stdout).strip()[-500:])}")


def _compat_record_valid(rec: dict, expected_py_ver: str) -> bool:
    if not isinstance(rec, dict) or rec.get("schema_version") != 1:
        return False
    ts = rec.get("recorded_at")
    if not isinstance(ts, str) or not ts.endswith("Z"):
        return False
    py = rec.get("python") or {}
    cfg = rec.get("jflow_config") or {}
    hq_info = rec.get("hq") or {}
    cond = rec.get("conductor") or {}
    jf = rec.get("jflow") or {}
    caps = jf.get("capabilities") or {}
    return bool(
        py.get("version") == expected_py_ver
        and isinstance(cfg.get("sha256"), str) and len(cfg["sha256"]) == 64
        and isinstance(hq_info.get("version"), str) and hq_info["version"]
        and isinstance(hq_info.get("install_identity"), str) and hq_info["install_identity"]
        and isinstance(hq_info.get("sha256"), str) and len(hq_info["sha256"]) == 64
        and isinstance(cond.get("path"), str) and cond["path"]
        and (cond.get("commit") or (isinstance(cond.get("sha256"), str) and len(cond["sha256"]) == 64))
        and isinstance(jf.get("path"), str) and jf["path"]
        and (jf.get("commit") or (isinstance(jf.get("sha256"), str) and len(jf["sha256"]) == 64))
        and caps.get("seat") is True and caps.get("next_meta") is True
    )


def _run_layer3_hq(venv_dir: Path, venv_py: Path, hq_bin: Path, run_dir: Path, py_ver: str,
                   cond_v1: dict, jflow_v1: dict, base_env: dict) -> dict:
    """Layer 3: Two differently configured HQ factories, stop -> upgrade -> resume -> independent check,
    fresh run on upgraded pins, changed-digest/missing-pin refusal, and incompatible-tool refusal."""
    l3 = run_dir / "layer3"
    bin_dir = l3 / "bin"
    bin_dir.mkdir(parents=True)
    shell = "/bin/sh" if os.access("/bin/sh", os.X_OK) else (shutil.which("sh") or "/bin/sh")
    for name, target in (("git", shutil.which("git")), ("env", shutil.which("env")),
                         ("python3", str(venv_py)), ("sh", shell)):
        if target:
            (bin_dir / name).symlink_to(target)
    for name in ("claude", "codex", "copilot", "agy", "claude-agent-acp", "codex-acp"):
        (bin_dir / name).symlink_to(cond_v1["fake_cli"])
    gitleaks = bin_dir / "gitleaks"
    gitleaks.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    gitleaks.chmod(0o755)
    gh_bin = bin_dir / "gh"
    gh_bin.write_text(OFFLINE_GH_SCRIPT, encoding="utf-8")
    gh_bin.chmod(0o755)

    alpha_remote = l3 / "remotes" / "org" / "alpha.git"
    beta_remote = l3 / "remotes" / "org" / "beta.git"
    alpha_repo = l3 / "work" / "alpha"
    beta_repo = l3 / "work" / "beta"
    alpha_fac = l3 / "factories" / "alpha"
    beta_fac = l3 / "factories" / "beta"

    gh_state_path = l3 / "gh-state.json"
    fake_log = l3 / "fake-cli.jsonl"
    fake_scenario = l3 / "scenario.json"
    fake_scenario.write_text(json.dumps({"target": "#1", "submit_approach": True, "checks": [["PROVED", "PROVED"]]}),
                             encoding="utf-8")

    # Isolated PATH: venv/bin + layer3/bin only (no host gh, no slirp4netns, no bwrap).
    l3_env = {
        **base_env,
        "PATH": f"{venv_dir / 'bin'}{os.pathsep}{bin_dir}",
        "GH_STATE": str(gh_state_path),
        "GH_LOG": str(l3 / "gh-calls.jsonl"),
        "FAKE_LOG": str(fake_log),
        "FAKE_SCENARIO": str(fake_scenario),
        "USER": "tester",
    }
    l3_env.pop("JFLOW_CONFIG", None)
    l3_env.pop("JFLOW_GH_LOCAL", None)

    alpha_head = _create_repo_with_bare_remote(alpha_remote, alpha_repo, l3_env)
    _create_repo_with_bare_remote(beta_remote, beta_repo, l3_env)
    gh_state_path.write_text(json.dumps({
        "user": "tester",
        "repos": {
            "org/alpha": {
                "private": False,
                "bare_remote": str(alpha_remote),
                "issues": {
                    "1": {"title": "Stop upgrade resume", "state": "open", "labels": ["ready-for-agent"], "body": ""},
                    "2": {"title": "Fresh after upgrade", "state": "open", "labels": ["ready-for-agent"], "body": ""},
                    "3": {"title": "Pin tamper and missing", "state": "open", "labels": ["ready-for-agent"], "body": ""},
                    "4": {"title": "Incompatible tool", "state": "open", "labels": ["ready-for-agent"], "body": ""},
                },
                "pulls": [],
                "comments": {},
            },
            "org/alpha-factory": {"private": False, "issues": {}, "pulls": [], "comments": {}},
            "org/beta-factory": {"private": False, "issues": {}, "pulls": [], "comments": {}},
            "org/beta": {
                "private": False,
                "bare_remote": str(beta_remote),
                "issues": {"1": {"title": "Beta check", "state": "open", "labels": ["ready-for-agent"], "body": ""}},
                "pulls": [],
                "comments": {},
            },
        },
    }, indent=1), encoding="utf-8")

    _seed_factory(hq_bin, alpha_fac, name="alpha", repo="org/alpha", repo_checkout=alpha_repo,
                  gate_label="needs-human", gate_column="Escalated", owner="tester",
                  build_model="claude-opus-5-5", build_effort="high", with_brain=False, env=l3_env)
    _seed_factory(hq_bin, beta_fac, name="beta", repo="org/beta", repo_checkout=beta_repo,
                  gate_label="needs-approval", gate_column="Waiting", owner="reviewer",
                  build_model="claude-sonnet-5-5", build_effort="medium", with_brain=True, env=l3_env)

    # Verify both differently configured factories.
    alpha_chk = subprocess.run([str(hq_bin), "--root", str(alpha_fac), "check", "all"],
                               capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=60)
    beta_chk = subprocess.run([str(hq_bin), "--root", str(beta_fac), "check", "all"],
                              capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=60)
    beta_bchk = subprocess.run([str(hq_bin), "--root", str(beta_fac), "brain", "check"],
                               capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=60)
    alpha_board = subprocess.run([str(hq_bin), "--root", str(alpha_fac), "board", "--labels", "needs-human"],
                                 capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=60)
    beta_board = subprocess.run([str(hq_bin), "--root", str(beta_fac), "board", "--labels", "needs-approval"],
                                capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=60)
    alpha_ctx = subprocess.run([str(hq_bin), "--root", str(alpha_fac), "context", "org/alpha#1", "--json"],
                               capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=60)
    beta_ctx = subprocess.run([str(hq_bin), "--root", str(beta_fac), "context", "org/beta#1", "--json"],
                              capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=60)
    alpha_cfg = json.loads(Path(json.loads(alpha_ctx.stdout)["jflow_config"]).read_text(encoding="utf-8")) if alpha_ctx.returncode == 0 else {}
    beta_cfg = json.loads(Path(json.loads(beta_ctx.stdout)["jflow_config"]).read_text(encoding="utf-8")) if beta_ctx.returncode == 0 else {}
    two_factories_ok = (
        alpha_chk.returncode == 0 and "all check passed" in alpha_chk.stdout
        and beta_chk.returncode == 0 and "all check passed" in beta_chk.stdout
        and beta_bchk.returncode == 0
        and alpha_board.returncode == 0 and json.loads(alpha_board.stdout).get("Status") == "Escalated"
        and beta_board.returncode == 0 and json.loads(beta_board.stdout).get("Status") == "Waiting"
        and alpha_cfg.get("seats", {}).get("build", {}).get("model") == "claude-opus-5-5"
        and beta_cfg.get("seats", {}).get("build", {}).get("model") == "claude-sonnet-5-5"
        and alpha_cfg.get("knowledge") is None and beta_cfg.get("knowledge") is not None
    )

    # Seed specs for org/alpha#1 (Ask first), #2 (fresh), #3 (pin tamper/missing).
    _record_spec_offline(venv_py, jflow_v1["script"], alpha_repo, 1, alpha_head, "Confirm approach before coding", l3_env)
    _record_spec_offline(venv_py, jflow_v1["script"], alpha_repo, 2, alpha_head, "nothing", l3_env)
    _record_spec_offline(venv_py, jflow_v1["script"], alpha_repo, 3, alpha_head, "Confirm approach before coding", l3_env)

    # 1. Start issue #1 on v1 -> must stop at approach wait point (exit 2).
    p_stop = subprocess.run(
        [str(hq_bin), "--root", str(alpha_fac), "conduct", "org/alpha#1",
         "--conductor", str(cond_v1["script"]), "--jflow", str(jflow_v1["script"])],
        capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=180,
    )
    wt1 = Path(json.loads(alpha_ctx.stdout)["worktree"]) if alpha_ctx.returncode == 0 else l3 / "missing-wt1"
    wt1_git = (
        Path(subprocess.run(["git", "-C", str(wt1), "rev-parse", "--absolute-git-dir"],
                            capture_output=True, text=True, check=True, env=l3_env).stdout.strip())
        if wt1.is_dir() else l3 / "missing-wt1-git"
    )
    rec1_path = wt1_git / "jflow" / "1" / "release-compatibility.json"
    rec1_stop = json.loads(rec1_path.read_text(encoding="utf-8")) if rec1_path.is_file() else {}
    stop_ok = (
        p_stop.returncode == 2
        and _compat_record_valid(rec1_stop, py_ver)
        and rec1_stop["conductor"]["path"] == str(cond_v1["script"])
        and rec1_stop["jflow"]["path"] == str(jflow_v1["script"])
    )

    # 2. Install upgraded v2 isolated revisions alongside v1 AND change alpha's roster build model.
    cond_v2_script = _make_upgraded_copy(cond_v1["skill_root"], l3 / "upgraded" / "conductor-v2",
                                         "conductor.py", "release-fixture-upgrade-v2")
    jflow_v2_script = _make_upgraded_copy(jflow_v1["skill_root"], l3 / "upgraded" / "jflow-v2",
                                          "jflow.py", "release-fixture-upgrade-v2")
    (alpha_fac / "roster.yml").write_text(
        (alpha_fac / "roster.yml").read_text(encoding="utf-8").replace("claude-opus-5-5", "claude-sonnet-5-5"),
        encoding="utf-8",
    )

    # 3. Resume issue #1 with v2 passed on CLI -> must stay on original v1 pins + original roster config + independent check.
    p_resume = subprocess.run(
        [str(hq_bin), "--root", str(alpha_fac), "conduct", "org/alpha#1", "--answer", "yes",
         "--conductor", str(cond_v2_script), "--jflow", str(jflow_v2_script)],
        capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=180,
    )
    rec1_done = json.loads(rec1_path.read_text(encoding="utf-8")) if rec1_path.is_file() else {}
    clog1_path = wt1_git / "jflow" / "1" / "conductor.jsonl"
    clog1 = [json.loads(line) for line in clog1_path.read_text(encoding="utf-8").splitlines() if line.strip()] if clog1_path.is_file() else []
    ends1 = {e.get("for"): e for e in clog1 if e.get("step") == "conductor" and e.get("event") == "end" and e.get("exit") == 0}
    ind1 = [e for e in clog1 if e.get("step") == "conductor" and e.get("event") == "independence"]
    remote_ref1 = subprocess.run(["git", "-C", str(alpha_remote), "rev-parse", "--verify", "refs/heads/jflow/1"],
                                 capture_output=True, text=True, env=l3_env, stdin=subprocess.DEVNULL)
    resume_ok = (
        p_resume.returncode == 0
        and rec1_done.get("state") == "completed"
        and rec1_done.get("conductor", {}).get("path") == str(cond_v1["script"])
        and rec1_done.get("conductor", {}).get("sha256") == rec1_stop.get("conductor", {}).get("sha256")
        and rec1_done.get("jflow", {}).get("path") == str(jflow_v1["script"])
        and rec1_done.get("jflow", {}).get("sha256") == rec1_stop.get("jflow", {}).get("sha256")
        and rec1_done.get("jflow_config", {}).get("sha256") == rec1_stop.get("jflow_config", {}).get("sha256")
        and {"build", "check", "done"}.issubset(ends1)
        and ends1["build"].get("model") == "claude-opus-5-5"
        and ends1["check"].get("model") == "gpt-6.1-sol"
        and bool(ind1) and ends1["build"]["model"] != ends1["check"]["model"]
        and remote_ref1.returncode == 0 and bool(remote_ref1.stdout.strip())
    )

    # 4. Fresh run on issue #2 -> resolves and records upgraded v2 versions and upgraded roster config.
    fake_scenario.write_text(json.dumps({"target": "#2", "submit_approach": False, "checks": [["PROVED", "PROVED"]]}),
                             encoding="utf-8")
    p_fresh = subprocess.run(
        [str(hq_bin), "--root", str(alpha_fac), "conduct", "org/alpha#2",
         "--conductor", str(cond_v2_script), "--jflow", str(jflow_v2_script)],
        capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=180,
    )
    ctx2 = json.loads(subprocess.run([str(hq_bin), "--root", str(alpha_fac), "context", "org/alpha#2", "--json"],
                                     capture_output=True, text=True, check=True, cwd=l3, env=l3_env).stdout)
    wt2 = Path(ctx2["worktree"])
    wt2_git = (
        Path(subprocess.run(["git", "-C", str(wt2), "rev-parse", "--absolute-git-dir"],
                            capture_output=True, text=True, check=True, env=l3_env).stdout.strip())
        if wt2.is_dir() else l3 / "missing-wt2-git"
    )
    rec2_path = wt2_git / "jflow" / "2" / "release-compatibility.json"
    rec2 = json.loads(rec2_path.read_text(encoding="utf-8")) if rec2_path.is_file() else {}
    clog2_path = wt2_git / "jflow" / "2" / "conductor.jsonl"
    clog2 = [json.loads(line) for line in clog2_path.read_text(encoding="utf-8").splitlines() if line.strip()] if clog2_path.is_file() else []
    ends2 = {e.get("for"): e for e in clog2 if e.get("step") == "conductor" and e.get("event") == "end" and e.get("exit") == 0}
    remote_ref2 = subprocess.run(["git", "-C", str(alpha_remote), "rev-parse", "--verify", "refs/heads/jflow/2"],
                                 capture_output=True, text=True, env=l3_env, stdin=subprocess.DEVNULL)
    fresh_ok = (
        p_fresh.returncode == 0
        and _compat_record_valid(rec2, py_ver)
        and rec2.get("state") == "completed"
        and rec2["conductor"]["path"] == str(cond_v2_script)
        and rec2["conductor"]["sha256"] == _sha256(cond_v2_script)
        and rec2["jflow"]["path"] == str(jflow_v2_script)
        and rec2["jflow"]["sha256"] == _sha256(jflow_v2_script)
        and rec2["jflow_config"]["sha256"] != rec1_stop["jflow_config"]["sha256"]
        and ends2.get("build", {}).get("model") == "claude-sonnet-5-5"
        and ends2.get("check", {}).get("model") == "gpt-6.1-sol"
        and remote_ref2.returncode == 0 and bool(remote_ref2.stdout.strip())
    )

    # 5. Changed-digest pin and missing pin stop before dispatch with old vs new / missing details and safe recovery.
    fake_scenario.write_text(json.dumps({"target": "#3", "submit_approach": True, "checks": [["PROVED", "PROVED"]]}),
                             encoding="utf-8")
    mut_cond = _make_upgraded_copy(cond_v1["skill_root"], l3 / "mut-pin" / "conductor", "conductor.py", "mut-pin-base")
    mut_jflow = _make_upgraded_copy(jflow_v1["skill_root"], l3 / "mut-pin" / "jflow", "jflow.py", "mut-pin-base")
    p_stop3 = subprocess.run(
        [str(hq_bin), "--root", str(alpha_fac), "conduct", "org/alpha#3",
         "--conductor", str(mut_cond), "--jflow", str(mut_jflow)],
        capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=180,
    )
    calls_before_tamper = len(fake_log.read_text(encoding="utf-8").splitlines()) if fake_log.is_file() else 0
    orig_mut_bytes = mut_cond.read_bytes()
    old_sha = hashlib.sha256(orig_mut_bytes).hexdigest()
    mut_cond.write_bytes(orig_mut_bytes + b"\n# tampered in place\n")
    new_sha = _sha256(mut_cond)
    p_tamper = subprocess.run(
        [str(hq_bin), "--root", str(alpha_fac), "conduct", "org/alpha#3", "--answer", "yes"],
        capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=60,
    )
    calls_after_tamper = len(fake_log.read_text(encoding="utf-8").splitlines()) if fake_log.is_file() else 0
    tamper_ok = (
        p_stop3.returncode == 2
        and p_tamper.returncode != 0
        and calls_after_tamper == calls_before_tamper
        and old_sha in p_tamper.stderr and new_sha in p_tamper.stderr
        and "recovery" in p_tamper.stderr.lower()
    )

    mut_cond.write_bytes(orig_mut_bytes)
    mut_jflow.unlink()
    p_missing = subprocess.run(
        [str(hq_bin), "--root", str(alpha_fac), "conduct", "org/alpha#3", "--answer", "yes"],
        capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=60,
    )
    calls_after_missing = len(fake_log.read_text(encoding="utf-8").splitlines()) if fake_log.is_file() else 0
    missing_ok = (
        p_missing.returncode != 0
        and calls_after_missing == calls_before_tamper
        and "missing" in p_missing.stderr.lower()
        and "recovery" in p_missing.stderr.lower()
    )

    # 6. Incompatible JFlow (rejecting `next --json --meta`) fails before dispatching Conductor.
    bad_jflow = l3 / "bad-jflow.py"
    bad_jflow.write_text(
        "import json, sys\n"
        "if sys.argv[1:2] == ['seat']:\n"
        "    print(json.dumps({'model': 'm', 'vendor': 'anthropic', 'effort': 'high'}))\n"
        "    sys.exit(0)\n"
        "print('unrecognized arguments: --meta', file=sys.stderr)\n"
        "sys.exit(2)\n",
        encoding="utf-8",
    )
    p_incompat = subprocess.run(
        [str(hq_bin), "--root", str(alpha_fac), "conduct", "org/alpha#4",
         "--conductor", str(cond_v2_script), "--jflow", str(bad_jflow)],
        capture_output=True, text=True, cwd=l3, env=l3_env, stdin=subprocess.DEVNULL, timeout=60,
    )
    calls_after_incompat = len(fake_log.read_text(encoding="utf-8").splitlines()) if fake_log.is_file() else 0
    incompat_ok = (
        p_incompat.returncode != 0
        and calls_after_incompat == calls_before_tamper
        and "next --json --meta" in p_incompat.stderr
    )

    checks = {
        "two_factories": {"ok": two_factories_ok, "alpha_gate": "Escalated", "beta_gate": "Waiting"},
        "stop_wait_point": {"ok": stop_ok, "returncode": p_stop.returncode, "record": rec1_stop,
                            **({} if stop_ok else {"stderr": p_stop.stderr.strip()[-500:]})},
        "resume_on_original_pins": {
            "ok": resume_ok,
            "returncode": p_resume.returncode,
            "build_model": ends1.get("build", {}).get("model"),
            "check_model": ends1.get("check", {}).get("model"),
            "independent_check": bool(ind1),
            "remote_ref": remote_ref1.stdout.strip() or None,
            "record": rec1_done,
            **({} if resume_ok else {"stderr": p_resume.stderr.strip()[-500:]}),
        },
        "fresh_after_upgrade": {
            "ok": fresh_ok,
            "returncode": p_fresh.returncode,
            "build_model": ends2.get("build", {}).get("model"),
            "check_model": ends2.get("check", {}).get("model"),
            "remote_ref": remote_ref2.stdout.strip() or None,
            "record": rec2,
            **({} if fresh_ok else {"stderr": p_fresh.stderr.strip()[-500:]}),
        },
        "changed_digest_pin_refused": {"ok": tamper_ok, "returncode": p_tamper.returncode},
        "missing_pin_refused": {"ok": missing_ok, "returncode": p_missing.returncode},
        "incompatible_jflow_refused": {"ok": incompat_ok, "returncode": p_incompat.returncode},
    }
    return {"ok": all(c["ok"] for c in checks.values()), "checks": checks}


def release_plan(conductor_rev: str, jflow_rev: str, conductor_repo: str | None = None,
                 jflow_repo: str | None = None, pythons: list[str] | None = None) -> dict:
    """What `control release` would run, for --dry-run: creates and spawns nothing."""
    targets = list(pythons) if pythons else [sys.executable, "3.9"]
    base = hv.install_tmp()
    steps = [
        f"archive git HEAD of {hv.REPO} into a temporary folder under {base}/hqv-release-XXXXXX",
        "build one wheel from the HEAD archive and verify Requires-Python >=3.9 metadata",
        f"extract isolated Conductor revision {conductor_rev} (from {conductor_repo or 'local conductor checkout'}) "
        f"and isolated JFlow revision {jflow_rev} (from {jflow_repo or 'local j-skills checkout'}) outside every source tree",
        f"create a fresh venv per Python ({', '.join(targets)}) and install the built wheel",
        "run Layer 1 (JFlow alone with seat, next --json --meta, and UTC Z summary), "
        "Layer 2 (Conductor + JFlow via verify.py with non-zero checks and zero skips), "
        "and Layer 3 (two differently configured HQ factories, disposable bare remotes, stop -> upgrade -> resume -> "
        "independent check, fresh run on upgraded pins, tampered/missing pin refusal, and incompatible-tool refusal)",
        "remove the temporary folder without touching source checkouts or host installs",
    ]
    return {
        "ok": True,
        "dry_run": True,
        "spawned": 0,
        "pythons": targets,
        "conductor_rev": conductor_rev,
        "jflow_rev": jflow_rev,
        "conductor_repo": conductor_repo,
        "jflow_repo": jflow_repo,
        "would": steps,
    }


def release_check(conductor_rev: str, jflow_rev: str, conductor_repo: str | None = None,
                  jflow_repo: str | None = None, pythons: list[str] | None = None) -> dict:
    """Execute the full three-layer offline release-compatibility check on host Python and Python 3.9."""
    use_uv = shutil.which("uv") is not None
    cond_repo_path = _resolve_skill_repo("conductor", conductor_repo)
    jf_repo_path = _resolve_skill_repo("jflow", jflow_repo)
    cond_commit = _resolve_git_commit(cond_repo_path, conductor_rev, "conductor")
    jf_commit = _resolve_git_commit(jf_repo_path, jflow_rev, "jflow")

    scratch = Path(tempfile.mkdtemp(prefix="hqv-release-", dir=hv.install_tmp()))
    try:
        scratch_tmp = scratch / "tmp"
        scratch_tmp.mkdir()
        build_env = hv._install_build_env(scratch_tmp)

        raw_specs = [(s, s) for s in pythons] if pythons else [("host", sys.executable), ("3.9", "3.9")]
        targets: list[dict] = []
        by_resolved: dict[str, dict] = {}
        for role, spec in raw_specs:
            info = hv._resolve_python(spec, build_env, use_uv)
            if not pythons and info["resolved"] in by_resolved:
                by_resolved[info["resolved"]]["roles"].append(role)
            else:
                entry = {**info, "roles": [role]}
                targets.append(entry)
                by_resolved[info["resolved"]] = entry

        iso_root = scratch / "isolated"
        cond_v1 = _extract_skill_revision(cond_repo_path, cond_commit, iso_root / "conductor-v1", "conductor")
        jflow_v1 = _extract_skill_revision(jf_repo_path, jf_commit, iso_root / "jflow-v1", "jflow")

        offline_state = {"offline": hv._is_offline(build_env)}
        head, wheel, wheel_meta = hv._archive_and_build_wheel(scratch, build_env, use_uv, offline_state)

        envs_out = []
        repo_root = hv.REPO.resolve()
        for idx, target in enumerate(targets, 1):
            venv_dir = scratch / f"venv-{idx}"
            run_dir = scratch / f"run-{idx}"
            for sub in ("work", "home", "config", "state", "cache", "tmp", "logs", "bin"):
                (run_dir / sub).mkdir(parents=True, exist_ok=True)
            (run_dir / "config" / "gh").mkdir(parents=True, exist_ok=True)
            venv_py, hq_bin = hv._create_and_install_venv(venv_dir, wheel, target, build_env, use_uv, offline_state)
            check_env = hv._install_check_env(venv_dir, run_dir)

            # Verify venv isolation outside every source tree.
            probe = subprocess.run([str(venv_py), "-c", hv.IMPORT_PROBE], capture_output=True, text=True,
                                   cwd=run_dir / "work", env=check_env, stdin=subprocess.DEVNULL, timeout=60)
            imports_info: dict = {}
            imports_ok = False
            if probe.returncode == 0:
                imports_info = json.loads(probe.stdout)
                mod_keys = ("hq", "org", "hq_engine.brain", "hq_templates", "hq_web", "hq_bin")
                paths = [Path(imports_info[k]) for k in mod_keys if imports_info.get(k)]
                venv_root = venv_dir.resolve()
                all_in_venv = len(paths) == len(mod_keys) and all(venv_root in p.parents for p in paths)
                none_in_checkout = all(repo_root not in p.parents and p != repo_root for p in paths)
                imports_info["all_in_venv"] = all_in_venv
                imports_info["none_in_checkout"] = none_in_checkout
                imports_ok = bool(
                    all_in_venv and none_in_checkout
                    and imports_info.get("template_routing_exists")
                    and imports_info.get("web_dist_exists")
                    and imports_info.get("hq_root_env") is None
                    and imports_info.get("pythonpath_env") is None
                )

            l1 = _run_layer1_jflow(venv_py, jflow_v1["script"], run_dir, check_env)
            l2 = _run_layer2_conductor(venv_py, cond_v1["verify_py"], jflow_v1["script"], run_dir, check_env)
            l3 = _run_layer3_hq(venv_dir, venv_py, hq_bin, run_dir, target["version"], cond_v1, jflow_v1, check_env)

            env_ok = imports_ok and l1["ok"] and l2["ok"] and l3["ok"]
            envs_out.append({
                "spec": target["spec"],
                "roles": target["roles"],
                "executable": target["executable"],
                "version": target["version"],
                "ok": env_ok,
                "imports": imports_info,
                "layers": {
                    "layer1_jflow": l1,
                    "layer2_conductor": l2,
                    "layer3_hq": l3,
                },
            })
    finally:
        if scratch.name.startswith("hqv-release-") and scratch.is_dir():
            shutil.rmtree(scratch, ignore_errors=True)
        scratch_removed = not scratch.exists()

    ok = wheel_meta["requires_python_ok"] and all(e["ok"] for e in envs_out) and scratch_removed
    return {
        "ok": ok,
        "head": head,
        "wheel": wheel_meta,
        "revisions": {
            "hq_head": head,
            "conductor": {"requested": conductor_rev, "commit": cond_commit, "script_sha256": cond_v1["sha256"]},
            "jflow": {"requested": jflow_rev, "commit": jf_commit, "script_sha256": jflow_v1["sha256"]},
        },
        "offline_env": {
            "hq_root_cleared": True,
            "pythonpath_cleared": True,
            "github_credentials_cleared": True,
            "outside_checkout": True,
        },
        "environments": envs_out,
        "cleanup": {"scratch_removed": scratch_removed},
    }
