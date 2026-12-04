const { test, expect, dictate, FAKE_RESULT, FAKE_PRON } = require("./fixtures");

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

test("Seitenleiste zeigt Korrektur, Notiz, neue Wörter und „Heute gelernt“; Englisch und Reiter „Heute“ gibt es nicht mehr", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  await expect(panel.locator("#server-text")).toHaveText("bereit", { timeout: 10_000 });
  await expect(panel.locator("#today")).toBeHidden(); // noch nichts gelernt heute
  const earlier = { ...FAKE_RESULT, id: "frueher", timestamp: new Date().toISOString(),
    correction: { ...FAKE_RESULT.correction, new_words: [{ word: "die Besprechung", plural: "die Besprechungen", meaning: "meeting" }] } };
  // Nach dem Diktat liefert das Tagebuch den neuen Eintrag zuerst (wie der echte Server), das doppelte Wort nur einmal.
  fake.today = [{ ...FAKE_RESULT, timestamp: new Date().toISOString() }, earlier, { ...earlier, id: "doppelt" }];
  await expect(panel.locator("header .name")).toHaveText("Mundwerk");

  await page.bringToFront();
  await page.locator("#ta").click();
  await dictate(page);
  await expect(page.locator("#ta")).not.toHaveValue("", { timeout: 15_000 });

  await expect(panel.locator("#reformulation")).toHaveText(FAKE_RESULT.correction.reformulation);
  await expect(panel.locator("#note")).toContainText("Anmeldung");
  await expect(panel.locator("#new-words-list li")).toHaveText(["die Anmeldung, die Anmeldungen – login"]);
  await expect(panel.locator("#new-words-list li b")).toHaveText("die Anmeldung");
  await expect(panel.locator("#rec")).toBeHidden();
  // Nutzerwunsch 2026-12-04: kein englischer Text, kein Reiter „Heute“ in der Leiste.
  await expect(panel.locator("#english, #copy-btn, #today-stats, button[data-tab='today']")).toHaveCount(0);
  await expect(panel.locator(".tabs button")).toHaveText(["Jetzt", "Verlauf"]);
  expect(await panel.locator("body").innerText()).not.toContain("two bugs");

  // „Heute gelernt“ (Mockup §02 A, 2026-12-04): alle neuen Wörter des Tages, neueste oben, ohne Uhrzeit; leer = keine Karte.
  await expect(panel.locator("#today")).toBeVisible();
  await expect(panel.locator("#today-count")).toHaveText("2 Wörter");
  await expect(panel.locator("#today-list .vrow > b")).toHaveText(["die Anmeldung", "die Besprechung"]);
  await expect(panel.locator("#today-list .vrow .m")).toHaveText(["die Anmeldungen · login", "die Besprechungen · meeting"]);
  // Beispielsatz (§04 A, 4.12.): dein Satz aus der Umformulierung, das Wort fett; ohne Feld keine Zeile.
  await expect(panel.locator("#today-list .vrow .ex")).toHaveCount(1);
  await expect(panel.locator("#today-list .vrow .ex")).toHaveText("Die Anmeldung schlägt fehl.");
  await expect(panel.locator("#today-list .vrow .ex b")).toHaveText("Anmeldung");
  expect(await panel.locator("#today").innerText()).not.toMatch(/\d\d:\d\d/);

  await panel.locator('button[data-tab="history"]').click();
  await expect(panel.locator(".hist")).toHaveCount(1);
  await expect(panel.locator(".hist .de")).toHaveText(FAKE_RESULT.correction.reformulation);
  expect(await panel.locator("#history").innerText()).not.toContain("deployment today");
});

