"""Echte Kette: WAV → Whisper (GPU) → Claude (CLI) → Tagebuch. Läuft nur mit -m ''."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sprachdiktat.app import create_app
from sprachdiktat.claude_cli import ClaudeCLI
from sprachdiktat.whisper import WhisperTranscriber

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.slow
def test_real_dictation_end_to_end(tmp_path):
    app = create_app(transcriber=WhisperTranscriber(), llm=ClaudeCLI(), data_dir=tmp_path)
    client = TestClient(app)
    wav = (FIXTURES / "deployment_de.wav").read_bytes()

    r = client.post(
        "/dictate",
        files={"audio": ("rec.wav", wav, "audio/wav")},
        data={"app": "jira", "field_kind": "textarea"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    print("\nTRANSKRIPT:", body["transcript"])
    print("ENGLISCH:\n", body["english_markdown"])
    print("KORREKTUR:", body["correction"])
    print("TAGS:", body["error_tags"])

    assert "deployment" in body["transcript"].lower()
    assert "deploy" in body["english_markdown"].lower()
    assert "export" in body["english_markdown"].lower()
    assert body["correction"]["reformulation"]
    assert body["id"]
    assert (tmp_path / "audio" / f"{body['id']}.wav").read_bytes() == wav
    assert body["id"] in (tmp_path / "journal" / "entries.jsonl").read_text()
