// Gemeinsame Test-Infrastruktur: Chromium mit Erweiterung, Fake-Mikrofon, Fake-Server.
const { test: base, chromium, expect } = require("@playwright/test");
const http = require("http");
const path = require("path");
const fs = require("fs");

const EXT_DIR = path.resolve(__dirname, "..");
const FIXTURE_WAV = path.resolve(__dirname, "../../server/tests/fixtures/deployment_de.wav");

const PAGE_HTML = `<!doctype html><html><body>
<h1>Testseite</h1>
<textarea id="ta" rows="6" cols="60"></textarea>
<div id="ce" contenteditable="true" style="border:1px solid #888;min-height:60px;width:400px"></div>
<input id="in" type="text" />
<p id="plain">Kein Feld</p>
<iframe id="fr" style="width:400px;height:120px"></iframe>
<div id="hidden-ce" contenteditable="true" style="position:absolute;left:-9999px;top:-9999px;width:1px;height:1px"></div>
<script>
  const fr = document.getElementById("fr");
  fr.contentDocument.body.innerHTML = '<div id="ice" contenteditable="true" style="min-height:80px;border:1px solid #888">Rahmen</div>';
</script>
</body></html>`;

const FAKE_RESULT = {
  id: "20261111-120000-abc123",
  transcript: "Ich habe heute das Deployment getestet und zwei Fehler gefunden.",
  english_markdown: "I tested the deployment today and found **two bugs**:\n\n- **Login**: fails\n- **Export**: slow",
  english_html: "<p>I tested the deployment today and found <strong>two bugs</strong>:</p><ul><li><strong>Login</strong>: fails</li><li><strong>Export</strong>: slow</li></ul>",
  correction: {
    reformulation: "Ich habe heute das Deployment getestet und zwei Fehler gefunden.",
    note: "Man sagt „die Anmeldung“ statt „der Login“.",
    new_words: [{ word: "die Anmeldung", plural: "die Anmeldungen", meaning: "login", example: "Die **Anmeldung** schlägt fehl." }],
  },
  error_tags: ["artikel"],
};

const FAKE_PRON = {
  id: FAKE_RESULT.id,
  recognizer: "q1805/hubert_large-german-IPA-v2",
  phoneme_error_rate: 0.11,
  findings: [
    {
      word: "deployment",
      position: 4, // 5. Wort im Transkript: „Ich habe heute das Deployment …“
      start: 1.2,
      end: 1.8,
      hint: "Das »e« unbetont, wie in »bitte« klang wie »e« kurz, wie in »Bett«.",
      focus: { expected: "»e« unbetont, wie in »bitte«", heard: "»e« kurz, wie in »Bett«", phone: "ə" },
      tips: [],
      expected: "dɪplɔɪmənt",
      actual: "dɪplɔɪmɛnt",
      confidence: 1.0,
      phone_subs: [["ə", "ɛ"]],
      missing: [],
    },
  ],
  skipped: { foreign: ["login"], unrecognised: ["folks"] },
};

