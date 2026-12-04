// Mundwerk – Service Worker: koordiniert Aufnahme, Server und Einfügen.
const DEFAULT_SERVER = "http://127.0.0.1:7731";
const HISTORY_LIMIT = 50;
const DIAG_LIMIT = 60;

// Diagnose-Protokoll in storage.local.diag: die letzten Ereignisse (Nachrichten, Fehler,
// Server-Antworten). Lesbar in der Seitenleiste unter „Diagnose" und aus dem Chrome-Profil
// (Local Extension Settings) per `strings`, wenn jemand nicht in die DevTools schauen will.
let diagChain = Promise.resolve();
function diag(ev, data) {
  diagChain = diagChain
    .then(async () => {
      const { diag } = await chrome.storage.local.get("diag");
      const entry = { t: Date.now(), ev, ...(data || {}) };
      await chrome.storage.local.set({ diag: [...(diag || []), entry].slice(-DIAG_LIMIT) });
    })
    .catch(() => {});
}
self.addEventListener("error", (e) => diag("sw-error", { msg: String(e.message || e) }));
self.addEventListener("unhandledrejection", (e) => diag("sw-rejection", { msg: String(e.reason?.message || e.reason) }));

// Chrome injiziert Content-Scripts nach (Neu-)Laden der Erweiterung nicht in bereits
// offene Tabs. Das holen wir nach; content.js schützt sich selbst vor Doppelstart und
// löst ein verwaistes altes Skript ab. Läuft bei Installation UND bei jedem Start des
// Hintergrundskripts (einmal pro Browser-Sitzung, Merker in storage.session).
async function injectIntoOpenTabs(reason) {
  try {
    const { injectedOnce } = await chrome.storage.session.get("injectedOnce");
    if (injectedOnce && reason === "startup") return;
    await chrome.storage.session.set({ injectedOnce: true });
    const tabs = await chrome.tabs.query({ url: ["http://*/*", "https://*/*"] });
    diag("inject", { reason, tabs: tabs.length });
    for (const t of tabs) {
      if (/^https:\/\/chrome(web)?store\.google\.com/.test(t.url || "")) continue;
      try {
        await chrome.scripting.executeScript({ target: { tabId: t.id, allFrames: true }, files: ["content.js"] });
      } catch (_) {
        try {
          await chrome.scripting.executeScript({ target: { tabId: t.id }, files: ["content.js"] });
        } catch (_) {
          /* Tab erlaubt keine Injektion */
        }
      }
    }
  } catch (_) {
    /* z. B. keine Tabs */
  }
}

chrome.runtime.onInstalled.addListener((d) => {
  diag("installed", { reason: d?.reason });
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
  injectIntoOpenTabs("installed");
});
chrome.runtime.onStartup.addListener(() => injectIntoOpenTabs("startup"));
injectIntoOpenTabs("startup");

async function serverUrl() {
  const { serverUrl } = await chrome.storage.local.get("serverUrl");
  return (serverUrl || DEFAULT_SERVER).replace(/\/$/, "");
}

async function setState(patch) {
  const { state } = await chrome.storage.local.get("state");
  const next = { ...(state || {}), ...patch, updatedAt: Date.now() };
  await chrome.storage.local.set({ state: next });
  return next;
}

async function pushHistory(item) {
  const { history } = await chrome.storage.local.get("history");
  const next = [item, ...(history || [])].slice(0, HISTORY_LIMIT);
  await chrome.storage.local.set({ history: next });
}

// --- Offscreen-Dokument ------------------------------------------------------

let creating = null;
async function ensureOffscreen() {
  const has = await chrome.offscreen.hasDocument?.();
  if (has) return;
  if (!creating) {
    creating = chrome.offscreen
      .createDocument({
        url: "offscreen.html",
        reasons: ["USER_MEDIA"],
        justification: "Mikrofon-Aufnahme für Diktat",
      })
      .finally(() => (creating = null));
  }
  await creating;
}

function offscreen(type) {
  return chrome.runtime.sendMessage({ target: "offscreen", type });
}

// --- Ablauf ------------------------------------------------------------------

let session = null; // { tabId, frameId, app, fieldKind, startedAt }

