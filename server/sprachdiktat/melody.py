"""Satzmelodie: Tonhöhenverlauf (F0) einer Aufnahme als Kurve für die Seitenleiste (Entscheidung 20, 2026-12-04).

Der Laut-Erkenner hört einzelne Laute, nicht die Melodie. Hier wird die Grundfrequenz mit einer normierten
Autokorrelation je 40-ms-Fenster geschätzt (nur numpy, keine neue Abhängigkeit), in Halbtöne relativ zur
mittleren Tonhöhe des Sprechers umgerechnet und auf eine feste Zahl Punkte gebracht. So lassen sich die eigene
Aufnahme und die Piper-Referenz nebeneinander zeichnen, obwohl Stimmlage und Tempo verschieden sind.
"""

from __future__ import annotations

import io
import re
import wave
from pathlib import Path

import numpy as np

FRAME_S = 0.04
HOP_S = 0.01
F0_MIN = 60.0
F0_MAX = 400.0
VOICED_MIN_CORR = 0.4    # normierte (gefensterte) Autokorrelation am besten Lag; darunter stimmlos/Rauschen
ENERGY_GATE = 0.02       # Anteil der Energie des 95. Perzentils (nicht des Maximums: ein Knackser wäre sonst der Maßstab)
CURVE_POINTS = 120
SPOT_MIN_SEMITONES = 2.0  # kleinster Abstand (Halbtöne, Wort-Mittel) der als „Stelle“ genannt wird
_WORD_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")


def read_wav(source: Path | bytes) -> tuple[np.ndarray, int]:
    """Mono-Float-Signal und Abtastrate; Stereo wird gemittelt."""
    with wave.open(io.BytesIO(source) if isinstance(source, bytes) else str(source), "rb") as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"nur 16-Bit-WAV, nicht {8 * width} Bit")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    return x, rate


def pitch_track(x: np.ndarray, rate: int) -> np.ndarray:
    """F0 in Hz je 10 ms (NaN = stimmlos oder Pause)."""
    frame, hop = int(FRAME_S * rate), int(HOP_S * rate)
    if len(x) < frame:
        return np.full(0, np.nan)
    n = 1 + (len(x) - frame) // hop
    idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
    frames = x[idx] - x[idx].mean(axis=1, keepdims=True)
    energy = (frames ** 2).mean(axis=1)
    window = np.hanning(frame)
    fw = frames * window
    size = 1 << (2 * frame - 1).bit_length()
    spec = np.fft.rfft(fw, n=size)
    acf = np.fft.irfft(spec * np.conj(spec), n=size)[:, :frame]
    acf = acf / np.maximum(acf[:, :1], 1e-9)  # auf Lag 0 normiert
    lo, hi = int(rate / F0_MAX), int(rate / F0_MIN)
    seg = acf[:, lo:hi + 1]
    best = seg.argmax(axis=1)
    corr = seg[np.arange(n), best]
    lag = (best + lo).astype(np.float64)
    # parabolische Verfeinerung des Lags
    inner = (best > 0) & (best < seg.shape[1] - 1)
    i = np.where(inner)[0]
    if len(i):
        a, b, c = seg[i, best[i] - 1], seg[i, best[i]], seg[i, best[i] + 1]
        denom = a - 2 * b + c
        shift = np.where(np.abs(denom) > 1e-9, 0.5 * (a - c) / np.where(np.abs(denom) > 1e-9, denom, 1), 0.0)
        lag[i] += np.clip(shift, -1, 1)
    f0 = rate / lag
    voiced = (corr >= VOICED_MIN_CORR) & (energy >= ENERGY_GATE * np.percentile(energy, 95))
    f0[~voiced] = np.nan
    return _median_filter(f0, 5)


def _median_filter(f0: np.ndarray, width: int) -> np.ndarray:
    out = f0.copy()
    half = width // 2
    for k in range(len(f0)):
        win = f0[max(0, k - half):k + half + 1]
        win = win[~np.isnan(win)]
        if np.isnan(f0[k]) or len(win) < 2:
            continue
        out[k] = np.median(win)
    # vereinzelte stimmhafte Fenster (Knackser) löschen
    for k in range(len(out)):
        if not np.isnan(out[k]) and (k == 0 or np.isnan(out[k - 1])) and (k + 1 >= len(out) or np.isnan(out[k + 1])):
            out[k] = np.nan
    return out


