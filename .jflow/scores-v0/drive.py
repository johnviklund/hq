"""Checker driver for scores-v0: builds temp repos for rows 4 and 7 and runs `hq scores` on them.

Usage: python3 .jflow/scores-v0/drive.py row4|row7
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HQ = Path(__file__).resolve().parents[2] / "cli" / "hq.py"


def run_file(repo, slug, lines):
    d = repo / ".jflow" / slug
    d.mkdir(parents=True)
    (d / "run.jsonl").write_text("".join(
        (l if isinstance(l, str) else json.dumps(l)) + "\n" for l in lines))


def finished(day, sessions, model="claude-opus-5.5"):
    at = f"{day}T10:00:00+00:00"
    return [
        {"v": 1, "step": "spec", "at": at, "model": model, "effort": "high"},
        {"v": 1, "step": "build", "at": at, "model": model, "effort": "high"},
        {"v": 1, "step": "check", "at": at, "model": "gpt-6.1-sol", "effort": "high"},
        {"v": 1, "step": "done", "at": at, "model": model, "effort": "high",
         "summary": {"sessions": sessions, "checks": 1, "fix_rounds": 0, "defects": 0,
                     "first_check_clean": True, "net_code": 5, "tests": 1, "hours_spec_to_end": 1.0}},
    ]


def hq(*args):
    p = subprocess.run([sys.executable, str(HQ), "scores", *args], capture_output=True, text=True)
    print(f"$ hq scores {' '.join(args)}\nexit {p.returncode}\n{p.stdout}--- stderr\n{p.stderr}")
    return p


def row4(tmp):
    repo = tmp / "r4"
    for slug, day, n in (("a", "2026-10-01", 2), ("b", "2026-11-02", 3),
                         ("c", "2026-11-03", 4), ("d", "2026-11-04", 6)):
        run_file(repo, slug, finished(day, n))
    hq("--since", "2026-11-01", str(repo))
    hq(str(repo))


def row7(tmp):
    clean, bad = tmp / "clean", tmp / "bad"
    for repo in (clean, bad):
        run_file(repo, "good", finished("2026-11-02", 3))
    run_file(clean, "noisy", finished("2026-11-03", 5))
    noisy = finished("2026-11-03", 5)
    noisy.insert(1, "{this is not json")
    noisy.insert(2, {"v": 1, "step": "decision", "at": "2026-11-03T10:00:00+00:00", "model": "x"})
    noisy[3]["mystery"] = 42
    run_file(bad, "noisy", noisy)
    hq(str(clean))
    hq(str(tmp / "missing-repo"), str(bad))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as t:
        {"row4": row4, "row7": row7}[sys.argv[1]](Path(t))
