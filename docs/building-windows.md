# Building a Windows executable

## Quick build

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt "pyinstaller>=6,<7"
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean arrow.spec
$smoke = Start-Process -FilePath ".\dist\ArrowAnnotate\ArrowAnnotate.exe" -ArgumentList "--check-runtime" -Wait -PassThru
$smoke.ExitCode
```

Output: `dist\ArrowAnnotate\ArrowAnnotate.exe`.

Ship the whole `dist\ArrowAnnotate\` **folder**, not just the exe — the
executable loads its dependencies from it. Windows CI builds and smoke-checks
the folder before uploading it as the `ArrowAnnotate-windows` artifact.
`--check-runtime` returns 0 when the microphone and local INT8 inference
libraries import and the bundled VAD model loads on CPU. It requires neither a
microphone device nor a Whisper model download. Windows systems need the current
[x64 Microsoft Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
The bundle contains ONNX Runtime's native libraries and uses the Windows
redistributable to avoid a collision with the older runtime bundled by Qt.

## Setup installer

Windows CI wraps the verified app folder with Velopack and uploads
`ArrowAnnotate-Setup-win-x64`. Extract the artifact ZIP and run
`ArrowAnnotate-Setup.exe`. Setup installs the app for your Windows account,
creates desktop and Start Menu shortcuts, and checks for the Microsoft Visual
C++ runtime. Arrow opens a first-run prompt that links to Dictation settings.

To build Setup locally, install the .NET 8 SDK for the packaging tool, then
run the following after the PyInstaller build. The installer handles the
application dependencies for the person installing Arrow.

```powershell
.\scripts\package-windows.ps1
```

The output is `dist/installer/ArrowAnnotate-Setup.exe`. The installer keeps
Arrow's captures, settings, and models outside its installation folder.
Windows CI silently installs Setup and runs the packaged inference smoke
check from the installed folder before uploading it.

## What the spec does, and why

- **One-folder, not one-file.** A single-file build unpacks to a temp
  directory on every launch. That is slow for a tray-style app that starts on
  login, and it interferes with the native probing that `mss` and
  `uiautomation` rely on.
- **`console=False`.** Arrow is an overlay/tray app; a console window must
  never appear behind the notch.
- **Hidden imports** cover the desktop stack that is imported lazily at
  runtime: `uiautomation`, `mss`, `speech_recognition`.
- **Dev tooling excluded.** `pytest`, `mypy`, `ruff` and friends are not
  bundled, so the build is smaller and carries no test surface.

## Where user data lives

Nothing is written next to the executable. Everything resolves through
`ARROW_HOME` (default `~/.arrow`):

```
~/.arrow/
  arrow.db            capture + task metadata
  screenshots/        raw, annotated and crop images
  captures/           generated context files
  dictation/models/   Whisper weights downloaded from Dictation settings
  token               per-install API bearer token
  logs/
```

This is what makes it safe to install under `Program Files`, which is not
writable by a normal user. `ARROW_DB_PATH` overrides just the database.

## First run

The first launch applies any pending database migrations. If a database
created by an older release is sitting in the checkout, it is moved into
`ARROW_HOME` once, and is **never** overwritten if one already exists there.

On the first dictation setup, open the notch’s **Dictation settings** to
choose a language, test the microphone, download a model, and enable the hotkey.
The executable includes the inference runtime. Whisper weights download only
when requested and are reused across upgrades that use the same `ARROW_HOME`.

For direct sends, install and sign in to the official Codex or Claude Code CLI,
then restart Arrow so the graphical process inherits the updated PATH. Arrow
launches native executables and resolves official npm launchers without running
a shell. See [Codex MCP setup](codex-mcp-setup.md) and
[Claude MCP setup](claude-mcp-setup.md) to register Arrow from a source checkout.

## Enabling the agent pointer and actions

Off by default. The agent endpoints require the `CONTROL_NATIVE` capability:

```env
# .env
ARROW_ENABLED_CAPABILITIES=control_native
```

With it off (the default) `/agent/preview` and `/agent/action` return 403, so
an agent cannot draw a pointer or request an action at all. See
[`security-review.md`](./security-review.md).

## Known gaps

- **No code signing.** SmartScreen will warn on first run.
- **No icon.** Windows shows the default application icon.
- **Manual desktop validation.** The CI smoke check covers packaged startup and
  inference libraries. Live capture and microphone behavior require a Windows desktop.