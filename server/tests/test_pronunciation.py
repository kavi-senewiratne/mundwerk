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
