import sys
import threading

from PyQt6.QtCore import QObject, QThread, pyqtSignal
from PyQt6.QtWidgets import QApplication


class HotkeyBridge(QObject):
    triggered = pyqtSignal()


def test_hotkey_bridge_cross_thread_trigger():
    app = QApplication.instance() or QApplication(sys.argv)
    
    bridge = HotkeyBridge()
    called_on_main = False

    def on_hotkey():
        nonlocal called_on_main
        called_on_main = QThread.currentThread() == app.thread()
        app.quit()

    bridge.triggered.connect(on_hotkey)

    # Emit signal from background thread (simulating keyboard hook)
    def bg_thread():
        bridge.triggered.emit()

    t = threading.Thread(target=bg_thread, daemon=True)
    t.start()
    t.join()

    # Process events to allow Qt queued connection to execute on main thread
    app.exec()

    assert called_on_main is True


def test_standalone_capture_shortcut():
    from types import SimpleNamespace

    from arrow.core.hotkey import capture_listener

    calls = []
    handle = capture_listener(lambda: calls.append(True))

    def send(*events):
        for event in events:
            name = event[1:]
            handle(SimpleNamespace(name=name, scan_code=ord(name[0]),
                                   event_type="down" if event.startswith("+") else "up"))

    send("+ctrl", "+alt", "+alt")
    assert not calls
    send("-alt", "-ctrl")
    assert len(calls) == 1
    send("+ctrl", "+alt", "+delete", "-delete", "-ctrl", "-alt")
    send("+ctrl", "+alt gr", "-alt gr", "-ctrl")
    assert len(calls) == 1
    send("+left alt", "+right ctrl", "-right ctrl", "-left alt")
    assert len(calls) == 2
