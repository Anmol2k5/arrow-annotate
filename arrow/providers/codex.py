"""
Codex CLI provider adapter (Phase 13).

Detects the installed Codex CLI and runs it inside the selected repository,
passing the structured request as the prompt. Streams progress to the notch and
supports cancellation. Authentication tokens are never read or stored.
"""

from __future__ import annotations

from arrow.providers.base import BaseCLIProvider, RunRequest, screenshot_attachment


class CodexProvider(BaseCLIProvider):
    name = "Codex"
    cli_name = "codex"

    def build_command(self, request: RunRequest) -> list[str]:
        command = [self.cli_name, "exec", "--cd", request.repository_path]
        image = screenshot_attachment(request)
        if image:
            command.extend(["--image", image])
        return [*command, "--", request.prompt]


__all__ = ["CodexProvider"]
