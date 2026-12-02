import os
import platform
import sys

# Add the project root to sys.path to ensure proper package imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if platform.system() != "Windows":
    print(f"Arrow Annotate requires Windows (detected {platform.system()}).\n"
          "Abilities using uiautomation, keyboard, and os.startfile are Windows-only.")
    sys.exit(1)

if __name__ == "__main__":
    # Velopack invokes these hooks before starting the interactive app.
    if len(sys.argv) > 1 and sys.argv[1] in {
        "--veloapp-install", "--veloapp-updated", "--veloapp-obsolete", "--veloapp-uninstall",
    }:
        sys.exit(0)
    if sys.argv[1:] == ["--check-runtime"]:
        from pathlib import Path

        error = ""
        try:
            import faster_whisper
            import hf_xet  # noqa: F401
            import onnxruntime
            import pyaudio  # noqa: F401
            from ctranslate2 import get_supported_compute_types

            import arrow.app  # noqa: F401

            assets = Path(faster_whisper.__file__).parent / "assets"
            vad = next(assets.glob("silero_vad*.onnx"), None)
            if vad is None:
                error = "The bundled Whisper voice activity detection model is missing."
            elif "int8" not in get_supported_compute_types("cpu"):
                error = "The packaged runtime could not initialize CPU INT8 inference."
            else:
                options = onnxruntime.SessionOptions()
                options.intra_op_num_threads = 1
                options.inter_op_num_threads = 1
                onnxruntime.InferenceSession(str(vad), sess_options=options, providers=["CPUExecutionProvider"])
        except Exception:
            import traceback

            error = traceback.format_exc()
        log_path = os.environ.get("ARROW_RUNTIME_CHECK_LOG")
        if log_path:
            Path(log_path).write_text(error or "Runtime checks passed.", encoding="utf-8")
        if error and sys.stderr is not None:
            print(error, file=sys.stderr)
        sys.exit(1 if error else 0)

    from arrow.app import main

    main()
