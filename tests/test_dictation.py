import socket
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest
from PyQt6.QtCore import QSettings
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from arrow.dictation import audio
from arrow.dictation.focus import FocusTarget, Insertion, WindowsFocus, replace_selection
from arrow.dictation.hotkey import HoldKeys
from arrow.ui import dictation
from arrow.ui.dictation import DictationController

_APP = None


def test_quick_ctrl_and_right_ctrl():
    keys = HoldKeys()
    assert keys.feed(29, "left ctrl", True) == "arm"
    assert keys.feed(29, "left ctrl", False) == "release"
    assert not keys.armed
    assert keys.feed(29, "right ctrl", True) == ""
    assert not keys.armed


@pytest.mark.parametrize(("code", "name"), [(46, "c"), (47, "v"), (44, "z"), (15, "tab")])
def test_shortcut_cancels_left_ctrl_hold(code, name):
    keys = HoldKeys()
    assert keys.feed(29, "left ctrl", True) == "arm"
    assert keys.feed(29, "left ctrl", True) == ""  # Auto-repeat never extends the hold.
    assert keys.feed(code, name, True) == "shortcut"
    assert not keys.armed
    assert keys.feed(29, "left ctrl", False) == ""
    assert keys.feed(code, name, False) == ""


def test_escape_and_a_preheld_modifier():
    keys = HoldKeys()
    keys.feed(42, "left shift", True)
    assert keys.feed(29, "left ctrl", True) == ""
    assert not keys.armed
    assert keys.feed(1, "esc", True) == "cancel"


def test_utf8_insertion_preserves_text_around_the_selection():
    assert replace_selection("first old last", "first ", "old", " last", "नमस्ते") == "first नमस्ते last"
    assert replace_selection("changed", "first ", "old", " last", "नमस्ते") is None


def test_focus_switch_cannot_dispatch_native_insert(monkeypatch):
    focus = object.__new__(WindowsFocus)
    target = FocusTarget(5, 8, 60)
    monkeypatch.setattr(focus, "_focus", lambda: FocusTarget(5, 9, 60))
    monkeypatch.setattr(focus, "_insert_native", lambda *_: pytest.fail("dispatched to a changed field"))
    assert focus.insert(target, "नमस्ते", lambda: False) is Insertion.UNAVAILABLE


def test_password_uia_does_not_read_or_change_its_value():
    control = SimpleNamespace(ProcessId=60, IsPassword=True, HasKeyboardFocus=True, IsEnabled=True)
    control.GetValuePattern = lambda: pytest.fail("password value was accessed")
    fake_uia = SimpleNamespace(GetFocusedControl=lambda: control)
    assert WindowsFocus._uia_editable(fake_uia, 60) == (None, None)


def test_browser_uia_insert_is_bound_to_the_original_runtime_id(monkeypatch):
    import sys

    saved = FocusTarget(5, 8, 60, (1, 2, 3))
    value = SimpleNamespace(Value="", IsReadOnly=False)
    writes = []

    def set_value(text, waitTime=0):
        writes.append(text)
        value.Value = text
        return True

    value.SetValue = set_value
    control = SimpleNamespace(ProcessId=60, IsPassword=False, HasKeyboardFocus=True,
                              IsEnabled=True, ControlTypeName="EditControl",
                              GetValuePattern=lambda: value, GetRuntimeId=lambda: (1, 2, 3))
    fake_uia = SimpleNamespace(GetFocusedControl=lambda: control, UIAutomationInitializerInThread=nullcontext)
    monkeypatch.setitem(sys.modules, "uiautomation", fake_uia)
    focus = object.__new__(WindowsFocus)
    monkeypatch.setattr(focus, "_focus", lambda: FocusTarget(5, 8, 60))
    assert focus.insert(saved, "नमस्ते Arrow", lambda: False) is Insertion.INSERTED
    assert writes == ["नमस्ते Arrow"]
    control.GetRuntimeId = lambda: (1, 2, 4)
    assert focus.insert(saved, "other field", lambda: False) is Insertion.UNAVAILABLE
    assert writes == ["नमस्ते Arrow"]


