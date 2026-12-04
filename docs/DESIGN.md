# Mundwerk – Design-Entscheidungen

Stand: 2026-11-11, Ergebnis der Interview-Runde (grill-me); Umbau der Seitenleiste 2026-12-04 (Nr. 14–17). Bis 2026-12-04 hieß die App „Mach das!“; Dienst (`mach-das.service`) und Datenordner (`~/.local/share/mach-das/`) behalten den alten Namen.

## Ziel

Taste gedrückt halten, auf Deutsch sprechen, loslassen. Die englische,
formatierte Fassung landet im fokussierten Eingabefeld im Browser. Die
deutsche Korrektur und die Aussprache zum Anhören erscheinen in der Chrome-Seitenleiste.
Nebenbei entsteht ein Lerntagebuch mit Fehlerstatistik, Vokabeln und
Aussprache-Hinweisen.

## Architektur

```
Chrome-Erweiterung (MV3)                 Lokaler Server (Python, localhost:7731)
┌──────────────────────────┐             ┌───────────────────────────────────┐
│ Seitenleiste             │  WAV POST   │ FastAPI                           │
│  - Mikrofon-Aufnahme     │ ──────────► │  - faster-whisper large-v3 (GPU)  │
│  - Korrektur, Aussprache │ ◄────────── │  - claude -p (Sonnet) JSON        │
│  - Verlauf               │   JSON      │  - Lerntagebuch (Markdown/JSONL)  │
│ Content-Script           │             │  - Clipboard-Fallback (xclip +    │
│  - rechte Ctrl-Taste     │             │    xdotool Ctrl+V)                │
│  - Feld erkennen/einfügen│             │  - Tagesbericht 18:00             │
│  - Einfügen prüfen       │             │  - Aussprache (OpenPronounce,     │
└──────────────────────────┘             │    später HuBERT German IPA v2)   │
                                         │  - Wort-Audio: Schnipsel + Piper  │
                                         └───────────────────────────────────┘
```

## Entscheidungen

| Nr | Frage | Entscheidung |
|---|---|---|
| 1 | LLM-Zugang | Lokaler Server ruft `claude -p` auf (kein API-Schlüssel, Firmen-Login). Hook abgeschaltet mit `--setting-sources ""`. |
| 2 | Spracherkennung | faster-whisper large-v3 auf RTX 5080, Sprachhinweis `de`, Fachwort-Prompt. |
| 3 | Aufnahme | Gedrückthalten (push-to-talk) der **linken Strg-Taste** (Nutzerwunsch 2026-11-11; Laptop hat keine rechte Strg). In der Seitenleiste umstellbar. Andere Taste, Klick oder Mausrad während des Haltens bricht ab, damit Tastenkürzel normal bleiben. |
| 4 | Formatierung | Pro Feldtyp: HTML in `contenteditable`, Markdown/Text in `textarea`/`input`. Stilregeln: fette Einleitungsphrase in Stichpunkten, Tabellen nur für Strukturiertes, keine Emojis. Länge entscheidet (2026-11-23): kurz = ein Absatz Fließtext, lang = Überschriften, Unterüberschriften, Stichpunkte; in Chat-Apps werden Überschriften zu fetten Zeilen (`headings_to_bold`). |
| 4b | Apps | Gmail, Jira, Confluence, GitHub, Bitbucket, Google Docs/Slides/Sheets. |
| 5 | Einfügen | Zuerst direkt ins fokussierte Feld, Ergebnis prüfen; bei Fehlschlag Zwischenablage + Ctrl+V über Server (xclip/xdotool, alte Zwischenablage wird wiederhergestellt). |
| 6 | Anzeige | Chrome-Seitenleiste (side panel) mit Verlauf. Mikrofon wird dort aufgenommen. |
| 7 | Bestätigung | Keine. Sofort einfügen, Ctrl+Z als Rückgängig. Einfügen an Cursor-Position. Leeres Ergebnis: nichts einfügen. |
| 8 | Zielsprache | Immer Englisch. Tonfall nach App (Gmail förmlich, Jira/GitHub knapp). |
| 9 | Modell | Sonnet, **ein** Aufruf liefert Übersetzung + Korrektur + Fehlerkategorien als JSON. |
| 10 | Server-Start | systemd-Benutzerdienst. |
| 11 | Lerntagebuch | Dauerhaft: `journal/YYYY-MM-DD.md`, `journal/entries.jsonl`, `journal/vokabeln.md`. Letzte Vokabeln gehen in den Prompt. |
| 12 | Tagesbericht | 18:00 per systemd-Timer: häufigste Fehlerkategorien, Beispiele, Top-3-Baustellen. Markdown-Datei, Desktop-Benachrichtigung (nennt den Dateipfad). Audio wird lokal gespeichert. Reiter „Heute“ gestrichen am 2026-12-04 (Nr. 16). |
| 13 | Aussprache | Laut-Erkenner **HuBERT German IPA v2** (CC BY-NC, privat ok) in eigener CLI `pron_hubert.py` mit dem JSON-Format von OpenPronounce; erwartete Laute weiter aus espeak-ng. OpenPronounce (MIT) bleibt als Fallback und per `MACHDAS_PRON_RECOGNIZER` wählbar. Nur Einzelbefunde (abweichende Laute) werten, nicht die Gesamtnote. Abschaltbar. Umgesetzt 2026-11-11, siehe „Aussprache-Erkenner“. |
| 13b | Sofort-Hinweis | Nach jedem Diktat analysiert der Server die Aufnahme im Hintergrund (ein Thread, nacheinander) und legt `journal/aussprache/<id>.json` ab; die Seitenleiste fragt `GET /entries/<id>/pronunciation` alle 3 s nach (202 = läuft, 200 = Befunde, 404 = keine Analyse) und zeigt eine Karte „Aussprache“ unter der Korrektur. Nur Wortbefunde mit Sicherheit ≥ 0,8; Wörter, die espeak als fremdsprachig erkennt („(en)“-Marker), und Wörter, bei denen fast kein Laut passt (≥ 75 % Abstand: englische Wörter wie „folks“, abgeschnittene Aufnahmen), werden nicht gewertet. Das Einfügen wartet nicht auf die Analyse. Gewünscht vom Nutzer am 2026-11-11. Darstellung seit 2026-12-04 nach Nr. 14 (Satz mit markierten Wörtern, Hören statt Lesen); Erklärsatz und Lautschrift bleiben im JSON, die Leiste zeigt sie nicht mehr. |

