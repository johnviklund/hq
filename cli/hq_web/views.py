"""hq web's factory views: Overview, Queue, Setup, Quality, Improvement and Settings.

Each view reads one factory's own files, git and GitHub through the same `hq` functions the CLI uses, and writes
nothing: no store of its own, no `hq scores index`, no replay, no decisions sync. A missing or stale file is an empty
state with the command that would make it. The server redacts every view with `redact_data` before sending it.
Settings and Setup also edit hq.yml and roster.yml, through config.py and git only.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from statistics import median

from hq_engine import identity, score_index
from hq_engine import settings as settings_files  # `settings` is a view here

VIEWS = ("overview", "queue", "setup", "quality", "improvement", "settings")
LESSON_CHARS = 4000  # a lesson page's text shown in the view; the page itself stays in the brain
DECISIONS_SHOWN = 500
DREAM_SHOWN = 30
HEALTH_DAYS = 30  # Quality compares the last this-many days of runs with the same span before them
RUN_FIELDS = ("repo", "slug", "status", "start_at", "healthy", "health_reason", "builder_model", "builder_effort",
              "checker_model", "checker_effort", "sessions", "checks", "fix_rounds", "defects", "first_check_clean",
              "hours_spec_to_end", "corrections", "escaped", "sweep", "active_minutes", "cost")
GH_URL_RE = re.compile(r"^https://github\.com/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)/(pull|issues)/(\d+)/?$")
GH_TOKEN_RE = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")


def redact_gh_error(h, text: str) -> str:
    """Mask GitHub tokens and other secrets in `gh` errors as `***`."""
    masked = GH_TOKEN_RE.sub("***", text)
    return h.SECRET_RE.sub("***", masked)


def parse_github_url(url: str) -> tuple[str, str, int] | None:
    """(owner/repo, 'pr'|'issue', number) from a GitHub pull or issue URL, or None."""
    m = GH_URL_RE.match(str(url or "").strip())
    if not m:
        return None
    return m.group(1), ("pr" if m.group(2) == "pull" else "issue"), int(m.group(3))


def factory_github_repo(h, root: Path) -> str | None:
    """The factory checkout's own GitHub origin as owner/repo, or None when it has no GitHub origin."""
    try:
        found = h.identity.inspect(root).name
    except h.identity.Broken:
        found = None
    if not found:
        return None
    for repo in h.connected_repos(root):
        if repo.casefold() == found.casefold():
            return repo
    return found


def brain_github_repo(h, root: Path) -> str | None:
    """The factory's configured hq-brain checkout's GitHub origin as owner/repo, or None."""
    brain = h.configured_brain(root)
    if not brain:
        return None
    return factory_github_repo(h, Path(brain))


def gate(h, root: Path) -> tuple[str, str]:
    """The factory's gate label and column from its own hq.yml, else the engine defaults."""
    cfg = h.load_instance(root)
    return cfg.get("gate_label") or h.DEFAULT_GATE_LABEL, cfg.get("gate_column") or h.DEFAULT_GATE_COLUMN


def purpose(root: Path) -> str | None:
    """PRODUCT.md's first paragraph of prose, or None without one."""
    path = root / "PRODUCT.md"
    if not path.is_file():
        return None
    for block in path.read_text(encoding="utf-8", errors="replace").split("\n\n"):
        text = " ".join(line.strip() for line in block.strip().splitlines())
        if text and not text.startswith(("#", "<!--", "|", "-", "```")):
            return text
    return None


def modified(path: Path) -> str:
    return dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- Quality

def visible_index(h, root: Path) -> dict:
    """.hq/scores.db read once for a whole view: `stored`, None without a readable index, its `rows` and `repo_rows` this
    factory's audience may see, `error` when hq cannot tell who that is, and `index`, the health with only the sources
    of those repos."""
    stored, found = h.read_index(root)
    out = {"stored": stored, "rows": [], "repo_rows": [], "cache": {}, "error": None}
    if stored is not None:
        try:
            out["rows"], out["repo_rows"], _, _ = h.visible_scores(root, stored, out["cache"])
        except h.HqError as e:
            out["error"] = str(e)
    return {**out, "index": score_index.shown(found, out["repo_rows"])}


def no_index(index: dict) -> dict:
    """A table's place without a readable index: the state's reason, and the command that builds one."""
    text = f"{index['reason']} Run `{index['recovery']}` in this factory to build it."
    return {"error" if index["reason"].startswith(".hq/scores.db") else "missing": text}


