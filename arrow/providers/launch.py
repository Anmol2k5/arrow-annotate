"""Resolve provider launchers without handing user content to cmd.exe."""

from __future__ import annotations

from pathlib import Path
from typing import Callable


def windows_cli_prefix(cli: str, launcher: str, which: Callable[[str], str | None]) -> list[str]:
    path = Path(launcher)
    if path.suffix.lower() in {".exe", ".com"}:
        return [launcher]

    # npm's .cmd/.ps1 shims evaluate arguments in a shell. Run the installed
    # provider entry point directly instead, keeping prompts as literal data.
    modules = path.parent / "node_modules"
    if path.parent.name == ".bin":
        modules = path.parent.parent
    entries: tuple[Path, ...]
    if cli == "codex":
        entries = (modules / "@openai" / "codex" / "bin" / "codex.js",)
    elif cli == "claude":
        package = modules / "@anthropic-ai" / "claude-code"
        native = package / "bin" / "claude.exe"
        try:
            with native.open("rb") as stream:
                if stream.read(2) == b"MZ":
                    return [str(native)]
        except OSError:
            pass
        entries = (package / "cli-wrapper.cjs", package / "cli.js")
    else:
        return []
    node = which("node.exe")
    if node:
        for entry in entries:
            if entry.is_file():
                return [node, str(entry)]
    return []
