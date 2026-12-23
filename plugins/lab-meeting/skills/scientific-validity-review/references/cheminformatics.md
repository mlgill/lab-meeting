# Molecular data and chemical ML

## Which records survived?

For a metric over an input collection, [RDKit parsers](https://www.rdkit.org/docs/GettingStartedInPython.html) can return `None` and multithreaded suppliers can change order. Trace source IDs through sanitization, features, split and labels. Rejecting B from A/B/C must leave C paired with C's label. Reconcile rejects by class and split. Documented curation can define the cohort. Mispairing or selective attrition can invalidate measured accuracy.

## Which distinctions must survive?

For counts, labels or cross-split novelty, define the entity first. Scaffold exploration may intentionally ignore stereo. For stereospecific claims follow defined, unspecified and mixed stereo through input, [standardization](https://www.rdkit.org/docs/source/rdkit.Chem.MolStandardize.rdMolStandardize.html), keys, features and evaluation. [Open Babel canonical SMILES](https://openbabel.org/docs/FileFormats/Canonical_SMILES_format.html) can omit isotope and chirality markings with write option `i` ([obabel CLI](https://openbabel.org/docs/Command-line_tools/babel.html) `-xi`, whereas `-i` selects the input format). [RDKit canonicalization has changed](https://www.rdkit.org/docs/BackwardsIncompatibleChanges.html).

Trace an enantiomer pair and a salt/parent pair. Compare unique keys, conflicting labels and fold overlap after fragment, charge and tautomer handling, including any enumeration limits. Parent grouping can protect a split while separate forms retain their labels. A shared connectivity key warrants inspection. It cannot establish equivalence for formulation or stereo claims.

## Did format conversion change the molecule?

For charge, geometry or atom-derived properties compare mapped heavy-atom bonds, formal charge, stereo and required hydrogen coordinates against the source record. Check PDB bond inference, [RDKit hydrogen handling](https://www.rdkit.org/docs/source/rdkit.Chem.rdmolfiles.html), [Open Babel protonation options](https://openbabel.org/docs/Command-line_tools/babel.html) and [cached aromaticity after edits](https://openbabel.org/docs/Aromaticity/Aromaticity.html). An intended protonation change or implicit hydrogens for topology can be valid. An unexplained change at a measured site can alter the descriptor or assignment even after successful parsing.

## Does the split support the claimed novelty?

For new-series claims, inspect scaffold group sizes and empty keys by fold. Ring-free inputs can share a blank Murcko scaffold ([RDKit discussion](https://github.com/rdkit/rdkit/issues/1947)). Compare existing nearest-training similarities and series IDs after identity checks. [A split comparison (preprint)](https://arxiv.org/abs/2406.00873) found close analogues across scaffold groups. Their presence can weaken extrapolation claims while preserving a within-series estimate. Avoid universal cutoffs.

## Is the feature representation comparable?

For a named baseline or cached similarity, compare the actual [Morgan generator](https://www.rdkit.org/docs/source/rdkit.Chem.rdFingerprintGenerator.html) with legacy arguments and cache metadata. Check radius versus diameter ([ECFP4 corresponds to radius two](https://www.rdkit.org/docs/GettingStartedInPython.html)), chirality, bit versus count output and length. For an expected stereo distinction trace a pair before and after folding. [Collisions](https://greglandrum.github.io/rdkit-blog/posts/2023-01-23-colliding-bits-iii-expanded.html) can mask distinctions, so a match alone cannot diagnose a disabled option. A topology-only baseline is legitimate if described. A changed representation can move similarity thresholds or confound model gains.

For numeric descriptors, compare per-column ranges and finite counts before casting, scaling and imputation. Large [Ipc values](https://github.com/rdkit/rdkit/issues/1527) can be genuine. Check the actual averaged or unaveraged variant and destination precision. Report overflow only if it changes features, fitted statistics or evaluated rows.

## Do the observations measure the same endpoint?

For pooled activities, cross-tabulate target, assay conditions, endpoint, units, relation and missingness under the data release's [ChEMBL rules](https://chembl.gitbook.io/chembl-interface-documentation/frequently-asked-questions/chembl-data-questions). On a negative log-molar scale 1 nM gives 9 and 1 µM gives 6. Inequalities reverse and nonpositive values need separate handling. A bound may settle a threshold class while leaving the exact value unknown. Check repeated-compound spread across assays before attributing small error differences to models. [Assay variation](https://pmc.ncbi.nlm.nih.gov/articles/PMC10934815/) supplies no universal noise floor or license to pool IC50 and Ki.

## What does a 3D result establish?

For a minimum energy, reconcile requested and returned conformer IDs, dimensionality, parameter coverage, convergence and finite energies. [Embedding](https://www.rdkit.org/docs/source/rdkit.Chem.rdDistGeom.html) can return a failure sentinel and [MMFF helpers](https://www.rdkit.org/docs/source/rdkit.Chem.rdForceFieldHelpers.html) can return energy alongside nonconvergence. A rough geometry may suffice for visualization. A failed or stale conformer can change the selected minimum.

For a pose comparison, inspect atom equivalences and the frame before interpreting RMSD. [RDKit CalcRMS and GetBestRMS](https://www.rdkit.org/docs/source/rdkit.Chem.rdMolAlign.html) differ on realignment. A translated copy should retain displacement in a fixed frame but fit closely for shape. Fitting away displacement can inflate pose accuracy. Even a small RMSD cannot establish [physical plausibility](https://pmc.ncbi.nlm.nih.gov/articles/PMC10901501/).
