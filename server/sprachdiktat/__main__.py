"""Startet den Mach-das!-Server: python -m sprachdiktat [--port 7731]"""

import argparse
import logging
import threading

import uvicorn

from sprachdiktat.app import create_app
from sprachdiktat.claude_cli import ClaudeCLI
from sprachdiktat.transcriber import Transcript


class LazyWhisper:
    """Lädt Whisper im Hintergrund, damit /health sofort antwortet."""

    def __init__(self, model_size: str):
        self.model_size = model_size
        self._impl = None
        self._error: str | None = None
        self._thread = threading.Thread(target=self._load, daemon=True)
        self._thread.start()

    def _load(self):
        try:
            from sprachdiktat.whisper import WhisperTranscriber

            self._impl = WhisperTranscriber(model_size=self.model_size)
        except Exception as e:  # noqa: BLE001
            self._error = f"{type(e).__name__}: {e}"
            logging.getLogger(__name__).exception("Whisper konnte nicht geladen werden")

    @property
    def state(self) -> str:
        if self._impl is not None:
            return "ready"
        if self._error:
            return f"error: {self._error}"
        return "loading"

    def transcribe(self, wav_bytes: bytes) -> Transcript:
        if self._impl is None:
            raise RuntimeError(f"Whisper nicht bereit ({self.state})")
        return self._impl.transcribe(wav_bytes)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=7731)
    parser.add_argument("--model", default="large-v3")
    parser.add_argument("--claude-model", default="sonnet")
    parser.add_argument("--data-dir", default=None)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    whisper = LazyWhisper(args.model)
    app = create_app(transcriber=whisper, llm=ClaudeCLI(model=args.claude_model), data_dir=args.data_dir)

    @app.get("/health")
    def health():  # überschreibt die einfache Version mit Whisper-Status
        return {"status": "ok", "whisper": whisper.state, "model": args.model}

    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="info")


if __name__ == "__main__":
    main()
