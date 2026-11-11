"""HuBERT-Laut-Erkenner: Zerlegung der IPA-Ausgabe, Vergleich mit espeak, JSON wie OpenPronounce.

Reine Python-Logik (kein Modell, keine Phonemisierung), läuft in der Server-venv.
"""

from sprachdiktat import pron_hubert as ph
from sprachdiktat.pronunciation import parse_assessment


def test_split_phones_keeps_diphthongs_and_affricates_and_drops_stress():
    words = ph.split_phones("hɔøtəˈ tsvaɪˈ dɔøtʃ feˈːlɜ")
    assert words == [["h", "ɔø", "t", "ə"], ["ts", "v", "aɪ"], ["d", "ɔø", "tʃ"], ["f", "e", "l", "ɜ"]]


def test_split_phones_drops_junk_tokens_and_empty_words():
    assert ph.split_phones("  [ɪç]  «»  ") == [["ɪ", "ç"]]


def test_clean_group_removes_language_switch_markers_and_length():
    assert ph.clean_group(["(en)", "l", "ˈɒ", "ɡ", "ɪ", "n", "(de)"]) == ["l", "ɒ", "ɡ", "ɪ", "n"]
    assert ph.clean_group(["h", "ɑː", "b", "ə"]) == ["h", "ɑ", "b", "ə"]


def test_edit_opcodes_matches_levenshtein_semantics():
    assert ph.edit_opcodes(list("abc"), list("abc")) == [("equal", 0, 3, 0, 3)]
    ops = ph.edit_opcodes(list("ɪç"), list("ɪʃ"))
    assert ops == [("equal", 0, 1, 0, 1), ("replace", 1, 2, 1, 2)]
    assert ph.edit_distance(list("kitten"), list("sitting")) == 3


EXPECTED = (["ich", "habe", "das", "getestet"],
            [["ɪ", "ç"], ["h", "ɑ", "b", "ə"], ["d", "a", "s"], ["ɡ", "ə", "t", "ɛ", "s", "t", "ə", "t"]])


def test_compare_perfect_reading_reports_no_errors():
    heard = [p for g in EXPECTED[1] for p in g]
    diff = ph.compare(*EXPECTED, heard)
    assert diff["phoneme_error_rate"] == 0
    assert diff["errors"] == []
    assert diff["words_with_errors"] == []
    assert diff["expected_phones"] == EXPECTED[1]
    assert diff["heard_phones"] == heard


def test_compare_reports_substituted_phone_in_openpronounce_shape():
    # „getestet“ mit zwei Abweichungen (ə→ɛ, t→d); eine allein bliebe wie bei OpenPronounce unter der Schwelle
    heard = ["ɪ", "ʃ", "h", "ɑ", "b", "ə", "d", "a", "s", "ɡ", "ə", "t", "ɛ", "s", "t", "ɛ", "d"]
    diff = ph.compare(*EXPECTED, heard)
    assert 0 < diff["phoneme_error_rate"] < 0.2
    assert diff["words_with_errors"] == ["ich", "getestet"]
    ich = diff["errors"][0]
    assert ich["word"] == "ich" and ich["expected"] == "ɪç" and ich["actual"] == "ɪʃ"
    assert ich["position"] == 0 and ich["phone_distance"] == 1
    assert 0 < ich["confidence"] <= 1
    assert [(p["expected"], p["heard"]) for p in ich["phones"]] == [("ɪ", "ɪ"), ("ç", "ʃ")]
    assert ich["phones"][0]["confidence"] == 0 and ich["phones"][1]["confidence"] == 1

    a = parse_assessment({"score": None, "differences": diff})
    assert a.errors[0].phone_subs == [("ç", "ʃ")]
    assert a.errors[1].phone_subs == [("ə", "ɛ"), ("t", "d")]


def test_compare_single_missing_final_phone_is_not_reported():
    # „habe“ ohne Schwa: eine Auslassung am Wortende zählt halb -> unter der Schwelle (wie OpenPronounce)
    heard = ["ɪ", "ç", "h", "ɑ", "b", "d", "a", "s", "ɡ", "ə", "t", "ɛ", "s", "t", "ə", "t"]
    diff = ph.compare(*EXPECTED, heard)
    assert diff["words_with_errors"] == []


def test_compare_missing_word_is_reported_with_empty_actual():
    heard = ["ɪ", "ç", "d", "a", "s", "ɡ", "ə", "t", "ɛ", "s", "t", "ə", "t"]
    diff = ph.compare(*EXPECTED, heard)
    assert diff["words_with_errors"] == ["habe"]
    assert diff["errors"][0]["actual"] == ""


def test_compare_scales_confidence_by_posterior_plausibility():
    # Der Erkenner hörte ʃ, hielt ç dort aber für plausibel -> keine sichere Abweichung.
    heard = ["ɪ", "ʃ", "h", "ɑ", "b", "ə", "d", "a", "s", "ɡ", "ə", "t", "ɛ", "s", "t", "ə", "t"]
    plausible = {("ç", 1): 0.5}  # (erwarteter Laut, Index des gehörten Lauts) -> Posterior
    diff = ph.compare(*EXPECTED, heard, plausibility=lambda phone, heard_indices: plausible.get((phone, min(heard_indices)), 0.0))
    assert diff["words_with_errors"] == []


def test_result_json_has_openpronounce_top_level_keys():
    heard = [p for g in EXPECTED[1] for p in g]
    data = ph.build_result(*EXPECTED, heard, transcribe="ɪç hɑːbə das ɡətɛstət", lang="de")
    assert set(data) >= {"score", "transcribe", "language", "recognizer", "differences"}
    assert data["score"] is None and data["language"] == "de"
    assert data["recognizer"] == ph.MODEL_ID
    assert parse_assessment(data).phoneme_error_rate == 0


def test_compare_marks_words_that_espeak_phonemized_as_foreign():
    words = ["der", "login"]
    groups = [["d", "ɛ", "ɾ"], ["l", "ɒ", "ɡ", "ɪ", "n"]]
    heard = ["d", "ɛ", "ɾ", "l", "ɔ", "k", "ɪ", "n"]
    diff = ph.compare(words, groups, heard, foreign_positions={1})
    assert diff["errors"][0]["word"] == "login" and diff["errors"][0]["foreign"] is True


def test_clean_group_reports_language_switch():
    assert ph.is_foreign(["(en)", "l", "ˈɒ", "ɡ", "ɪ", "n", "(de)"]) is True
    assert ph.is_foreign(["h", "ɑː", "b", "ə"]) is False


def test_espeak_question_marks_are_dropped_like_the_model_does():
    # espeak-ng 1.51 liefert für „durch“ „d ?? ç“; HuBERT v2 (auf denselben Labels trainiert) hört „dç“.
    assert ph.clean_group(["d", "??", "ç"]) == ["d", "ç"]
    assert ph.is_foreign(["d", "??", "ç"]) is False
