"""Wort-Audio: dein Wort aus der Aufnahme (»Du«) und die richtige Aussprache (»Richtig«, Piper)."""

import io
import json
import struct
import wave
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from sprachdiktat import pron_hubert as ph
from sprachdiktat import pronunciation as pron
from sprachdiktat.app import create_app
from sprachdiktat.journal import Journal
from sprachdiktat.pipeline import Correction, DictationResult
from sprachdiktat.wordaudio import Speaker, clip_wav
from tests.test_dictate import FakeLLM, FakeTranscriber
from tests.test_pron_hubert import EXPECTED


def pcm_wav(seconds: float, rate: int = 16000) -> bytes:
    """Mono-16-Bit-WAV, Abtastwert = laufende Nummer (so lässt sich der Ausschnitt nachprüfen)."""
    n = int(seconds * rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", i % 32000) for i in range(n)))
    return buf.getvalue()


def samples(data: bytes) -> list[int]:
    with wave.open(io.BytesIO(data), "rb") as w:
        raw = w.readframes(w.getnframes())
    return list(struct.unpack(f"<{len(raw) // 2}h", raw))


# --- Erkenner liefert Wortzeiten -------------------------------------------------------------------

def test_compare_adds_word_times_from_heard_frame_spans():
    heard = ["ɪ", "ʃ", "h", "a", "b", "ə"]  # »ich« -> ɪʃ, »habe« passt
    spans = [(10, 12), (12, 15), (20, 22), (22, 25), (25, 27), (27, 30)]
    diff = ph.compare(*EXPECTED, heard, heard_spans=spans)
    err = diff["errors"][0]
    assert err["word"] == "ich" and err["position"] == 0
    assert (err["start"], err["end"]) == (0.2, 0.3)  # Frames 10–15 × 20 ms


def test_compare_without_spans_has_no_times():
    diff = ph.compare(*EXPECTED, ["ɪ", "ʃ", "h", "a", "b", "ə"])
    assert "start" not in diff["errors"][0]


def test_live_findings_pass_position_and_times_through():
    data = {"differences": {"errors": [{"word": "ich", "position": 3, "start": 1.2, "end": 1.5, "expected": "ɪç",
                                        "actual": "ɪʃ", "confidence": 0.9, "phones": [{"expected": "ç", "heard": "ʃ"}]}]}}
    f = pron.live_findings(data)["findings"][0]
    assert (f["position"], f["start"], f["end"]) == (3, 1.2, 1.5)


# --- Ausschnitt -------------------------------------------------------------------------------------

def test_clip_wav_cuts_word_with_padding(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(pcm_wav(3.0))
    out = samples(clip_wav(wav, 1.0, 1.5, pad_before=0.1, pad_after=0.2))
    assert out[0] == int(0.9 * 16000) and len(out) == int(0.8 * 16000)


def test_clip_wav_clamps_to_file_and_keeps_a_minimum_length(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(pcm_wav(1.0))
    assert samples(clip_wav(wav, 0.0, 0.05))[0] == 0  # nicht vor den Anfang
    assert len(samples(clip_wav(wav, 0.5, 0.5, pad_before=0, pad_after=0))) == int(0.25 * 16000)
    assert samples(clip_wav(wav, 0.9, 5.0))[-1] == 15999  # nicht hinter das Ende


# --- Stimme -----------------------------------------------------------------------------------------

def test_speaker_runs_tts_once_per_word_and_caches(tmp_path):
    calls = []

    def fake_run(voice, text, out):
        calls.append(text)
        out.write_bytes(pcm_wav(0.3))

    sp = Speaker(tmp_path / "stimme", voice=Path("/stimme.onnx"), run=fake_run)
    assert sp.available()
    first = sp.say("Nachrichten")
    assert sp.say("Nachrichten") == first and calls == ["Nachrichten"]
    sp.say("hören")
    assert calls == ["Nachrichten", "hören"]
    assert len(list((tmp_path / "stimme").glob("*.wav"))) == 2 and not list((tmp_path / "stimme").glob("*.part.wav"))


def test_speaker_without_voice_is_unavailable(tmp_path, monkeypatch):
    monkeypatch.delenv("MACHDAS_TTS_VOICE", raising=False)
    monkeypatch.setattr("sprachdiktat.wordaudio.DEFAULT_VOICE", tmp_path / "fehlt.onnx")
    assert Speaker(tmp_path, run=lambda *a: None).available() is False


# --- Endpunkte --------------------------------------------------------------------------------------

def make(tmp_path, findings, speaker=None):
    journal = Journal(tmp_path)
    entry = journal.record(
        DictationResult(transcript="Hallo, kannst du mich hören? Die Nachrichten sind da.", english_markdown="x",
                        english_html="<p>x</p>", correction=Correction(reformulation="x"), error_tags=[]),
        app="jira", field_kind="textarea", wav_bytes=pcm_wav(3.0), now=datetime.now().astimezone(),
    )
    worker = pron.PronunciationWorker(journal, assess=lambda *a, **k: {})
    worker.dir.mkdir(parents=True, exist_ok=True)
    (worker.dir / f"{entry.id}.json").write_text(json.dumps({"id": entry.id, "findings": findings}), encoding="utf-8")
    spoken = []

    def fake_run(voice, text, out):
        spoken.append(text)
        out.write_bytes(pcm_wav(0.4))

    speaker = speaker or Speaker(tmp_path / "stimme", voice=Path("/stimme.onnx"), run=fake_run)
    app = create_app(transcriber=FakeTranscriber(), llm=FakeLLM(), data_dir=tmp_path, pronunciation_worker=worker, speaker=speaker)
    return TestClient(app), entry, spoken


def test_word_endpoints_serve_my_clip_and_the_reference(tmp_path):
    client, entry, spoken = make(tmp_path, [{"word": "nachrichten", "position": 6, "start": 2.0, "end": 2.5, "hint": "x"}])
    r = client.get(f"/entries/{entry.id}/words/6/mine.wav")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert samples(r.content)[0] == int((2.0 - 0.12) * 16000)
    r = client.get(f"/entries/{entry.id}/words/6/reference.wav")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert spoken == ["Nachrichten"]  # Schreibweise aus dem Transkript, nicht die Kleinschreibung des Erkenners
    assert client.get(f"/entries/{entry.id}/words/2/mine.wav").status_code == 404  # kein Befund dort
    assert client.get("/entries/gibt-es-nicht/words/6/mine.wav").status_code == 404


def test_word_endpoints_404_without_times_or_voice(tmp_path, monkeypatch):
    monkeypatch.delenv("MACHDAS_TTS_VOICE", raising=False)
    monkeypatch.setattr("sprachdiktat.wordaudio.DEFAULT_VOICE", tmp_path / "fehlt.onnx")
    mute = Speaker(tmp_path / "stimme", run=lambda *a: None)
    client, entry, _ = make(tmp_path, [{"word": "nachrichten", "position": 6, "hint": "x"}], speaker=mute)
    assert client.get(f"/entries/{entry.id}/words/6/mine.wav").status_code == 404
    assert client.get(f"/entries/{entry.id}/words/6/reference.wav").status_code == 404
