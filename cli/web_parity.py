"""`hq check web`: does hq web still match the config keys and CLI contracts the hq engine validates?

Parity reads each checked schema's keys from the code that validates it, by source, never by running it: a
`V.get("k")`, `V["k"]` or `"k" in V` on the schema's map, a key tuple a loop reads, and literal key sets such as
`allowed`. Every key must appear in `cli/hq_web/` and in the schema's `web/src/` pages, or be listed in
`cli/web_parity.yml` as `permanent` or `deferred` with a reason. A listed key that no longer exists, or that both
sides now handle, is a stale entry and fails too.

Drift (`--base REV`) reads `REV..HEAD`: a new or changed `deferred` entry, or a changed hunk in a schema's source or
an hq web view contract whose mapped `web/src/` pages did not change, is drift. jflow done turns it into a Backlog
issue under `After merge, tell an agent:`.
"""
from __future__ import annotations

import ast
import re
import subprocess
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from pathlib import Path

ALLOWLIST = "cli/web_parity.yml"
CATEGORIES = ("permanent", "deferred")
VIEWS_DIR = "web/src/components/views/"
GLOBAL = VIEWS_DIR + "global.tsx"
FORMS = (VIEWS_DIR + "config-forms.tsx",)  # Settings' and Setup's edit forms
SETUP = (VIEWS_DIR + "config-forms.tsx", VIEWS_DIR + "factory.tsx")  # the forms and the read-only views

# schema: (key sources, web/src pages). A source is (file, function or None for module level, the names that hold
# the schema's map or a literal key set). "flags" and "titles" are the two CLI contracts, read their own way.
SCHEMAS = {
    "factories.yml": ([("cli/hq_web/chat.py", "read_factories_config", ("data",)),
                       ("cli/hq_web/chat.py", "default_permissions", ("data",)),
                       ("cli/hq_web/chat.py", "discover", ("data",)),
                       ("cli/hq_web/t3.py", "settings", ("data",)),
                       ("cli/org.py", "read_host", ("data",))], (GLOBAL,)),
    "org.yml": ([("cli/org.py", "check_org", ("data",))], (GLOBAL, VIEWS_DIR + "factory.tsx")),
    "t3": ([("cli/hq_web/t3.py", None, ("KEYS",)), ("cli/hq_web/t3.py", "settings", ("block",))],
           (GLOBAL, "web/src/lib/api.ts")),
    "hq.yml": ([("cli/hq.py", "check_instance", ("data",)), ("cli/hq.py", "check_rules", ("data",)), ("cli/hq.py", "check_lanes", ("data",)),
                ("cli/vault.py", "check_config", ("data",))], FORMS),
    "lanes": ([("cli/hq.py", "check_lanes", ("lane",))], FORMS),
    "roster.yml": ([("cli/hq.py", "check_roster", ("roster", "allowed"))], FORMS),
    "seats": ([("cli/hq.py", "check_seat", ("seat", "allowed"))], FORMS),
    "agents/*.yml": ([("cli/hq.py", "load_roles", ("data",))], FORMS),
    "harnesses/*.yml": ([("cli/hq.py", "load_harnesses", ("data",))], (VIEWS_DIR + "factory.tsx",)),
    "scores_tables": ([("cli/hq.py", "scores_tables", "titles")], (VIEWS_DIR + "quality.tsx",)),
    "hq web flags": ([("cli/hq.py", "build_parser", "flags")], (GLOBAL,)),
}

# The hq web view contracts: views.py functions and the pages that render them. Any other views.py function maps
# to every page under VIEWS_DIR.
VIEW_PAGES = {
    "overview": (VIEWS_DIR + "overview.tsx",),
    "queue": (VIEWS_DIR + "queue.tsx",), "filter_queue": (VIEWS_DIR + "queue.tsx",),
    "scorecard": (VIEWS_DIR + "quality.tsx",), "health": (VIEWS_DIR + "quality.tsx",),
    "health_numbers": (VIEWS_DIR + "quality.tsx",), "benchmarks": (VIEWS_DIR + "quality.tsx",),
    "quality": (VIEWS_DIR + "quality.tsx",), "trials": (VIEWS_DIR + "quality.tsx",),
    "improvement": (VIEWS_DIR + "improvement.tsx",), "lessons": (VIEWS_DIR + "improvement.tsx",),
    "decisions": (VIEWS_DIR + "improvement.tsx",), "proposals": (VIEWS_DIR + "improvement.tsx",),
    "dreaming": (VIEWS_DIR + "improvement.tsx",), "parse_github_url": (VIEWS_DIR + "improvement.tsx",),
    "brain_github_repo": (VIEWS_DIR + "improvement.tsx",), "redact_gh_error": (VIEWS_DIR + "improvement.tsx", VIEWS_DIR + "factory.tsx"),
    "agents": SETUP, "lanes": SETUP, "setup": SETUP, "seat_chain": SETUP, "names": SETUP,
    "settings": SETUP, "people": SETUP, "knowledge": SETUP, "own_brain": SETUP, "workflows": SETUP, "triggers": SETUP,
    "checkout": SETUP, "host_hq": (GLOBAL,), "host_inventory": (GLOBAL,), "factory_hq": SETUP, "wake_config": SETUP, "wake_status": SETUP,
    "dream_config": SETUP, "workflows_github": SETUP, "factory_github_repo": SETUP,
}


