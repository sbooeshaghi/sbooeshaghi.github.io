// Optional browser smoke test: node scripts/check-work-browser.cjs <preview-origin>
// Uses an installed Playwright; it is not a runtime dependency of the website.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const assert = require("node:assert/strict");

async function check(site) {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({userAgent: "sina.bio-check", viewport: {width: 900, height: 720}});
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
    const firstAuthor = page.locator(".author-options button").first();
    assert.equal(await page.locator(".relationship-detail").isVisible(), false);
    await firstAuthor.focus();
    await page.keyboard.press("Enter");
    assert.equal(await page.locator(".relationship-detail").isVisible(), true);
    assert.equal(await firstAuthor.getAttribute("aria-pressed"), "true");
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
    const reader = await browser.newPage({userAgent: "sina.bio-check", javaScriptEnabled:false, viewport:{width:320,height:760}});
    await reader.route("**/*", r => new URL(r.request().url()).origin === site ? r.continue() : r.abort());
    await reader.goto(site + "/");
    assert.ok(await reader.locator('.profile-welcome bdi[lang="fa"][dir="rtl"]').isVisible());
    const scan = reader.getByRole("link", {name:"View the full-size Xbox Kinect scan of Sina"});
    const [original] = await Promise.all([
      reader.waitForResponse(r => r.url() === site + "/img/3dscan.png"),
      scan.click(),
    ]);
    assert.equal(original.status(), 200);
    assert.equal(original.headers()["content-type"], "image/png");
    await reader.goBack();
    const menu = reader.getByRole("navigation", {name:"Main navigation", exact:true});
    assert.ok(await menu.getByRole("link").evaluateAll(links => links.every(a => {
      const label = document.createRange();
      label.selectNodeContents(a.lastChild);
      return label.getClientRects().length === 1;
    })), "A navigation label wraps on a narrow screen");
    const highlights = reader.getByRole("region", {name:"Highlights"}).getByRole("link");
    assert.equal(await highlights.count(), 4);
    assert.equal(await highlights.last().getAttribute("href"), "/posts/costco-hotdog.html");
    const bio = reader.locator(".home-bio");
    assert.ok(await bio.isVisible());
    assert.ok((await bio.boundingBox()).y < (await menu.boundingBox()).y);
    assert.equal(await reader.locator("details").count(), 0, "The homepage should not hide content in a dropdown");
    assert.equal(await reader.getByRole("heading", {name:"Tools",exact:true}).count(), 0);
    const profiles = reader.getByRole("navigation", {name:"Profiles",exact:true});
    assert.deepEqual(await profiles.getByRole("link").allTextContents(),
      ["ORCID", "Google Scholar", "GitHub", "Math Genealogy", "LinkedIn", "Twitter", "Instagram", "YouTube"]);
    for (const link of [...await menu.getByRole("link").all(), ...await highlights.all(), ...await profiles.getByRole("link").all()]) {
      const box = await link.boundingBox();
      assert.ok(box && box.height >= 44 && box.width >= 44, "Small homepage tap target");
    }
    const firstHighlight = await highlights.first().boundingBox();
    assert.ok(firstHighlight.y + firstHighlight.height <= 760, "No complete finding on the first phone screen");
    const orcid = profiles.getByRole("link", {name:"ORCID"});
    await orcid.focus();
    assert.ok(await orcid.evaluate(a => a === document.activeElement));
    // Follow the links as a reader would, with JavaScript disabled.
    for (const href of await highlights.evaluateAll(links => links.map(a => a.getAttribute("href")))) {
      await reader.goto(site + "/");
      await reader.locator(`.home-highlights a[href="${href}"]`).click();
      assert.equal(new URL(reader.url()).pathname, href);
      assert.equal(await reader.getByRole("heading", {level:1}).count(), 1);
    }
    const work = "/work/metadata-retrieval-from-sequence-databases-with-ffq";
    for (const [path, section] of [["/", null], ["/publications.html", "Works"], ["/questions.html", "Questions"],
      ["/impact.html", "Impact"], ["/blog.html", "Blog"], ["/links.html", "Links"],
      ["/software/seqcheck", "Questions"], ["/posts/costco-hotdog.html", "Blog"], [work, "Works"]]) {
      assert.equal((await reader.goto(site + path)).status(), 200, path);
      const nav = reader.getByRole("navigation", {name:"Main navigation", exact:true});
      assert.deepEqual(await nav.getByRole("link").allTextContents(), ["Works","Questions","Impact","Blog","Links"], path);
      assert.deepEqual(await nav.locator("[aria-current]").allTextContents(), section ? [section] : [], path);
      assert.ok(await reader.evaluate(() => document.documentElement.scrollWidth <= innerWidth), path + " exceeds viewport");
    }
    const notes = reader.locator("details.work-discovery");
    assert.equal(await reader.locator("[data-work-relations]").isVisible(), false);
    const paper = reader.getByRole("link", {name:"Read the paper", exact:true});
    assert.equal(await paper.getAttribute("href"), "https://doi.org/10.1093/bioinformatics/btac667");
    const question = notes.locator('a[href^="/question/"]').first();
    assert.equal(await question.isVisible(), false);
    await notes.locator("summary").focus();
    await reader.keyboard.press("Enter");
    assert.equal(await question.isVisible(), true);
    console.log("Verified shared navigation, narrow layout and keyboard access to Work sources without JavaScript.");
  } finally { await browser.close(); }
}
check(new URL(process.argv[2]).origin).catch(e => { console.error(e); process.exitCode = 1; });