// Diktat aus der Seitenleiste heraus: aktiven Tab des Fensters fragen, welcher Rahmen ein
// Eingabefeld hat; dessen ptt-start (viaPanel) kommt dann wie gewohnt in onStart an.
let probing = false;
async function onPanelStart() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab?.id) {
    await setState({ recording: false, phase: "idle", error: "Kein aktiver Tab" });
    return;
  }
  probing = true;
  setTimeout(() => (probing = false), 1500);
  const probe = () => chrome.tabs.sendMessage(tab.id, { type: "ptt-probe" });
  try {
    await probe();
  } catch (e1) {
    // Kein Empfänger: Content-Script fehlt (Tab älter als die Installation) – nachladen, nochmal.
    diag("probe-retry", { msg: String(e1?.message || e1), href: tab.url });
    try {
      await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, files: ["content.js"] });
      await probe();
    } catch (e2) {
      /* Tab erlaubt keine Injektion (z. B. chrome://) – kein Diktat möglich */
      probing = false;
      diag("probe-failed", { msg: String(e2?.message || e2) });
      await setState({ recording: false, phase: "idle", error: "Diese Seite erlaubt kein Diktat" });
    }
  }
}

async function onStart(msg, sender) {
  diag("ptt-start", { viaPanel: !!msg.viaPanel, app: msg.app, fieldKind: msg.fieldKind, tab: sender.tab?.id, frame: sender.frameId, probing, active: !!session });
  if (msg.viaPanel) {
    if (!probing || session) return; // nur die erste Antwort auf eine Sonde zählt
    probing = false;
  }
  session = {
    tabId: sender.tab?.id,
    frameId: sender.frameId ?? 0,
    app: msg.app,
    fieldKind: msg.fieldKind,
    href: msg.href,
    startedAt: Date.now(),
  };
  const mine = session;
  await chrome.storage.session.set({ session });
  await setState({ recording: true, error: null, phase: "recording" });
  try {
    if (session !== mine) return; // schon abgebrochen (Strg + andere Taste), bevor das Mikrofon anging
    await ensureOffscreen();
    const r = await offscreen("start-recording");
    if (!r?.ok) throw new Error(r?.error || "Aufnahme konnte nicht starten");
    if (session !== mine) {
      // Abbruch/Stopp kam, während das Mikrofon noch anging; sein Befehl fand noch keine
      // Aufnahme vor. Jetzt wirklich beenden, sonst läuft das Mikrofon endlos weiter.
      diag("late-cancel", { heldMs: Date.now() - mine.startedAt });
      await offscreen("cancel-recording").catch(() => {});
    }
  } catch (e) {
    session = null;
    diag("mic-error", { msg: e.message });
    await setState({ recording: false, phase: "idle", error: `Mikrofon: ${e.message}` });
  }
}

async function onCancel() {
  session = null;
  try {
    if (creating) await creating; // Offscreen-Dokument entsteht gerade: Befehl erst danach schicken
    await offscreen("cancel-recording");
  } catch (_) {}
  await setState({ recording: false, phase: "idle" });
}

