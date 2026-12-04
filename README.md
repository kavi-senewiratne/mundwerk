# Mundwerk

Formerly "Mach das!" (renamed on 2026-12-04; service and data paths are still called `mach-das`).

Hold the left **Ctrl** key (configurable in the side panel; any other key, click or mouse wheel while holding cancels), speak German, release. The English, formatted version lands in the focused input field in the browser.
The German correction and the pronunciation playback (your word, then the correct pronunciation) appear in the Chrome side panel. In the evening there is a daily report with the most frequent mistakes, new words and pronunciation hints.

Decisions and architecture: [docs/DESIGN.md](docs/DESIGN.md) (German).

## Structure

| Part | Location | Job |
|---|---|---|
| Chrome extension (MV3) | `extension/` | Key, recording, pasting, side panel |
| Local server (FastAPI) | `server/` | Whisper (GPU), `claude -p`, learning journal, clipboard fallback, daily report |
| systemd units | `systemd/` | Server at login, report at 18:00 |

Data lives under `~/.local/share/mach-das/` (`journal/`, `audio/`).

## Installation

```bash
cd server && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

Optional, for pronunciation analysis (separate environment, CPU torch, about 4 GB;
`openpronounce` brings transformers, phonemizer and librosa):

```bash
cd server && python3 -m venv .venv-pron && .venv-pron/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu && .venv-pron/bin/pip install openpronounce
```

The phone recogniser defaults to **HuBERT German IPA v2**
(`q1805/hubert_large-german-IPA-v2`, about 1.2 GB, downloaded from Hugging Face on first run,
or ahead of time with `.venv-pron/bin/hf download q1805/hubert_large-german-IPA-v2`).
With `MACHDAS_PRON_RECOGNIZER=openpronounce` the daily report uses the multilingual
OpenPronounce recogniser instead; if the chosen recogniser fails, the other one steps in.
`MACHDAS_PRONUNCIATION=0` disables the analysis.

Manual check (JSON like `openpronounce --json`):

```bash
cd server && .venv-pron/bin/python sprachdiktat/pron_hubert.py tests/fixtures/deployment_de.wav "Ich habe heute das Deployment getestet und zwei Fehler gefunden. Der Login funktioniert nicht und der Export ist sehr langsam."
```

Set up the services (server + timer):

```bash
./install.sh
```

Load the extension: `chrome://extensions` → Developer mode → "Load unpacked" → folder `extension/`.
Then click the icon once, open the side panel and click "Allow microphone".

## Usage

- **Dictate:** click into a field, hold the left Ctrl key, speak, release. After about five seconds the English text is in the field. Undo with Ctrl+Z.
- **No field / Google Docs:** the text arrives via the clipboard and a simulated Ctrl+V. The previous clipboard content is restored afterwards.
- **Side panel:** tabs "Jetzt" (correction, pronunciation playback) and "Verlauf" (history). The daily report is a file under `journal/` (desktop notification at 18:00).
- **Pronunciation:** about 10 to 20 seconds after a dictation the "Aussprache" card appears in the "Jetzt" tab: the transcript with marked words. Clicking a word opens "Du" (your word, cut from the recording) and "Richtig" (Piper voice `de_DE-thorsten-medium`, path via `MACHDAS_TTS_VOICE`, default `server/tests/fixtures/`). The daily report summarises the recurring patterns of the day.
- **Daily report by hand:** `cd server && .venv/bin/python -m sprachdiktat.report`

## Tests

```bash
cd server && .venv/bin/pytest            # fast, no GPU/Claude
```

```bash
cd server && .venv/bin/pytest -m ""      # incl. Whisper (GPU) and real claude -p
```

```bash
cd extension && npx playwright test --project=fake-server   # extension with fake microphone/server
```

```bash
cd extension && npx playwright test --project=real-server   # against a running server on 7731
```

```bash
cd extension && tests/run-xvfb.sh        # clipboard path with Xvfb, xclip, xdotool
```

## Known limits

- The clipboard fallback is X11 only (xclip, xdotool). Under Wayland this path is missing.
- Keyboard shortcuts only work while a Chrome window has focus.
- Google Sheets and Slides accept plain text only.
- Pronunciation scoring is not calibrated for German; only recurring patterns are reliable.

## Licences

- OpenPronounce: MIT.
- HuBERT German IPA v2 (`q1805/hubert_large-german-IPA-v2`): **CC BY-NC 4.0**, private, non-commercial use only;
  credit the model author (q1805, Hugging Face). For commercial use switch the recogniser back to
  OpenPronounce or use a differently licensed model.
