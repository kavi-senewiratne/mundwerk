"""Aussprache-Analyse über OpenPronounce (eigene venv, CLI-Aufruf).

Nur Einzelbefunde (abweichende Laute/Wörter) werden ausgewertet; die Gesamtnote ist
für Deutsch nicht kalibriert und wird nur informativ mitgeführt.
"""

import json
import logging
import os
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from sprachdiktat.journal import Journal

log = logging.getLogger(__name__)

PRON_BIN = Path(__file__).resolve().parent.parent / ".venv-pron" / "bin" / "openpronounce"


def available() -> bool:
    if os.environ.get("MACHDAS_PRONUNCIATION", "1") == "0":
        return False
    return PRON_BIN.exists()


def assess_with_openpronounce(wav_path: Path, text: str, lang: str = "de", timeout_s: float = 300) -> dict:
    proc = subprocess.run(
        [str(PRON_BIN), "--lang", lang, "--json", "--no-prosody", str(wav_path), text],
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"openpronounce Exit {proc.returncode}: {proc.stderr[-400:]}")
    start = proc.stdout.find("{")
    if start == -1:
        raise RuntimeError("openpronounce lieferte kein JSON")
    return json.loads(proc.stdout[start:])


@dataclass
class WordError:
    word: str
    expected: str
    actual: str
    confidence: float | None = None
    phone_subs: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Assessment:
    score: float | None
    phoneme_error_rate: float | None
    errors: list[WordError]


def _pick(d: dict, *keys, default=None):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def parse_assessment(data: dict) -> Assessment:
    diff = data.get("differences") or data
    errors = []
    for e in diff.get("errors") or []:
        subs = []
        for p in e.get("phones") or e.get("phonemes") or []:
            exp, act = _pick(p, "expected", "expected_phone"), _pick(p, "actual", "heard", "actual_phone")
            if exp and act and exp != act:
                subs.append((exp, act))
        errors.append(
            WordError(
                word=str(_pick(e, "word", "expected_word", default="?")),
                expected=str(_pick(e, "expected_ipa", "expected", default="")),
                actual=str(_pick(e, "actual_ipa", "actual", "heard", default="")),
                confidence=_pick(e, "confidence"),
                phone_subs=subs,
            )
        )
    return Assessment(
        score=_pick(data, "score"),
        phoneme_error_rate=_pick(diff, "phoneme_error_rate"),
        errors=errors,
    )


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
                lines.append(f"- /{exp}/ → /{act}/: {n}×")
        if self.top_words:
            lines.append("Häufig auffällige Wörter:")
            for w, n in self.top_words:
                ex = next((e for e in self.examples if e["word"] == w), None)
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
    assess = assess or assess_with_openpronounce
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
            word_counter[err.word.lower()] += 1
            for sub in err.phone_subs:
                phone_counter[sub] += 1
            if len(examples) < 50:
                examples.append({"word": err.word.lower(), "expected": err.expected, "actual": err.actual})
        per_entry[entry.id] = {"score": a.score, "phoneme_error_rate": a.phoneme_error_rate, "errors": [asdict(e) for e in a.errors]}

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