function startFakeServer() {
  const calls = [];
  let pronCalls = 0;
  const handle = { calls, pron: FAKE_PRON, today: [] };
  const server = http.createServer((req, res) => {
    const cors = {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Headers": "*",
      "Access-Control-Allow-Methods": "*",
    };
    if (req.method === "OPTIONS") {
      res.writeHead(204, cors);
      return res.end();
    }
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const body = Buffer.concat(chunks);
      calls.push({ method: req.method, url: req.url, body, headers: req.headers });
      const json = (code, obj) => {
        res.writeHead(code, { ...cors, "Content-Type": "application/json" });
        res.end(JSON.stringify(obj));
      };
      if (req.url === "/page") {
        res.writeHead(200, { "Content-Type": "text/html" });
        return res.end(PAGE_HTML);
      }
      if (req.url === "/health") return json(200, { status: "ok", whisper: "ready" });
      if (req.url === "/dictate") {
        const fieldKind = /name="field_kind"\r\n\r\n([^\r]*)/.exec(body.toString("latin1"))?.[1];
        return json(200, { ...FAKE_RESULT, _field_kind: fieldKind });
      }
      if (req.url === "/paste") return json(200, { status: "pasted" });
      if (req.url === "/journal/today") return json(200, { entries: handle.today });
      if (req.url === `/entries/${FAKE_RESULT.id}/words/4/mine.wav` || req.url === `/entries/${FAKE_RESULT.id}/words/4/reference.wav`) {
        res.writeHead(200, { ...cors, "Content-Type": "audio/wav" });
        return res.end(fs.readFileSync(FIXTURE_WAV));
      }
      if (req.url === `/entries/${FAKE_RESULT.id}/sentence/mine.wav` || req.url === `/entries/${FAKE_RESULT.id}/sentence/reference.wav`) {
        res.writeHead(200, { ...cors, "Content-Type": "audio/wav" });
        return res.end(fs.readFileSync(FIXTURE_WAV));
      }
      if (req.url === `/entries/${FAKE_RESULT.id}/melody`) {
        return json(200, { id: FAKE_RESULT.id, mine: { curve: [-2, -1, 0, null, 1, 2, 1, 0] }, reference: { curve: [-3, -1, 0, 2, 3, 1, 0, -1] },
          spot: { word: "Deployment", position: 3, from: 3, to: 5, mine: 1.0, reference: 3.0, text: "Bei »Deployment« geht die Stimme hoch; bei dir bleibt sie unten." } });
      }
      const pronMatch = /^\/entries\/([^/]+)\/pronunciation$/.exec(req.url);
      if (pronMatch && (pronMatch[1] === FAKE_RESULT.id || ["zweiter-eintrag", "dritter-eintrag"].includes(pronMatch[1]))) {
        // Erste Anfrage: Analyse läuft noch; danach das Ergebnis (wie der echte Server). fake.pron lässt sich pro Test setzen.
        pronCalls += 1;
        return pronCalls === 1 ? json(202, { status: "pending" }) : json(200, { ...handle.pron, id: pronMatch[1] });
      }
      json(404, { detail: "nicht gefunden" });
    });
  });
  return new Promise((resolve) =>
    server.listen(0, "127.0.0.1", () => resolve(Object.assign(handle, { server, port: server.address().port }))),
  );
}

async function launchWithExtension({ audioFile } = {}) {
  const args = [
    `--disable-extensions-except=${EXT_DIR}`,
    `--load-extension=${EXT_DIR}`,
    "--use-fake-device-for-media-stream",
    "--use-fake-ui-for-media-stream",
    "--autoplay-policy=no-user-gesture-required",
  ];
  if (audioFile) args.push(`--use-file-for-fake-audio-capture=${audioFile}%noloop`);
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium",
    headless: true,
    args,
  });
  let [sw] = context.serviceWorkers();
  if (!sw) sw = await context.waitForEvent("serviceworker");
  const extensionId = new URL(sw.url()).host;
  return { context, sw, extensionId };
}

const test = base.extend({
  fake: async ({}, use) => {
    const f = await startFakeServer();
    await use(f);
    f.server.close();
  },
  ext: async ({ fake }, use) => {
    const launched = await launchWithExtension();
    await launched.sw.evaluate((url) => chrome.storage.local.set({ serverUrl: url }), `http://127.0.0.1:${fake.port}`);
    await use({ ...launched, pageUrl: `http://127.0.0.1:${fake.port}/page` });
    await launched.context.close();
  },
});

async function dictate(page, holdMs = 700) {
  await page.keyboard.down("ControlLeft");
  await page.waitForTimeout(holdMs);
  await page.keyboard.up("ControlLeft");
}

module.exports = { test, expect, dictate, launchWithExtension, FAKE_RESULT, FAKE_PRON, FIXTURE_WAV, fs };
