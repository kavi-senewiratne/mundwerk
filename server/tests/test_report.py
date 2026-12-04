import json
from datetime import datetime

from fastapi.testclient import TestClient

from sprachdiktat.app import create_app
from sprachdiktat.journal import Journal
from sprachdiktat.pipeline import Correction, DictationResult, NewWord
from sprachdiktat.report import build_report_prompt, generate_report
from tests.test_dictate import FakeTranscriber


class ReportLLM:
    def __init__(self):
        self.calls = []

    def complete(self, system, user, schema=None):
        self.calls.append((system, user))
        return "# Tagesbericht\n\n## Häufigste Fehler\n\n- **Artikel**: 2× (z. B. „die Deployment“)\n\n## Woran arbeiten\n\n1. Artikel bei Anglizismen\n"


def seed(journal: Journal, day="2026-11-11"):
    for i, (tags, words) in enumerate(
        [
            (["artikel"], [NewWord("die Anmeldung", "login", "die Anmeldungen")]),
            (["artikel", "satzstellung"], []),
            ([], [NewWord("mühsam", "tedious")]),
        ]
    ):
        journal.record(
            DictationResult(
                transcript=f"Satz {i} mit die Deployment",
                english_markdown=f"Sentence {i}",
                english_html=f"<p>Sentence {i}</p>",
                correction=Correction(reformulation=f"Satz {i} mit dem Deployment", new_words=words),
                error_tags=tags,
            ),
            app="jira",
            field_kind="textarea",
            now=datetime.fromisoformat(f"{day}T1{i}:00:00+01:00"),
        )


def test_prompt_contains_all_entries_and_tag_counts(tmp_path):
    journal = Journal(tmp_path)
    seed(journal)
    prompt = build_report_prompt(journal.entries_for("2026-11-11"))
    assert "Satz 0 mit die Deployment" in prompt
    assert "Satz 2" in prompt
    assert "artikel: 2" in prompt
    assert "satzstellung: 1" in prompt
    assert "die Anmeldung" in prompt


def test_generate_report_writes_markdown_file(tmp_path):
    journal = Journal(tmp_path)
    seed(journal)
    llm = ReportLLM()
    path = generate_report(journal, llm, "2026-11-11", notify=False, with_pronunciation=False)
    assert path == tmp_path / "journal" / "bericht-2026-11-11.md"
    text = path.read_text()
    assert "Häufigste Fehler" in text
    assert "Artikel" in text


def test_generate_report_without_entries_writes_nothing(tmp_path):
    journal = Journal(tmp_path)
    llm = ReportLLM()
    assert generate_report(journal, llm, "2026-11-11", notify=False, with_pronunciation=False) is None
    assert llm.calls == []


def test_report_endpoints(tmp_path):
    journal = Journal(tmp_path)
    seed(journal, day=datetime.now().astimezone().date().isoformat())
    llm = ReportLLM()
    client = TestClient(create_app(transcriber=FakeTranscriber(), llm=llm, data_dir=tmp_path, pronunciation=False))

    assert client.get("/report/today").status_code == 404

    r = client.post("/report/generate")
    assert r.status_code == 200, r.text
    assert "Häufigste Fehler" in r.json()["markdown"]

    r = client.get("/report/today")
    assert r.status_code == 200
    assert "<h2>Häufigste Fehler</h2>" in r.json()["html"]
