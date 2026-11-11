"""Fallback: Text per Zwischenablage und simuliertem Ctrl+V einfügen (X11, xclip + xdotool)."""

import subprocess
import time
from typing import Callable

Runner = Callable[[list[str], bytes | None], tuple[int, bytes]]


def _subprocess_runner(cmd: list[str], input_bytes: bytes | None = None) -> tuple[int, bytes]:
    proc = subprocess.run(cmd, input=input_bytes, capture_output=True, timeout=10)
    return proc.returncode, proc.stdout


class PasteError(RuntimeError):
    pass


class SystemPaster:
    def __init__(self, run: Runner | None = None, settle_delay_s: float = 0.15):
        self.run = run or _subprocess_runner
        self.settle_delay_s = settle_delay_s

    def _get_clipboard(self) -> bytes | None:
        code, out = self.run(["xclip", "-selection", "clipboard", "-o"], None)
        return out if code == 0 else None

    def _set_clipboard(self, data: bytes, mime: str | None = None) -> None:
        cmd = ["xclip", "-selection", "clipboard", "-i"]
        if mime:
            cmd += ["-t", mime]
        code, _ = self.run(cmd, data)
        if code != 0:
            raise PasteError("xclip konnte die Zwischenablage nicht setzen")

    def paste(self, text: str, html: str | None = None) -> None:
        if not text.strip() and not (html or "").strip():
            raise ValueError("Nichts zum Einfügen")
        previous = self._get_clipboard()
        if html and html.strip():
            self._set_clipboard(html.encode("utf-8"), "text/html")
        else:
            self._set_clipboard(text.encode("utf-8"))
        time.sleep(self.settle_delay_s)
        code, _ = self.run(["xdotool", "key", "--clearmodifiers", "ctrl+v"], None)
        if code != 0:
            raise PasteError("xdotool konnte Ctrl+V nicht senden")
        time.sleep(self.settle_delay_s)
        if previous is not None:
            self._set_clipboard(previous)