def test_model_download_resumes_and_marks_only_complete_model(tmp_path, monkeypatch):
    import huggingface_hub

    monkeypatch.setenv("ARROW_HOME", str(tmp_path))
    model_files = [*audio.MODEL_FILES, "vocabulary.txt"]
    calls = []

    def repo_info(self, repo_id, *, token):
        assert token is False and repo_id == "Systran/faster-whisper-base"
        return SimpleNamespace(sha="revision", siblings=[SimpleNamespace(rfilename=name) for name in model_files])

    def download(repo, name, *, revision, local_dir, token, **kwargs):
        assert revision == "revision" and token is False
        calls.append(name)
        if len(calls) == 2:
            raise OSError("connection lost")
        (local_dir / name).write_bytes(b"model fixture")

    monkeypatch.setattr(huggingface_hub.HfApi, "model_info", repo_info)
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", download)
    progress = []
    with pytest.raises(OSError):
        audio.download_model("base", progress.append)
    assert not audio.model_installed("base")
    assert progress[-1] < 100
    audio.download_model("base", progress.append)
    assert audio.model_installed("base")
    assert progress[-1] == 100


@pytest.mark.parametrize(("language", "text"), [
    ("en", "Hello, Arrow."), ("hi", "नमस्ते, ऐरो।"), ("auto", "आज Arrow में dictation test है।"),
])
def test_offline_recognition_options_use_a_cached_local_model(tmp_path, monkeypatch, language, text):
    import faster_whisper

    monkeypatch.setenv("ARROW_HOME", str(tmp_path))
    folder = audio.model_path("base")
    folder.mkdir(parents=True)
    for name in (".ready", *audio.MODEL_FILES, "vocabulary.txt"):
        (folder / name).write_text("fixture")
    loaded = []

    def disconnected(*_args, **_kwargs):
        pytest.fail("the offline recognition path attempted network access")

    def load(path, **kwargs):
        assert path == str(folder)
        assert kwargs == {"device": "cpu", "compute_type": "int8", "local_files_only": True}
        loaded.append(path)

        def transcribe(samples, **options):
            assert options["task"] == "transcribe"
            assert options["multilingual"] == (language == "auto")
            assert options["language"] == (None if language == "auto" else language)
            return iter([SimpleNamespace(text=text)]), None

        return SimpleNamespace(transcribe=transcribe)

    monkeypatch.setattr(socket.socket, "connect", disconnected)
    monkeypatch.setattr(faster_whisper, "WhisperModel", load)
    engine = audio.LocalSpeech()
    stop = threading.Event()
    pcm = np.full(1600, 0.1, dtype=np.float32)
    assert engine.transcribe("base", language, pcm, stop) == text
    assert engine.transcribe("base", language, pcm, stop) == text
    assert loaded == [str(folder)]
    assert engine.transcribe("base", language, np.zeros_like(pcm), stop) == ""
    stop.set()
    assert engine.transcribe("base", language, pcm, stop) == ""


@pytest.fixture
def controller(monkeypatch, tmp_path):
    global _APP
    _APP = QApplication.instance() or QApplication([])
    monkeypatch.setattr(dictation, "QSettings", lambda: QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat))
    monkeypatch.setattr(dictation, "model_installed", lambda _: True)
    state = {"inserts": [], "result": Insertion.INSERTED}
    target = FocusTarget(5, 8, 60)

    def insert(saved, text, cancelled):
        assert not cancelled()
        state["inserts"].append((saved, text))
        return state["result"]

    focus = SimpleNamespace(snapshot=lambda: target, insert=insert)
    instance = DictationController(lambda: True, focus)
    instance.enabled = True
    instance._speech.warm = lambda _: None
    instance._speech.transcribe = lambda *args: "नमस्ते, Arrow."
    yield instance, state, target
    instance.close()


def _key(controller, name, code, down=True):
    controller._on_key(SimpleNamespace(name=name, scan_code=code, event_type="down" if down else "up"))


