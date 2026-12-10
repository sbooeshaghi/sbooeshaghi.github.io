// Optional browser smoke test: node scripts/check-work-browser.cjs <preview-origin>
// Uses an installed Playwright; it is not a runtime dependency of the website.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const assert = require("node:assert/strict");

async function check(site) {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({viewport: {width: 900, height: 720}});
    const files = new Set(), errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.route("**/*", route => {
      const url = new URL(route.request().url());
      if (url.origin !== site) return route.abort();
      if (url.pathname.includes("/work-data/")) files.add(url.pathname.split("/").pop());
      return route.continue();
    });
    await page.goto(site + "/work/metadata-retrieval-from-sequence-databases-with-ffq");
    const tab = type => page.locator(`[data-relation-type="${type}"]`).click();
    await page.locator("[data-relation-list] [data-relation-id]").first().waitFor();
    assert.deepEqual([...files], ["authors.json"]);
    await tab("results");
    await page.locator("[data-supporting-claim-id]").first().click();
    await page.locator("[data-evidence-rows] [data-source-relation-id]").first().waitFor({state:"attached"});
    await page.locator("[data-relation-evidence] summary").click();
    await page.locator("[data-evidence-rows] [data-source-relation-id]").first().click();
    await page.waitForFunction(() => document.querySelector('[data-relation-type="sources"]').getAttribute("aria-selected") === "true"
      && !document.querySelector(".relationship-detail").hidden);
    await tab("versions");
    await page.waitForFunction(() => document.querySelector("[data-bibtex-code]").textContent.includes("@"));
    await tab("figures");
    await page.locator(".work-figure img").first().waitFor();
    assert.deepEqual([...files].sort(), ["authors.json","claims.json","figures.json","results.json","sources.json","versions.json"]);
    await page.setViewportSize({width:390,height:800});
    for (const post of ["costco-hotdog","fasterq"]) {
      await page.goto(site + "/posts/" + post + ".html");
      const picture = page.locator("picture img").first();
      await picture.scrollIntoViewIfNeeded();
      await picture.evaluate(img => img.decode());
      assert.ok(await picture.evaluate(i => i.currentSrc.endsWith(".webp") && i.closest("a").href.endsWith(".png")));
    }
    assert.deepEqual(errors, []);
    console.log("Verified lazy tabs, result → claim → evidence → source, BibTeX, figures, and both mobile image renditions.");
  } finally { await browser.close(); }
}
check(new URL(process.argv[2]).origin).catch(e => { console.error(e); process.exitCode = 1; });