def scorecard(h, root: Path, read: dict | None = None) -> dict:
    """The Seats, Repos, Retrieval, Runs and Judge scores tables `hq scores scorecard` writes, from .hq/scores.db
    read-only, or from what visible_index `read` of it."""
    read = read or visible_index(h, root)
    stored, rows, repo_rows = read["stored"], read["rows"], read["repo_rows"]
    if stored is None:
        return no_index(read["index"])
    if read["error"]:
        return {"error": read["error"]}
    try:
        prices = h.load_prices(root)  # read now, so an edited prices.yml shows without `hq scores index`
        t = h.scores_tables(rows, repo_rows, None, prices)
        rows = h.priced(rows, prices)
        judges = h.judge_table(root, stored.judged, None, cache=read["cache"])
    except h.HqError as e:
        return {"error": str(e)}
    tables = [{"title": title, "headers": t[title][0], "rows": t[title][1]} for title in ("Seats", "Repos", "Retrieval", "Runs")]
    if judges[1]:
        tables.append({"title": "Judge scores", "headers": judges[0], "rows": judges[1]})
    total = t["Repos"][1][-1]  # the Total row: name, scored runs, corrections, corrections per change
    indexed = read["index"]["refreshed_at"] or modified(root / ".hq" / "scores.db")
    return {"tables": tables, "skipped": score_index.skipped(stored.meta, repo_rows), "indexed_at": indexed,
            "median_sessions": t["footer"].split(": ", 1)[1] or None, "corrections_per_change": total[3],
            "health": health(rows, dt.date.fromisoformat(indexed[:10])),
            "runs": [{k: r.get(k) for k in RUN_FIELDS} for r in rows]}


def started(r: dict) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(r.get("start_at") or "")[:10])
    except ValueError:
        return None


def health_numbers(rows: list[dict]) -> dict:
    """PRODUCT.md's "How we know it works" numbers over some runs: corrections per change over every scored run, the
    medians over finished runs as the scorecard counts them, and the escaped defects the sweep has logged."""
    done = [r for r in rows if r.get("status") == "done"]
    corrections = [r["corrections"] for r in rows if r.get("corrections") is not None]
    escaped = [r["escaped"] for r in rows if r.get("escaped") is not None]

    def mid(key):
        values = [r[key] for r in done if r.get(key) is not None]
        return median(values) if values else None

    return {"runs": len(rows), "done": len(done),
            "corrections_per_change": round(sum(corrections) / len(corrections), 2) if corrections else None,
            "sessions": mid("sessions"), "fix_rounds": mid("fix_rounds"), "hours": mid("hours_spec_to_end"),
            # whole-loop medians over finished runs whose every post-spec step has usage and a price; None is unknown
            "active_minutes": mid("active_minutes"), "cost": mid("cost"),
            "escaped": sum(escaped) if escaped else None,
            # inside their seven days (open) or past them with no sweep yet (due): more escaped defects may come
            "unswept": sum(1 for r in rows if r.get("sweep") in ("open", "due"))}


def health(rows: list[dict], until: dt.date) -> dict:
    """The health numbers for the HEALTH_DAYS days up to the index's date, the HEALTH_DAYS before them and all time.
    A run with no start date counts in all time only."""
    recent, earlier = until - dt.timedelta(days=HEALTH_DAYS), until - dt.timedelta(days=2 * HEALTH_DAYS)
    return {"days": HEALTH_DAYS, "until": until.isoformat(),
            "recent": health_numbers([r for r in rows if (d := started(r)) and recent < d <= until]),
            "earlier": health_numbers([r for r in rows if (d := started(r)) and earlier < d <= recent]),
            "all": health_numbers(rows)}


def benchmarks(h, root: Path) -> dict:
    """Each replay result arm's score and its verdict against the incumbent, and the check-seat gate."""
    if not (root / "benchmarks").is_dir():
        return {"missing": "No benchmarks/ folder: this factory has no check-seat benchmark gate."}
    try:
        groups = h.bench_groups(root)
        ref = json.loads((root / "benchmarks" / "incumbent.json").read_text(encoding="utf-8"))
        try:
            incumbent, stale = h.bench_incumbent(root, groups), None
        except ValueError as e:  # the seed changed since the incumbent was measured: no bar to compare with
            incumbent, stale = None, str(e)
        arms = []
        for run in sorted((root / "benchmarks").glob("results/*/run.json")):
            for arm, seat in json.loads(run.read_text(encoding="utf-8"))["arms"].items():
                score = h.bench_score(run.parent, arm, groups)
                reason = h.bench_verdict(score, incumbent) if incumbent else stale
                arms.append({"result": run.parent.name, "arm": arm, "seat": seat, **score,
                             "verdict": None if incumbent is None else "fail" if reason else "pass",
                             "reason": reason})
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return {"error": f"benchmarks: cannot read: {e}"}
    errors = h.check_benchmarks(root)
    return {"groups": len(groups), "incumbent": {"result": ref.get("result"), "arm": ref.get("arm"),
                                                 "score": incumbent, "stale": stale},
            "arms": arms, "gate": "fail" if errors else "pass", "gate_errors": errors,
            "margin": h.BENCH_MARGIN, "alarm_cap": h.BENCH_ALARM_CAP}


