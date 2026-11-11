# Mach das! – Design-Entscheidungen

Stand: 2026-11-11. Ergebnis der Interview-Runde (grill-me).

## Ziel

Taste gedrückt halten, auf Deutsch sprechen, loslassen. Die englische,
formatierte Fassung landet im fokussierten Eingabefeld im Browser. Die
deutsche Korrektur und die Übersetzung erscheinen in der Chrome-Seitenleiste.
Nebenbei entsteht ein Lerntagebuch mit Fehlerstatistik, Vokabeln und
Aussprache-Hinweisen.

## Architektur

```
Chrome-Erweiterung (MV3)                 Lokaler Server (Python, localhost:7731)
┌──────────────────────────┐             ┌───────────────────────────────────┐
│ Seitenleiste             │  WAV POST   │ FastAPI                           │
│  - Mikrofon-Aufnahme     │ ──────────► │  - faster-whisper large-v3 (GPU)  │
│  - Korrektur, Übersetzung│ ◄────────── │  - claude -p (Sonnet) JSON        │
│  - Verlauf, Reiter Heute │   JSON      │  - Lerntagebuch (Markdown/JSONL)  │
│ Content-Script           │             │  - Clipboard-Fallback (xclip +    │
│  - rechte Ctrl-Taste     │             │    xdotool Ctrl+V)                │
│  - Feld erkennen/einfügen│             │  - Tagesbericht 18:00             │
│  - Einfügen prüfen       │             │  - Aussprache (OpenPronounce,     │
└──────────────────────────┘             │    später HuBERT German IPA v2)   │
                                         └───────────────────────────────────┘
```

## Entscheidungen

| Nr | Frage | Entscheidung |
|---|---|---|
| 1 | LLM-Zugang | Lokaler Server ruft `claude -p` auf (kein API-Schlüssel, Firmen-Login). Hook abgeschaltet mit `--setting-sources ""`. |
| 2 | Spracherkennung | faster-whisper large-v3 auf RTX 5080, Sprachhinweis `de`, Fachwort-Prompt. |
| 3 | Aufnahme | Gedrückthalten (push-to-talk) der **rechten Ctrl-Taste**; Content-Script überwacht keydown/keyup. |
| 4 | Formatierung | Pro Feldtyp: HTML in `contenteditable`, Markdown/Text in `textarea`/`input`. Stilregeln: fette Einleitungsphrase in Stichpunkten, Tabellen nur für Strukturiertes, keine Emojis. |
| 4b | Apps | Gmail, Jira, Confluence, GitHub, Bitbucket, Google Docs/Slides/Sheets. |
| 5 | Einfügen | Zuerst direkt ins fokussierte Feld, Ergebnis prüfen; bei Fehlschlag Zwischenablage + Ctrl+V über Server (xclip/xdotool, alte Zwischenablage wird wiederhergestellt). |
| 6 | Anzeige | Chrome-Seitenleiste (side panel) mit Verlauf. Mikrofon wird dort aufgenommen. |
| 7 | Bestätigung | Keine. Sofort einfügen, Ctrl+Z als Rückgängig. Einfügen an Cursor-Position. Leeres Ergebnis: nichts einfügen. |
| 8 | Zielsprache | Immer Englisch. Tonfall nach App (Gmail förmlich, Jira/GitHub knapp). |
| 9 | Modell | Sonnet, **ein** Aufruf liefert Übersetzung + Korrektur + Fehlerkategorien als JSON. |
| 10 | Server-Start | systemd-Benutzerdienst. |
| 11 | Lerntagebuch | Dauerhaft: `journal/YYYY-MM-DD.md`, `journal/entries.jsonl`, `journal/vokabeln.md`. Letzte Vokabeln gehen in den Prompt. |
| 12 | Tagesbericht | 18:00 per systemd-Timer: häufigste Fehlerkategorien, Beispiele, Top-3-Baustellen. Markdown-Datei, Reiter „Heute", Desktop-Benachrichtigung. Audio wird lokal gespeichert. |
| 13 | Aussprache | OpenPronounce (MIT) als Gerüst, Laut-Erkenner später gegen HuBERT German IPA v2 (CC BY-NC, privat ok) tauschen. Nur Einzelbefunde (abweichende Laute) werten, nicht die Gesamtnote. Abschaltbar. |

## Datenschutz

Die Erweiterung liest keinen Seiteninhalt. Nur das gesprochene Audio und
der daraus erzeugte Text verlassen die Seitenleiste, und zwar nur zum lokalen
Server. Der Server schickt Text an Claude über das Firmen-Login.

## Korrektur-Regeln (aus ~/.claude/format-reminder.sh und Memory)

- Natürliche muttersprachliche Neuformulierung, keine Fehlerliste.
- Höchstens eine Pfeil-Notiz (→ …), nur wenn lehrreich.
- „Neue Wörter:" mit Artikel, Plural, Bedeutung, nur wenn relevant.
- Englische/behelfsmäßige Wörter des Nutzers durch das deutsche Alltagswort ersetzen.
- Zusätzlich (nur für das Tagebuch, nicht sichtbar): Fehlerkategorien
  `artikel`, `satzstellung`, `anglizismus`, `wortwahl`, `kasus`, `verbform`,
  `rechtschreibung`, `praeposition`, `sonstiges`.

## Nicht in Version 1

- Zielsprache Deutsch
- Vorschau vor dem Einfügen
- Live-Text während des Sprechens

## Beim Bauen gelernt (2026-11-11)

- `claude -p` braucht `--setting-sources ""`, sonst injiziert der Format-Hook das Drei-Bereiche-Format.
- faster-whisper findet cuBLAS/cuDNN nicht systemweit; die pip-Pakete `nvidia-cublas-cu12` und `nvidia-cudnn-cu12` werden in `whisper.py` per ctypes vorgeladen.
- Whisper large-v3 auf der RTX 5080: ~1 s für 7 s Audio; Gesamtkette Loslassen → Text im Feld ≈ 5 s.
- Claude ersetzte „Deployment" anfangs durch „Bereitstellung"; der Prompt hat jetzt eine Ausnahme-Liste etablierter Fachbegriffe.
- FastAPI nimmt bei doppelten Routen die zuerst registrierte; der Whisper-Status gehört deshalb in `create_app`.
- `hidden`-Attribut verliert gegen `display:flex`; die Seitenleiste braucht `[hidden]{display:none!important}`.
- Google Docs/Slides/Sheets laufen alle unter `docs.google.com`; diese Domain erzwingt den Zwischenablage-Pfad.
- Playwright: Chromium mit `--use-file-for-fake-audio-capture=<wav>%noloop` spielt die Piper-Testaufnahme als Mikrofon ab; so läuft die komplette echte Kette im Test.
- OpenPronounce läuft in einer eigenen venv (`server/.venv-pron`, CPU-Torch), um Konflikte mit faster-whisper zu vermeiden.