| 14 | Aussprache zum Anhören (2026-12-04) | Anlass: Nutzer fand die Textbefunde („Das ch klang wie s“, Lautschrift) nutzlos, will den Fehler hören. Gewählt Variante C aus `docs/mockups/jetzt-seite.html`: das Transkript als Satz, auffällige Wörter gold markiert; Klick öffnet einen Aufklapper mit **Du** (das Wort aus der eigenen Aufnahme, Wortzeiten aus den HuBERT-CTC-Frames à 20 ms, 0,12 s Luft davor, 0,18 s danach, `wordaudio.clip_wav`) und **Richtig** (Piper, Stimme `de_DE-thorsten-medium`, `--length-scale 1.15`, Ergebnis je Wort unter `journal/aussprache/stimme/`). Endpunkte `GET /entries/{id}/words/{position}/mine.wav` und `…/reference.wav`; `position` = Index im Wort-Raster `\b[\w']+\b`, die Leiste nutzt dasselbe Raster. Ohne Wortzeiten (Wort nicht gehört) gibt es keinen „Du“-Knopf; antwortet der Server 404, verschwindet der Knopf. Verworfen: A (zwei Knöpfe je Wort als Liste, lang bei vielen Befunden), B (ein Knopf spielt das Paar, Referenz nicht einzeln hörbar). |
| 14b | Empfindlichkeit der Aussprache-Befunde (2026-12-04) | Anlass: Nutzer diktierte mit Akzent, die Karte blieb leer („merkwürdig“). Messung auf der Aufnahme: „Fläche“ wurde als /flɛʃə/ gehört, fiel aber durch zwei OpenPronounce-Regeln (Wort erst ab 40 % abweichender Laute oder zwei Lauten; Abweichung zählt null, sobald das Modell dem erwarteten Laut ≥ 5 % gibt, hier 11,7 %). Neu in `pron_hubert.py`: Wort ab **20 %** der Laute oder **einem Laut mit Sicherheit ≥ 0,6**; Plausibilität schwächt linear bis 50 % ab; `LIVE_MIN_CONFIDENCE` 0,8 → 0,6. Messung über sechs echte Aufnahmen und die Piper-Referenz (`schwelle.py`-Experiment): Piper weiter 0 Befunde; echte Muster werden sichtbar (ach → k in gemacht/machen/Woche/gesprochen, ch → sch in Fläche, ng → n in klingt, tz → s in jetzt). Nebenbefund: Namen und englische Wörter (Kevin, Crystal, RoboPark, on) erzeugten Befunde, weil espeak deutsche Laute erwartet; `live_findings` überspringt jetzt Wörter, die wörtlich (gleiche Schreibung) im englischen Text stehen (`skipped.name`). Verworfen: feste Liste typischer Lerner-Laute (Nutzer wollte die Schwelle, nicht eine Liste). |
| 14c | Erklärung im Wort-Aufklapper (2026-12-04) | Anlass: Nutzer wollte „einen kleinen Satz, was genau falsch war, etwas Verständliches“. Gewählt Variante C aus `docs/mockups/jetzt-seite.html` §03: unter „Du“ steht der gehörte Laut (»sch«), unter „Richtig“ der erwartete (»ch« wie in »ich«); fehlender Laut = „nicht zu hören“. Dafür liefert der Server je Befund `focus` (ein Befund je Wort: zuerst eine Vertauschung innerhalb der Klasse Vokal/Konsonant, sonst ein fehlender Laut, sonst die erste benennbare Vertauschung; Lautnamen ohne Klammern), `hint` ist der Satz dazu. Anlass für „ein Befund“: „mit“ hatte „Das »t« klang wie »e«; nicht zu hören: »i«“, der erste Teil ein Zuordnungsfehler. Verworfen: A (ein Satz über den Knöpfen), B (Satz + Übungstipp, Aufklapper wird hoch). |
| 14d | Strenger bei Vertauschungen (2026-12-04) | Anlass: Nutzer: „strenger sein und mehr Wörter korrigieren“. Messung über 13 Aufnahmen vom 3.12. (353 Wörter) und Piper-Referenz: Schwellen pauschal senken (10 %/0,4/LIVE 0,4 bzw. 0,3/Plausibilität 0,8) bringt vor allem Auslassungs-Rauschen (»wir« ohne r, End-t, Schwa) und auf der Piper-Referenz 3–4 neue Fehlalarme. Vertauschungen (anderer Laut an der Stelle) sind dagegen fast immer echter Akzent. Gebaut: `PHONE_SWAP_MIN_EDITS` 0,3 und `PHONE_SWAP_PLAUSIBLE_POSTERIOR` 0,8 nur für Vertauschungen; Auslassungen bleiben bei 0,6/0,5. Ergebnis 29 → 38 Befunde, neu u. a. »welche« ch→sch, »aufgaben« g→k; Rauschen dabei: m↔n (»von«, »um«) und espeaks kurzes e in »Weg«; Piper +1 (»dem« m→n). Verworfen: feste Liste typischer Lerner-Laute (siehe 14b). |
| 18 | Seitenleiste öffnet sich nicht von selbst (2026-12-04) | Messung: Chrome öffnet die Leiste (`sidePanel.open`) nur innerhalb von 5 s nach einem Klick oder einer Buchstabentaste; die Strg-Taste allein ist keine Nutzergeste (Modifier sind in Chromium ausgenommen; Playwright-Experiment: Klick, 6 s warten, Strg 0,7 s → „may only be called in response to a user gesture“; Klick + 7 s halten → ebenso). Einzige Öffnung am 4.12.: Diktat 1,8 s direkt nach dem Klick ins Feld. Entscheidung offen: A nichts bauen (Leiste bleibt pro Fenster offen, einmal per Symbol öffnen) oder B beim Klick ins Textfeld öffnen (Klick ist die Geste, Fokus springt einmal in die Leiste). |
| 19 | Beispielsatz in „Heute gelernt“ (2026-12-04) | Anlass: Nutzer: „statt nur Worte einen Satz, wo das Wort reinpasst, damit ich Kontext habe“. Gewählt Variante A aus `docs/mockups/jetzt-seite.html` §04: der Satz aus der Umformulierung, in dem das Wort vorkommt; das Modell liefert ihn als Feld `example` je neuem Wort mit `**…**` um das Wort (bei trennbaren Verben beide Teile), die Leiste macht daraus Fettdruck, sonst reiner Text. Auch im Tagebuch (`– „…“`). Verworfen: B (neuer Alltagssatz vom Modell, kann gestelzt klingen), C (beide, drei Zeilen je Wort). Die Leiste kann den Satz nicht selbst schneiden (gebeugte und trennbare Formen). |
| 20 | Satzmelodie (2026-12-04) | Anlass: Nutzerziel „akzentfrei wie ein Muttersprachler“; der Laut-Erkenner hört einzelne Laute, nicht Melodie und Vokallänge. **Vokallänge aus den HuBERT-Frames geht nicht:** CTC ist spitz (jeder Laut belegt 1–2 Frames, egal wie lang er klingt); Abstand zum nächsten Laut-Einsatz trennt lang/kurz auf Piper nur schwach (lang 4,1, kurz 2,8 Frames, aber »liegt« i = 3 wie »das« a = 3) → als Befund unbrauchbar, nicht gebaut. **Gebaut: Satzmelodie.** `melody.py` schätzt F0 per normierter Autokorrelation (40-ms-Fenster, 10-ms-Schritt, 60–400 Hz, stimmhaft ab Korrelation 0,4 und Energie ≥ 2 % des 95. Perzentils; nur numpy), rechnet in Halbtöne relativ zum Sprecher-Median, 120 Punkte zwischen erstem und letztem stimmhaften Fenster, 1-2-1-geglättet. Endpunkte `GET /entries/{id}/melody` (beide Kurven, Cache `journal/aussprache/melodie/<id>.json`), `…/sentence/mine.wav` (ganze Aufnahme), `…/sentence/reference.wav` (Piper spricht das Transkript, nicht die Umformulierung: gleiche Wörter, gleiche Melodie-Grundlage). Leiste: unter dem Satz eine Karton-Fläche mit zwei Linien (Richtig gold, Du navy) und „Du“ / „Richtig“ für den ganzen Satz; ohne Stimme bleibt die Fläche weg. Messung Eintrag 12:21: Nutzer 105 Hz, 5,9 Halbtöne Spanne; Piper 128 Hz, 11,0 Halbtöne, also deutlich flacher gesprochen. Grenze: Piper ist eine Maschinenstimme, als Melodie-Vorbild nur grob. Ohne Mockup gebaut auf Nutzeranweisung „löse die Lücke, wie du es kannst, und teste“. |
| 21 | Satzmelodie: markierte Stelle (2026-12-04) | Anlass: Nutzer zu den Kurven: „ich weiß nicht, was ich tun kann damit“, die Satz-Knöpfe „Du / Richtig“ gefallen. Mockup §05 mit A (nur Knöpfe), B (Zahl unter dem Knopf, „6 Halbtöne auf und ab“ / „11 Halbtöne“), C (Kurve bleibt, Stelle mit dem größten Unterschied als Gold-Wash plus ein Satz mit dem Wort). Gewählt: C. Server (`melody.spot`): je Wort ein Kurvenbereich aus Buchstabenanteilen über der stimmhaften Spanne (die Piper-Referenz hat keine Wortzeiten; die eigene Aufnahme nimmt denselben Schätzer, damit beide gleich verzerrt sind), Wort mit dem größten Abstand der Mittelwerte, unter 2 Halbtönen keine Stelle. Sechs Wortlaute aus Richtung der Referenz (hoch/runter/ruhig) × eigene Lage (höher/tiefer). Alte Melodie-Ablagen ohne `spot` werden beim nächsten Abruf ergänzt. Eintrag 12:21 heute: »fragen« am Satzende, Referenz 6,3 Halbtöne unter dem Mittel, Kavi 0,3 darüber (Satzende fällt nicht). Mockup auf Wunsch auf §05 gekürzt, alte Abschnitte gelöscht. | Wortzeiten per Aligner (genauer, zweites Modell); mehrere Stellen markieren (Rauschen, TASTE: eine Sache je Karte). |
| 15 | Name und Marke (2026-12-04) | „Mundwerk“ (statt „Mach das!“) mit der Marke „Sprechblase mit Klangbalken“ (Creme-Kachel, Navy-Outline, harter Offset-Schatten, Gold), `extension/icons/logo.svg`, PNGs per Playwright gerendert. Verworfen: Namen „Sag mal“ und „Klartext“, Marken „Blase mit Haken“ und „Mund mit Schallwellen“. Dienstname und Datenordner bleiben `mach-das`, damit nichts migriert werden muss. |
| 16 | Seitenleiste ohne Englisch-Karte und ohne Reiter „Heute“ (2026-12-04) | Der englische Text steht ohnehin im Feld; der Reiter „Heute“ (Fehlerstatistik, Tagesbericht) wurde nie gebraucht. Beides gestrichen, auch der Englisch-Text im Verlauf und der Kopieren-Knopf. Der Tagesbericht entsteht weiter als Datei. Dafür neu: Karte **„Heute gelernt“** auf der Seite „Jetzt“ (Mockup §02, Wahl A am 2026-12-04): alle neuen Wörter des Tages aus `GET /journal/today`, neueste zuerst, jedes Wort einmal, Zeile = fettes Wort, darunter Plural · Bedeutung; ohne Uhrzeit (Nutzer: „die Zeit brauche ich nicht“); ohne Wörter keine Karte. Verworfen: B (Liste in der Korrektur-Karte, Karte wird lang), C (Wort-Chips mit Aufklapper, ein Klick mehr). |
| 17 | Gestaltung nach TASTE.md (2026-12-04) | Creme-Karton `#FAF7F0`, Navy-Ink `#26264f` als Rand (1,5 px) und harter Offset-Schatten (3 px) je Karte, Gold für Aktionen, Baloo 2 (Display) + Inter (Fließtext), beide selbst gehostet in `extension/fonts/` (OFL). Ein helles Thema, kein Dunkelmodus. Lucide-Icons statt Emojis in den Kartentiteln. Korrektur aus dem Mockup-Review: ein Aufklapper **in** einer Karte mit Schatten bekommt keinen eigenen Rand und Schatten, nur eine Karton-Fläche (`--surface-2`). Schriftgrößen 16/17/14 px (Chrome injiziert 75 % in Erweiterungsseiten, deshalb explizit auf `body`). |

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
- Auch korrekte Nutzerwörter durch die Wendung ersetzen, die ein Muttersprachler im Alltag nehmen würde, und das ersetzte Wort unter „Neue Wörter" aufführen (Wortschatz heben, gewünscht am 2026-11-15).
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
- Google Chat (2026-12-02): das Eingabefeld nimmt Leerraum wörtlich (`white-space: pre-wrap`); die `\n` zwischen Tags aus Python-Markdown (`</p>\n<ul>\n<li>`, `</li>\n<li>`) wurden sichtbare Leerzeilen. Für Chat-Apps entfernt `markdown_to_html` deshalb jeden Umbruch vor einem Tag, nur der nach `<br />` bleibt.
- Vergessene Aufnahme (2026-12-04, Fehler „Aufnahme: Array buffer allocation failed“): Strg + andere Taste nach 19–92 ms schickt den Abbruch, während das Offscreen-Dokument noch auf `getUserMedia` wartet. Der Abbruch fand keine laufende Aufnahme vor und verpuffte; das Mikrofon lief 16 Stunden weiter (64 KB/s Float32), bis der nächste Stopp den Puffer nicht mehr zusammensetzen konnte. Drei Riegel: (1) das Offscreen-Dokument arbeitet Befehle nacheinander ab, ein Abbruch wartet das Starten ab; (2) `onStart` prüft nach dem Mikrofon-Start, ob die Sitzung inzwischen abgebrochen wurde, und stoppt dann selbst (`late-cancel` im Diagnose-Protokoll); (3) nach 10 Minuten gibt das Offscreen-Dokument das Mikrofon von sich aus frei. Tests: „Abbruch direkt nach dem Tastendruck …“ und „Offscreen: Abbruch, der während des Mikrofon-Starts eintrifft …“.
- Whisper ohne GPU (2026-12-04): Nach einem apt-Update passte der NVIDIA-Userspace nicht mehr zum Kernelmodul, `WhisperModel(device="auto", compute_type="float16")` scheiterte mit „Requested float16 compute type …“. `WhisperTranscriber` weicht dann auf CPU/int8 aus (Warnung im Log, Diktat dauert Sekunden länger) statt den Dienst ohne Erkennung laufen zu lassen; nach dem Neustart des Rechners lädt die GPU-Fassung wieder.
- Diagnose-Protokoll aus dem Chrome-Profil lesen: Chrome schreibt Zahlen > 2³¹ als `1.796e+12`, Schlüssel alphabetisch sortiert (`{"ev":…,"t":…}`); ein `grep` auf `{"t":<Ganzzahl>` findet nichts.
