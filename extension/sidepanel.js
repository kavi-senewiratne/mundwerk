// Mach das! – Seitenleiste: zeigt Status, Korrektur, Übersetzung, Verlauf und Tagesbericht.
const $ = (id) => document.getElementById(id);
let serverBase = "http://127.0.0.1:7731";

// --- Reiter -------------------------------------------------------------------
document.querySelectorAll(".tabs button").forEach((b) =>
  b.addEventListener("click", () => {
    document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === `tab-${b.dataset.tab}`));
    if (b.dataset.tab === "today") loadToday();
  }),
);

// --- Mikrofon-Freigabe (einmalig, für den Erweiterungs-Ursprung) ---------------
async function checkMic() {
  try {
    const st = await navigator.permissions.query({ name: "microphone" });
    $("mic-setup").hidden = st.state === "granted";
    st.onchange = () => ($("mic-setup").hidden = st.state === "granted");
  } catch (_) {
    $("mic-setup").hidden = false;
  }
}
// In der Seitenleiste verwirft Chrome die Mikrofon-Nachfrage oft sofort ("Permission dismissed").
// Deshalb läuft die Freigabe über eine eigene Erweiterungsseite in einem normalen Tab.
$("mic-btn").addEventListener("click", async () => {
  try {
    const s = await navigator.mediaDevices.getUserMedia({ audio: true });
    s.getTracks().forEach((t) => t.stop());
    $("mic-setup").hidden = true;
    showError(null);
    return;
  } catch (_) {
    /* weiter mit Tab */
  }
  chrome.tabs.create({ url: chrome.runtime.getURL("permission.html") });
});

// --- Server-Status ---------------------------------------------------------------
async function pollHealth() {
  try {
    const r = await fetch(`${serverBase}/health`, { cache: "no-store" });
    const j = await r.json();
    const dot = $("server-dot");
    if (j.whisper && j.whisper !== "ready") {
      dot.className = "dot warn";
      $("server-text").textContent = j.whisper === "loading" ? "Whisper lädt…" : j.whisper;
    } else {
      dot.className = "dot ok";
      $("server-text").textContent = "bereit";
    }
  } catch (_) {
    $("server-dot").className = "dot err";
    $("server-text").textContent = "Server nicht erreichbar";
  }
}

// --- Zustand & Anzeige ---------------------------------------------------------------
function showError(msg) {
  $("error").hidden = !msg;
  $("error").textContent = msg || "";
}

const PHASES = { recording: "", transcribing: "Erkenne & übersetze…", inserting: "Füge ein…", idle: "" };

function renderState(state) {
  if (!state) return;
  $("rec").hidden = !state.recording;
  $("phase").textContent = PHASES[state.phase] ?? "";
  showError(state.error);
  if (state.last) renderLast(state.last);
}

function renderLast(item) {
  $("empty").hidden = true;
  $("last").hidden = false;
  $("reformulation").textContent = item.correction?.reformulation || "";
  const note = item.correction?.note;
  $("note").hidden = !note;
  $("note").textContent = note ? `→ ${note}` : "";
  const words = item.correction?.new_words || [];
  $("new-words").hidden = words.length === 0;
  $("new-words-list").innerHTML = "";
  for (const w of words) {
    const li = document.createElement("li");
    const plural = w.plural ? `, ${w.plural}` : "";
    li.textContent = `${w.word}${plural}: ${w.meaning}`;
    $("new-words-list").appendChild(li);
  }
  $("english").innerHTML = item.english_html || "";
  watchPronunciation(item.id);
  $("how").textContent = item.inserted ? (item.how === "clipboard" ? "(über Zwischenablage)" : "") : "(nicht eingefügt)";
  $("transcript").textContent = item.transcript || "";
}

// --- Aussprache (Sofort-Hinweis) -----------------------------------------------------
// Der Server analysiert die Aufnahme im Hintergrund (8–15 s); die Seitenleiste fragt nach,
// bis das Ergebnis da ist. 404 heißt: Analyse abgeschaltet oder Eintrag unbekannt.
const PRON_POLL_MS = 3000;
const PRON_MAX_MS = 120000;
let pronId = null;
let pronTimer = null;

function watchPronunciation(id) {
  if (!id || id === pronId) return;
  pronId = id;
  clearTimeout(pronTimer);
  $("pron").hidden = false;
  $("pron-list").innerHTML = "";
  $("pron-status").textContent = "Aussprache wird geprüft…";
  const started = Date.now();
  const tick = async () => {
    if (pronId !== id) return;
    try {
      const r = await fetch(`${serverBase}/entries/${encodeURIComponent(id)}/pronunciation`, { cache: "no-store" });
      if (r.status === 200) return renderPronunciation(await r.json());
      if (r.status === 404) return ($("pron").hidden = true);
    } catch (_) {
      /* Server gerade nicht erreichbar: weiter versuchen */
    }
    if (Date.now() - started > PRON_MAX_MS) {
      $("pron-status").textContent = "Aussprache-Analyse nicht fertig geworden.";
      return;
    }
    pronTimer = setTimeout(tick, PRON_POLL_MS);
  };
  tick();
}

