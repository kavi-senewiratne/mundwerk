"""Vom deutschen Transkript zur englischen Fassung plus Korrektur."""

import json
import re
from dataclasses import dataclass, field

import markdown

from sprachdiktat.llm import LLM

ERROR_TAGS = [
    "artikel",
    "satzstellung",
    "anglizismus",
    "wortwahl",
    "kasus",
    "verbform",
    "rechtschreibung",
    "praeposition",
    "sonstiges",
]

SYSTEM_PROMPT = """Du bist ein zweisprachiger Assistent für einen Deutschlerner, der im Browser auf Deutsch diktiert und auf Englisch schreibt.

Du bekommst ein deutsches Transkript (gesprochene Sprache, evtl. mit Erkennungsfehlern) und den Kontext, in welcher App der Text landet.

Antworte NUR mit einem JSON-Objekt, ohne Erklärung, ohne Code-Zaun:
{
  "english_markdown": string,
  "correction": {
    "reformulation": string,
    "note": string | null,
    "new_words": [{"word": string, "plural": string | null, "meaning": string}]
  },
  "error_tags": [string]
}

## english_markdown
- Die englische Fassung dessen, was der Nutzer sagen wollte. Sinngemäß, nicht wörtlich. Füllwörter, Versprecher und Selbstkorrekturen entfernen.
- Markdown. Stichpunkte mit **fetter Einleitungsphrase** (z. B. "**Decision**: ..."), wenn der Inhalt mehrere Punkte hat. Kurze Nachrichten bleiben ein Absatz.
- Tabellen nur für wirklich Strukturiertes (Vergleich, Zuständigkeiten). Nie für Fließtext.
- Keine Emojis. Keine Begrüßung oder Signatur, die der Nutzer nicht gesagt hat.
- Tonfall nach App: gmail/outlook eher förmlich; jira/github/bitbucket sachlich-knapp; confluence/docs wie ein Dokument; sonst neutral.

## correction.reformulation
- So würde ein deutscher Muttersprachler in der Alltagssprache sagen, was der Nutzer meinte. Flüssige Neuformulierung, KEINE Fehlerliste, keine Grammatikregeln.
- Englische oder behelfsmäßige Wörter des Nutzers nicht übernehmen, sondern durch das natürliche deutsche Wort ersetzen (z. B. "Queue" → "Warteschlange", "spiky" → "stachelig").
- AUSNAHME: Etablierte Fachbegriffe, die deutsche Software-Teams selbst auf Englisch benutzen, bleiben stehen: das Deployment, der Pull Request, der Commit, das Backlog, der Sprint, das Ticket, der Bug, das Feature, der Login, das Release. Nicht "Bereitstellung" für Deployment.

## correction.note
- Höchstens EINE kurze Notiz (ein Satz), nur wenn ein Unterschied wirklich lehrreich ist. Sonst null.

## correction.new_words
- Nur wenn sich ein nützliches neues Wort anbietet. Mit Artikel (der/die/das), Plural, Bedeutung auf Englisch. Sonst leere Liste.

## error_tags
- Kategorien der Fehler im Original, nur aus dieser Liste: artikel, satzstellung, anglizismus, wortwahl, kasus, verbform, rechtschreibung, praeposition, sonstiges. Leer, wenn nichts falsch war. Erkennungsfehler der Spracherkennung (z. B. fehlende Kommas) zählen nicht.
"""


@dataclass
class NewWord:
    word: str
    meaning: str
    plural: str | None = None


@dataclass
class Correction:
    reformulation: str
    note: str | None = None
    new_words: list[NewWord] = field(default_factory=list)


@dataclass
class DictationResult:
    transcript: str
    english_markdown: str
    english_html: str
    correction: Correction
    error_tags: list[str]


def build_user_prompt(transcript: str, app: str, field_kind: str, recent_words: list[str]) -> str:
    recent = ", ".join(recent_words) if recent_words else "(keine)"
    return (
        f"App: {app or 'unbekannt'}\n"
        f"Feldtyp: {field_kind or 'unbekannt'}\n"
        f"Zuletzt vorgestellte Vokabeln (nicht wiederholen): {recent}\n\n"
        f"Transkript:\n{transcript}"
    )


def parse_llm_json(raw: str) -> dict:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"Keine JSON-Antwort: {raw[:200]!r}")
    return json.loads(text[start : end + 1])


def markdown_to_html(md: str) -> str:
    return markdown.markdown(md, extensions=["tables", "sane_lists"])


def run_pipeline(
    llm: LLM,
    transcript: str,
    app: str = "",
    field_kind: str = "",
    recent_words: list[str] | None = None,
) -> DictationResult:
    raw = llm.complete(SYSTEM_PROMPT, build_user_prompt(transcript, app, field_kind, recent_words or []))
    data = parse_llm_json(raw)
    corr = data.get("correction") or {}
    new_words = [
        NewWord(word=w.get("word", ""), meaning=w.get("meaning", ""), plural=w.get("plural"))
        for w in corr.get("new_words") or []
        if w.get("word")
    ]
    tags = [t for t in data.get("error_tags") or [] if t in ERROR_TAGS]
    english_md = (data.get("english_markdown") or "").strip()
    return DictationResult(
        transcript=transcript,
        english_markdown=english_md,
        english_html=markdown_to_html(english_md),
        correction=Correction(
            reformulation=corr.get("reformulation") or "",
            note=corr.get("note") or None,
            new_words=new_words,
        ),
        error_tags=tags,
    )