class ParityError(Exception):
    """Not the engine source, or a git or file problem: `hq check web` exits 1."""


def is_engine(root: Path) -> bool:
    """The hq engine's source: hq web's server and its page sources sit beside the CLI."""
    return (root / "cli" / "hq.py").is_file() and (root / "cli" / "hq_web").is_dir() and (root / "web" / "src").is_dir()


def _strings(node) -> list[str]:
    """The text constants of a literal tuple, list or set, and of each one inside it, as in `{"a"} | {"b"}`."""
    return [e.value for n in ast.walk(node) if isinstance(n, (ast.Tuple, ast.List, ast.Set))
            for e in n.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]


def _scope(tree: ast.Module, func: str | None, where: str):
    if func is None:
        return tree
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == func:
            return node
    raise ParityError(f"{where}: no function {func}, which hq check web reads; update SCHEMAS in cli/web_parity.py")


def map_keys(scope, names: tuple[str, ...]) -> set[str]:
    """Keys read from the maps `names` hold, and the keys in a literal set or tuple assigned to one of them. A loop
    variable over a literal tuple, as in `for key in ("a", "b")`, stands for those keys inside its own loop only."""
    keys: set[str] = set()

    def held(node) -> bool:
        return isinstance(node, ast.Name) and node.id in names

    def visit(node, loops: dict):
        def key(arg) -> list[str]:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                return [arg.value]
            return loops.get(arg.id, []) if isinstance(arg, ast.Name) else []

        gens = [node] if isinstance(node, ast.For) else \
            node.generators if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)) else []
        loops = {**loops, **{g.target.id: _strings(g.iter) for g in gens if isinstance(g.target, ast.Name)
                             and isinstance(g.iter, (ast.Tuple, ast.List, ast.Set))}}
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" \
                and held(node.func.value) and node.args:
            keys.update(key(node.args[0]))
        elif isinstance(node, ast.Subscript) and held(node.value):
            keys.update(key(node.slice))
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)) \
                and held(node.comparators[0]):
            keys.update(key(node.left))
        elif isinstance(node, ast.Assign) and any(held(t) for t in node.targets):
            keys.update(_strings(node.value))
        for child in ast.iter_child_nodes(node):
            visit(child, loops)

    visit(scope, {})
    return keys


def table_titles(scope) -> set[str]:
    """The table titles of the dict `scores_tables` returns: its keys whose value is a (headers, rows) tuple."""
    return {k.value for node in ast.walk(scope) if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict)
            for k, v in zip(node.value.keys, node.value.values)
            if isinstance(k, ast.Constant) and isinstance(k.value, str) and isinstance(v, ast.Tuple)}


def web_parser_block(scope) -> list[ast.stmt]:
    """The statements of build_parser from `sp = sub.add_parser("web", ...)` to the next `sp = ...`."""
    block, inside = [], False
    for stmt in scope.body:
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "sp" for t in stmt.targets):
            call = stmt.value
            inside = isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) \
                and call.func.attr == "add_parser" and bool(call.args) and isinstance(call.args[0], ast.Constant) \
                and call.args[0].value == "web"
        if inside:
            block.append(stmt)
    return block


def web_flags(scope) -> set[str]:
    return {a.value for stmt in web_parser_block(scope) for node in ast.walk(stmt)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument"
            for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith("--")}


