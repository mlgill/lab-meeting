# Protein structures and model evaluation

## Which molecule and site?

For oligomer or interface claims, compare the coordinate source with the [annotated assembly](https://pdb101.rcsb.org/learn/guide-to-understanding-pdb-data/biological-assemblies). Trace chain copies and symmetry operations through [Gemmi assembly handling](https://gemmi.readthedocs.io/en/stable/mol.html). An asymmetric unit may be right for crystal packing. Missing or repeated expansion can invent or remove a contact. Chain counts alone cannot resolve ambiguous assemblies.

For site attribution, round-trip one position across construct, reference sequence and coordinates. Check model, chain namespace, author versus label numbering, hetero flag, insertion code and expected residue. Compare [Biopython MMCIFParser](https://biopython.org/docs/latest/api/Bio.PDB.MMCIFParser.html) options with [Biotite author fields](https://www.biotite-python.org/latest/apidoc/biotite.structure.io.pdbx.get_structure.html). Label numbering can omit nonpolymers in Biopython. A verified sequential map is fine. Treating 42 and 42A as one site can shift every subsequent attribution.

For coverage or contacts, compare the declared polymer with observed positions and parser omissions. Inspect missing atoms, model selection and alternate locations at the relevant site. [Biotite](https://www.biotite-python.org/latest/apidoc/biotite.structure.io.pdb.get_structure.html) offers first and occupancy choices and [Bio.PDB](https://biopython.org/docs/latest/Tutorial/chapter_pdb.html) can proxy a selected disordered atom. Check one coherent conformer per intended observation or explicit ensemble weights. A single model can illustrate geometry. An unresolved position supplies no evidence of contact absence.

## What was compared?

For [superposition](https://www.biotite-python.org/latest/apidoc/biotite.structure.superimpose.html) or distance metrics, compare ordered mapped atom identities and finite masks, including gaps. Distinguish fitting atoms from scoring atoms. A rigidly translated copy should give near-zero fitted RMSD, whereas displacement in a shared frame should persist. Check 1 nm = 10 Å once across [MDTraj](https://mdtraj.readthedocs.io/en/stable/api/generated/mdtraj.Trajectory.html) and [MDAnalysis](https://userguide.mdanalysis.org/stable/units.html). Shape equality can hide a shifted atom list and a unit error can flip a contact threshold.

For fold or complex rankings, read the normalization length and aligned coverage in [US-align](https://github.com/pylelab/USalign) or TM-align output. A domain match need not imply full-chain agreement. For interchangeable chains check whether relabeling an identical homomer changes the score under the chosen [DockQ mapping](https://github.com/wallnerlab/DockQ). Fixed correspondence may be necessary for distinct roles. Selecting the more favorable denominator or penalizing an equivalent permutation can change the winner.

## What do the confidence fields support?

For thresholded predictions identify producer, release, export code and field granularity. [AlphaFold 2](https://github.com/google-deepmind/alphafold#alphafold-output) writes local confidence in the PDB B-factor field. Higher pLDDT means greater confidence. Experimental displacement parameters have different semantics. Compare one source value with the serialized value before mixing scales, including [original ESMFold](https://github.com/facebookresearch/esm/blob/main/esm/esmfold/v1/esmfold.py) and [wrapper examples](https://github.com/huggingface/notebooks/blob/main/examples/protein_folding.ipynb). A maximum below one alone cannot justify rescaling. A wrong cutoff can exclude a whole method.

For relative placement, map both axes of predicted aligned error to the correct residues or tokens using the [producer schema](https://github.com/google-deepmind/alphafold3/blob/main/docs/output.md). Inspect both directions across the relevant blocks. Alignment and scored positions have different roles, though a directional summary can be deliberate. High local confidence alone cannot establish domain placement. For interface comparisons check chain boundaries, missing regions and differing tails before attributing global ipTM changes to local accuracy ([construct sensitivity, preprint](https://pmc.ncbi.nlm.nih.gov/articles/PMC11844409/)).

## Are scores commensurate?

For Rosetta or PyRosetta, trace one reported difference to score column, subtraction order, weights, reference state, chain composition, size and preparation. Compare relaxation history and repulsive outliers where clashes could drive the result. Check angle conventions when constraints contribute. [Rosetta units](https://docs.rosettacommons.org/docs/latest/rosetta_basics/Units-in-Rosetta) and [InterfaceAnalyzer](https://docs.rosettacommons.org/docs/latest/application_documentation/analysis/interface-analyzer) distinguish protocol scores and quantities. Matched relative scores in REU can support a ranking. Physical energy magnitudes need applicable calibration and a verified sign convention.

## Which residues did the model see?

For per-site or pooled embeddings, inspect the tokenizer and extraction path. The [fair-esm ESM-2 example](https://github.com/facebookresearch/esm#usage) places a beginning token at index zero. Trace first and last retained residues in two unequal lengths through padding, end tokens, masks and truncation. Check pooled membership against each sequence separately. Already sliced exports need no second offset. A one-token shift changes site labels even if the batch shape looks right.

## What was actually unseen?

For transfer claims compare sequence, construct, parent, family and existing cross-fold similarity evidence. Cluster labels alone cannot establish separation. Inspect both partners, pair overlap and node degree for [interaction benchmarks](https://pmc.ncbi.nlm.nih.gov/articles/PMC10939362/), including ligand overlap for complexes. A new pair of familiar partners or within-parent interpolation answers a narrower question than transfer to unseen families.

For historical or foundation-model comparisons match sequence digests, alignments, database dates, templates, weights and pretraining corpus to the stated cutoff. The [AlphaFold runner](https://github.com/google-deepmind/alphafold/blob/main/run_alphafold.py) warns about unchecked reuse of precomputed alignments. A template date cannot date every input. Distinguish possible [pretraining exposure](https://proceedings.mlr.press/v261/hermann24a.html) from supervised label leakage. Unavailable corpus evidence limits a never-seen claim without demonstrating contamination.
