// Echter Zwischenablage-Pfad: Seite tut so, als wäre sie docs.google.com → Erweiterung
// verlangt Fallback → Server legt HTML in die Zwischenablage und schickt Ctrl+V per xdotool.
// Braucht ein X-Display (Xvfb) und einen Server, der auf demselben DISPLAY läuft.
// Start über tests/run-xvfb.sh
//
// docs.google.com steht auf Chromes HSTS-Vorladeliste, http:// wird zu https:// hochgestuft.
// Deshalb wird die Testseite über HTTPS mit einem selbstsignierten Zertifikat ausgeliefert.
const { test, expect, FIXTURE_WAV, fs } = require("./fixtures");
const { chromium } = require("@playwright/test");
const https = require("https");
const os = require("os");
const path = require("path");
const { execSync } = require("child_process");

const EXT_DIR = path.resolve(__dirname, "..");
const PORT = process.env.MACHDAS_PORT || "7732";
const PAGE_HTML = `<!doctype html><html><head><title>Fake Google Docs</title></head><body><h1>Fake Google Docs</h1><textarea id="ta" rows="8" cols="80"></textarea></body></html>`;

function selfSignedCert() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "machdas-cert-"));
  const key = path.join(dir, "key.pem");
  const cert = path.join(dir, "cert.pem");
  execSync(
    `openssl req -x509 -newkey rsa:2048 -nodes -keyout ${key} -out ${cert} -days 2 -subj "/CN=docs.google.com" ` +
      `-addext "subjectAltName=DNS:docs.google.com" >/dev/null 2>&1`,
  );
  return { key: fs.readFileSync(key), cert: fs.readFileSync(cert) };
}

test("@xvfb docs.google.com-Seite: Text kommt per xdotool-Ctrl+V an, Zwischenablage wird wiederhergestellt", async () => {
  test.setTimeout(150_000);
  test.skip(!process.env.DISPLAY, "braucht DISPLAY (Xvfb)");

  await expect
    .poll(
      async () => {
        try {
          return (await (await fetch(`http://127.0.0.1:${PORT}/health`)).json()).whisper;
        } catch (_) {
          return "down";
        }
      },
      { timeout: 90_000, intervals: [1000] },
    )
    .toBe("ready");

  const pageServer = https.createServer(selfSignedCert(), (_req, res) => {
    res.writeHead(200, { "Content-Type": "text/html" });
    res.end(PAGE_HTML);
  });
  await new Promise((r) => pageServer.listen(0, "127.0.0.1", r));
  const pagePort = pageServer.address().port;

  const context = await chromium.launchPersistentContext("", {
    channel: "chromium",
    headless: false,
    ignoreHTTPSErrors: true,
    args: [
      `--disable-extensions-except=${EXT_DIR}`,
      `--load-extension=${EXT_DIR}`,
      "--use-fake-device-for-media-stream",
      "--use-fake-ui-for-media-stream",
      `--use-file-for-fake-audio-capture=${FIXTURE_WAV}%noloop`,
      `--host-resolver-rules=MAP docs.google.com 127.0.0.1:${pagePort}`,
      "--window-size=900,700",
    ],
  });
  try {
    let [sw] = context.serviceWorkers();
    if (!sw) sw = await context.waitForEvent("serviceworker");
    await sw.evaluate((url) => chrome.storage.local.set({ serverUrl: url }), `http://127.0.0.1:${PORT}`);

    // Alte Zwischenablage setzen, um die Wiederherstellung zu prüfen.
    // xclip -i bleibt im Hintergrund; Ausgaben umleiten, sonst wartet execSync ewig.
    execSync("printf 'ALTER INHALT' | xclip -selection clipboard -i >/dev/null 2>&1");
    expect(execSync("xclip -selection clipboard -o").toString()).toBe("ALTER INHALT");

    const page = await context.newPage();
    await page.goto("https://docs.google.com/document/d/test");
    await page.bringToFront();
    await page.locator("#ta").click();
    // Ohne Fenstermanager setzt niemand den X-Fokus; xdotool-Tasten gehen sonst ins Leere.
    await expect(page).toHaveTitle(/Fake Google Docs/);
    const findWin = () => {
      for (const q of ['--name "Fake Google Docs"', '--name "Chrome"', "--class chrom"]) {
        try {
          const out = execSync(`xdotool search --onlyvisible ${q} | head -1`, { timeout: 5000 }).toString().trim();
          if (out) return out;
        } catch (_) {}
      }
      return "";
    };
    let wid = "";
    for (let i = 0; i < 20 && !wid; i++) {
      wid = findWin();
      if (!wid) await page.waitForTimeout(500);
    }
    expect(wid).not.toBe("");
    execSync(`xdotool windowactivate --sync ${wid} || xdotool windowfocus --sync ${wid}`, { timeout: 10000 });
    await page.locator("#ta").click();
    await page.keyboard.down("ControlRight");
    await page.waitForTimeout(8500);
    await page.keyboard.up("ControlRight");

    await expect(page.locator("#ta")).not.toHaveValue("", { timeout: 60_000 });
    const value = await page.locator("#ta").inputValue();
    console.log("\nPER CTRL+V EINGEFÜGT:\n" + value);
    expect(value.toLowerCase()).toContain("deploy");

    await expect
      .poll(() => execSync("xclip -selection clipboard -o").toString(), { timeout: 5000 })
      .toBe("ALTER INHALT");
  } finally {
    await context.close();
    pageServer.close();
  }
});
