"""Laut-Erkenner für die Aussprache-Analyse: HuBERT German IPA v2 statt des mehrsprachigen XLSR-Modells.

Läuft als eigene CLI in ``server/.venv-pron`` (CPU-Torch, transformers, phonemizer) und liefert
dasselbe JSON wie ``openpronounce --json``: ``differences.errors[]`` mit ``word``, ``expected``,
``actual`` und ``phones[expected/heard/confidence]``, dazu ``differences.phoneme_error_rate``.
``pronunciation.py`` wechselt deshalb nur den Befehl.

Ablauf: Audio -> HuBERT (CTC, greedy) -> IPA-Zeichenkette mit Wortgrenzen -> Laute (Diphthonge,
Affrikaten zusammenfassen) ; Text -> espeak-ng (``de``) -> erwartete Laute pro Wort ;
globale Levenshtein-Zuordnung der Lautfolgen -> Laute pro Wort -> Wortbefunde wie bei OpenPronounce
(Schwellen, Auslassung/Zusatz am Wortende halb gewichtet, Plausibilität aus den Posteriors).

Modell: q1805/hubert_large-german-IPA-v2 (Hugging Face, Lizenz CC BY-NC 4.0 – nur private,
nicht-kommerzielle Nutzung). Die reine Vergleichslogik hier braucht weder Torch noch espeak und
ist in der Server-venv testbar.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import unicodedata
from functools import lru_cache
from typing import Callable, NamedTuple

log = logging.getLogger("pron_hubert")

MODEL_ID = os.environ.get("MACHDAS_HUBERT_MODEL", "q1805/hubert_large-german-IPA-v2")
SAMPLING_RATE = 16000

# Mehrzeichen-Laute, die espeak-ng für Deutsch als ein Phon ausgibt. Gehörte und erwartete
# Zeichenketten werden mit derselben Liste zerlegt, damit beide Seiten gleich segmentiert sind.
MULTI_CHAR_PHONES = ("aɪ", "aʊ", "ɔø", "ɔʏ", "ɔɪ", "tʃ", "dʒ", "ts", "pf")
# Betonung, Länge und Zeichen, die keine Laute sind (das Modell-Vokabular enthält etwas Satzzeichen-Müll).
# »?«: espeak-ng 1.51 hat für »ur« vor Konsonant keinen IPA-Laut (»durch« -> »d ?? ç«). HuBERT v2 wurde
# auf genau diesen Labels trainiert und hört dort ebenfalls nichts (»dç«), also passt die Erwartung ohne »?«.
DROP_CHARS = set("ˈˌː[]«»¡—“”…ʲ|?")
_MARKER_RE = re.compile(r"^\(\w+\)$")  # phonemizer-Sprachwechsel wie "(en)" ... "(de)"
_WORD_RE = re.compile(r"\b[\w']+\b")

# Schwellen: bis 2026-12-04 wie OpenPronounce (40 % der Laute oder zwei Laute; Abweichung zählt null, sobald das
# Modell dem erwarteten Laut >= 5 % gibt). Damit fiel »Fläche« -> /flɛʃə/ (ç 11,7 % plausibel) nie auf. Jetzt: ein
# Wort gilt als auffällig ab 20 % abweichender Laute oder einem Laut, der mit >= 0,6 sicher abweicht (Summe der
# Laut-Sicherheiten); die Plausibilität schwächt linear bis 50 % ab (ç mit 11,7 % -> Laut-Sicherheit 0,77 -> Befund).
PHONE_ERROR_THRESHOLD = 0.2
PHONE_ERROR_MIN_EDITS = 0.6
FINAL_EXTRA_COST = 0.25
FINAL_DELETION_COST = 0.5
PHONE_PLAUSIBLE_POSTERIOR = 0.5
# Strenger nur bei Vertauschungen (2026-12-04, Nutzer: „strenger sein, mehr Wörter korrigieren“): ein anderer Laut
# an der Stelle (ch -> k, ng -> n) ist fast immer echter Akzent, ein fehlender Laut (Schwa, End-t, r) meist
# Erkenner-Rauschen; die Piper-Referenz liefert bei schärferen Auslassungs-Schwellen sofort Fehlalarme, bei
# schärferen Vertauschungs-Schwellen keinen. Darum: Vertauschung ab Sicherheit 0,3, Plausibilität erst ab 80 %
# entlastend; Auslassungen bleiben bei 0,6 / 50 %.
PHONE_SWAP_MIN_EDITS = 0.3
PHONE_SWAP_PLAUSIBLE_POSTERIOR = 0.8
# HuBERT-large: 320 Abtastwerte je CTC-Frame bei 16 kHz = 20 ms. Daraus werden die Wortzeiten für die Seitenleiste.
FRAME_SECONDS = 0.02


# --- Zerlegung in Laute -----------------------------------------------------------------------------

def _segment(chars: list[str]) -> list[list[int]]:
    """Gruppiert Zeichen zu Lauten: Index-Listen in ``chars`` (Mehrzeichen-Laute, kombinierende Zeichen)."""
    groups: list[list[int]] = []
    i = 0
    while i < len(chars):
        c = chars[i]
        if c in DROP_CHARS or c.isspace():
            i += 1
            continue
        if unicodedata.combining(c) and groups:
            groups[-1].append(i)
            i += 1
            continue
        for multi in MULTI_CHAR_PHONES:
            n = len(multi)
            if "".join(chars[i:i + n]) == multi:
                groups.append(list(range(i, i + n)))
                i += n
                break
        else:
            groups.append([i])
            i += 1
    return groups


def _phones_of(chars: list[str]) -> list[str]:
    return ["".join(chars[i] for i in g) for g in _segment(chars)]


def split_phones(ipa: str) -> list[list[str]]:
    """IPA-Zeichenkette mit Leerzeichen als Wortgrenzen -> Laute pro Wort (leere Wörter entfallen)."""
    words = [_phones_of(list(w)) for w in ipa.split()]
    return [w for w in words if w]


def is_foreign(phones: list[str]) -> bool:
    """espeak hat für dieses Wort die Sprache gewechselt (»(en) … (de)«): kein deutsches Wort."""
    return any(_MARKER_RE.match(p) for p in phones)


def clean_group(phones: list[str]) -> list[str]:
    """Erwartete Laute eines Wortes aus phonemizer: Marker weg, dann wie die gehörten Laute neu zerlegen."""
    return _phones_of(list("".join(p for p in phones if not _MARKER_RE.match(p))))


# --- Levenshtein ------------------------------------------------------------------------------------

def _edit_path(a: list, b: list) -> list[tuple[str, int, int]]:
    n, m = len(a), len(b)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        d[i][0] = i
    for j in range(1, m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
    ops = []
    i, j = n, m
    while i or j:
        if i and j and d[i][j] == d[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            ops.append(("equal" if a[i - 1] == b[j - 1] else "replace", i - 1, j - 1))
            i, j = i - 1, j - 1
        elif i and d[i][j] == d[i - 1][j] + 1:
            ops.append(("delete", i - 1, j))
            i -= 1
        else:
            ops.append(("insert", i, j - 1))
            j -= 1
    ops.reverse()
    return ops


def edit_distance(a: list, b: list) -> int:
    return sum(1 for tag, _, _ in _edit_path(a, b) if tag != "equal")


def edit_opcodes(a: list, b: list) -> list[tuple[str, int, int, int, int]]:
    """Blöcke ``(tag, i1, i2, j1, j2)`` wie ``Levenshtein.opcodes``: gleiche Tags zusammengefasst."""
    blocks: list[list] = []
    for tag, i, j in _edit_path(a, b):
        di, dj = (tag != "insert"), (tag != "delete")
        if blocks and blocks[-1][0] == tag:
            blocks[-1][2] += di
            blocks[-1][4] += dj
        else:
            blocks.append([tag, i, i + di, j, j + dj])
    return [tuple(b) for b in blocks]


def _align(expected: list[str], heard: list[str]) -> list[set[int]]:
    """Erwarteter Laut-Index -> gehörte Indizes (Einschübe hängen am vorigen Laut), wie OpenPronounce."""
    alignment: list[set[int]] = [set() for _ in expected]
    for tag, i1, i2, j1, j2 in edit_opcodes(expected, heard):
        if tag == "equal":
            for k, l in zip(range(i1, i2), range(j1, j2)):
                alignment[k].add(l)
        elif tag == "replace":
            len_i, len_j = i2 - i1, j2 - j1
            for k in range(i1, i2):
                start = j1 + int((k - i1) * len_j / len_i)
                end = j1 + int((k - i1 + 1) * len_j / len_i)
                alignment[k].update(range(start, end) if start != end else [min(start, j2 - 1)])
        elif tag == "insert":
            k = i1 - 1 if i1 > 0 else i1
            if k < len(alignment):
                alignment[k].update(range(j1, j2))
    return alignment


# --- Vergleich ---------------------------------------------------------------------------------------

Plausibility = Callable[[str, list[int]], float]


def _phone_reports(group, actual, matched, plausibility: Plausibility | None, neighbours):
    """Pro erwartetem Laut ``{expected, heard, confidence}``; confidence = wie sicher der Laut abweicht."""
    local = _align(group, actual)
    reports = []
    last = len(group) - 1
    for k, expected in enumerate(group):
        heard_idx = sorted(local[k])
        heard = [actual[j] for j in heard_idx]
        swap = False
        if heard == [expected]:
            cost = 0.0
        elif expected in heard:
            cost = FINAL_EXTRA_COST if k == last else 1.0
        elif heard:
            cost = 1.0
            swap = True  # anderer Laut an der Stelle: strenger bewertet als eine Auslassung
        else:
            cost = FINAL_DELETION_COST if k == last else 1.0
        confidence = cost
        if cost and plausibility is not None:
            if heard_idx:
                global_idx = [matched[j] for j in heard_idx]
            else:
                previous = [matched[j] for kk in range(k) for j in local[kk]]
                following = [matched[j] for kk in range(k + 1, len(group)) for j in local[kk]]
                global_idx = [max(previous) if previous else neighbours[0], min(following) if following else neighbours[1]]
                global_idx = [i for i in global_idx if i is not None]
            plausible = plausibility(expected, global_idx) if global_idx else 0.0
            relief = PHONE_SWAP_PLAUSIBLE_POSTERIOR if swap else PHONE_PLAUSIBLE_POSTERIOR
            confidence = cost * (1.0 - min(1.0, plausible / relief))
        reports.append({"expected": expected, "heard": "".join(heard), "confidence": round(confidence, 3), "swap": swap})
    return reports


def compare(words: list[str], groups: list[list[str]], heard: list[str],
            plausibility: Plausibility | None = None, heard_confidence: list[float] | None = None,
            foreign_positions: set[int] | None = None, heard_spans: list[tuple[int, int]] | None = None) -> dict:
    """Vergleicht gehörte Laute mit den erwarteten pro Wort; Ergebnis im Format von ``differences``.

    ``plausibility(phone, heard_indices)`` liefert optional, wie plausibel ``phone`` an der Stelle der
    gehörten Laute war (Posterior 0-1); hohe Plausibilität schwächt den Befund ab (wie OpenPronounce).
    ``heard_spans`` (Frame-Bereich je gehörtem Laut) ergibt je Befund ``start``/``end`` in Sekunden, damit
    die Seitenleiste das Wort aus der Aufnahme abspielen kann.
    """
    expected = [p for g in groups for p in g]
    per = edit_distance(expected, heard) / len(expected) if expected else (1.0 if heard else 0.0)
    alignment = _align(expected, heard)

    errors, words_with_errors = [], []
    offset = 0
    for position, (word, group) in enumerate(zip(words, groups)):
        if not group:
            continue
        indices = range(offset, offset + len(group))
        offset += len(group)
        matched = sorted(set().union(*(alignment[i] for i in indices)))
        actual = [heard[j] for j in matched]
        distance = edit_distance(group, actual)
        if not distance:
            continue
        before = [j for i in range(indices[0]) for j in alignment[i]]
        after = [j for i in range(indices[-1] + 1, len(expected)) for j in alignment[i]]
        neighbours = (max(before) if before else None, min(after) if after else None)
        reports = _phone_reports(group, actual, matched, plausibility, neighbours)
        edits = sum(r["confidence"] for r in reports)
        swaps = sum(r["confidence"] for r in reports if r["swap"])
        if edits / len(group) >= PHONE_ERROR_THRESHOLD or edits >= PHONE_ERROR_MIN_EDITS or swaps >= PHONE_SWAP_MIN_EDITS:
            error = {
                "position": position,
                "word": word,
                "expected": "".join(group),
                "actual": "".join(actual),
                "actual_word": "",
                "phone_distance": distance,
                "confidence": round(min(1.0, max(edits / len(group), edits / PHONE_ERROR_MIN_EDITS, swaps / PHONE_SWAP_MIN_EDITS)), 3),
                "foreign": position in (foreign_positions or ()),
                "phones": reports,
            }
            if heard_spans and matched:
                error["start"] = round(min(heard_spans[j][0] for j in matched) * FRAME_SECONDS, 3)
                error["end"] = round(max(heard_spans[j][1] for j in matched) * FRAME_SECONDS, 3)
            errors.append(error)
            words_with_errors.append(word)
    return {
        "expected_phones": [list(g) for g in groups],
        "heard_phones": list(heard),
        "heard_phones_confidence": [round(c, 3) for c in (heard_confidence or [1.0] * len(heard))],
        "phoneme_error_rate": round(per, 4),
        "errors": errors,
        "words_with_errors": words_with_errors,
    }


def build_result(words, groups, heard, transcribe: str, lang: str, model_id: str = MODEL_ID, **kw) -> dict:
    """Gesamtergebnis im Format von ``openpronounce --json`` (ohne Gesamtnote und Prosodie)."""
    differences = compare(words, groups, heard, **kw)
    differences["feedback"] = ("Abweichende Wörter: " + ", ".join(differences["words_with_errors"])
                               if differences["words_with_errors"] else "Keine abweichenden Wörter.")
    differences["transcribe"] = transcribe
    return {
        "score": None,
        "transcribe": transcribe,
        "language": lang,
        "recognizer": model_id,
        "differences": differences,
    }


# --- Erwartete Laute (espeak-ng über phonemizer) --------------------------------------------------------

@lru_cache(maxsize=1024)
def expected_phones(text: str, lang: str = "de") -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...], frozenset[int]]:
    """``(Wörter, Laute pro Wort, Positionen fremdsprachiger Wörter)`` aus espeak-ng."""
    from phonemizer import phonemize
    from phonemizer.separator import Separator

    words = tuple(w.lower() for w in _WORD_RE.findall(text))
    if not words:
        return (), (), frozenset()
    sep = Separator(phone=" ", word=" | ", syllable="")
    try:
        out = phonemize(" ".join(words), language=lang, backend="espeak", strip=True,
                        preserve_punctuation=False, with_stress=False, separator=sep)
        raw = [g.split() for g in out.split("|")]
        if len(raw) != len(words):
            raise ValueError(f"{len(words)} Wörter, aber {len(raw)} Lautgruppen")
    except Exception as e:  # noqa: BLE001 - einzeln phonemisieren
        log.debug("Phonemisierung im Block fehlgeschlagen (%s), einzeln", e)
        raw = []
        for w in words:
            try:
                raw.append(phonemize(w, language=lang, backend="espeak", strip=True, preserve_punctuation=False,
                                     with_stress=False, separator=Separator(phone=" ", word="", syllable="")).split())
            except Exception:  # noqa: BLE001
                raw.append([])
    foreign = frozenset(i for i, g in enumerate(raw) if is_foreign(g))
    return words, tuple(tuple(clean_group(g)) for g in raw), foreign


# --- Erkennung (HuBERT, CTC) ---------------------------------------------------------------------------

class Recognition(NamedTuple):
    transcribe: str          # IPA mit Leerzeichen als Wortgrenzen (Betonung entfernt)
    phones: list[str]        # gehörte Laute, flach
    confidences: list[float]  # Spitzen-Posterior je Laut
    spans: list[tuple[int, int]]  # Frame-Bereich je Laut
    log_posteriors: object   # (frames, vocab) numpy
    vocab: dict              # Zeichen -> id


@lru_cache(maxsize=1)
def load_model(model_id: str = MODEL_ID):
    import torch  # noqa: F401
    from transformers import HubertForCTC, Wav2Vec2Processor
    from transformers.utils import logging as hf_logging

    hf_logging.set_verbosity_error()
    try:
        processor = Wav2Vec2Processor.from_pretrained(model_id, local_files_only=True)
        model = HubertForCTC.from_pretrained(model_id, local_files_only=True)
    except OSError:
        log.info("Lade %s von Hugging Face", model_id)
        processor = Wav2Vec2Processor.from_pretrained(model_id)
        model = HubertForCTC.from_pretrained(model_id)
    return processor, model.eval()


def recognize(waveform, model_id: str = MODEL_ID) -> Recognition:
    import numpy as np
    import torch

    processor, model = load_model(model_id)
    inputs = processor(waveform, sampling_rate=SAMPLING_RATE, return_tensors="pt")
    with torch.no_grad():
        logits = model(inputs.input_values).logits[0]
    log_post = torch.log_softmax(logits.float(), dim=-1).numpy()
    vocab = processor.tokenizer.get_vocab()
    id2tok = {i: t for t, i in vocab.items()}
    pad = processor.tokenizer.pad_token_id
    delimiter = vocab.get(processor.tokenizer.word_delimiter_token, 0)

    ids = log_post.argmax(axis=1)
    chars, peaks, spans = [], [], []  # Zeichenebene, Wortgrenze als " "
    start = 0
    for end in range(1, len(ids) + 1):
        if end < len(ids) and ids[end] == ids[start]:
            continue
        tid = int(ids[start])
        if tid == delimiter:
            chars.append(" ")
            peaks.append(1.0)
            spans.append((start, end))
        elif tid != pad and not id2tok.get(tid, "").startswith(("<", "[")):
            chars.append(id2tok[tid])
            peaks.append(float(np.exp(log_post[start:end, tid].max())))
            spans.append((start, end))
        start = end

    phones, confidences, phone_spans, text_words = [], [], [], []
    for word_chars in _split_words(chars):
        idx = [i for i, _ in word_chars]
        wchars = [c for _, c in word_chars]
        word_phones = []
        for g in _segment(wchars):
            phones.append("".join(wchars[i] for i in g))
            word_phones.append(phones[-1])
            confidences.append(max(peaks[idx[i]] for i in g))
            phone_spans.append((min(spans[idx[i]][0] for i in g), max(spans[idx[i]][1] for i in g)))
        if word_phones:
            text_words.append("".join(word_phones))
    return Recognition(" ".join(text_words), phones, confidences, phone_spans, log_post, vocab)


def _split_words(chars: list[str]) -> list[list[tuple[int, str]]]:
    words, current = [], []
    for i, c in enumerate(chars):
        if c == " ":
            if current:
                words.append(current)
            current = []
        else:
            current.append((i, c))
    if current:
        words.append(current)
    return words


def posterior_plausibility(rec: Recognition) -> Plausibility:
    """Plausibilität eines erwarteten Lauts im Frame-Bereich der gehörten Laute ``heard_indices``."""
    import numpy as np

    def plausibility(phone: str, heard_indices: list[int]) -> float:
        start = min(rec.spans[i][0] for i in heard_indices)
        end = max(rec.spans[i][1] for i in heard_indices)
        if end <= start:
            return 0.0
        frames = rec.log_posteriors[start:end]
        value = 1.0
        for c in phone:
            if unicodedata.combining(c):
                continue
            tid = rec.vocab.get(c)
            if tid is None:
                return 0.0
            value *= float(np.exp(frames[:, tid].max()))
        return value

    return plausibility


def assess(audio_path: str, text: str, lang: str = "de", model_id: str = MODEL_ID) -> dict:
    import librosa

    waveform, _ = librosa.load(audio_path, sr=SAMPLING_RATE, mono=True)
    rec = recognize(waveform, model_id)
    words, groups, foreign = expected_phones(text, lang)
    return build_result(list(words), [list(g) for g in groups], rec.phones, rec.transcribe, lang, model_id,
                        plausibility=posterior_plausibility(rec), heard_confidence=rec.confidences,
                        foreign_positions=set(foreign), heard_spans=rec.spans)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="pron_hubert", description="Aussprache-Vergleich mit HuBERT German IPA v2")
    parser.add_argument("audio")
    parser.add_argument("text")
    parser.add_argument("--lang", default="de", help="espeak-ng-Sprache (Standard: de)")
    parser.add_argument("--json", action="store_true", help="JSON ausgeben (wie openpronounce --json)")
    parser.add_argument("--no-prosody", action="store_true", help="(nur zur Kompatibilität, ohne Wirkung)")
    parser.add_argument("--model", default=MODEL_ID)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)

    result = assess(args.audio, args.text, args.lang, args.model)
    if args.json:
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
        return 0
    d = result["differences"]
    print(f"Gehört : {result['transcribe']}")
    print(f"PER    : {d['phoneme_error_rate']}")
    for err in d["errors"]:
        print(f"  - {err['word']}: erwartet /{err['expected']}/, gehört /{err['actual'] or '-'}/ ({err['confidence']:.0%})")
    if not d["errors"]:
        print("Keine abweichenden Wörter.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
