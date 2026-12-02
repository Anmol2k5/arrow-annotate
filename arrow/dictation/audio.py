"""In-memory microphone capture and offline Whisper transcription."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

import numpy as np

from arrow.core.config import resolve_home

SAMPLE_RATE = 16_000
MODELS = {"base": "Faster (Whisper Base)", "small": "More accurate (Whisper Small)"}
LANGUAGES = {"auto": "Automatic", "en": "English", "hi": "Hindi"}
MODEL_FILES = ("model.bin", "config.json", "tokenizer.json")
VOCAB_FILES = ("vocabulary.txt", "vocabulary.json")
MAX_RECORDING_SECONDS = 120


def model_path(model: str) -> Path:
    if model not in MODELS:
        raise ValueError("Unknown dictation model.")
    return Path(resolve_home()) / "dictation" / "models" / model


def model_installed(model: str) -> bool:
    folder = model_path(model)
    try:
        def present(name: str) -> bool:
            path = folder / name
            return path.is_file() and path.stat().st_size > 0

        return (folder / ".ready").is_file() and all(map(present, MODEL_FILES)) and any(map(present, VOCAB_FILES))
    except OSError:
        return False


def download_model(model: str, progress: Callable[[int], None]) -> None:
    """Only invoked by the Settings download action. Interrupted downloads can resume."""
    from filelock import FileLock

    folder = model_path(model)
    folder.mkdir(parents=True, exist_ok=True)
    with FileLock(str(folder / ".download.lock"), timeout=0):
        if model_installed(model):
            progress(100)
            return
        _download_files(model, folder, progress)


def _download_files(model: str, folder: Path, progress: Callable[[int], None]) -> None:
    from huggingface_hub import HfApi, hf_hub_download
    from tqdm.auto import tqdm

    (folder / ".ready").unlink(missing_ok=True)
    repo = f"Systran/faster-whisper-{model}"
    info = HfApi().model_info(repo, token=False)
    revision = info.sha
    if not revision:
        raise RuntimeError("Could not determine the Whisper model revision.")
    files = {item.rfilename for item in info.siblings or ()}
    vocabulary = files.intersection(VOCAB_FILES)
    if not set(MODEL_FILES).issubset(files) or not vocabulary:
        raise RuntimeError("The model repository is missing required files.")

    class DownloadProgress(tqdm):
        def __init__(self, *args, **kwargs):
            self.transferred = kwargs.get("initial", 0)
            kwargs["disable"] = True  # The bundled app has no console.
            super().__init__(*args, **kwargs)

        def update(self, n=1):
            self.transferred += n
            if self.total:
                progress(min(94, int(95 * self.transferred / self.total)))


    progress(0)
    hf_hub_download(repo, "model.bin", revision=revision, local_dir=folder, token=False,
                    tqdm_class=DownloadProgress)
    progress(95)
    metadata = [*MODEL_FILES[1:], *sorted(vocabulary)]
    if "preprocessor_config.json" in files:
        metadata.append("preprocessor_config.json")
    for name in metadata:
        hf_hub_download(repo, name, revision=revision, local_dir=folder, token=False)
    (folder / ".ready").write_text(revision, encoding="utf-8")
    progress(100)


def input_devices() -> list[tuple[int, str]]:
    import pyaudio

    audio = pyaudio.PyAudio()
    try:
        devices = [audio.get_device_info_by_index(i) for i in range(audio.get_device_count())]
        return [(int(d["index"]), str(d["name"])) for d in devices if d["maxInputChannels"] > 0]
    finally:
        audio.terminate()


def record_audio(stop: threading.Event, device: int | None, seconds: float = MAX_RECORDING_SECONDS) -> np.ndarray:
    """Return mono float32 PCM at Whisper's input rate and release the microphone."""
    if stop.is_set():
        return np.empty(0, dtype=np.float32)
    import pyaudio

    audio = pyaudio.PyAudio()
    stream = None
    chunks: list[bytes] = []
    try:
        settings = dict(format=pyaudio.paInt16, channels=1, input=True, input_device_index=device)
        info = audio.get_default_input_device_info() if device is None else audio.get_device_info_by_index(device)
        rate = SAMPLE_RATE
        try:
            stream = audio.open(rate=rate, frames_per_buffer=rate // 50, **settings)
        except OSError:
            rate = int(info["defaultSampleRate"])
            if rate == SAMPLE_RATE:
                raise
            stream = audio.open(rate=rate, frames_per_buffer=rate // 50, **settings)
        frames = rate // 50
        for _ in range(round(seconds * 50)):
            if stop.is_set():
                break
            chunks.append(stream.read(frames, exception_on_overflow=False))
    finally:
        try:
            if stream is not None:
                stream.close()
        finally:
            audio.terminate()

    samples = np.frombuffer(b"".join(chunks), dtype="<i2").astype(np.float32) / 32768
    if rate != SAMPLE_RATE and samples.size:
        positions = np.arange(round(samples.size * SAMPLE_RATE / rate)) * rate / SAMPLE_RATE
        samples = np.interp(positions, np.arange(samples.size), samples).astype(np.float32)
    return samples


def has_signal(samples: np.ndarray) -> bool:
    return samples.size >= SAMPLE_RATE // 10 and float(np.max(np.abs(samples))) >= 0.004


def load_inference_runtime():
    """Load ONNX before CTranslate2 in the frozen Windows process."""
    import onnxruntime
    from faster_whisper import WhisperModel

    return onnxruntime, WhisperModel


class LocalSpeech:
    """One cached model. Calls are serialized on the transcription worker."""

    def __init__(self) -> None:
        self._model_name = ""
        self._engine = None
        self._lock = threading.Lock()

    def warm(self, model: str):
        with self._lock:
            if self._model_name != model or self._engine is None:
                if not model_installed(model):
                    raise RuntimeError("Download the selected Whisper model in Dictation settings.")
                _, WhisperModel = load_inference_runtime()
                self._engine = WhisperModel(str(model_path(model)), device="cpu", compute_type="int8",
                                            local_files_only=True)
                self._model_name = model
            return self._engine

    def transcribe(self, model: str, language: str, samples: np.ndarray, cancelled: threading.Event) -> str:
        if cancelled.is_set() or not has_signal(samples):
            return ""
        engine = self.warm(model)
        segments, _ = engine.transcribe(
            samples, task="transcribe", language=None if language == "auto" else language,
            vad_filter=True, condition_on_previous_text=False, multilingual=language == "auto",
        )
        parts = []
        for segment in segments:
            if cancelled.is_set():
                return ""
            parts.append(segment.text.strip())
        return " ".join(part for part in parts if part)
