import os
import shutil
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from sprachdiktat.app import create_app
from sprachdiktat.paste import SystemPaster
from tests.test_dictate import FakeLLM, FakeTranscriber


class FakeRunner:
    """Zeichnet Befehle auf und simuliert xclip-Ausgaben."""

    def __init__(self, clipboard_text="alter Inhalt"):
        self.calls = []
        self.clipboard_text = clipboard_text

    def __call__(self, cmd, input_bytes=None):
        self.calls.append((list(cmd), input_bytes))
        if cmd[0] == "xclip" and "-o" in cmd:
            return 0, self.clipboard_text.encode()
        return 0, b""


class FakeOwner:
    instances = []

    def __init__(self, text, html):
        self.text, self.html = text, html
        self.stopped = False
        self.served = ["TARGETS", "UTF8_STRING"]
        FakeOwner.instances.append(self)

    def wait_until_served(self, timeout_s):
        return True

    def stop(self):
        self.stopped = True


def make_paster(runner):
    return SystemPaster(run=runner, owner_factory=FakeOwner, settle_delay_s=0)


def test_paste_offers_html_and_text_then_sends_ctrl_v_and_restores(tmp_path):
    FakeOwner.instances.clear()
    runner = FakeRunner()
    app = create_app(transcriber=FakeTranscriber(), llm=FakeLLM(), data_dir=tmp_path, paster=make_paster(runner), pronunciation=False)
    client = TestClient(app)

    r = client.post("/paste", json={"text": "hello **x**", "html": "<p>hello <strong>x</strong></p>"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pasted"

    owner = FakeOwner.instances[-1]
    assert owner.text == "hello **x**" and owner.html == "<p>hello <strong>x</strong></p>"
    assert owner.stopped

    cmds = [c for c, _ in runner.calls]
    inputs = [i for _, i in runner.calls]
    assert cmds[0][0] == "xclip" and "-o" in cmds[0]  # alter Inhalt gesichert
    xdotool_idx = next(i for i, c in enumerate(cmds) if c[0] == "xdotool")
    assert "ctrl+v" in cmds[xdotool_idx]
    restore_idx = next(i for i, c in enumerate(cmds) if c[0] == "xclip" and "-i" in c)
    assert inputs[restore_idx] == b"alter Inhalt"
    assert restore_idx > xdotool_idx


def test_paste_without_text_is_rejected(tmp_path):
    app = create_app(transcriber=FakeTranscriber(), llm=FakeLLM(), data_dir=tmp_path, paster=make_paster(FakeRunner()), pronunciation=False)
    r = TestClient(app).post("/paste", json={"text": "", "html": ""})
    assert r.status_code == 400


@pytest.fixture
def xvfb():
    if not shutil.which("Xvfb") or not shutil.which("xclip"):
        pytest.skip("Xvfb/xclip fehlen")
    proc = subprocess.Popen(["Xvfb", ":97", "-screen", "0", "320x240x24"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    old = os.environ.get("DISPLAY")
    os.environ["DISPLAY"] = ":97"
    yield ":97"
    if old is None:
        os.environ.pop("DISPLAY", None)
    else:
        os.environ["DISPLAY"] = old
    proc.terminate()


@pytest.mark.slow
def test_real_xclip_runner_does_not_hang(xvfb):
    """xclip -i bleibt im Hintergrund; der Runner darf trotzdem sofort zurückkehren."""
    from sprachdiktat.paste import _subprocess_runner

    t = time.time()
    code, _ = _subprocess_runner(["xclip", "-selection", "clipboard", "-i"], b"hallo")
    assert code == 0
    assert time.time() - t < 3
    code, out = _subprocess_runner(["xclip", "-selection", "clipboard", "-o"], None)
    assert out == b"hallo"


def xclip_out(target=None):
    cmd = ["xclip", "-selection", "clipboard", "-o"] + (["-t", target] if target else [])
    return subprocess.run(cmd, capture_output=True, timeout=5).stdout


@pytest.mark.slow
def test_real_clipboard_owner_serves_html_and_text(xvfb):
    from sprachdiktat.xclipboard import XClipboardOwner

    owner = XClipboardOwner("hallo **welt**", "<p>hallo <strong>welt</strong></p>", display_name=xvfb).start()
    try:
        targets = xclip_out("TARGETS").decode().split()
        assert "text/html" in targets and "UTF8_STRING" in targets
        assert xclip_out("text/html") == b"<p>hallo <strong>welt</strong></p>"
        assert xclip_out("UTF8_STRING") == b"hallo **welt**"
        assert xclip_out() == b"hallo **welt**"
        assert owner.wait_until_served(1.0)
    finally:
        owner.stop()


@pytest.mark.slow
def test_real_paste_restores_previous_clipboard(xvfb):
    subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=b"vorher", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    paster = SystemPaster(settle_delay_s=0.05, serve_timeout_s=0.3)
    paster.paste("neu", "<p>neu</p>")  # xdotool-Ctrl+V geht ins Leere (kein Fenster), das ist hier egal
    assert xclip_out() == b"vorher"
