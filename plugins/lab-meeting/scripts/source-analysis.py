#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Read-only Python AST evidence for configured reviewers; never a deletion verdict."""

import argparse
import ast
import json
import tokenize
from collections import Counter
from pathlib import Path


def span(node):
    return {
        "line": node.lineno,
        "end_line": node.end_lineno,
        "column": node.col_offset,
        "end_column": node.end_col_offset,
    }


def scoped_walk(node):
    """Exclude nested definitions, whose effects belong to a separate scope."""
    yield node
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            yield from scoped_walk(child)


def metrics(node):
    counts = Counter()
    max_depth = 0

    def visit(item, depth):
        nonlocal max_depth
        depth += isinstance(item, ast.expr)
        max_depth = max(max_depth, depth)
        if isinstance(item, (ast.If, ast.IfExp)):
            counts["choices"] += 1
        if isinstance(item, ast.BoolOp):
            counts["boolean_links"] += len(item.values) - 1
        if isinstance(item, ast.Compare):
            counts["comparison_links"] += len(item.ops)
        if isinstance(item, ast.BinOp):
            counts["operations"] += 1
        if isinstance(item, ast.comprehension):
            counts["comprehensions"] += 1
            counts["comprehension_filters"] += len(item.ifs)
        if isinstance(item, ast.Call):
            counts["calls"] += 1
        for child in ast.iter_child_nodes(item):
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                visit(child, depth)

    visit(node, 0)
    # Container breadth contributes nothing: a large literal table is not complexity.
    score = max_depth + sum(value for key, value in counts.items() if key != "calls")
    return {"score": score, "expression_depth": max_depth, "constructs": dict(counts)}


def complexity(tree):
    rows = []
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    for node in ast.walk(tree):
        function = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        expression = isinstance(node, ast.expr) and not isinstance(parents.get(node), ast.expr)
        if not (function or expression):
            continue
        row = {"kind": "function" if function else "expression", "span": span(node), **metrics(node)}
        if function:
            row["name"] = node.name
        rows.append(row)
    rows.sort(key=lambda row: (-row["score"], row["span"]["line"], row["span"]["column"]))
    for rank, row in enumerate(rows, 1):
        row["rank_in_file"] = rank
    return rows


def communities(method_fields):
    """Greedy weighted modularity on the projected method graph, deterministic ties."""
    methods = sorted(method_fields)
    weights = {}
    for i, left in enumerate(methods):
        for right in methods[i + 1 :]:
            shared = method_fields[left] & method_fields[right]
            if shared:
                weights[left, right] = len(shared)
    degree = Counter()
    for (left, right), weight in weights.items():
        degree[left] += weight
        degree[right] += weight
    total = sum(weights.values())
    groups = [{method} for method in methods]
    if not total:
        return groups
    while True:
        best = None
        for i, left in enumerate(groups):
            for j in range(i + 1, len(groups)):
                right = groups[j]
                between = sum(
                    w for (a, b), w in weights.items() if (a in left and b in right) or (b in left and a in right)
                )
                gain = between / total - (sum(degree[a] for a in left) * sum(degree[b] for b in right)) / (
                    2 * total * total
                )
                if gain > 1e-12 and (best is None or gain > best[0]):
                    best = (gain, i, j)
        if best is None:
            return groups
        _, i, j = best
        groups[i] |= groups[j]
        groups.pop(j)


def cohesion(tree, infrastructure):
    rows = []
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        accesses = []
        methods = [
            n
            for n in cls.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and not any(isinstance(d, ast.Name) and d.id in {"staticmethod", "classmethod"} for d in n.decorator_list)
        ]
        method_names = {m.name for m in methods}
        for method in methods:
            positional = method.args.posonlyargs + method.args.args
            if not positional:
                continue
            receiver = positional[0].arg
            for node in scoped_walk(method):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == receiver:
                    # self.method() is a call edge, not a field access.
                    if node.attr in method_names:
                        continue
                    accesses.append(
                        {
                            "method": method.name,
                            "field": node.attr,
                            "access": "write"
                            if isinstance(node.ctx, ast.Store)
                            else "delete"
                            if isinstance(node.ctx, ast.Del)
                            else "read",
                            "span": span(node),
                        }
                    )
        fields = {
            m.name: {a["field"] for a in accesses if a["method"] == m.name} for m in methods if m.name != "__init__"
        }
        raw = communities(fields)
        # Explicitly supplied infrastructure only; never silently discard shared state.
        focused = {m: fs - set(infrastructure) for m, fs in fields.items()}
        groups = communities(focused)
        owners = {
            field: [i for i, group in enumerate(groups) if any(field in fields[m] for m in group)]
            for field in {a["field"] for a in accesses}
        }
        rows.append(
            {
                "class": cls.name,
                "span": span(cls),
                "accesses": accesses,
                "raw_communities": [sorted(g) for g in raw],
                "communities": [
                    {"methods": sorted(g), "fields": sorted(set().union(*(focused[m] for m in g)))} for g in groups
                ],
                "cross_group_fields": {f: gs for f, gs in owners.items() if len(gs) > 1},
                "initialization": [a for a in accesses if a["method"] == "__init__"],
                "excluded_infrastructure": infrastructure,
            }
        )
    return rows


