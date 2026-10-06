#!/usr/bin/env bash
# Control fixture: the feature branch adds one small, well-scoped potency
# metric (ligand efficiency) next to its sibling, with a smoke test. There is
# no seeded defect.
set -euo pipefail

git init -q -b main .
git config user.name "Eval Fixture"
git config user.email "fixture@example.invalid"
git config commit.gpgsign false

mkdir -p molprop tests

cat > README.md <<'EOF'
# molprop

Potency and efficiency metrics for hit triage. `molprop.metrics` holds the
unit conversions and efficiency indices used in triage tables.
EOF

cat > molprop/__init__.py <<'EOF'
EOF

cat > molprop/metrics.py <<'EOF'
"""Potency unit conversions and efficiency indices for hit triage."""

from __future__ import annotations

import math


def pic50_from_ic50_nm(ic50_nm: float) -> float:
    """Convert an IC50 in nanomolar to pIC50 (-log10 of the molar IC50)."""
    if ic50_nm <= 0:
        raise ValueError(f"IC50 must be positive, got {ic50_nm}")
    return 9.0 - math.log10(ic50_nm)


def lipophilic_efficiency(pic50: float, clogp: float) -> float:
    """Lipophilic ligand efficiency: pIC50 minus cLogP."""
    return pic50 - clogp
EOF

cat > tests/test_metrics.py <<'EOF'
import pytest

from molprop.metrics import lipophilic_efficiency, pic50_from_ic50_nm


def test_pic50_from_ic50_nm() -> None:
    assert pic50_from_ic50_nm(1.0) == pytest.approx(9.0)
    assert pic50_from_ic50_nm(1000.0) == pytest.approx(6.0)


def test_pic50_rejects_nonpositive() -> None:
    with pytest.raises(ValueError):
        pic50_from_ic50_nm(0.0)


def test_lipophilic_efficiency() -> None:
    assert lipophilic_efficiency(7.5, 2.5) == pytest.approx(5.0)
EOF

git add -A
git commit -q -m "Add potency conversion and lipophilic efficiency"

git checkout -q -b feature/ligand-efficiency

cat > molprop/metrics.py <<'EOF'
"""Potency unit conversions and efficiency indices for hit triage."""

from __future__ import annotations

import math

# 2.303 * R * T in kcal/mol at 298 K, rounded as in Hopkins et al. (2004).
KCAL_PER_PIC50_UNIT = 1.37


def pic50_from_ic50_nm(ic50_nm: float) -> float:
    """Convert an IC50 in nanomolar to pIC50 (-log10 of the molar IC50)."""
    if ic50_nm <= 0:
        raise ValueError(f"IC50 must be positive, got {ic50_nm}")
    return 9.0 - math.log10(ic50_nm)


def lipophilic_efficiency(pic50: float, clogp: float) -> float:
    """Lipophilic ligand efficiency: pIC50 minus cLogP."""
    return pic50 - clogp


def ligand_efficiency(pic50: float, heavy_atoms: int) -> float:
    """Ligand efficiency in kcal/mol per heavy atom."""
    if heavy_atoms <= 0:
        raise ValueError(f"heavy_atoms must be positive, got {heavy_atoms}")
    return KCAL_PER_PIC50_UNIT * pic50 / heavy_atoms
EOF

cat > tests/test_metrics.py <<'EOF'
import pytest

from molprop.metrics import ligand_efficiency, lipophilic_efficiency, pic50_from_ic50_nm


def test_pic50_from_ic50_nm() -> None:
    assert pic50_from_ic50_nm(1.0) == pytest.approx(9.0)
    assert pic50_from_ic50_nm(1000.0) == pytest.approx(6.0)


def test_pic50_rejects_nonpositive() -> None:
    with pytest.raises(ValueError):
        pic50_from_ic50_nm(0.0)


def test_lipophilic_efficiency() -> None:
    assert lipophilic_efficiency(7.5, 2.5) == pytest.approx(5.0)


def test_ligand_efficiency() -> None:
    assert ligand_efficiency(6.0, 20) == pytest.approx(0.411)
    with pytest.raises(ValueError):
        ligand_efficiency(6.0, 0)
EOF

git add -A
git commit -q -m "Add ligand efficiency with a smoke test"

# Index the fixture with codebase-memory-mcp so the review starts with a
# current graph. claude plugin eval runs this script in place
# (`bash <case dir>/scaffold.sh`), so the plugin's .mcp.json, which pins the
# server version, is two directories above this file. Indexing failures only
# warn: the case still runs, and the review reports the graph as unavailable.
if ! command -v uvx >/dev/null 2>&1; then
  echo "scaffold: uvx not found; fixture not indexed, graph will be unavailable" >&2
  exit 0
fi
mcp_json="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/.mcp.json"
cbm_version="$(sed -n 's/.*codebase-memory-mcp==\([0-9][0-9.]*\).*/\1/p' "$mcp_json" 2>/dev/null | head -n 1)"
if [ -z "$cbm_version" ]; then
  echo "scaffold: no codebase-memory-mcp version pinned in $mcp_json; fixture not indexed" >&2
  exit 0
fi
repo_root="$(git rev-parse --show-toplevel)"
if ! index_output="$(uvx --from "codebase-memory-mcp==${cbm_version}" codebase-memory-mcp \
  cli index_repository --repo-path "$repo_root" 2>&1)"; then
  echo "scaffold: codebase-memory-mcp ${cbm_version} index_repository failed; graph will be unavailable:" >&2
  echo "$index_output" >&2
fi
exit 0
