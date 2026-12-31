# Optional static analysis

## Python without Node

From this branch's checkout, use a fresh Python 3.11+ environment. The extra is unreleased. Install from this checkout or its wheel so pip cannot select an older package with the same version.

```sh
venv=$(mktemp -d)
python3 -m venv "$venv"
"$venv/bin/python" -m pip install '.[eval]'
"$venv/bin/python" -I -m lab_meeting.eval tools/verify-distribution.py
```

The Python API is `from lab_meeting.eval import measure` followed by `measure(source_text)`. The module prints JSON for one Python file. The [eval] extra pins Radon 6.0.1, colorama 0.4.6, mando 0.7.1 and six 1.17.0. A plain install has zero runtime dependencies and creates no scripts. Neither install uses npm. For a local wheel and fully hashed dependencies, use the following in a fresh venv after building into an empty dist directory.

```sh
wheelhouse=$(mktemp -d)
python -m pip download --only-binary=:all: --require-hashes -r tools/eval/analyzers/requirements.txt -d "$wheelhouse"
python -m pip install --no-index --find-links=dist --find-links="$wheelhouse" 'lab-meeting[eval]'
```

## Optional JavaScript analysis

Use Node 22+ for native JavaScript analysis and the existing evaluation controller. This procedure was tested with Node 26.15.1, npm 11.21.3 and CPython 3.11.15 on macOS. The local CLI is the repository version (private package 0.0.0). From the checkout or installed lab_meeting directory, work in a fresh copy outside the package tree so dependencies never enter a build.

```sh
dest=$(mktemp -d)
cp -R tools/eval "$dest/eval"
npm ci --prefix "$dest/eval/analyzers" --ignore-scripts --no-audit --no-fund
npm install --offline --prefix "$dest/bin" --ignore-scripts --no-audit --no-fund "$dest/eval"
export PATH="$dest/bin/node_modules/.bin:$PATH"
lab-meeting-eval metrics js tools/eval/protocol.mjs
```

For both languages, activate the Python extra environment first. With its python3 on PATH, run `lab-meeting-eval metrics py tools/verify-distribution.py` and `node --test "$dest/eval/analyzers/metrics.test.mjs"`. The Node CLI invokes the same installed Python module in isolated mode. Keep the npm directory link and copied files together. The other evaluation commands need neither analyzer. Scoring stays with the controller to share one formula with sealed reports. No command installs missing tools at runtime. Inputs are read as UTF-8 text, never imported or executed. Use bounded, reviewed files in a trusted working directory. This parser is not a sandbox.

## Definitions

Each file gets physical lines (a terminal newline adds no extra line), nonblank lines including comments, executable statement sites including helper bodies, control nesting depth, explicit loops, functions, import sites, decisions, extra duplicate statements and complexity distributions. Complexity arrays are independent samples, not aligned function identities. No semantic owner count is inferred from syntax.

- JavaScript uses the original pinned Acorn 8.19.2 ES2024 module parser, ESLint 9.39.2 classic complexity and eslint-plugin-sonarjs 3.0.5 cognitive complexity at threshold zero with TypeScript 5.9.3 as a peer. ESLint 9 is out of support and retained for measurement parity. No TypeScript input. Count ESLint code paths including arrow functions and class initializers. Pad absent cognitive reports with zeros to the cyclomatic sample size. Decisions are loops, if, ternary, catch, logical binary nodes and non-default switch cases. Nesting counts those controls except logical nodes and cases, plus switch. Imports include dynamic import sites. Statements count loops, expression statements, return, if, throw, switch, try, break, continue and variable declarations outside loop headers. Duplicate counts use whitespace-collapsed source, including literals. This heuristic can merge distinct strings.
- Python uses ast and Radon 6.0.1 for def and async def complexity including nested functions and methods. Lambdas are excluded from the function distribution. Cognitive complexity is unavailable (null). Control depth counts explicit loops, if, conditional expressions, except handlers and match. Decisions count the same controls except match, plus each case, assert, additional Boolean operand, additional chained comparison, comprehension generator and comprehension guard. Statements count ast.stmt except definition headers, classes and pass. This includes imports and docstrings. Duplicates use location-free AST dumps. Language-specific counts are not interchangeable.
- For both languages a duplicated statement occurring n times contributes n−1 extra sites, including nested statements. Else-if is nested. Loops do not count library methods. Setup moved into another file needs that file measured too. Freeze the file set and inspect aliases, wrappers and packed expressions separately.

## Module graph

Pass two or more JS files to measure a fixed module boundary, for example `lab-meeting-eval metrics js ui.mjs state.mjs format.mjs`. Use exact relative static import and re-export paths. Paths are normalized lexically. Do not use symlink aliases. Bare imports and missing targets fail. Dynamic imports, CommonJS and runtime loading lie outside this graph. File order fixes output order. Unique directed edges point from importer to target. Cycles list strongly connected groups including self-imports. Propagation cost is the fraction of ordered module pairs reachable by zero or more edges, including the diagonal. A three-module chain reaches six of nine pairs. Adding a reverse edge between the last two reaches seven. Python or a single file returns null for architecture. DORA requires deployment observations and is outside this offline command.