def trials(h, root: Path, read: dict | None = None) -> dict:
    """scores/trials.jsonl read-only, newest trial first: an active trial's runs so far against its horizon, and each
    closed trial's comparison numbers and verdict. The runs come from .hq/scores.db, so without one there is no table."""
    lines = h.read_trials(root)
    if not lines:
        return {"missing": "No builder challenger trials yet. Add a model to the build seat's challenger pool in "
                           "Setup, or to roster.yml seats.build.pool, to start one."}
    read, states = read or visible_index(h, root), h.trial_states(lines)
    if read["stored"] is None:
        known = ", ".join(f"{t['trial_id']} is {t['status']}" for t in states)
        return {"missing": f"{known}. Its runs cannot be counted without a readable index."}
    if read["error"]:
        return {"error": read["error"]}
    headers, rows = h.trials_table(states, read["rows"], h.load_prices(root))
    return {"headers": headers, "rows": rows}


def quality(h, root: Path) -> dict:
    read = visible_index(h, root)
    return {"index": read["index"], "scorecard": scorecard(h, root, read), "benchmarks": benchmarks(h, root),
            "trials": trials(h, root, read)}


# ---------------------------------------------------------------- Setup

def seat_chain(seat) -> list[dict]:
    """A seat and its fallbacks, first to last."""
    chain = []
    while isinstance(seat, dict):
        chain.append({k: seat.get(k) for k in ("role", "harness", "model", "vendor", "effort", "reason") if k in seat})
        seat = seat.get("fallback")
    return chain


def names(h, values) -> list[str]:
    """Secret names only: an entry that is not a name such as GH_TOKEN is never shown."""
    return [v if isinstance(v, str) and h.SECRET_NAME_RE.fullmatch(v) else "[not a secret name]"
            for v in values or [] if isinstance(values, list)]


def agents(h, root: Path) -> dict:
    """roster.yml's seats, per-repo overrides, roles, harnesses, tools and secret names; else .jflow/config.json."""
    if not h.present(root / "roster.yml"):
        try:
            config = settings_files.read_jflow(root / ".jflow" / "config.json")
        except h.HqError as e:
            return {"source": ".jflow/config.json", "error": str(e)}
        if config is None:
            return {"source": None, "missing": "No roster.yml and no .jflow/config.json: this factory sets no seats."}
        seats = config.get("seats", {})
        return {"source": ".jflow/config.json", "seats": {step: seat_chain(seats[step]) for step in h.SEAT_STEPS if step in seats}}
    try:
        roster = h.load_roster(root)
    except h.HqError as e:
        return {"source": "roster.yml", "error": str(e)}
    roles, role_errors = h.load_roles(root)
    harnesses, harness_errors = h.load_harnesses(root)
    seats = roster.get("seats", {})
    return {
        "source": "roster.yml",
        "seats": {step: seat_chain(seats[step]) for step in h.SEAT_STEPS if step in seats},
        "overrides": {str(repo): {step: seat_chain(seat) for step, seat in entry.get("seats", {}).items()}
                      for repo, entry in roster.get("repos", {}).items()},
        "roles": {name: {"job": r.get("job"), "steps": r.get("steps"), "skill": r.get("skill")}
                  for name, r in roles.items()},
        "harnesses": {name: {"name": x.get("name"), "command": x.get("command"), "pays_from": x.get("pays_from"),
                             "wake": x.get("wake"), "models": x.get("models"), "secrets": names(h, x.get("secrets"))}
                      for name, x in harnesses.items()},
        "tools": [str(t) for t in roster.get("tools") or [] if isinstance(roster.get("tools"), list)],
        "secrets": names(h, roster.get("secrets")),
        "errors": role_errors + harness_errors,
        # The editable keys as roster.yml writes them, for Setup's form; the server redacts them like the rest.
        "roster": {k: roster[k] for k in ("seats", "repos", "different_vendors", "other_vendor", "tools", "secrets")
                   if k in roster},
    }