class Source:
    """The engine's files, read once."""

    def __init__(self, root: Path):
        self.root, self.texts, self.trees = root, {}, {}

    def text(self, rel: str) -> str:
        if rel not in self.texts:
            path = self.root / rel
            try:
                self.texts[rel] = path.read_text(encoding="utf-8") if path.is_file() else ""
            except (OSError, UnicodeError) as e:
                raise ParityError(f"{rel}: cannot read: {type(e).__name__}") from e
        return self.texts[rel]

    def tree(self, rel: str) -> ast.Module:
        if rel not in self.trees:
            if not (self.root / rel).is_file():
                raise ParityError(f"{rel}: missing, and hq check web reads it; update SCHEMAS in cli/web_parity.py")
            try:
                self.trees[rel] = ast.parse(self.text(rel))
            except SyntaxError as e:
                raise ParityError(f"{rel}: cannot parse: line {e.lineno}") from e
        return self.trees[rel]

    def keys(self, schema: str) -> set[str]:
        keys: set[str] = set()
        for rel, func, names in SCHEMAS[schema][0]:
            scope = _scope(self.tree(rel), func, rel)
            keys |= table_titles(scope) if names == "titles" else web_flags(scope) if names == "flags" \
                else map_keys(scope, names)
        return keys

    def python_files(self) -> list[str]:
        return sorted(p.relative_to(self.root).as_posix() for p in (self.root / "cli" / "hq_web").glob("*.py"))

    def handled(self, key: str, files) -> bool:
        word = re.compile(r"(?<![\w-])" + re.escape(key) + r"(?![\w-])")
        return any(word.search(self.text(rel)) for rel in files)


def load_allowlist(text: str | None, where: str) -> tuple[list[dict], list[str]]:
    """(entries, errors) for the allowlist's text; None or blank text is an empty list."""
    if not text or not text.strip():
        return [], []
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return [], [f"{where}: cannot read: {type(e).__name__}"]
    entries = data.get("allow") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return [], [f"{where}: must be a map with `allow:`, a list of schema, key, category and reason entries"]
    good, errors, seen = [], [], set()
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or set(e) != {"schema", "key", "category", "reason"}:
            errors.append(f"{where}: allow[{i}] must have exactly schema, key, category and reason")
            continue
        name = f"{where}: {e['schema']} key {e['key']!r}"
        if e["schema"] not in SCHEMAS:
            errors.append(f"{name}: schema must be one of {', '.join(SCHEMAS)}")
        elif not isinstance(e["key"], str) or not e["key"]:
            errors.append(f"{where}: allow[{i}] key must be non-empty text")
        elif e["category"] not in CATEGORIES:
            errors.append(f"{name}: category must be permanent or deferred, not {e['category']!r}")
        elif not isinstance(e["reason"], str) or not e["reason"].strip():
            errors.append(f"{name}: reason must be non-empty text")
        elif (e["schema"], e["key"]) in seen:
            errors.append(f"{name}: listed twice")
        else:
            seen.add((e["schema"], e["key"]))
            good.append(e)
    return good, errors


def parity(root: Path) -> list[str]:
    """Every parity error: unhandled unlisted keys, bad allowlist entries and stale ones."""
    if not is_engine(root):
        raise ParityError(f"{root} is not the hq engine source (no cli/hq.py, cli/hq_web/ and web/src/), so "
                          "hq check web has nothing to compare; run it in the hq repo")
    src = Source(root)
    entries, errors = load_allowlist(src.text(ALLOWLIST), ALLOWLIST)
    listed = {(e["schema"], e["key"]): e for e in entries}
    python = src.python_files()
    for schema, (_, pages) in SCHEMAS.items():
        keys = src.keys(schema)
        for key in sorted(keys):
            py, web = src.handled(key, python), src.handled(key, pages)
            entry = listed.get((schema, key))
            if entry and py and web:
                errors.append(f"{ALLOWLIST}: {schema} key {key!r} is stale: cli/hq_web/ and web/src/ both handle it "
                              "now, so remove its entry")
            elif not entry and not (py and web):
                missing = " and ".join(side for side, ok in (("cli/hq_web/", py), (", ".join(pages), web)) if not ok)
                errors.append(f"{schema} key {key!r} is not handled by {missing}; handle it in hq web or list it in "
                              f"{ALLOWLIST} as permanent or deferred with a reason")
        errors += [f"{ALLOWLIST}: {schema} key {key!r} is stale: {schema} no longer has it, so remove its entry"
                   for (s, key) in listed if s == schema and key not in keys]
    return errors


# ---------------------------------------------------------------- drift since a base revision

def git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def changed_lines(root: Path, base: str, rel: str) -> list[tuple[int, int]]:
    """The HEAD-side line spans that `base..HEAD` changed in rel; a pure deletion is the line it sits after."""
    out = git(root, "diff", "-U0", f"{base}..HEAD", "--", rel).stdout
    spans = []
    for m in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", out, re.M):
        start, count = int(m[1]), int(m[2] if m[2] is not None else 1)
        spans.append((start, start + max(count, 1) - 1))
    return spans