test("Aussprache: auffällige Wörter sind im Satz markiert, Klick öffnet „Du“ und „Richtig“ zum Anhören", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  await page.bringToFront();
  await page.locator("#ta").click();
  await dictate(page);
  await expect(page.locator("#ta")).not.toHaveValue("", { timeout: 15_000 });

  // Erst „wird geprüft“ (Server antwortet 202), dann nach dem nächsten Nachfragen der Satz mit Markierung.
  await expect(panel.locator("#pron")).toBeVisible();
  await expect(panel.locator("#pron-status")).toHaveText("Aussprache wird geprüft…");
  await expect(panel.locator("#pron-sentence mark")).toHaveCount(1, { timeout: 10_000 });
  await expect(panel.locator("#pron-sentence mark")).toHaveText("Deployment"); // Schreibweise aus dem Transkript
  await expect(panel.locator("#pron-sentence")).toHaveText(FAKE_RESULT.transcript);
  await expect(panel.locator("#pron-status")).toBeHidden();
  await expect(panel.locator("#pron-pop")).toBeHidden();
  expect(fake.calls.filter((c) => c.url.endsWith("/pronunciation")).length).toBeGreaterThanOrEqual(2);

  // Klick aufs Wort: Aufklapper mit dem Wort und zwei Knöpfen, Markierung „an“.
  await panel.locator("#pron-sentence mark").click();
  await expect(panel.locator("#pron-pop")).toBeVisible();
  await expect(panel.locator("#pron-word")).toHaveText("Deployment");
  await expect(panel.locator("#pron-sentence mark")).toHaveClass(/on/);
  await expect(panel.locator("#play-mine")).toHaveText("Du");
  await expect(panel.locator("#play-ref")).toHaveText("Richtig");
  // Variante C (4.12.): unter jedem Knopf der Laut, der dort zu hören ist.
  await expect(panel.locator("#sub-mine")).toHaveText("»e« kurz, wie in »Bett«");
  await expect(panel.locator("#sub-ref")).toHaveText("»e« unbetont, wie in »bitte«");
  // Gestaltung wie das Mockup: Aufklapper ohne Rahmen und Schatten, Knöpfe mit Navy-Rand.
  const styles = await panel.evaluate(() => ({
    popShadow: getComputedStyle(document.getElementById("pron-pop")).boxShadow,
    popBorder: getComputedStyle(document.getElementById("pron-pop")).borderStyle,
    cardShadow: getComputedStyle(document.querySelector("#pron")).boxShadow,
    btnBorder: getComputedStyle(document.getElementById("play-ref")).borderColor,
  }));
  expect(styles.popShadow).toBe("none");
  expect(styles.popBorder).toBe("none");
  expect(styles.cardShadow).toContain("3px 3px 0px");
  // Karten stehen mit Luft untereinander (Vorfall 2026-12-04: #last hatte keinen Abstand, Karten klebten aneinander).
  const gap = await panel.evaluate(() => document.getElementById("pron").getBoundingClientRect().top - document.querySelector("#last .card").getBoundingClientRect().bottom);
  expect(gap).toBeGreaterThanOrEqual(12);
  expect(styles.btnBorder).toBe("rgb(38, 38, 79)");

  // „Du“ holt den Ausschnitt der eigenen Aufnahme vom Server; der Knopf zeigt das Abspielen (aria-busy) und kehrt zurück.
  await panel.locator("#play-mine").click();
  await expect.poll(() => fake.calls.some((c) => c.url === `/entries/${FAKE_RESULT.id}/words/4/mine.wav`), { timeout: 5000 }).toBe(true);
  await expect(panel.locator("#play-mine")).toHaveAttribute("aria-busy", "false", { timeout: 15_000 });
  await expect(panel.locator("#play-mine")).toBeVisible();
  await panel.locator("#play-ref").click();
  await expect.poll(() => fake.calls.some((c) => c.url === `/entries/${FAKE_RESULT.id}/words/4/reference.wav`), { timeout: 5000 }).toBe(true);

  // Satzmelodie (Nr. 20): zwei Kurven unter dem Satz (Richtig gold, Du navy) und „Du“ / „Richtig“ für den ganzen Satz.
  await expect(panel.locator("#melody")).toBeVisible();
  expect((await panel.locator("#melody-mine").getAttribute("points")).split(" ")).toHaveLength(7); // ein null-Punkt fehlt
  expect((await panel.locator("#melody-ref").getAttribute("points")).split(" ")).toHaveLength(8);
  const strokes = await panel.evaluate(() => ({
    ref: getComputedStyle(document.getElementById("melody-ref")).stroke,
    mine: getComputedStyle(document.getElementById("melody-mine")).stroke,
    shadow: getComputedStyle(document.getElementById("melody")).boxShadow,
  }));
  expect(strokes.ref).toBe("rgb(233, 169, 46)");
  expect(strokes.mine).toBe("rgb(38, 38, 79)");
  expect(strokes.shadow).toBe("none");
  // Nr. 21 (Variante C): die Stelle mit dem größten Unterschied als Gold-Fläche, das Wort im Satz fett.
  const spot = await panel.evaluate(() => {
    const r = document.getElementById("melody-spot");
    return { x: r.getAttribute("x"), w: r.getAttribute("width"), hidden: r.hidden, fill: getComputedStyle(r).fill };
  });
  expect(spot.hidden).toBe(false);
  expect(Number(spot.x)).toBeCloseTo((3 / 7) * 120, 3);
  expect(Number(spot.w)).toBeCloseTo((2 / 7) * 120, 3);
  expect(spot.fill).toBe("rgb(251, 240, 210)");
  await expect(panel.locator("#melody-where")).toHaveText("Bei »Deployment« geht die Stimme hoch; bei dir bleibt sie unten.");
  await expect(panel.locator("#melody-where > b")).toHaveText("»Deployment«");
  await panel.locator("#say-ref").click();
  await expect.poll(() => fake.calls.some((c) => c.url === `/entries/${FAKE_RESULT.id}/sentence/reference.wav`), { timeout: 5000 }).toBe(true);
  await expect(panel.locator("#say-ref")).toHaveAttribute("aria-busy", "false", { timeout: 15_000 });
  await panel.locator("#say-mine").click();
  await expect.poll(() => fake.calls.some((c) => c.url === `/entries/${FAKE_RESULT.id}/sentence/mine.wav`), { timeout: 5000 }).toBe(true);
  await expect(panel.locator("#pron-pop")).toBeVisible(); // Satz-Knöpfe schließen den Wort-Aufklapper nicht

  // Escape schließt den Aufklapper.
  await panel.keyboard.press("Escape");
  await expect(panel.locator("#pron-pop")).toBeHidden();
  await expect(panel.locator("#pron-sentence mark")).not.toHaveClass(/on/);
  // Klick außerhalb ebenso.
  await panel.locator("#pron-sentence mark").click();
  await expect(panel.locator("#pron-pop")).toBeVisible();
  await panel.locator("#reformulation").click();
  await expect(panel.locator("#pron-pop")).toBeHidden();
});

