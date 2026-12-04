"""Sofort-Aussprachehinweise: Analyse im Hintergrund nach jedem Diktat, Abruf pro Eintrag."""

import threading
import time
from datetime import datetime

from fastapi.testclient import TestClient

from sprachdiktat import pronunciation as pron
from sprachdiktat.app import create_app
from sprachdiktat.journal import Journal
from sprachdiktat.pipeline import Correction, DictationResult
from tests.test_dictate import FakeLLM, FakeTranscriber, post_dictate
from tests.test_pronunciation import OPENPRONOUNCE_JSON


def test_live_findings_keep_only_confident_word_errors():
    out = pron.live_findings(dict(OPENPRONOUNCE_JSON, recognizer="hubert-test"))
    assert out["recognizer"] == "hubert-test"
    assert out["phoneme_error_rate"] == 0.18
    assert [f["word"] for f in out["findings"]] == ["ich"]  # getestet hat confidence 0.5 < 0.6
    f = out["findings"][0]
    assert (f["word"], f["expected"], f["actual"], f["confidence"], f["phone_subs"]) == ("ich", "ɪç", "ɪʃ", 0.9, [["ç", "ʃ"]])
    assert f["hint"] == "Das »ch« wie in »ich« klang wie »sch«."


def record(journal, text="ich habe das getestet", wav=b"RIFFx"):
    return journal.record(
        DictationResult(transcript=text, english_markdown="x", english_html="<p>x</p>",
                        correction=Correction(reformulation=text), error_tags=[]),
        app="jira", field_kind="textarea", wav_bytes=wav, now=datetime.now().astimezone(),
    )


def test_worker_analyses_in_background_and_writes_result_file(tmp_path):
    journal = Journal(tmp_path)
    gate = threading.Event()
    seen = []

    def assess(wav_path, text, lang="de"):
        seen.append((wav_path, text, lang))
        gate.wait(5)
        return OPENPRONOUNCE_JSON

    worker = pron.PronunciationWorker(journal, assess=assess)
    entry = record(journal)
    assert worker.status(entry.id) == "unknown"
    assert worker.submit(entry) is True
    assert worker.status(entry.id) == "pending"
    gate.set()
    assert worker.wait(timeout=5)
    assert worker.status(entry.id) == "done"
    assert seen[0] == (journal.audio_dir / entry.audio_file, "ich habe das getestet", "de")
    result = worker.result(entry.id)
    assert result["id"] == entry.id
    assert [f["word"] for f in result["findings"]] == ["ich"]
    assert (tmp_path / "journal" / "aussprache" / f"{entry.id}.json").exists()


def test_worker_records_failure_instead_of_dying(tmp_path):
    journal = Journal(tmp_path)

    def assess(wav_path, text, lang="de"):
        raise RuntimeError("Modell fehlt")

    worker = pron.PronunciationWorker(journal, assess=assess)
    first = record(journal)
    worker.submit(first)
    assert worker.wait(timeout=5)
    assert worker.status(first.id) == "done"
    assert worker.result(first.id)["findings"] == [] and "Modell fehlt" in worker.result(first.id)["error"]
    # danach geht es weiter
    worker.assess = lambda *a, **k: OPENPRONOUNCE_JSON
    second = record(journal)
    worker.submit(second)
    assert worker.wait(timeout=5)
    assert worker.result(second.id)["findings"]


def test_worker_skips_entries_without_audio(tmp_path):
    journal = Journal(tmp_path)
    worker = pron.PronunciationWorker(journal, assess=lambda *a, **k: OPENPRONOUNCE_JSON)
    entry = record(journal, wav=None)
    assert worker.submit(entry) is False
    assert worker.status(entry.id) == "unknown"


def test_dictate_queues_analysis_and_endpoint_serves_pending_then_result(tmp_path):
    gate = threading.Event()

    def assess(wav_path, text, lang="de"):
        gate.wait(5)
        return OPENPRONOUNCE_JSON

    journal = Journal(tmp_path)
    worker = pron.PronunciationWorker(journal, assess=assess)
    client = TestClient(create_app(transcriber=FakeTranscriber(), llm=FakeLLM(), data_dir=tmp_path, pronunciation_worker=worker))
    entry_id = post_dictate(client).json()["id"]

    r = client.get(f"/entries/{entry_id}/pronunciation")
    assert r.status_code == 202 and r.json()["status"] == "pending"
    gate.set()
    assert worker.wait(timeout=5)
    r = client.get(f"/entries/{entry_id}/pronunciation")
    assert r.status_code == 200
    assert r.json()["findings"][0]["word"] == "ich"
    assert client.get("/entries/gibt-es-nicht/pronunciation").status_code == 404


