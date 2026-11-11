// Mach das! – Service Worker: koordiniert Aufnahme, Server und Einfügen.
const DEFAULT_SERVER = "http://127.0.0.1:7731";
const HISTORY_LIMIT = 50;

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

chrome.runtime.onInstalled.addListener(() => {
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

async function onStart(msg, sender) {
  session = {
    tabId: sender.tab?.id,
    frameId: sender.frameId ?? 0,
    app: msg.app,
    fieldKind: msg.fieldKind,
    href: msg.href,
    startedAt: Date.now(),
  };
  await chrome.storage.session.set({ session });
  await setState({ recording: true, error: null, phase: "recording" });
  try {
    await ensureOffscreen();
    const r = await offscreen("start-recording");
    if (!r?.ok) throw new Error(r?.error || "Aufnahme konnte nicht starten");
  } catch (e) {
    session = null;
    await setState({ recording: false, phase: "idle", error: `Mikrofon: ${e.message}` });
  }
}

async function onCancel() {
  session = null;
  try {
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
    await setState({ phase: "idle", error: `Server: ${e.message}` });
    return;
  }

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
  await pushHistory(item);
  await setState({ phase: "idle", last: item, error: inserted ? null : `Einfügen fehlgeschlagen (${how})` });
}

chrome.runtime.onMessage.addListener((msg, sender, respond) => {
  if (msg?.target === "offscreen") return; // nicht für uns
  if (msg?.type === "ptt-start") onStart(msg, sender);
  else if (msg?.type === "ptt-stop") onStop();
  else if (msg?.type === "ptt-cancel") onCancel();
  else if (msg?.type === "get-server-url") {
    serverUrl().then((u) => respond({ url: u }));
    return true;
  }
});
