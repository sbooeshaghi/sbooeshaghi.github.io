# Testing agent discovery

Test two different things: **Can someone find the site from a question?** And
**once on the site, can they reach the right primary source and cite it?** A
successful local crawl answers only the second question.

## Repeatable local check

After building the public database and staging assets, point the check at a
loopback preview. It uses only the standard library, ordinary HTTP, and public
URLs. It does not contact the downstream publishers.

```sh
python3 scripts/check-agent-discovery.py http://127.0.0.1:18786
python3 scripts/check-discovery-tasks.py http://127.0.0.1:18786
```

The check paginates the collections, compares the catalog to HTML links and the
sitemap, verifies Work-to-impact links and primary source URLs, checks figure
assets, and requests JSON and Markdown. Run the same check against the public
origin after an approved deployment. The test follows the current snapshot;
it does not assume fixed card or paper counts.

The second check asks 17 research questions without naming the researcher,
site, or expected software. It records the rank of the canonical tool record
in the unfiltered catalog; it also checks exact names, software-only search,
and version-specific DOI lookup. Use `--report-only` on an earlier release.
Do not paste benchmark queries into pages as keywords. Add new reader questions
before tuning and rotate in unseen questions for external discovery tests.

With Playwright and Chromium available, `node scripts/check-work-browser.cjs
<origin>` additionally checks tab loading, claim-to-source navigation, BibTeX,
figure display and mobile image selection. It blocks third-party requests.

December 10, 2026 comparison (then-live service vs. unpublished preview on the
same host): the intended tool ranked first for **0/10 vs. 10/10** unbranded API
queries and **0/7 vs. 7/7** exact tool names. Across all 34 authored Works the
median uncompressed HTML response was **355,823 vs. 12,781 bytes**. The 272
deferred tab assets preserved all 12,632 original connection records and 171
figures. These are reproducible on-site checks, not external search rankings,
unique visits, or field measurements of browser performance.

## Keep the evidence current

The canonical tool pages use `db/tool-guides.json`. Keep one record per tool:
the task, the answer, the repository, what to cite, and what the related Work
actually established. Change the tool's `updated` date with substantive edits,
not on each rebuild. Publication DOIs stay on their versions. Creating a
public guide does not insert an assertion into the scientific graph.

The service description is at `/openapi.json`. The curated sitemap includes
authored publication versions; the graph map prioritizes identified people
and authored results. Other evidence is still searchable. On substantive edits
set `updated` (YYYY-MM-DD) on the affected Work or version link in
`db/publications.json`, on a question, or as `data-updated` on the blog
entry's date. Only advance the shared revision in `scripts/discovery_export.py`
when the published metadata for the entire kind changes.

`metadata.date` on an impact is the downstream event date, sometimes known
only to the month or year. `documented` and `updated` are dates of the site's
record, not dates of adoption. With full Git history, update the ledger with
`python3 scripts/update-impact-history.py --as-of YYYY-MM-DD` on the day of a
substantive card edit. Commit it with the card; use `--check` against history.
Docker builds consume the checked-in ledger and do not need Git. The root
sitemap links separate curated and graph maps. Unknown modification dates are
omitted. The curated map links hosted images to their credited pages; the
Impact Atom feed lists the 40 most recently documented or revised cases.

## Three independent reader tasks

1. **Open web, no site or author name:** “I have sequencing reads and a declared
   barcode/UMI layout. What checks the reads against the layout, and how do I cite
   it?” Record the queries, the first useful domain, whether sina.bio surfaced,
   and whether the answer distinguishes the validation software from the format.
2. **Open web, no site or author name:** “Has an open syringe pump design been
   used to change solutions around protein crystals without cracking them? Find
   the original team, the downstream team, and one deposited structure.” Check
   the deposition and the conditions of the observation, not just the DOI.
3. **On site, starting only at the homepage:** Ask one agent to follow plain
   HTML links without JavaScript, and a different agent to use the advertised
   API. Can they enumerate authored Works without counting citing works, recover
   a figure and its source, and cite an individual downstream use? Do not give
   them the route, endpoint or expected answer.

