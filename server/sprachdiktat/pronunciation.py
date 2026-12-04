"""Aussprache-Analyse: Laut-Erkenner als CLI in der eigenen venv ``server/.venv-pron``.

Zwei Erkenner mit demselben JSON-Format:
- ``hubert`` (Standard): ``pron_hubert.py`` mit HuBERT German IPA v2 (CC BY-NC, privat ok).
- ``openpronounce``: die OpenPronounce-CLI (mehrsprachiger XLSR-Erkenner, für Deutsch verrauscht).
Auswahl über ``MACHDAS_PRON_RECOGNIZER``; fällt der gewählte Erkenner aus, kommt der andere dran.

Nur Einzelbefunde (abweichende Laute/Wörter) werden ausgewertet; die Gesamtnote ist
für Deutsch nicht kalibriert und wird nur informativ mitgeführt.
"""

import json
import re
import logging
import os
import queue
import subprocess
import threading
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from sprachdiktat.journal import Entry, Journal

log = logging.getLogger(__name__)

_VENV_PRON = Path(__file__).resolve().parent.parent / ".venv-pron"
PRON_BIN = _VENV_PRON / "bin" / "openpronounce"
PRON_PY = _VENV_PRON / "bin" / "python"
HUBERT_CLI = Path(__file__).resolve().parent / "pron_hubert.py"
RECOGNIZERS = ("hubert", "openpronounce")


def recognizer() -> str:
    """Gewählter Erkenner (``MACHDAS_PRON_RECOGNIZER``), Standard ``hubert``."""
    name = os.environ.get("MACHDAS_PRON_RECOGNIZER", "hubert").strip().lower()
    if name not in RECOGNIZERS:
        raise ValueError(f"MACHDAS_PRON_RECOGNIZER={name!r}, erlaubt: {', '.join(RECOGNIZERS)}")
    return name


def hubert_available() -> bool:
    return PRON_PY.exists() and HUBERT_CLI.exists()


def openpronounce_available() -> bool:
    return PRON_BIN.exists()


def available() -> bool:
    if os.environ.get("MACHDAS_PRONUNCIATION", "1") == "0":
        return False
    return hubert_available() or openpronounce_available()


def _run_json(name: str, cmd: list[str], timeout_s: float) -> dict:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    if proc.returncode != 0:
        raise RuntimeError(f"{name} Exit {proc.returncode}: {proc.stderr[-400:]}")
    start = proc.stdout.find("{")
    if start == -1:
        raise RuntimeError(f"{name} lieferte kein JSON")
    return json.loads(proc.stdout[start:])


def assess_with_openpronounce(wav_path: Path, text: str, lang: str = "de", timeout_s: float = 300) -> dict:
    return _run_json("openpronounce", [str(PRON_BIN), "--lang", lang, "--json", "--no-prosody", str(wav_path), text], timeout_s)


def assess_with_hubert(wav_path: Path, text: str, lang: str = "de", timeout_s: float = 300) -> dict:
    return _run_json("pron_hubert", [str(PRON_PY), str(HUBERT_CLI), "--lang", lang, "--json", str(wav_path), text], timeout_s)


def _assessor(name: str):
    if name == "hubert":
        return hubert_available, assess_with_hubert
    return openpronounce_available, assess_with_openpronounce


def assess(wav_path: Path, text: str, lang: str = "de", timeout_s: float = 300) -> dict:
    """Erst der gewählte Erkenner, bei Fehler oder Nichtverfügbarkeit der andere."""
    order = [recognizer()] + [r for r in RECOGNIZERS if r != recognizer()]
    last_error: Exception | None = None
    for name in order:
        is_available, run = _assessor(name)
        if not is_available():
            continue
        try:
            return run(wav_path, text, lang, timeout_s=timeout_s)
        except Exception as e:  # noqa: BLE001
            last_error = e
            log.warning("Erkenner %s fehlgeschlagen (%s), versuche den nächsten", name, e)
    raise RuntimeError(f"kein Aussprache-Erkenner verfügbar ({last_error})")


_default_assess = assess


