# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Windows desktop build.

Produces a single-folder ``dist/ArrowAnnotate/ArrowAnnotate.exe`` with no
console window. A one-file build was rejected on purpose: it unpacks to a
temp directory on every launch, which is slow for a tray-style app that
starts on login, and it breaks the ``mss``/``uiautomation`` native probing
that Arrow relies on.

User data never lives next to the executable: everything resolves through
``ARROW_HOME`` (default ``~/.arrow``). That is what makes it safe to run
from Program Files.
"""

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata

# uiautomation is imported lazily by the resolvers but must ship.
hidden = [
    "uiautomation",
    "mss",
    "mss.windows",
    "PIL._tkinter_finder",
    "speech_recognition",
    "pyaudio",
    "hf_xet",
]

# Bundle the VAD, native inference libraries and package metadata. Whisper
# weights are downloaded explicitly from Dictation settings into ARROW_HOME.
datas = collect_data_files("faster_whisper") + copy_metadata("huggingface_hub")
binaries = collect_dynamic_libs("ctranslate2")

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Our own package plus the desktop stack only; the dev/test tooling is
    # excluded so the build stays small and leaks no test surface.
    excludes=[
        "pytest", "mypy", "ruff", "tkinter", "IPython", "notebook",
        "matplotlib", "pandas", "scipy", "setuptools._distutils",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ArrowAnnotate",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    # A tray/overlay app must never spawn a console window.
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # No icon asset is bundled yet; Windows falls back to the default.
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ArrowAnnotate",
)