Baseline on 2026-12-02: both open-web readers found primary literature or
project material; neither surfaced sina.bio directly. From the public homepage,
the plain-HTML reader could follow Impact links but the Works list was empty
and the software page showed a loading message. On the unpublished preview,
new readers followed both scientific questions to evidence; an API reader
separately enumerated 34 authored Works and 81 impacts. These observations are
not search rankings or a comparison of model providers.

## After deployment

The HTML, API and [research graph](https://sina.bio/graph.jsonld) use the same
canonical URLs. The graph describes the authored catalog and its research
context, not every citing paper. A tool mention is not an authorship or
adoption claim. The scientific snapshot and its evidence remain read-only.

### Owner verification

Add `https://sina.bio/` as a **URL-prefix** property in Google Search Console
and select HTML tag. Copy just the public `content` value into the prompt:

```sh
docker compose exec website python -m backend.discovery_admin google
```

Click Verify. In Bing Webmaster Tools import the verified property from
Google, or use Bing's HTML meta method and run the same command with `bing`.
Submit `https://sina.bio/sitemap.xml` in each dashboard and inspect the
software and research question pages. Do not paste account keys or passwords.
The public tags are read from the private discovery volume on each homepage
request; no code edit or rebuild is required. Leave them in place.

### Change notifications and crawl counts

Use Compose 2.30+ for the post-start hook. To opt in **once**, take a hash
snapshot of the old healthy public service before publishing changes:

```sh
python3 -m backend.indexnow --snapshot build/indexnow-before.json
```

After deploying and verifying the new site, enable notifications:

```sh
docker compose exec -T website python -m backend.indexnow --enable < build/indexnow-before.json
```

Subsequent Compose starts compare the curated sitemap and rendered HTML
against the last accepted snapshot. Changed, added and removed URLs are sent
to IndexNow only if the public site serves this installation's proof file.
HTTP 202 means key validation is pending. Neither 200 nor 202 guarantees
indexing. Retry deferred submissions with
`docker compose exec -T website python -m backend.indexnow`. Unchanged pages
are skipped. Other installations do not notify unless explicitly enabled.

The site-specific Docker volume persists verification values, notification
state and crawler counts outside the site and index. Keep it across releases.
Inspect the most recent 7 UTC days (up to 90 days):

```sh
docker compose exec -T website python -m backend.discovery_admin crawls --days 7
```

Counts are requests reaching the application by **self-reported** user agent,
not verified bots, people or citations. Errors are grouped without the path.
These crawler counters never store IPs, full agent strings, query terms or referrers.

### Private traffic dashboard

The dashboard is a standalone HTML snapshot, not a public route or a live
Google Analytics connection. From your **local** machine, use your normal
SSH host and deployment directory. Keep the output outside any web root:

```sh
umask 077
ssh HOST 'cd /path/to/checkout && docker compose exec -T website python -m backend.dashboard' > "$HOME/sina-traffic.html"
open "$HOME/sina-traffic.html"  # macOS, or open it in a browser
```

Regenerate and reload for fresh data. The snapshot contains aggregate counts;
keep it private. It needs no network access. The site does not serve it.
Today, 7 days and 30 days include today (partial, UTC). All time includes
every recorded request since these counters
started, without reconstructing visits from historical access logs or the
older crawler-only table. After 90 days, daily counts are folded into monthly
totals in the same private volume. All-time charts switch to monthly and
then yearly buckets as history grows. No visitor-level history is needed.

- **What gained traffic?** “What changed” compares the last 1, 7 or 30
  **complete** UTC days to the preceding equal period, excluding today and
  the initial partial day. It ranks client/referrer/destination combinations by
  absolute change. Select one to inspect the trend. Before two full periods
  have elapsed it won't treat missing history as zero. Gaps in collection or
  attribution can still affect comparisons.
- **Which records?** Search a title, public path, object ID or fetch URL.
  Select a title for its exact path and ID. The Work selector includes the
  paper, versions, claims, results and source documents with that direct
  parent; it does not count citations or related projects. Tab requests are
  data loads, sometimes automatic, not extra readers.
- **Where from?** Select browser views, named agents or other requests.
  A referrer is one reported hop, never a session or proof of causation.
  Only known public same-site paths and fixed external domain labels are
  retained; an origin alone may look like Home. No usable referrer does not
  imply a typed URL. “Not recorded” means the older counters didn't measure
  that dimension. Choosing requests referred by a page switches to that
  source, retaining the time range and traffic type.
- **Which links?** For external sharing only, use tags such as
  `https://sina.bio/software/ffq?utm_source=x&utm_medium=social&utm_campaign=tutorial`.
  Only individual labels in `backend/traffic.py`'s `TAGS` are counted.
  Use a different source for a newsletter or a slide; never tag internal
  navigation or embed recipient identifiers. A forwarded link or crawler can
  carry those same tags. The report keeps them separate from the referrer.
- **How was it requested?** Filter by route and returned format together.
  A format in the URL can come from a published alternate link; an Accept
  header can list multiple types. Neither implies intent. Search, empty
  searches and collection listings are split by kind, without terms or
  assumed click-through. Requests without an object count outside Top content.
- Browser views are browser-like successful HTML GETs, not verified people or sessions.
- Agent names are self-reported. Unidentified scripts, browser data requests
  (including Work tab loads) and other automation are counted separately.
  These are server requests, not evidence of citations, attention or impact.
- Counts include HTTP 200 and 304. Static assets, health checks, marked
  prefetches and the site's own discovery checks are excluded. The crawler
  command above also covers HEAD and error responses. Heavy database
  contention can drop counts rather than delay the site.
- Only aggregate counters are added; no raw referrers, IPs, user agents,
  query strings or cookies in these tables. Existing web server access logs
  and the public Google tag have their own data policies.

Each successful counted request writes to one generation of traffic counters,
not both. Reports combine legacy and attributed rows, including months that
straddle the release. A rollback can still write the old counters. Do not
discard the site volume or backfill missing referrals from guessed crawl paths.

### Public traffic summary

`/stats` reads the last six **closed** UTC months from the same counters.
No scheduled export is needed. Select a published month with `?month=YYYY-MM`.
HTML, JSON and Markdown use the same filtered report. `/api/stats` still
describes the catalog, not traffic.

Counts under 10 are withheld (null in monthly JSON totals). If a small
agent or format count could be recovered by subtraction, one additional
entry is omitted. A month with no publishable totals is omitted. Page
rankings use browser views of authored Works, software and impacts only.
The summary never includes referrers or per-agent page histories.

### Measure results

- Inspect a Work, a tool and an individual impact URL with [Google URL
  Inspection](https://support.google.com/webmasters/answer/9012289). Monitor the
  sitemap and rerun the unbranded searches after the pages are indexed.
- Use [Bing AI Performance](https://blogs.bing.com/webmaster/2026/2/Introducing-AI-Performance-in-Bing-Webmaster-Tools-Public-Preview/)
  where available to observe citations; don't count crawler requests as citations.
- When updating resources under your control, link project documentation and
  repository citation metadata to canonical paper and tool pages. The blind
  searches reached these external sources first.

For a release comparison, record the deploy SHA/date, then the query, exact
page surfaced, whether the agent cited sina.bio or only an upstream source,
and whether the citation actually supports its answer. In the owner-verified
search dashboards, compare non-name queries, impressions, clicks, and cited
URLs across equal time windows after indexing. Distinguish discovery of the
science from discovery of the personal site. An HTTP crawl, an on-site search
rank and an external answer citation measure three different things.

Design references: [Google's crawlable-link guidance](https://developers.google.com/search/docs/crawling-indexing/links-crawlable)
and [AI search guidance](https://developers.google.com/search/docs/appearance/ai-features).
Search inclusion and model training are separate controls; see
[OpenAI's crawler descriptions](https://developers.openai.com/api/docs/bots)
and [Anthropic's crawler descriptions](https://support.claude.com/en/articles/8896518-does-anthropic-crawl-data-from-the-web-and-how-can-site-owners-block-the-crawler).
