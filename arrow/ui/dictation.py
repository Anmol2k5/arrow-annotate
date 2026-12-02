"""Dictation Settings, a non-activating indicator, and the Qt handoff."""

from __future__ import annotations

import threading
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Callable

from PyQt6.QtCore import QObject, QSettings, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from arrow.dictation.audio import (
    LANGUAGES,
    MODELS,
    LocalSpeech,
    download_model,
    has_signal,
    input_devices,
    model_installed,
    record_audio,
)
from arrow.dictation.focus import FocusTarget, Insertion, WindowsFocus
from arrow.dictation.hotkey import HoldKeys


@dataclass
class _Take:
    target: FocusTarget | None
    model: str
    language: str
    device: int | None
    stop: threading.Event = field(default_factory=threading.Event)
    cancelled: threading.Event = field(default_factory=threading.Event)


class DictationSettings(QDialog):
    progress = pyqtSignal(int)
    download_finished = pyqtSignal(str)
    devices_loaded = pyqtSignal(object, str)
    mic_finished = pyqtSignal(str)

    def __init__(self, controller: DictationController):
        super().__init__()
        self.controller = controller
        self.setWindowTitle("Dictation settings")
        self.setMinimumWidth(420)
        self._downloading = False
        self._testing = False
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox("Enable Left Ctrl push-to-talk")
        self.enabled.setChecked(controller.enabled)
        layout.addWidget(self.enabled)
        text = QLabel("Hold Left Ctrl for 350 ms, speak, then release. Esc cancels.")
        text.setWordWrap(True)
        layout.addWidget(text)

        form = QFormLayout()
        self.model = QComboBox()
        self.language = QComboBox()
        self.device = QComboBox()
        for key, label in MODELS.items():
            self.model.addItem(label, key)
        for key, label in LANGUAGES.items():
            self.language.addItem(label, key)
        self.model.setCurrentIndex(self.model.findData(controller.model))
        self.language.setCurrentIndex(self.language.findData(controller.language))
        self.device.addItem("System default", None)
        form.addRow("Model", self.model)
        form.addRow("Language", self.language)
        form.addRow("Microphone", self.device)
        layout.addLayout(form)

        actions = QHBoxLayout()
        self.download = QPushButton("Download model")
        self.test = QPushButton("Test microphone")
        self.refresh = QPushButton("Refresh devices")
        actions.addWidget(self.download)
        actions.addWidget(self.test)
        actions.addWidget(self.refresh)
        layout.addLayout(actions)
        self.bar = QProgressBar()
        self.bar.hide()
        layout.addWidget(self.bar)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.enabled.toggled.connect(self._save)
        self.model.currentIndexChanged.connect(self._model_changed)
        self.language.currentIndexChanged.connect(self._save)
        self.device.currentIndexChanged.connect(self._save)
        self.download.clicked.connect(self._start_download)
        self.test.clicked.connect(self._test_microphone)
        self.refresh.clicked.connect(self.refresh_devices)
        self.progress.connect(self.bar.setValue)
        self.download_finished.connect(self._download_done)
        self.devices_loaded.connect(self._set_devices)
        self.mic_finished.connect(self._mic_done)
        self._model_status()

    def _model_status(self):
        installed = model_installed(self.controller.model)
        self.download.setEnabled(not self._downloading and not installed)
        self.download.setText("Installed" if installed else "Download model")
        self.status.setText("Ready for offline dictation." if installed else "Download the model once to use it offline.")

    def _save(self):
        self.controller.save_preferences(
            self.enabled.isChecked(), self.model.currentData(), self.language.currentData(), self.device.currentData(),
        )

    def _model_changed(self):
        self._save()
        self._model_status()

    def _start_download(self):
        self._downloading = True
        self.download.setEnabled(False)
        self.model.setEnabled(False)
        self.bar.setValue(0)
        self.bar.show()
        self.status.setText("Downloading model…")
        model = self.controller.model

        def work():
            try:
                download_model(model, self.progress.emit)
            except Exception as exc:
                self.download_finished.emit(str(exc))
            else:
                self.download_finished.emit("")

        threading.Thread(target=work, daemon=True).start()

    def _download_done(self, error: str):
        self._downloading = False
        self.model.setEnabled(True)
        self._model_status()
        if error:
            self.download.setText("Retry download")
            self.status.setText(f"Download failed. {error}")

    def refresh_devices(self):
        self.refresh.setEnabled(False)
        self.test.setEnabled(False)

        def work():
            try:
                self.devices_loaded.emit(input_devices(), "")
            except (ImportError, OSError):
                self.devices_loaded.emit([], "Could not enumerate microphones.")

        threading.Thread(target=work, daemon=True).start()

    def _set_devices(self, devices, error: str):
        self.device.blockSignals(True)
        self.device.clear()
        self.device.addItem("System default", None)
        for index, name in devices:
            self.device.addItem(name, index)
        index = self.device.findData(self.controller.device)
        self.device.setCurrentIndex(max(index, 0))
        self.device.blockSignals(False)
        self.refresh.setEnabled(True)
        self.test.setEnabled(not self._testing)
        if error:
            self.status.setText(error)
        elif index < 0:
            self._save()
            self.status.setText("The saved microphone is unavailable. Using the system default.")

    def _test_microphone(self):
        if not self.controller.start_mic_test(self.mic_finished.emit):
            self.status.setText("The microphone is in use.")
            return
        self._testing = True
        self.test.setEnabled(False)
        self.status.setText("Speak for three seconds…")

    def _mic_done(self, message: str):
        self._testing = False
        self.test.setEnabled(self.refresh.isEnabled())
        self.status.setText(message)


