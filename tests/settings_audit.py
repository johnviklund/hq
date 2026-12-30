"""Finds, in hq's own source, each function that reads a settings file or parses YAML or JSON (#368). settings_manifest.yml
lists what may be found, and test_settings_recovery.py compares the two."""
import ast
import collections
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "cli"
MANIFEST = Path(__file__).with_name("settings_manifest.yml")
LAYER = "settings"  # cli/hq_engine/settings.py, the one module that may parse a settings file
WRITES = {"dump", "dumps", "safe_dump", "SafeDumper", "YAMLError", "JSONDecodeError"}  # all else in yaml and json reads
PARTS = {"parse_yaml", "parse_json", "read_text", "read_yaml", "SettingsLoader", "Profile"}  # the layer's, less its readers
NOT_GIVEN = {"self", "cls", "h", "root"}


def sources(cli=CLI):
    """{module: source}. Module names are unique in cli/, and a package goes by its folder."""
    return {p.parent.name if p.stem == "__init__" else p.stem: p.read_text(encoding="utf-8")
            for p in sorted(cli.rglob("*.py")) if "dist" not in p.parts}


def names(tree):
    """{local name: dotted origin} of every import, whatever name it takes and wherever it is."""
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                found[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                found[a.asname or a.name] = f"{node.module}.{a.name}" if node.module else a.name
    return found


def dotted(node):
    """`a.b.c` as text, None for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def references(module, source, readers, wrappers):
    """{(qualified function, target): count}, where a target is a reader of the layer, a part of it, a wrapper, or
    something of `yaml` or `json` that reads. A reference counts without a call, so an alias or a callback does too."""
    tree, found = ast.parse(source), collections.Counter()
    known = names(tree)
    here = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}

    def target(text, given):
        first, _, rest = text.partition(".")
        origin = first if first in given else known.get(first, f"{module}.{first}" if first in here else first)
        text = ".".join(x for x in (origin, rest) if x)
        owner, _, name = text.rpartition(".")
        owner = owner.rpartition(".")[2]
        owner = "hq" if owner == "h" else owner  # what every module but hq.py calls the hq module
        if name in ("yaml", "json") and owner in ("", "hq") and not (name == first and first in given):
            return name  # the module itself, handed on or looked into with getattr
        if owner in ("yaml", "json"):
            return None if name in WRITES else f"{owner}.{name}"
        if f"{owner}.{name}" in wrappers:
            return f"{owner}.{name}"
        if module != LAYER and owner in (LAYER, "hq") and (name in readers or name in PARTS or (
                owner == LAYER and name.startswith("_"))):  # hq.py passes the layer's names on
            return f"{LAYER}.{name}"
        return None

    def visit(node, where, given=frozenset()):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            function = isinstance(node, ast.FunctionDef)
            inside = given | {a.arg for a in ast.walk(node.args) if isinstance(a, ast.arg)} if function else given
            for part in (*node.decorator_list, *([node.args] if function else node.bases), *node.body):
                visit(part, f"{where}.{node.name}", inside)
            return
        text = dotted(node)
        if text is not None and isinstance(getattr(node, "ctx", None), ast.Load):
            hit = target(text, given)
            if hit:
                found[where, hit] += 1
            return
        for child in ast.iter_child_nodes(node):
            visit(child, where, given)

    for node in tree.body:
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            visit(node, module)
    return found


def parses_what_it_is_given(source, function):
    """Whether a function hands one of its own arguments, or the text of the file it names, straight to a parser. Such a
    wrapper would read a settings file for whoever calls it, so its callers are audited too."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef) and node.name == function:
            given = {a.arg for a in (*node.args.args, *node.args.kwonlyargs)} - NOT_GIVEN
            for call in ast.walk(node):
                name = dotted(call.func) if isinstance(call, ast.Call) else None
                if name and name.rpartition(".")[2] in ("safe_load", "load", "loads", "parse_yaml", "parse_json") and call.args:
                    arg = call.args[0]
                    while isinstance(arg, (ast.Call, ast.Attribute)):
                        arg = arg.func if isinstance(arg, ast.Call) else arg.value
                    if isinstance(arg, ast.Name) and arg.id in given:
                        return True
    return False


def audit(manifest, texts):
    """(settings readers in use, parser sites), as the manifest writes them."""
    readers = {name for family in manifest["settings"].values() for name in family}
    wrappers = {site for group in manifest["parsers"] for site in group.get("wrappers", ())}
    uses, sites = collections.defaultdict(set), collections.defaultdict(dict)
    for module, source in texts.items():
        if module == LAYER:
            continue
        for (where, target), count in references(module, source, readers, wrappers).items():
            if target.startswith(f"{LAYER}.") and target.split(".")[1] in readers:
                uses[target.split(".")[1]].add(where)
            else:
                sites[where][target] = count
    return {k: sorted(v) for k, v in uses.items()}, dict(sites)
