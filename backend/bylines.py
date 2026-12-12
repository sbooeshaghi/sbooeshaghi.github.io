"""Exclude roster headers from machine-readable authors, not from the original records."""
import re

CONSORTIA = {"IGVF Consortium", "BRAIN Initiative Cell Census Network (BICCN)"}
HEADINGS = frozenset("""BRAIN Initiative Cell Census Network (BICCN) Corresponding authors
BICCN contributing principal investigators
Principal manuscript editors
Manuscript writing and figure generation
Analysis coordination
Integrated data analysis
scRNA-seq and snRNA-seq data generation and processing
ATAC-seq data generation and processing
Methylcytosine data production and analysis
Epi-retro-seq data generation and processing
‘Omics data analysis
Tracing and connectivity data generation
Morphology data generation and reconstruction
OLST/STPT and other data generation
Morphology, connectivity and imaging analysis
Spatially resolved single-cell transcriptomics (MERFISH)
Multimodal profiling (Patch-seq)
Transgenic tools
NeMO archive and analytics
Brain Image Library (BIL) archive
DANDI archive
Brain Cell Data Center (BCDC)
Project management
Catalog
Characterization
Computational Analysis, Modeling, and Prediction
Project Design
Mapping
Networks
Standards and Pipelines
Cardiometabolic
Cellular Programs and Networks
Coding Variants
CRISPR
Defining and Systematizing Function
Enumerating Variants
Evolution
Imaging
Immune
Impact on Diverse Populations
iPSC
MPRA
Noncoding Variants
Neuro
Phenotypic Impact and Function
QTL/Statgen""".splitlines())


def authors(byline):
    roster = any(a.get("name") in CONSORTIA for a in byline)
    for author in byline:
        name = author.get("name")
        if name and not (roster and not author.get("orcid") and
                         (name in HEADINGS or name.endswith(" lab") or re.fullmatch(r"U[0-9M]+HG\d+", name)
                          or "(alphabetical by last name)" in name or "(ordered by contribution)" in name)):
            yield author
