"""Active agent minutes and API-equivalent cost per run (#216): prices.yml, step usage in .hq/scores.db, and the
read-time rollups `hq scores`, docs/scorecard.md and hq web Quality show."""
import json
import sqlite3
from pathlib import Path

import hq
import pytest
import yaml
from test_scores import write_run

REPO = Path(__file__).resolve().parent.parent
OPUS, SOL = "claude-opus-5-5", "gpt-6.1-sol"
PRICES = {"schema_version": 1, "currency": "USD", "unit": "per_million_tokens", "as_of": "2026-12-05",
          "models": {"claude-opus-5.5": {"input": 4, "cached_input": 0.2, "cache_write_input": 5, "output": 20},
                     SOL: {"input": 2.5, "cached_input": 0.25, "output": 10}}}
# One million input, cached and cache-write tokens and 100,000 output: $11.20 on Opus; $6.25 on Sol, whose cache
# write falls back to its input price.
TOKENS = {"input": 1_000_000, "cached_input": 1_000_000, "cache_write_input": 1_000_000, "output": 100_000}
ROUTING = {"lane": "jflow", "harness": "claude-code", "selection_policy": "incumbent"}


def step(name, model=OPUS, **extra):
    return {"step": name, "model": model, "effort": "high", "at": "2026-12-01T10:00:00+00:00", **extra}


def usage(for_step, seconds, **extra):
    return {"v": 1, "step": "usage", "for_step": for_step, "tokens": TOKENS, "active_seconds": seconds,
            "at": "2026-12-01T11:00:00+00:00", **ROUTING, **extra}


def done(**extra):
    return step("done", summary={"sessions": 2, "checks": 2, "fix_rounds": 1}, **extra)


@pytest.fixture
def factory(tmp_path):
    """An instance with prices.yml scoring one file-mode repo; `runs` writes that repo's runs and indexes them."""
    root, repo = tmp_path / "inst", tmp_path / "repo"
    (root / ".hq").mkdir(parents=True)
    (root / "hq.yml").write_text("schema_version: 1\nname: t\n")
    (root / ".hq" / "scores-repos.txt").write_text(f"{repo}\n")
    (root / "prices.yml").write_text(yaml.safe_dump(PRICES))

    def runs(**by_slug):
        for slug, records in by_slug.items():
            write_run(repo, slug, records)
        assert hq.main(["--root", str(root), "scores", "index"]) == 0
        return root

    return runs


def report(root, capsys):
    """`hq scores` as {slug: (Active min, Cost)} and {(role, model): (Median active min, Median cost)}."""
    assert hq.main(["--root", str(root), "scores"]) == 0
    out = capsys.readouterr().out
    runs, seats = ([tuple(c.strip() for c in line.strip("|").split("|")) for line in part.splitlines()
                    if line.startswith("| ")][1:] for part in out.split("Repos\n")[0].split("Seats\n"))
    return {r[1]: r[-2:] for r in runs}, {r[:2]: r[-2:] for r in seats}


FULL = [step("spec"), step("build", tokens=TOKENS, active_seconds=600, **ROUTING), step("check", SOL),
        usage("check", 300, harness="codex"), step("fix", n=1), usage("fix", 240), step("check", SOL),
        done(), usage("done", 60), usage("check", 180, n=2)]


def test_whole_loop_cost_and_minutes_reprice_without_reindex(factory, capsys):  # row 1
    root = factory(one=FULL, two=[step("spec"), step("build"), step("check", SOL), done()])
    con = sqlite3.connect(root / ".hq" / "scores.db")
    stored = con.execute("SELECT step, n, model, input, cached_input, cache_write_input, output, active_seconds, "
                         "harness FROM step_usage WHERE run = 1").fetchall()
    assert stored == [("spec", 1, OPUS, None, None, None, None, None, None),
                      ("build", 1, OPUS, *TOKENS.values(), 600, "claude-code"),
                      ("check", 1, SOL, *TOKENS.values(), 300, "codex"),
                      ("fix", 1, OPUS, *TOKENS.values(), 240, "claude-code"),
                      ("check", 2, SOL, *TOKENS.values(), 180, "claude-code"),
                      ("done", 1, OPUS, *TOKENS.values(), 60, "claude-code")]
    assert con.execute("SELECT status, healthy, sessions, checks, fix_rounds, active_seconds, lane, builder_harness, "
                       "checker_harness, selection_policy, tokens FROM runs ORDER BY slug").fetchall() == [
        ("done", 1, 2, 2, 1, 1380, "jflow", "claude-code", "codex", "incumbent", 5 * sum(TOKENS.values())),
        ("done", 1, 2, 2, 1, None, None, None, None, None, None)]
    runs, seats = report(root, capsys)
    # 1380 seconds; three Opus steps at $11.20 and two Sol checks at $6.25
    assert runs == {"one": ("23", "46.1"), "two": ("unknown", "unknown")}
    assert seats[("builder", "claude-opus-5.5")] == ("23", "46.1")
    assert seats[("checker", "gpt-6.1-sol")] == ("4", "6.25")  # per check: 5 and 3 minutes, $6.25 each
    prices = yaml.safe_load((root / "prices.yml").read_text())
    prices["models"] = {m: {k: v * 2 for k, v in p.items()} for m, p in prices["models"].items()}
    (root / "prices.yml").write_text(yaml.safe_dump(prices))
    assert report(root, capsys)[0]["one"] == ("23", "92.2")
    assert hq.main(["--root", str(root), "scores", "scorecard"]) == 0
    page = (root / "docs" / "scorecard.md").read_text()
    assert "| Sweep | Active min | Cost |" in page and "| 23 | 92.2 |" in page
    assert "| Median active min | Median cost |" in page


