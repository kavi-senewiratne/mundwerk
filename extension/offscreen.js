// Mundwerk – Offscreen-Dokument: nimmt das Mikrofon auf und liefert 16-kHz-Mono-WAV.
const SAMPLE_RATE = 16000;
// Länger als das nimmt niemand in einem Zug auf. Danach wird das Mikrofon freigegeben, der
// bisherige Ton bleibt für den nächsten Stopp liegen. Schützt vor einer vergessenen Aufnahme,
// die über Nacht Gigabytes sammelt (2026-12-03: „Array buffer allocation failed“).
const MAX_SECONDS = 10 * 60;
let stream = null;
let ctx = null;
let source = null;
let worklet = null;
let chunks = [];
let total = 0;
let recording = false;
let finished = null; // Promise<{wav, seconds}> nach automatischem Ende durch MAX_SECONDS

async function start() {
  if (recording) return;
  chunks = [];
  total = 0;
  finished = null;
  stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  ctx = new AudioContext({ sampleRate: SAMPLE_RATE });
  await ctx.audioWorklet.addModule(chrome.runtime.getURL("recorder-worklet.js"));
  source = ctx.createMediaStreamSource(stream);
  worklet = new AudioWorkletNode(ctx, "recorder-processor", { numberOfInputs: 1, numberOfOutputs: 0, channelCount: 1 });
  worklet.port.onmessage = (e) => {
    if (!recording) return;
    chunks.push(e.data);
    total += e.data.length;
    if (total >= MAX_SECONDS * ctx.sampleRate) finished = finish();
  };
  source.connect(worklet);
  recording = true;
}

function encodeWav(samples, sampleRate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const str = (o, s) => [...s].forEach((c, i) => view.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  str(8, "WAVE");
  str(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  str(36, "data");
  view.setUint32(40, samples.length * 2, true);
  let off = 44;
  for (let i = 0; i < samples.length; i++, off += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buffer;
}

// Mikrofon freigeben und den gesammelten Ton als WAV zurückgeben.
async function finish() {
  recording = false;
  const rate = ctx.sampleRate;
  try {
    worklet.port.postMessage("stop");
    worklet.disconnect();
    source.disconnect();
  } catch (_) {}
  stream.getTracks().forEach((t) => t.stop());
  await ctx.close();
  const all = new Float32Array(total);
  let o = 0;
  for (const c of chunks) {
    all.set(c, o);
    o += c.length;
  }
  chunks = [];
  total = 0;
  return { wav: encodeWav(all, rate), seconds: all.length / rate };
}

async function stop() {
  if (finished) {
    const res = await finished;
    finished = null;
    return res;
  }
  if (!recording) return null;
  return finish();
}

function toBase64(buf) {
  let s = "";
  const bytes = new Uint8Array(buf);
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

async function handle(msg) {
  if (msg.type === "start-recording") {
    await start();
    return { ok: true };
  }
  if (msg.type === "stop-recording") {
    const res = await stop();
    return res ? { ok: true, wavBase64: toBase64(res.wav), seconds: res.seconds } : { ok: false, error: "nicht am Aufnehmen" };
  }
  if (msg.type === "cancel-recording") {
    await stop();
    return { ok: true };
  }
  if (msg.type === "status") {
    return { ok: true, recording, seconds: total / SAMPLE_RATE };
  }
  return { ok: false, error: `unbekannt: ${msg.type}` };
}

// Befehle laufen nacheinander: ein Abbruch oder Stopp, der eintrifft, während start() noch auf
// getUserMedia wartet, wartet das Starten ab und beendet die Aufnahme dann wirklich. Vorher lief
// er ins Leere (recording war noch false) und das Mikrofon blieb an.
let queue = Promise.resolve();
chrome.runtime.onMessage.addListener((msg, _sender, respond) => {
  if (msg?.target !== "offscreen") return;
  queue = queue
    .then(() => handle(msg))
    .then(respond, (e) => respond({ ok: false, error: String(e && e.message ? e.message : e) }));
  return true;
});
