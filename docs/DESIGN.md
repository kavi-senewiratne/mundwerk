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
| 3 | Aufnahme | Gedrückthalten (push-to-talk) der **linken Strg-Taste** (Nutzerwunsch 2026-11-11; Laptop hat keine rechte Strg). In der Seitenleiste umstellbar. Andere Taste, Klick oder Mausrad während des Haltens bricht ab, damit Tastenkürzel normal bleiben. |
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
| 13 | Aussprache | Laut-Erkenner **HuBERT German IPA v2** (CC BY-NC, privat ok) in eigener CLI `pron_hubert.py` mit dem JSON-Format von OpenPronounce; erwartete Laute weiter aus espeak-ng. OpenPronounce (MIT) bleibt als Fallback und per `MACHDAS_PRON_RECOGNIZER` wählbar. Nur Einzelbefunde (abweichende Laute) werten, nicht die Gesamtnote. Abschaltbar. Umgesetzt 2026-11-11, siehe „Aussprache-Erkenner“. |
| 13b | Sofort-Hinweis | Nach jedem Diktat analysiert der Server die Aufnahme im Hintergrund (ein Thread, nacheinander) und legt `journal/aussprache/<id>.json` ab; die Seitenleiste fragt `GET /entries/<id>/pronunciation` alle 3 s nach (202 = läuft, 200 = Befunde, 404 = keine Analyse) und zeigt eine Karte „Aussprache“ unter der Korrektur. Nur Wortbefunde mit Sicherheit ≥ 0,8; Wörter, die espeak als fremdsprachig erkennt („(en)“-Marker), und Wörter, bei denen fast kein Laut passt (≥ 75 % Abstand: englische Wörter wie „folks“, abgeschnittene Aufnahmen), werden nicht gewertet. Jeder Befund kommt als deutscher Satz mit Beispielwörtern („Das ch wie in »ich« klang wie sch“), die Lautschrift steht klein darunter. Das Einfügen wartet nicht auf die Analyse. Gewünscht vom Nutzer am 2026-11-11. |

## Aussprache-Erkenner (2026-11-11)

Vergleich auf der Piper-TTS-Aufnahme `server/tests/fixtures/deployment_de.wav`
(perfekte Aussprache, 20 Wörter, 7 s):

| Erkenner | Laut-Fehlerquote (PER) | Wortbefunde | Laufzeit (CPU) |
|---|---|---|---|
| OpenPronounce (XLSR-53 mehrsprachig + espeak) | 0,255 | 3 (fehler, login, der) – alle falsch | ≈ 25 s |
| HuBERT German IPA v2 (`pron_hubert.py`) | 0,031 | 0 | ≈ 8 s |

Was HuBERT anders macht: Das Modell ist auf espeak-ng-Lautschrift für Deutsch
trainiert (Bundestag, Common Voice, MLS) und gibt Wortgrenzen, Betonung und
Länge mit aus; der Vergleich entfernt Betonung und Länge auf beiden Seiten und
zerlegt gehörte und erwartete Zeichenketten mit derselben Liste von
Mehrzeichen-Lauten (aɪ, aʊ, ɔø, ts, tʃ, pf …), damit Diphthonge nicht als zwei
Fehler zählen. Die Wort-Zuordnung, die Schwellen (40 % der Laute oder zwei
Laute) und die Abschwächung durch plausible Posteriors sind von OpenPronounce
übernommen, laufen aber ohne dessen Code (nur phonemizer, transformers, librosa).
Sprachwechsel-Marker von espeak („(en) … (de)“ bei „Login“) werden entfernt;
OpenPronounce zählte sie als Laute und meldete solche Wörter immer.

Echte Aufnahmen (drei Diktate vom 2026-11-11, Laptop-Mikrofon, 1,3 s, 1,3 s
und 67 s):

| Aufnahme | HuBERT PER / Befunde | OpenPronounce PER / Befunde |
|---|---|---|
| „Hallo, kannst du mich hören?“ | 0,32 / 1 (hallo → „lo“) | 0,53 / 3 (hallo, du fehlt, hören → „adən“) |
| „Hallo?“ | 0,50 / 1 (o → ə) | 0,50 / 0 |
| 67 s Jira-Kommentar, 95 Wörter | 0,11 / 3 (FCC 2×, Nachrichten) | 0,33 / 10 (entwickeln, wir 2×, also, als, ort …) |

Einschätzung: Die HuBERT-Befunde sind plausibel. „Nachrichten“ wurde als
/nakɾɪstən/ gehört (x → k, ç → s), ein typisches Muster bei den beiden
ch-Lauten; „FCC“ wurde englisch buchstabiert, während espeak die deutschen
Buchstabennamen erwartet (/ɛftsetse/), das ist ein Befund über die
Erwartung, nicht über die Aussprache. OpenPronounce meldet auf derselben
Aufnahme vor allem Erkenner-Rauschen („wir“ → /ɛ/, „entwickeln“ → /ntbɪɡə/)
und braucht die vierfache Zeit (54 s statt 15 s). Beide Erkenner hören bei der
ersten kurzen Aufnahme „lo“ statt „hallo“: Der Anfang der Aufnahme fehlt
vermutlich (Push-to-Talk startet zu spät), das ist ein Thema für die
Erweiterung, nicht für den Erkenner.

Konsequenzen für den Bericht: Abkürzungen und englische Namen (FCC, Fleet
Connect, Blue PC) erzeugen Befunde über die espeak-Erwartung; der Prompt des
Tagesberichts sagt bereits, nur mehrfach vorkommende Muster zu nennen.

Lizenz: HuBERT German IPA v2 steht unter **CC BY-NC 4.0** (Hugging Face,
Autor q1805) und darf nur privat, nicht kommerziell genutzt werden; für eine
kommerzielle Nutzung bleibt OpenPronounce (MIT) der Weg.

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
- HuBERT German IPA v2 setzt Betonungszeichen oft hinter den Vokal statt davor und hat Satzzeichen-Müll im Vokabular („[“, „«“, „…“); beides wird vor dem Vergleich entfernt.
- `hf download` (huggingface_hub 1.16) endet mit einem Typer-Traceback „Exit: 0“, obwohl der Download vollständig ist.
- espeak-ng 1.51 (Ubuntu-Paket) hat für „ur“ vor Konsonant keinen IPA-Laut: „durch“ → „d ?? ç“, ebenso „kurz“, „Burg“, „Turm“. HuBERT v2 ist auf genau diesen Labels trainiert und hört dort auch nichts („dç“); `pron_hubert.py` lässt die „?“ deshalb weg, statt das Wort als Fehler zu melden.
- espeak-ng lautiert englische Wörter ohne Sprachwechsel wie deutsche („folks“ → /fɔlks/, „up“ → /up/); der Erkenner hört etwas ganz anderes. Wörter, bei denen fast kein Laut passt, zählen deshalb als „nicht erkannt“ und nicht als Aussprachefehler.
- Google Docs tippt in einem `about:blank`-Rahmen; Content-Scripts brauchen dafür `match_about_blank` + `match_origin_as_fallback`. Die App-Erkennung nutzt den Hostnamen des obersten Fensters, und unsichtbare/abseits liegende Felder gelten als „kein Feld" (Zwischenablage-Weg). Nach dem Neuladen injiziert sich die Erweiterung selbst in offene Tabs (`scripting`).