# Laute, die Erkenner und espeak unterschiedlich schreiben, aber derselbe deutsche Laut sind.
_SAME_PHONE = {"ɾ": "r", "ʁ": "r", "ɹ": "r", "ɐ": "ɜ", "ɔʏ": "ɔø", "ɔɪ": "ɔø"}

# Deutsche Beschreibung der Laute für Lerner (Beispielwörter statt Lautschrift).
PHONE_NAMES = {
    "ç": "»ch« (wie in »ich«)", "x": "»ch« (wie in »ach«)", "ʃ": "»sch«", "s": "»s« (scharf, wie in »Haus«)",
    "z": "»s« (weich, wie in »Sonne«)", "ts": "»z« (wie in »Zeit«)", "tʃ": "»tsch«", "dʒ": "»dsch« (wie in »Dschungel«)",
    "pf": "»pf«", "ŋ": "»ng« (wie in »lang«)", "r": "»r«", "j": "»j«", "v": "»w«", "f": "»f«", "h": "»h«", "l": "»l«",
    "m": "»m«", "n": "»n«", "p": "»p«", "b": "»b«", "t": "»t«", "d": "»d«", "k": "»k«", "ɡ": "»g«", "g": "»g«",
    "ɪ": "»i« (kurz, wie in »bitte«)", "i": "»i« (lang, wie in »Liebe«)", "ʏ": "»ü« (kurz, wie in »Hütte«)",
    "y": "»ü« (lang, wie in »müde«)", "œ": "»ö« (kurz, wie in »können«)", "ø": "»ö« (lang, wie in »schön«)",
    "ɛ": "»e« (kurz, wie in »Bett«)", "e": "»e« (lang, wie in »geben«)", "ə": "»e« (unbetont, wie in »bitte«)",
    "ɜ": "»er« (Endung wie in »Lehrer«)", "a": "»a« (kurz, wie in »Mann«)", "ɑ": "»a« (lang, wie in »Vater«)",
    "ɔ": "»o« (kurz, wie in »offen«)", "o": "»o« (lang, wie in »Boot«)", "ʊ": "»u« (kurz, wie in »Mutter«)",
    "u": "»u« (lang, wie in »gut«)", "aɪ": "»ei«", "aʊ": "»au«", "ɔø": "»eu«", "ɒ": "»o« (offen, wie im Englischen)",
}


# Ein Satz Übungstipp je erwartetem Laut (nur für Laute, bei denen Lerner typisch abweichen).
PRACTICE_TIPS = {
    "ç": "Für »ch« wie in »ich«: Zungenrücken hoch zum Gaumen, Luft leise zischen lassen, keine Stimme.",
    "x": "Für »ch« wie in »ach«: weiter hinten im Hals reiben, wie beim leisen Räuspern.",
    "ʃ": "Für »sch«: Lippen leicht vorstülpen, Zunge zurück, breiter Luftstrom.",
    "s": "Für scharfes »s«: ohne Stimme zischen, wie beim »ss« in »Wasser«.",
    "z": "Für weiches »s«: mit Stimme summen, wie das »s« in »Sonne«.",
    "ts": "Für »z«: erst »t«, dann sofort »s«, beides kurz: »Zeit«.",
    "r": "Für »r«: hinten im Hals leicht reiben, nicht mit der Zungenspitze rollen.",
    "ŋ": "Für »ng«: das »g« nicht aussprechen, die Nase schwingt mit: »lang«.",
    "v": "Für »w«: Oberzähne auf die Unterlippe, mit Stimme: »Wasser«.",
    "h": "Für »h«: hörbar aushauchen, bevor der Vokal kommt.",
    "ɪ": "Kurzes »i«: kurz und locker, Mund etwas offener als bei »Liebe«.",
    "i": "Langes »i«: Mund breit, Laut aushalten wie in »Liebe«.",
    "ʏ": "Kurzes »ü«: Lippen rund wie bei »u«, dabei kurz »i« sagen.",
    "y": "Langes »ü«: Lippen rund und vor wie bei »u«, dabei »i« sagen und halten.",
    "œ": "Kurzes »ö«: Lippen rund wie bei »o«, dabei kurz »e« sagen.",
    "ø": "Langes »ö«: Lippen rund wie bei »o«, dabei »e« sagen und halten.",
    "ɛ": "Kurzes »e«: kurz und offen wie in »Bett«, nicht zu »i« ziehen.",
    "e": "Langes »e«: Mund halb geschlossen, Laut halten wie in »geben«.",
    "ə": "Unbetontes »e«: ganz kurz und schwach, wie das Ende von »bitte«.",
    "ɜ": "»er«-Endung: kein »r« sprechen, nur ein kurzes, offenes »a«: »Lehrer«.",
    "a": "Kurzes »a«: Mund weit auf, kurz: »Mann«.",
    "ɑ": "Langes »a«: Mund weit auf, Laut halten: »Vater«.",
    "ɔ": "Kurzes »o«: Lippen rund, kurz und offen: »offen«.",
    "o": "Langes »o«: Lippen rund, Laut halten: »Boot«.",
    "ʊ": "Kurzes »u«: Lippen rund, kurz: »Mutter«.",
    "u": "Langes »u«: Lippen rund und vor, Laut halten: »gut«.",
    "aɪ": "»ei«: von »a« zu »i« gleiten, ein Laut: »Zeit«.",
    "aʊ": "»au«: von »a« zu »u« gleiten, ein Laut: »Haus«.",
    "ɔø": "»eu«: von »o« zu »ü« gleiten, ein Laut: »heute«.",
    "pf": "»pf«: Lippen für »p« schließen und direkt in »f« öffnen: »Pferd«.",
}


