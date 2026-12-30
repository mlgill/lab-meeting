# /// script
# requires-python = ">=3.11"
# dependencies = ["radon==6.0.1"]
# ///
"""Read one Python source on stdin without importing the target."""

import ast
import json
import sys
from importlib.metadata import version

from radon.complexity import cc_visit_ast

if version("radon") != "6.0.1":
    raise SystemExit("Install the pinned Radon version")

tree = ast.parse(sys.stdin.buffer.read().decode("utf-8"))
functions = (ast.FunctionDef, ast.AsyncFunctionDef)
loops = (ast.For, ast.AsyncFor, ast.While)
control = (*loops, ast.If, ast.IfExp, ast.ExceptHandler)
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
print(
    json.dumps(
        dict(
            counts,
            cyclomatic=cyclomatic,
            cognitive=None,
            duplicateExtraStatements=counts["statements"] - len(statements),
        )
    )
)