async function onStop() {
  const s = session || (await chrome.storage.session.get("session")).session;
  session = null;
  if (!s) return;
  await setState({ recording: false, phase: "transcribing" });
  let rec;
  try {
    rec = await offscreen("stop-recording");
    if (!rec?.ok) throw new Error(rec?.error || "keine Aufnahme");
  } catch (e) {
    await setState({ phase: "idle", error: `Aufnahme: ${e.message}` });
    return;
  }

  const base = await serverUrl();
  const form = new FormData();
  const bytes = Uint8Array.from(atob(rec.wavBase64), (c) => c.charCodeAt(0));
  form.append("audio", new Blob([bytes], { type: "audio/wav" }), "rec.wav");
  form.append("app", s.app || "");
  form.append("field_kind", s.fieldKind || "");

  let result;
  try {
    const resp = await fetch(`${base}/dictate`, { method: "POST", body: form });
    if (!resp.ok) {
      let detail = resp.statusText;
      try {
        detail = (await resp.json()).detail || detail;
      } catch (_) {}
      throw new Error(`${resp.status}: ${detail}`);
    }
    result = await resp.json();
  } catch (e) {
    diag("server-error", { msg: e.message });
    await setState({ phase: "idle", error: `Server: ${e.message}` });
    return;
  }
  diag("server-ok", { seconds: rec.seconds, chars: (result.english_markdown || "").length });

  if (!result.english_markdown) {
    await setState({ phase: "idle", error: "Nichts verstanden – bitte nochmal sprechen." });
    return;
  }

  await setState({ phase: "inserting" });
  let inserted = false;
  let how = "";
  if (s.tabId != null && s.fieldKind !== "none") {
    try {
      const r = await chrome.tabs.sendMessage(
        s.tabId,
        { type: "insert", html: result.english_html, markdown: result.english_markdown },
        { frameId: s.frameId },
      );
      inserted = !!r?.inserted;
      how = r?.reason || "";
    } catch (e) {
      how = String(e.message || e);
    }
  }
  if (!inserted) {
    try {
      const resp = await fetch(`${base}/paste`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: result.english_markdown, html: result.english_html }),
      });
      inserted = resp.ok;
      how = resp.ok ? "clipboard" : `paste ${resp.status}`;
    } catch (e) {
      how = `paste: ${e.message}`;
    }
  }

  const item = {
    id: result.id,
    at: Date.now(),
    app: s.app,
    seconds: rec.seconds,
    transcript: result.transcript,
    english_markdown: result.english_markdown,
    english_html: result.english_html,
    correction: result.correction,
    error_tags: result.error_tags,
    inserted,
    how,
  };
  diag("insert", { inserted, how });
  await pushHistory(item);
  await setState({ phase: "idle", last: item, error: inserted ? null : `Einfügen fehlgeschlagen (${how})` });
}

// Seitenleiste automatisch öffnen, damit die Korrektur ohne Klick sichtbar wird.
// Muss synchron in der Nachrichten-Behandlung passieren: Chrome verlangt eine Nutzergeste,
// und die ist nach dem ersten await verbraucht. Gemessen 2026-12-04 (DESIGN.md Nr. 18): die
// Strg-Taste selbst ist KEINE Geste (Chromium nimmt Modifier aus); es zählt nur ein Klick oder
// eine Buchstabentaste in den letzten 5 s. Darum klappt das Öffnen nur bei kurzen Diktaten
// direkt nach dem Klick ins Feld; sonst landet hier „may only be called in response to a
// user gesture“ im Diagnose-Protokoll. Beim Drücken zu öffnen hilft nicht (gleiche Geste),
// und der Fokus wanderte in die Leiste, das Loslassen käme nie im Content-Script an.
// Geöffnet wird pro Fenster (nicht pro Tab): So bleibt die Leiste beim Tab-Wechsel offen und
// Chrome zieht den Tastatur-Fokus höchstens einmal pro Fenster in die Leiste.
function openSidePanel(sender) {
  const windowId = sender.tab?.windowId;
  if (windowId == null || !chrome.sidePanel?.open) return;
  const note = (r) => {
    diag("sidepanel-open", r);
    chrome.storage.session.set({ sidePanelOpen: { ...r, at: Date.now() } }).catch(() => {});
  };
  try {
    chrome.sidePanel
      .open({ windowId })
      .then(() => note({ ok: true }))
      .catch((e) => note({ ok: false, error: String(e?.message || e) }));
  } catch (e) {
    note({ ok: false, error: String(e?.message || e) });
  }
}

chrome.runtime.onMessage.addListener((msg, sender, respond) => {
  if (msg?.target === "offscreen") return; // nicht für uns
  if (msg?.type && msg.type !== "ptt-start" && msg.type !== "get-server-url") {
    diag(msg.type, { heldMs: msg.heldMs, tab: sender.tab?.id, frame: sender.frameId, href: msg.href });
  }
  if (msg?.type === "ptt-start") onStart(msg, sender);
  else if (msg?.type === "ptt-stop") {
    openSidePanel(sender);
    onStop();
  }
  else if (msg?.type === "ptt-cancel") onCancel();
  else if (msg?.type === "panel-ptt-start") onPanelStart();
  else if (msg?.type === "panel-ptt-stop") onStop();
  else if (msg?.type === "panel-ptt-cancel") onCancel();
  else if (msg?.type === "get-server-url") {
    serverUrl().then((u) => respond({ url: u }));
    return true;
  }
});