def lanes(h, root: Path) -> dict:
    cfg = settings_files.load_lanes(root)
    if "lanes" in cfg:
        return {"source": "hq.yml", "lanes": cfg["lanes"], "default_lane": cfg.get("default_lane")}
    return {"source": "engine defaults: hq.yml sets no lanes", "lanes": h.DEFAULT_LANES,
            "default_lane": h.DEFAULT_LANE}


def setup(h, root: Path) -> dict:
    return {"agents": agents(h, root), "lanes": lanes(h, root)}


# ---------------------------------------------------------------- Improvement

def proposals(h, root: Path) -> dict:
    """`improve-agent` proposals from scores/improvements.jsonl enriched with live GitHub state; never writes to disk."""
    lines = h.read_improvements(root)
    if not lines:
        return {"items": [], "errors": [],
                "missing": "No improve-agent proposals in `scores/improvements.jsonl` yet. "
                           "Run `hq improve --open-prs` to propose one."}
    ledger = h.improvement_states(lines)
    items, errors = [], []
    for r in ledger:
        parsed = parse_github_url(r.get("url", ""))
        number = parsed[2] if parsed else None
        live_state = r["state"]
        draft: bool | None = None
        live_title = r["title"]
        updated_at = r.get("at")
        stale = False
        if r["state"] != "merged" and number is not None:
            endpoint = f"repos/{r['repo']}/{'pulls' if r['kind'] == 'pr' else 'issues'}/{number}"
            try:
                gh_item = h.gh("api", endpoint, parse_json=True)
            except (h.HqError, ValueError) as exc:
                errors.append(redact_gh_error(h, f"{r['repo']}#{number}: {exc}"))
                stale = True
            else:
                if isinstance(gh_item, dict):
                    gh_state = str(gh_item.get("state") or "").lower()
                    if r["kind"] == "pr":
                        if gh_state == "open":
                            live_state = "open"
                            draft = bool(gh_item.get("draft"))
                        elif gh_item.get("merged") or gh_item.get("merged_at"):
                            live_state = "merged"
                            draft = False
                        elif gh_state == "closed":
                            live_state = "rejected"
                            draft = False
                    elif gh_state in ("open", "closed"):
                        live_state = gh_state
                    if gh_item.get("title"):
                        live_title = str(gh_item["title"])
                    if gh_item.get("updated_at"):
                        updated_at = str(gh_item["updated_at"])
        items.append({
            "id": r["id"],
            "at": r["at"],
            "updated_at": updated_at,
            "key": r["key"],
            "category": r["category"],
            "kind": r["kind"],
            "repo": r["repo"],
            "number": number,
            "url": r["url"],
            "title": live_title,
            "ledger_state": r["state"],
            "live_state": live_state,
            "draft": draft,
            "stale": stale,
            "evidence": list(r.get("evidence") or []),
        })
    items.sort(key=lambda x: (x["live_state"] == "open", str(x.get("at") or "")), reverse=True)
    return {"items": items, "errors": errors}


def dreaming(h, root: Path) -> dict:
    """Open and recent `dream/*` pull requests from the factory brain's GitHub repo."""
    brain = h.configured_brain(root)
    if not brain:
        return {"repo": None, "items": [], "errors": [],
                "missing": "No hq-brain configured for this factory, so there are no dreaming pull requests to show."}
    repo = brain_github_repo(h, root)
    if not repo:
        return {"repo": None, "items": [], "errors": [],
                "missing": "The configured hq-brain checkout has no GitHub origin remote."}
    try:
        pulls = h.gh_paged(f"repos/{repo}/pulls", "state=all", "per_page=100")
    except (h.HqError, ValueError) as exc:
        return {"repo": repo, "items": [], "errors": [redact_gh_error(h, f"{repo}: {exc}")]}
    items = []
    for pr in pulls:
        if not isinstance(pr, dict):
            continue
        branch = str((pr.get("head") or {}).get("ref") or "")
        if not branch.startswith("dream/"):
            continue
        raw_state = str(pr.get("state") or "").lower()
        state = "open" if raw_state == "open" else ("merged" if pr.get("merged_at") else "closed")
        items.append({
            "repo": repo,
            "number": int(pr["number"]),
            "title": str(pr.get("title") or f"PR #{pr['number']}"),
            "url": str(pr.get("html_url") or f"https://github.com/{repo}/pull/{pr['number']}"),
            "branch": branch,
            "state": state,
            "draft": bool(pr.get("draft")) if state == "open" else False,
            "created_at": pr.get("created_at"),
            "updated_at": pr.get("updated_at"),
        })
    items.sort(key=lambda x: (x["state"] == "open", str(x.get("updated_at") or x.get("created_at") or "")), reverse=True)
    return {"repo": repo, "items": items[:DREAM_SHOWN], "errors": []}


