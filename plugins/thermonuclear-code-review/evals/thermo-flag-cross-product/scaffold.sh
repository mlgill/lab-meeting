#!/usr/bin/env bash
# Fixture: molprop/featurize.py already threads a use_3d flag through
# featurize -> prepare_molecule -> compute_descriptors -> assemble_vector.
# The feature branch threads a second boolean, include_charges, through the
# same four functions, creating a 2 x 2 mode cross-product with one
# unsupported combination.
set -euo pipefail

git init -q -b main .
git config user.name "Eval Fixture"
git config user.email "fixture@example.invalid"
git config commit.gpgsign false

mkdir -p molprop tests

cat > README.md <<'EOF'
# molprop

Descriptor featurization for property models. `molprop.featurize.featurize`
builds one vector per SMILES; `use_3d=True` adds shape descriptors from an
embedded conformer.
EOF

cat > molprop/__init__.py <<'EOF'
EOF

cat > molprop/featurize.py <<'EOF'
"""Descriptor featurization with optional 3D shape descriptors."""

from __future__ import annotations

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem, Crippen, Descriptors, rdMolDescriptors

BASE_NAMES = ("mol_wt", "clogp", "tpsa", "hbd", "hba", "rot_bonds")
SHAPE_NAMES = ("pmi1", "pmi2", "pmi3", "npr1", "npr2", "radius_of_gyration")


def feature_names(use_3d: bool = False) -> tuple[str, ...]:
    return BASE_NAMES + SHAPE_NAMES if use_3d else BASE_NAMES


def prepare_molecule(smiles: str, use_3d: bool = False, seed: int = 0) -> Chem.Mol:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"cannot parse SMILES: {smiles}")
    if use_3d:
        mol = Chem.AddHs(mol)
        if AllChem.EmbedMolecule(mol, randomSeed=seed) != 0:
            raise ValueError(f"conformer embedding failed: {smiles}")
        AllChem.MMFFOptimizeMolecule(mol)
    return mol


def compute_descriptors(mol: Chem.Mol, use_3d: bool = False) -> dict[str, float]:
    values = {
        "mol_wt": Descriptors.MolWt(mol),
        "clogp": Crippen.MolLogP(mol),
        "tpsa": rdMolDescriptors.CalcTPSA(mol),
        "hbd": rdMolDescriptors.CalcNumHBD(mol),
        "hba": rdMolDescriptors.CalcNumHBA(mol),
        "rot_bonds": rdMolDescriptors.CalcNumRotatableBonds(mol),
    }
    if use_3d:
        values.update(
            {
                "pmi1": rdMolDescriptors.CalcPMI1(mol),
                "pmi2": rdMolDescriptors.CalcPMI2(mol),
                "pmi3": rdMolDescriptors.CalcPMI3(mol),
                "npr1": rdMolDescriptors.CalcNPR1(mol),
                "npr2": rdMolDescriptors.CalcNPR2(mol),
                "radius_of_gyration": rdMolDescriptors.CalcRadiusOfGyration(mol),
            }
        )
    return values


def assemble_vector(values: dict[str, float], use_3d: bool = False) -> np.ndarray:
    return np.array([values[name] for name in feature_names(use_3d)], dtype=np.float64)


def featurize(smiles: list[str], use_3d: bool = False, seed: int = 0) -> np.ndarray:
    rows = []
    for smi in smiles:
        mol = prepare_molecule(smi, use_3d=use_3d, seed=seed)
        rows.append(assemble_vector(compute_descriptors(mol, use_3d=use_3d), use_3d=use_3d))
    return np.vstack(rows)
EOF

cat > molprop/train.py <<'EOF'
"""Fit a gradient-boosted property model on descriptor features."""

from __future__ import annotations

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from molprop.featurize import featurize


def fit_property_model(smiles: list[str], y: np.ndarray, use_3d: bool = False) -> HistGradientBoostingRegressor:
    features = featurize(smiles, use_3d=use_3d)
    return HistGradientBoostingRegressor(random_state=0).fit(features, y)
EOF

cat > tests/test_featurize.py <<'EOF'
from molprop.featurize import BASE_NAMES, featurize, feature_names


def test_2d_shape() -> None:
    assert featurize(["CCO", "c1ccccc1"]).shape == (2, len(BASE_NAMES))


def test_3d_names_extend_2d() -> None:
    assert feature_names(use_3d=True)[: len(BASE_NAMES)] == BASE_NAMES
EOF

git add -A
git commit -q -m "Add descriptor featurization with optional 3D shape descriptors"

git checkout -q -b feature/partial-charges

cat > molprop/featurize.py <<'EOF'
"""Descriptor featurization with optional 3D shape and partial-charge descriptors."""

