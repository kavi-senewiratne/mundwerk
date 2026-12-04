import json
import logging
import subprocess
import wave
from dataclasses import asdict
from datetime import date
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from sprachdiktat.claude_cli import ClaudeCLIError
from sprachdiktat import pronunciation as pron
from sprachdiktat.journal import Journal
from sprachdiktat.llm import LLM
from sprachdiktat.paste import PasteError, SystemPaster
from sprachdiktat.pipeline import markdown_to_html, run_pipeline
from sprachdiktat.pron_hubert import _WORD_RE as WORD_RE
from sprachdiktat.report import generate_report, report_path
from sprachdiktat.transcriber import Transcriber
from sprachdiktat.melody import melody, spot
from sprachdiktat.wordaudio import Speaker, clip_wav, find_voice

log = logging.getLogger(__name__)

DEFAULT_DATA_DIR = Path.home() / ".local" / "share" / "mach-das"


class PasteRequest(BaseModel):
    text: str = ""
    html: str = ""


def create_app(
    transcriber: Transcriber | None = None,
    llm: LLM | None = None,
    data_dir: Path | str | None = None,
    paster: SystemPaster | None = None,
    pronunciation: bool | None = None,
    pronunciation_worker: pron.PronunciationWorker | None = None,
    speaker: Speaker | None = None,
) -> FastAPI:
    app = FastAPI(title="Mundwerk")
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^chrome-extension://.*$",
        allow_methods=["*"],
        allow_headers=["*"],
    )
    journal = Journal(Path(data_dir) if data_dir else DEFAULT_DATA_DIR)
    paster = paster or SystemPaster()
    # Sofort-Aussprachehinweise: Analyse im Hintergrund nach jedem Diktat, Abruf pro Eintrag.
    if pronunciation_worker is None and (pronunciation if pronunciation is not None else pron.available()):
        pronunciation_worker = pron.PronunciationWorker(journal)
    worker = pronunciation_worker
    # Richtige Aussprache je Wort (Piper); ohne Stimme antwortet der Endpunkt mit 404, die Leiste zeigt den Knopf nicht.
    if speaker is None and find_voice() is not None:
        speaker = Speaker(journal.journal_dir / "aussprache" / "stimme")

    @app.get("/health")
    def health():
        return {"status": "ok", "whisper": getattr(transcriber, "state", "ready")}

    @app.post("/transcribe")
    async def transcribe(request: Request):
        """Nur Whisper, keine Korrektur, kein Tagebuch – für Questie (Brücke reicht WAV durch).
        Nimmt den rohen Körper (audio/wav) oder Multipart mit Feld „audio“."""
        ctype = request.headers.get("content-type", "")
        if ctype.startswith("multipart/form-data"):
            form = await request.form()
            upload = form.get("audio")
            wav = await upload.read() if upload is not None else b""
        else:
            wav = await request.body()
        if not wav:
            raise HTTPException(status_code=400, detail="kein Audio")
        try:
            transcript = transcriber.transcribe(wav)
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=f"Whisper nicht bereit: {e}")
        return {"text": transcript.text.strip()}

    @app.post("/dictate")
    async def dictate(
        audio: UploadFile = File(...),
        app_name: str = Form("", alias="app"),
        field_kind: str = Form(""),
    ):
        wav = await audio.read()
        transcript = transcriber.transcribe(wav)
        if not transcript.text.strip():
            return {
                "id": None,
                "transcript": "",
                "english_markdown": "",
                "english_html": "",
                "correction": {"reformulation": "", "note": None, "new_words": []},
                "error_tags": [],
            }
        try:
            result = run_pipeline(
                llm,
                transcript.text,
                app=app_name,
                field_kind=field_kind,
                recent_words=journal.recent_words(),
            )
        except ClaudeCLIError as e:
            log.error("Claude-Aufruf fehlgeschlagen: %s", e)
            raise HTTPException(status_code=502, detail=f"Claude nicht erreichbar: {e}")
        except ValueError as e:
            log.error("Claude-Antwort unbrauchbar: %s", e)
            raise HTTPException(status_code=502, detail=f"Claude lieferte kein gültiges JSON: {e}")
        entry = journal.record(
            result,
            app=app_name,
            field_kind=field_kind,
            wav_bytes=wav,
            word_probabilities=[{"w": w.text, "p": round(w.probability, 3)} for w in transcript.words],
        )
        if worker is not None:
            worker.submit(entry)
        return {"id": entry.id, **asdict(result)}

    @app.get("/entries/{entry_id}/pronunciation")
    def entry_pronunciation(entry_id: str):
        if worker is None:
            raise HTTPException(status_code=404, detail="Aussprache-Analyse abgeschaltet")
        status = worker.status(entry_id)
        if status == "done":
            return worker.result(entry_id)
        if status == "pending":
            return JSONResponse(status_code=202, content={"status": "pending"})
        raise HTTPException(status_code=404, detail="Keine Aussprache-Analyse für diesen Eintrag")

    def _finding(entry_id: str, position: int) -> dict:
        result = worker.result(entry_id) if worker is not None else None
        for f in (result or {}).get("findings") or []:
            if f.get("position") == position:
                return f
        raise HTTPException(status_code=404, detail="Kein Befund an dieser Stelle")

    @app.get("/entries/{entry_id}/words/{position}/mine.wav")
    def word_mine(entry_id: str, position: int):
        """Dein Wort, ausgeschnitten aus der gespeicherten Aufnahme (Wortzeiten vom Erkenner)."""
        f = _finding(entry_id, position)
        entry = journal.get(entry_id)
        if f.get("start") is None or f.get("end") is None or entry is None or not entry.audio_file:
            raise HTTPException(status_code=404, detail="Keine Wortzeiten für diesen Befund")
        try:
            data = clip_wav(journal.audio_dir / entry.audio_file, float(f["start"]), float(f["end"]))
        except (OSError, ValueError, wave.Error) as e:
            raise HTTPException(status_code=404, detail=f"Aufnahme nicht lesbar: {e}")
        return Response(content=data, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/entries/{entry_id}/words/{position}/reference.wav")
    def word_reference(entry_id: str, position: int):
        """Die richtige Aussprache des Wortes (Piper, Stimme Thorsten); Schreibweise aus dem Transkript."""
        f = _finding(entry_id, position)
        if speaker is None or not speaker.available():
            raise HTTPException(status_code=404, detail="Keine Stimme verfügbar")
        entry = journal.get(entry_id)
        words = WORD_RE.findall(entry.transcript) if entry else []
        text = words[position] if 0 <= position < len(words) else str(f.get("word") or "")
        if not text:
            raise HTTPException(status_code=404, detail="Kein Wort")
        try:
            data = speaker.say(text)
        except (RuntimeError, subprocess.SubprocessError, OSError) as e:
            raise HTTPException(status_code=502, detail=f"Stimme fehlgeschlagen: {e}")
        return Response(content=data, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})

    # --- Ganzer Satz: zum Anhören und als Melodie-Kurve (Entscheidung 20, 2026-12-04) ---------------------
    def _entry_with_audio(entry_id: str):
        entry = journal.get(entry_id)
        if entry is None or not entry.audio_file or not entry.transcript.strip():
            raise HTTPException(status_code=404, detail="Kein Eintrag mit Aufnahme")
        return entry

    def _reference_wav(entry) -> bytes:
        if speaker is None or not speaker.available():
            raise HTTPException(status_code=404, detail="Keine Stimme verfügbar")
        try:
            return speaker.say(entry.transcript.strip())
        except (RuntimeError, subprocess.SubprocessError, OSError) as e:
            raise HTTPException(status_code=502, detail=f"Stimme fehlgeschlagen: {e}")

    @app.get("/entries/{entry_id}/sentence/mine.wav")
    def sentence_mine(entry_id: str):
        """Deine ganze Aufnahme."""
        entry = _entry_with_audio(entry_id)
        path = journal.audio_dir / entry.audio_file
        if not path.exists():
            raise HTTPException(status_code=404, detail="Aufnahme fehlt")
        return Response(content=path.read_bytes(), media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/entries/{entry_id}/sentence/reference.wav")
    def sentence_reference(entry_id: str):
        """Dieselben Wörter von Piper gesprochen (Transkript, nicht die Umformulierung: gleiche Melodie-Grundlage)."""
        entry = _entry_with_audio(entry_id)
        return Response(content=_reference_wav(entry), media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/entries/{entry_id}/melody")
    def sentence_melody(entry_id: str):
        """Tonhöhenverlauf beider Aufnahmen in Halbtönen (je 120 Punkte) plus die Stelle mit dem größten Unterschied
        (Entscheidung 21); Ergebnis wird je Eintrag abgelegt."""
        entry = _entry_with_audio(entry_id)
        cache = journal.journal_dir / "aussprache" / "melodie" / f"{entry.id}.json"
        if cache.exists():
            out = json.loads(cache.read_text(encoding="utf-8"))
            if "spot" not in out:  # Ablage von vor Entscheidung 21: Stelle nachrechnen
                out["spot"] = spot(entry.transcript, out["mine"]["curve"], out["reference"]["curve"])
                cache.write_text(json.dumps(out), encoding="utf-8")
            return out
        path = journal.audio_dir / entry.audio_file
        if not path.exists():
            raise HTTPException(status_code=404, detail="Aufnahme fehlt")
        try:
            mine = melody(path)
            reference = melody(_reference_wav(entry))
        except (OSError, ValueError, wave.Error) as e:
            raise HTTPException(status_code=404, detail=f"Aufnahme nicht auswertbar: {e}")
        out = {"id": entry.id, "mine": mine, "reference": reference,
               "spot": spot(entry.transcript, mine["curve"], reference["curve"])}
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(out), encoding="utf-8")
        return out

    @app.post("/paste")
    def paste(req: PasteRequest):
        try:
            paster.paste(req.text, req.html)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except PasteError as e:
            raise HTTPException(status_code=500, detail=str(e))
        return {"status": "pasted"}

    @app.get("/journal/today")
    def journal_today():
        entries = journal.entries_for(date.today().isoformat())
        return {"entries": [asdict(e) for e in reversed(entries)]}

    @app.get("/report/today")
    def report_today():
        path = report_path(journal, date.today().isoformat())
        if not path.exists():
            raise HTTPException(status_code=404, detail="Noch kein Tagesbericht")
        md = path.read_text(encoding="utf-8")
        return {"markdown": md, "html": markdown_to_html(md)}

    @app.post("/report/generate")
    def report_generate(day: str | None = None):
        try:
            path = generate_report(journal, llm, day, notify=False, with_pronunciation=pronunciation)
        except ClaudeCLIError as e:
            raise HTTPException(status_code=502, detail=f"Claude nicht erreichbar: {e}")
        if path is None:
            raise HTTPException(status_code=404, detail="Keine Diktate an diesem Tag")
        md = path.read_text(encoding="utf-8")
        return {"markdown": md, "html": markdown_to_html(md)}

    return app