def lessons(h, root: Path) -> dict:
    """The brain's wiki/lessons pages, from the brain `hq brain` finds for this factory: its hq.yml `brain`."""
    brain = h.configured_brain(root)
    if not brain:
        return {"brain": None, "lessons": [], "missing": "No brain for this factory: set `brain` in its hq.yml."}
    pages = []
    for path in sorted((Path(brain) / "wiki" / "lessons").glob("*.md")):
        if path.name == "README.md":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            fm, body = h.split_front_matter(text)
        except h.yaml.YAMLError:
            fm, body = None, text
        heading = next((line[2:].strip() for line in body.splitlines() if line.startswith("# ")), None)
        meta = fm if isinstance(fm, dict) else {}
        title = meta.get("title") or heading or path.stem
        lines = body.strip().splitlines()
        if lines and lines[0].startswith("# "):  # the page's own title, which the view shows above the text
            lines = lines[1:]
        fields = {key.replace("-", "_"): str(meta[key]) if meta.get(key) not in (None, "") else None
                  for key in ("summary", "created", "status", "promoted-to")}
        pages.append({"name": path.stem, "title": str(title), "text": "\n".join(lines).strip()[:LESSON_CHARS],
                      **fields})
    return {"brain": brain, "lessons": pages}


def decisions(h, root: Path, *, viewer: str | None = None) -> dict:
    """scores/decisions.jsonl (scope-filtered) plus authorized local private ledger decisions, deduplicated, newest first."""
    path = root / h.DECISIONS_LOG
    raw_pub = []
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                raw_pub.append(record)
    cache: dict = {}
    records: list[dict] = []
    private_error = None
    has_private = False
    try:
        records = h.privacy.filter_tracked_decisions(h, root, raw_pub, cache)
    except h.HqError as e:
        private_error = str(e)
    try:
        p_path = h.privacy.private_decisions_path(h, root, create=False)
        if p_path.exists() or p_path.is_symlink():
            has_private = True
            priv_records = [r for r in h.privacy.read_owner_only_jsonl(h, p_path) if not h.decision_errors(r)]
            h.privacy._authorize_local_reader(
                h, root, [str(r.get("repo") or "") for r in priv_records], cache, reader=viewer,
            )
            seen = {r.get("id") for r in records if isinstance(r.get("id"), str)}
            for r in priv_records:
                rid = r.get("id")
                if not isinstance(rid, str) or rid not in seen:
                    if isinstance(rid, str):
                        seen.add(rid)
                    records.append(r)
    except h.HqError as e:
        has_private = True
        private_error = str(e)
    if not records and not path.is_file() and not has_private and not private_error:
        return {"records": [], "missing": "No scores/decisions.jsonl yet: answers and `hq decisions sync` write it."}
    records.reverse()  # the log appends, so the file's end is newest; the sort keeps that order within one time
    records.sort(key=lambda r: str(r.get("at") or ""), reverse=True)
    out = {"records": records[:DECISIONS_SHOWN], "total": len(records)}
    if private_error:
        out["private_error"] = private_error
    return out


def improvement(h, root: Path, *, proposals_data: dict | None = None, dreaming_data: dict | None = None,
                viewer: str | None = None) -> dict:
    return {
        "proposals": proposals_data if proposals_data is not None else proposals(h, root),
        "dreaming": dreaming_data if dreaming_data is not None else dreaming(h, root),
        "lessons": lessons(h, root),
        "decisions": decisions(h, root, viewer=viewer),
    }


# ---------------------------------------------------------------- Settings

def triggers(on) -> list[str]:
    if isinstance(on, str):
        return [on]
    if isinstance(on, (list, dict)):
        return [str(t) for t in on]
    return []


