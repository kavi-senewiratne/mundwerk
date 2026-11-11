from typing import Protocol


class LLM(Protocol):
    def complete(self, system: str, user: str) -> str: ...
