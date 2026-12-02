"""Windows focus snapshots and control-bound insertion.

There is deliberately no simulated keyboard input or clipboard paste here.
Both insertion mechanisms address the saved control, even if focus races.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from enum import Enum
from typing import Callable


class Insertion(Enum):
    INSERTED = "Inserted"
    UNAVAILABLE = "Original field is unavailable. Copy the transcript."
    UNCERTAIN = "Insertion could not be confirmed. Check the original field before copying."


@dataclass(frozen=True)
class FocusTarget:
    window: int
    control: int
    process: int
    runtime_id: tuple[int, ...] = ()


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("active", wintypes.HWND), ("focus", wintypes.HWND),
        ("capture", wintypes.HWND), ("menu_owner", wintypes.HWND),
        ("move_size", wintypes.HWND), ("caret", wintypes.HWND), ("caret_rect", wintypes.RECT),
    ]


def replace_selection(value: str, prefix: str, selection: str, suffix: str, transcript: str) -> str | None:
    """Only splice a UIA range when its text exactly matches the editable value."""
    if prefix + selection + suffix != value:
        return None
    return prefix + transcript + suffix


class WindowsFocus:
    def __init__(self) -> None:
        self._user = ctypes.WinDLL("user32", use_last_error=True)
        user = self._user
        user.GetForegroundWindow.restype = wintypes.HWND
        user.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(_GuiThreadInfo))
        user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        user.GetWindowThreadProcessId.restype = wintypes.DWORD
        user.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        user.IsWindowEnabled.argtypes = (wintypes.HWND,)
        user.SendMessageTimeoutW.argtypes = (
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p,
            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
        )
        user.SendMessageTimeoutW.restype = wintypes.LPARAM

    def _focus(self) -> FocusTarget | None:
        user = self._user
        window = user.GetForegroundWindow()
        if not window:
            return None
        process = wintypes.DWORD()
        thread = user.GetWindowThreadProcessId(window, ctypes.byref(process))
        info = _GuiThreadInfo()
        info.cbSize = ctypes.sizeof(info)
        if not thread or not user.GetGUIThreadInfo(thread, ctypes.byref(info)) or not info.focus:
            return None
        if user.GetForegroundWindow() != window:
            return None
        return FocusTarget(window, info.focus, process.value)

    def _is_native_edit(self, control: int) -> bool:
        name = ctypes.create_unicode_buffer(128)
        self._user.GetClassNameW(control, name, len(name))
        return name.value.lower() == "edit" or name.value.lower().startswith("richedit")

    def _native_editable(self, control: int) -> bool:
        style = self._user.GetWindowLongW(control, -16)  # GWL_STYLE
        if not style or not self._user.IsWindowEnabled(control) or style & (0x20 | 0x800):
            return False
        return self._message(control, 0x00D2) == 0  # EM_GETPASSWORDCHAR

    @staticmethod
    def _uia_editable(auto, process: int):
        control = auto.GetFocusedControl()
        if (control is None or control.ProcessId != process or not control.HasKeyboardFocus
                or not control.IsEnabled or control.IsPassword or control.ControlTypeName != "EditControl"):
            return None, None
        value = control.GetValuePattern()
        if value is None or value.IsReadOnly:
            return None, None
        return control, value

    def snapshot(self) -> FocusTarget | None:
        try:
            target = self._focus()
            if target is None:
                return None
            if self._is_native_edit(target.control):
                return target if self._native_editable(target.control) else None
            import uiautomation as auto

            with auto.UIAutomationInitializerInThread():
                control, _ = self._uia_editable(auto, target.process)
                runtime_id = tuple(control.GetRuntimeId()) if control is not None else ()
                if runtime_id and self._focus() == target:
                    return FocusTarget(target.window, target.control, target.process, runtime_id)
        except Exception:
            pass  # Missing/stale accessibility data requires manual copy.
        return None

    def _message(self, control: int, message: int, wparam: int = 0, buffer=None) -> int | None:
        result = ctypes.c_size_t()
        address = ctypes.cast(buffer, ctypes.c_void_p) if buffer is not None else None
        # Abort if hung, block reentrancy while waiting, and fail if destroyed.
        delivered = self._user.SendMessageTimeoutW(control, message, wparam, address, 0x23, 200, ctypes.byref(result))
        return result.value if delivered else None

    def _native_text(self, control: int) -> str | None:
        length = self._message(control, 0x000E)  # WM_GETTEXTLENGTH
        if length is None or length > 200_000:
            return None
        buffer = ctypes.create_unicode_buffer(length + 1)
        if self._message(control, 0x000D, len(buffer), buffer) is not None:  # WM_GETTEXT
            return buffer.value
        return None

    def _insert_native(self, target: FocusTarget, text: str, cancelled: Callable[[], bool]) -> Insertion:
        if not self._is_native_edit(target.control) or not self._native_editable(target.control):
            return Insertion.UNAVAILABLE
        before = self._native_text(target.control)
        if not self._native_editable(target.control) or self._focus() != target or cancelled():
            return Insertion.UNAVAILABLE
        try:
            if self._message(target.control, 0x00C2, 1, ctypes.create_unicode_buffer(text)) is None:  # EM_REPLACESEL
                return Insertion.UNCERTAIN
            after = self._native_text(target.control)
            if before is not None and after is not None and after != before and text in after:
                return Insertion.INSERTED
        except Exception:
            pass
        return Insertion.UNCERTAIN

    def _insert_uia(
        self, target: FocusTarget, foreground: FocusTarget, text: str, cancelled: Callable[[], bool],
    ) -> Insertion:
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            control, value = self._uia_editable(auto, target.process)
            if control is None or tuple(control.GetRuntimeId()) != target.runtime_id:
                return Insertion.UNAVAILABLE
            original = value.Value
            updated = text
            if original:
                pattern = control.GetTextPattern()
                if pattern is None:
                    return Insertion.UNAVAILABLE
                selections = pattern.GetSelection()
                if len(selections) != 1:
                    return Insertion.UNAVAILABLE
                selection = selections[0]
                prefix, suffix = pattern.DocumentRange, pattern.DocumentRange
                endpoint = auto.TextPatternRangeEndpoint
                prefix.MoveEndpointByRange(endpoint.End, selection, endpoint.Start, waitTime=0)
                suffix.MoveEndpointByRange(endpoint.Start, selection, endpoint.End, waitTime=0)
                replacement = replace_selection(original, prefix.GetText(), selection.GetText(), suffix.GetText(), text)
                if replacement is None:
                    return Insertion.UNAVAILABLE
                updated = replacement

            if (not control.HasKeyboardFocus or control.IsPassword or value.IsReadOnly
                    or value.Value != original or self._focus() != foreground or cancelled()):
                return Insertion.UNAVAILABLE
            try:
                if value.SetValue(updated, waitTime=0) and value.Value == updated:
                    return Insertion.INSERTED
            except Exception:
                pass
        return Insertion.UNCERTAIN

    def insert(
        self, target: FocusTarget | None, text: str, cancelled: Callable[[], bool],
    ) -> Insertion:
        if target is None or cancelled():
            return Insertion.UNAVAILABLE
        expected = FocusTarget(target.window, target.control, target.process)
        try:
            if self._focus() != expected:
                return Insertion.UNAVAILABLE
            if target.runtime_id:
                return self._insert_uia(target, expected, text, cancelled)
            return self._insert_native(target, text, cancelled)
        except Exception:
            return Insertion.UNAVAILABLE
