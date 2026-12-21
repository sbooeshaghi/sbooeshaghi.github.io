#!/usr/bin/env python3
"""Exercise the public search API with research questions, without an author or product name."""
import argparse
import json
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


# Do not add these strings to search code. Add genuinely new reader questions
# here before tuning a ranking change, and keep unsuccessful cases visible.
TASKS = [
    ("seqcheck", "Which tool checks if the observed barcode and UMI positions match my sequencing library design?"),
    ("seqcheck", "How can I tell whether barcode and molecule tag positions agree with my FASTQ reads?"),
    ("ffq", "How can I go from a sequencing accession to raw FASTQ download links?"),
    ("ffq", "Where can I get FASTQ URLs given an SRA run accession?"),
    ("concordex", "Find tissue regions with similar mixtures of neighboring cell types"),
    ("concordex", "How do I group tissue neighborhoods based on their cell type composition?"),
    ("poseidon", "How do I build a low-cost syringe pump for microfluidics?"),
    ("seqgen", "Generate synthetic reads with errors to test a sequencing pipeline"),
    ("kb-python", "Convert single cell RNA reads to count matrices"),
    ("seqspec", "Describe the layout of reads in a sequencing library"),
    ("seqcheck", "Can I validate a seqspec file against the actual reads?"),
    ("ffq", "What program resolves a GEO series to ENA file links?"),
    ("concordex", "Can I identify tissue domains from the neighbours of each cell?"),
    ("seqgen", "How do I simulate FASTQs with known sequencing mistakes?"),
    ("poseidon", "I need an inexpensive programmable pump for a lab on a chip"),
    ("kb-python", "How do I turn a single-nucleus RNA-seq experiment into a gene-by-cell matrix?"),
    ("seqspec", "How do I describe which bits of a read are sample index vs transcript?"),
    ("kallisto", "How can I estimate transcript abundance from bulk RNA sequencing reads?"),
    ("bustools", "How do I sort a BUS file and correct cell barcodes?"),
    ("scclr", "How do I normalize a sparse count matrix for PCA?"),
]


def check(origin, report_only):
    def search(q, **opts):
        url = origin.rstrip("/") + "/api/search?" + urlencode({"q": q, "limit": 10, **opts})
        with urlopen(Request(url, headers={"User-Agent": "sina.bio-check"}), timeout=20) as response:
            return json.load(response)["items"]

    def position(slug, items):
        return next((i for i, row in enumerate(items, 1) if
                     urlsplit(row["url"]).path == "/software/" + slug), None)

    names = sorted({slug for slug, _ in TASKS})
    exact = {slug: position(slug, search(slug)) for slug in names}
    tasks = [position(slug, search(query)) for slug, query in TASKS]
    for (slug, query), rank in zip(TASKS, tasks):
        print(f"{slug:10} {str(rank or '>10'):>3}  {query}")
    print("Exact name ranks:", exact)
    print(f"Unbranded first choice: {tasks.count(1)}/{len(tasks)}; "
          f"top three: {sum(r is not None and r <= 3 for r in tasks)}/{len(tasks)}.")
    if not report_only:
        for alias in ("PFlog", "scclrR"):
            assert position("scclr", search(alias)) == 1, alias
        assert all(r == 1 for r in exact.values()), exact
        assert all(r is not None and r <= 3 for r in tasks), tasks
        assert all(position(s, search(s, kind="software")) == 1 for s in names)
        for q in ("10.1093/bioinformatics/btac667", "https://doi.org/10.1093/bioinformatics/btac667"):
            rows = search(q)
            assert len(rows) == 1 and rows[0]["kind"] == "publication", (q, rows)
        assert not search("unmatchedzxq nonexistentppz")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("origin", help="Preview or deployed site origin")
    cli.add_argument("--report-only", action="store_true", help="Measure a baseline without a pass threshold")
    args = cli.parse_args()
    check(args.origin, args.report_only)
