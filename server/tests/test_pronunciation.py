import json
from datetime import datetime

from sprachdiktat.journal import Journal
from sprachdiktat.pipeline import Correction, DictationResult
from sprachdiktat.pronunciation import parse_assessment, summarize_day
from sprachdiktat.report import build_report_prompt


def fake_assess_factory(results_by_text):
    calls = []

    def assess(wav_path, text, lang="de"):
        calls.append((wav_path, text, lang))
        return results_by_text[text]

    assess.calls = calls
    return assess


OPENPRONOUNCE_JSON = {
    "score": 71.2,
    "transcribe": "ich habe das deployment getestet",
    "differences": {
        "phoneme_error_rate": 0.18,
        "word_error_rate": 0.2,
        "errors": [
            {"word": "ich", "expected_ipa": "ɪç", "actual_ipa": "ɪʃ", "confidence": 0.9,
             "phones": [{"expected": "ç", "actual": "ʃ", "type": "substitution"}]},
            {"word": "getestet", "expected_ipa": "ɡətɛstət", "actual_ipa": "ɡətɛstɛt", "confidence": 0.6,
             "phones": [{"expected": "ə", "actual": "ɛ", "type": "substitution"}]},
        ],
    },
}


def test_parse_assessment_extracts_word_and_phone_errors():
    a = parse_assessment(OPENPRONOUNCE_JSON)
    assert a.score == 71.2
    assert a.phoneme_error_rate == 0.18
    assert [e.word for e in a.errors] == ["ich", "getestet"]
    assert a.errors[0].expected == "ɪç" and a.errors[0].actual == "ɪʃ"
    assert a.errors[0].phone_subs == [("ç", "ʃ")]


def seed(journal, texts, day="2026-11-11"):
    for i, t in enumerate(texts):
        journal.record(
            DictationResult(transcript=t, english_markdown="x", english_html="<p>x</p>",
                            correction=Correction(reformulation=t), error_tags=[]),
            app="jira", field_kind="textarea", wav_bytes=b"RIFF" + bytes([i]),
            now=datetime.fromisoformat(f"{day}T1{i}:00:00+01:00"),
        )


def test_summarize_day_aggregates_recurring_sounds_and_words(tmp_path):
    journal = Journal(tmp_path)
    seed(journal, ["ich habe das getestet", "ich glaube das auch"])
    second = {
        "score": 80, "differences": {"phoneme_error_rate": 0.1, "errors": [
            {"word": "ich", "expected_ipa": "ɪç", "actual_ipa": "ɪʃ", "confidence": 0.8,
             "phones": [{"expected": "ç", "actual": "ʃ"}]},
        ]},
    }
    assess = fake_assess_factory({"ich habe das getestet": OPENPRONOUNCE_JSON, "ich glaube das auch": second})

    summary = summarize_day(journal, "2026-11-11", assess=assess)

    assert len(assess.calls) == 2
    assert assess.calls[0][0] == journal.audio_dir / journal.entries_for("2026-11-11")[0].audio_file
    assert summary.recordings == 2
    assert summary.top_phone_subs[0] == (("ç", "ʃ"), 2)
    assert summary.top_words[0] == ("ich", 2)
    assert 0.1 < summary.mean_phoneme_error_rate < 0.2

    saved = json.loads((tmp_path / "journal" / "aussprache-2026-11-11.json").read_text())
    assert saved["recordings"] == 2

    text = summary.as_prompt_text()
    assert "ç" in text and "ʃ" in text and "ich" in text


def test_summarize_day_skips_entries_without_audio_and_survives_failures(tmp_path):
    journal = Journal(tmp_path)
    seed(journal, ["satz eins", "satz zwei"])

    def assess(wav_path, text, lang="de"):
        if "eins" in text:
            raise RuntimeError("Modell kaputt")
        return {"score": 90, "differences": {"phoneme_error_rate": 0.05, "errors": []}}

    summary = summarize_day(journal, "2026-11-11", assess=assess)
    assert summary.recordings == 1
    assert summary.failed == 1
    assert summary.top_words == []


def test_report_prompt_includes_pronunciation_block_when_given(tmp_path):
    journal = Journal(tmp_path)
    seed(journal, ["ich habe das getestet"])
    assess = fake_assess_factory({"ich habe das getestet": OPENPRONOUNCE_JSON})
    summary = summarize_day(journal, "2026-11-11", assess=assess)
    prompt = build_report_prompt(journal.entries_for("2026-11-11"), pronunciation=summary)
    assert "Aussprache" in prompt
    assert "ç" in prompt


# --- Erkenner-Auswahl: HuBERT (Standard) mit Fallback OpenPronounce -------------------------------

from pathlib import Path

import pytest

from sprachdiktat import pronunciation as pron


