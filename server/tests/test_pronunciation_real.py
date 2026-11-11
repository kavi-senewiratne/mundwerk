"""Echter OpenPronounce-Lauf auf der Piper-Testaufnahme (perfekte TTS-Aussprache → wenige Fehler)."""

from pathlib import Path

import pytest

from sprachdiktat import pronunciation as pron

FIXTURES = Path(__file__).parent / "fixtures"
TEXT = "Ich habe heute das Deployment getestet und zwei Fehler gefunden. Der Login funktioniert nicht und der Export ist sehr langsam."


@pytest.mark.slow
def test_openpronounce_on_tts_fixture_reports_few_errors():
    if not pron.available():
        pytest.skip("OpenPronounce nicht installiert (.venv-pron)")
    data = pron.assess_with_openpronounce(FIXTURES / "deployment_de.wav", TEXT, lang="de")
    a = pron.parse_assessment(data)
    print("\nSCORE:", a.score, "PER:", a.phoneme_error_rate)
    for e in a.errors:
        print("  ", e.word, e.expected, "->", e.actual, e.phone_subs)
    assert a.phoneme_error_rate is not None
    assert a.phoneme_error_rate < 0.35  # TTS-Stimme: deutlich unter „schlecht“
    assert len(a.errors) <= 6


@pytest.mark.slow
def test_hubert_on_tts_fixture_beats_openpronounce_clearly():
    """HuBERT German IPA v2 (echtes Modell, CPU) gegen OpenPronounce auf derselben perfekten TTS-Aufnahme."""
    if not pron.hubert_available():
        pytest.skip("HuBERT-Erkenner nicht installiert (.venv-pron)")
    hubert = pron.parse_assessment(pron.assess_with_hubert(FIXTURES / "deployment_de.wav", TEXT, lang="de"))
    print("\nHuBERT PER:", hubert.phoneme_error_rate, [(e.word, e.expected, e.actual) for e in hubert.errors])
    assert hubert.recognizer == "q1805/hubert_large-german-IPA-v2"
    assert hubert.phoneme_error_rate is not None
    assert hubert.phoneme_error_rate < 0.08  # gemessen: 0.031
    assert len(hubert.errors) <= 1  # TTS-Stimme: praktisch keine Wortbefunde

    if pron.openpronounce_available():
        openpron = pron.parse_assessment(pron.assess_with_openpronounce(FIXTURES / "deployment_de.wav", TEXT, lang="de"))
        print("OpenPronounce PER:", openpron.phoneme_error_rate)
        assert hubert.phoneme_error_rate < openpron.phoneme_error_rate / 2  # gemessen: 0.031 vs 0.255


@pytest.mark.slow
def test_default_assess_uses_hubert(monkeypatch):
    if not pron.hubert_available():
        pytest.skip("HuBERT-Erkenner nicht installiert (.venv-pron)")
    monkeypatch.delenv("MACHDAS_PRON_RECOGNIZER", raising=False)
    data = pron.assess(FIXTURES / "deployment_de.wav", TEXT, lang="de")
    assert data["recognizer"].startswith("q1805/hubert")