def _wait_for(test, ms=2000):
    for _ in range(ms // 10):
        if test():
            return
        QTest.qWait(10)
    assert test()


def test_hold_release_and_escape_drive_qt_without_transcript_duplication(controller, monkeypatch):
    app, state, target = controller

    def record(stop, device):
        stop.wait(2)
        return np.full(1600, 0.1, dtype=np.float32)

    monkeypatch.setattr(dictation, "record_audio", record)
    _key(app, "left ctrl", 29)
    _key(app, "left ctrl", 29, False)
    QTest.qWait(380)
    assert app._take is None
    _key(app, "left ctrl", 29)
    _wait_for(lambda: app._take is not None)
    assert app._indicator.text() == "Listening…"
    _key(app, "left ctrl", 29, False)
    _wait_for(lambda: app._take is None)
    assert state["inserts"] == [(target, "नमस्ते, Arrow.")]

    _key(app, "left ctrl", 29)
    _wait_for(lambda: app._take is not None)
    _key(app, "esc", 1)
    _key(app, "esc", 1, False)
    _key(app, "left ctrl", 29, False)
    _wait_for(lambda: app._take is None)
    assert len(state["inserts"]) == 1


@pytest.mark.parametrize("issue", ["missing microphone", "silent", "missing model", "focus changed"])
def test_dictation_errors_are_visible_and_preserve_a_transcript_only_when_needed(controller, monkeypatch, issue):
    app, state, _ = controller
    if issue == "missing model":
        monkeypatch.setattr(dictation, "model_installed", lambda _: False)
    if issue == "focus changed":
        state["result"] = Insertion.UNAVAILABLE

    def record(stop, device):
        if issue == "missing microphone":
            raise OSError
        stop.wait(2)
        return np.full(1600, 0 if issue == "silent" else 0.1, dtype=np.float32)

    monkeypatch.setattr(dictation, "record_audio", record)
    _key(app, "left ctrl", 29)
    if issue == "missing model":
        _wait_for(lambda: "Download" in app._indicator.text())
    elif issue == "missing microphone":
        _wait_for(lambda: "Microphone unavailable" in app._indicator.text())
    else:
        _wait_for(lambda: app._take is not None)
    _key(app, "left ctrl", 29, False)
    _wait_for(lambda: app._take is None)
    if issue == "focus changed":
        assert app._transcript.toPlainText() == "नमस्ते, Arrow."
        # A shortcut used in the result panel must leave its transcript intact.
        _key(app, "left ctrl", 29)
        _key(app, "c", 46)
        _key(app, "c", 46, False)
        _key(app, "left ctrl", 29, False)
        assert app._transcript.toPlainText() == "नमस्ते, Arrow."
        app._clear()
        assert not app._transcript.toPlainText()
    else:
        assert not state["inserts"] and not app._transcript.toPlainText()


def test_escape_discards_pending_transcription(controller, monkeypatch):
    app, state, _ = controller
    unblock = threading.Event()

    def record(stop, device):
        stop.wait(2)
        return np.full(1600, 0.1, dtype=np.float32)

    def transcribe(*args):
        unblock.wait(3)
        return "Late result"

    app._speech.transcribe = transcribe
    monkeypatch.setattr(dictation, "record_audio", record)
    try:
        _key(app, "left ctrl", 29)
        _wait_for(lambda: app._take is not None)
        _key(app, "left ctrl", 29, False)
        _wait_for(lambda: app._indicator.text() == "Transcribing…")
        _key(app, "esc", 1)
        _key(app, "esc", 1, False)
        assert app._indicator.isHidden()
        unblock.set()
        _wait_for(lambda: app._take is None)
        assert not state["inserts"] and not app._transcript.toPlainText()
    finally:
        unblock.set()


def test_microphone_released_and_source_resampled_on_ctrl_release(monkeypatch):
    import sys

    stop = threading.Event()
    calls = []

    def read(frames, **kwargs):
        stop.set()
        return np.full(frames, 500, dtype="<i2").tobytes()

    def open_stream(*, rate, **kwargs):
        if rate == 16000:
            raise OSError("sample rate unavailable")
        calls.append(rate)
        return SimpleNamespace(read=read, close=lambda: calls.append("closed"))

    portaudio = SimpleNamespace(
        get_device_info_by_index=lambda device: {"defaultSampleRate": 48000},
        open=open_stream, terminate=lambda: calls.append("terminated"),
    )
    monkeypatch.setitem(sys.modules, "pyaudio", SimpleNamespace(PyAudio=lambda: portaudio, paInt16=8))
    samples = audio.record_audio(stop, 7)
    assert samples.shape == (320,)
    assert samples.dtype == np.float32
    assert calls == [48000, "closed", "terminated"]
