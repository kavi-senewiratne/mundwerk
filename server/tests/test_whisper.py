from pathlib import Path

import pytest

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