def workflows_github(h, root: Path) -> dict:
    """Live GitHub Actions workflow state for the factory's GitHub origin, or a read-only warning."""
    repo = factory_github_repo(h, root)
    if not repo:
        return {"repo": None, "states": {}, "writable": False,
                "warning": "This factory has no GitHub origin remote, so workflow controls are read-only."}
    try:
        rows = h.gh("workflow", "list", "--repo", repo, "--all", "--json", "id,name,path,state", parse_json=True)
    except (h.HqError, ValueError) as exc:
        return {"repo": repo, "states": {}, "writable": False,
                "warning": redact_gh_error(h, f"Could not read GitHub workflows for {repo}: {exc}")}
    states: dict[str, str] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        wf_path = str(row.get("path") or "")
        name = Path(wf_path).name if wf_path else ""
        if name:
            states[name] = str(row.get("state") or "")
    return {"repo": repo, "states": states, "writable": True, "warning": None}


def workflows(h, root: Path, *, gh_states: dict[str, str] | None = None) -> list[dict]:
    out = []
    states = gh_states or {}
    folder = root / ".github" / "workflows"
    for path in sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")]):
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            data = h.yaml.safe_load(text)
        except h.yaml.YAMLError:
            data = None
        data = data if isinstance(data, dict) else {}
        # YAML 1.1 reads a bare `on:` key as true.
        trig = triggers(data.get("on", data.get(True)))
        gh_state = states.get(path.name)
        enabled = True if gh_state == "active" else (
            False if isinstance(gh_state, str) and gh_state.startswith("disabled") else None
        )
        out.append({
            "file": path.name,
            "name": data.get("name"),
            "triggers": trig,
            "can_dispatch": "workflow_dispatch" in trig,
            "github_state": gh_state,
            "enabled": enabled,
            "yaml": text,
        })
    return out


def wake_config(h, root: Path) -> dict:
    """Raw hq.yml `wake` map beside engine defaults from cli/wake.py."""
    cfg = h.load_instance(root)
    raw = cfg.get("wake")
    return {
        "values": raw if isinstance(raw, dict) else {},
        "defaults": dict(h.wake.WAKE_DEFAULTS),
    }


def wake_status(h, root: Path) -> dict:
    """Live `hq wake` status built through cli/wake.py helpers; read-only and degrades cleanly offline."""
    raw_cfg = h.load_instance(root).get("wake")
    cfg = dict(h.wake.WAKE_DEFAULTS)
    if isinstance(raw_cfg, dict):
        cfg.update(raw_cfg)
    repos = h.connected_repos(root)
    gate_label, gate_column = gate(h, root)
    now = h.utc_now()
    trust = h.wake.TrustCache(h)
    local_state = h.wake.read_local_state(root)

    leases: list[dict] = []
    followups: list[dict] = []
    errors: list[str] = []
    open_by_repo: dict[str, list[dict]] = {}

    for nwo in repos:
        try:
            scanned = h.wake.scan_repo(h, root, nwo, gate_label, gate_column, trust, now)
        except (h.HqError, ValueError) as exc:
            errors.append(redact_gh_error(h, f"{nwo}: {exc}"))
            continue
        open_by_repo[nwo] = scanned["issues"]
        leases.extend({k: v for k, v in lease.items() if k != "payload"} for lease in scanned["leases"])
        followups.extend({
            "repo": fu["repo"],
            "number": fu["number"],
            "title": fu.get("title") or "",
            "state": fu["state"],
            "due_at": fu["due_at"],
            "due": fu["due"],
            "reason": fu["reason"],
            "issue_state": fu["issue_state"],
        } for fu in scanned["followups"])

    hb_repo = None
    try:
        hb_repo = h.wake.instance_repo(h, root, repos)
        hb = h.wake.read_heartbeat(h, hb_repo, open_by_repo.get(hb_repo) if hb_repo else None,
                                   trust, local_state, cfg, now, gate_label)
    except (h.HqError, ValueError) as exc:
        msg = redact_gh_error(h, f"{hb_repo or root.name}: {exc}")
        errors.append(msg)
        hb = {
            "repo": hb_repo,
            "issue_number": None,
            "last_wake_at": local_state.get("last_wake_at"),
            "age_minutes": None,
            "consecutive_failures": int(local_state.get("consecutive_failures") or 0),
            "paused": bool(local_state.get("paused")),
            "overdue": False,
            "status": "unreadable",
            "error": msg,
        }
    hb_out = {k: v for k, v in hb.items() if k != "comment_payload"}
    return {
        "enabled": bool(cfg.get("enabled")),
        "heartbeat": hb_out,
        "leases": leases,
        "followups": followups,
        "errors": errors,
    }


def checkout(h, root: Path, repo: str) -> dict:
    try:
        return {"repo": repo, "checkout": str(h.find_checkout(root, repo)), "error": None}
    except h.HqError as e:
        return {"repo": repo, "checkout": None, "error": str(e).splitlines()[0]}


