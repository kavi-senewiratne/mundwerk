// Echte Kette: Erweiterung → echter Server (Whisper auf GPU + claude -p) → Eingabefeld.
// Voraussetzung: `python -m sprachdiktat` läuft auf 127.0.0.1:7731.
const { test, expect, launchWithExtension, FIXTURE_WAV, fs } = require("./fixtures");
const http = require("http");

const PAGE_HTML = `<!doctype html><html><body><textarea id="ta" rows="8" cols="80"></textarea></body></html>`;

test("@real Deutsche Aufnahme landet als englischer Text im textarea", async () => {
  test.setTimeout(120_000);
  expect(fs.existsSync(FIXTURE_WAV)).toBe(true);

  // Warten, bis Whisper geladen ist
  await expect
    .poll(
      async () => {
        try {
          const r = await fetch("http://127.0.0.1:7731/health");
          return (await r.json()).whisper;
        } catch (_) {
          return "down";
        }
      },
      { timeout: 90_000, intervals: [1000] },
    )
    .toBe("ready");

  const pageServer = http.createServer((_req, res) => {
    res.writeHead(200, { "Content-Type": "text/html" });
    res.end(PAGE_HTML);
  });
  await new Promise((r) => pageServer.listen(0, "127.0.0.1", r));
  const pageUrl = `http://127.0.0.1:${pageServer.address().port}/`;

  const { context, extensionId } = await launchWithExtension({ audioFile: FIXTURE_WAV });
  try {
    const panel = await context.newPage();
    await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
    const page = await context.newPage();
    await page.goto(pageUrl);
    await page.bringToFront();
    await page.locator("#ta").click();

    await page.keyboard.down("ControlLeft");
    await page.waitForTimeout(8500); // Fixture ist 7,1 s lang
    await page.keyboard.up("ControlLeft");

    await expect(page.locator("#ta")).not.toHaveValue("", { timeout: 60_000 });
    const value = await page.locator("#ta").inputValue();
    console.log("\nEINGEFÜGT:\n" + value);
    expect(value.toLowerCase()).toContain("deploy");
    expect(value.toLowerCase()).toContain("export");

    await expect(panel.locator("#reformulation")).not.toHaveText("");
    const reform = await panel.locator("#reformulation").textContent();
    console.log("KORREKTUR: " + reform);
    expect(reform.toLowerCase()).toContain("deployment");
    expect(reform.toLowerCase()).toContain("export");
    await expect(panel.locator("#error")).toBeHidden();

    // Sofort-Aussprachehinweis: der Server analysiert im Hintergrund (HuBERT, CPU), die Karte füllt sich.
    await expect(panel.locator("#pron")).toBeVisible();
    await expect(panel.locator("#pron-status")).not.toHaveText("Aussprache wird geprüft…", { timeout: 90_000 });
    const pron = await panel.locator("#pron-status").textContent();
    console.log("AUSSPRACHE: " + pron + " " + (await panel.locator("#pron-list").textContent()));
    expect(pron).toMatch(/Keine Auffälligkeiten|auffällige/);
  } finally {
    await context.close();
    pageServer.close();
  }
});
