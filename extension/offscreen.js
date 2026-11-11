// Mach das! – Offscreen-Dokument: nimmt das Mikrofon auf und liefert 16-kHz-Mono-WAV.
const SAMPLE_RATE = 16000;
let stream = null;
let ctx = null;
let source = null;
let worklet = null;
let chunks = [];
let recording = false;

async function start() {
  if (recording) return;
  chunks = [];
  stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  ctx = new AudioContext({ sampleRate: SAMPLE_RATE });
  await ctx.audioWorklet.addModule(chrome.runtime.getURL("recorder-worklet.js"));
  source = ctx.createMediaStreamSource(stream);
  worklet = new AudioWorkletNode(ctx, "recorder-processor", { numberOfInputs: 1, numberOfOutputs: 0, channelCount: 1 });
  worklet.port.onmessage = (e) => {
    if (recording) chunks.push(e.data);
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

async function stop() {
  if (!recording) return null;
  recording = false;
  const rate = ctx.sampleRate;
  try {
    worklet.port.postMessage("stop");
    worklet.disconnect();
    source.disconnect();
  } catch (_) {}
  stream.getTracks().forEach((t) => t.stop());
  await ctx.close();
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const all = new Float32Array(total);
  let o = 0;
  for (const c of chunks) {
    all.set(c, o);
    o += c.length;
  }
  chunks = [];
  return { wav: encodeWav(all, rate), seconds: total / rate };
}

function toBase64(buf) {
  let s = "";
  const bytes = new Uint8Array(buf);
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

chrome.runtime.onMessage.addListener((msg, _sender, respond) => {
  if (msg?.target !== "offscreen") return;
  (async () => {
    try {
      if (msg.type === "start-recording") {
        await start();
        respond({ ok: true });
      } else if (msg.type === "stop-recording") {
        const res = await stop();
        respond(res ? { ok: true, wavBase64: toBase64(res.wav), seconds: res.seconds } : { ok: false, error: "nicht am Aufnehmen" });
      } else if (msg.type === "cancel-recording") {
        await stop();
        respond({ ok: true });
      }
    } catch (e) {
      respond({ ok: false, error: String(e && e.message ? e.message : e) });
    }
  })();
  return true;
});