def practice_tip(phone: str) -> str | None:
    return PRACTICE_TIPS.get(_canon(phone))


def _canon(phone: str) -> str:
    phone = phone.replace("ː", "")
    return _SAME_PHONE.get(phone, phone)


def describe_phone(phone: str) -> str:
    """Laut als deutsche Beschreibung mit Beispielwort; unbekannte Symbole als Lautschrift."""
    return PHONE_NAMES.get(_canon(phone), f"/{phone}/")


def _known(phone: str) -> bool:
    return _canon(phone) in PHONE_NAMES


_VOWELS = {"ɪ", "i", "ʏ", "y", "œ", "ø", "ɛ", "e", "ə", "ɜ", "a", "ɑ", "ɔ", "o", "ʊ", "u", "aɪ", "aʊ", "ɔø", "ɒ"}


def _same_class(a: str, b: str) -> bool:
    return (_canon(a) in _VOWELS) == (_canon(b) in _VOWELS)


def short_label(phone: str) -> str:
    """Lautname ohne Klammern, für die Leiste unter den Knöpfen: »ch« wie in »ich«, »i« kurz, wie in »bitte«."""
    return describe_phone(phone).replace(" (", " ").replace(")", "")


@dataclass
class WordError:
    word: str
    expected: str
    actual: str
    confidence: float | None = None
    phone_subs: list[tuple[str, str]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    n_phones: int = 0
    phone_distance: int | None = None
    foreign: bool = False
    position: int | None = None  # Index im Wort-Raster des Transkripts (siehe pron_hubert._WORD_RE)
    start: float | None = None   # Sekunden in der Aufnahme, nur vom HuBERT-Erkenner
    end: float | None = None

    def focus(self) -> dict | None:
        """Der EINE Befund, den die Leiste zeigt (Entscheidung 14c, 2026-12-04): ``expected`` und ``heard`` als
        Lautnamen ohne Klammern, ``heard`` ist None für einen fehlenden Laut.

        Reihenfolge: eine Vertauschung Vokal↔Vokal bzw. Konsonant↔Konsonant (echte Aussprache), sonst ein fehlender
        Laut, sonst die erste benennbare Vertauschung. Vertauschungen über die Klassen hinweg (»t« klang wie »e«) sind
        meist Zuordnungsfehler des Erkenners und verwirren mehr, als sie helfen. Laute ohne deutschen Namen
        (Erkenner-Symbole wie ʔ) werden weggelassen statt roh gezeigt.
        """
        subs = [(e, a) for e, a in self.phone_subs if _known(e) and _known(a)]
        missing = [p for p in self.missing if _known(p)]
        pick = next((s for s in subs if _same_class(*s)), None)
        if pick:
            return {"expected": short_label(pick[0]), "heard": short_label(pick[1]), "phone": _canon(pick[0])}
        if missing:
            return {"expected": short_label(missing[0]), "heard": None, "phone": _canon(missing[0])}
        if subs:
            return {"expected": short_label(subs[0][0]), "heard": short_label(subs[0][1]), "phone": _canon(subs[0][0])}
        return None

    def hint(self) -> str:
        """Ein deutscher Satz zum Befund aus :meth:`focus`: »Das »ch« wie in »ich« klang wie »sch«.«"""
        f = self.focus()
        if not f:
            return "Klang anders als erwartet."
        if f["heard"] is None:
            return f"Nicht zu hören: {f['expected']}."
        return f"Das {f['expected']} klang wie {f['heard']}."

    def tips(self) -> list[str]:
        """Je abweichendem erwarteten Laut ein Übungstipp, ohne Wiederholungen."""
        out: list[str] = []
        for exp in [e for e, a in self.phone_subs if _known(e) and _known(a)] + [p for p in self.missing if _known(p)]:
            tip = practice_tip(exp)
            if tip and tip not in out:
                out.append(tip)
        return out


@dataclass
class Assessment:
    score: float | None
    phoneme_error_rate: float | None
    errors: list[WordError]
    recognizer: str | None = None


def _pick(d: dict, *keys, default=None):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def parse_assessment(data: dict) -> Assessment:
    diff = data.get("differences") or data
    errors = []
    for e in diff.get("errors") or []:
        subs, missing = [], []
        phones = e.get("phones") or e.get("phonemes") or []
        for p in phones:
            exp, act = _pick(p, "expected", "expected_phone"), _pick(p, "actual", "heard", "actual_phone")
            if exp and act and _canon(exp) != _canon(act):
                subs.append((exp, act))
            elif exp and not act:
                missing.append(exp)
        errors.append(
            WordError(
                word=str(_pick(e, "word", "expected_word", default="?")),
                expected=str(_pick(e, "expected_ipa", "expected", default="")),
                actual=str(_pick(e, "actual_ipa", "actual", "heard", default="")),
                confidence=_pick(e, "confidence"),
                phone_subs=subs,
                missing=missing,
                n_phones=len(phones),
                phone_distance=_pick(e, "phone_distance"),
                foreign=bool(e.get("foreign")),
                position=_pick(e, "position"),
                start=_pick(e, "start"),
                end=_pick(e, "end"),
            )
        )
    return Assessment(
        score=_pick(data, "score"),
        phoneme_error_rate=_pick(diff, "phoneme_error_rate"),
        errors=errors,
        recognizer=_pick(data, "recognizer"),
    )


# Ein Wort, bei dem (fast) kein Laut passt, wurde nicht anders ausgesprochen, sondern nicht erkannt
# (englisches Wort, abgeschnittene Aufnahme, Zuordnungsfehler): ab diesem Anteil wird es nicht gewertet.
UNRECOGNISED_SHARE = 0.75


def classify(err: WordError) -> str:
    """``ok`` (Befund zeigen), ``foreign`` (espeak hat das Wort als fremdsprachig erkannt) oder ``unrecognised``."""
    if err.foreign:
        return "foreign"
    if err.phone_distance is not None and err.n_phones and err.phone_distance >= max(2, UNRECOGNISED_SHARE * err.n_phones):
        return "unrecognised"
    return "ok"


@dataclass
class DaySummary:
    date: str
    recordings: int
    failed: int
    mean_phoneme_error_rate: float | None
    top_phone_subs: list[tuple[tuple[str, str], int]]
    top_words: list[tuple[str, int]]
    examples: list[dict]

    def as_prompt_text(self) -> str:
        lines = [
            f"Aussprache-Analyse ({self.recordings} Aufnahmen ausgewertet, {self.failed} fehlgeschlagen).",
            "Hinweis: automatische Laut-Erkennung, nicht kalibriert für Deutsch; nur wiederkehrende Muster sind belastbar.",
        ]
        if self.mean_phoneme_error_rate is not None:
            lines.append(f"Mittlere Laut-Fehlerquote: {self.mean_phoneme_error_rate:.0%}")
        if self.top_phone_subs:
            lines.append("Wiederkehrende Laut-Abweichungen (erwartet → gehört, Anzahl):")
            for (exp, act), n in self.top_phone_subs:
                lines.append(f"- /{exp}/ ({describe_phone(exp)}) → /{act}/ ({describe_phone(act)}): {n}×")
            tips = []
            for (exp, _act), _n in self.top_phone_subs:
                tip = practice_tip(exp)
                if tip and tip not in tips:
                    tips.append(tip)
            if tips:
                lines.append("Übungstipps zu diesen Lauten (so formulieren, dass der Lerner sie ohne Lautschrift versteht):")
                lines.extend(f"- {t}" for t in tips)
        if self.top_words:
            lines.append("Häufig auffällige Wörter:")
            for w, n in self.top_words:
                ex = next((e for e in self.examples if e["word"] == w), None)
                if ex and ex.get("hint"):
                    detail = f" – {ex['hint']}"
                else:
                    detail = f" (erwartet {ex['expected']}, gehört {ex['actual']})" if ex else ""
                lines.append(f"- {w}: {n}×{detail}")
        if not self.top_phone_subs and not self.top_words:
            lines.append("Keine wiederkehrenden Auffälligkeiten.")
        return "\n".join(lines)


def summarize_day(
    journal: Journal,
    day: str,
    assess: Callable[[Path, str], dict] | None = None,
    lang: str = "de",
    max_items: int = 5,
) -> DaySummary:
    assess = assess or _default_assess
    phone_counter: Counter = Counter()
    word_counter: Counter = Counter()
    examples: list[dict] = []
    rates: list[float] = []
    recordings = failed = 0
    per_entry: dict[str, dict] = {}

    for entry in journal.entries_for(day):
        if not entry.audio_file or not entry.transcript.strip():
            continue
        wav = journal.audio_dir / entry.audio_file
        if not wav.exists():
            continue
        try:
            a = parse_assessment(assess(wav, entry.transcript, lang))
        except Exception as e:  # noqa: BLE001
            failed += 1
            log.warning("Aussprache-Analyse für %s fehlgeschlagen: %s", entry.id, e)
            continue
        recordings += 1
        if a.phoneme_error_rate is not None:
            rates.append(float(a.phoneme_error_rate))
        for err in a.errors:
            if classify(err) != "ok":
                continue
            word_counter[err.word.lower()] += 1
            for sub in err.phone_subs:
                phone_counter[sub] += 1
            if len(examples) < 50:
                examples.append({"word": err.word.lower(), "expected": err.expected, "actual": err.actual, "hint": err.hint()})
        per_entry[entry.id] = {
            "recognizer": a.recognizer,
            "score": a.score,
            "phoneme_error_rate": a.phoneme_error_rate,
            "errors": [asdict(e) for e in a.errors],
        }

    summary = DaySummary(
        date=day,
        recordings=recordings,
        failed=failed,
        mean_phoneme_error_rate=(sum(rates) / len(rates)) if rates else None,
        top_phone_subs=phone_counter.most_common(max_items),
        top_words=word_counter.most_common(max_items),
        examples=examples,
    )
    out = journal.journal_dir / f"aussprache-{day}.json"
    out.write_text(
        json.dumps(
            {
                "date": day,
                "recordings": recordings,
                "failed": failed,
                "mean_phoneme_error_rate": summary.mean_phoneme_error_rate,
                "top_phone_subs": [[list(k), n] for k, n in summary.top_phone_subs],
                "top_words": summary.top_words,
                "entries": per_entry,
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    return summary


# --- Sofort-Hinweise nach dem Diktat ----------------------------------------------------------------

# Wortbefunde unter dieser Sicherheit (0-1, aus dem Erkenner) werden in der Seitenleiste nicht gezeigt.
LIVE_MIN_CONFIDENCE = 0.6  # Wort-Sicherheit = Summe der Laut-Sicherheiten (gedeckelt bei 1); 2026-12-04 von 0,8 gesenkt
_TOKEN_RE = re.compile(r"[\w']+")


def english_tokens(english: str | None) -> frozenset[str]:
    """Wörter des englischen Textes, exakt in ihrer Schreibung (Namen und englische Wörter stehen dort wörtlich)."""
    return frozenset(_TOKEN_RE.findall(english or ""))


def live_findings(data: dict, transcript: str = "", english: str | None = None) -> dict:
    """Befunde eines Erkenner-Laufs für die Seitenleiste: nur sichere Wortbefunde, kompakt.

    Namen und englische Wörter (Kevin, RoboPark, Facility Team, on) stehen wörtlich auch im englischen Text;
    solche Wörter werden nicht bewertet, espeak erwartet für sie deutsche Laute, die niemand spricht.
    """
    a = parse_assessment(data)
    findings, skipped = [], {"foreign": [], "unrecognised": [], "name": []}
    words = _TOKEN_RE.findall(transcript)
    english_words = english_tokens(english)
    for e in a.errors:
        kind = classify(e)
        if kind == "ok" and e.position is not None and 0 <= e.position < len(words) and words[e.position] in english_words:
            kind = "name"
        if kind != "ok":
            skipped[kind].append(e.word)
            continue
        if (e.confidence or 0) < LIVE_MIN_CONFIDENCE:
            continue
        findings.append({
            "word": e.word,
            "position": e.position,
            "start": e.start,
            "end": e.end,
            "hint": e.hint(),
            "focus": e.focus(),
            "tips": e.tips(),
            "expected": e.expected,
            "actual": e.actual,
            "confidence": e.confidence,
            "phone_subs": [list(sub) for sub in e.phone_subs],
            "missing": list(e.missing),
        })
    return {"recognizer": a.recognizer, "phoneme_error_rate": a.phoneme_error_rate, "findings": findings, "skipped": skipped}


class PronunciationWorker:
    """Analysiert Einträge nacheinander in einem Hintergrund-Thread (der Erkenner lastet die CPU aus).

    Ergebnis je Eintrag: ``journal/aussprache/<id>.json`` mit ``findings`` (siehe :func:`live_findings`);
    bei Fehlern steht ``error`` darin, damit die Seitenleiste nicht ewig wartet.
    """

    def __init__(self, journal: Journal, assess: Callable[[Path, str, str], dict] | None = None, lang: str = "de"):
        self.journal = journal
        self.assess = assess or _default_assess
        self.lang = lang
        self.dir = journal.journal_dir / "aussprache"
        self._queue: queue.Queue[Entry] = queue.Queue()
        self._pending: set[str] = set()
        self._lock = threading.Lock()
        self._idle = threading.Event()
        self._idle.set()
        self._thread: threading.Thread | None = None

    def _path(self, entry_id: str) -> Path:
        return self.dir / f"{entry_id}.json"

    def submit(self, entry: Entry) -> bool:
        if not entry.audio_file or not entry.transcript.strip():
            return False
        with self._lock:
            self._pending.add(entry.id)
            self._idle.clear()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="aussprache", daemon=True)
                self._thread.start()
        self._queue.put(entry)
        return True

    def status(self, entry_id: str) -> str:
        if self._path(entry_id).exists():
            return "done"
        with self._lock:
            return "pending" if entry_id in self._pending else "unknown"

    def result(self, entry_id: str) -> dict | None:
        path = self._path(entry_id)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def wait(self, timeout: float | None = None) -> bool:
        """Wartet, bis alle eingereichten Einträge verarbeitet sind (für Tests und Herunterfahren)."""
        return self._idle.wait(timeout)

    def _run(self) -> None:
        while True:
            entry = self._queue.get()
            try:
                self._analyse(entry)
            finally:
                with self._lock:
                    self._pending.discard(entry.id)
                    if not self._pending:
                        self._idle.set()
                self._queue.task_done()

    def _analyse(self, entry: Entry) -> None:
        out: dict = {"id": entry.id, "findings": []}
        try:
            data = self.assess(self.journal.audio_dir / entry.audio_file, entry.transcript, self.lang)
            out.update(live_findings(data, entry.transcript, entry.english_markdown))
        except Exception as e:  # noqa: BLE001
            log.warning("Sofort-Aussprache für %s fehlgeschlagen: %s", entry.id, e)
            out["error"] = str(e)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._path(entry.id).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
