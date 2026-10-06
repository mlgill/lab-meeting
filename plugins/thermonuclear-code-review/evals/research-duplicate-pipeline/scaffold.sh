#!/usr/bin/env bash
# Fixture: a molecular-property repo whose feature branch adds a near-copy of
# the canonical assay loader (load_assay_table) with a one-line divergence.
set -euo pipefail

git init -q -b main .
git config user.name "Eval Fixture"
git config user.email "fixture@example.invalid"
git config commit.gpgsign false

mkdir -p molprop tests

cat > README.md <<'EOF'
# molprop

Small molecular-property regression experiments. Assay tables are CSV files with
one row per measurement (`smiles`, target columns); replicate measurements of
the same compound are averaged by `molprop.data.load_assay_table`.
EOF

cat > molprop/__init__.py <<'EOF'
EOF

cat > molprop/data.py <<'EOF'
"""Assay table loading and target normalization for molecular property models."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from rdkit import Chem


def canonicalize_smiles(smiles: str) -> str | None:
    """Return RDKit canonical SMILES, or None when the input cannot be parsed."""
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    return Chem.MolToSmiles(mol)


def load_assay_table(path: Path, target_column: str) -> pd.DataFrame:
    """Load an assay CSV and return one row per canonical compound.

    Rows with unparseable SMILES or a missing target are dropped and counted.
    Replicate measurements of the same compound are averaged.
    """
    raw = pd.read_csv(path)
    raw["canonical_smiles"] = raw["smiles"].map(canonicalize_smiles)
    n_invalid = int(raw["canonical_smiles"].isna().sum())
    n_missing = int(raw[target_column].isna().sum())
    table = raw.dropna(subset=["canonical_smiles", target_column])
    table = (
        table.groupby("canonical_smiles", as_index=False)[target_column]
        .mean()
        .rename(columns={target_column: "target"})
    )
    table.attrs["n_invalid_smiles"] = n_invalid
    table.attrs["n_missing_target"] = n_missing
    return table


def normalize_targets(table: pd.DataFrame) -> tuple[pd.DataFrame, float, float]:
    """Z-score the target column and return the table with its mean and std."""
    mean = float(table["target"].mean())
    std = float(table["target"].std(ddof=0))
    normalized = table.assign(target=(table["target"] - mean) / std)
    return normalized, mean, std
EOF

cat > molprop/train.py <<'EOF'
"""Train simple property regressors from assay tables."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem
from sklearn.ensemble import RandomForestRegressor

from molprop.data import load_assay_table, normalize_targets


def morgan_fingerprints(smiles: list[str], radius: int = 2, n_bits: int = 2048) -> np.ndarray:
    rows = []
    for smi in smiles:
        mol = Chem.MolFromSmiles(smi)
        fp = AllChem.GetMorganFingerprintAsBitVect(mol, radius, nBits=n_bits)
        rows.append(np.array(fp, dtype=np.uint8))
    return np.vstack(rows)


def train_property_model(path: Path, target_column: str, seed: int = 0) -> RandomForestRegressor:
    table = load_assay_table(path, target_column)
    table, _, _ = normalize_targets(table)
    features = morgan_fingerprints(table["canonical_smiles"].tolist())
    model = RandomForestRegressor(n_estimators=500, random_state=seed)
    model.fit(features, table["target"].to_numpy())
    return model
EOF

cat > tests/test_data.py <<'EOF'
from pathlib import Path

from molprop.data import load_assay_table, normalize_targets


def test_replicates_are_averaged(tmp_path: Path) -> None:
    csv = tmp_path / "assay.csv"
    csv.write_text("smiles,pic50\nCCO,5.0\nOCC,7.0\nnot_a_smiles,6.0\n")
    table = load_assay_table(csv, "pic50")
    assert len(table) == 1
    assert table["target"].iloc[0] == 6.0
    assert table.attrs["n_invalid_smiles"] == 1


def test_normalize_targets_zero_mean(tmp_path: Path) -> None:
    csv = tmp_path / "assay.csv"
    csv.write_text("smiles,pic50\nCCO,5.0\nCCN,7.0\n")
    normalized, mean, _ = normalize_targets(load_assay_table(csv, "pic50"))
    assert mean == 6.0
    assert abs(normalized["target"].mean()) < 1e-12
EOF

git add -A
git commit -q -m "Add assay loader, normalization, and property trainer"

git checkout -q -b feature/solubility-model

cat > molprop/solubility.py <<'EOF'
"""Aqueous solubility (logS) data loading for the solubility model."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from rdkit import Chem


def _canonical(smiles: str) -> str | None:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    return Chem.MolToSmiles(mol)


def load_solubility_table(path: Path) -> pd.DataFrame:
    """Load a solubility CSV and return one row per canonical compound."""
    raw = pd.read_csv(path)
    raw["canonical_smiles"] = raw["smiles"].map(_canonical)
    table = raw.dropna(subset=["canonical_smiles", "logS"])
    table = (
        table.groupby("canonical_smiles", as_index=False)["logS"]
        .median()
        .rename(columns={"logS": "target"})
    )
    return table


def normalize_solubility(table: pd.DataFrame) -> tuple[pd.DataFrame, float, float]:
    mean = float(table["target"].mean())
    std = float(table["target"].std(ddof=0))
    normalized = table.assign(target=(table["target"] - mean) / std)
    return normalized, mean, std
EOF

cat >> molprop/train.py <<'EOF'


def train_solubility_model(path: Path, seed: int = 0) -> RandomForestRegressor:
    from molprop.solubility import load_solubility_table, normalize_solubility

    table = load_solubility_table(path)
    table, _, _ = normalize_solubility(table)
    features = morgan_fingerprints(table["canonical_smiles"].tolist())
    model = RandomForestRegressor(n_estimators=500, random_state=seed)
    model.fit(features, table["target"].to_numpy())
    return model
EOF

git add -A
git commit -q -m "Add solubility model with its own loader"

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
