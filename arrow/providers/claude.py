"""
Claude Code provider adapter (Phase 13).

Prefers the Claude Code CLI in non-interactive (`-p`) mode, confined to the
selected repository. A programmatic Agent-SDK integration can be layered on the
same interface later. Permission modes are respected and cancellation is
supported. Authentication tokens are never read or stored.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Optional

from arrow.providers.base import BaseCLIProvider, RunRequest, screenshot_attachment


class ClaudeProvider(BaseCLIProvider):
    name = "Claude Code"
    cli_name = "claude"

    def __init__(self, *args, permission_mode: str = "default", **kwargs):
        super().__init__(*args, **kwargs)
        self.permission_mode = permission_mode

    def build_command(self, request: RunRequest) -> list[str]:
        return self._command(request, bool(screenshot_attachment(request)))

    def _command(self, request: RunRequest, has_image: bool) -> list[str]:
        command = [self.cli_name, "-p", "--permission-mode", self.permission_mode]
        if has_image:
            return [*command, "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
        return [*command, "--", request.prompt]

    def _prepare_run(self, request: RunRequest) -> tuple[list[str], Optional[str]]:
        image = screenshot_attachment(request)
        command = self._command(request, image is not None)
        if image is None:
            return command, None
        block = {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/png",
                "data": base64.b64encode(Path(image).read_bytes()).decode("ascii"),
            },
        }
        message = {"role": "user", "content": [{"type": "text", "text": request.prompt}, block]}
        return command, json.dumps({"type": "user", "message": message}) + "\n"


__all__ = ["ClaudeProvider"]
