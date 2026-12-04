// Mundwerk – Content-Script: rechte Strg-Taste überwachen, Eingabefeld merken, Text einfügen.
(() => {
  // Nach einem Neuladen der Erweiterung bleibt in offenen Tabs das alte Skript zurück,
  // dessen Verbindung zur Erweiterung tot ist. Ein neu injiziertes Skript übernimmt deshalb
  // IMMER: Es setzt ein neues Token, und alle Hörer des alten Skripts prüfen über das Token,
  // ob sie noch gelten. (Früher fragte das neue Skript das alte, ob es noch lebt – in Chrome 153
  // meldet ein verwaistes Skript über chrome.runtime.id weiterhin „ja", und der Tab blieb taub.)
  const alive = () => {
    try {
      return !!(chrome.runtime && chrome.runtime.id);
    } catch (_) {
      return false;
    }
  };
  const TOKEN = Math.random().toString(36).slice(2);
  window.__machDasToken = TOKEN;
  window.__machDasLoaded = true;
  const current = () => window.__machDasToken === TOKEN && alive();
  // Sichtbare Markierung im DOM (Content-Scripts leben in einer eigenen JS-Welt):
  // document.documentElement.dataset.machDas === "1" zeigt, dass die Erweiterung aktiv ist.
  try {
    document.documentElement.dataset.machDas = "1";
  } catch (_) {}

  const DEFAULT_PTT = "ControlLeft";
  let pttCode = DEFAULT_PTT;
  try {
    chrome.storage.local
      .get("pttCode")
      .then((r) => {
        if (r && r.pttCode) pttCode = r.pttCode;
      })
      .catch(() => {});
    chrome.storage.onChanged.addListener((ch, area) => {
      if (area === "local" && ch.pttCode) pttCode = ch.pttCode.newValue || DEFAULT_PTT;
    });
  } catch (_) {
    /* Rahmen ohne Erweiterungs-Zugriff oder Erweiterung neu geladen */
  }
  let holding = false;
  let target = null;
  let pressedAt = 0;
  if (window === window.top) send({ type: "cs-loaded", href: location.href });

  function deepActiveElement() {
    let el = document.activeElement;
    while (el && el.shadowRoot && el.shadowRoot.activeElement) el = el.shadowRoot.activeElement;
    return el;
  }

  function fieldKindOf(el) {
    if (!el) return "none";
    const tag = el.tagName;
    if (tag === "TEXTAREA") return "textarea";
    if (tag === "INPUT") {
      const t = (el.type || "text").toLowerCase();
      return ["text", "search", "url", "email", ""].includes(t) ? "input" : "none";
    }
    if (el.isContentEditable) return "contenteditable";
    return "none";
  }

  // Hostname des obersten Fensters: Editoren wie Google Docs tippen in about:blank-Rahmen,
  // deren eigener Hostname leer ist. Bei Fremd-Rahmen (cross-origin) bleibt der eigene.
  function topLocation() {
    try {
      const h = window.top.location.hostname;
      if (h) return window.top.location;
    } catch (_) {}
    return location;
  }

  function isUsable(el) {
    // Unsichtbare oder aus dem Bildschirm geschobene Felder (z. B. Docs' verstecktes
    // Tipp-Element) bekommen zwar Text, zeigen ihn aber nicht. Dann lieber Zwischenablage.
    try {
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return false;
      if (r.right < 0 || r.bottom < 0) return false;
      const cs = getComputedStyle(el);
      if (cs.visibility === "hidden" || cs.opacity === "0") return false;
    } catch (_) {}
    return true;
  }

  function appOf() {
    const loc = topLocation();
    const h = loc.hostname;
    const p = loc.pathname;
    if (h === "chat.google.com" || (h === "mail.google.com" && p.includes("/chat/"))) return "gchat";
    if (h === "mail.google.com") return "gmail";
    if (h.includes("teams.microsoft.com") || h.includes("teams.cloud.microsoft")) return "teams";
    if (h.includes("discord.com")) return "discord";
    if (h === "docs.google.com") {
      if (p.startsWith("/document")) return "gdocs";
      if (p.startsWith("/presentation")) return "gslides";
      if (p.startsWith("/spreadsheets")) return "gsheets";
      return "gdocs";
    }
    if (h.endsWith("atlassian.net") || h.includes("jira")) return p.startsWith("/wiki") ? "confluence" : "jira";
    if (h === "github.com") return "github";
    if (h === "bitbucket.org") return "bitbucket";
    if (h.includes("slack.com")) return "slack";
    if (h.includes("outlook")) return "outlook";
    return h;
  }

  // Seiten, deren Editor kein echtes Feld ist: immer über Zwischenablage einfügen.
  function forcePaste() {
    return topLocation().hostname === "docs.google.com";
  }

  function send(msg) {
    try {
      chrome.runtime.sendMessage(msg).catch(() => {});
    } catch (_) {
      /* Erweiterung wurde neu geladen */
    }
  }

  window.addEventListener(
    "keydown",
    (e) => {
      if (!current()) return;
      if (e.code !== pttCode) {
        // Andere Taste während des Haltens: das ist ein Tastenkürzel, kein Diktat.
        if (holding && !e.repeat) {
          send({ type: "ptt-other-key", code: e.code });
          release(true);
        }
        return;
      }
      if (e.repeat || holding) return;
      holding = true;
      pressedAt = Date.now();
      target = deepActiveElement();
      const kind = forcePaste() || !isUsable(target) ? "none" : fieldKindOf(target);
      send({ type: "ptt-start", app: appOf(), fieldKind: kind, href: location.href });
    },
    true,
  );

  function release(cancel) {
    if (!holding || !current()) return;
    holding = false;
    const heldMs = Date.now() - pressedAt;
    send({ type: cancel || heldMs < 300 ? "ptt-cancel" : "ptt-stop", heldMs });
  }

  window.addEventListener("keyup", (e) => e.code === pttCode && release(false), true);
  window.addEventListener("blur", () => release(false));
  // Strg+Klick oder Strg+Mausrad sind ebenfalls Kürzel, kein Diktat.
  window.addEventListener("mousedown", () => holding && release(true), true);
  window.addEventListener("wheel", () => holding && release(true), { capture: true, passive: true });

  // --- Einfügen -------------------------------------------------------------

  function ensureCaretInside(el) {
    const sel = window.getSelection();
    if (sel && sel.rangeCount && el.contains(sel.anchorNode)) return;
    const range = document.createRange();
    range.selectNodeContents(el);
    range.collapse(false);
    sel.removeAllRanges();
    sel.addRange(range);
  }

  function insertInto(el, { html, markdown }) {
    const kind = fieldKindOf(el);
    if (kind === "none") return { inserted: false, reason: "kein Feld" };
    if (!isUsable(el)) return { inserted: false, reason: "Feld unsichtbar" };
    el.focus();
    if (kind === "textarea" || kind === "input") {
      const text = kind === "input" ? markdown.replace(/\s*\n+\s*/g, " ") : markdown;
      const before = el.value;
      let ok = false;
      try {
        ok = document.execCommand("insertText", false, text);
      } catch (_) {}
      if (!ok || el.value === before) {
        const s = el.selectionStart ?? el.value.length;
        const e = el.selectionEnd ?? s;
        el.setRangeText(text, s, e, "end");
        el.dispatchEvent(new Event("input", { bubbles: true }));
      }
      return { inserted: el.value !== before, reason: "textarea" };
    }
    // contenteditable
    ensureCaretInside(el);
    const before = el.innerHTML;
    let ok = false;
    try {
      ok = document.execCommand("insertHTML", false, html);
    } catch (_) {}
    if (!ok || el.innerHTML === before) {
      try {
        ok = document.execCommand("insertText", false, markdown);
      } catch (_) {}
    }
    if (!ok || el.innerHTML === before) {
      // Letzter Versuch: DOM direkt, dann input-Event für React/ProseMirror
      const sel = window.getSelection();
      if (sel && sel.rangeCount) {
        const range = sel.getRangeAt(0);
        range.deleteContents();
        const frag = range.createContextualFragment(html);
        range.insertNode(frag);
        el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertFromPaste" }));
      }
    }
    return { inserted: el.innerHTML !== before, reason: "contenteditable" };
  }

  // Hat die Seitenleiste den Tastatur-Fokus (direkt nach dem automatischen Öffnen), sieht
  // dieses Skript die Diktier-Taste nicht. Dann hört die Seitenleiste selbst und das
  // Hintergrundskript fragt alle Rahmen des Tabs: Wer hat ein Eingabefeld als aktives
  // Element? Der Rahmen merkt sich das Feld als Ziel und meldet den Start wie bei einem
  // eigenen Tastendruck. Der oberste Rahmen antwortet verzögert und nur ohne Feld, damit
  // ein Editor in einem Rahmen (Docs, Mail) Vorrang hat.
  function onProbe(msg) {
    if (msg?.type !== "ptt-probe" || !current()) return;
    const el = deepActiveElement();
    const kind = forcePaste() || !isUsable(el) ? "none" : fieldKindOf(el);
    const start = () => {
      target = el;
      send({ type: "ptt-start", app: appOf(), fieldKind: kind, href: location.href, viaPanel: true });
    };
    if (kind !== "none") start();
    else if (window === window.top) setTimeout(start, 150);
  }

  function onInsert(msg, _sender, respond) {
    if (msg?.type === "ptt-probe") return onProbe(msg);
    if (msg?.type !== "insert" || !current()) return;
    let el = target && target.isConnected ? target : deepActiveElement();
    if (forcePaste()) {
      respond({ inserted: false, reason: "force-paste" });
      return;
    }
    try {
      respond(insertInto(el, msg));
    } catch (e) {
      respond({ inserted: false, reason: String(e) });
    }
  }

  try {
    chrome.runtime.onMessage.addListener(onInsert);
  } catch (_) {
    /* kein Erweiterungs-Kontext in diesem Rahmen */
  }
})();
