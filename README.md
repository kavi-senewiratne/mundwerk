# Mach das!

Rechte **Strg**-Taste gedrückt halten, auf Deutsch sprechen, loslassen. Die
englische, formatierte Fassung landet im fokussierten Eingabefeld im Browser.
Die deutsche Korrektur erscheint in der Chrome-Seitenleiste. Abends gibt es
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

Optional, für die Aussprache-Analyse (eigene Umgebung, CPU-Torch, ca. 4 GB):

```bash
cd server && python3 -m venv .venv-pron && .venv-pron/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu && .venv-pron/bin/pip install openpronounce
```

Dienste einrichten (Server + Timer):

```bash
./install.sh
```

Erweiterung laden: `chrome://extensions` → Entwicklermodus → „Entpackte
Erweiterung laden" → Ordner `extension/`. Dann einmal das Symbol klicken, die
Seitenleiste öffnen und auf „Mikrofon erlauben" klicken.

## Bedienung

- **Diktieren:** In ein Feld klicken, rechte Strg-Taste halten, sprechen, loslassen. Nach etwa fünf Sekunden steht der englische Text im Feld. Rückgängig mit Strg+Z.
- **Ohne Feld / Google Docs:** Der Text kommt über die Zwischenablage und ein simuliertes Strg+V. Die alte Zwischenablage wird danach wiederhergestellt.
- **Seitenleiste:** Reiter „Jetzt" (Korrektur, Übersetzung, Transkript), „Verlauf", „Heute" (Fehlerstatistik, Tagesbericht).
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
