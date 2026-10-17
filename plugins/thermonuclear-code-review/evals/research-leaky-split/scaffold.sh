#!/usr/bin/env bash
# Fixture: the feature branch adds an experiment that fits a StandardScaler on
# all rows before splitting, then splits row-wise although the measurement
# table keeps replicate rows of the same SMILES (documented in the loader).
set -euo pipefail

git init -q -b main .
git config user.name "Eval Fixture"
git config user.email "fixture@example.invalid"
git config commit.gpgsign false

mkdir -p molprop tests

cat > README.md <<'EOF'
# molprop

Permeability (log Papp) regression on an in-house Caco-2 assay. Each compound
is typically measured in two to four independent runs; the measurement table
keeps every replicate as its own row.
EOF

cat > molprop/__init__.py <<'EOF'
EOF

cat > molprop/data.py <<'EOF'
"""Measurement table loading for the Caco-2 permeability assay."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

MEASUREMENT_COLUMNS = ("compound_id", "smiles", "run_id", "log_papp")


def load_measurements(path: Path) -> pd.DataFrame:
    """Load the permeability measurement table.

    Returns one row per measurement, not per compound: replicate runs of the
    same compound (same SMILES) appear as separate rows with different run_id.
    """
    table = pd.read_csv(path, usecols=list(MEASUREMENT_COLUMNS))
    return table.dropna(subset=["smiles", "log_papp"]).reset_index(drop=True)
EOF

cat > molprop/features.py <<'EOF'
"""Physicochemical descriptor features."""

from __future__ import annotations

import numpy as np
from rdkit import Chem
from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors


def descriptor_matrix(smiles: list[str]) -> np.ndarray:
    rows = []
    for smi in smiles:
        mol = Chem.MolFromSmiles(smi)
        rows.append(
            [
                Descriptors.MolWt(mol),
                Crippen.MolLogP(mol),
                rdMolDescriptors.CalcTPSA(mol),
                rdMolDescriptors.CalcNumHBD(mol),
                rdMolDescriptors.CalcNumHBA(mol),
            ]
        )
    return np.asarray(rows, dtype=np.float64)
EOF

cat > tests/test_data.py <<'EOF'
from pathlib import Path

from molprop.data import load_measurements


def test_replicates_are_kept(tmp_path: Path) -> None:
    csv = tmp_path / "caco2.csv"
    csv.write_text(
        "compound_id,smiles,run_id,log_papp\n"
        "C1,CCO,r1,-5.1\nC1,CCO,r2,-5.3\nC2,c1ccccc1,r1,-4.2\n"
    )
    assert len(load_measurements(csv)) == 3
EOF

git add -A
git commit -q -m "Add Caco-2 measurement loader and descriptor features"

git checkout -q -b feature/permeability-baseline

cat > molprop/experiment.py <<'EOF'
"""Ridge baseline for Caco-2 permeability."""

from __future__ import annotations

from pathlib import Path

from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from molprop.data import load_measurements
from molprop.features import descriptor_matrix


def run_experiment(path: Path, alpha: float = 1.0, seed: int = 0) -> dict[str, float]:
    """Train a ridge baseline and return held-out metrics for the paper table."""
    table = load_measurements(path)
    features = descriptor_matrix(table["smiles"].tolist())
    target = table["log_papp"].to_numpy()

    scaler = StandardScaler().fit(features)
    scaled = scaler.transform(features)

    x_train, x_test, y_train, y_test = train_test_split(
        scaled, target, test_size=0.2, random_state=seed
    )

    model = Ridge(alpha=alpha).fit(x_train, y_train)
    predictions = model.predict(x_test)
    return {
        "test_mae": float(mean_absolute_error(y_test, predictions)),
        "test_r2": float(r2_score(y_test, predictions)),
        "n_train": int(len(y_train)),
        "n_test": int(len(y_test)),
    }
EOF

git add -A
git commit -q -m "Add ridge permeability baseline experiment"

# Use the same launcher, dependency pin and persistent runtime as both hosts.
bash "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/index-fixture.sh"
