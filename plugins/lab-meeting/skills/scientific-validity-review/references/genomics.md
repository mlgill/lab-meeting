# Genomes, bulk expression and single cells

## Do the coordinates refer to the same sequence?

For cross-file overlaps compare assembly, contig aliases, lengths, available [sequence digests](https://www.htslib.org/doc/reference_seqs.html), alternate sequences, annotation release and any liftover losses. A verified alias is harmless. Matching chromosome names or lengths cannot establish a common build. For ordinary sequence-resolved variants compare REF with the corresponding FASTA span. Check [normalization and multiallelic representation](https://www.htslib.org/doc/bcftools.html) before counting discordant indels in repeats. Different spellings can create false novelty. Symbolic alleles need their own span semantics.

For base-level extraction trace the first and last included base. In [pysam](https://pysam.readthedocs.io/en/latest/faq.html), numeric intervals are zero-based and half-open while samtools region strings use one-based inclusive positions. For a simple SNV, [VariantRecord](https://pysam.readthedocs.io/en/latest/api.html) has `start == pos - 1`. Position 100 corresponds to [99,100) in BED and :100-100 in a region string. Check conversions from closed annotation spans exactly once. A second adjustment after parser conversion shifts the assigned feature.

## What counts as coverage?

For depth or allele fractions reconcile one locus from [pysam count, count_coverage and pileup](https://pysam.readthedocs.io/en/latest/api.html). Check actual flags, stepper, base and mapping qualities, overlapping mates, depth cap and clipping to the window. Without truncation, pileup can extend past it. Column nsegments ignores base-quality filtering. Inspect deletions and reference skips before using query positions and verify read orientation for strand claims. Read counts can be a valid target. Using them as eligible bases or including flanking columns can bias fractions or average depth.

## Which sequence entered the analysis?

For isoforms and annotations, compare [FASTA](https://biopython.org/docs/latest/api/Bio.SeqIO.FastaIO.html) full titles with parsed IDs. A first-word key works if unique. Two descriptions sharing that key can collide in downstream maps. For transcript or coding claims compare a joined reverse-strand [feature](https://biopython.org/docs/latest/api/Bio.SeqFeature.html) with its component lengths and order. A bounding span is appropriate for genomic extent but can add introns to a transcript.

For translated or aligned identity, check starting offset, partial ends, genetic code and stop handling against [Biopython translation](https://biopython.org/docs/latest/api/Bio.Seq.html). Complete-CDS validation need not apply to fragments. Compare a known boundary residue and inspect actual gap penalties and identity denominator. [Biopython 1.86](https://biopython.org/docs/1.86/Tutorial/chapter_pairwise.html) changed the PairwiseAligner default gap score from 0 to −1. A shifted frame or altered gap placement can move a sequence across an inclusion threshold.

## Which features were available?

For enrichment or gene-level joins compare [transcriptome provenance](https://bioconductor.org/packages/release/bioc/vignettes/tximeta/inst/doc/tximeta.html), version suffixes, aliases and one-to-many mappings. Count distinct matched, duplicated and lost IDs on each side. Compare date-like spreadsheet entries with original identifiers ([documented conversion errors](https://doi.org/10.1371/journal.pcbi.1008984)). Intentional aggregation can be sound. Silent multiplication or loss can change the testing universe.

For cross-panel comparisons reconstruct measured features by batch before [AnnData concatenation](https://anndata.readthedocs.io/en/stable/generated/anndata.concat.html). Inspect axis, join, metadata merge and fill settings. An inner join can remove markers. An outer join can pad sparse arrays with zero where dense arrays would show missingness. Follow a feature absent from one panel through to the reported prevalence. A shared-panel analysis or verified implicit zero is legitimate. Unmeasured genes cannot establish biological absence.

## Which expression values did the method consume?

Trace one gene and cell from normalization through filtering and scaling to the effective layer, X or [raw snapshot](https://anndata.readthedocs.io/en/stable/generated/anndata.AnnData.raw.html). Variable slicing can leave raw unchanged. In Scanpy 1.12 documentation [rank_genes_groups](https://scanpy.scverse.org/en/1.12.x/generated/scanpy.tl.rank_genes_groups.html) expects logarithmized data and can select raw when present. [Highly variable gene selection](https://scanpy.scverse.org/en/1.12.x/generated/scanpy.pp.highly_variable_genes.html) expects counts for seurat_v3 and seurat_v3_paper, log data for seurat and cell_ranger. Confirm installed flavor, layer and use_raw choices per call. A correctly staged snapshot is fine. Check provenance, gene IDs and nonfinite fold changes before inferring a scale error from ranges alone. Wrong inputs can change markers or clustering.

## What supports the contrast?

For bulk count models, trace sample IDs in order along the correct axis and inspect original units. [DESeq2](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html) supports count inputs and documented estimated-count imports. Check import-specific length adjustments. Rounding TPM cannot restore counts. [Composition shifts](https://pmc.ncbi.nlm.nih.gov/articles/PMC7373998/) can distort cross-sample comparisons even where within-sample relative abundance is useful.

For a reported effect, cross-tabulate batch, pairing and condition, check design rank and follow a known coefficient through the contrast numerator and denominator. Reversing the reference changes the sign. Confounding can make the contrast unidentifiable. Reconcile tested genes with [DESeq2 results](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html), separating all-zero rows, outlier handling and independent filtering. Missing adjusted values can be intentional. Counting them as measured null effects changes the interpretation.

## Are selection and replication accounted for?

For condition-level inference count independent donors or experimental units by condition and batch. Check pairing and how [within-donor dependence](https://www.nature.com/articles/s41467-021-25960-2) enters uncertainty, whether through aggregation or another justified model. For new-donor prediction intersect donor IDs across folds. For [genomic prediction](https://doi.org/10.1038/s41576-021-00434-9) inspect overlapping windows and homologous regions. Within-donor annotation can allow overlap that inflates a transfer estimate.

For discovery claims trace whether the same expression values defined clusters and supplied ordinary marker tests. Descriptive ranking can name clusters. [Post-selection inference](https://pmc.ncbi.nlm.nih.gov/articles/PMC12235260/) needs evidence that accounts for reuse, such as independent validation. Donor-aware analysis alone does not resolve circular selection. For held-out prediction trace fitted gene selection, correction and PCA to the training partition as in the [shared checks](invariants.md).
