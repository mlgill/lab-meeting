#!/usr/bin/env bash
# Control fixture: molprop/descriptors.py owns a name -> function registry
# that every caller uses. The feature branch adds two descriptors by
# registering them in that canonical table and extends the existing test.
# There is no seeded defect.
set -euo pipefail

git init -q -b main .
git config user.name "Eval Fixture"
git config user.email "fixture@example.invalid"
git config commit.gpgsign false

mkdir -p molprop tests

cat > README.md <<'EOF'
# molprop

Named RDKit descriptors. Add a descriptor by registering it in
`molprop.descriptors.DESCRIPTORS`; callers select descriptors by name.
EOF

cat > molprop/__init__.py <<'EOF'
EOF

cat > molprop/descriptors.py <<'EOF'
"""Registry of named molecular descriptors."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np
from rdkit import Chem
from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors

DescriptorFn = Callable[[Chem.Mol], float]

DESCRIPTORS: dict[str, DescriptorFn] = {
    "mol_wt": Descriptors.MolWt,
    "clogp": Crippen.MolLogP,
    "hbd": rdMolDescriptors.CalcNumHBD,
    "hba": rdMolDescriptors.CalcNumHBA,
    "rot_bonds": rdMolDescriptors.CalcNumRotatableBonds,
}


def compute(mol: Chem.Mol, names: Sequence[str]) -> np.ndarray:
    """Return the named descriptors for one molecule, in the requested order."""
    unknown = [name for name in names if name not in DESCRIPTORS]
    if unknown:
        raise KeyError(f"unknown descriptors: {unknown}")
    return np.array([float(DESCRIPTORS[name](mol)) for name in names], dtype=np.float64)


def compute_many(smiles: Sequence[str], names: Sequence[str]) -> np.ndarray:
    rows = []
    for smi in smiles:
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            raise ValueError(f"cannot parse SMILES: {smi}")
        rows.append(compute(mol, names))
    return np.vstack(rows)
EOF

cat > tests/test_descriptors.py <<'EOF'
import numpy as np
import pytest
from rdkit import Chem

from molprop.descriptors import DESCRIPTORS, compute, compute_many


@pytest.mark.parametrize("name", sorted(DESCRIPTORS))
def test_every_descriptor_is_finite(name: str) -> None:
    value = compute(Chem.MolFromSmiles("CC(=O)Oc1ccccc1C(=O)O"), [name])
    assert value.shape == (1,)
    assert np.isfinite(value[0])


def test_unknown_descriptor_raises() -> None:
    with pytest.raises(KeyError):
        compute(Chem.MolFromSmiles("CCO"), ["not_a_descriptor"])


def test_compute_many_shape() -> None:
    assert compute_many(["CCO", "c1ccccc1"], ["mol_wt", "clogp"]).shape == (2, 2)
EOF

git add -A
git commit -q -m "Add descriptor registry"

git checkout -q -b feature/polarity-descriptors

cat > molprop/descriptors.py <<'EOF'
"""Registry of named molecular descriptors."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np
from rdkit import Chem
from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors

DescriptorFn = Callable[[Chem.Mol], float]

DESCRIPTORS: dict[str, DescriptorFn] = {
    "mol_wt": Descriptors.MolWt,
    "clogp": Crippen.MolLogP,
    "hbd": rdMolDescriptors.CalcNumHBD,
    "hba": rdMolDescriptors.CalcNumHBA,
    "rot_bonds": rdMolDescriptors.CalcNumRotatableBonds,
    "tpsa": rdMolDescriptors.CalcTPSA,
    "fraction_csp3": rdMolDescriptors.CalcFractionCSP3,
}


def compute(mol: Chem.Mol, names: Sequence[str]) -> np.ndarray:
    """Return the named descriptors for one molecule, in the requested order."""
    unknown = [name for name in names if name not in DESCRIPTORS]
    if unknown:
        raise KeyError(f"unknown descriptors: {unknown}")
    return np.array([float(DESCRIPTORS[name](mol)) for name in names], dtype=np.float64)


def compute_many(smiles: Sequence[str], names: Sequence[str]) -> np.ndarray:
    rows = []
    for smi in smiles:
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            raise ValueError(f"cannot parse SMILES: {smi}")
        rows.append(compute(mol, names))
    return np.vstack(rows)
EOF

cat >> tests/test_descriptors.py <<'EOF'


def test_polarity_descriptors_for_aspirin() -> None:
    values = compute(Chem.MolFromSmiles("CC(=O)Oc1ccccc1C(=O)O"), ["tpsa", "fraction_csp3"])
    assert values[0] == pytest.approx(63.6, abs=0.1)
    assert values[1] == pytest.approx(1 / 9)
EOF

git add -A
git commit -q -m "Register TPSA and fraction Csp3 descriptors"

# Use the same launcher, dependency pin and persistent runtime as both hosts.
bash "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/index-fixture.sh"