function renderPronunciation(p) {
  const list = $("pron-list");
  list.innerHTML = "";
  if (p.error) {
    $("pron-status").textContent = "Aussprache-Analyse fehlgeschlagen.";
    return;
  }
  const findings = p.findings || [];
  if (findings.length === 0) {
    $("pron-status").textContent = "Keine Auffälligkeiten.";
    return;
  }
  $("pron-status").textContent = findings.length === 1 ? "Ein auffälliges Wort:" : `${findings.length} auffällige Wörter:`;
  for (const f of findings) {
    const li = document.createElement("li");
    const word = document.createElement("b");
    word.textContent = f.word;
    const hint = document.createElement("span");
    hint.className = "hint";
    hint.textContent = ` – ${f.hint || "Klang anders als erwartet."}`;
    li.append(word, hint);
    for (const t of f.tips || []) {
      const tip = document.createElement("div");
      tip.className = "tip small";
      tip.textContent = `Tipp: ${t}`;
      li.appendChild(tip);
    }
    // Lautschrift nur für Neugierige, ausklappbar.
    const details = document.createElement("details");
    details.className = "ipa muted small";
    const summary = document.createElement("summary");
    summary.textContent = "Lautschrift";
    const ipa = document.createElement("span");
    ipa.textContent = `erwartet /${f.expected}/, gehört /${f.actual || "–"}/`;
    details.append(summary, ipa);
    li.appendChild(details);
    list.appendChild(li);
  }
}

$("copy-btn").addEventListener("click", async () => {
  const { state } = await chrome.storage.local.get("state");
  const last = state?.last;
  if (!last) return;
  try {
    const item = new ClipboardItem({
      "text/html": new Blob([last.english_html], { type: "text/html" }),
      "text/plain": new Blob([last.english_markdown], { type: "text/plain" }),
    });
    await navigator.clipboard.write([item]);
    $("copy-btn").textContent = "Kopiert ✓";
    setTimeout(() => ($("copy-btn").textContent = "Kopieren"), 1500);
  } catch (e) {
    showError(`Kopieren fehlgeschlagen: ${e.message}`);
  }
});

function renderHistory(history) {
  const box = $("history");
  box.innerHTML = "";
  if (!history || history.length === 0) {
    box.innerHTML = '<div class="muted">Noch keine Diktate.</div>';
    return;
  }
  for (const h of history) {
    const div = document.createElement("div");
    div.className = "hist";
    const t = new Date(h.at);
    const time = `${String(t.getHours()).padStart(2, "0")}:${String(t.getMinutes()).padStart(2, "0")}`;
    const meta = document.createElement("div");
    meta.className = "meta muted small";
    meta.textContent = `${time} · ${h.app || ""}${h.inserted ? "" : " · nicht eingefügt"}`;
    const de = document.createElement("div");
    de.className = "de";
    de.textContent = h.correction?.reformulation || h.transcript || "";
    const en = document.createElement("div");
    en.className = "en";
    en.textContent = h.english_markdown || "";
    div.append(meta, de, en);
    box.appendChild(div);
  }
}

// --- Heute --------------------------------------------------------------------------
async function loadToday() {
  try {
    const r = await fetch(`${serverBase}/journal/today`, { cache: "no-store" });
    const j = await r.json();
    const entries = j.entries || [];
    const counts = {};
    for (const e of entries) for (const t of e.error_tags || []) counts[t] = (counts[t] || 0) + 1;
    const top = Object.entries(counts).sort((a, b) => b[1] - a[1]);
    const words = entries.flatMap((e) => e.correction?.new_words || []);
    $("today-stats").innerHTML = "";
    const h = document.createElement("h3");
    h.textContent = `Heute: ${entries.length} Diktate, ${words.length} neue Wörter`;
    $("today-stats").appendChild(h);
    if (top.length) {
      const ul = document.createElement("ul");
      for (const [tag, n] of top) {
        const li = document.createElement("li");
        li.textContent = `${tag}: ${n}×`;
        ul.appendChild(li);
      }
      $("today-stats").appendChild(ul);
    } else {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = "Keine Fehler erfasst.";
      $("today-stats").appendChild(p);
    }
  } catch (e) {
    $("today-stats").textContent = `Server nicht erreichbar: ${e.message}`;
  }
  try {
    const r = await fetch(`${serverBase}/report/today`, { cache: "no-store" });
    if (r.ok) {
      const j = await r.json();
      $("today-report").innerHTML = j.html || '<span class="muted">Noch kein Tagesbericht.</span>';
      $("today-report").hidden = false;
    } else {
      $("today-report").hidden = true;
    }
  } catch (_) {
    $("today-report").hidden = true;
  }
}

// --- Taste wählen -----------------------------------------------------------------------
const PTT_NAMES = { ControlLeft: "linke Strg", ShiftRight: "rechte Shift", ControlRight: "rechte Strg", AltRight: "rechte Alt", ContextMenu: "Menü", Pause: "Pause", ScrollLock: "Rollen" };
function renderPtt(code) {
  $("ptt-select").value = code;
  $("ptt-label").textContent = PTT_NAMES[code] || code;
}
$("ptt-select").addEventListener("change", async (e) => {
  await chrome.storage.local.set({ pttCode: e.target.value });
  renderPtt(e.target.value);
});

// --- Start --------------------------------------------------------------------------
(async () => {
  try {
    const r = await chrome.runtime.sendMessage({ type: "get-server-url" });
    if (r?.url) serverBase = r.url;
  } catch (_) {}
  const { state, history, pttCode } = await chrome.storage.local.get(["state", "history", "pttCode"]);
  renderPtt(pttCode || "ControlLeft");
  renderState(state);
  renderHistory(history);
  checkMic();
  pollHealth();
  setInterval(pollHealth, 5000);
})();

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  if (changes.state) renderState(changes.state.newValue);
  if (changes.history) renderHistory(changes.history.newValue);
});
