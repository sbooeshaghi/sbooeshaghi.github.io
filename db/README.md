# Works and Scientific Index Data

The Works listing reads citation totals from `db/cited-by.json`. Individual
work pages render their relation tabs from the JSON export in
`db/resource-index.json`. The generated local query index is
`db/resource-index.sqlite`.

`db/cited-by.json` is generated. Do not edit it by hand. It is built from:

- `db/citations.json`: API-derived citation data from OpenAlex and Semantic Scholar.
- `db/google-scholar-citations.json`: manual overlay from Google Scholar cited-by rows.

`db/publication-authors.json` is also generated. Do not edit it by hand. It
stores per-version author lists for each work, with ORCID links when Crossref
DOI metadata provides them. The author fetcher also reuses ORCID links across
versions of the same work and across the full Works corpus when author names
match unambiguously. `db/author-orcids.json` is the persistent enrichment
overlay. Its entries come from unique exact-name authorlink matches and are
reapplied whenever publication author metadata is rebuilt; ambiguous matches
are never included.

For public bibliographic updates between scientific-index releases, add the
reviewed version to `db/publications.json` with a `resource_type`, its published
title/date/venue, and DOI or institutional handle. Use the version-specific
URL when citing a particular revision. The author fetcher accepts
`--missing-only`; DataCite and handle records can provide a reviewed creator
byline in the catalog. Then regenerate the tracked Work pages with
`SKIP_DOI2BIB=1 node scripts/build-work-pages.mjs` before building/staging.
The site projects these records over the accepted graph without changing its
evidence. Existing publication IDs are reused by DOI, or by an explicitly
reviewed `existing_publication_id`. Old citing-work URLs and IDs remain
resolvable when merged. No citation total is shown until a source is available.

Manual Google Scholar rows use this minimal shape:

```json
{
  "title": "Citing work title",
  "link": "https://example.org/citing-work",
  "year": 2026,
  "summary": ""
}
```

Keep `summary` blank until there is real citation-context text or a manually written note based on the citing work. Do not use placeholder summaries that merely say the citation exists.

After editing citation data, run:

```sh
node scripts/rebuild-citations.mjs
```

This rebuilds `db/cited-by.json`, regenerates `works/*.html`, and verifies that
every rendered row traces back to API data or the Google Scholar overlay. It also
verifies that every work page has author metadata for each listed DOI version.

## Work figures

`db/work-figures.json` is the reviewed public figure snapshot. It maps authored
Work IDs to figures in source order. Each entry has a `label`, the original
`caption`, `width` and `height`, a local image `url`, the concrete source's
`publication_doi` and `source_url`, and its `credit` and `license_url`. A Work
can use a different source version for a corrected figure. Caption line breaks
and notation may be normalized for display; the wording is not summarized.