from __future__ import annotations

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem, Crippen, Descriptors, rdMolDescriptors, rdPartialCharges

BASE_NAMES = ("mol_wt", "clogp", "tpsa", "hbd", "hba", "rot_bonds")
SHAPE_NAMES = ("pmi1", "pmi2", "pmi3", "npr1", "npr2", "radius_of_gyration")
CHARGE_NAMES = ("max_charge", "min_charge", "charge_span")
CHARGED_SHAPE_NAMES = ("dipole_proxy",)


def feature_names(use_3d: bool = False, include_charges: bool = False) -> tuple[str, ...]:
    names = BASE_NAMES
    if use_3d:
        names = names + SHAPE_NAMES
    if include_charges:
        names = names + CHARGE_NAMES
    if use_3d and include_charges:
        names = names + CHARGED_SHAPE_NAMES
    return names


def prepare_molecule(
    smiles: str, use_3d: bool = False, include_charges: bool = False, seed: int = 0
) -> Chem.Mol:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"cannot parse SMILES: {smiles}")
    if use_3d:
        mol = Chem.AddHs(mol)
        if AllChem.EmbedMolecule(mol, randomSeed=seed) != 0:
            raise ValueError(f"conformer embedding failed: {smiles}")
        AllChem.MMFFOptimizeMolecule(mol)
    if include_charges:
        if not use_3d:
            mol = Chem.AddHs(mol)
        rdPartialCharges.ComputeGasteigerCharges(mol)
    return mol


def _gasteiger(mol: Chem.Mol) -> np.ndarray:
    return np.array([atom.GetDoubleProp("_GasteigerCharge") for atom in mol.GetAtoms()])


def compute_descriptors(
    mol: Chem.Mol, use_3d: bool = False, include_charges: bool = False
) -> dict[str, float]:
    values = {
        "mol_wt": Descriptors.MolWt(mol),
        "clogp": Crippen.MolLogP(mol),
        "tpsa": rdMolDescriptors.CalcTPSA(mol),
        "hbd": rdMolDescriptors.CalcNumHBD(mol),
        "hba": rdMolDescriptors.CalcNumHBA(mol),
        "rot_bonds": rdMolDescriptors.CalcNumRotatableBonds(mol),
    }
    if use_3d:
        values.update(
            {
                "pmi1": rdMolDescriptors.CalcPMI1(mol),
                "pmi2": rdMolDescriptors.CalcPMI2(mol),
                "pmi3": rdMolDescriptors.CalcPMI3(mol),
                "npr1": rdMolDescriptors.CalcNPR1(mol),
                "npr2": rdMolDescriptors.CalcNPR2(mol),
                "radius_of_gyration": rdMolDescriptors.CalcRadiusOfGyration(mol),
            }
        )
    if include_charges:
        charges = _gasteiger(mol)
        if np.isnan(charges).any():
            if use_3d:
                raise NotImplementedError("NaN Gasteiger charges with 3D conformers are not handled")
            charges = np.nan_to_num(charges)
        values.update(
            {
                "max_charge": float(charges.max()),
                "min_charge": float(charges.min()),
                "charge_span": float(charges.max() - charges.min()),
            }
        )
    if use_3d and include_charges:
        positions = mol.GetConformer().GetPositions()
        charges = np.nan_to_num(_gasteiger(mol))
        values["dipole_proxy"] = float(np.linalg.norm((charges[:, None] * positions).sum(axis=0)))
    return values


def assemble_vector(
    values: dict[str, float], use_3d: bool = False, include_charges: bool = False
) -> np.ndarray:
    names = feature_names(use_3d=use_3d, include_charges=include_charges)
    return np.array([values[name] for name in names], dtype=np.float64)


def featurize(
    smiles: list[str], use_3d: bool = False, include_charges: bool = False, seed: int = 0
) -> np.ndarray:
    rows = []
    for smi in smiles:
        mol = prepare_molecule(smi, use_3d=use_3d, include_charges=include_charges, seed=seed)
        values = compute_descriptors(mol, use_3d=use_3d, include_charges=include_charges)
        rows.append(assemble_vector(values, use_3d=use_3d, include_charges=include_charges))
    return np.vstack(rows)
EOF

cat > molprop/train.py <<'EOF'
"""Fit a gradient-boosted property model on descriptor features."""

from __future__ import annotations

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from molprop.featurize import featurize


def fit_property_model(
    smiles: list[str], y: np.ndarray, use_3d: bool = False, include_charges: bool = False
) -> HistGradientBoostingRegressor:
    features = featurize(smiles, use_3d=use_3d, include_charges=include_charges)
    return HistGradientBoostingRegressor(random_state=0).fit(features, y)
EOF

git add -A
git commit -q -m "Add optional Gasteiger charge descriptors"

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
