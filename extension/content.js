// Mach das! – Content-Script: rechte Strg-Taste überwachen, Eingabefeld merken, Text einfügen.
(() => {
  if (window.__machDasLoaded) return;
  window.__machDasLoaded = true;
  // Sichtbare Markierung im DOM (Content-Scripts leben in einer eigenen JS-Welt):
  // document.documentElement.dataset.machDas === "1" zeigt, dass die Erweiterung aktiv ist.
  try {
    document.documentElement.dataset.machDas = "1";
  } catch (_) {}

  const DEFAULT_PTT = "ControlLeft";
  let pttCode = DEFAULT_PTT;
  try {
    chrome.storage.local.get("pttCode").then((r) => {
      if (r && r.pttCode) pttCode = r.pttCode;
    });
    chrome.storage.onChanged.addListener((ch, area) => {
      if (area === "local" && ch.pttCode) pttCode = ch.pttCode.newValue || DEFAULT_PTT;
    });
  } catch (_) {}
  let holding = false;
  let target = null;
  let pressedAt = 0;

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

  function appOf() {
    const h = location.hostname;
    const p = location.pathname;
    if (h === "mail.google.com") return "gmail";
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
    return location.hostname === "docs.google.com";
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
      if (e.code !== pttCode) {
        // Andere Taste während des Haltens: das ist ein Tastenkürzel, kein Diktat.
        if (holding && !e.repeat) release(true);
        return;
      }
      if (e.repeat || holding) return;
      holding = true;
      pressedAt = Date.now();
      target = deepActiveElement();
      const kind = forcePaste() ? "none" : fieldKindOf(target);
      send({ type: "ptt-start", app: appOf(), fieldKind: kind, href: location.href });
    },
    true,
  );

  function release(cancel) {
    if (!holding) return;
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

  chrome.runtime.onMessage.addListener((msg, _sender, respond) => {
    if (msg?.type !== "insert") return;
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
  });
})();
