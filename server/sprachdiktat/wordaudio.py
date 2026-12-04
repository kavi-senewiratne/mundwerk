"""Wort-Audio für die Aussprache-Karte: dein Wort aus der Aufnahme und die richtige Aussprache (Piper-TTS).

Die Seitenleiste zeigt je auffälligem Wort zwei Knöpfe, »Du« und »Richtig« (Nutzerwunsch 2026-12-04).
»Du« ist ein Ausschnitt der gespeicherten Aufnahme (Wortzeiten aus den CTC-Frames des Erkenners, mit etwas
Luft davor und danach), »Richtig« spricht Piper mit der deutschen Stimme Thorsten; Ergebnisse werden je Wort
unter ``journal/aussprache/stimme/`` gespeichert.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Callable

log = logging.getLogger("sprachdiktat.wordaudio")

PAD_BEFORE = 0.12
PAD_AFTER = 0.18
MIN_SECONDS = 0.25  # kürzer wäre nur ein Klick

# sys.executable nicht auflösen: der Symlink zeigt auf das System-Python, piper liegt neben dem venv-Python.
PIPER_BIN = Path(sys.executable).parent / "piper"
if not PIPER_BIN.exists() and shutil.which("piper"):
    PIPER_BIN = Path(shutil.which("piper"))
DEFAULT_VOICE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "de_DE-thorsten-medium.onnx"
LENGTH_SCALE = "1.15"  # etwas langsamer als Piper-Standard, zum Nachsprechen


def clip_wav(wav_path: Path, start: float, end: float, pad_before: float = PAD_BEFORE, pad_after: float = PAD_AFTER) -> bytes:
    """Ausschnitt ``start``–``end`` (Sekunden) aus einer PCM-WAV-Datei, als vollständige WAV-Bytes."""
    with wave.open(str(wav_path), "rb") as w:
        rate, total = w.getframerate(), w.getnframes()
        a = max(0, int((start - pad_before) * rate))
        b = min(total, int((end + pad_after) * rate))
        if b - a < MIN_SECONDS * rate:
            b = min(total, a + int(MIN_SECONDS * rate))
        if b <= a:
            raise ValueError("leerer Ausschnitt")
        w.setpos(a)
        frames = w.readframes(b - a)
        channels, width = w.getnchannels(), w.getsampwidth()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(frames)
    return buf.getvalue()


def find_voice() -> Path | None:
    env = os.environ.get("MACHDAS_TTS_VOICE")
    for cand in ([Path(env).expanduser()] if env else []) + [DEFAULT_VOICE]:
        if cand.exists() and cand.with_suffix(".onnx.json").exists():
            return cand
    return None


def _piper(voice: Path, text: str, out_path: Path) -> None:
    cmd = [str(PIPER_BIN), "-m", str(voice), "-c", str(voice.with_suffix(".onnx.json")), "-f", str(out_path),
           "--length-scale", LENGTH_SCALE]
    proc = subprocess.run(cmd, input=text + "\n", text=True, capture_output=True, timeout=60)
    if proc.returncode != 0 or not out_path.exists():
        raise RuntimeError(f"piper: {proc.stderr.strip()[-300:] or proc.returncode}")


class Speaker:
    """Spricht einzelne Wörter und merkt sich jedes Ergebnis als WAV-Datei."""

    def __init__(self, cache_dir: Path, voice: Path | None = None,
                 run: Callable[[Path, str, Path], None] | None = None):
        self.cache_dir = Path(cache_dir)
        self.voice = voice or find_voice()
        self._run = run or _piper

    def available(self) -> bool:
        return self.voice is not None and (self._run is not _piper or PIPER_BIN.exists())

    def path_for(self, text: str) -> Path:
        key = hashlib.sha1(f"{self.voice}\0{text}".encode("utf-8")).hexdigest()[:16]
        return self.cache_dir / f"{key}.wav"

    def say(self, text: str) -> bytes:
        if not self.available():
            raise RuntimeError("Keine Stimme verfügbar (Piper oder Stimmdatei fehlt)")
        path = self.path_for(text)
        if not path.exists():
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part.wav")
            self._run(self.voice, text, tmp)
            tmp.replace(path)
            log.info("Referenz gesprochen: %r -> %s", text, path.name)
        return path.read_bytes()
