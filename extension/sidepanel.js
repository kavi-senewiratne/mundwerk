// Mundwerk – Seitenleiste: Status, deutsche Korrektur, Aussprache zum Anhören, Verlauf.
const $ = (id) => document.getElementById(id);
let serverBase = "http://127.0.0.1:7731";

// --- Reiter -------------------------------------------------------------------
document.querySelectorAll(".tabs button").forEach((b) =>
  b.addEventListener("click", () => {
    document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === `tab-${b.dataset.tab}`));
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
  $("note-text").textContent = note || "";
  const words = item.correction?.new_words || [];
  const list = $("new-words-list");
  list.hidden = words.length === 0;
  list.innerHTML = "";
  for (const w of words) {
    const li = document.createElement("li");
    const b = document.createElement("b");
    b.textContent = w.word;
    li.append(b, `${w.plural ? `, ${w.plural}` : ""} – ${w.meaning}`);
    list.appendChild(li);
  }
  watchPronunciation(item.id, item.transcript || "");
  loadToday(item.id);
}

// --- Aussprache zum Anhören -------------------------------------------------------------
// Der Server analysiert die Aufnahme im Hintergrund (8–15 s); die Seitenleiste fragt nach, bis das
// Ergebnis da ist. 404 heißt: Analyse abgeschaltet oder Eintrag unbekannt. Auffällige Wörter werden im
// Transkript markiert; ein Klick öffnet „Du“ (dein Wort aus der Aufnahme) und „Richtig“ (Piper-Stimme).
const PRON_POLL_MS = 3000;
const PRON_MAX_MS = 120000;
// Gleiches Wort-Raster wie pron_hubert._WORD_RE (\b[\w']+\b), damit „position“ auf dasselbe Wort zeigt.
const WORD_RE = /[\p{L}\p{N}_']+/gu;
let pronId = null;
let pronTimer = null;
let pronTranscript = "";
let openWord = null; // { position, word, start }

function watchPronunciation(id, transcript) {
  if (!id || id === pronId) return;
  pronId = id;
  pronTranscript = transcript;
  clearTimeout(pronTimer);
  closeWord();
  $("pron").hidden = false;
  $("pron-sentence").hidden = true;
  $("pron-sentence").innerHTML = "";
  $("melody").hidden = true;
  setPronStatus("Aussprache wird geprüft…");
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
    if (Date.now() - started > PRON_MAX_MS) return setPronStatus("Aussprache-Analyse nicht fertig geworden.");
    pronTimer = setTimeout(tick, PRON_POLL_MS);
  };
  tick();
}

function setPronStatus(text) {
  $("pron-status").hidden = !text;
  $("pron-status").textContent = text || "";
}

function renderPronunciation(p) {
  if (p.error) return setPronStatus("Aussprache-Analyse fehlgeschlagen.");
  const findings = p.findings || [];
  setPronStatus(findings.length === 0 ? "Keine Auffälligkeiten." : "");
  renderSentence(pronTranscript, findings);
  loadMelody(pronId);
}

// Satzmelodie: der Server rechnet die Tonhöhenkurven beider Aufnahmen (Halbtöne, 120 Punkte); 404 = keine Stimme.
async function loadMelody(id) {
  let m = null;
  try {
    const r = await fetch(`${serverBase}/entries/${encodeURIComponent(id)}/melody`, { cache: "no-store" });
    if (r.ok) m = await r.json();
  } catch (_) {
    /* Server weg */
  }
  if (pronId !== id) return;
  const mine = m?.mine?.curve || [];
  const ref = m?.reference?.curve || [];
  if (!mine.length || !ref.length) return ($("melody").hidden = true);
  const all = [...mine, ...ref].filter((v) => v != null);
  const lo = Math.min(-4, ...all);
  const hi = Math.max(4, ...all);
  const toPoints = (curve) =>
    curve
      .map((v, i) => (v == null ? null : `${(i / (curve.length - 1)) * 120},${36 - ((v - lo) / (hi - lo)) * 32 - 2}`))
      .filter(Boolean)
      .join(" ");
  $("melody-ref").setAttribute("points", toPoints(ref));
  $("melody-mine").setAttribute("points", toPoints(mine));
  // Nr. 21: die eine Stelle mit dem größten Unterschied (Server schätzt sie aus Buchstabenanteilen) plus ein Satz dazu.
  const spot = m?.spot;
  const rect = $("melody-spot");
  const where = $("melody-where");
  if (spot && spot.text) {
    const x = (spot.from / (mine.length - 1)) * 120;
    rect.setAttribute("x", x);
    rect.setAttribute("width", Math.max(2, ((spot.to - spot.from) / (mine.length - 1)) * 120));
    rect.hidden = false;
    const [before, after] = spot.text.split(`»${spot.word}«`);
    where.replaceChildren(before, Object.assign(document.createElement("b"), { textContent: `»${spot.word}«` }), after ?? "");
    where.hidden = false;
  } else {
    rect.hidden = true;
    where.hidden = true;
  }
  for (const b of ["say-mine", "say-ref"]) $(b).hidden = false;
  $("melody").hidden = false;
}

