"""Fallback: Text per Zwischenablage und simuliertem Ctrl+V einfügen (X11, xdotool).

Die Zwischenablage wird vom Server selbst besessen (siehe xclipboard.py), damit Chrome
je nach Feld HTML oder reinen Text abholen kann. Der alte Inhalt wird vorher mit xclip
gelesen und danach wiederhergestellt.
"""

import subprocess
import time
from typing import Callable

from sprachdiktat.xclipboard import XClipboardOwner

Runner = Callable[[list[str], bytes | None], tuple[int, bytes]]
OwnerFactory = Callable[[str, str | None], XClipboardOwner]


def _subprocess_runner(cmd: list[str], input_bytes: bytes | None = None) -> tuple[int, bytes]:
    # xclip -i bleibt als Hintergrundprozess am Leben und hält stdout/stderr offen;
    # mit capture_output würde run() bis zum Timeout hängen. Nur bei -o lesen wir die Ausgabe.
    reads_output = cmd[0] == "xclip" and "-o" in cmd
    proc = subprocess.run(
        cmd,
        input=input_bytes,
        stdout=subprocess.PIPE if reads_output else subprocess.DEVNULL,
        stderr=subprocess.PIPE if reads_output else subprocess.DEVNULL,
        timeout=10,
    )
    return proc.returncode, proc.stdout or b""


class PasteError(RuntimeError):
    pass


class SystemPaster:
    def __init__(
        self,
        run: Runner | None = None,
        owner_factory: OwnerFactory | None = None,
        settle_delay_s: float = 0.15,
        serve_timeout_s: float = 2.0,
    ):
        self.run = run or _subprocess_runner
        self.owner_factory = owner_factory or (lambda text, html: XClipboardOwner(text, html).start())
        self.settle_delay_s = settle_delay_s
        self.serve_timeout_s = serve_timeout_s

    def _get_clipboard(self) -> bytes | None:
        code, out = self.run(["xclip", "-selection", "clipboard", "-o"], None)
        return out if code == 0 else None

    def _set_clipboard(self, data: bytes) -> None:
        code, _ = self.run(["xclip", "-selection", "clipboard", "-i"], data)
        if code != 0:
            raise PasteError("xclip konnte die Zwischenablage nicht setzen")

    def paste(self, text: str, html: str | None = None) -> None:
        if not text.strip() and not (html or "").strip():
            raise ValueError("Nichts zum Einfügen")
        previous = self._get_clipboard()
        try:
            owner = self.owner_factory(text, html or None)
        except RuntimeError as e:
            raise PasteError(str(e)) from e
        try:
            time.sleep(self.settle_delay_s)
            code, _ = self.run(["xdotool", "key", "--clearmodifiers", "ctrl+v"], None)
            if code != 0:
                raise PasteError("xdotool konnte Ctrl+V nicht senden")
            owner.wait_until_served(self.serve_timeout_s)
            time.sleep(self.settle_delay_s)
        finally:
            owner.stop()
        if previous is not None:
            self._set_clipboard(previous)
