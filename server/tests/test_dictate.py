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

    def complete(self, system: str, user: str, schema=None) -> str:
        self.calls.append((system, user))
        return json.dumps(
            {
                "english_markdown": "I tested the deployment today and found **two bugs**:\n\n- **Login**: fails\n- **Export**: slow",
                "correction": {
                    "reformulation": "Ich habe heute das Deployment getestet und zwei Fehler gefunden.",
                    "note": None,
                    "new_words": [
                        {"word": "der Fehler", "plural": "die Fehler", "meaning": "bug, error", "example": "zwei **Fehler** gefunden"}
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
    assert body["correction"]["new_words"][0]["example"] == "zwei **Fehler** gefunden"  # Satz aus der Umformulierung (Nr. 19)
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
    def complete(self, system, user, schema=None):
        return "Sorry, I cannot help with that."


def test_unparseable_llm_answer_gives_502_with_message(tmp_path):
    client = TestClient(create_app(transcriber=FakeTranscriber(), llm=GarbageLLM(), data_dir=tmp_path, pronunciation=False))
    response = post_dictate(client)
    assert response.status_code == 502
    assert "JSON" in response.json()["detail"]


def test_parse_llm_json_error_names_position_and_snippet():
    from sprachdiktat.pipeline import parse_llm_json

    with pytest.raises(ValueError, match=r"Zeichen \d+: …"):
        parse_llm_json('{"english_markdown": "er sagte "hallo" und ging"}')


class ProseLLM(FakeLLM):
    def complete(self, system: str, user: str, schema=None) -> str:
        self.calls.append((system, user))
        return json.dumps(
            {
                "english_markdown": "First sentence.\n\nSecond sentence.\n\nThird sentence.",
                "correction": {"reformulation": "Erster Satz.", "note": None, "new_words": []},
                "error_tags": [],
            }
        )


def test_chat_app_collapses_blank_lines_into_one_paragraph(tmp_path):
    client = TestClient(create_app(transcriber=FakeTranscriber(), llm=ProseLLM(), data_dir=tmp_path, pronunciation=False))
    body = post_dictate(client, app="gchat").json()
    assert body["english_markdown"] == "First sentence.\nSecond sentence.\nThird sentence."
    assert body["english_html"].count("<p>") == 1
    assert "<br" in body["english_html"]


def test_non_chat_app_keeps_paragraphs(tmp_path):
    client = TestClient(create_app(transcriber=FakeTranscriber(), llm=ProseLLM(), data_dir=tmp_path, pronunciation=False))
    body = post_dictate(client, app="gmail").json()
    assert "\n\n" in body["english_markdown"]
    assert body["english_html"].count("<p>") == 3


def test_chat_app_leaves_real_lists_alone():
    from sprachdiktat.pipeline import compact_for_chat

    md = "Intro:\n\n- one\n- two\n- three"
    assert compact_for_chat(md) == md


def test_chat_app_keeps_bold_heading_sections():
    from sprachdiktat.pipeline import compact_for_chat

    md = "Intro sentence.\n\n**Questions for HR**\n\nCan I stay part-time?"
    assert compact_for_chat(md) == md


def test_prompt_structures_long_text_and_forbids_nested_lists():
    from sprachdiktat.pipeline import SYSTEM_PROMPT

    assert "Nie verschachtelte Listen" in SYSTEM_PROMPT
    assert "Langer Text" in SYSTEM_PROMPT
    assert "IMMER ein einziger Absatz" not in SYSTEM_PROMPT


def test_chat_headings_become_bold_lines():
    from sprachdiktat.pipeline import headings_to_bold, markdown_to_html

    md = headings_to_bold("Intro.\n\n## Questions for HR\n\n- one\n- two")
    assert md == "Intro.\n\n**Questions for HR**\n\n- one\n- two"
    assert "<h2>" not in markdown_to_html(md, chat=True)


def test_list_directly_under_a_line_becomes_real_list():
    from sprachdiktat.pipeline import compact_for_chat, markdown_to_html

    md = "Intro.\n\n**I have two concerns:**\n- **One**: a\n- **Two**: b"
    html = markdown_to_html(compact_for_chat(md), chat=True)
    assert "<li><strong>One</strong>: a</li>" in html
    assert "<br />\n-" not in html


def test_chat_html_has_no_newlines_between_tags():
    from sprachdiktat.pipeline import markdown_to_html

    md = "Hi.\n\n**Questions**\n- **One**: a\n- **Two**: b"
    html = markdown_to_html(md, chat=True)
    assert html == "<p>Hi.</p><p><strong>Questions</strong></p><ul><li><strong>One</strong>: a</li><li><strong>Two</strong>: b</li></ul>"
    assert "<br />\n" in markdown_to_html("a\nb", chat=True)
    assert "</p>\n<p>" in markdown_to_html("a\n\nb", chat=False)