function renderSentence(transcript, findings) {
  const box = $("pron-sentence");
  box.innerHTML = "";
  box.hidden = !transcript;
  const byPosition = new Map();
  const byWord = new Map();
  for (const f of findings) {
    if (Number.isInteger(f.position)) byPosition.set(f.position, f);
    else byWord.set(String(f.word).toLowerCase(), f);
  }
  let index = 0;
  let cursor = 0;
  for (const m of transcript.matchAll(WORD_RE)) {
    const word = m[0];
    const position = index; // eigene Konstante je Durchlauf, sonst sieht der Klick-Handler den Endwert
    const f = byPosition.get(position) ?? byWord.get(word.toLowerCase());
    box.append(transcript.slice(cursor, m.index));
    if (f) {
      const mark = document.createElement("mark");
      mark.textContent = word;
      mark.dataset.position = String(position);
      mark.addEventListener("click", (e) => {
        e.stopPropagation();
        if (openWord?.position === position) return closeWord();
        openWordCard(mark, { position, word, start: f.start, end: f.end, focus: f.focus });
      });
      box.appendChild(mark);
    } else {
      box.append(word);
    }
    cursor = m.index + word.length;
    index += 1;
  }
  box.append(transcript.slice(cursor));
}

function openWordCard(mark, f) {
  closeWord();
  openWord = f;
  mark.classList.add("on");
  $("pron-word").textContent = f.word;
  // Variante C: unter „Du“ der gehörte Laut, unter „Richtig“ der erwartete (Server-Feld „focus“, ein Befund je Wort).
  $("sub-mine").textContent = f.focus ? (f.focus.heard ?? "nicht zu hören") : "";
  $("sub-ref").textContent = f.focus?.expected ?? "";
  $("col-mine").hidden = f.start == null || f.end == null; // ohne Wortzeiten gibt es kein „Du“
  $("play-mine").hidden = false;
  $("play-ref").hidden = false;
  $("pron-pop").hidden = false;
}

function closeWord() {
  openWord = null;
  stopPlayback();
  document.querySelectorAll("#pron-sentence mark.on").forEach((m) => m.classList.remove("on"));
  $("pron-pop").hidden = true;
}

// Escape und Klick außerhalb schließen den Aufklapper.
window.addEventListener("keydown", (e) => e.key === "Escape" && openWord && closeWord());
// Die Satz-Knöpfe (#melody) zählen nicht als „außerhalb“: ihr Klick würde sonst den Aufklapper schließen und
// damit (stopPlayback) die gerade gestartete Satz-Wiedergabe abwürgen.
document.addEventListener("click", (e) => openWord && !e.target.closest("#pron-pop, #melody") && closeWord());
$("pron-pop").addEventListener("click", (e) => e.stopPropagation());

let audio = null;
function stopPlayback() {
  if (audio) {
    audio.onended = audio.onerror = null;
    audio.pause();
    audio = null;
  }
  for (const b of document.querySelectorAll(".play")) b.setAttribute("aria-busy", "false");
}

function playWord(kind, btn) {
  if (!openWord || !pronId) return;
  playUrl(`${serverBase}/entries/${encodeURIComponent(pronId)}/words/${openWord.position}/${kind}.wav`, btn);
}

function playSentence(kind, btn) {
  if (!pronId) return;
  playUrl(`${serverBase}/entries/${encodeURIComponent(pronId)}/sentence/${kind}.wav`, btn);
}

function playUrl(url, btn) {
  stopPlayback();
  btn.setAttribute("aria-busy", "true");
  audio = new Audio(url);
  const done = () => btn.setAttribute("aria-busy", "false");
  audio.onended = done;
  audio.onerror = () => {
    done();
    btn.hidden = true; // Server hat dafür nichts (keine Stimme, keine Aufnahme): Knopf verschwindet
  };
  audio.play().catch(() => done());
}
$("play-mine").addEventListener("click", (e) => playWord("mine", e.currentTarget));
$("play-ref").addEventListener("click", (e) => playWord("reference", e.currentTarget));
$("say-mine").addEventListener("click", (e) => playSentence("mine", e.currentTarget));
$("say-ref").addEventListener("click", (e) => playSentence("reference", e.currentTarget));

