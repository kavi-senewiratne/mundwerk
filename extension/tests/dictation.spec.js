const { test, expect, dictate, FAKE_RESULT } = require("./fixtures");

test("Diktat in ein textarea fügt Markdown ein", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#ta").click();
  await dictate(page);

  await expect(page.locator("#ta")).toHaveValue(FAKE_RESULT.english_markdown, { timeout: 15_000 });

  const dictateCall = fake.calls.find((c) => c.url === "/dictate");
  expect(dictateCall).toBeTruthy();
  const body = dictateCall.body.toString("latin1");
  expect(body).toContain('name="field_kind"\r\n\r\ntextarea');
  expect(body).toContain("RIFF"); // echtes WAV vom Fake-Mikrofon
  expect(dictateCall.body.length).toBeGreaterThan(44 + 16000 * 2 * 0.3); // > 0,3 s Audio
  expect(fake.calls.some((c) => c.url === "/paste")).toBe(false);
});

test("Diktat in contenteditable fügt HTML mit Fettdruck ein", async ({ ext }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#ce").click();
  await dictate(page);

  await expect(page.locator("#ce strong").first()).toHaveText("two bugs", { timeout: 15_000 });
  await expect(page.locator("#ce li")).toHaveCount(2);
});

test("Einzeiliges input bekommt den Text ohne Zeilenumbrüche", async ({ ext }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#in").click();
  await dictate(page);

  await expect(page.locator("#in")).not.toHaveValue("", { timeout: 15_000 });
  const v = await page.locator("#in").inputValue();
  expect(v).not.toContain("\n");
  expect(v).toContain("I tested the deployment");
});

test("Ohne fokussiertes Feld wird der Server-Fallback (Zwischenablage) benutzt", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#plain").click();
  await dictate(page);

  await expect.poll(() => fake.calls.some((c) => c.url === "/paste"), { timeout: 15_000 }).toBe(true);
  const pasteCall = fake.calls.find((c) => c.url === "/paste");
  const body = JSON.parse(pasteCall.body.toString());
  expect(body.html).toContain("<strong>two bugs</strong>");
  expect(body.text).toContain("**two bugs**");
  await expect(page.locator("#ta")).toHaveValue("");
});

test("Kurzer Tastendruck (< 300 ms) löst kein Diktat aus", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#ta").click();
  await dictate(page, 100);
  await page.waitForTimeout(1500);
  expect(fake.calls.some((c) => c.url === "/dictate")).toBe(false);
  await expect(page.locator("#ta")).toHaveValue("");
});

test("Seitenleiste zeigt Korrektur, Notiz, neue Wörter und Übersetzung", async ({ ext }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  await expect(panel.locator("#server-text")).toHaveText("bereit", { timeout: 10_000 });

  await page.bringToFront();
  await page.locator("#ta").click();
  await dictate(page);
  await expect(page.locator("#ta")).not.toHaveValue("", { timeout: 15_000 });

  await expect(panel.locator("#reformulation")).toHaveText(FAKE_RESULT.correction.reformulation);
  await expect(panel.locator("#note")).toContainText("Anmeldung");
  await expect(panel.locator("#new-words-list li")).toHaveText(["die Anmeldung, die Anmeldungen: login"]);
  await expect(panel.locator("#english strong").first()).toHaveText("two bugs");
  await expect(panel.locator("#rec")).toBeHidden();

  await panel.locator('button[data-tab="history"]').click();
  await expect(panel.locator(".hist")).toHaveCount(1);

  await panel.locator('button[data-tab="today"]').click();
  await expect(panel.locator("#today-stats")).toContainText("1 Diktate");
  await expect(panel.locator("#today-stats")).toContainText("artikel: 1×");
});

test("Seitenleiste zeigt Aussprache-Hinweise, sobald der Server sie hat", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  await page.bringToFront();
  await page.locator("#ta").click();
  await dictate(page);
  await expect(page.locator("#ta")).not.toHaveValue("", { timeout: 15_000 });

  // Erst „wird geprüft“ (Server antwortet 202), dann nach dem nächsten Nachfragen der Befund.
  await expect(panel.locator("#pron")).toBeVisible();
  await expect(panel.locator("#pron-status")).toHaveText("Aussprache wird geprüft…");
  await expect(panel.locator("#pron-list li")).toHaveCount(1, { timeout: 10_000 });
  await expect(panel.locator("#pron-list li")).toContainText("nachrichten");
  await expect(panel.locator("#pron-list li .hint")).toContainText("Das »ch« (wie in »ach«) klang wie »k«");
  await expect(panel.locator("#pron-list li .tip")).toHaveCount(2);
  await expect(panel.locator("#pron-list li .tip").first()).toContainText("Tipp: Für »ch« wie in »ach«");
  // Lautschrift ist eingeklappt und erst nach Klick sichtbar
  await expect(panel.locator("#pron-list li .ipa span")).toBeHidden();
  await panel.locator("#pron-list li .ipa summary").click();
  await expect(panel.locator("#pron-list li .ipa span")).toHaveText("erwartet /naxrɪçtən/, gehört /nakɾɪstən/");
  await expect(panel.locator("#pron-status")).toHaveText("Ein auffälliges Wort:");
  expect(fake.calls.filter((c) => c.url.endsWith("/pronunciation")).length).toBeGreaterThanOrEqual(2);
});

