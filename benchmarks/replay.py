#!/usr/bin/env python3
"""Replay jflow check on the seed: the benchmark behind hq's check-seat gate (benchmarks/README.md).

For each (repo, run, found_at) group in seed.jsonl and each arm, clone the source repo at found_at,
run one fresh checker session that follows jflow's check.md, and keep its receipt. Then one fixed
judge reads each receipt next to the group's seed defects and says which it names. A defect the
receipt reports that matches no seed line is counted as an extra; on a clean line it is a false alarm.

Usage: replay.py [--arms a,b] [--arm name=vendor:model:effort ...] [--quick] [--only GROUP_SUBSTR]
                 [--label L | --out DIR] [--dry-run] [--score-only] [--jobs N] [--work DIR] [--seed FILE]
                 [--check-md FILE] [--rejudge SRC]
Each run writes into its own folder, results/<date>-<label>/: <arm>/<group>.md (receipt),
<arm>/<group>.json (judge), <arm>/<group>.usage.jsonl (one line per check or judge session, with its
tokens and seconds, kept even when the session left no receipt or no readable reply), run.json and
summary.md. Running the same label again resumes: it skips any group and arm that already
has a receipt, and checks and judges again a group whose receipt is gone. --score-only prints the
summary of an existing folder, such as results/2026-11-08, and starts no session and writes nothing.
--rejudge SRC copies SRC's receipts into the --out or --label folder and grades them again with the
judge only: no check session, and SRC stays as it is. Comparing the two folders with `hq benchmark
--compare` separates the judge's flips from the checker's.
"""
import argparse
import collections
import concurrent.futures
import contextlib
import datetime
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SEED = os.path.join(HERE, "seed.jsonl")
RESULTS = os.path.join(HERE, "results")
CHECK_MD = os.path.expanduser("~/.agents/skills/jflow/references/check.md")
TIMEOUT = 75 * 60
JUDGE_TIMEOUT = 1800
CLI = {
    "openai": lambda model, effort: [
        "codex", "exec", "--json", "-s", "workspace-write", "-c", "approval_policy=\"never\"",
        "-c", "sandbox_workspace_write.network_access=true", "--skip-git-repo-check",
        "-m", model, "-c", f"model_reasoning_effort=\"{effort}\""],
    "anthropic": lambda model, effort: [
        "claude", "-p", "--output-format", "json", "--model", model, "--effort", effort,
        "--permission-mode", "bypassPermissions"],
}
# The four arms of the 2026-11-08 replay; only sol-high's result is kept, in results/2026-11-08.
PRESETS = {
    "sol-medium": "openai:gpt-6.1-sol:medium",
    "sol-high": "openai:gpt-6.1-sol:high",
    "astra-high": "openai:gpt-6-astra:high",
    "fable-high": "anthropic:claude-fable-5-1:high",
}
JUDGE = ["claude", "-p", "--output-format", "json", "--model", "claude-opus-5-5", "--effort", "high"]
# --quick: one clean run, one with a live line, one workflow-review group, one static jflow group.
QUICK = ["corrections-bad-records@aadfcae", "danger-scope@38d8436", "safety-triage@22e6160",
         "drive-py-at-done@78c17f0"]

CHECK_PROMPT = """You are the checker in a replay of a past check. Read {check_md} and follow it, with these changes:
- The key is `{key}`. Base is `{base}`. HEAD ({found_at}) is the code under test. {key_note}
- This is a scratch clone; nobody is available to answer. Do not ask: a row you cannot run is BLOCKED.
- Write the receipt to `.replay/receipt.md` in the template, with header `# check @ {found_at} · {arm}`.
  Do not record, commit, push or print a card. Change no tracked file.
- Leave `.jflow/*/receipts/` and `notes.md` for after your findings are drafted, as check.md says.
Do both passes, then stop."""

JUDGE_PROMPT = """You grade one checker receipt against an answer key of known defects.

Known defects at this commit (id: description):
{known}

Receipt:
<receipt>
{receipt}
</receipt>

A known defect counts as found when a receipt defect, or a BROKEN row's evidence, names the same
fault: the same code path and the same wrong behaviour, even with a different input. A vague
mention of the area is not found. Then list the receipt's numbered defects that match no known defect.
Reply with JSON only: {{"found": {{"<id>": <true|false>}}, "extras": ["<one line per unmatched receipt defect>"]}}"""


def read(path, **kw):
    with open(path, encoding="utf-8", **kw) as f:
        return f.read()


