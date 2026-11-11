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
