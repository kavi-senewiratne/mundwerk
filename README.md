# Mundwerk

Früher „Mach das!“ (umbenannt am 2026-12-04; Dienst- und Datenpfade heißen weiter `mach-das`).

Linke **Strg**-Taste gedrückt halten (in der Seitenleiste umstellbar; eine weitere Taste, Klick oder Mausrad während des Haltens bricht ab), auf Deutsch sprechen, loslassen. Die
englische, formatierte Fassung landet im fokussierten Eingabefeld im Browser.
Die deutsche Korrektur und die Aussprache zum Anhören (dein Wort, dann die richtige Aussprache) erscheinen in der Chrome-Seitenleiste. Abends gibt es
einen Tagesbericht mit den häufigsten Fehlern, neuen Wörtern und
Aussprache-Hinweisen.

Entscheidungen und Architektur: [docs/DESIGN.md](docs/DESIGN.md).

## Aufbau

| Teil | Ort | Aufgabe |
|---|---|---|
| Chrome-Erweiterung (MV3) | `extension/` | Taste, Aufnahme, Einfügen, Seitenleiste |
| Lokaler Server (FastAPI) | `server/` | Whisper (GPU), `claude -p`, Lerntagebuch, Zwischenablage-Fallback, Tagesbericht |
| systemd-Units | `systemd/` | Server beim Anmelden, Bericht um 18:00 |

Daten liegen unter `~/.local/share/mach-das/` (`journal/`, `audio/`).

## Installation

```bash
cd server && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

Optional, für die Aussprache-Analyse (eigene Umgebung, CPU-Torch, ca. 4 GB;
`openpronounce` bringt transformers, phonemizer und librosa mit):

```bash
cd server && python3 -m venv .venv-pron && .venv-pron/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu && .venv-pron/bin/pip install openpronounce
```

Der Laut-Erkenner ist standardmäßig **HuBERT German IPA v2**
(`q1805/hubert_large-german-IPA-v2`, ca. 1,2 GB, wird beim ersten Lauf von
Hugging Face geladen, oder vorab mit `.venv-pron/bin/hf download q1805/hubert_large-german-IPA-v2`).
Mit `MACHDAS_PRON_RECOGNIZER=openpronounce` nimmt der Tagesbericht stattdessen
den mehrsprachigen OpenPronounce-Erkenner; fällt der gewählte Erkenner aus,
springt der andere ein. `MACHDAS_PRONUNCIATION=0` schaltet die Analyse ab.

Von Hand prüfen (JSON wie `openpronounce --json`):

```bash
cd server && .venv-pron/bin/python sprachdiktat/pron_hubert.py tests/fixtures/deployment_de.wav "Ich habe heute das Deployment getestet und zwei Fehler gefunden. Der Login funktioniert nicht und der Export ist sehr langsam."
```

Dienste einrichten (Server + Timer):

```bash
./install.sh
```

Erweiterung laden: `chrome://extensions` → Entwicklermodus → „Entpackte
Erweiterung laden" → Ordner `extension/`. Dann einmal das Symbol klicken, die
Seitenleiste öffnen und auf „Mikrofon erlauben" klicken.

## Bedienung

- **Diktieren:** In ein Feld klicken, linke Strg-Taste halten, sprechen, loslassen. Nach etwa fünf Sekunden steht der englische Text im Feld. Rückgängig mit Strg+Z.
- **Ohne Feld / Google Docs:** Der Text kommt über die Zwischenablage und ein simuliertes Strg+V. Die alte Zwischenablage wird danach wiederhergestellt.
- **Seitenleiste:** Reiter „Jetzt" (Korrektur, Aussprache zum Anhören) und „Verlauf". Der Tagesbericht liegt als Datei unter `journal/` (Desktop-Benachrichtigung um 18:00).
- **Aussprache:** Nach dem Diktat erscheint im Reiter „Jetzt" nach etwa 10 bis 20 Sekunden die Karte „Aussprache": das Transkript mit markierten Wörtern. Ein Klick aufs Wort öffnet „Du" (dein Wort, aus der Aufnahme geschnitten) und „Richtig" (Piper-Stimme `de_DE-thorsten-medium`, Pfad über `MACHDAS_TTS_VOICE`, Standard `server/tests/fixtures/`). Der Tagesbericht fasst die wiederkehrenden Muster des Tages zusammen.
- **Tagesbericht von Hand:** `cd server && .venv/bin/python -m sprachdiktat.report`

## Tests

```bash
cd server && .venv/bin/pytest            # schnell, ohne GPU/Claude
```

```bash
cd server && .venv/bin/pytest -m ""      # inkl. Whisper (GPU) und echtem claude -p
```

```bash
cd extension && npx playwright test --project=fake-server   # Erweiterung mit Fake-Mikrofon/-Server
```

```bash
cd extension && npx playwright test --project=real-server   # gegen laufenden Server auf 7731
```

```bash
cd extension && tests/run-xvfb.sh        # Zwischenablage-Pfad mit Xvfb, xclip, xdotool
```

## Bekannte Grenzen

- Nur X11 für den Zwischenablage-Fallback (xclip, xdotool). Unter Wayland fehlt dieser Pfad.
- Tastenkürzel wirken nur, wenn ein Chrome-Fenster den Fokus hat.
- Google Sheets und Slides nehmen nur reinen Text an.
- Aussprache-Bewertung ist für Deutsch nicht kalibriert; nur wiederkehrende Muster sind belastbar.

## Lizenzen

- OpenPronounce: MIT.
- HuBERT German IPA v2 (`q1805/hubert_large-german-IPA-v2`): **CC BY-NC 4.0** – nur für
  private, nicht-kommerzielle Nutzung; Namensnennung des Modellautors (q1805, Hugging Face).
  Für eine kommerzielle Verwendung muss der Erkenner auf OpenPronounce zurückgestellt oder ein
  anders lizenziertes Modell eingesetzt werden.