class DictationController(QObject):
    key_action = pyqtSignal(str)
    recording_finished = pyqtSignal(object)
    take_finished = pyqtSignal(object, str, str)

    def __init__(self, can_record: Callable[[], bool], focus: WindowsFocus | None = None):
        super().__init__()
        self._can_record = can_record
        self._focus = focus if focus is not None else WindowsFocus()
        self._speech = LocalSpeech()
        self._prefs = QSettings()
        self.enabled = self._prefs.value("dictation/enabled", False, type=bool)
        model = self._prefs.value("dictation/model", "base", type=str)
        language = self._prefs.value("dictation/language", "auto", type=str)
        self.model = model if model in MODELS else "base"
        self.language = language if language in LANGUAGES else "auto"
        device = self._prefs.value("dictation/device", -1, type=int)
        self.device = device if device >= 0 else None
        self._keys = HoldKeys()
        self._key_lock = threading.Lock()
        self._take: _Take | None = None
        self._mic_test: threading.Event | None = None
        self._unhook: Callable[[], None] | None = None

        flags = (Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint |
                 Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput |
                 Qt.WindowType.FramelessWindowHint)
        self._indicator = QLabel("", None, flags)
        self._indicator.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._indicator.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._indicator.setStyleSheet("background: #182234; color: #EDF4FF; padding: 7px 14px; border-radius: 11px;")
        self._status_timer = QTimer(self)
        self._status_timer.setSingleShot(True)
        self._status_timer.timeout.connect(self._indicator.hide)
        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.setTimerType(Qt.TimerType.PreciseTimer)
        self._hold.setInterval(350)
        self._hold.timeout.connect(self._begin)
        self.key_action.connect(self._handle_key)
        self.recording_finished.connect(self._transcribing)
        self.take_finished.connect(self._finish)
        self._settings: DictationSettings | None = None

        self._result = QDialog()
        self._result.setWindowTitle("Dictation transcript")
        self._result.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self._result.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._result.resize(460, 205)
        layout = QVBoxLayout(self._result)
        self._result_status = QLabel("")
        self._result_status.setWordWrap(True)
        self._result_status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self._result_status)
        self._transcript = QPlainTextEdit()
        self._transcript.setReadOnly(True)
        layout.addWidget(self._transcript)
        actions = QHBoxLayout()
        copy = QPushButton("Copy")
        copy.clicked.connect(self._copy)
        clear = QPushButton("Clear")
        clear.clicked.connect(self._clear)
        actions.addWidget(copy)
        actions.addWidget(clear)
        actions.addStretch()
        layout.addLayout(actions)

    @property
    def microphone_busy(self) -> bool:
        return self._take is not None or self._mic_test is not None

    def install_hook(self):
        import keyboard

        self._unhook = keyboard.hook(self._on_key, suppress=False)

    def _on_key(self, event):
        with self._key_lock:
            action = self._keys.feed(event.scan_code, event.name or "", event.event_type == "down")
            take = self._take
            if take is not None:
                if action == "cancel" or (action == "shortcut" and not take.stop.is_set()):
                    take.cancelled.set()
                    take.stop.set()
                elif action == "release":
                    take.stop.set()
        if action:
            self.key_action.emit(action)

    def _handle_key(self, action: str):
        if action == "arm":
            if self.enabled and self._take is None:
                self._hold.start()
        elif action == "release":
            self._hold.stop()
            if self._take is not None and not self._take.cancelled.is_set():
                self._take.stop.set()
                self._show_status("Transcribing…")
        elif action == "shortcut":
            self._hold.stop()
            if self._take is not None and self._take.cancelled.is_set():
                self.cancel()
        elif action == "cancel":
            self.cancel()

    def _begin(self):
        with self._key_lock:
            if not self.enabled or not self._keys.armed or self._take is not None:
                return
        if self._mic_test is not None or not self._can_record():
            return
        if not model_installed(self.model):
            self._show_status("Download the model in Dictation settings.", 3000)
            return
        target = self._focus.snapshot()
        take = _Take(target, self.model, self.language, self.device)
        with self._key_lock:
            if not self._keys.armed:
                return
            self._take = take
        self._clear()
        self._show_status("Listening…")
        threading.Thread(target=self._record, args=(take,), daemon=True).start()

    def _record(self, take: _Take):
        model_ready: Future = Future()

        def warm():
            try:
                model_ready.set_result(self._speech.warm(take.model))
            except Exception as exc:
                model_ready.set_exception(exc)

        threading.Thread(target=warm, daemon=True).start()
        text, error = "", ""
        try:
            samples = record_audio(take.stop, take.device)
        except Exception:
            error = "Microphone unavailable. Check the input device and Windows microphone permissions."
        else:
            if not take.cancelled.is_set():
                self.recording_finished.emit(take)
                if has_signal(samples):
                    try:
                        model_ready.result()
                        text = self._speech.transcribe(take.model, take.language, samples, take.cancelled)
                    except Exception:
                        error = "Local transcription failed. Check the installed model and restart Arrow."
        self.take_finished.emit(take, text, error)

    def _transcribing(self, take: _Take):
        if self._take is take and not take.cancelled.is_set():
            take.stop.set()
            self._show_status("Transcribing…")

    def _finish(self, take: _Take, text: str, error: str):
        if self._take is not take:
            return
        if take.cancelled.is_set():
            self._take = None
            return
        if error or not text:
            self._take = None
            self._show_status(error or "No speech detected.", 3500)
            return
        result = self._focus.insert(take.target, text, take.cancelled.is_set)
        self._take = None
        if take.cancelled.is_set():
            return
        if result == Insertion.INSERTED:
            self._show_status("Inserted", 1100)
        else:
            self._indicator.hide()
            self._result_status.setText(result.value)
            self._transcript.setPlainText(text)
            self._result.show()

    def _show_status(self, message: str, duration: int = 0):
        self._status_timer.stop()
        self._indicator.setText(message)
        self._indicator.adjustSize()
        screen = QApplication.primaryScreen()
        if screen is not None:
            rect = screen.geometry()
            self._indicator.move(rect.x() + (rect.width() - self._indicator.width()) // 2, rect.y() + 16)
        self._indicator.show()
        if duration:
            self._status_timer.start(duration)

    def _copy(self):
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._transcript.toPlainText())

    def _clear(self):
        self._transcript.clear()
        self._result.hide()

    def cancel(self):
        self._hold.stop()
        if self._take is not None:
            self._take.cancelled.set()
            self._take.stop.set()
        if self._mic_test is not None:
            self._mic_test.set()
        self._status_timer.stop()
        self._indicator.hide()
        self._clear()

    def show_settings(self):
        if self._settings is None:
            self._settings = DictationSettings(self)
            self._settings.refresh_devices()
        self._settings.show()
        self._settings.raise_()
        self._settings.activateWindow()

    def save_preferences(self, enabled: bool, model: str, language: str, device: int | None):
        if not enabled and self.enabled:
            self.cancel()
        self.enabled, self.model, self.language, self.device = enabled, model, language, device
        for key, value in (("enabled", enabled), ("model", model), ("language", language),
                           ("device", device if device is not None else -1)):
            self._prefs.setValue(f"dictation/{key}", value)

    def start_mic_test(self, done: Callable[[str], None]) -> bool:
        if self.microphone_busy or not self._can_record():
            return False
        stop = self._mic_test = threading.Event()
        device = self.device

        def work():
            try:
                samples = record_audio(stop, device, seconds=3)
                message = "Microphone signal detected." if has_signal(samples) else "No microphone signal detected."
            except (ImportError, OSError):
                message = "Could not open this microphone."
            finally:
                self._mic_test = None
            done("Microphone test cancelled." if stop.is_set() else message)

        threading.Thread(target=work, daemon=True).start()
        return True

    def close(self):
        if self._unhook is not None:
            self._unhook()
            self._unhook = None
        self.cancel()
