from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class Word:
    text: str
    probability: float


@dataclass
class Transcript:
    text: str
    words: list[Word] = field(default_factory=list)


class Transcriber(Protocol):
    def transcribe(self, wav_bytes: bytes) -> Transcript: ...
