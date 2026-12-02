import ctypes
import logging
import os
import signal
import sys
import threading
from typing import Optional

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication, QMessageBox

from arrow.capture.coordinate_mapper import CoordinateMapper
from arrow.capture.point_capture import PointCaptureCoordinator, PointCaptureRequest
from arrow.capture.screenshot_service import ScreenshotService
from arrow.capture.session import Annotation, CaptureMode, CaptureState, SessionManager
from arrow.context.orchestrator import ContextOrchestrator
from arrow.core.threads import UiBridge
from arrow.server.agent_actions import AgentActionError, AgentActions
from arrow.server.server import AgentServer
from arrow.storage.capture_store import CaptureStore
from arrow.storage.schemas import CaptureRecord
from arrow.storage.settings import get_project_dir
from arrow.storage.task_repository import TaskRepository
from arrow.ui.agent_bridge import AgentPointerBridge
from arrow.ui.agent_pointer import AgentPointerWindow
from arrow.ui.approval_panel import ApprovalPanel
from arrow.ui.dictation import DictationController
from arrow.ui.notch import DynamicNotch
from arrow.ui.overlay import SelectionOverlay
from arrow.ui.voice_input import VoiceInput

log = logging.getLogger("arrow.app")


def _get_cursor_position():
    """Get current cursor position via Win32 API."""
    try:
        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
        pt = POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y
    except Exception:
        return 0, 0


def _get_foreground_title():
    """Get the title of the foreground window via Win32 API."""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd) + 1
        buf = ctypes.create_unicode_buffer(length)
        user32.GetWindowTextW(hwnd, buf, length)
        return buf.value
    except Exception:
        return ""


