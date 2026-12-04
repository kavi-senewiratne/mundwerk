from fastapi.testclient import TestClient

from sprachdiktat.app import create_app
from sprachdiktat.transcriber import Transcript, Word


class FakeTranscriber:
    def __init__(self, text="Friseur anrufen und Termin machen."):
        self.text = text
        self.received = []

    def transcribe(self, wav_bytes: bytes) -> Transcript:
        self.received.append(wav_bytes)
        return Transcript(text=f" {self.text} ", words=[Word(w, 0.9) for w in self.text.split()])


def test_transcribe_raw_body_returns_only_text(tmp_path):
    t = FakeTranscriber()
    client = TestClient(create_app(transcriber=t, data_dir=tmp_path, pronunciation=False))
    r = client.post("/transcribe", content=b"RIFFfake", headers={"content-type": "audio/wav"})
    assert r.status_code == 200
    assert r.json() == {"text": "Friseur anrufen und Termin machen."}
    assert t.received == [b"RIFFfake"]
    assert not any((tmp_path / "journal").glob("*")) if (tmp_path / "journal").exists() else True


def test_transcribe_multipart(tmp_path):
    t = FakeTranscriber()
    client = TestClient(create_app(transcriber=t, data_dir=tmp_path, pronunciation=False))
    r = client.post("/transcribe", files={"audio": ("a.wav", b"RIFFx", "audio/wav")})
    assert r.status_code == 200 and r.json()["text"].startswith("Friseur")


def test_transcribe_empty_and_not_ready(tmp_path):
    client = TestClient(create_app(transcriber=FakeTranscriber(), data_dir=tmp_path, pronunciation=False))
    assert client.post("/transcribe", content=b"", headers={"content-type": "audio/wav"}).status_code == 400

    class NotReady:
        state = "loading"

        def transcribe(self, wav):
            raise RuntimeError("lädt noch")

    client = TestClient(create_app(transcriber=NotReady(), data_dir=tmp_path, pronunciation=False))
    assert client.post("/transcribe", content=b"x", headers={"content-type": "audio/wav"}).status_code == 503