def _both_available(monkeypatch, hubert=True, openpronounce=True):
    monkeypatch.setattr(pron, "hubert_available", lambda: hubert)
    monkeypatch.setattr(pron, "openpronounce_available", lambda: openpronounce)


def test_default_recognizer_is_hubert(monkeypatch):
    monkeypatch.delenv("MACHDAS_PRON_RECOGNIZER", raising=False)
    assert pron.recognizer() == "hubert"
    monkeypatch.setenv("MACHDAS_PRON_RECOGNIZER", "openpronounce")
    assert pron.recognizer() == "openpronounce"
    monkeypatch.setenv("MACHDAS_PRON_RECOGNIZER", "quatsch")
    with pytest.raises(ValueError):
        pron.recognizer()


def test_available_needs_any_recognizer_and_respects_switch(monkeypatch):
    monkeypatch.delenv("MACHDAS_PRONUNCIATION", raising=False)
    _both_available(monkeypatch, hubert=False, openpronounce=False)
    assert not pron.available()
    _both_available(monkeypatch, hubert=True, openpronounce=False)
    assert pron.available()
    monkeypatch.setenv("MACHDAS_PRONUNCIATION", "0")
    assert not pron.available()


def test_assess_uses_hubert_first_and_falls_back_to_openpronounce(monkeypatch):
    monkeypatch.delenv("MACHDAS_PRON_RECOGNIZER", raising=False)
    _both_available(monkeypatch)
    calls = []

    def hubert(wav, text, lang="de", timeout_s=300):
        calls.append("hubert")
        raise RuntimeError("Modell fehlt")

    def openpronounce(wav, text, lang="de", timeout_s=300):
        calls.append("openpronounce")
        return {"score": 1, "differences": {"phoneme_error_rate": 0.1, "errors": []}}

    monkeypatch.setattr(pron, "assess_with_hubert", hubert)
    monkeypatch.setattr(pron, "assess_with_openpronounce", openpronounce)
    data = pron.assess(Path("x.wav"), "text", "de")
    assert data["score"] == 1
    assert calls == ["hubert", "openpronounce"]


def test_assess_honours_setting_and_skips_missing_recognizer(monkeypatch):
    monkeypatch.setenv("MACHDAS_PRON_RECOGNIZER", "openpronounce")
    _both_available(monkeypatch)
    calls = []
    monkeypatch.setattr(pron, "assess_with_hubert", lambda *a, **k: calls.append("hubert"))
    monkeypatch.setattr(pron, "assess_with_openpronounce", lambda *a, **k: calls.append("openpronounce") or {"differences": {}})
    pron.assess(Path("x.wav"), "text")
    assert calls == ["openpronounce"]

    monkeypatch.delenv("MACHDAS_PRON_RECOGNIZER", raising=False)
    _both_available(monkeypatch, hubert=False, openpronounce=True)
    calls.clear()
    pron.assess(Path("x.wav"), "text")
    assert calls == ["openpronounce"]


def test_assess_raises_when_every_recognizer_fails(monkeypatch):
    monkeypatch.delenv("MACHDAS_PRON_RECOGNIZER", raising=False)
    _both_available(monkeypatch)

    def boom(*a, **k):
        raise RuntimeError("kaputt")

    monkeypatch.setattr(pron, "assess_with_hubert", boom)
    monkeypatch.setattr(pron, "assess_with_openpronounce", boom)
    with pytest.raises(RuntimeError):
        pron.assess(Path("x.wav"), "text")


def test_hubert_command_runs_cli_in_pron_venv(monkeypatch, tmp_path):
    seen = {}

    class Proc:
        returncode = 0
        stdout = 'Loading weights\n{"score": null, "recognizer": "x", "differences": {"errors": []}}\n'
        stderr = ""

    def run(cmd, **kw):
        seen["cmd"] = cmd
        return Proc()

    monkeypatch.setattr(pron.subprocess, "run", run)
    data = pron.assess_with_hubert(tmp_path / "a.wav", "Ich habe", lang="de")
    assert data["recognizer"] == "x"
    cmd = seen["cmd"]
    assert cmd[0] == str(pron.PRON_PY) and cmd[1] == str(pron.HUBERT_CLI)
    assert "--lang" in cmd and "de" in cmd and "--json" in cmd
    assert cmd[-2:] == [str(tmp_path / "a.wav"), "Ich habe"]


def test_summarize_day_records_recognizer_per_entry(tmp_path):
    journal = Journal(tmp_path)
    seed(journal, ["ich habe das getestet"])
    data = dict(OPENPRONOUNCE_JSON, recognizer="hubert-test")
    summarize_day(journal, "2026-11-11", assess=fake_assess_factory({"ich habe das getestet": data}))
    saved = json.loads((tmp_path / "journal" / "aussprache-2026-11-11.json").read_text())
    entry = next(iter(saved["entries"].values()))
    assert entry["recognizer"] == "hubert-test"