def test_endpoint_404_when_pronunciation_disabled(tmp_path):
    client = TestClient(create_app(transcriber=FakeTranscriber(), llm=FakeLLM(), data_dir=tmp_path, pronunciation=False))
    entry_id = post_dictate(client).json()["id"]
    assert client.get(f"/entries/{entry_id}/pronunciation").status_code == 404
    assert not (tmp_path / "journal" / "aussprache").exists() or not list((tmp_path / "journal" / "aussprache").iterdir())


# --- Verständliche Hinweise -----------------------------------------------------------------------

def finding(word, expected, actual, phones, confidence=1.0, phone_distance=None, foreign=False):
    return {"word": word, "expected_ipa": expected, "actual_ipa": actual, "confidence": confidence,
            "phone_distance": phone_distance if phone_distance is not None else sum(1 for p in phones if p["expected"] != p["heard"]),
            "foreign": foreign, "phones": phones}


def test_describe_phone_uses_german_example_words():
    assert pron.describe_phone("ç") == "»ch« (wie in »ich«)"
    assert pron.describe_phone("x") == "»ch« (wie in »ach«)"
    assert pron.describe_phone("ʃ") == "»sch«"
    assert pron.describe_phone("ə") == "»e« (unbetont, wie in »bitte«)"
    assert pron.describe_phone("aɪ") == "»ei«"
    assert pron.describe_phone("ʔ") == "/ʔ/"  # unbekannt: Lautschrift bleibt


def test_hint_text_explains_substitutions_in_plain_german():
    data = {"differences": {"errors": [finding("nachrichten", "naxrɪçtən", "nakɾɪstən", [
        {"expected": "n", "heard": "n"}, {"expected": "a", "heard": "a"}, {"expected": "x", "heard": "k"},
        {"expected": "r", "heard": "ɾ"}, {"expected": "ɪ", "heard": "ɪ"}, {"expected": "ç", "heard": "s"},
        {"expected": "t", "heard": "t"}, {"expected": "ə", "heard": "ə"}, {"expected": "n", "heard": "n"}])]}}
    out = pron.live_findings(data)
    f = out["findings"][0]
    assert f["hint"] == "Das »ch« wie in »ach« klang wie »k«."  # ein Befund je Wort; der zweite (ç→s) bleibt in phone_subs
    assert f["focus"] == {"expected": "»ch« wie in »ach«", "heard": "»k«", "phone": "x"}
    assert f["phone_subs"] == [["x", "k"], ["ç", "s"]]  # r/ɾ sind dasselbe r, kein Befund


def test_hint_text_mentions_missing_sounds():
    data = {"differences": {"errors": [finding("hallo", "halo", "lo", [
        {"expected": "h", "heard": ""}, {"expected": "a", "heard": ""}, {"expected": "l", "heard": "l"}, {"expected": "o", "heard": "o"}])]}}
    f = pron.live_findings(data)["findings"][0]
    assert f["hint"] == "Nicht zu hören: »h«."
    assert f["focus"] == {"expected": "»h«", "heard": None, "phone": "h"}
    assert f["missing"] == ["h", "a"]


def test_live_findings_skip_foreign_and_unrecognised_words():
    data = {"differences": {"errors": [
        finding("folks", "fɔlks", "ɪvɔxs", [{"expected": "f", "heard": "ɪ"}, {"expected": "ɔ", "heard": "v"},
                                             {"expected": "l", "heard": "ɔ"}, {"expected": "k", "heard": "x"}, {"expected": "s", "heard": "s"}]),
        finding("up", "up", "ɾd", [{"expected": "u", "heard": "ɾ"}, {"expected": "p", "heard": "d"}]),
        finding("login", "lɒɡɪn", "lɔkɪn", [{"expected": "l", "heard": "l"}, {"expected": "ɒ", "heard": "ɔ"},
                                            {"expected": "ɡ", "heard": "k"}, {"expected": "ɪ", "heard": "ɪ"}, {"expected": "n", "heard": "n"}], foreign=True),
        finding("ich", "ɪç", "ɪʃ", [{"expected": "ɪ", "heard": "ɪ"}, {"expected": "ç", "heard": "ʃ"}]),
    ]}}
    out = pron.live_findings(data)
    assert [f["word"] for f in out["findings"]] == ["ich"]
    assert out["skipped"] == {"foreign": ["login"], "unrecognised": ["folks", "up"], "name": []}
    assert out["findings"][0]["hint"] == "Das »ch« wie in »ich« klang wie »sch«."