def symbol_spans(src: Source) -> list[tuple[str, str, tuple[int, int], tuple[str, ...]]]:
    """(file, symbol, HEAD line span, pages) for each contract drift maps to hq web pages. A module-level constant,
    such as views.py's RUN_FIELDS, maps to the pages of the mapped functions in its file that read it."""
    spans, funcs = [], []  # funcs: (file, function node, pages), for the constants each reads
    for schema, (sources, pages) in SCHEMAS.items():
        for rel, func, names in sources:
            scope = _scope(src.tree(rel), func, rel)
            if names == "flags":
                block = web_parser_block(scope)
                if block:
                    spans.append((rel, "hq web flags", (block[0].lineno, block[-1].end_lineno), pages))
            elif func is None:  # a module-level key list such as t3.py's KEYS
                spans += [(rel, t.id, (node.lineno, node.end_lineno), pages) for node in scope.body
                          if isinstance(node, ast.Assign) for t in node.targets
                          if isinstance(t, ast.Name) and t.id in names]
            else:
                spans.append((rel, f"{func} ({schema})", (scope.lineno, scope.end_lineno), pages))
                funcs.append((rel, scope, pages))
    views = "cli/hq_web/views.py"
    for node in src.tree(views).body:
        if isinstance(node, ast.FunctionDef):
            pages = VIEW_PAGES.get(node.name, (VIEWS_DIR,))
            spans.append((views, node.name, (node.lineno, node.end_lineno), pages))
            funcs.append((views, node, pages))
    for rel in sorted({f for f, _, _ in funcs}):
        body = src.tree(rel).body
        helpers = {n.name: n for n in body if isinstance(n, ast.FunctionDef)}
        for node in body:
            targets = node.targets if isinstance(node, ast.Assign) else \
                [node.target] if isinstance(node, (ast.AugAssign, ast.AnnAssign)) else []
            for t in targets:
                if not isinstance(t, ast.Name):
                    continue
                pages = tuple(dict.fromkeys(p for f, scope, ps in funcs if f == rel
                                            and t.id in reads(scope, helpers) for p in ps))
                if pages:
                    spans.append((rel, t.id, (node.lineno, node.end_lineno), pages))
    return spans


def reads(scope, helpers: dict) -> set[str]:
    """The names a function reads, itself or through the same file's functions it calls, such as
    default_permissions reading PERMISSION_MODES through validate_permissions."""
    names, todo, seen = set(), [scope], set()
    while todo:
        node = todo.pop()
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and n.id not in names:
                names.add(n.id)
                if n.id in helpers and n.id not in seen:
                    seen.add(n.id)
                    todo.append(helpers[n.id])
    return names


def drift(root: Path, base: str) -> list[str]:
    """What base..HEAD changed that hq web pages have not caught up with, one line each."""
    if git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").returncode:
        raise ParityError(f"--base {base!r} is not a git revision in {root}")
    names = git(root, "diff", "--name-only", f"{base}..HEAD")
    if names.returncode:
        raise ParityError(f"git diff {base}..HEAD failed: {(names.stderr or names.stdout).strip()}")
    changed = set(names.stdout.split())
    src, items = Source(root), []

    def stale(pages) -> bool:  # none of the pages changed; a folder stands for every page in it
        return not any(f == p or (p.endswith("/") and f.startswith(p)) for f in changed for p in pages)

    if ALLOWLIST in changed:
        old = git(root, "show", f"{base}:{ALLOWLIST}")
        before = {(e["schema"], e["key"]): e for e in load_allowlist(old.stdout if not old.returncode else None,
                                                                     ALLOWLIST)[0]}
        for e in load_allowlist(src.text(ALLOWLIST), ALLOWLIST)[0]:
            if e["category"] == "deferred" and before.get((e["schema"], e["key"])) != e:
                pages = SCHEMAS[e["schema"]][1]
                items.append(f"`{e['schema']}` key `{e['key']}` is deferred, not shown in hq web: {e['reason'].strip()} "
                             f"Show it through cli/hq_web/ in {', '.join(pages)}, then remove its entry from {ALLOWLIST}.")
    by_file: dict[str, list[tuple[int, int]]] = {}
    for rel, symbol, (first, last), pages in dict.fromkeys(symbol_spans(src)):
        if rel not in changed or not stale(pages):
            continue
        spans = by_file.setdefault(rel, changed_lines(root, base, rel))
        if any(a <= last and b >= first for a, b in spans):
            items.append(f"`{rel}` `{symbol}` changed and {', '.join(pages)} did not; check that hq web still shows "
                         "what it returns or validates.")
    return items


def backlog_issue(base: str, items: list[str]) -> str:
    """The ready-to-paste block jflow done puts in the pull request under **What you need to do**."""
    return "\n".join([
        f"hq web drift since {base}: {len(items)} change{'s' if len(items) != 1 else ''} hq web pages do not show yet.",
        "", "After merge, tell an agent:", "```md",
        "File a Backlog issue labelled `todo` titled \"hq web: catch up with the CLI\" with this body:", "",
        *[f"- {item}" for item in items], "```"])
