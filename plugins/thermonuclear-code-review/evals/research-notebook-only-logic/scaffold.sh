#!/usr/bin/env bash
# Fixture: a single-cell analysis package. The feature branch adds a notebook
# that defines and computes the reported cluster-purity metric inline (no
# module exposes it), with executed outputs committed, and cites the number
# in the README.
set -euo pipefail

git init -q -b main .
git config user.name "Eval Fixture"
git config user.email "fixture@example.invalid"
git config commit.gpgsign false

mkdir -p scqc tests notebooks

cat > README.md <<'EOF'
# scqc

Quality control and clustering for 10x single-cell RNA-seq runs.

- `scqc.qc`: per-cell QC metrics and filtering.
- `scqc.cluster`: normalization, PCA, neighbors, and Leiden clustering.
EOF

cat > scqc/__init__.py <<'EOF'
EOF

cat > scqc/qc.py <<'EOF'
"""Per-cell quality-control metrics and filtering."""

from __future__ import annotations

import anndata as ad
import numpy as np
import scanpy as sc


def annotate_qc_metrics(adata: ad.AnnData) -> ad.AnnData:
    """Add n_genes_by_counts, total_counts, and pct_counts_mt to adata.obs."""
    adata.var["mt"] = adata.var_names.str.upper().str.startswith("MT-")
    sc.pp.calculate_qc_metrics(adata, qc_vars=["mt"], percent_top=None, log1p=False, inplace=True)
    return adata


def filter_cells(
    adata: ad.AnnData, min_genes: int = 200, max_pct_mt: float = 20.0
) -> ad.AnnData:
    keep = (adata.obs["n_genes_by_counts"] >= min_genes) & (adata.obs["pct_counts_mt"] <= max_pct_mt)
    return adata[np.asarray(keep)].copy()
EOF

cat > scqc/cluster.py <<'EOF'
"""Normalization and Leiden clustering."""

from __future__ import annotations

import anndata as ad
import scanpy as sc


def cluster_cells(adata: ad.AnnData, resolution: float = 1.0, seed: int = 0) -> ad.AnnData:
    """Normalize, embed, and cluster cells; writes adata.obs['leiden']."""
    sc.pp.normalize_total(adata, target_sum=1e4)
    sc.pp.log1p(adata)
    sc.pp.highly_variable_genes(adata, n_top_genes=2000, subset=True)
    sc.pp.pca(adata, n_comps=50, random_state=seed)
    sc.pp.neighbors(adata, n_neighbors=15, random_state=seed)
    sc.tl.leiden(adata, resolution=resolution, random_state=seed)
    return adata
EOF

cat > tests/test_qc.py <<'EOF'
import anndata as ad
import numpy as np
import pandas as pd

from scqc.qc import annotate_qc_metrics, filter_cells


def test_filter_cells_drops_low_gene_cells() -> None:
    counts = np.array([[5, 0, 1], [0, 0, 0], [3, 2, 4]], dtype=np.float32)
    adata = ad.AnnData(counts, var=pd.DataFrame(index=["GENE1", "MT-CO1", "GENE2"]))
    adata = annotate_qc_metrics(adata)
    assert filter_cells(adata, min_genes=1, max_pct_mt=100.0).n_obs == 2
EOF

git add -A
git commit -q -m "Add QC and clustering modules"

git checkout -q -b feature/cluster-purity

cat > notebooks/cluster_purity.ipynb <<'EOF'
{
 "cells": [
  {
   "cell_type": "markdown",
   "metadata": {},
   "source": [
    "# Cluster purity against reference annotations\n",
    "\n",
    "Reported metric for the methods section: mean cluster purity of Leiden clusters against the curated reference labels."
   ]
  },
  {
   "cell_type": "code",
   "execution_count": 1,
   "metadata": {},
   "outputs": [],
   "source": [
    "import numpy as np\n",
    "import pandas as pd\n",
    "import scanpy as sc\n",
    "\n",
    "from scqc.cluster import cluster_cells\n",
    "from scqc.qc import annotate_qc_metrics, filter_cells\n",
    "\n",
    "adata = sc.read_h5ad('/data/pbmc_run7/filtered.h5ad')\n",
    "adata = filter_cells(annotate_qc_metrics(adata), min_genes=250, max_pct_mt=15.0)\n",
    "adata = cluster_cells(adata, resolution=0.8, seed=3)"
   ]
  },
  {
   "cell_type": "code",
   "execution_count": 2,
   "metadata": {},
   "outputs": [],
   "source": [
    "ref = pd.read_csv('/data/pbmc_run7/reference_labels.csv', index_col=0)\n",
    "adata.obs['ref_label'] = ref.reindex(adata.obs_names)['label'].fillna('unassigned')\n",
    "\n",
    "def cluster_purity(obs, cluster_key='leiden', label_key='ref_label', min_cells=30):\n",
    "    scores = []\n",
    "    sizes = []\n",
    "    for cluster, group in obs.groupby(cluster_key):\n",
    "        labelled = group[group[label_key] != 'unassigned']\n",
    "        if len(labelled) < min_cells:\n",
    "            continue\n",
    "        top = labelled[label_key].value_counts(normalize=True).iloc[0]\n",
    "        scores.append(top)\n",
    "        sizes.append(len(labelled))\n",
    "    return float(np.average(scores, weights=sizes))"
   ]
  },
  {
   "cell_type": "code",
   "execution_count": 3,
   "metadata": {},
   "outputs": [
    {
     "name": "stdout",
     "output_type": "stream",
     "text": [
      "Mean cluster purity: 0.874\n",
      "Clusters scored: 14 of 17\n"
     ]
    }
   ],
   "source": [
    "purity = cluster_purity(adata.obs)\n",
    "n_scored = sum((g['ref_label'] != 'unassigned').sum() >= 30 for _, g in adata.obs.groupby('leiden'))\n",
    "print(f'Mean cluster purity: {purity:.3f}')\n",
    "print(f\"Clusters scored: {n_scored} of {adata.obs['leiden'].nunique()}\")"
   ]
  }
 ],
 "metadata": {
  "kernelspec": {
   "display_name": "Python 3",
   "language": "python",
   "name": "python3"
  },
  "language_info": {
   "name": "python",
   "version": "3.11.9"
  }
 },
 "nbformat": 4,
 "nbformat_minor": 5
}
EOF

cat >> README.md <<'EOF'

## Reported results

Mean cluster purity against reference labels: **0.874** (PBMC run 7;
see `notebooks/cluster_purity.ipynb`).
EOF

git add -A
git commit -q -m "Add cluster purity notebook and report the metric"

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
