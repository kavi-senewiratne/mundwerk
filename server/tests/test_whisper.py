from pathlib import Path

import pytest

import sprachdiktat.whisper as whisper_mod
from sprachdiktat.whisper import WhisperTranscriber

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def whisper():
    return WhisperTranscriber(model_size="large-v3")


@pytest.mark.slow
def test_transcribes_german_test_recording(whisper):
    wav = (FIXTURES / "deployment_de.wav").read_bytes()
    result = whisper.transcribe(wav)
    text = result.text.lower()
    assert "deployment" in text
    assert "zwei fehler" in text
    assert "export" in text
    assert len(result.words) >= 15
    assert all(0.0 <= w.probability <= 1.0 for w in result.words)


@pytest.mark.slow
def test_silence_gives_empty_transcript(whisper):
    import io

    import numpy as np
    import soundfile as sf

    buf = io.BytesIO()
    sf.write(buf, np.zeros(16000 * 2, dtype="float32"), 16000, format="WAV")
    result = whisper.transcribe(buf.getvalue())
    assert result.text.strip() == ""


def test_falls_back_to_cpu_when_gpu_backend_is_unusable(monkeypatch):
    """Treiber-Mismatch (2026-12-04): float16 auf CUDA schlägt fehl, dann lieber CPU/int8 als kein Diktat."""
    import types
    attempts = []

    class FakeModel:
        def __init__(self, size, device, compute_type):
            attempts.append((device, compute_type))
            if device != "cpu":
                raise ValueError("Requested float16 compute type, but the target device or backend do not support efficient float16 computation.")

    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))
    monkeypatch.setattr(whisper_mod, "_preload_cuda_libs", lambda: None)
    t = WhisperTranscriber(model_size="large-v3")
    assert attempts == [("auto", "float16"), ("cpu", "int8")] and t.device == "cpu"
