"""Spracherkennung mit faster-whisper auf der GPU."""

import io
import logging

import numpy as np
import soundfile as sf

from sprachdiktat.transcriber import Transcript, Word

log = logging.getLogger(__name__)


def _preload_cuda_libs() -> None:
    """Lädt cuBLAS/cuDNN aus den pip-Paketen, damit CTranslate2 sie findet
    (kein systemweites CUDA nötig). Fehlt ein Paket, läuft Whisper auf der CPU."""
    import ctypes
    import importlib
    from pathlib import Path

    for pkg, libs in (
        ("nvidia.cublas", ["libcublasLt.so.12", "libcublas.so.12"]),
        ("nvidia.cudnn", ["libcudnn.so.9", "libcudnn_ops.so.9", "libcudnn_cnn.so.9"]),
    ):
        try:
            mod = importlib.import_module(pkg)
        except ImportError:
            log.warning("%s nicht installiert, GPU-Beschleunigung evtl. nicht verfügbar", pkg)
            continue
        libdir = Path(mod.__path__[0]) / "lib"
        for lib in libs:
            path = libdir / lib
            if path.exists():
                ctypes.CDLL(str(path), mode=ctypes.RTLD_GLOBAL)

# Fachwörter, die Whisper sonst gern verschreibt. Wird als Kontext-Prompt mitgegeben.
VOCAB_HINT = (
    "Apollo, Apptronik, Mercedes-Benz, Jira, Confluence, Bitbucket, GitHub, "
    "Deployment, Pull Request, Backlog, Sprint, Roboter, Fleet Connect, OPC UA."
)


def _to_float32_16k(wav_bytes: bytes) -> np.ndarray:
    data, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if sr != 16000:
        # Lineare Interpolation reicht für Sprache; vermeidet eine zusätzliche Abhängigkeit.
        n_out = int(round(len(mono) * 16000 / sr))
        x_old = np.linspace(0.0, 1.0, num=len(mono), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False)
        mono = np.interp(x_new, x_old, mono).astype("float32")
    return mono


class WhisperTranscriber:
    def __init__(self, model_size: str = "large-v3", device: str = "auto", compute_type: str = "float16"):
        _preload_cuda_libs()
        from faster_whisper import WhisperModel

        log.info("Lade Whisper %s (%s, %s)…", model_size, device, compute_type)
        try:
            self.model = WhisperModel(model_size, device=device, compute_type=compute_type)
            self.device = device
        except (ValueError, RuntimeError) as e:
            # Vorfall 2026-12-04: NVIDIA-Userspace ≠ Kernelmodul nach einem apt-Update, bis zum Neustart ist die GPU
            # weg ("Requested float16 compute type, but the target device … do not support"). Lieber langsam auf
            # der CPU diktieren als gar nicht.
            if device == "cpu":
                raise
            log.warning("Whisper auf %s/%s nicht ladbar (%s), weiche auf CPU/int8 aus (langsamer)", device, compute_type, e)
            self.model = WhisperModel(model_size, device="cpu", compute_type="int8")
            self.device = "cpu"

    def transcribe(self, wav_bytes: bytes) -> Transcript:
        audio = _to_float32_16k(wav_bytes)
        if len(audio) == 0:
            return Transcript(text="", words=[])
        segments, _info = self.model.transcribe(
            audio,
            language="de",
            beam_size=5,
            vad_filter=True,
            word_timestamps=True,
            initial_prompt=VOCAB_HINT,
            condition_on_previous_text=False,
        )
        words: list[Word] = []
        texts: list[str] = []
        for seg in segments:
            texts.append(seg.text.strip())
            for w in seg.words or []:
                words.append(Word(text=w.word.strip(), probability=float(w.probability)))
        return Transcript(text=" ".join(t for t in texts if t), words=words)