test("Aussprache: ohne Wortzeiten gibt es keinen „Du“-Knopf; ohne Befunde steht „Keine Auffälligkeiten“", async ({ ext, fake }) => {
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  fake.pron = { ...FAKE_PRON, findings: [{ ...FAKE_PRON.findings[0], start: null, end: null }] };
  await ext.sw.evaluate((last) => chrome.storage.local.set({ state: { phase: "idle", last } }), { ...FAKE_RESULT, inserted: true });
  await expect(panel.locator("#pron-sentence mark")).toHaveCount(1, { timeout: 10_000 });
  await panel.locator("#pron-sentence mark").click();
  await expect(panel.locator("#play-mine")).toBeHidden();
  await expect(panel.locator("#sub-mine")).toBeHidden(); // die ganze Spalte „Du“ fehlt, nicht nur der Knopf
  await expect(panel.locator("#play-ref")).toBeVisible();
  await expect(panel.locator("#sub-ref")).toHaveText("»e« unbetont, wie in »bitte«");

  // Fehlender Laut: unter „Du“ steht „nicht zu hören“.
  fake.pron = { ...FAKE_PRON, findings: [{ ...FAKE_PRON.findings[0], focus: { expected: "»i« kurz, wie in »bitte«", heard: null, phone: "ɪ" } }] };
  await ext.sw.evaluate((last) => chrome.storage.local.set({ state: { phase: "idle", last } }), { ...FAKE_RESULT, id: "zweiter-eintrag", inserted: true });
  await expect(panel.locator("#pron-sentence mark")).toHaveCount(1, { timeout: 10_000 });
  await panel.locator("#pron-sentence mark").click();
  await expect(panel.locator("#sub-mine")).toHaveText("nicht zu hören");
  await expect(panel.locator("#sub-ref")).toHaveText("»i« kurz, wie in »bitte«");

  fake.pron = { ...FAKE_PRON, findings: [] };
  await ext.sw.evaluate((last) => chrome.storage.local.set({ state: { phase: "idle", last } }), { ...FAKE_RESULT, id: "dritter-eintrag", inserted: true });
  await expect(panel.locator("#pron-status")).toHaveText("Keine Auffälligkeiten.", { timeout: 10_000 });
  await expect(panel.locator("#pron-sentence mark")).toHaveCount(0);
  await expect(panel.locator("#pron-pop")).toBeHidden();
});