def test_live_findings_skip_words_that_stand_verbatim_in_the_english_text():
    """Namen und englische Wörter (Kevin, RoboPark, on) stehen wörtlich im englischen Text; espeak erwartet
    für sie deutsche Laute, die niemand spricht (Vorfall 2026-12-04: »Kevin« v→m, »on« o→ɾ als Befunde)."""
    transcript = "Ich habe mit Kevin über RoboPark und die Fläche gesprochen."
    english = "I talked to Kevin about RoboPark and the area."
    data = {"differences": {"errors": [
        dict(finding("kevin", "kevɪn", "kɛmən", [{"expected": "v", "heard": "m"}]), position=3),
        dict(finding("robopark", "ʁoboparg", "ʁobopɜrk", [{"expected": "a", "heard": "ɜ"}]), position=5),
        dict(finding("fläche", "flɛçə", "flɛʃə", [{"expected": "ç", "heard": "ʃ"}]), position=8),
        dict(finding("die", "diː", "də", [{"expected": "iː", "heard": "ə"}]), position=7),  # „die“ ≠ englisches „the“
    ]}}
    out = pron.live_findings(data, transcript, english)
    assert [f["word"] for f in out["findings"]] == ["fläche", "die"]
    assert out["skipped"]["name"] == ["kevin", "robopark"]
    # ohne Transkript/Englisch bleibt alles beim Alten
    assert [f["word"] for f in pron.live_findings(data)["findings"]] == ["kevin", "robopark", "fläche", "die"]


def test_day_summary_prompt_text_describes_sounds():
    s = pron.DaySummary(date="2026-11-11", recordings=1, failed=0, mean_phoneme_error_rate=0.1,
                        top_phone_subs=[(("ç", "ʃ"), 2)], top_words=[], examples=[])
    assert "/ç/ (»ch« (wie in »ich«)) → /ʃ/ (»sch«): 2×" in s.as_prompt_text()


# --- Übungstipps, unbekannte Laute, Tagesbericht ----------------------------------------------------

def test_practice_tip_per_expected_sound():
    assert pron.practice_tip("ç") == "Für »ch« wie in »ich«: Zungenrücken hoch zum Gaumen, Luft leise zischen lassen, keine Stimme."
    assert pron.practice_tip("ɾ") == pron.practice_tip("r")
    assert pron.practice_tip("ʔ") is None


def test_finding_carries_one_tip_per_distinct_sound():
    data = {"differences": {"errors": [finding("ich", "ɪç", "ɪʃ", [{"expected": "ɪ", "heard": "ɪ"}, {"expected": "ç", "heard": "ʃ"}])]}}
    f = pron.live_findings(data)["findings"][0]
    assert f["tips"] == ["Für »ch« wie in »ich«: Zungenrücken hoch zum Gaumen, Luft leise zischen lassen, keine Stimme."]


def test_unknown_sounds_are_left_out_of_the_hint():
    data = {"differences": {"errors": [finding("top", "tɑp", "ɛʔp", [
        {"expected": "t", "heard": "ɛ"}, {"expected": "ɑ", "heard": "ʔ"}, {"expected": "p", "heard": "p"}], phone_distance=2)]}}
    f = pron.live_findings(data)["findings"][0]
    assert f["hint"] == "Das »t« klang wie »e« kurz, wie in »Bett«."  # Klassenwechsel, aber nichts Besseres da
    assert f["tips"] == []


def test_hint_falls_back_when_nothing_describable_remains():
    data = {"differences": {"errors": [finding("ah", "ʔa", "ɐa", [{"expected": "ʔ", "heard": "ɐ"}, {"expected": "a", "heard": "a"}], phone_distance=1)]}}
    f = pron.live_findings(data)["findings"][0]
    assert f["hint"] == "Klang anders als erwartet."


def test_day_summary_prompt_uses_plain_language_examples():
    s = pron.DaySummary(date="2026-11-11", recordings=1, failed=0, mean_phoneme_error_rate=0.1,
                        top_phone_subs=[(("ç", "ʃ"), 2)], top_words=[("ich", 2)],
                        examples=[{"word": "ich", "expected": "ɪç", "actual": "ɪʃ", "hint": "Das »ch« (wie in »ich«) klang wie »sch«."}])
    text = s.as_prompt_text()
    assert "- ich: 2× – Das »ch« (wie in »ich«) klang wie »sch«." in text
    assert "Übungstipp" in text and "Zungenrücken" in text


def test_focus_prefers_a_real_sound_swap_over_alignment_artefacts():
    """Vorfall 2026-12-04: „mit“ bekam »Das »t« klang wie »e«; nicht zu hören: »i«« – zwei Befunde, der erste ein
    Zuordnungsfehler. Die Leiste zeigt nur den fehlenden Vokal; bei „Fläche“ nur die Vertauschung ch→sch."""
    mit = finding("mit", "mɪt", "me", [{"expected": "m", "heard": "m"}, {"expected": "ɪ", "heard": ""}, {"expected": "t", "heard": "e"}])
    f = pron.live_findings({"differences": {"errors": [mit]}})["findings"][0]
    assert f["focus"] == {"expected": "»i« kurz, wie in »bitte«", "heard": None, "phone": "ɪ"}
    assert f["hint"] == "Nicht zu hören: »i« kurz, wie in »bitte«."
    assert pron.short_label("ç") == "»ch« wie in »ich«"

