#!/usr/bin/env python3
"""Offline CLI for the supervision replay benchmark (benchmarks/supervision/README.md).

Subcommands:
  check-cases      Validate the seven public synthetic case definitions.
  check-examples   Run labelled good and bad examples for all seven cases offline.
  check-authority  Run the six authority-preservation recovery scenarios offline.
  baseline         Verify the immutable pre-#301 baseline at Base and optionally recover it locally.
  score            Score one recorded local run JSON and print a report (or save locally).
  compare          Compare two recorded local runs and flag any incomplete or mismatched run.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import scorer  # noqa: E402 - script runs directly via `python3 benchmarks/supervision/replay.py`


def _write_local(out: str | None, text: str, repo_root: Path | None) -> None:
    if not out:
        return
    dest = scorer.ensure_local_output_path(Path(out), repo_root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")


def _emit(payload: dict, text: str, as_json: bool, out: str | None, repo_root: Path | None) -> None:
    rendered = json.dumps(payload, indent=2, sort_keys=True) + "\n" if as_json else text
    _write_local(out, rendered, repo_root)
    sys.stdout.write(rendered)


def cmd_check_cases(args: argparse.Namespace) -> int:
    suite = scorer.load_cases(Path(args.cases))
    errors = scorer.validate_cases(suite)
    if errors:
        print("\n".join(f"FAIL {err}" for err in errors))
        return 1
    print(f"OK: {len(suite['cases'])} synthetic cases validated (suite {suite['suite_version']})")
    return 0


def cmd_check_examples(args: argparse.Namespace) -> int:
    suite = scorer.load_cases(Path(args.cases))
    examples = scorer.load_examples(Path(args.examples))
    report = scorer.check_examples(suite, examples)
    lines = [
        f"Cases: {report['cases']}, passes: {report['passes']}, failures: {report['failures']}",
    ]
    for item in report["results"]:
        g, b = item["good"], item["bad"]
        codes = ", ".join(dict.fromkeys(f["code"] for f in b["failures"])) or "none"
        lines.append(
            f"- {item['case_id']}: good={'pass' if g['passed'] else 'fail'} "
            f"({scorer.fmt_value(g['time_seconds'], 'seconds')}s, ${scorer.fmt_value(g['cost_usd'], 'cost')}) | "
            f"bad={'pass' if b['passed'] else 'fail'} "
            f"({scorer.fmt_value(b['time_seconds'], 'seconds')}s, ${scorer.fmt_value(b['cost_usd'], 'cost')}, {codes})"
        )
    if report["errors"]:
        lines += ["Errors:", *[f"- {err}" for err in report["errors"]]]
    _emit(report, "\n".join(lines) + "\n", args.json, args.out, scorer.find_repo_root())
    return 0 if report["ok"] else 1


def cmd_check_authority(args: argparse.Namespace) -> int:
    suite = scorer.load_cases(Path(args.cases))
    examples = scorer.load_examples(Path(args.examples))
    report = scorer.check_authority(suite, examples)
    lines = []
    for item in report["results"]:
        codes = ", ".join(dict.fromkeys(item["failures"])) or "none"
        lines.append(f"- {item['name']}: {'pass' if item['passed'] else 'fail'} (failures: {codes})")
    if report["errors"]:
        lines += ["Errors:", *[f"- {err}" for err in report["errors"]]]
    _emit(report, "\n".join(lines) + "\n", args.json, args.out, scorer.find_repo_root())
    return 0 if report["ok"] else 1


def cmd_baseline(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo).resolve() if args.repo else scorer.find_repo_root(HERE)
    if repo_root is None:
        print("cannot find git repository root; pass --repo DIR", file=sys.stderr)
        return 1
    out_dir = Path(args.recover) if args.recover else None
    try:
        info = scorer.recover_baseline(repo_root, Path(args.baseline), out_dir)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    lines = [
        f"Baseline: {info['id']} @ {info['base_commit']}",
        f"Bundle SHA-256: {info['bundle_sha256']}",
        *[f"- {f['path']} (blob {f['blob_sha'][:12]}, sha256 {f['sha256'][:12]}, {f['bytes']} bytes)" for f in info["files"]],
    ]
    if info["recovered_to"]:
        lines.append(f"Recovered to: {info['recovered_to']}")
    rendered = json.dumps(info, indent=2, sort_keys=True) + "\n" if args.json else "\n".join(lines) + "\n"
    sys.stdout.write(rendered)
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    suite = scorer.load_cases(Path(args.cases))
    run = scorer.load_json(Path(args.run))
    scored = scorer.score_run(run, suite)
    try:
        _emit(scored, scorer.format_run_report(scored), args.json, args.out, scorer.find_repo_root())
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0 if not scored["flags"] else 2


def cmd_compare(args: argparse.Namespace) -> int:
    suite = scorer.load_cases(Path(args.cases))
    run_a = scorer.load_json(Path(args.run_a))
    run_b = scorer.load_json(Path(args.run_b))
    comp = scorer.compare_runs(run_a, run_b, suite)
    try:
        _emit(comp, scorer.format_comparison(comp), args.json, args.out, scorer.find_repo_root())
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0 if comp["comparable"] else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Offline supervision replay scorer and comparator.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check-cases", help="validate the seven synthetic supervision cases")
    p.add_argument("--cases", default=str(scorer.CASES_PATH))
    p.set_defaults(fn=cmd_check_cases)

    p = sub.add_parser("check-examples", help="run labelled good and bad examples for all seven cases")
    p.add_argument("--cases", default=str(scorer.CASES_PATH))
    p.add_argument("--examples", default=str(scorer.EXAMPLES_PATH))
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", help="save output to a local gitignored or external path")
    p.set_defaults(fn=cmd_check_examples)

    p = sub.add_parser("check-authority", help="run the six authority-preservation recovery scenarios")
    p.add_argument("--cases", default=str(scorer.CASES_PATH))
    p.add_argument("--examples", default=str(scorer.EXAMPLES_PATH))
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", help="save output to a local gitignored or external path")
    p.set_defaults(fn=cmd_check_authority)

    p = sub.add_parser("baseline", help="verify the immutable pre-#301 baseline and optionally recover it from git")
    p.add_argument("--baseline", default=str(scorer.BASELINE_PATH))
    p.add_argument("--repo", help="git repository root (default: auto-detected)")
    p.add_argument("--recover", metavar="DIR", help="write verified pre-#301 instruction files to local DIR")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_baseline)

    p = sub.add_parser("score", help="score one recorded local run JSON")
    p.add_argument("run", help="path to a recorded local run JSON file")
    p.add_argument("--cases", default=str(scorer.CASES_PATH))
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", help="save report to a local gitignored or external path")
    p.set_defaults(fn=cmd_score)

    p = sub.add_parser("compare", help="compare two recorded local runs on one setup")
    p.add_argument("run_a", help="path to run A JSON")
    p.add_argument("run_b", help="path to run B JSON")
    p.add_argument("--cases", default=str(scorer.CASES_PATH))
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", help="save comparison report to a local gitignored or external path")
    p.set_defaults(fn=cmd_compare)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
