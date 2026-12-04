import json

from fastapi.testclient import TestClient

from sprachdiktat.app import create_app
from tests.test_dictate import FakeLLM, FakeTranscriber, post_dictate


def make_client(tmp_path, llm=None):
    llm = llm or FakeLLM()
    app = create_app(transcriber=FakeTranscriber(), llm=llm, data_dir=tmp_path, pronunciation=False)
    return TestClient(app), llm


def test_dictation_is_written_to_journal_files(tmp_path):
    client, _ = make_client(tmp_path)
    body = post_dictate(client).json()

    entries = [json.loads(l) for l in (tmp_path / "journal" / "entries.jsonl").read_text().splitlines()]
    assert len(entries) == 1
    assert entries[0]["id"] == body["id"]
    assert entries[0]["transcript"].startswith("Ich habe heute")
    assert entries[0]["correction"]["reformulation"]
    assert entries[0]["app"] == "gmail"

    daily = list((tmp_path / "journal").glob("20*.md"))
    assert len(daily) == 1
    text = daily[0].read_text()
    assert "Ich habe heute das Deployment" in text
    assert "der Fehler" in text
    assert "– „zwei **Fehler** gefunden“" in text  # Beispielsatz im Tagebuch

    vocab = (tmp_path / "journal" / "vokabeln.md").read_text()
    assert "der Fehler" in vocab and "bug, error" in vocab

    audio_files = list((tmp_path / "audio").glob("*.wav"))
    assert len(audio_files) == 1
    assert audio_files[0].read_bytes() == b"RIFF-fake-wav"


def test_recent_vocabulary_is_passed_to_next_prompt(tmp_path):
    client, llm = make_client(tmp_path)
    post_dictate(client)
    post_dictate(client)
    _, second_user_prompt = llm.calls[1]
    assert "der Fehler" in second_user_prompt


def test_today_endpoint_lists_entries_newest_first(tmp_path):
    client, _ = make_client(tmp_path)
    first = post_dictate(client).json()["id"]
    second = post_dictate(client).json()["id"]
    body = client.get("/journal/today").json()
    assert [e["id"] for e in body["entries"]] == [second, first]
    assert body["entries"][0]["english_markdown"].startswith("I tested")
