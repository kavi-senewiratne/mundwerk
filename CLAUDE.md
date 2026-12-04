# Mundwerk – Hinweise für Claude Code

Chrome-Erweiterung + lokaler FastAPI-Server. Linke Strg halten, Deutsch sprechen, loslassen:
die englische Fassung landet im fokussierten Feld, die deutsche Korrektur und die
Aussprache-Analyse in der Chrome-Seitenleiste. Abends ein Tagesbericht.
Bis 2026-12-04 hieß das Projekt „Mach das!“; Dienst- und Datenpfade heißen weiter `mach-das`.

## Aufbau

- `extension/` – Manifest V3: `background.js` (Tastatur, Offscreen-Aufnahme, Seitenleiste),
  `content.js` (Einfügen ins Feld), `sidepanel.*` (Leiste), `offscreen.*` + `recorder-worklet.js` (Mikrofon).
- `server/sprachdiktat/` – `app.py` (Endpunkte), `pipeline.py` (Korrektur-Prompt + JSON-Schema),
  `whisper.py` (Transkription, CPU-Fallback), `pronunciation.py` / `pron_hubert.py` (Aussprache),
  `wordaudio.py` (Schnipsel + Piper-Referenz), `melody.py` (Satzmelodie), `journal.py` / `report.py` (Tagebuch, Bericht).
- `systemd/` – User-Units `mach-das.service` (Server, Port 7731) und `mach-das-bericht.timer`.
- `docs/DESIGN.md` – nummerierte Entscheidungen; jede neue UI-Entscheidung dort eintragen.
- `docs/mockups/jetzt-seite.html` – einziges Mockup der Seitenleiste; Mockup zuerst, dann Code.
- Daten: `~/.local/share/mach-das/` (Journal, Audio). Nie ins Repo.

## Regeln

- Oberfläche Deutsch, Code und Commits Englisch. Keine Emojis, Lucide-Icons als SVG, Schriften selbst gehostet (`extension/fonts/`).
- Der Korrektur-Prompt in `pipeline.py` spiegelt die Chat-Korrekturregeln (Alltagswörter statt Nutzerwörter).
  Änderung an der Regel = Prompt und DESIGN.md „Korrektur-Regeln“ gemeinsam anpassen.
- `claude -p` wird mit `--setting-sources ""` und `--output-format json --json-schema` aufgerufen (`claude_cli.py`).
- Nach Änderungen an der Erweiterung: in `chrome://extensions` neu laden. Nach Server-Änderungen:
  `systemctl --user restart mach-das.service`.

## Tests (vor „fertig“ Pflicht)

```bash
cd server && .venv/bin/python -m pytest            # Server; Suites ohne GPU laufen auf CPU
cd extension && npx playwright test --project=fake-server   # Erweiterung gegen Fake-Server (Node 22 via nvm)
extension/tests/run-xvfb.sh -g "Seitenleiste"       # echter Diktat-Weg: Xvfb + xdotool + Playwright
```

Nie die laufende Instanz auf Port 7731 für Experimente benutzen: das verschmutzt das Journal.
Experimente auf Port 7732 mit eigenem Server (`MACHDAS_PORT=7732`).

## Fallen

- Chrome injiziert in Erweiterungsseiten `body { font-size: 75% }`: Schriftgrößen immer auf `body` setzen und messen.
- `chrome.sidePanel.open` braucht eine Nutzergeste; Strg allein zählt nicht.
- Verwaiste Content-Scripts behalten `chrome.runtime.id`: das neu injizierte Script übernimmt immer (Token).
- Diagnose-Log der Erweiterung: `strings ~/.config/google-chrome/Default/Local\ Extension\ Settings/<id>/*.log`.
