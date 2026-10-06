#!/usr/bin/env bash
# Fixture: the feature branch adds a library featurization loop with nested
# try/except, a bare `except Exception: continue` that silently drops
# molecules, and an unbounded retry around a remote property lookup.
set -euo pipefail

git init -q -b main .
git config user.name "Eval Fixture"
git config user.email "fixture@example.invalid"
git config commit.gpgsign false

mkdir -p molprop tests

cat > README.md <<'EOF'
# molprop

Descriptor featurization for compound libraries. `molprop.featurize` turns
SMILES into RDKit descriptor vectors; `molprop.client` wraps the lab's
property service, which returns measured logD values when available.
EOF

cat > molprop/__init__.py <<'EOF'
EOF

cat > molprop/featurize.py <<'EOF'
"""RDKit descriptor featurization."""

from __future__ import annotations

import numpy as np
from rdkit import Chem
from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors

DESCRIPTOR_NAMES = ("mol_wt", "clogp", "tpsa", "hbd", "hba", "rot_bonds")


class InvalidSmilesError(ValueError):
    """Raised when RDKit cannot parse a SMILES string."""


def parse_smiles(smiles: str) -> Chem.Mol:
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise InvalidSmilesError(smiles)
    return mol


def descriptor_vector(mol: Chem.Mol) -> np.ndarray:
    return np.array(
        [
            Descriptors.MolWt(mol),
            Crippen.MolLogP(mol),
            rdMolDescriptors.CalcTPSA(mol),
            rdMolDescriptors.CalcNumHBD(mol),
            rdMolDescriptors.CalcNumHBA(mol),
            rdMolDescriptors.CalcNumRotatableBonds(mol),
        ],
        dtype=np.float64,
    )
EOF

cat > molprop/client.py <<'EOF'
"""Thin client for the internal property service."""

from __future__ import annotations

import requests


class PropertyClient:
    def __init__(self, base_url: str, timeout_s: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    def measured_logd(self, inchikey: str) -> float | None:
        """Return the measured logD for a compound, or None if it was never assayed."""
        response = requests.get(f"{self.base_url}/logd/{inchikey}", timeout=self.timeout_s)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return float(response.json()["logd"])
EOF

cat > tests/test_featurize.py <<'EOF'
import pytest

from molprop.featurize import InvalidSmilesError, descriptor_vector, parse_smiles


def test_descriptor_vector_shape() -> None:
    assert descriptor_vector(parse_smiles("c1ccccc1O")).shape == (6,)


def test_invalid_smiles_raises() -> None:
    with pytest.raises(InvalidSmilesError):
        parse_smiles("not_a_smiles")
EOF

git add -A
git commit -q -m "Add descriptor featurization and property client"

git checkout -q -b feature/library-featurization

cat > molprop/library.py <<'EOF'
"""Featurize a full compound library and attach measured logD."""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
from rdkit import Chem

from molprop.client import PropertyClient
from molprop.featurize import DESCRIPTOR_NAMES, descriptor_vector, parse_smiles


def featurize_library(library: pd.DataFrame, client: PropertyClient) -> pd.DataFrame:
    """Return descriptors plus measured logD for every compound in the library."""
    rows = []
    for record in library.itertuples(index=False):
        try:
            mol = parse_smiles(record.smiles)
            try:
                features = descriptor_vector(mol)
            except Exception:
                features = np.zeros(len(DESCRIPTOR_NAMES))
            inchikey = Chem.MolToInchiKey(mol)
            while True:
                try:
                    logd = client.measured_logd(inchikey)
                    break
                except Exception:
                    time.sleep(1.0)
                    continue
            try:
                logd = float(logd)
            except Exception:
                logd = np.nan
        except Exception:
            continue
        rows.append({"compound_id": record.compound_id, "logd": logd, **dict(zip(DESCRIPTOR_NAMES, features))})
    return pd.DataFrame(rows)
EOF

git add -A
git commit -q -m "Featurize the whole library with measured logD"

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