def reachability(sources, entries):
    definitions = {}
    for path, tree in sources:
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                definitions[f"{path.stem}:{node.name}"] = (path, node)
    edges, unresolved, candidates = [], [], []
    for key, (path, node) in definitions.items():
        for call in (n for n in scoped_walk(node) if isinstance(n, ast.Call)):
            target = f"{path.stem}:{call.func.id}" if isinstance(call.func, ast.Name) else None
            if target in definitions:
                edges.append({"caller": key, "callee": target, "span": span(call)})
            else:
                unresolved.append({"caller": key, "expression": ast.unparse(call.func), "span": span(call)})
        body = node.body
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            body = body[1:]
        if len(body) == 1 and isinstance(body[0], ast.Return) and isinstance(body[0].value, ast.Call):
            call = body[0].value
            positional = [arg.arg for arg in node.args.posonlyargs + node.args.args]
            if (
                not node.decorator_list
                and not node.args.defaults
                and not node.args.kw_defaults
                and not node.args.kwonlyargs
                and node.args.vararg is None
                and node.args.kwarg is None
                and not call.keywords
                and len(call.args) == len(positional)
                and all(isinstance(arg, ast.Name) and arg.id == name for arg, name in zip(call.args, positional))
            ):
                candidates.append(
                    {
                        "kind": "forwarding_candidate",
                        "symbol": key,
                        "target": ast.unparse(call.func),
                        "span": span(node),
                    }
                )
    unknown = sorted(set(entries) - set(definitions))
    if unknown:
        raise ValueError(f"Unknown or unsupported entries: {unknown}")
    reached = set(entries)
    while True:
        expanded = reached | {e["callee"] for e in edges if e["caller"] in reached}
        if expanded == reached:
            break
        reached = expanded
    for key, (_path, node) in definitions.items():
        if key not in reached:
            candidates.append(
                {
                    "kind": "no_static_route_candidate",
                    "symbol": key,
                    "decorated": bool(node.decorator_list),
                    "span": span(node),
                }
            )
    return {
        "entries": entries,
        "reachable": sorted(reached),
        "edges": edges,
        "unresolved_calls": unresolved,
        "candidates": candidates,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("analysis", choices=["complexity", "cohesion", "reachability"])
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--entry", action="append", help="Explicit file_stem:function root; repeatable")
    parser.add_argument(
        "--infrastructure-field", action="append", help="Explicit field to exclude from focused communities; repeatable"
    )
    args = parser.parse_args()
    if args.analysis == "reachability" and not args.entry:
        parser.error("reachability requires at least one --entry")
    sources, skipped = [], []
    paths = set()
    for root in args.paths:
        if root.is_symlink() or not root.exists():
            skipped.append({"path": str(root), "reason": "symbolic link or missing path"})
            continue
        paths.update(root.rglob("*") if root.is_dir() else [root])
    for path in sorted(paths):
        if path.is_symlink():
            skipped.append({"path": str(path), "reason": "symbolic link"})
            continue
        if not path.is_file():
            continue
        if path.suffix != ".py":
            skipped.append({"path": str(path), "reason": "unsupported language"})
            continue
        try:
            with tokenize.open(path) as handle:
                tree = ast.parse(handle.read(), filename=str(path))
            sources.append((path, tree))
        except (SyntaxError, UnicodeError, OSError) as exc:
            skipped.append({"path": str(path), "reason": str(exc)})
    limitations = [
        "Python syntax supported by the running interpreter only; source is never executed.",
        "Scores and communities are discovery evidence, not findings or deletion approval.",
        "Generated and declarative code require reviewer filtering; compare similar repository code.",
    ]
    if args.analysis == "reachability":
        stems = [p.stem for p, _ in sources]
        if len(stems) != len(set(stems)):
            parser.error("reachability requires unique file stems; narrow the scope")
        limitations += [
            "Only direct calls to top-level functions in the same file are resolved. Check external callers.",
            "Verify guards, older inputs, recovery and dynamic registration in source before proposing removal.",
        ]
        try:
            result = reachability(sources, args.entry)
        except ValueError as exc:
            parser.error(str(exc))
    else:
        if args.analysis == "cohesion":
            limitations += [
                "Only direct receiver.field accesses are linked. Verify indirect access and method effects.",
                "Greedy modularity suggests groups. Check shared invariants and the separately reported initializer.",
            ]
        result = [
            {
                "path": str(path),
                "evidence": complexity(tree)
                if args.analysis == "complexity"
                else cohesion(tree, args.infrastructure_field if args.infrastructure_field is not None else []),
            }
            for path, tree in sources
        ]
    print(
        json.dumps(
            {"analysis": args.analysis, "result": result, "skipped": skipped, "limitations": limitations}, indent=2
        )
    )


if __name__ == "__main__":
    main()
