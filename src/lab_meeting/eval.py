# /// script
# requires-python = ">=3.11"
# dependencies = ["radon==6.0.1"]
# ///
"""Measure one Python file without loading its code. Install lab-meeting[eval]."""

import argparse
import ast
import json
from importlib.metadata import version
from pathlib import Path

functions = (ast.FunctionDef, ast.AsyncFunctionDef)
loops = (ast.For, ast.AsyncFor, ast.While)
control = (*loops, ast.If, ast.IfExp, ast.ExceptHandler)


def measure(source: str) -> dict:
    """Measure Python source supplied as text."""
    from radon.complexity import cc_visit_ast

    if version("radon") != "6.0.1":
        raise RuntimeError("Install the pinned lab-meeting[eval] extra")

    tree = ast.parse(source)
    counts = dict.fromkeys(["decisions", "loops", "functions", "imports", "nesting", "statements"], 0)
    statements = set()
    cyclomatic = []

    def visit(node, depth):
        if isinstance(node, functions):
            counts["functions"] += 1
            cyclomatic.append(cc_visit_ast(ast.Module(body=[node], type_ignores=[]))[0].complexity)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            counts["imports"] += 1
        if isinstance(node, loops):
            counts["loops"] += 1
        if isinstance(node, (*control, ast.Assert, ast.match_case)):
            counts["decisions"] += 1
        if isinstance(node, ast.BoolOp):
            counts["decisions"] += len(node.values) - 1
        if isinstance(node, ast.Compare):
            counts["decisions"] += len(node.ops) - 1
        if isinstance(node, ast.comprehension):
            counts["decisions"] += 1 + len(node.ifs)
        if isinstance(node, (*control, ast.Match)):
            depth += 1
            counts["nesting"] = max(counts["nesting"], depth)
        if isinstance(node, ast.stmt) and not isinstance(node, (*functions, ast.ClassDef, ast.Pass)):
            counts["statements"] += 1
            statements.add(ast.dump(node))
        for child in ast.iter_child_nodes(node):
            visit(child, depth)

    visit(tree, 0)
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return dict(
        counts,
        lines=len(lines) - int(not lines[-1]),
        nonblank=sum(bool(line.strip()) for line in lines),
        cyclomatic=cyclomatic,
        cognitive=None,
        duplicateExtraStatements=counts["statements"] - len(statements),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    args = parser.parse_args()
    try:
        result = measure(Path(args.file).read_text(encoding="utf-8"))
    except ModuleNotFoundError:
        parser.error("Install lab-meeting[eval] for Python metrics")
    except (SyntaxError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({"language": "py", "files": [{"file": args.file, **result}], "architecture": None}, indent=2))


if __name__ == "__main__":
    main()
