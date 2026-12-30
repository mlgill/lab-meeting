# Optional static analysis

Run from a checkout or the installed lab_meeting directory. Work in a fresh copy outside the package tree so dependencies never enter a build. The controller needs Node 22+. This installation was tested with Node 26.15.1, npm 11.21.3, uv 0.14.0 and CPython 3.11.15 on macOS. The local CLI is the repository version (private package 0.0.0). No client login or model call is involved.

```sh
dest=$(mktemp -d)
cp -R tools/eval "$dest/eval"
npm ci --prefix "$dest/eval/analyzers" --ignore-scripts --no-audit --no-fund
uv venv --python 3.11 "$dest/python"
uv pip sync --python "$dest/python/bin/python" --require-hashes "$dest/eval/analyzers/requirements.txt"
npm install --offline --prefix "$dest/bin" --ignore-scripts --no-audit --no-fund "$dest/eval"
export PATH="$dest/python/bin:$dest/bin/node_modules/.bin:$PATH"
node --test "$dest/eval/analyzers/metrics.test.mjs"
lab-meeting-eval metrics js tools/eval/protocol.mjs
lab-meeting-eval metrics py tools/verify-distribution.py
```

Only JS analysis needs npm ci. Only Python analysis needs the venv and sync steps. The CLI uses python3 from PATH in isolated mode. The base plugin and other evaluation commands need neither analyzer. Keep the npm local directory link and copied files together. Input files are read as UTF-8 text, never imported or executed. Run against bounded, reviewed inputs from a trusted working directory. This parser is not a sandbox.

## Definitions

Each file gets physical lines (a terminal newline adds no extra line), nonblank lines including comments, executable statement sites including helper bodies, control nesting depth, explicit loops, functions, import sites, decisions, extra duplicate statements and complexity distributions. Complexity arrays are independent samples, not aligned function identities. No semantic owner count is inferred from syntax.

- JavaScript uses the original pinned Acorn 8.19.2 ES2024 module parser, ESLint 9.39.2 classic complexity and eslint-plugin-sonarjs 3.0.5 cognitive complexity at threshold zero with TypeScript 5.9.3 as a peer. ESLint 9 is out of support and retained for measurement parity. No TypeScript input. Count ESLint code paths including arrow functions and class initializers. Pad absent cognitive reports with zeros to the cyclomatic sample size. Decisions are loops, if, ternary, catch, logical binary nodes and non-default switch cases. Nesting counts those controls except logical nodes and cases, plus switch. Imports include dynamic import sites. Statements count loops, expression statements, return, if, throw, switch, try, break, continue and variable declarations outside loop headers. Duplicate counts use whitespace-collapsed source, including literals. This heuristic can merge distinct strings.
- Python uses ast and Radon 6.0.1 for def and async def complexity including nested functions and methods. Lambdas are excluded from the function distribution. Cognitive complexity is unavailable (null). Control depth counts explicit loops, if, conditional expressions, except handlers and match. Decisions count the same controls except match, plus each case, assert, additional Boolean operand, additional chained comparison, comprehension generator and comprehension guard. Statements count ast.stmt except definition headers, classes and pass. This includes imports and docstrings. Duplicates use location-free AST dumps. Language-specific counts are not interchangeable.
- For both languages a duplicated statement occurring n times contributes n−1 extra sites, including nested statements. Else-if is nested. Loops do not count library methods. Setup moved into another file needs that file measured too. Freeze the file set and inspect aliases, wrappers and packed expressions separately.

## Module graph

Pass two or more JS files to measure a fixed module boundary, for example `lab-meeting-eval metrics js ui.mjs state.mjs format.mjs`. Use exact relative static import and re-export paths. Paths are normalized lexically. Do not use symlink aliases. Bare imports and missing targets fail. Dynamic imports, CommonJS and runtime loading lie outside this graph. File order fixes output order. Unique directed edges point from importer to target. Cycles list strongly connected groups including self-imports. Propagation cost is the fraction of ordered module pairs reachable by zero or more edges, including the diagonal. A three-module chain reaches six of nine pairs. Adding a reverse edge between the last two reaches seven. Python or a single file returns null for architecture. DORA requires deployment observations and is outside this offline command.
