import json

import pytest
from fastapi.testclient import TestClient

from sprachdiktat.app import create_app
from sprachdiktat.transcriber import Transcript, Word


class FakeTranscriber:
    def __init__(self, text="Ich habe heute das Deployment getestet und zwei Fehler gefunden."):
        self.text = text
        self.received = []

    def transcribe(self, wav_bytes: bytes) -> Transcript:
        self.received.append(wav_bytes)
        words = [Word(w, 0.95) for w in self.text.split()]
        return Transcript(text=self.text, words=words)


class FakeLLM:
    def __init__(self):
        self.calls = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return json.dumps(
            {
                "english_markdown": "I tested the deployment today and found **two bugs**:\n\n- **Login**: fails\n- **Export**: slow",
                "correction": {
                    "reformulation": "Ich habe heute das Deployment getestet und zwei Fehler gefunden.",
                    "note": None,
                    "new_words": [
                        {"word": "der Fehler", "plural": "die Fehler", "meaning": "bug, error"}
                    ],
                },
                "error_tags": [],
            }
        )


@pytest.fixture
def parts(tmp_path):
    transcriber = FakeTranscriber()
    llm = FakeLLM()
    app = create_app(transcriber=transcriber, llm=llm, data_dir=tmp_path, pronunciation=False)
    return TestClient(app), transcriber, llm


def post_dictate(client, app="gmail", field_kind="contenteditable"):
    return client.post(
        "/dictate",
        files={"audio": ("rec.wav", b"RIFF-fake-wav", "audio/wav")},
        data={"app": app, "field_kind": field_kind},
    )


def test_dictate_returns_transcript_translation_and_correction(parts):
    client, transcriber, llm = parts
    response = post_dictate(client)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["transcript"] == transcriber.text
    assert body["english_markdown"].startswith("I tested the deployment")
    assert "<strong>two bugs</strong>" in body["english_html"]
    assert "<li>" in body["english_html"]
    assert body["correction"]["reformulation"].startswith("Ich habe heute")
    assert body["correction"]["new_words"][0]["word"] == "der Fehler"
    assert transcriber.received == [b"RIFF-fake-wav"]


def test_dictate_passes_transcript_and_app_context_to_llm(parts):
    client, transcriber, llm = parts
    post_dictate(client, app="jira", field_kind="textarea")
    system, user = llm.calls[0]
    assert transcriber.text in user
    assert "jira" in user.lower()


def test_empty_transcript_skips_llm_and_returns_nothing_to_insert(tmp_path):
    transcriber = FakeTranscriber(text="")
    llm = FakeLLM()
    client = TestClient(create_app(transcriber=transcriber, llm=llm, data_dir=tmp_path, pronunciation=False))
    body = post_dictate(client).json()
    assert body["english_markdown"] == ""
    assert body["english_html"] == ""
    assert llm.calls == []
    assert not (tmp_path / "journal" / "entries.jsonl").exists()


class GarbageLLM:
    def complete(self, system, user):
        return "Sorry, I cannot help with that."


def test_unparseable_llm_answer_gives_502_with_message(tmp_path):
    client = TestClient(create_app(transcriber=FakeTranscriber(), llm=GarbageLLM(), data_dir=tmp_path, pronunciation=False))
    response = post_dictate(client)
    assert response.status_code == 502
    assert "JSON" in response.json()["detail"]