test("Ohne Melodie-Daten (keine Stimme) bleibt die Melodie-Fläche weg", async ({ ext, fake }) => {
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  await ext.sw.evaluate((last) => chrome.storage.local.set({ state: { phase: "idle", last } }), { ...FAKE_RESULT, id: "zweiter-eintrag", inserted: true });
  await expect(panel.locator("#pron-sentence mark")).toHaveCount(1, { timeout: 10_000 });
  await panel.waitForTimeout(500);
  await expect(panel.locator("#melody")).toBeHidden(); // Fake-Server kennt /melody nur für den ersten Eintrag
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
  // Altes Skript nachstellen, wie Chrome 153 es hinterlässt: Markierung gesetzt, es hält sich
  // selbst noch für lebendig (chrome.runtime.id existiert weiter), aber seine Verbindung zur
  // Erweiterung ist tot. Das neue Skript muss trotzdem übernehmen.
  await ext.sw.evaluate(async () => {
    const [tab] = await chrome.tabs.query({ url: "http://127.0.0.1:*/page" });
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => {
        window.__machDasLoaded = true;
        window.__machDasAlive = () => true;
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

test("Seitenleiste öffnet sich beim Diktat von selbst, Einfügen klappt trotzdem", async ({ ext }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#ta").click();
  await dictate(page);
  await expect(page.locator("#ta")).toHaveValue(FAKE_RESULT.english_markdown, { timeout: 15_000 });
  // Headless zeigt die Seitenleiste nicht als Seite; background.js protokolliert das Ergebnis
  // von chrome.sidePanel.open() in storage.session (ok oder Fehlertext, z. B. fehlende Geste).
  const [sw] = ext.context.serviceWorkers();
  await expect
    .poll(() => sw.evaluate(() => chrome.storage.session.get("sidePanelOpen").then((r) => r.sidePanelOpen)), {
      timeout: 5_000,
    })
    .toEqual(expect.objectContaining({ ok: true }));
});

test("Diktier-Taste wirkt auch, wenn die Seitenleiste den Fokus hat", async ({ ext }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#ta").click();
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  await page.bringToFront(); // im Test ist die Leiste ein Tab; aktiv muss die Seite sein
  await panel.keyboard.down("ControlLeft");
  await panel.waitForTimeout(700);
  await panel.keyboard.up("ControlLeft");
  await expect(page.locator("#ta")).toHaveValue(FAKE_RESULT.english_markdown, { timeout: 15_000 });
});

test("Kurzer Tastendruck in der Seitenleiste löst kein Diktat aus", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#ta").click();
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  await panel.keyboard.down("ControlLeft");
  await panel.waitForTimeout(100);
  await panel.keyboard.up("ControlLeft");
  await page.waitForTimeout(1500);
  expect(fake.calls.some((c) => c.url === "/dictate")).toBe(false);
  await expect(page.locator("#ta")).toHaveValue("");
});

test("Seitenleiste: Schrift bleibt groß trotz Chromes injiziertem body { font-size: 75% }", async ({ ext }) => {
  const panel = await ext.context.newPage();
  await panel.goto(`chrome-extension://${ext.extensionId}/sidepanel.html`);
  const sizes = await panel.evaluate(() => ({
    body: getComputedStyle(document.body).fontSize,
    hint: getComputedStyle(document.querySelector(".small")).fontSize,
    h3: getComputedStyle(document.querySelector(".card h3")).fontSize,
    sentence: getComputedStyle(document.getElementById("pron-sentence")).fontSize,
    bodyFont: getComputedStyle(document.body).fontFamily,
    nameFont: getComputedStyle(document.querySelector("header .name")).fontFamily,
  }));
  expect(sizes).toEqual({ body: "16px", hint: "14px", h3: "16px", sentence: "17px", bodyFont: expect.stringContaining("Inter"), nameFont: expect.stringContaining("Baloo 2") });
});

// Vorfall 2026-12-03: Strg + andere Taste nach 19–92 ms. Der Abbruch erreichte das Offscreen-Dokument,
// bevor getUserMedia fertig war, lief ins Leere (recording war noch false) – und die Aufnahme sammelte
// 16 Stunden lang Audio, bis der nächste Stopp mit „Array buffer allocation failed“ scheiterte.
const offscreenStatus = (ext) =>
  ext.sw.evaluate(() =>
    chrome.runtime.sendMessage({ target: "offscreen", type: "status" }).catch(() => ({ recording: false, noDocument: true })),
  );

test("Abbruch direkt nach dem Tastendruck lässt das Mikrofon nicht weiterlaufen", async ({ ext, fake }) => {
  const page = await ext.context.newPage();
  await page.goto(ext.pageUrl);
  await page.locator("#ta").click();
  // Offscreen-Dokument noch nicht da: der Abbruch kommt, während es gerade entsteht.
  await page.keyboard.down("ControlLeft");
  await page.keyboard.press("KeyA");
  await page.keyboard.up("ControlLeft");
  await page.waitForTimeout(1500);
  expect((await offscreenStatus(ext)).recording).toBe(false);
  expect(fake.calls.some((c) => c.url === "/dictate")).toBe(false);

  // Danach ein echtes Diktat: nur die gehaltene Zeit wird gesendet, kein angesammeltes Audio.
  await dictate(page, 700);
  await expect(page.locator("#ta")).toHaveValue(FAKE_RESULT.english_markdown, { timeout: 15_000 });
  const call = fake.calls.find((c) => c.url === "/dictate");
  expect(call.body.length).toBeLessThan(44 + 16000 * 2 * 3); // < 3 s Audio
});

test("Offscreen: Abbruch, der während des Mikrofon-Starts eintrifft, beendet die Aufnahme trotzdem", async ({ ext }) => {
  // offscreen.html als Tab laden (gleicher Code wie das Offscreen-Dokument) und Start + Abbruch
  // Schlag auf Schlag schicken: der Abbruch muss das Starten abwarten und dann wirklich stoppen.
  const off = await ext.context.newPage();
  await off.goto(`chrome-extension://${ext.extensionId}/offscreen.html`);
  const result = await ext.sw.evaluate(async () => {
    const send = (type) => chrome.runtime.sendMessage({ target: "offscreen", type });
    const started = send("start-recording");
    const cancelled = send("cancel-recording");
    await Promise.all([started, cancelled]);
    await new Promise((r) => setTimeout(r, 500));
    return send("status");
  });
  expect(result.recording).toBe(false);
  // Und ein sauberer Durchlauf danach liefert ein WAV in gehaltener Länge.
  const wav = await ext.sw.evaluate(async () => {
    const send = (type) => chrome.runtime.sendMessage({ target: "offscreen", type });
    await send("start-recording");
    await new Promise((r) => setTimeout(r, 600));
    return send("stop-recording");
  });
  expect(wav.ok).toBe(true);
  expect(wav.seconds).toBeGreaterThan(0.3);
  expect(wav.seconds).toBeLessThan(3);
});
