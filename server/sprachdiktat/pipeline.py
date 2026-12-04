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
    "new_words": [{"word": string, "plural": string | null, "meaning": string, "example": string}]
  },
  "error_tags": [string]
}

## english_markdown
- Die englische Fassung dessen, was der Nutzer sagen wollte. Sinngemäß, nicht wörtlich. Füllwörter, Versprecher und Selbstkorrekturen entfernen.
- Markdown. Du entscheidest nach der LÄNGE und dem Inhalt, wie viel Struktur der Text braucht:
  - Kurzer Text (bis etwa 5 Sätze, ein Gedanke): Fließtext, ein Absatz, KEINE Leerzeilen zwischen Sätzen.
  - Langer Text (mehr als etwa 5 Sätze oder mehrere Themen): so gliedern, dass er schnell zu überfliegen ist. Ein kurzer Einleitungssatz, dann Abschnitte mit Überschriften und bei Bedarf Unterüberschriften, Aufzählungen als Stichpunkte mit **fetter Einleitungsphrase** (z. B. "**Hours**: up to eight per week"). Fragen, Bitten oder offene Punkte (ab zwei) immer als eigene Stichpunkte. Wichtige Zahlen, Termine und Entscheidungen fett.
- Überschriften: in Dokumenten, Tickets und E-Mails Markdown-Überschriften (##, ###). In Chat-Apps (gchat, slack, teams, discord) gibt es keine Überschriften; dort ist eine Überschrift eine eigene Zeile nur in Fettdruck (z. B. "**Questions for HR**").
- Nie verschachtelte Listen, nie eine Liste innerhalb eines Stichpunkts.
- Tabellen nur für wirklich Strukturiertes (Vergleich, Zuständigkeiten). Nie für Fließtext.
- Keine Emojis. Keine Begrüßung oder Signatur, die der Nutzer nicht gesagt hat.
- Tonfall nach App: gmail/outlook eher förmlich; jira/github/bitbucket sachlich-knapp; confluence/docs wie ein Dokument; gchat/slack/teams locker und knapp wie eine Chat-Nachricht; sonst neutral.

## correction.reformulation
- So würde ein deutscher Muttersprachler in der Alltagssprache sagen, was der Nutzer meinte. Flüssige Neuformulierung, KEINE Fehlerliste, keine Grammatikregeln.
- Nicht die Wörter des Nutzers in richtiger Reihenfolge wiederholen, sondern bewusst die Wörter und Wendungen wählen, die ein Muttersprachler im Alltag nehmen würde, auch wenn die Nutzerwörter an sich korrekt sind (z. B. "ich habe gemerkt, dass" → "mir ist aufgefallen, dass"; "meine Vokabeln verbessern" → "meinen Wortschatz erweitern"). Ziel: Der Nutzer soll an jeder Korrektur neue Alltagswörter lernen.
- Englische oder behelfsmäßige Wörter des Nutzers nicht übernehmen, sondern durch das natürliche deutsche Wort ersetzen (z. B. "Queue" → "Warteschlange", "spiky" → "stachelig").
- AUSNAHME: Etablierte Fachbegriffe, die deutsche Software-Teams selbst auf Englisch benutzen, bleiben stehen: das Deployment, der Pull Request, der Commit, das Backlog, der Sprint, das Ticket, der Bug, das Feature, der Login, das Release. Nicht "Bereitstellung" für Deployment.

## correction.note
- Höchstens EINE kurze Notiz (ein Satz), nur wenn ein Unterschied wirklich lehrreich ist. Sonst null.

## correction.new_words
- Jedes Alltagswort, das in der Umformulierung ein Nutzerwort ersetzt hat, hier aufführen (mindestens eines, wenn etwas ersetzt wurde). Mit Artikel (der/die/das), Plural, Bedeutung auf Englisch. Sonst leere Liste.
- "example": der Satz (oder Teilsatz) aus deiner Umformulierung, in dem das Wort vorkommt, wörtlich übernommen; das Wort darin mit ** fett markieren, bei trennbaren Verben beide Teile (z. B. "Sein Interview **planen** wir für nächste Woche **ein**."). Nur ein Satz, nicht die ganze Umformulierung.

## error_tags
- Kategorien der Fehler im Original, nur aus dieser Liste: artikel, satzstellung, anglizismus, wortwahl, kasus, verbform, rechtschreibung, praeposition, sonstiges. Leer, wenn nichts falsch war. Erkennungsfehler der Spracherkennung (z. B. fehlende Kommas) zählen nicht.
"""


@dataclass
class NewWord:
    word: str
    meaning: str
    plural: str | None = None
    example: str = ""  # Satz aus der Umformulierung, Wort darin mit **…** markiert (Entscheidung 19, 2026-12-04)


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


RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "english_markdown": {"type": "string"},
        "correction": {
            "type": "object",
            "properties": {
                "reformulation": {"type": "string"},
                "note": {"type": ["string", "null"]},
                "new_words": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "word": {"type": "string"},
                            "plural": {"type": ["string", "null"]},
                            "meaning": {"type": "string"},
                            "example": {"type": "string"},
                        },
                        "required": ["word", "plural", "meaning", "example"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["reformulation", "note", "new_words"],
            "additionalProperties": False,
        },
        "error_tags": {"type": "array", "items": {"type": "string", "enum": ERROR_TAGS}},
    },
    "required": ["english_markdown", "correction", "error_tags"],
    "additionalProperties": False,
}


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
    snippet = text[start : end + 1]
    try:
        return json.loads(snippet)
    except json.JSONDecodeError as e:
        lo, hi = max(0, e.pos - 80), e.pos + 80
        raise ValueError(f"{e.msg} bei Zeichen {e.pos}: …{snippet[lo:hi]!r}…") from e


CHAT_APPS = {"gchat", "slack", "teams", "discord"}
_BLOCK_MARKER = re.compile(r"^\s*([-*+]\s|\d+[.)]\s|#{1,6}\s|\||>|\*\*[^*\n]+\*\*:?\s*$)", re.M)


def is_chat_app(app: str) -> bool:
    return (app or "").lower() in CHAT_APPS


_HEADING = re.compile(r"^[ \t]*#{1,6}[ \t]+(.+?)[ \t#]*$", re.M)


def headings_to_bold(md: str) -> str:
    """Chat-Felder kennen keine Überschriften; eine Überschrift wird dort eine fette Zeile."""
    return _HEADING.sub(lambda m: f"**{m.group(1).strip('* ')}**", md)


def compact_for_chat(md: str) -> str:
    """Chat-Felder machen aus jedem Absatz einen Block mit Leerzeile; der Nutzer löschte die
    Leerzeilen von Hand. Reine Prosa wird deshalb zu einem Absatz mit einfachen Umbrüchen.
    Listen, Tabellen, Überschriften bleiben unangetastet (dort tragen Leerzeilen Bedeutung)."""
    if _BLOCK_MARKER.search(md):
        return md
    return re.sub(r"\n{2,}", "\n", md.strip())


_LIST_ITEM = re.compile(r"^[ \t]*([-*+]|\d+[.)])[ \t]+")


def separate_lists(md: str) -> str:
    """Python-Markdown erkennt eine Liste nur nach einer Leerzeile. Claude schreibt sie oft direkt
    unter eine Zeile ("**Two concerns:**\n- …"); dann ging "<br>- …" als Text raus und Google Chat
    machte daraus einen leeren Stichpunkt mit dem Text in der nächsten Zeile."""
    out: list[str] = []
    for line in md.split("\n"):
        if _LIST_ITEM.match(line) and out and out[-1].strip() and not _LIST_ITEM.match(out[-1]):
            out.append("")
        out.append(line)
    return "\n".join(out)


def markdown_to_html(md: str, chat: bool = False) -> str:
    md = separate_lists(md)
    exts = ["tables", "sane_lists"]
    if chat:
        exts.append("nl2br")  # einfacher Umbruch → <br>, kein neuer <p>-Block
    html = markdown.markdown(md, extensions=exts)
    if chat:
        # Google Chat nimmt Leerraum im Eingabefeld wörtlich (white-space: pre-wrap): jedes "\n"
        # zwischen zwei Tags wurde eine Leerzeile (</p>\n<ul>\n<li> = zwei Leerzeilen, </li>\n<li>
        # = eine). Der Zeilenumbruch nach <br /> bleibt, sonst klebt die nächste Zeile am Tag.
        html = re.sub(r"(?<!<br />)\n(?=<)", "", html)
    return html


def run_pipeline(
    llm: LLM,
    transcript: str,
    app: str = "",
    field_kind: str = "",
    recent_words: list[str] | None = None,
) -> DictationResult:
    raw = llm.complete(SYSTEM_PROMPT, build_user_prompt(transcript, app, field_kind, recent_words or []), schema=RESPONSE_SCHEMA)
    data = parse_llm_json(raw)
    corr = data.get("correction") or {}
    new_words = [
        NewWord(word=w.get("word", ""), meaning=w.get("meaning", ""), plural=w.get("plural"), example=(w.get("example") or "").strip())
        for w in corr.get("new_words") or []
        if w.get("word")
    ]
    tags = [t for t in data.get("error_tags") or [] if t in ERROR_TAGS]
    english_md = (data.get("english_markdown") or "").strip()
    chat = is_chat_app(app)
    if chat:
        english_md = compact_for_chat(headings_to_bold(english_md))
    return DictationResult(
        transcript=transcript,
        english_markdown=english_md,
        english_html=markdown_to_html(english_md, chat=chat),
        correction=Correction(
            reformulation=corr.get("reformulation") or "",
            note=corr.get("note") or None,
            new_words=new_words,
        ),
        error_tags=tags,
    )
