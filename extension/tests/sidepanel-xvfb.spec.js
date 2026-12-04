// Echte X-Tastendrücke (xdotool) statt CDP: Nur so zeigt sich, was die automatisch geöffnete
// Seitenleiste mit dem Tastatur-Fokus macht. Braucht DISPLAY (Xvfb) und einen Server auf
// MACHDAS_PORT (Start über tests/run-xvfb.sh).
const { test, expect, FIXTURE_WAV } = require("./fixtures");
const { chromium } = require("@playwright/test");
const http = require("http");
const path = require("path");
const { execSync } = require("child_process");

const EXT_DIR = path.resolve(__dirname, "..");
const PORT = process.env.MACHDAS_PORT || "7732";
const PAGE_HTML = `<!doctype html><title>T</title><h1>Testseite</h1><textarea id="ta" rows="6" cols="60"></textarea>`;

test("@xvfb Seitenleiste öffnet sich nach dem Diktat, Diktat klappt danach auch mit Fokus in der Leiste", async () => {
  test.setTimeout(150_000);
  test.skip(!process.env.DISPLAY, "braucht DISPLAY (Xvfb)");
  await expect
    .poll(async () => { try { return (await (await fetch(`http://127.0.0.1:${PORT}/health`)).json()).whisper; } catch (_) { return "down"; } }, { timeout: 90_000, intervals: [1000] })
    .toBe("ready");

  const pageServer = http.createServer((_req, res) => { res.writeHead(200, { "Content-Type": "text/html" }); res.end(PAGE_HTML); });
  await new Promise((r) => pageServer.listen(0, "127.0.0.1", r));
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium",
    headless: false,
    viewport: null, // echte Fenstergröße, sonst bleibt innerWidth emuliert konstant
    args: [
      `--disable-extensions-except=${EXT_DIR}`, `--load-extension=${EXT_DIR}`,
      "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", `--use-file-for-fake-audio-capture=${FIXTURE_WAV}`,
      "--window-size=1280,800", "--window-position=0,0",
    ],
  });
  try {
    let [sw] = context.serviceWorkers();
    if (!sw) sw = await context.waitForEvent("serviceworker");
    await sw.evaluate((u) => chrome.storage.local.set({ serverUrl: u }), `http://127.0.0.1:${PORT}`);
    const page = await context.newPage();
    await page.goto(`http://127.0.0.1:${pageServer.address().port}/`);
    await page.waitForTimeout(1000);
    await page.locator("#ta").click();
    const widthBefore = await page.evaluate(() => window.innerWidth);

    const holdCtrl = async (ms) => { execSync("xdotool keydown Control_L"); await page.waitForTimeout(ms); execSync("xdotool keyup Control_L"); };
    await holdCtrl(3000);
    await expect.poll(() => page.evaluate(() => document.getElementById("ta").value), { timeout: 30_000 }).toMatch(/deployment/i);
    // Offene Seitenleiste macht die Seite schmaler.
    await expect.poll(() => page.evaluate(() => window.innerWidth), { timeout: 5_000 }).toBeLessThan(widthBefore - 200);

    // Jetzt liegt der Fokus in der Leiste: zweites Diktat ohne Klick muss trotzdem einfügen.
    const len1 = (await page.evaluate(() => document.getElementById("ta").value)).length;
    await holdCtrl(3000);
    await expect.poll(() => page.evaluate(() => document.getElementById("ta").value.length), { timeout: 30_000 }).toBeGreaterThan(len1);
  } finally {
    await context.close();
    pageServer.close();
  }
});
