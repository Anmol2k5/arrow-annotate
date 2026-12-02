import os
import platform
import sys

# Add the project root to sys.path to ensure proper package imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if platform.system() != "Windows":
    print(f"Arrow Annotate requires Windows (detected {platform.system()}).\n"
          "Abilities using uiautomation, keyboard, and os.startfile are Windows-only.")
    sys.exit(1)

from arrow.app import main

if __name__ == "__main__":
    if sys.argv[1:] == ["--check-runtime"]:
        from pathlib import Path

        import faster_whisper
        import hf_xet  # noqa: F401
        import pyaudio  # noqa: F401
        from ctranslate2 import get_supported_compute_types

        assets = Path(faster_whisper.__file__).parent / "assets"
        sys.exit(0 if any(assets.glob("silero_vad*.onnx")) and "int8" in get_supported_compute_types("cpu") else 1)
    main()
