"""Track a Left Ctrl hold without suppressing any keyboard events."""

from __future__ import annotations


class HoldKeys:
    def __init__(self) -> None:
        self._down: set[tuple[int, str]] = set()
        self.armed = False

    def feed(self, scan_code: int, name: str, down: bool) -> str:
        # Windows uses the same scan code for left/right Ctrl. Letter names can
        # change on key-up when Shift is released first, so only keep Ctrl's side.
        key = (scan_code, name if name in {"left ctrl", "right ctrl"} else "")
        if down:
            if key in self._down:
                return ""
            self._down.add(key)
            if name in {"esc", "escape"}:
                self.armed = False
                return "cancel"
            if name == "left ctrl" and len(self._down) == 1:
                self.armed = True
                return "arm"
            if self.armed:
                self.armed = False
                return "shortcut"
        else:
            self._down.discard(key)
            if name == "left ctrl" and self.armed:
                self.armed = False
                return "release"
        return ""
