"""Read-only operations architecture census. See README.md for the pipeline."""
import ast
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

PY = "plugins/operations/"
TS = "apps/desktop/src/plugins/operations/"
source = json.load(sys.stdin)
files = set(source["files"])
lines = {}
groups = {}
report = {}


def measure(key, names, root=""):
    names = sorted(names)
    groups[key] = names
    for name in names:
        if name not in lines:
            lines[name] = len(Path(name).read_bytes().splitlines())
    result = {"files": len(names), "lines": sum(lines[f] for f in names)}
    if root:
        result["flat"] = sum("/" not in f.removeprefix(root) for f in names)
        result["largest"] = sorted(((lines[f], f.removeprefix(root)) for f in names), reverse=True)[:5]
    report[key] = result


measure("plugin", [p for p in files if p.startswith(PY) and p.endswith(".py")], PY)
measure("dashboard", [p for p in groups["plugin"] if p.startswith(PY + "dashboard/")])
measure("python_tests", [p for p in files if p.startswith("tests/plugins/test_operations") and p.endswith(".py")])
measure("devtools", [p for p in files if p.startswith("devtools/operations") and p.endswith(".py")])
ui = [p for p in files if p.startswith(TS) and p.endswith((".ts", ".tsx"))]
measure("ui_tests", [p for p in ui if re.search(r"\.(test|spec)\.", p)])
measure("ui", set(ui) - set(groups["ui_tests"]), TS)
measure("ui_debug", [p for p in groups["ui"] if p.startswith(TS + "debug/")])
measure("desktop_main", [p for p in files if p.startswith("apps/desktop/electron/") and p.endswith((".ts", ".mjs"))
                         and not re.search(r"\.(test|spec)\.", p)])
for root in ("agent", "gateway", "cron", "state", "hermes_cli", "tools", "pm"):
    measure(root, [p for p in files if p.startswith(root + "/") and p.endswith(".py")])


def module(f):
    return f[:-3].replace("/", ".").removesuffix(".__init__")


def components(graph):
    # Tarjan. An SCC in the all-import graph is not necessarily a startup cycle.
    index, low, stack, active, result = {}, {}, [], set(), []

    def visit(v):
        index[v] = low[v] = len(index)
        stack.append(v)
        active.add(v)
        for w in sorted(graph[v]):
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in active:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            group = []
            while True:
                w = stack.pop()
                active.remove(w)
                group.append(w)
                if w == v:
                    break
            if len(group) > 1:
                result.append(sorted(group))

    for name in sorted(graph):
        if name not in index:
            visit(name)
    return sorted(result, key=lambda x: (-len(x), x))


def network(names, edges, root):
    graph = {f: set() for f in names}
    for a, b in edges:
        if a != b and a in graph and b in graph:
            graph[a].add(b)
    incoming = Counter(b for targets in graph.values() for b in targets)
    def top(counts):
        return sorted(((n, f.removeprefix(root)) for f, n in counts.items()), reverse=True)[:8]
    cycles = components(graph)
    return {"edges": sum(map(len, graph.values())), "scc_sizes": list(map(len, cycles)),
            "fan_in": top(incoming), "fan_out": top({f: len(v) for f, v in graph.items()}),
            "largest_scc_sample": [f.removeprefix(root) for f in cycles[0][:10]] if cycles else []}


modules = {module(f): f for f in groups["plugin"]}
imports = []
external = defaultdict(set)
routes = Counter()
writers = defaultdict(set)
ddl = set()
for f in groups["plugin"]:
    content = Path(f).read_text(encoding="utf-8-sig")
    tree = ast.parse(content)
    package = module(f) if f.endswith("/__init__.py") else module(f).rpartition(".")[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            parts = package.split(".")[:len(package.split(".")) - node.level + 1] if node.level else []
            base = ".".join([*parts, *([node.module] if node.module else [])])
            targets = [(base + "." + a.name) if (base + "." + a.name) in modules else base for a in node.names]
        else:
            continue
        for target in targets:
            if target in modules:
                imports.append((f, modules[target], node in tree.body))
            elif not target.startswith("plugins.operations"):
                external[target.split(".")[0]].add(f)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in (
                    "get", "post", "put", "delete", "patch",
                ) and isinstance(d.func.value, ast.Name) and d.func.value.id == "router":
                    routes[d.func.attr] += 1
    ddl.update(n.lower() for n in re.findall(r"(?i)\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:\w+\.)?(\w+)", content))
    for table in re.findall(r"(?i)\b(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|DELETE\s+FROM|UPDATE|REPLACE\s+INTO)\s+(?:\w+\.)?(\w+)", content):
        writers[table.lower()].add(f)

report["py_all"] = network(groups["plugin"], [(a, b) for a, b, _ in imports], PY)
report["py_top"] = network(groups["plugin"], [(a, b) for a, b, top in imports if top], PY)
for omitted in ({"store.py"}, {"policy.py"}, {"store.py", "policy.py"}):
    remaining = [f for f in groups["plugin"] if f.removeprefix(PY) not in omitted]
    report["scc_excluding_" + "_".join(sorted(omitted))] = network(
        remaining, [(a, b) for a, b, _ in imports], PY)["scc_sizes"]
report["py_external"] = {k: len(external[k]) for k in ("agent", "cron", "gateway", "hermes_cli", "plugins",
    "state", "tools", "pm", "run_agent", "sqlite3", "fastapi", "hermes_constants")}
report["routes"] = dict(routes)
report["ddl_names"] = len(ddl)
report["writer_candidates"] = sorted(((len(writers[k]), k) for k in ddl), reverse=True)[:15]
for name, kinds in (("ts_all", {"static", "type", "dynamic"}), ("ts_static", {"static"})):
    report[name] = network(groups["ui"], [(a, b) for a, b, kind in source["edges"] if kind in kinds], TS)
report["ui_external"] = {k: len({f for f, b, _ in source["edges"] if b.startswith(k)}) for k in (
    "@hermes/plugin-sdk", "apps/desktop/src/store/", "apps/desktop/src/lib/", "apps/desktop/src/components/")}
report["ui_inbound"] = source["outside"]
report["ui_markers"] = {k: sum(k in Path(f).read_text(encoding="utf-8-sig") for f in groups["ui"])
                        for k in (".executeJavaScript(", "BrowserCommand", "Guest", "Xiaohongshu", "xiaohongshu")}
print(json.dumps(report, ensure_ascii=False, indent=2))