Use original images and captions from the publisher or the
[PMC Cloud archive](https://pmc.ncbi.nlm.nih.gov/tools/pmcaws/) for figures that
can be redistributed. Keep figure-specific credits. Check for corrections and
third-party exceptions instead of assuming an article license covers every panel.
For separate supplements, match each image to its labeled caption. If the only
source is a PDF and its license permits it, render just the figure and record
that in the credit. Large images may be encoded losslessly for the browser.
Keep source PDFs, article XML, supplemental documents, and unreviewed assets
outside the public tree. Only the reviewed images in `img/work-figures/` and
the manifest ship with the site. The site database build checks that those
files match the manifest and that each DOI belongs to its Work.

The Figures tab loads the manifest on demand. `/api/fetch` exposes the same
records as `object.metadata.figures`. Missing records mean nothing is hosted
yet, not that a paper has no figures. A gallery can draw on an earlier
redistributable version and need not include figures from every version.

## Site-wide object catalog

`scripts/build-site-db.py` compiles one read-only object catalog from four
accepted public inputs:

- scientific objects and connections from `db/resource-index.json`;
- posts explicitly published in `blog.html`, using sibling Markdown when present
  and visible HTML text for legacy posts;
- curated resources from `db/links.json`;
- verbatim quotations from `db/quotes.json`.

A Markdown draft that is not listed on the Blog page is not indexed, and raw
post Markdown is not copied into the public image. Staging replaces its output
as a unit so files removed from the accepted inputs cannot linger from an older
build. Link IDs are deterministic from their destination URLs, quote IDs from
their literal text and source URLs, and post IDs from their published file
slugs. Rebuilds therefore produce the same public identities from the same
accepted inputs.

The SQLite `objects` table supplies the site-wide `/api/search` and `/api/fetch`
operations in JSON or Markdown. Search can query across kinds or enumerate one
kind; fetch returns one complete public projection. Scientific connections and
exact evidence remain attached when those objects are fetched. Only a
kind-specific allowlist of useful scientific metadata is exposed; extraction
provenance, hashes, and local paths remain outside the deployable database.
Posts, links, and quotes use the same object envelope without inventing
relationships they do not have. For links and sourced quotes, `url` is the
preferred external citation location rather than an invented internal detail
page.

## Resource Index

The bundle builds an accepted object/connection/source graph. The Rust CLI
indexes that graph in `db/resource-index.sqlite` and exports
`db/resource-index.json` for the website. Both representations have one public
shape:

- `objects`: anything searchable and fetchable.
- `connections`: directed links between objects, explained by statements and
  optional evidence.
- `sources`: provenance records that evidence spans can point into.

In the generic view, a `work` is the stable intellectual grouping and a
`publication` is a concrete citable version such as a preprint, journal article,
correction, thesis, or other manifestation. Citation-use explanations should be
encoded as grounded `claim -> publication` or `claim -> work` connections, not
as separate conceptual objects.

The generic runtime, bundle, and query CLI live in the private
[`IndexScience/scidx`](https://github.com/IndexScience/scidx) repository. Point
`SCIDX` at a local checkout, then build, index, export, and verify this corpus:

```sh
export SCIDX=/path/to/scidx
node "$SCIDX/runtime/run-bundle.mjs" --project=. --workspace=local/sciindex verify
node "$SCIDX/runtime/run-bundle.mjs" --project=. --workspace=local/sciindex build
cargo run --manifest-path "$SCIDX/Cargo.toml" -- \
  index local/sciindex/resource-index.json db/resource-index.sqlite
cargo run --manifest-path "$SCIDX/Cargo.toml" -- \
  export db/resource-index.sqlite db/resource-index.json
node "$SCIDX/runtime/verify-index.mjs" \
  --index=db/resource-index.json \
  --recipe="$SCIDX/bundles/scientific-literature/recipe.json"
SKIP_DOI2BIB=1 node scripts/build-work-pages.mjs
```

The SQLite index is generated and ignored by Git. The JSON export is tracked
because the static site loads it without a server.

The generic index is the accepted tool-facing shape. The website relation view
is a compact projection of that graph; it does not maintain a separate set of
authors, claims, citation reasons, versions, software, or source relationships.

The builder belongs to the portable scientific-literature bundle in `scidx`.
This project declares its structured catalog inputs in `scidx.catalog.json`;
the bundle itself contains no website paths. It
imports semantic extractions and structured catalog data only from accepted
artifacts. Known metadata and citations
remain in the graph without fabricated reasons; grounded claim connections
appear after paper-task evidence is accepted.

To refresh API citation data, run:

```sh
node scripts/fetch-citations.mjs
```

The fetcher refuses to overwrite `db/citations.json` if API failures would produce fewer rows than the existing cache. If you intentionally want to keep a partial result, run it with `CITATION_FETCH_ALLOW_PARTIAL=1`.

To refresh author metadata, run:

```sh
node scripts/fetch-publication-authors.mjs
```

This queries Crossref for each DOI in `db/publications.json` and rewrites
`db/publication-authors.json`. It refuses to replace the existing file when any
Crossref request fails. Set `AUTHOR_FETCH_ALLOW_PARTIAL=1` only when a partial
refresh is intentional. To reapply the local ORCID overlay without querying
Crossref, run:

```sh
node scripts/apply-author-orcids.mjs
```

Then ground matching person objects and author relations in the exported graph
to their ORCID namespace identifiers:

```sh
node scripts/link-author-orcids.mjs
```

## Local PDFs and Citation Context

Downloaded PDFs should stay local and should not be committed. Put source-work
PDFs under:

```text
local/papers/works/<work-slug>/<version-slug>.pdf
```

Put cited-by PDFs under:

```text
local/papers/cited-by/<cited-by-slug>.pdf
```

The matching extracted text should go under `local/extracts/`. These paths are
ignored by git. Local metadata can be stored in `db/pdf-manifest.local.json`
using `db/pdf-manifest.example.json` as a template.

To list expected PDF targets for source work versions:

```sh
node scripts/list-pdf-targets.mjs --scope=works
```

To list expected targets for cited-by works:

```sh
node scripts/list-pdf-targets.mjs --scope=cited-by
```

Add `--missing` to show only PDFs not present locally, `--json` for structured
output, `--mkdir` to create the corresponding local directories, and `--quiet`
to create directories without printing the target list.

Each publication version is packaged deterministically under
`local/sciindex/source/`. Agent and module tasks write candidates, DOI caches,
verification reports, and accepted artifacts under `local/sciindex/`. Only
verified reports may be accepted, and
`$SCIDX/bundles/scientific-literature/verify.mjs` requires complete
matching coverage and artifact lineage before the public index is rebuilt.