def main():
    # -- Load and validate configuration before anything binds a port --
    try:
        from arrow.core.config import ConfigError, get_config

        cfg = get_config(refresh=True)
    except ConfigError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        sys.exit(2)

    from arrow.core.logging import setup_logging

    setup_logging(cfg.log_level)

    app = QApplication(sys.argv)
    app.setApplicationName("Arrow Annotate")
    app.setOrganizationName("Arrow Annotate")

    # -- Start local HTTP + WebSocket services in background threads --
    server = AgentServer()
    try:
        server.start()
    except RuntimeError as e:
        log.error("%s", e)
        QMessageBox.critical(None, "Arrow Annotate", str(e))
        sys.exit(3)

    # -- Build and show the DynamicNotch overlay --
    notch = DynamicNotch(server=server)
    notch.show()

    # -- Setup Capture Store --
    capture_store = CaptureStore()
    task_repository = TaskRepository()

    # -- Setup the capture pipeline (one orchestrator for all capture flows) --
    orchestrator = ContextOrchestrator(
        store=capture_store,
        ws_bridge=server.ws_bridge,
        project_dir=get_project_dir(),
        task_repo=task_repository,
    )

    # -- Setup Highlight Overlay & Voice Input --
    overlay = SelectionOverlay()
    voice = VoiceInput(enabled=cfg.voice_transcription != "off")
    dictation = DictationController(lambda: voice.phase != "mic" and not overlay.isVisible())
    notch.on_dictation_settings = dictation.show_settings

    if os.environ.pop("VELOPACK_FIRSTRUN", None):
        def show_welcome():
            dialog = QMessageBox(notch)
            dialog.setWindowTitle("Welcome to Arrow")
            dialog.setText("Hover over the pill at the top of your screen to open Arrow.")
            dialog.setInformativeText(
                "Dictation settings lets you test your microphone and download a model "
                "for offline Left Ctrl push-to-talk."
            )
            settings_button = dialog.addButton("Set up dictation", QMessageBox.ButtonRole.ActionRole)
            dialog.addButton("Continue", QMessageBox.ButtonRole.AcceptRole)
            dialog.exec()
            if dialog.clickedButton() is settings_button:
                dictation.show_settings()

        QTimer.singleShot(0, show_welcome)

    # -- Setup Session Manager --
    session_manager = SessionManager()

    # -- Bridge for worker threads to touch the UI on the main thread --
    ui_bridge = UiBridge()

    # -- Agent pointer (visual preview only) + approval bridge --
    # The HTTP server runs on a worker thread; every widget call is marshalled
    # through this bridge so the GUI thread is the only one touching Qt.
    agent_pointer = AgentPointerWindow()
    agent_bridge = AgentPointerBridge()

    # Bounded executor. Only reached after a live, matching, unexpired approval
    # has been consumed; it re-resolves the target and refuses if it moved.
    def _execute_agent_action(request):
        from PyQt6.QtGui import QCursor

        from arrow.context.point_target import resolve_point_target

        target = resolve_point_target(request.x, request.y)
        if target.is_fallback:
            raise AgentActionError(
                "target_unverified",
                "the element could not be re-identified; refusing to click "
                "arbitrary coordinates",
            )
        if request.action_type == "click_target":
            QCursor.setPos(int(target.x), int(target.y))
        return {
            "performed": request.action_type,
            "x": target.x,
            "y": target.y,
            "resolution_method": target.method,
        }

    agent_actions = AgentActions(
        executor=_execute_agent_action,
        current_window=_get_foreground_title,
    )

    def _decide_agent_action(action_id, allow):
        try:
            agent_actions.decide(action_id, allow)
        except AgentActionError as e:
            log.info("Agent action %s refused: %s", action_id, e.reason)
            notch.set_status(f"Agent action refused ({e.reason})")
            agent_bridge.request_hide()

    approval_panel = ApprovalPanel(_decide_agent_action)
    approval_panel.hide()

    def _on_approval(action_id, action_type, x, y, reason, expected_outcome):
        approval_panel.request(
            action_id, action_type, x, y, reason, expected_outcome
        )

    agent_bridge.attach(agent_pointer, _on_approval)

    class _AgentHooks:
        """Server-side callables. None means 'no desktop' -> refuse."""

        preview = staticmethod(
            lambda x, y, highlight, label: agent_bridge.request_preview(
                x, y, highlight, label
            )
        )
        hide = staticmethod(agent_bridge.request_hide)
        actions = agent_actions
        approval = staticmethod(
            lambda req: agent_bridge.request_approval(
                req.action_id, req.action_type, req.x, req.y,
                req.reason, req.expected_outcome,
            )
        )

    from arrow.server.server import app as flask_app

    flask_app.config["AGENT_HOOKS"] = _AgentHooks()

    # -- Point Mode lifecycle (GUI-thread snapshot, worker pipeline) --
    point_capture = PointCaptureCoordinator(
        session_manager=session_manager,
        orchestrator=orchestrator,
        bridge=ui_bridge,
        on_status=notch.set_status,
        screenshot_service_factory=ScreenshotService,
        on_ready=lambda capture_id: _refresh_preview(capture_id),
    )

    import time
    current_voice_text = ""
    is_annotating = False
    last_toggle_time = 0.0
    # Explicit modes, not a second state machine: the same CaptureSession and
    # pipeline run either way, only the overlay gesture differs.
    capture_mode = CaptureMode.ANNOTATE
    latest_point = {"target": None}

    def set_capture_mode(mode: CaptureMode):
        nonlocal capture_mode
        capture_mode = CaptureMode(mode)
        overlay.set_capture_mode(capture_mode)

    def new_task():
        """Start grouping subsequent captures under one instruction."""
        task_id = task_repository.create_task(
            project_path=orchestrator.project_dir,
        )
        orchestrator.set_active_task(task_id)
        shelf = getattr(notch, "task_shelf", None)
        if shelf is not None:
            shelf.select_task(task_id)
        notch.set_status(f"Task {task_id[-6:]} started")
        return task_id

    def copy_task_context():
        """Copy the active task as agent-readable Markdown.

        Only ever reports what capture evidence supports.
        """
        task = None
        task_id = orchestrator.active_task_id
        if task_id:
            task = task_repository.get_task(task_id)
        if task is None:
            task = task_repository.get_latest_task()
        if task is None:
            notch.set_status("No task to copy yet")
            return
        QApplication.clipboard().setText(task.to_markdown())
        shelf = getattr(notch, "task_shelf", None)
        if shelf is not None:
            shelf.select_task(task.task_id)
        notch.set_status(f"Copied task {task.task_id[-6:]}")

    def toggle_annotation(mode: Optional[CaptureMode] = None):
        nonlocal is_annotating, current_voice_text, last_toggle_time
        if mode is not None:
            set_capture_mode(mode)
        now = time.time()
        if now - last_toggle_time < 0.3:
            return  # Prevent rapid duplicate hotkey triggers
        last_toggle_time = now

        if not is_annotating:
            # A point capture already holding the session would be cancelled by
            # start_session() and silently lost, so surface it instead.
            if point_capture.is_capturing():
                notch.set_status("Still processing the last capture")
                return
            is_annotating = True
            current_voice_text = ""
            latest_point["target"] = None

            # Start new capture session
            session = session_manager.start_session()
            capture_id = session.capture_id
            session.capture_mode = capture_mode
            ui_bridge.begin_capture(capture_id)

            # Transition to ANNOTATING
            session_manager.transition_to(CaptureState.ANNOTATING)

            QTimer.singleShot(0, overlay.show_overlay)
            # Pass capture_id to voice input
            if voice.enabled and not dictation.microphone_busy:
                QTimer.singleShot(0, lambda: voice.start_listening(capture_id))
        else:
            finish_annotation()

    def finish_annotation():
        """Complete the active capture (finish hotkey / voice result).

        A no-op when no capture is running, so the Ctrl+Shift+Enter hotkey
        or a stray voice result can never start anything.
        """
        nonlocal is_annotating
        if not is_annotating:
            return
        is_annotating = False
        QTimer.singleShot(0, overlay.hide_overlay)
        QTimer.singleShot(0, voice.stop_listening)

    def on_overlay_cancelled():
        """Escape was pressed: abort the capture without a screenshot."""
        nonlocal is_annotating, current_voice_text
        is_annotating = False
        current_voice_text = ""
        QTimer.singleShot(0, voice.stop_listening)
        session = session_manager.active_session
        if session is not None:
            try:
                session_manager.transition_to(CaptureState.CANCELLED)
            except ValueError:
                pass  # already terminal — nothing left to cancel
        notch.set_status("Capture cancelled")
        QTimer.singleShot(4000, _clear_cancelled_status)

    def _clear_cancelled_status():
        if notch.status_text == "Capture cancelled":
            notch.set_status("")

    notch.on_highlight_requested = lambda: toggle_annotation(CaptureMode.ANNOTATE)
    notch.on_point_requested = lambda: toggle_annotation(CaptureMode.POINT)
    notch.on_project_selected = orchestrator.set_project_dir
    notch.on_new_task_requested = new_task
    notch.on_copy_task_requested = copy_task_context

    def on_voice_result(text, capture_id):
        nonlocal current_voice_text, is_annotating
        session = session_manager.active_session
        if not session or session.capture_id != capture_id:
            return
        
        current_voice_text = text
        if is_annotating:
            toggle_annotation()  # triggers hide_overlay -> selection_complete

    def on_voice_error(err, capture_id):
        nonlocal is_annotating
        session = session_manager.active_session
        if not session or session.capture_id != capture_id:
            return
        log.warning("Voice recognition issue: %s", err)
        # A speech failure is never a request to finish the capture. Keep the
        # session usable and tell the user exactly what happened.
        if is_annotating:
            lowered = err.lower()
            if "understand" in lowered:
                message = "Voice wasn't understood — keep drawing, then press Ctrl+Shift+Space"
            elif "no microphone" in lowered:
                message = "No microphone — finish with Ctrl+Shift+Space"
            elif "speech recognition error" in lowered:
                message = "Voice service offline — finish with Ctrl+Shift+Space"
            else:
                message = "Voice unavailable — finish with Ctrl+Shift+Space"
            notch.set_status(message)

    voice.result_ready.connect(on_voice_result)
    voice.error.connect(on_voice_error)
    # Reflect the real microphone state, including timeouts and cancellation.
    voice.listening_changed.connect(notch.set_recording)

    def on_point_selected(x, y):
        """POINT mode: one click is one complete capture.

        Runs entirely on the GUI thread. It snapshots every mutable input into
        a frozen request and tears the overlay down *synchronously*, then hands
        off to the coordinator's worker. Arrow's own overlay therefore cannot
        appear in the captured pixels, and no worker ever reads a Qt widget.
        """
        nonlocal is_annotating
        session = session_manager.active_session
        if session is None:
            return

        # Snapshot on the GUI thread: screen geometry and the instruction as
        # they are *at click time*.
        geom = overlay.geometry()
        request = PointCaptureRequest(
            capture_id=session.capture_id,
            x=int(x),
            y=int(y),
            mode=capture_mode,
            desktop_bounds={
                "x": geom.x(), "y": geom.y(),
                "width": geom.width(), "height": geom.height(),
            },
            cursor=_get_cursor_position(),
            window_title=_get_foreground_title(),
            instruction=current_voice_text,
            mapper=CoordinateMapper.from_qt(),
            project_dir=orchestrator.project_dir,
        )

        # One click closes the overlay and releases the *overlay* controls so a
        # second click starts a fresh capture. The session itself stays alive:
        # the worker still owns it and must be allowed to finish and persist.
        is_annotating = False
        QTimer.singleShot(0, voice.stop_listening)

        if not point_capture.begin(request, session, lambda: overlay.cancel_overlay()):
            log.debug("Point capture rejected for %s", request.capture_id)

    def on_selection(result):
        """Full capture flow when overlay selection completes."""
        nonlocal current_voice_text, is_annotating

        session = session_manager.active_session
        if not session:
            return
        
        capture_id = session.capture_id
        
        try:
            session_manager.transition_to(CaptureState.COLLECTING_CONTEXT)
        except ValueError:
            return

        # Capture the voice text before it gets reset
        voice_text = current_voice_text
        # Grab cursor + window title on main thread context
        cursor_x, cursor_y = _get_cursor_position()
        window_title = _get_foreground_title()

        # Create annotations from the overlay result (source + optional destination)
        data = result.to_dict()
        source_rect = data.get("source") or data
        dest_rect = data.get("destination")
        rect = source_rect

        # Capture raw screenshot on main thread (with overlay auto-hiding).
        # Error boundary: a failed screenshot must FAIL the session, not
        # wedge it in COLLECTING_CONTEXT or crash the Qt slot.
        screenshot_service = ScreenshotService()
        try:
            raw_img, screen_info, mapper = screenshot_service.capture_raw(overlay, regions=[r for r in (source_rect, dest_rect) if r])
        except Exception as e:
            log.error("Screenshot capture failed: %s", e)
            session_manager.fail_if_active(capture_id, f"screenshot failed: {e}")
            is_annotating = False
            ui_bridge.post_for(capture_id, lambda: notch.set_status("Screenshot failed"))
            QTimer.singleShot(0, voice.stop_listening)
            return


        annotations = [
            Annotation(
                id=f"ann_src_{capture_id}",
                type="rectangle",
                role="source",
                label="Current element",
                geometry={"x": source_rect["x"], "y": source_rect["y"],
                          "width": source_rect["width"], "height": source_rect["height"]}
            )
        ]
        if dest_rect:
            annotations.append(
                Annotation(
                    id=f"ann_dst_{capture_id}",
                    type="rectangle",
                    role="destination",
                    label="Move here",
                    geometry={"x": dest_rect["x"], "y": dest_rect["y"],
                              "width": dest_rect["width"], "height": dest_rect["height"]}
                )
            )
        session.annotations = annotations

        def _capture_task():
            if not session_manager.is_active(capture_id):
                return

            try:
                session_manager.transition_to(CaptureState.PROCESSING)
            except ValueError:
                return

            try:
                # Run the full pipeline: resolve anchors (browser DOM → UIA),
                # collect repository context, render annotated screenshot +
                # crops, compile the change request, persist the record.
                pipeline = orchestrator.run(
                    session=session,
                    rect=rect,
                    instruction=voice_text,
                    cursor=(cursor_x, cursor_y),
                    window_title=window_title,
                    raw_img=raw_img,
                    screen_info=screen_info,
                    mapper=mapper,
                )
            except Exception as e:
                log.error("Capture pipeline failed: %s", e)
                if session_manager.fail_if_active(capture_id, f"pipeline failed: {e}"):
                    ui_bridge.post_for(capture_id, lambda: notch.set_status("Capture failed"))
                return

            if pipeline.error:
                log.error("Capture pipeline error: %s", pipeline.error)
                if session_manager.fail_if_active(capture_id, str(pipeline.error)):
                    ui_bridge.post_for(capture_id, lambda: notch.set_status("Capture failed"))
                return

            if not session_manager.is_active(capture_id):
                return

            try:
                session_manager.transition_to(CaptureState.PREVIEW)
                session_manager.transition_to(CaptureState.READY)
            except ValueError:
                return

            # Update notch on the main thread; callbacks for captures that
            # have since been superseded are dropped by the bridge.
            ui_bridge.post_for(capture_id, lambda: _refresh_preview(capture_id))

            try:
                session_manager.transition_to(CaptureState.SENDING)
            except ValueError:
                return

            # Send to Agentation async
            record = CaptureRecord.from_dict(pipeline.record)
            threading.Thread(target=_send_to_agentation, args=(record, capture_id), daemon=True).start()

        threading.Thread(target=_capture_task, daemon=True).start()

        # Selection consumed: return the toggle to idle so the next hotkey
        # press starts a fresh capture instead of being swallowed.
        is_annotating = False

    def _refresh_preview(capture_id):
        if not session_manager.is_active(capture_id):
            return
        notch.set_status("")
        notch.refresh_screenshots()
        # A finished capture may have joined the active task; resync the shelf.
        shelf = getattr(notch, "task_shelf", None)
        if shelf is not None:
            if orchestrator.active_task_id:
                shelf.select_task(orchestrator.active_task_id)
            else:
                shelf.refresh()
        notch.auto_expand_briefly()

    def _report_sent():
        notch.set_status("Sent to Agentation")
        QTimer.singleShot(6000, _clear_sent_status)

    def _clear_sent_status():
        if notch.status_text == "Sent to Agentation":
            notch.set_status("")

    def _send_to_agentation(record, capture_id):
        if not session_manager.is_active(capture_id):
            return

        try:
            session_manager.transition_to(CaptureState.RUNNING)
            from arrow.providers.agentation import client_from_config, send_capture_annotation
            client = client_from_config()

            filename = os.path.basename(record.screenshot_path)
            # Hand Agentation a short-lived, single-file scoped URL instead of
            # the master bearer token: it can fetch exactly this one image and
            # only for a limited time.
            from arrow.server.server import app as flask_app

            shares = flask_app.config["SHARE_TOKENS"]
            image_url = shares.share_url(server.base_url, filename)
            
            if not session_manager.is_active(capture_id):
                return

            send_capture_annotation(client, record, image_url)

            if session_manager.is_active(capture_id):
                session_manager.transition_to(CaptureState.COMPLETED)
                ui_bridge.post_for(capture_id, _report_sent)
        except Exception as e:
            # Agentation is optional. The screenshot is already saved and
            # visible in the notch; a provider outage must not fail the
            # capture or look like a local error.
            log.warning("Agentation sync failed: %s", e)
            if session_manager.complete_if_active(capture_id):
                ui_bridge.post_for(
                    capture_id,
                    lambda: notch.set_status("Agentation offline — capture saved"),
                )

    overlay.selection_complete.connect(on_selection)
    overlay.cancelled.connect(on_overlay_cancelled)
    overlay.point_selected.connect(on_point_selected)

    # -- Signal bridge to safely handle global hotkey from background listener thread --
    class HotkeyBridge(QObject):
        triggered = pyqtSignal()
        finish_triggered = pyqtSignal()

    hotkey_bridge = HotkeyBridge()
    hotkey_bridge.triggered.connect(toggle_annotation)
    hotkey_bridge.finish_triggered.connect(finish_annotation)

    try:
        import keyboard
        keyboard.add_hotkey("ctrl+shift+space", hotkey_bridge.triggered.emit)
        # Explicit finish: never starts a capture, only completes one.
        keyboard.add_hotkey("ctrl+shift+enter", hotkey_bridge.finish_triggered.emit)
        dictation.install_hook()
    except Exception as e:
        log.warning("Could not register global hotkey: %s", e)

    # -- Poll server status every 5s --
    def poll_server():
        try:
            import json as _json
            import urllib.request
            url = f"{server.base_url}/status"
            resp = urllib.request.urlopen(url, timeout=2)
            _json.loads(resp.read().decode())
        except Exception:
            pass

    poll_timer = QTimer()
    poll_timer.timeout.connect(poll_server)
    poll_timer.start(5000)
    poll_server()

    # -- Graceful shutdown: release hotkey, timers, mic and local server --
    def _cleanup():
        log.info("Shutting down Arrow Annotate")
        dictation.close()
        try:
            import keyboard
            keyboard.unhook_all_hotkeys()
        except Exception as e:
            log.debug("Hotkey cleanup failed: %s", e)
        try:
            poll_timer.stop()
        except Exception:
            pass
        try:
            voice.stop_listening()
        except Exception:
            pass
        try:
            server.stop()
        except Exception as e:
            log.debug("Server stop failed: %s", e)

    app.aboutToQuit.connect(_cleanup)

    # -- Graceful shutdown on SIGINT --
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
