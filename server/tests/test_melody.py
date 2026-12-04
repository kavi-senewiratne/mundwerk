"""Satzmelodie: Tonhöhenkurve aus numpy-Autokorrelation (Entscheidung 20, 2026-12-04)."""
import io
import json
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from sprachdiktat import melody
from sprachdiktat.app import create_app
from sprachdiktat.journal import Journal
from sprachdiktat.pipeline import Correction, DictationResult
from sprachdiktat.wordaudio import Speaker
from tests.test_dictate import FakeLLM, FakeTranscriber


def tone_wav(f_start: float, f_end: float, seconds: float = 1.5, rate: int = 16000, silence: float = 0.3) -> bytes:
    """Gleitender Ton mit Stille davor und danach, als 16-Bit-WAV."""
    t = np.arange(0, seconds, 1 / rate)
    f = f_start + (f_end - f_start) * t / seconds
    x = 0.5 * np.sin(2 * np.pi * np.cumsum(f) / rate)
    pad = np.zeros(int(silence * rate))
    x = np.concatenate([pad, x, pad])
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def test_pitch_track_finds_a_rising_tone_and_ignores_silence():
    x, rate = melody.read_wav(tone_wav(120, 180))
    f0 = melody.pitch_track(x, rate)
    voiced = f0[~np.isnan(f0)]
    assert 1.2 <= len(voiced) * melody.HOP_S <= 1.6          # nur der Ton, nicht die Stille
    assert 115 <= voiced[:10].mean() <= 130 and 165 <= voiced[-10:].mean() <= 185


def test_curve_is_in_semitones_around_the_speaker_median():
    m = melody.melody(tone_wav(120, 180), points=10)
    curve = m["curve"]
    assert len(curve) == 10 and None not in curve
    assert curve[0] < -2.5 and curve[-1] > 2.0            # 120 → 180 Hz sind 7 Halbtöne, Mitte ≈ 0
    assert abs(curve[4] + curve[5]) < 1.0
    assert 140 <= m["median_hz"] <= 160 and 5.0 <= m["range_semitones"] <= 7.5


def test_silence_gives_an_empty_curve():
    assert melody.melody(tone_wav(100, 100, seconds=0.0, silence=0.5))["curve"] == []


def make(tmp_path, speaker=None):
    journal = Journal(tmp_path)
    entry = journal.record(
        DictationResult(transcript="Hallo, hörst du mich?", english_markdown="x", english_html="<p>x</p>",
                        correction=Correction(reformulation="x"), error_tags=[]),
        app="jira", field_kind="textarea", wav_bytes=tone_wav(110, 140), now=datetime.now().astimezone(),
    )
    spoken = []

    def fake_run(voice, text, out):
        spoken.append(text)
        out.write_bytes(tone_wav(130, 100))

    speaker = speaker or Speaker(tmp_path / "stimme", voice=Path("/stimme.onnx"), run=fake_run)
    app = create_app(transcriber=FakeTranscriber(), llm=FakeLLM(), data_dir=tmp_path, pronunciation=False, speaker=speaker)
    return TestClient(app), entry, spoken


def test_sentence_endpoints_serve_recording_reference_and_melody(tmp_path):
    client, entry, spoken = make(tmp_path)
    assert client.get(f"/entries/{entry.id}/sentence/mine.wav").status_code == 200
    r = client.get(f"/entries/{entry.id}/sentence/reference.wav")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert spoken == ["Hallo, hörst du mich?"]  # Transkript, nicht die Umformulierung

    m = client.get(f"/entries/{entry.id}/melody").json()
    assert len(m["mine"]["curve"]) == melody.CURVE_POINTS and len(m["reference"]["curve"]) == melody.CURVE_POINTS
    assert "spot" in m                                                  # Nr. 21: Stelle (hier None oder dict)
    assert m["mine"]["curve"][0] < m["mine"]["curve"][-1]            # steigend
    assert m["reference"]["curve"][0] > m["reference"]["curve"][-1]  # fallend
    assert json.loads((tmp_path / "journal" / "aussprache" / "melodie" / f"{entry.id}.json").read_text())["id"] == entry.id
    assert client.get("/entries/gibt-es-nicht/melody").status_code == 404


def test_melody_404_without_voice(tmp_path, monkeypatch):
    monkeypatch.setattr("sprachdiktat.wordaudio.DEFAULT_VOICE", tmp_path / "fehlt.onnx")
    client, entry, _ = make(tmp_path, speaker=Speaker(tmp_path / "stimme", run=lambda *a: None))
    assert client.get(f"/entries/{entry.id}/sentence/mine.wav").status_code == 200
    assert client.get(f"/entries/{entry.id}/sentence/reference.wav").status_code == 404
    assert client.get(f"/entries/{entry.id}/melody").status_code == 404


def test_spot_names_the_word_where_the_reference_rises_and_mine_stays_flat():
    # Drei Wörter, Referenz geht beim mittleren Wort hoch, die eigene Kurve bleibt bei null.
    ref = [0.0] * 4 + [4.0] * 4 + [0.0] * 4
    mine = [None, None] + [0.0] * 12 + [None, None]   # Stille vorn und hinten: die Spanne wird daraus geschätzt
    s = melody.spot("Wir klären das", mine, ref)
    assert s["word"] == "klären" and s["position"] == 1
    assert s["from"] == 5 and s["to"] == 11            # Buchstabenanteil 3/12 … 9/12 über Index 2…14
    assert s["text"] == "Bei »klären« geht die Stimme hoch; bei dir bleibt sie unten."


def test_spot_wordings_for_falling_and_flat_reference():
    ref_down = [0.0] * 4 + [-4.0] * 4 + [0.0] * 4
    assert melody.spot("Wir klären das", [0.0] * 12, ref_down)["text"] == "Bei »klären« geht die Stimme runter; bei dir bleibt sie oben."
    mine_up = [0.0] * 4 + [4.0] * 4 + [0.0] * 4
    assert melody.spot("Wir klären das", mine_up, [0.0] * 12)["text"] == "Bei »klären« bleibt die Stimme ruhig; bei dir geht sie hoch."


def test_spot_is_none_when_curves_are_close_or_empty():
    assert melody.spot("Wir klären das", [0.0] * 12, [1.0] * 12) is None   # unter SPOT_MIN_SEMITONES
    assert melody.spot("Wir klären das", [], [1.0] * 12) is None
    assert melody.spot("", [0.0] * 12, [4.0] * 12) is None