test("Seitenleiste blendet die Aussprache-Karte aus, wenn der Server keine Analyse hat", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  // Zustand mit unbekannter Eintrags-ID nachstellen (z. B. Analyse abgeschaltet): Server antwortet 404.
  await ext.sw.evaluate(() => chrome.storage.local.set({ state: { phase: "idle", last: { id: "unbekannt-123", transcript: "x", correction: { reformulation: "x" }, english_html: "<p>x</p>", inserted: true } } }));
  await expect(panel.locator("#reformulation")).toHaveText("x");
  await expect(panel.locator("#pron")).toBeHidden({ timeout: 5000 });
});

test("Seitenleiste zeigt Aufnahme-Anzeige während die Taste gehalten wird", async ({ ext }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  await page.bringToFront();
  await page.locator("#ta").click();
  await page.keyboard.down("ControlLeft");
  await expect(panel.locator("#rec")).toBeVisible({ timeout: 5000 });
  await page.waitForTimeout(500);
  await page.keyboard.up("ControlLeft");
  await expect(panel.locator("#rec")).toBeHidden({ timeout: 5000 });
});

test("Server nicht erreichbar: Fehler in der Seitenleiste, nichts eingefügt", async ({ ext, fake }) => {
  await ext.sw.evaluate(() => chrome.storage.local.set({ serverUrl: "http://127.0.0.1:1" }));
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  await page.bringToFront();
  await page.locator("#ta").click();
  await dictate(page);
  await expect(panel.locator("#error")).toContainText("Server", { timeout: 15_000 });
  await expect(page.locator("#ta")).toHaveValue("");
});


test("Andere Taste während des Haltens bricht das Diktat ab (Tastenkürzel)", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#ta").click();
  await page.keyboard.down("ControlLeft");
  await page.waitForTimeout(400);
  await page.keyboard.press("KeyA");
  await page.waitForTimeout(400);
  await page.keyboard.up("ControlLeft");
  await page.waitForTimeout(1500);
  expect(fake.calls.some((c) => c.url === "/dictate")).toBe(false);
  await expect(page.locator("#ta")).toHaveValue(""); // Strg+A = alles markieren, kein Diktat
});

test("Strg+Klick während des Haltens bricht das Diktat ab", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#ta").click();
  await page.keyboard.down("ControlLeft");
  await page.waitForTimeout(400);
  await page.locator("#plain").click();
  await page.waitForTimeout(400);
  await page.keyboard.up("ControlLeft");
  await page.waitForTimeout(1500);
  expect(fake.calls.some((c) => c.url === "/dictate")).toBe(false);
});

test("Taste lässt sich in der Seitenleiste umstellen", async ({ ext }) => {
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  await panel.locator("#ptt-select").selectOption("ControlRight");
  await expect(panel.locator("#ptt-label")).toHaveText("rechte Strg");
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.bringToFront();
  await page.locator("#ta").click();
  await page.keyboard.down("ControlRight");
  await page.waitForTimeout(700);
  await page.keyboard.up("ControlRight");
  await expect(page.locator("#ta")).not.toHaveValue("", { timeout: 15_000 });
});


test("Feld in einem about:blank-Rahmen (wie Google Docs) wird bedient, App kommt vom obersten Fenster", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  const ice = page.frameLocator("#fr").locator("#ice");
  await ice.click();
  await dictate(page);
  await expect(ice.locator("strong").first()).toHaveText("two bugs", { timeout: 15_000 });
  const body = fake.calls.find((c) => c.url === "/dictate").body.toString("latin1");
  expect(body).toContain('name="app"\r\n\r\n127.0.0.1');
});

test("Unsichtbares Feld zählt als kein Feld: Zwischenablage-Fallback", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.evaluate(() => document.getElementById("hidden-ce").focus());
  await dictate(page);
  await expect.poll(() => fake.calls.some((c) => c.url === "/paste"), { timeout: 15_000 }).toBe(true);
  const body = fake.calls.find((c) => c.url === "/dictate").body.toString("latin1");
  expect(body).toContain('name="field_kind"\r\n\r\nnone');
});


test("Erneute Injektion (wie nach Neuladen) führt nicht zu doppelten Diktaten", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  // Zweite Injektion in denselben Tab, wie es background.js nach einem Neuladen tut
  await ext.sw.evaluate(async () => {
    const [tab] = await chrome.tabs.query({ url: "http://127.0.0.1:*/page" });
    await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, files: ["content.js"] });
  });
  await page.locator("#ta").click();
  await dictate(page);
  await expect(page.locator("#ta")).toHaveValue(FAKE_RESULT.english_markdown, { timeout: 15_000 });
  await page.waitForTimeout(1000);
  expect(fake.calls.filter((c) => c.url === "/dictate")).toHaveLength(1);
});


test("Verwaistes altes Skript (nach Neuladen) wird vom neuen abgelöst", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  // Altes Skript nachstellen: Markierung gesetzt, Verbindung zur Erweiterung tot,
  // und ein Hörer, der bei jeder Taste scheitern würde.
  await ext.sw.evaluate(async () => {
    const [tab] = await chrome.tabs.query({ url: "http://127.0.0.1:*/page" });
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => {
        window.__machDasLoaded = true;
        window.__machDasAlive = () => false;
        window.__machDasToken = "alt";
        window.__altAufrufe = 0;
        window.addEventListener("keydown", () => { window.__altAufrufe++; }, true);
      },
    });
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
  });
  await page.locator("#ta").click();
  await dictate(page);
  await expect(page.locator("#ta")).toHaveValue(FAKE_RESULT.english_markdown, { timeout: 15_000 });
  await page.waitForTimeout(1000);
  expect(fake.calls.filter((c) => c.url === "/dictate")).toHaveLength(1);
});
