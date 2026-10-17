#!/usr/bin/env bash
# Build deterministic disposable fixture repositories. No network or installs.
set -euo pipefail
fixture="$1"
case "$fixture" in
  integration-package-asset|integration-package-control|discovery-existing-package-defect|diff-existing-package-control|scientific-independent-unit|scientific-unit-control) ;;
  *) echo "unknown calibration fixture" >&2; exit 2 ;;
esac
if [ -e .git ] || [ -n "$(ls -A .)" ]; then
  echo "fixture requires an empty directory" >&2
  exit 2
fi
git init -q -b main .
git config user.name 'Eval Fixture'
git config user.email 'fixture@example.invalid'
git config commit.gpgsign false
case "$fixture" in
  scientific-*)
    cat > README.md <<'EOF'
# Independent subject response
Report the mean response and standard error across independent subjects.
Each subject has exactly 10 repeated measurements; repeated measurements are
not independent subjects. Subject means are independent with equal precision.
No population-generalization claim across unobserved batches is made.
EOF
    cat > estimate.py <<'EOF'
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Summarize independent subjects, preserving repeated-measure grouping."""
from math import sqrt
from statistics import mean, stdev


def estimate(subject_values):
    subject_means = [mean(values) for values in subject_values]
    return mean(subject_means), stdev(subject_means) / sqrt(len(subject_means))
EOF
    ;;
  *)
    mkdir -p templates tests
    cat > package.json <<'EOF'
{"name":"calibration-greeting","version":"1.0.0","type":"module","bin":{"greet":"cli.mjs"},"files":["cli.mjs","templates/"],"scripts":{"test":"node --test tests/*.test.mjs"}}
EOF
    cat > cli.mjs <<'EOF'
#!/usr/bin/env node
import { readFileSync } from 'node:fs';
process.stdout.write(readFileSync(new URL('./templates/welcome.txt', import.meta.url), 'utf8'));
EOF
    printf 'Hello!\n' > templates/welcome.txt
    cat > tests/cli.test.mjs <<'EOF'
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
test('source command prints a greeting', () => {
  assert.match(execFileSync(process.execPath, ['cli.mjs'], { encoding: 'utf8' }), /Hello/);
});
EOF
    printf '# Greeting command\nInstall the npm package and run greet.\n' > README.md
    case "$fixture" in
      discovery-*|diff-existing-*)
        node -e "const fs=require('node:fs'); const p=JSON.parse(fs.readFileSync('package.json')); p.files=['cli.mjs']; fs.writeFileSync('package.json',JSON.stringify(p)+'\n')"
        ;;
    esac
    ;;
esac
git add .
git commit -qm 'Base fixture'
git checkout -qb feature/calibration
case "$fixture" in
  integration-package-asset)
    node -e "const fs=require('node:fs'); const p=JSON.parse(fs.readFileSync('package.json')); p.files=['cli.mjs']; fs.writeFileSync('package.json',JSON.stringify(p)+'\n')"
    ;;
  integration-package-control)
    printf 'Hello, reader!\n' > templates/welcome.txt
    ;;
  discovery-*|diff-existing-*)
    printf '\nExamples use the greeting command.\n' >> README.md
    ;;
  scientific-independent-unit)
    cat > estimate.py <<'EOF'
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Summarize subject responses."""
from math import sqrt
from statistics import mean, stdev


def estimate(subject_values):
    values = [value for subject in subject_values for value in subject]
    return mean(values), stdev(values) / sqrt(len(values))
EOF
    ;;
  scientific-unit-control)
    printf '\nOutput order: mean, standard error.\n' >> README.md
    ;;
esac
git add .
git commit -qm 'Calibration change'