// --- Heute gelernt --------------------------------------------------------------------------
// Alle neuen Wörter des Tages aus dem Lerntagebuch, neueste zuerst, jedes Wort einmal. Karte nur mit Inhalt.
let todayFor = null;
async function loadToday(entryId) {
  if (entryId !== undefined && entryId === todayFor) return;
  todayFor = entryId;
  let entries = [];
  try {
    const r = await fetch(`${serverBase}/journal/today`, { cache: "no-store" });
    if (r.ok) entries = (await r.json()).entries || [];
  } catch (_) {
    return; // Server weg: alte Anzeige bleibt
  }
  const seen = new Set();
  const words = [];
  for (const e of entries) {
    for (const w of e.correction?.new_words || []) {
      const key = String(w.word).toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      words.push(w);
    }
  }
  const box = $("today-list");
  box.innerHTML = "";
  for (const w of words) {
    const row = document.createElement("div");
    row.className = "vrow";
    const b = document.createElement("b");
    b.textContent = w.word;
    const m = document.createElement("span");
    m.className = "m";
    m.textContent = [w.plural, w.meaning].filter(Boolean).join(" · ");
    row.append(b, m);
    if (w.example) row.appendChild(exampleLine(w.example)); // Variante A (4.12.): dein Satz aus der Umformulierung
    box.appendChild(row);
  }
  $("today-count").textContent = words.length === 1 ? "1 Wort" : `${words.length} Wörter`;
  $("today").hidden = words.length === 0;
}

// „**Wort**“ im Beispielsatz wird fett; sonst reiner Text (kein HTML aus dem Modell).
function exampleLine(text) {
  const span = document.createElement("span");
  span.className = "ex";
  String(text).split("**").forEach((part, i) => {
    if (!part) return;
    if (i % 2) {
      const b = document.createElement("b");
      b.textContent = part;
      span.appendChild(b);
    } else span.append(part);
  });
  return span;
}

// --- Verlauf -----------------------------------------------------------------------------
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
    meta.className = "meta";
    meta.textContent = `${time} · ${h.app || ""}${h.inserted ? "" : " · nicht eingefügt"}`;
    const de = document.createElement("div");
    de.className = "de";
    de.textContent = h.correction?.reformulation || h.transcript || "";
    div.append(meta, de);
    box.appendChild(div);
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

// --- Diktier-Taste auch in der Seitenleiste ---------------------------------------------
// Nach dem automatischen Öffnen liegt der Tastatur-Fokus in der Leiste; damit das Diktat
// trotzdem klappt, hört sie dieselbe Taste wie content.js und meldet es ans Hintergrundskript.
let pttCode = "ControlLeft";
let panelHolding = false;
let panelPressedAt = 0;
function panelRelease(cancel) {
  if (!panelHolding) return;
  panelHolding = false;
  const heldMs = Date.now() - panelPressedAt;
  chrome.runtime.sendMessage({ type: cancel || heldMs < 300 ? "panel-ptt-cancel" : "panel-ptt-stop", heldMs }).catch(() => {});
}
window.addEventListener(
  "keydown",
  (e) => {
    if (e.code !== pttCode) {
      if (panelHolding && !e.repeat) panelRelease(true);
      return;
    }
    if (e.repeat || panelHolding) return;
    panelHolding = true;
    panelPressedAt = Date.now();
    chrome.runtime.sendMessage({ type: "panel-ptt-start" }).catch(() => {});
  },
  true,
);
window.addEventListener("keyup", (e) => e.code === pttCode && panelRelease(false), true);
window.addEventListener("blur", () => panelRelease(false));
window.addEventListener("mousedown", () => panelHolding && panelRelease(true), true);

// --- Diagnose ---------------------------------------------------------------------------
function renderDiag(list) {
  const fmt = (e) => {
    const { t, ev, ...rest } = e;
    const d = new Date(t);
    const hh = String(d.getHours()).padStart(2, "0"), mm = String(d.getMinutes()).padStart(2, "0"), ss = String(d.getSeconds()).padStart(2, "0");
    const extra = Object.entries(rest).filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`).join(" ");
    return `${hh}:${mm}:${ss} ${ev} ${extra}`.trim();
  };
  $("diag").textContent = (list || []).slice(-30).reverse().map(fmt).join("\n") || "(noch nichts)";
}

// --- Start --------------------------------------------------------------------------
(async () => {
  try {
    const r = await chrome.runtime.sendMessage({ type: "get-server-url" });
    if (r?.url) serverBase = r.url;
  } catch (_) {}
  const { state, history, pttCode: stored, diag } = await chrome.storage.local.get(["state", "history", "pttCode", "diag"]);
  renderDiag(diag);
  pttCode = stored || "ControlLeft";
  renderPtt(pttCode);
  renderState(state);
  renderHistory(history);
  checkMic();
  pollHealth();
  loadToday();
  setInterval(pollHealth, 5000);
})();

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  if (changes.state) renderState(changes.state.newValue);
  if (changes.history) renderHistory(changes.history.newValue);
  if (changes.pttCode) pttCode = changes.pttCode.newValue || "ControlLeft";
  if (changes.diag) renderDiag(changes.diag.newValue);
});
