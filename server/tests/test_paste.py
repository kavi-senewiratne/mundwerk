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


def test_paste_copies_html_and_text_then_sends_ctrl_v_and_restores(tmp_path):
    runner = FakeRunner()
    paster = SystemPaster(run=runner, settle_delay_s=0)
    app = create_app(transcriber=FakeTranscriber(), llm=FakeLLM(), data_dir=tmp_path, paster=paster)
    client = TestClient(app)

    r = client.post("/paste", json={"text": "hello **x**", "html": "<p>hello <strong>x</strong></p>"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pasted"

    cmds = [c for c, _ in runner.calls]
    inputs = [i for _, i in runner.calls]
    # alter Inhalt gesichert
    assert any(c[0] == "xclip" and "-o" in c for c in cmds)
    # HTML gesetzt
    html_idx = next(i for i, c in enumerate(cmds) if c[0] == "xclip" and "text/html" in c and "-o" not in c)
    assert inputs[html_idx] == b"<p>hello <strong>x</strong></p>"
    # Ctrl+V gesendet
    assert any(c[0] == "xdotool" and "ctrl+v" in c for c in cmds)
    # alter Inhalt wiederhergestellt (letzter xclip-Aufruf ohne -o)
    last_set = [i for i, c in enumerate(cmds) if c[0] == "xclip" and "-o" not in c][-1]
    assert inputs[last_set] == b"alter Inhalt"
    assert cmds.index(next(c for c in cmds if c[0] == "xdotool")) < last_set


def test_paste_without_text_is_rejected(tmp_path):
    app = create_app(transcriber=FakeTranscriber(), llm=FakeLLM(), data_dir=tmp_path, paster=SystemPaster(run=FakeRunner()))
    r = TestClient(app).post("/paste", json={"text": "", "html": ""})
    assert r.status_code == 400