def semitone_curve(f0: np.ndarray, points: int = CURVE_POINTS) -> list[float | None]:
    """Halbtöne relativ zum Median des Sprechers, zwischen erstem und letztem stimmhaften Fenster auf ``points`` gebracht."""
    voiced = np.where(~np.isnan(f0))[0]
    if len(voiced) < 3:
        return []
    span = f0[voiced[0]:voiced[-1] + 1]
    ref = np.nanmedian(span)
    st = 12.0 * np.log2(span / ref)
    edges = np.linspace(0, len(st), points + 1).astype(int)
    binned: list[float | None] = []
    for a, b in zip(edges[:-1], edges[1:]):
        chunk = st[a:max(b, a + 1)]
        chunk = chunk[~np.isnan(chunk)]
        binned.append(float(np.median(chunk)) if len(chunk) else None)
    # leichte Glättung (1-2-1) über stimmhafte Nachbarn: die Linie in der Leiste soll den Bogen zeigen, nicht jedes Zittern
    out: list[float | None] = []
    for k, v in enumerate(binned):
        if v is None:
            out.append(None)
            continue
        weights, total = 2.0 * v, 2.0
        for j, w in ((k - 1, 1.0), (k + 1, 1.0)):
            if 0 <= j < len(binned) and binned[j] is not None:
                weights += w * binned[j]
                total += w
        out.append(round(weights / total, 2))
    return out


def melody(source: Path | bytes, points: int = CURVE_POINTS) -> dict:
    x, rate = read_wav(source)
    f0 = pitch_track(x, rate)
    voiced = f0[~np.isnan(f0)]
    return {
        "curve": semitone_curve(f0, points),
        "median_hz": round(float(np.median(voiced)), 1) if len(voiced) else None,
        "range_semitones": round(float(12 * np.log2(np.percentile(voiced, 95) / np.percentile(voiced, 5))), 1) if len(voiced) >= 10 else None,
        "voiced_seconds": round(float(len(voiced) * HOP_S), 2),
    }


def _word_spans(words: list[str], curve: list[float | None]) -> list[tuple[int, int]]:
    """Schätzt je Wort einen Indexbereich der Kurve: Buchstabenanteil über dem stimmhaften Teil (es gibt keine
    Wortzeiten für die Piper-Referenz; für die eigene Aufnahme wird derselbe Schätzer genommen, damit beide Seiten
    gleich verzerrt sind). Kann ein Wort danebenliegen (Entscheidung 21)."""
    idx = [i for i, v in enumerate(curve) if v is not None]
    if not idx or not words:
        return []
    lo, hi = idx[0], idx[-1] + 1
    total = sum(len(w) for w in words) or 1
    spans, pos = [], 0
    for w in words:
        a = lo + round((hi - lo) * pos / total)
        pos += len(w)
        b = lo + round((hi - lo) * pos / total)
        spans.append((a, max(b, a + 1)))
    return spans


def spot(transcript: str, mine: list[float | None], reference: list[float | None]) -> dict | None:
    """Die eine Stelle mit dem größten Unterschied: Wort, Bereich auf der eigenen Kurve, ein Satz dazu.
    None, wenn beide Kurven überall nahe beieinander liegen (unter SPOT_MIN_SEMITONES)."""
    words = _WORD_RE.findall(transcript)
    spans_m, spans_r = _word_spans(words, mine), _word_spans(words, reference)
    if not spans_m or not spans_r:
        return None
    best = None
    for k, word in enumerate(words):
        vm = [v for v in mine[spans_m[k][0]:spans_m[k][1]] if v is not None]
        vr = [v for v in reference[spans_r[k][0]:spans_r[k][1]] if v is not None]
        if len(vm) < 2 or len(vr) < 2:
            continue
        m, r = float(np.mean(vm)), float(np.mean(vr))
        if best is None or abs(r - m) > best[0]:
            best = (abs(r - m), k, word, m, r)
    if best is None or best[0] < SPOT_MIN_SEMITONES:
        return None
    _, k, word, m, r = best
    ref_dir = "hoch" if r > 1 else "runter" if r < -1 else "ruhig"
    higher = m > r
    if ref_dir == "hoch":
        text = f"Bei »{word}« geht die Stimme hoch; bei dir " + ("noch höher." if higher else "bleibt sie unten.")
    elif ref_dir == "runter":
        text = f"Bei »{word}« geht die Stimme runter; bei dir " + ("bleibt sie oben." if higher else "noch tiefer.")
    else:
        text = f"Bei »{word}« bleibt die Stimme ruhig; bei dir geht sie " + ("hoch." if higher else "runter.")
    return {"word": word, "position": k, "from": spans_m[k][0], "to": spans_m[k][1], "mine": round(m, 1), "reference": round(r, 1), "text": text}
