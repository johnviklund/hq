"""hq web's factory views: Overview, Queue, Setup, Quality, Improvement and Settings.

Each view reads one factory's own files, git and GitHub through the same `hq` functions the CLI uses, and writes
nothing: no store of its own, no `hq scores index`, no replay, no decisions sync. A missing or stale file is an empty
state with the command that would make it. The server redacts every view with `redact_data` before sending it.
Settings and Setup also edit hq.yml and roster.yml, through config.py and git only.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from statistics import median

VIEWS = ("overview", "queue", "setup", "quality", "improvement", "settings")
LESSON_CHARS = 4000  # a lesson page's text shown in the view; the page itself stays in the brain
DECISIONS_SHOWN = 500
HEALTH_DAYS = 30  # Quality compares the last this-many days of runs with the same span before them
RUN_FIELDS = ("repo", "slug", "status", "start_at", "healthy", "health_reason", "builder_model", "builder_effort",
              "checker_model", "checker_effort", "sessions", "checks", "fix_rounds", "defects", "first_check_clean",
              "hours_spec_to_end", "corrections", "escaped", "sweep", "active_minutes", "cost")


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

def scorecard(h, root: Path) -> dict:
    """The Seats, Repos, Retrieval, Runs and Judge scores tables `hq scores scorecard` writes, from .hq/scores.db
    read-only."""
    db = root / ".hq" / "scores.db"
    if not db.is_file():
        return {"missing": "No .hq/scores.db yet. Run `hq scores index` in this factory to build it."}
    try:
        rows, repo_rows, skipped = h.scores_read(db)
        prices = h.load_prices(root)  # read now, so an edited prices.yml shows without `hq scores index`
        t = h.scores_tables(rows, repo_rows, None, prices)
        rows = h.priced(rows, prices)
        judges = h.judge_table(db, None)
    except h.HqError as e:
        return {"error": str(e)}
    tables = [{"title": title, "headers": t[title][0], "rows": t[title][1]} for title in ("Seats", "Repos", "Retrieval", "Runs")]
    if judges[1]:
        tables.append({"title": "Judge scores", "headers": judges[0], "rows": judges[1]})
    total = t["Repos"][1][-1]  # the Total row: name, scored runs, corrections, corrections per change
    indexed = modified(db)
    return {"tables": tables, "skipped": skipped, "indexed_at": indexed,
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


def trials(h, root: Path) -> dict:
    """scores/trials.jsonl read-only, newest trial first: an active trial's runs so far against its horizon, and each
    closed trial's comparison numbers and verdict. Run counts come from .hq/scores.db when it is there."""
    lines = h.read_trials(root)
    if not lines:
        return {"missing": "No builder challenger trials yet. Add a model to the build seat's challenger pool in "
                           "Setup, or to roster.yml seats.build.pool, to start one."}
    db, runs = root / ".hq" / "scores.db", []
    try:
        runs = h.scores_read(db)[0] if db.is_file() else []
    except h.HqError as e:
        return {"error": str(e)}
    headers, rows = h.trials_table(h.trial_states(lines), runs, h.load_prices(root))
    return {"headers": headers, "rows": rows, "indexed": db.is_file()}


