import logging
from dataclasses import asdict
from datetime import date
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from sprachdiktat.claude_cli import ClaudeCLIError
from sprachdiktat import pronunciation as pron
from sprachdiktat.journal import Journal
from sprachdiktat.llm import LLM
from sprachdiktat.paste import PasteError, SystemPaster
from sprachdiktat.pipeline import markdown_to_html, run_pipeline
from sprachdiktat.report import generate_report, report_path
from sprachdiktat.transcriber import Transcriber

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
) -> FastAPI:
    app = FastAPI(title="Mach das!")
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

    @app.get("/health")
    def health():
        return {"status": "ok", "whisper": getattr(transcriber, "state", "ready")}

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
