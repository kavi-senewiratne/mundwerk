from typing import Protocol


class LLM(Protocol):
    def complete(self, system: str, user: str, schema: dict | None = None) -> str: ...