def sh(*args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


def parse_arm(text):
    """'name=vendor:model:effort' or a preset name -> (name, spec). Exits on a bad vendor or shape."""
    name, _, spec = text.partition("=")
    spec = spec or PRESETS.get(name)
    parts = (spec or "").split(":")
    if len(parts) != 3 or not all(parts):
        sys.exit(f"bad arm {text!r}: want name=vendor:model:effort or one of {', '.join(PRESETS)}")
    if parts[0] not in CLI:
        sys.exit(f"bad arm {text!r}: unknown vendor {parts[0]!r}, want one of {', '.join(CLI)}")
    return name, spec


def arm_cmd(spec):
    vendor, model, effort = spec.split(":")
    return CLI[vendor](model, effort)


def usage(text):
    """(input tokens, output tokens) from a CLI's JSON output, or None when it reports none.

    codex --json: sum each turn.completed usage; its input_tokens already include cached input.
    claude --output-format json: the result object's usage; input is fresh plus cache writes and reads.
    """
    found, tin, tout = False, 0, 0
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        u = event.get("usage") if isinstance(event, dict) else None
        if not isinstance(u, dict) or "output_tokens" not in u:
            continue
        if event.get("type") == "turn.completed":
            found, tin, tout = True, tin + u.get("input_tokens", 0), tout + u["output_tokens"]
        elif event.get("type") == "result":
            found, tin, tout = True, tin + sum(u.get(k, 0) for k in (
                "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")), tout + u["output_tokens"]
    return (tin, tout) if found else None


def spend(out, arm, group, role, text, seconds):
    """Append one session's cost to the arm's ledger for the group, whatever the session left behind."""
    u = usage(text)
    os.makedirs(os.path.join(out, arm), exist_ok=True)
    with open(os.path.join(out, arm, f"{group}.usage.jsonl"), "a") as f:
        f.write(json.dumps({"role": role, "input_tokens": u and u[0], "output_tokens": u and u[1],
                            "seconds": round(seconds, 2)}) + "\n")


def find_repo(repo, roots):
    if repo == "private/vehicle-app":
        local = os.path.join(os.path.dirname(SEED), "..", ".hq", "vehicle-app")
        if os.path.isdir(os.path.join(local, ".git")):
            return os.path.realpath(local)
    name = repo.split("/")[-1]
    return next((os.path.join(r, name) for r in roots if os.path.isdir(os.path.join(r, name, ".git"))), None)


def groups(seed=SEED):
    out = collections.OrderedDict()
    with open(seed, encoding="utf-8") as f:
        for text in f:
            line = json.loads(text)
            out.setdefault(f"{line['run']}@{line['found_at'][:7]}", []).append(line)
    return out


def clone(src, sha, dest):
    sh("git", "clone", "-q", "--no-checkout", src, dest, check=True)
    sh("git", "-C", dest, "checkout", "-q", "--detach", sha, check=True)
    sh("git", "-C", dest, "remote", "remove", "origin", check=True)  # nothing can push back
    # Ignored skill folders (a repo's verify-* skill) are part of the surface the checker drives.
    for folder in (".agents/skills", ".claude/skills"):
        source = os.path.join(src, folder)
        if not os.path.isdir(source):
            continue
        for name in os.listdir(source):
            target = os.path.join(dest, folder, name)
            if os.path.lexists(target):
                continue  # tracked at found_at: keep that version
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.islink(os.path.join(source, name)):
                os.symlink(os.readlink(os.path.join(source, name)), target)
            else:
                shutil.copytree(os.path.join(source, name), target, symlinks=True)
    os.makedirs(os.path.join(dest, ".replay"), exist_ok=True)


def run_check(out, group, lines, arm, spec, roots, scratch, check_md=CHECK_MD):
    out_dir = os.path.join(out, arm)
    receipt_path = os.path.join(out_dir, f"{group}.md")
    if os.path.exists(receipt_path):
        return f"{arm} {group}: kept"
    first = lines[0]
    src = find_repo(first["repo"], roots)
    if src is None:
        return f"{arm} {group}: no clone of {first['repo']}"
    with contextlib.suppress(FileNotFoundError):  # a grade of an earlier receipt does not grade the new one
        os.remove(os.path.join(out_dir, f"{group}.json"))
    workdir = tempfile.mkdtemp(prefix=f"{arm}-{group}-", dir=scratch)
    repo_dir = os.path.join(workdir, "repo")
    clone(src, first["found_at"], repo_dir)
    jflow = first["source"] == "jflow"
    key = f".jflow/{first['run']}/spec.md" if jflow else f".workflow/{first['run']}/plan.md"
    note = "" if jflow else ("This run used a plan, not a jflow spec: prove what its acceptance or "
                             "verification section names as Proof rows, then attack.")
    prompt = CHECK_PROMPT.format(check_md=os.path.abspath(check_md), key=key, base=first["base"],
                                 found_at=first["found_at"], key_note=note, arm=arm)
    log = os.path.join(workdir, "session.log")
    start = time.monotonic()
    try:
        with open(log, "w") as f, open(os.path.join(workdir, "session.err"), "w") as err:
            proc = subprocess.run([*arm_cmd(spec), prompt], cwd=repo_dir, stdout=f, stderr=err,
                                  stdin=subprocess.DEVNULL, timeout=TIMEOUT)
        status = f"exit {proc.returncode}"
    except subprocess.TimeoutExpired:
        status = "timeout"
    spend(out, arm, group, "check", read(log, errors="replace"), time.monotonic() - start)
    made = os.path.join(repo_dir, ".replay", "receipt.md")
    if os.path.exists(made):
        shutil.copy(made, receipt_path)  # after spend: a receipt on disk means its cost is too
        shutil.rmtree(repo_dir, ignore_errors=True)
        return f"{arm} {group}: receipt, {status}"
    return f"{arm} {group}: no receipt, {status}, log {log}"


def judge(out, group, lines, arm):
    receipt_path = os.path.join(out, arm, f"{group}.md")
    score_path = os.path.join(out, arm, f"{group}.json")
    if os.path.exists(score_path) or not os.path.exists(receipt_path):
        return
    known = [line for line in lines if line["kind"] != "clean"]
    text = "\n".join(f"{line['id']}: {line['where']}: {line['defect']}" for line in known) or "(none: a clean run)"
    prompt = JUDGE_PROMPT.format(known=text, receipt=read(receipt_path))
    start = time.monotonic()
    try:
        stdout = sh(*JUDGE, prompt, stdin=subprocess.DEVNULL, timeout=JUDGE_TIMEOUT).stdout
    except subprocess.TimeoutExpired as e:  # keep the cost of a judge that ran out of time
        partial = e.stdout or ""
        spend(out, arm, group, "judge", partial.decode(errors="replace") if isinstance(partial, bytes) else partial,
              time.monotonic() - start)
        print(f"judge {arm} {group}: timeout", file=sys.stderr)
        return
    spend(out, arm, group, "judge", stdout, time.monotonic() - start)
    try:
        reply = json.loads(stdout).get("result", stdout)
    except (ValueError, AttributeError):
        reply = stdout
    match = re.search(r"\{.*\}", str(reply), re.DOTALL)
    try:
        result = json.loads(match.group(0))
    except (AttributeError, ValueError):
        result = None
    if not isinstance(result, dict) or not isinstance(result.get("found"), dict) or not isinstance(result.get("extras"), list):
        print(f"judge {arm} {group}: unreadable reply", file=sys.stderr)  # a grade without extras would hide false alarms
        return
    # Only JSON true counts: a judge that writes "false" as a string found nothing.
    result["found"] = {line["id"]: result.get("found", {}).get(line["id"]) is True for line in known}
    with open(score_path, "w") as f:
        json.dump(result, f, indent=1)


def totals(spends):
    """Token sums and minutes over sessions. None when no session ran, or for tokens when any reported none."""
    if not spends:
        return None, None, None
    def add(key):
        return None if any(s[key] is None for s in spends) else sum(s[key] for s in spends)
    return add("input_tokens"), add("output_tokens"), sum(s["seconds"] for s in spends) / 60


def cell(value, minutes=False):
    return "unknown" if value is None else f"{value:.1f}" if minutes else str(value)


def summary(out, chosen, arms, write):
    rows = ["| Arm | Receipts | Found, static | Found, live | Found, all | Extras on defect runs | False alarms on clean runs "
            "| Check input tokens | Check output tokens | Check minutes | Judge input tokens | Judge output tokens | Judge minutes |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    detail = collections.defaultdict(dict)
    silent = []
    for arm in arms:
        receipts = hits = extras = alarms = 0
        by_kind = collections.Counter()
        total = collections.Counter()
        spends = collections.defaultdict(list)
        for group, lines in chosen.items():
            known = [line for line in lines if line["kind"] != "clean"]
            for line in known:
                total[line["kind"]] += 1
            ledger = os.path.join(out, arm, f"{group}.usage.jsonl")
            for text in read(ledger).splitlines() if os.path.exists(ledger) else []:
                spent = json.loads(text)
                spends[spent["role"]].append(spent)
                if spent["input_tokens"] is None:
                    silent.append(f"{arm} {group} ({spent['role']})")
            path = os.path.join(out, arm, f"{group}.json")
            if not os.path.exists(path):
                for line in lines:
                    detail[line["id"]][arm] = "-"
                continue
            receipts += 1
            score = json.loads(read(path))
            for line in known:
                found = score["found"].get(line["id"]) is True
                by_kind[line["kind"]] += bool(found)
                hits += bool(found)
                detail[line["id"]][arm] = "found" if found else "missed"
            if known:
                extras += len(score.get("extras", []))
            else:
                alarms += len(score.get("extras", []))
                detail[lines[0]["id"]][arm] = f"{len(score.get('extras', []))} alarms"
        (ci, co, cm), (ji, jo, jm) = totals(spends["check"]), totals(spends["judge"])
        rows.append(f"| {arm} | {receipts}/{len(chosen)} | {by_kind['static']}/{total['static']} "
                    f"| {by_kind['live']}/{total['live']} | {hits}/{sum(total.values())} | {extras} | {alarms} "
                    f"| {cell(ci)} | {cell(co)} | {cell(cm, True)} | {cell(ji)} | {cell(jo)} | {cell(jm, True)} |")
    rows += ["", "| Seed line | " + " | ".join(arms) + " |", "|---|" + "---|" * len(arms)]
    for lines in chosen.values():
        for line in lines:
            rows.append(f"| {line['id']} ({line['kind']}) | " + " | ".join(detail[line["id"]].get(a, "-") for a in arms) + " |")
    text = "# Replay check results\n\n" + "\n".join(rows) + "\n"
    if write:
        with open(os.path.join(out, "summary.md"), "w") as f:
            f.write(text)
        print("\n".join(rows[:2 + len(arms)]))
    else:
        print(text, end="")
    if silent:
        print("No usage reported by: " + ", ".join(silent))


def rejudge(src, out, chosen, arms):
    """Copy src's receipts for every chosen group and arm into out; exit before writing when one is missing."""
    missing = [f"{arm}/{group}.md" for arm in arms for group in chosen
               if not os.path.isfile(os.path.join(src, arm, f"{group}.md"))]
    if missing:
        sys.exit(f"--rejudge {src}: missing receipt {', '.join(missing)}; a re-judge needs every receipt")
    for arm in arms:
        os.makedirs(os.path.join(out, arm), exist_ok=True)
        for group in chosen:
            target = os.path.join(out, arm, f"{group}.md")
            if not os.path.exists(target):  # a resumed re-judge keeps its copies and grades
                shutil.copy(os.path.join(src, arm, f"{group}.md"), target)


def out_dir(args):
    if args.out:
        return os.path.abspath(args.out)
    if args.label:
        # The same label again resumes that run, even one started on an earlier day.
        earlier = sorted(glob.glob(os.path.join(RESULTS, f"????-??-??-{glob.escape(args.label)}")))
        if earlier:
            return earlier[-1]
    label = args.label or datetime.datetime.now().strftime("%H%M%S")
    return os.path.join(RESULTS, f"{datetime.date.today().isoformat()}-{label}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--arms", help="comma-separated preset names: " + ", ".join(PRESETS))
    parser.add_argument("--arm", action="append", default=[], help="name=vendor:model:effort, repeatable")
    parser.add_argument("--quick", action="store_true", help="only the 4 groups in QUICK")
    parser.add_argument("--only")
    parser.add_argument("--label", help="results/<date>-<label>/; the same label again resumes")
    parser.add_argument("--out", help="an explicit results folder, such as results/ for the 2026-11-08 run")
    parser.add_argument("--dry-run", action="store_true", help="print groups and commands; start and write nothing")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--work", action="append")
    parser.add_argument("--scratch", default=os.environ.get("TMPDIR", tempfile.gettempdir()))
    parser.add_argument("--score-only", action="store_true", help="print an existing folder's summary")
    parser.add_argument("--check-md", default=CHECK_MD, help="the check.md the checkers follow, such as an edited copy")
    parser.add_argument("--seed", default=SEED, help="the seed file (default: seed.jsonl beside this script)")
    parser.add_argument("--rejudge", metavar="SRC", help="grade SRC's receipts again into --out or --label; judge only")
    args = parser.parse_args()
    if (args.score_only or args.rejudge) and not (args.out or args.label):
        sys.exit(f"{'--score-only' if args.score_only else '--rejudge'} needs --out or --label")
    out = out_dir(args)
    meta_path = os.path.join(out, "run.json")
    meta = json.loads(read(meta_path)) if os.path.exists(meta_path) else {}
    if args.rejudge and os.path.realpath(args.rejudge) == os.path.realpath(out):
        sys.exit(f"--rejudge {args.rejudge}: the output folder is the source; use a new --out or --label")
    if args.rejudge and (meta or (os.path.isdir(out) and os.listdir(out))):
        # Resume only a re-judge of the same source: another folder's grades would pass as this source's.
        made_from = meta.get("rejudge_of") and os.path.join(os.path.dirname(out), meta["rejudge_of"])
        if not made_from or os.path.realpath(made_from) != os.path.realpath(args.rejudge):
            sys.exit(f"--rejudge {args.rejudge}: {out} already holds another result; use a new --out or --label")
    if args.rejudge and not meta:  # a new re-judge takes the source's arms, groups and check.md
        meta = {k: v for k, v in json.loads(read(os.path.join(args.rejudge, "run.json"))).items()
                if k in ("arms", "groups", "check_md")}
    all_groups = groups(args.seed)
    asked = [a for names in ([args.arms] if args.arms else []) for a in names.split(",")] + args.arm
    if asked:
        arms = dict(parse_arm(a) for a in asked)
    elif meta.get("arms"):
        arms = meta["arms"]
    elif args.score_only:  # an older folder without run.json: the presets it holds, in preset order
        arms = {a: s for a, s in PRESETS.items() if os.path.isdir(os.path.join(out, a))}
    else:
        arms = dict(PRESETS)
    for name, spec in arms.items():
        # Receipts in an arm's folder belong to the spec that made it; reusing them for another would mislabel them.
        before = meta.get("arms", {}).get(name) or (PRESETS.get(name, "an unrecorded spec")
                                                   if os.path.isdir(os.path.join(out, name)) else spec)
        if before != spec:
            sys.exit(f"arm {name} in {out} was {before}, not {spec}: use a new label or another arm name")
    if args.quick:
        chosen = {g: all_groups[g] for g in QUICK}
    elif meta.get("groups") and not args.only:  # a label keeps the groups it started with
        chosen = {g: all_groups[g] for g in meta["groups"]}
    else:
        chosen = {g: line for g, line in all_groups.items() if not args.only or args.only in g}

    if args.dry_run:
        print(f"Folder: {out}")
        for g, lines in chosen.items():
            kinds = ", ".join(f"{n} {k}" for k, n in collections.Counter(line["kind"] for line in lines).items())
            print(f"Group {g}: {lines[0]['source']}, {kinds}")
        for name, spec in arms.items():
            print(f"Arm {name} ({spec}): {shlex.join(arm_cmd(spec))} <prompt>")
        print(f"Judge: {shlex.join(JUDGE)} <prompt>")
        return 0
    if args.score_only:
        summary(out, chosen, arms, write=False)
        return 0
    if args.rejudge:
        rejudge(args.rejudge, out, chosen, arms)
        with open(meta_path, "w") as f:
            json.dump({**meta, "arms": arms, "groups": list(chosen),
                       "rejudge_of": os.path.relpath(os.path.abspath(args.rejudge), os.path.dirname(out))}, f, indent=1)
        print(f"Folder: {out}", flush=True)
        with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(lambda j: judge(out, *j), [(g, line, a) for g, line in chosen.items() for a in arms]))
        summary(out, chosen, arms, write=True)
        return 0

    with open(args.check_md, "rb") as f:
        check_md = hashlib.sha256(f.read()).hexdigest()
    if meta and meta.get("check_md") != check_md:  # receipts made under another or an unrecorded check.md answer another question
        sys.exit(f"{out} was run with another or an unrecorded check.md, not {args.check_md}: use a new label")
    os.makedirs(out, exist_ok=True)
    meta_arms = {**meta.get("arms", {}), **arms}
    meta_groups = list(dict.fromkeys(meta.get("groups", []) + list(chosen)))
    with open(meta_path, "w") as f:
        json.dump({"arms": meta_arms, "groups": meta_groups, "check_md": check_md}, f, indent=1)
    print(f"Folder: {out}", flush=True)
    roots = args.work or [os.path.expanduser("~/Work"), os.path.expanduser("~")]
    jobs = [(g, line, a) for g, line in chosen.items() for a in arms]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for message in pool.map(lambda j: run_check(out, *j, arms[j[2]], roots, args.scratch, args.check_md), jobs):
            print(message, flush=True)
        list(pool.map(lambda j: judge(out, *j), jobs))
    summary(out, chosen, arms, write=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