def host_hq(h, explicit: str | None = None) -> dict:
    """Global Settings' HQ, read fresh and read-only: the host's HQ checkout from --hq, $HQ_ORG or factories.yml `hq`,
    its org.yml policy, docs and the vault names its factories get, and each listed factory with its local checkout. A broken HQ is a
    warning, never an error, so Settings still loads; hq web never edits org.yml."""
    out = {"file": str(h.factories_file()), "path": None, "source": None, "repo": None, "name": None,
           "factories": [], "policy": {}, "owners": [], "docs": {}, "vault": [], "warning": None}
    org, registered = None, False
    try:
        host = h.org.read_host(h)
        hq_dir, source = h.org.host_hq(h, explicit, host)
        if not hq_dir:
            return out
        if h.hosts.registered(host):
            chosen = h.hosts.organizations(h, explicit, host)[0]
            hq_dir, org, registered = chosen["path"], chosen["org"], chosen["registered"]
            out.update(path=str(hq_dir), source=source)
            if chosen["reason"]:
                raise h.HqError(h.hosts.refusal(chosen))
        there = identity.inspect(hq_dir)
        out.update(path=str(hq_dir), source=source, repo=there.repo)
        org = h.org.scoped(h, org or h.org.load_org(h, hq_dir), there, registered)
    except h.HqError as e:
        out["warning"] = str(e)
        return out
    beside: dict = {}
    ctx = h.org.context(h, {"repo": out["repo"], "path": hq_dir, "source": source, "org": org, "factory": None})
    out.update(name=ctx["name"], policy=ctx["policy"], owners=ctx["owners"], docs=ctx["docs"], vault=ctx["vault"],
               factories=[{"repo": repo, "checkout": str(path) if path else None}
                          for repo, path in ((r, h.org.factory_checkout(h, hq_dir, r, host, beside)) for r in org["factories"])])
    return out


def host_inventory(h, explicit: str | None = None) -> list[dict]:
    """Global Settings' list of every HQ on this host and its factories, `hqs:` in factories.yml included, with only the
    fields hosts.inventory allows. Empty when factories.yml or the selected HQ cannot be read: `hq` says why."""
    try:
        host = h.org.read_host(h)
        return h.hosts.inventory(h, h.hosts.organizations(h, explicit, host), host)
    except h.HqError:
        return []


def factory_hq(h, root: Path, explicit: str | None = None) -> dict:
    """Factory Settings' HQ: the hq.yml `hq` it declares, which Settings edits, and the HQ that applies on this host
    with its policy and docs, read-only, plus each HQ rule the factory breaks."""
    cfg = h.load_instance(root)
    out = {"declared": cfg.get("hq") if isinstance(cfg.get("hq"), str) else None, "hq": None, "violations": [],
           "warning": None}
    try:
        hq = h.org.resolve(h, root, explicit, need_checkout=False)
        if hq:
            out["hq"] = h.org.context(h, hq)
            out["violations"] = h.org.violations(h, root, hq)
        elif out["declared"]:
            out["warning"] = f"This host has no HQ checkout, so the HQ policy is not checked here; {h.org.HOW_TO_POINT}."
    except h.HqError as e:
        out["warning"] = str(e)
    return out


def own_brain(h, root: Path) -> dict:
    """The factory's own brain as `hq brain` finds it: the folder hq.yml `brain` names, in this checkout or, from a
    run's worktree, in the main checkout. Nothing else is read."""
    tried = h.brain_candidates(root)
    for path in tried:
        if (Path(path) / "raw").is_dir():
            return {"path": str(Path(path).resolve()), "source": "hq.yml", "missing": None}
    why = [f"{Path(path).resolve()} has no raw/ folder" for path in tried] or ["hq.yml sets no brain"]
    return {"path": None, "source": None, "missing": f"No brain found: {'; '.join(why)}."}


def knowledge(h, root: Path) -> dict:
    return {"own": own_brain(h, root)}


def people(h, cfg: dict, know: dict) -> list[dict]:
    """hq.yml `people` as {login, handle, pages}: the factory brain's wiki/people/<handle>.md when it exists, where
    `hq brain recall` reads the person's preferences. A handle `hq check all` would reject is looked up nowhere."""
    mapped = cfg.get("people")
    brains = [("factory", know["own"]["path"])]
    out = []
    for login, handle in mapped.items() if isinstance(mapped, dict) else []:
        ok = isinstance(handle, str) and h.HANDLE_RE.fullmatch(handle)
        pages = [{"layer": layer, "path": str(Path(brain) / "wiki" / "people" / f"{handle}.md")}
                 for layer, brain in brains if ok and brain and (Path(brain) / "wiki" / "people" / f"{handle}.md").is_file()]
        out.append({"login": str(login), "handle": handle if isinstance(handle, str) else str(handle), "pages": pages})
    return out


