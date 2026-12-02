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
```

The check paginates the collections, compares the catalog to HTML links and the
sitemap, verifies Work-to-impact links and primary source URLs, checks figure
assets, and requests JSON and Markdown. Run the same check against the public
origin after an approved deployment. The test follows the current snapshot;
it does not assume fixed card or paper counts.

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

- Inspect a Work, a tool and an individual impact URL with [Google URL
  Inspection](https://support.google.com/webmasters/answer/9012289). Monitor the
  sitemap and rerun the unbranded searches after the pages are indexed.
- Use [Bing AI Performance](https://blogs.bing.com/webmaster/2026/2/Introducing-AI-Performance-in-Bing-Webmaster-Tools-Public-Preview/)
  where available to observe citations; don't count crawler requests as citations.
- When updating resources under your control, link project documentation and
  repository citation metadata to canonical paper and tool pages. The blind
  searches reached these external sources first.

Design references: [Google's crawlable-link guidance](https://developers.google.com/search/docs/crawling-indexing/links-crawlable)
and [AI search guidance](https://developers.google.com/search/docs/appearance/ai-features).
Search inclusion and model training are separate controls; see
[OpenAI's crawler descriptions](https://developers.openai.com/api/docs/bots)
and [Anthropic's crawler descriptions](https://support.claude.com/en/articles/8896518-does-anthropic-crawl-data-from-the-web-and-how-can-site-owners-block-the-crawler).
