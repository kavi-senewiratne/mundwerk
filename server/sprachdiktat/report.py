"""Tagesbericht: häufigste Fehler, Beispiele, Baustellen. Wird um 18 Uhr per systemd-Timer erzeugt."""

import logging
import subprocess
from collections import Counter
from datetime import date
from pathlib import Path

from sprachdiktat.journal import Entry, Journal
from sprachdiktat.llm import LLM

log = logging.getLogger(__name__)

REPORT_SYSTEM = """Du bist ein erfahrener Deutschlehrer für einen fortgeschrittenen Lerner, der im Job auf Deutsch diktiert.
Du bekommst alle Diktate eines Tages: das Original (gesprochen), die natürliche Umformulierung, Fehlerkategorien und neue Wörter.

Schreibe einen kurzen Tagesbericht auf Deutsch als Markdown. Struktur:

# Tagesbericht {datum}

Eine Zeile mit Anzahl Diktate und Gesamteindruck.

## Häufigste Fehler
Die 2–4 wichtigsten Fehlermuster, nach Häufigkeit. Pro Muster: **fette Einleitung**, dann je ein konkretes Beispiel aus den Diktaten des Tages (Original → natürlich). Keine Grammatik-Vorlesung, nur das Muster und das Beispiel.

## Was schon gut klappt
Ein bis zwei Sätze. Ehrlich, nicht schmeichelnd.

## Woran morgen arbeiten
Höchstens drei nummerierte Punkte. Das, was den größten Unterschied zum Muttersprachler macht. Jeder Punkt ein Satz plus ein Mini-Beispiel.

## Neue Wörter des Tages
Liste mit Artikel, Plural, Bedeutung. Wenn keine: Abschnitt weglassen.

## Aussprache
Nur wenn im Input ein Abschnitt "Aussprache" steht. Zwei bis drei Sätze: welche Laute oder Wörter wiederholt abweichen (z. B. "das ch in ich klingt wie sch") und ein konkreter Übungstipp. Die Laut-Erkennung ist nicht perfekt – nur Muster nennen, die mehrfach vorkommen, und das auch so sagen. Wenn keine Muster: Abschnitt weglassen.

Regeln: Schwierige Wörter mit englischer Übersetzung in Klammern. Keine Emojis. Kurz, lesbar, maximal 300 Wörter.
"""


def build_report_prompt(entries: list[Entry], pronunciation=None) -> str:
    counts = Counter(t for e in entries for t in e.error_tags)
    lines = [f"Datum: {entries[0].date if entries else date.today().isoformat()}", f"Anzahl Diktate: {len(entries)}", ""]
    lines.append("Fehlerkategorien gezählt:")
    for tag, n in counts.most_common():
        lines.append(f"- {tag}: {n}")
    if not counts:
        lines.append("- (keine)")
    lines.append("")
    lines.append("Diktate:")
    for i, e in enumerate(entries, 1):
        lines.append(f"\n### {i}. {e.timestamp[11:16]} ({e.app})")
        lines.append(f"Original: {e.transcript}")
        lines.append(f"Natürlich: {e.correction.get('reformulation', '')}")
        if e.correction.get("note"):
            lines.append(f"Notiz: {e.correction['note']}")
        if e.error_tags:
            lines.append(f"Fehler: {', '.join(e.error_tags)}")
        for w in e.correction.get("new_words") or []:
            plural = f", {w['plural']}" if w.get("plural") else ""
            lines.append(f"Neues Wort: {w['word']}{plural} – {w['meaning']}")
    if pronunciation is not None:
        lines.append("\n## Aussprache\n" + pronunciation.as_prompt_text())
    return "\n".join(lines)


def report_path(journal: Journal, day: str) -> Path:
    return journal.journal_dir / f"bericht-{day}.md"


def generate_report(
    journal: Journal,
    llm: LLM,
    day: str | None = None,
    notify: bool = True,
    with_pronunciation: bool | None = None,
) -> Path | None:
    day = day or date.today().isoformat()
    entries = journal.entries_for(day)
    if not entries:
        log.info("Kein Tagesbericht für %s: keine Diktate", day)
        return None
    pronunciation = None
    from sprachdiktat import pronunciation as pron

    if with_pronunciation is None:
        with_pronunciation = pron.available()
    if with_pronunciation:
        try:
            pronunciation = pron.summarize_day(journal, day)
        except Exception as e:  # noqa: BLE001
            log.warning("Aussprache-Analyse übersprungen: %s", e)
    markdown = llm.complete(REPORT_SYSTEM.replace("{datum}", day), build_report_prompt(entries, pronunciation)).strip()
    path = report_path(journal, day)
    path.write_text(markdown + "\n", encoding="utf-8")
    log.info("Tagesbericht geschrieben: %s", path)
    if notify:
        _notify(f"Mach das! – Tagesbericht {day}", f"{len(entries)} Diktate ausgewertet. Reiter „Heute“ in der Seitenleiste.")
    return path


def _notify(title: str, body: str) -> None:
    try:
        subprocess.run(["notify-send", "-a", "Mach das!", title, body], timeout=5, check=False)
    except Exception:  # noqa: BLE001
        log.debug("notify-send nicht verfügbar")


def main():
    import argparse

    from sprachdiktat.app import DEFAULT_DATA_DIR
    from sprachdiktat.claude_cli import ClaudeCLI

    parser = argparse.ArgumentParser(description="Tagesbericht erzeugen")
    parser.add_argument("--date", default=None, help="YYYY-MM-DD (Standard: heute)")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--no-notify", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    journal = Journal(Path(args.data_dir) if args.data_dir else DEFAULT_DATA_DIR)
    path = generate_report(journal, ClaudeCLI(), args.date, notify=not args.no_notify)
    print(path or "kein Bericht (keine Diktate)")


if __name__ == "__main__":
    main()
