"""Lerntagebuch: jeder Diktat-Eintrag als JSONL, Tages-Markdown und Vokabelliste."""

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from sprachdiktat.pipeline import DictationResult


@dataclass
class Entry:
    id: str
    timestamp: str
    app: str
    field_kind: str
    transcript: str
    english_markdown: str
    correction: dict
    error_tags: list[str]
    word_probabilities: list[dict] = field(default_factory=list)
    audio_file: str | None = None

    @property
    def date(self) -> str:
        return self.timestamp[:10]


class Journal:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.journal_dir = self.data_dir / "journal"
        self.audio_dir = self.data_dir / "audio"
        self.journal_dir.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(parents=True, exist_ok=True)

    @property
    def entries_file(self) -> Path:
        return self.journal_dir / "entries.jsonl"

    @property
    def vocab_file(self) -> Path:
        return self.journal_dir / "vokabeln.md"

    def daily_file(self, date: str) -> Path:
        return self.journal_dir / f"{date}.md"

    # --- schreiben -------------------------------------------------------

    def record(
        self,
        result: DictationResult,
        app: str,
        field_kind: str,
        wav_bytes: bytes | None = None,
        word_probabilities: list[dict] | None = None,
        now: datetime | None = None,
    ) -> Entry:
        now = now or datetime.now().astimezone()
        entry_id = now.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        audio_name = None
        if wav_bytes:
            audio_name = f"{entry_id}.wav"
            (self.audio_dir / audio_name).write_bytes(wav_bytes)
        entry = Entry(
            id=entry_id,
            timestamp=now.isoformat(timespec="seconds"),
            app=app,
            field_kind=field_kind,
            transcript=result.transcript,
            english_markdown=result.english_markdown,
            correction=asdict(result.correction),
            error_tags=list(result.error_tags),
            word_probabilities=word_probabilities or [],
            audio_file=audio_name,
        )
        with self.entries_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
        self._append_daily(entry)
        self._append_vocab(entry)
        return entry

    def _append_daily(self, e: Entry) -> None:
        path = self.daily_file(e.date)
        new_file = not path.exists()
        with path.open("a", encoding="utf-8") as f:
            if new_file:
                f.write(f"# Lerntagebuch {e.date}\n\n")
            time = e.timestamp[11:16]
            f.write(f"## {time} · {e.app or 'unbekannt'}\n\n")
            f.write(f"**Gesagt:** {e.transcript}\n\n")
            f.write(f"**Natürlich:** {e.correction.get('reformulation', '')}\n\n")
            if e.correction.get("note"):
                f.write(f"→ {e.correction['note']}\n\n")
            words = e.correction.get("new_words") or []
            if words:
                f.write("Neue Wörter:\n")
                for w in words:
                    plural = f", {w['plural']}" if w.get("plural") else ""
                    example = f" – „{w['example']}“" if w.get("example") else ""
                    f.write(f"- {w['word']}{plural}: {w['meaning']}{example}\n")
                f.write("\n")
            if e.error_tags:
                f.write(f"_Fehlerarten: {', '.join(e.error_tags)}_\n\n")
            f.write(f"**Englisch:**\n\n{e.english_markdown}\n\n---\n\n")

    def _append_vocab(self, e: Entry) -> None:
        words = e.correction.get("new_words") or []
        if not words:
            return
        new_file = not self.vocab_file.exists()
        with self.vocab_file.open("a", encoding="utf-8") as f:
            if new_file:
                f.write("# Vokabeln\n\n| Datum | Wort | Plural | Bedeutung |\n|---|---|---|---|\n")
            for w in words:
                f.write(f"| {e.date} | {w['word']} | {w.get('plural') or ''} | {w['meaning']} |\n")

    # --- lesen -----------------------------------------------------------

    def all_entries(self) -> list[Entry]:
        if not self.entries_file.exists():
            return []
        out = []
        for line in self.entries_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(Entry(**json.loads(line)))
        return out

    def get(self, entry_id: str) -> Entry | None:
        for e in reversed(self.all_entries()):
            if e.id == entry_id:
                return e
        return None

    def entries_for(self, date: str) -> list[Entry]:
        return [e for e in self.all_entries() if e.date == date]

    def recent_words(self, limit: int = 15) -> list[str]:
        words: list[str] = []
        for e in reversed(self.all_entries()):
            for w in e.correction.get("new_words") or []:
                if w["word"] not in words:
                    words.append(w["word"])
            if len(words) >= limit:
                break
        return words[:limit]