def dream_config(h, root: Path) -> dict:
    """hq.yml `dream:` writer and pruner settings with allowed harnesses and efforts for Settings."""
    raw = h.load_instance(root).get("dream")
    values = {}
    if isinstance(raw, dict):
        for role in h.DREAM_ROLES:
            cfg = raw.get(role)
            if isinstance(cfg, dict):
                values[role] = {k: str(cfg[k]) for k in h.DREAM_KEYS if cfg.get(k) is not None}
    return {"values": values, "harnesses": list(h.DREAM_HARNESSES), "efforts": list(h.DREAM_EFFORTS)}


SWITCH_KEYS = ("name", "gate_label", "gate_column", "jev", "hosted_agents", "brain")


def settings(h, root: Path, *, wake_live: dict | None = None, workflows_live: dict | None = None,
             hq: str | None = None, conductor: str | None = None, config: str | None = None) -> dict:
    """A factory's Settings; `hq` is hq web's --hq, so the HQ shown is the one runs and saves check against."""
    repos = h.connected_repos(root)  # first: an invalid hq.yml is refused with every error it has
    cfg = h.load_instance(root)
    switches = {k: cfg[k] for k in SWITCH_KEYS if k in cfg and not isinstance(cfg[k], (dict, list))}
    know = knowledge(h, root)
    wf_gh = workflows_live if workflows_live is not None else workflows_github(h, root)
    w_status = wake_live if wake_live is not None else wake_status(h, root)
    data_rules = h.policy.factory_settings_summary(
        h, root, explicit_hq=hq, explicit_conductor=conductor, explicit_config=config,
    )
    return {
        "repos": [checkout(h, root, repo) for repo in repos],
        "switches": switches,
        "repo_rules": data_rules["repo_rules"],
        "repo_review": h.review_state.repo_review_map(h, root),
        "data_rules": data_rules,
        "hq": factory_hq(h, root, hq),
        "owners": [str(o) for o in cfg["owners"]] if isinstance(cfg.get("owners"), list) else [],
        "people": people(h, cfg, know),
        "knowledge": know,
        "dream": dream_config(h, root),
        "wake": wake_config(h, root),
        "wake_status": w_status,
        "workflows": workflows(h, root, gh_states=wf_gh.get("states")),
        "workflows_meta": {
            "repo": wf_gh.get("repo"),
            "writable": bool(wf_gh.get("writable")),
            "warning": wf_gh.get("warning"),
        },
    }


# ---------------------------------------------------------------- Overview and Queue

def overview(h, root: Path, runs: list[dict]) -> dict:
    """The factory's purpose, repos, runs, benchmark gate and the scores index's medians."""
    score = scorecard(h, root)
    bench = root / "benchmarks"
    gate_errors = h.check_benchmarks(root) if bench.is_dir() else None
    return {"purpose": purpose(root), "repos": h.connected_repos(root),
            "runs": {s: sum(r["status"] == s for r in runs) for s in ("running", "waiting")},
            "benchmarks": "none" if gate_errors is None else "fail" if gate_errors else "pass",
            "benchmark_errors": gate_errors or [],
            "median_sessions": score.get("median_sessions"), "corrections_per_change": score.get("corrections_per_change"),
            "scores": score.get("missing") or score.get("error") or f"indexed {score['indexed_at']}"}


def queue(h, root: Path, backlog: bool, open_fn=None, writer_fn=None, shared=None) -> dict:
    """`hq feed` for the factory's connected repos, with per-repo errors instead of stopping."""
    repos, errors = h.connected_repos(root), []
    columns, items, local = h.feed(root, repos, repos, *gate(h, root), backlog, errors, open_fn=open_fn,
                                   writer_fn=writer_fn, shared=shared)
    return {"columns": columns, "items": items, "local_runs": local, "errors": errors}


def filter_queue(h, root: Path, full: dict, backlog: bool) -> dict:
    """Drop Backlog items from a cached full queue when the view asks for Feed only."""
    if backlog:
        return full
    _, gate_column = gate(h, root)
    columns = list(dict.fromkeys([gate_column, "Review", "In Progress", "Ready", "Next"]))
    return {**full, "columns": columns, "items": [i for i in full["items"] if i["column"] in columns or i["run"]]}