def test_partial_usage_and_unpriced_models_are_unknown(factory, capsys):  # row 2
    full = [usage("build", 120), usage("check", 60), usage("done", 30)]
    root = factory(
        a=[step("spec"), step("build"), step("check", SOL), done(), *full],
        b=[step("spec"), step("build"), step("check", SOL), done(), usage("build", 120), usage("done", 30)],
        c=[step("spec"), step("build", "mystery-1"), step("check", SOL), done(model="mystery-1"), *full])
    runs, seats = report(root, capsys)
    assert runs == {"a": ("3.5", "28.65"), "b": ("unknown", "unknown"), "c": ("3.5", "unknown")}
    assert seats[("builder", "claude-opus-5.5")] == ("3.5", "28.65")  # b is left out of the medians
    assert seats[("builder", "mystery-1")] == ("3.5", "unknown")
    assert seats[("checker", "gpt-6.1-sol")] == ("1", "6.25")  # a and c's checks; b's check has no usage


def test_no_prices_yml_leaves_cost_unknown_and_minutes_known(factory, capsys):
    root = factory(one=FULL)
    (root / "prices.yml").unlink()
    assert report(root, capsys)[0]["one"] == ("23", "unknown")


def test_old_index_without_step_usage_asks_for_a_rebuild(factory, capsys):
    root = factory(one=FULL)
    with sqlite3.connect(root / ".hq" / "scores.db") as con:
        con.execute("DROP TABLE step_usage")
    assert hq.main(["--root", str(root), "scores"]) == 1
    assert "no step_usage table; rebuild it with `hq scores index`" in capsys.readouterr().err


@pytest.mark.parametrize("change, fault", [
    ({"models": {OPUS: {"input": -1, "cached_input": 0, "output": 1}}}, "input must be a finite number of 0 or more"),
    ({"models": {OPUS: {"input": 1, "cached_input": 0, "output": 1, "reasoning": 2}}}, "unknown key 'reasoning'"),
    ({"models": {OPUS: {"input": True, "cached_input": 0, "output": 1}}}, "input must be a finite number"),
    ({"models": {OPUS: {"input": 1, "output": 1}}}, "cached_input is missing"),
    ({"source": "list"}, "unknown key 'source'"),
    ({"as_of": "2026-13-01"}, "as_of must be a date"),
    ({"as_of": "yesterday"}, "as_of must be a date"),
    ({"currency": "EUR"}, "currency must be USD"),
    ({"note": "sk-ant-" + "x" * 30}, "looks like it contains a secret"),
])
def test_check_all_validates_prices_yml(tmp_path, capsys, change, fault):  # row 3
    root = tmp_path / "inst"
    assert hq.main(["init", str(root)]) == 0
    capsys.readouterr()
    assert hq.main(["--root", str(root), "check", "all"]) == 0  # no prices.yml is fine
    assert "all check passed" in capsys.readouterr().out
    (root / "prices.yml").write_text(yaml.safe_dump({**PRICES, **change}))
    assert hq.main(["--root", str(root), "check", "all"]) == 1
    out = capsys.readouterr().out
    assert fault in out and "x" * 30 not in out


def test_hq_prices_cover_every_harness_model():
    assert hq.check_prices(REPO) == []
    priced = {hq.model_key(m) for m in yaml.safe_load((REPO / "prices.yml").read_text())["models"]}
    offered = {hq.model_key(m) for path in (REPO / "harnesses").glob("*.yml")
               for models in yaml.safe_load(path.read_text())["models"].values() for m in models}
    assert offered <= priced


def test_usage_records_never_reach_the_sweep_or_feed():
    line = json.dumps(usage("build", 5))
    assert hq.parse_record(line, "x", lambda *a: None) == []
    assert hq.parse_record(line, "x", lambda *a: None, retrieval=True)[0]["for_step"] == "build"