def quality(h, root: Path) -> dict:
    return {"scorecard": scorecard(h, root), "benchmarks": benchmarks(h, root), "trials": trials(h, root)}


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
    if not (root / "roster.yml").is_file():
        config = root / ".jflow" / "config.json"
        if not config.is_file():
            return {"source": None, "missing": "No roster.yml and no .jflow/config.json: this factory sets no seats."}
        try:
            seats = json.loads(config.read_text(encoding="utf-8")).get("seats") or {}
        except (ValueError, AttributeError) as e:
            return {"source": ".jflow/config.json", "error": f".jflow/config.json: cannot read: {type(e).__name__}"}
        return {"source": ".jflow/config.json", "seats": {step: seat_chain(seats.get(step)) for step in h.SEAT_STEPS
                                                          if isinstance(seats.get(step), dict)}}
    try:
        roster = h.load_roster(root)
    except h.HqError as e:
        return {"source": "roster.yml", "error": str(e)}
    roles, role_errors = h.load_roles(root)
    harnesses, harness_errors = h.load_harnesses(root)
    seats = roster.get("seats") if isinstance(roster.get("seats"), dict) else {}
    repos = roster.get("repos") if isinstance(roster.get("repos"), dict) else {}
    return {
        "source": "roster.yml",
        "seats": {step: seat_chain(seats.get(step)) for step in h.SEAT_STEPS if isinstance(seats.get(step), dict)},
        "overrides": {str(repo): {step: seat_chain(seat) for step, seat in (entry.get("seats") or {}).items()}
                      for repo, entry in repos.items() if isinstance(entry, dict)},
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
    cfg = h.load_instance(root)
    if isinstance(cfg.get("lanes"), dict):
        return {"source": "hq.yml", "lanes": cfg["lanes"], "default_lane": cfg.get("default_lane")}
    return {"source": "engine defaults: hq.yml sets no lanes", "lanes": h.DEFAULT_LANES,
            "default_lane": h.DEFAULT_LANE}


def setup(h, root: Path) -> dict:
    return {"agents": agents(h, root), "lanes": lanes(h, root)}


# ---------------------------------------------------------------- Improvement

def lessons(h, root: Path) -> dict:
    """The brain's wiki/lessons pages, from the brain `hq brain` finds for this factory: a factory without
    `env_paths: true` reads only its hq.yml `brain`, never $HQ_BRAIN or ../hq-brain."""
    brain = h.configured_brain(root)
    if not brain:
        return {"brain": None, "lessons": [], "missing": "No hq-brain for this factory: set `brain` in its hq.yml"
                + ("" if h.shares_env(root) else ", or `env_paths: true` to use $HQ_BRAIN and ../hq-brain") + "."}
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


def decisions(h, root: Path) -> dict:
    """scores/decisions.jsonl, newest first."""
    path = root / h.DECISIONS_LOG
    if not path.is_file():
        return {"records": [], "missing": "No scores/decisions.jsonl yet: answers and `hq decisions sync` write it."}
    records = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    records.reverse()  # the log appends, so the file's end is newest; the sort keeps that order within one time
    records.sort(key=lambda r: str(r.get("at") or ""), reverse=True)
    return {"records": records[:DECISIONS_SHOWN], "total": len(records)}


def improvement(h, root: Path) -> dict:
    return {"lessons": lessons(h, root), "decisions": decisions(h, root)}


# ---------------------------------------------------------------- Settings

def triggers(on) -> list[str]:
    if isinstance(on, str):
        return [on]
    if isinstance(on, (list, dict)):
        return [str(t) for t in on]
    return []


def workflows(h, root: Path) -> list[dict]:
    out = []
    folder = root / ".github" / "workflows"
    for path in sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")]):
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            data = h.yaml.safe_load(text)
        except h.yaml.YAMLError:
            data = None
        data = data if isinstance(data, dict) else {}
        # YAML 1.1 reads a bare `on:` key as true.
        out.append({"file": path.name, "name": data.get("name"), "triggers": triggers(data.get("on", data.get(True))),
                    "yaml": text})
    return out


def checkout(h, root: Path, repo: str) -> dict:
    try:
        return {"repo": repo, "checkout": str(h.find_checkout(root, repo)), "error": None}
    except h.HqError as e:
        return {"repo": repo, "checkout": None, "error": str(e).splitlines()[0]}


def host_brains(h) -> dict:
    """factories.yml `brains:`, read fresh: each name, its checkout and whether it holds raw/. A broken file or key is
    a warning, never an error, so Settings still loads."""
    try:
        named = h.named_brains()
    except h.HqError as e:
        return {"file": str(h.factories_file()), "brains": [], "warning": str(e)}
    brains = []
    for name, path in named.items():
        at = Path(path).expanduser()
        brains.append({"name": name, "path": str(at), "valid": (at / "raw").is_dir()})
    return {"file": str(h.factories_file()), "brains": brains, "warning": None}


def own_brain(h, root: Path) -> dict:
    """The factory's own brain checkout and where it came from: hq.yml, $HQ_BRAIN or ../hq-brain, as `hq brain`
    finds it. Without `env_paths: true` only hq.yml counts, and the other two are never read."""
    tried = h.brain_candidates(root)
    for source, path in tried:
        if (Path(path) / "raw").is_dir():
            return {"path": str(Path(path).resolve()), "source": source, "missing": None}
    why = [f"{source} {Path(path).resolve()} has no raw/ folder" for source, path in tried]
    if not any(source == "hq.yml" for source, _ in tried):
        why.insert(0, "hq.yml sets no brain")
    if not h.shares_env(root):
        why.append("Shared paths is off, so hq looks nowhere else")
    elif not any(source == "$HQ_BRAIN" for source, _ in tried):
        why.insert(-1, "$HQ_BRAIN is not set")
    return {"path": None, "source": None, "missing": f"No brain checkout found: {'; '.join(why)}."}


def knowledge(h, root: Path) -> dict:
    own = own_brain(h, root)
    try:
        upstream, error = h.upstream_entries(root, Path(own["path"]) if own["path"] else None), None
    except h.HqError as e:  # factories.yml brains: is broken, so named entries cannot resolve
        upstream, error = [], str(e)
    host = host_brains(h)
    return {"own": own, "upstream": upstream, "upstream_error": error,
            "host_brains": [b["name"] for b in host["brains"]]}


def people(h, cfg: dict, know: dict) -> list[dict]:
    """hq.yml `people` as {login, handle, pages}: each brain layer, factory then upstream in order, that holds
    wiki/people/<handle>.md, where `hq brain recall` reads the person's preferences. A handle `hq check all` would
    reject is looked up nowhere."""
    mapped = cfg.get("people")
    brains = [("factory", know["own"]["path"])] + [(f"{h.UPSTREAM_PREFIX}{u['name']}", u["path"])
                                                   for u in know["upstream"] if not u["skip"]]
    out = []
    for login, handle in mapped.items() if isinstance(mapped, dict) else []:
        ok = isinstance(handle, str) and h.HANDLE_RE.fullmatch(handle)
        pages = [{"layer": layer, "path": str(Path(brain) / "wiki" / "people" / f"{handle}.md")}
                 for layer, brain in brains if ok and brain and (Path(brain) / "wiki" / "people" / f"{handle}.md").is_file()]
        out.append({"login": str(login), "handle": handle if isinstance(handle, str) else str(handle), "pages": pages})
    return out


def settings(h, root: Path) -> dict:
    cfg = h.load_instance(root)
    switches = {k: v for k, v in cfg.items() if not isinstance(v, (dict, list))}
    know = knowledge(h, root)
    return {"repos": [checkout(h, root, repo) for repo in h.connected_repos(root)], "switches": switches,
            "upstream_brains": cfg.get("upstream_brains") if isinstance(cfg.get("upstream_brains"), list) else [],
            "people": people(h, cfg, know), "knowledge": know, "workflows": workflows(h, root)}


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


def queue(h, root: Path, backlog: bool, open_fn=None, writer_fn=None) -> dict:
    """`hq feed` for the factory's connected repos, with per-repo errors instead of stopping."""
    repos, errors = h.connected_repos(root), []
    columns, items, local = h.feed(root, repos, repos, *gate(h, root), backlog, errors, open_fn=open_fn,
                                   writer_fn=writer_fn)
    return {"columns": columns, "items": items, "local_runs": local, "errors": errors}


def filter_queue(h, root: Path, full: dict, backlog: bool) -> dict:
    """Drop Backlog items from a cached full queue when the view asks for Feed only."""
    if backlog:
        return full
    _, gate_column = gate(h, root)
    columns = list(dict.fromkeys([gate_column, "Review", "In Progress", "Ready", "Next"]))
    return {**full, "columns": columns, "items": [i for i in full["items"] if i["column"] in columns or i["run"]]}
