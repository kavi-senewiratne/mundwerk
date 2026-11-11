"""Besitzt die X11-Zwischenablage und bietet gleichzeitig HTML und reinen Text an.

xclip kann nur ein Format pro Prozess anbieten. Chrome holt für ein textarea reinen Text,
für Rich-Text-Editoren HTML – also brauchen wir beides zugleich.
"""

import threading
import time

TEXT_TARGETS = ("UTF8_STRING", "text/plain;charset=utf-8", "text/plain", "STRING", "TEXT")
HTML_TARGETS = ("text/html",)


class XClipboardOwner:
    def __init__(self, text: str, html: str | None = None, display_name: str | None = None):
        self.text = text.encode("utf-8")
        self.html = (html or "").encode("utf-8")
        self.display_name = display_name
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._error: Exception | None = None
        self.served: list[str] = []
        self._thread = threading.Thread(target=self._run, daemon=True)

    # --- öffentliche Schnittstelle ---------------------------------------

    def start(self, timeout_s: float = 3.0) -> "XClipboardOwner":
        self._thread.start()
        if not self._ready.wait(timeout_s):
            self.stop()
            raise RuntimeError(f"Zwischenablage konnte nicht übernommen werden: {self._error}")
        if self._error:
            raise RuntimeError(f"Zwischenablage konnte nicht übernommen werden: {self._error}")
        return self

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=3.0)

    def wait_until_served(self, timeout_s: float) -> bool:
        """Wartet, bis ein Programm tatsächlich Daten (nicht nur TARGETS) abgeholt hat."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if any(t != "TARGETS" for t in self.served):
                return True
            time.sleep(0.02)
        return False

    # --- X11-Schleife ----------------------------------------------------

    def _run(self) -> None:
        try:
            from Xlib import X, Xatom, display
            from Xlib.protocol import event as xevent

            d = display.Display(self.display_name)
            screen = d.screen()
            win = screen.root.create_window(0, 0, 1, 1, 0, screen.root_depth)
            atoms = {name: d.intern_atom(name) for name in ("CLIPBOARD", "TARGETS", *TEXT_TARGETS, *HTML_TARGETS)}
            offered = list(TEXT_TARGETS) + (list(HTML_TARGETS) if self.html else [])
            win.set_selection_owner(atoms["CLIPBOARD"], X.CurrentTime)
            d.flush()
            if d.get_selection_owner(atoms["CLIPBOARD"]) != win:
                raise RuntimeError("Selection-Owner nicht gesetzt")
            self._ready.set()

            while not self._stop.is_set():
                if d.pending_events() == 0:
                    time.sleep(0.01)
                    continue
                ev = d.next_event()
                if ev.type != X.SelectionRequest:
                    continue
                target_name = d.get_atom_name(ev.target)
                prop = ev.property if ev.property != X.NONE else ev.target
                if target_name == "TARGETS":
                    ev.requestor.change_property(prop, Xatom.ATOM, 32, [atoms["TARGETS"], *(atoms[t] for t in offered)])
                elif target_name in offered:
                    data = self.html if target_name in HTML_TARGETS else self.text
                    ev.requestor.change_property(prop, ev.target, 8, data)
                else:
                    prop = X.NONE
                self.served.append(target_name)
                ev.requestor.send_event(
                    xevent.SelectionNotify(
                        time=ev.time, requestor=ev.requestor, selection=ev.selection, target=ev.target, property=prop
                    ),
                    event_mask=0,
                )
                d.flush()
            win.destroy()
            d.close()
        except Exception as e:  # noqa: BLE001
            self._error = e
            self._ready.set()
