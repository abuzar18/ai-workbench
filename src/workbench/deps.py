"""The best Python library for each job, installed automatically the first time it is needed.

`ensure("yt_dlp")` imports it, or pip-installs the right package (once, under a lock) and imports it. Frozen EXE builds cannot
pip-install: they raise a clear message instead. BEST is also shown to the toolsmith/coder agents so self-built tools use proven
libraries instead of reinventing them. Chosen for quality + speed on a Windows PC with an NVIDIA GPU, all local."""
from __future__ import annotations
import importlib
import subprocess
import sys
import threading

# import name -> (pip spec, what it is the best choice for)
BEST: dict[str, tuple[str, str]] = {
    "faster_whisper": ("faster-whisper", "speech to text (CTranslate2 Whisper, GPU, word timestamps, VAD)"),
    "kokoro_onnx": ("kokoro-onnx", "natural neural text-to-speech, offline (en, hi, es, fr, it, pt, ja, zh)"),
    "yt_dlp": ("yt-dlp", "downloading video/audio from YouTube and ~1000 sites"),
    "scenedetect": ("scenedetect[opencv-headless]", "finding scene cuts in videos (PySceneDetect)"),
    "cv2": ("opencv-python-headless", "fast image/video frame processing, face detection"),
    "PIL": ("pillow", "image editing, thumbnails, crops"),
    "numpy": ("numpy", "numeric arrays (audio/video signals)"),
    "pyloudnorm": ("pyloudnorm", "broadcast loudness normalisation (EBU R128) for voice-overs"),
    "soundfile": ("soundfile", "reading/writing wav/flac audio"),
    "trafilatura": ("trafilatura", "extracting the readable article text from web pages"),
    "ddgs": ("ddgs", "web search without an API key"),
    "pypdf": ("pypdf", "reading PDF text"),
    "docx": ("python-docx", "reading/writing Word .docx"),
    "openpyxl": ("openpyxl", "reading/writing Excel .xlsx"),
    "pandas": ("pandas", "tables, CSV/Excel analysis"),
    "matplotlib": ("matplotlib", "charts saved as images"),
    "plotly": ("plotly", "interactive HTML charts/dashboards"),
    "rapidocr_onnxruntime": ("rapidocr-onnxruntime", "OCR: reading text from images/screens (fast, offline)"),
    "pywinauto": ("pywinauto", "Windows UI Automation (buttons, text fields) in the background"),
    "mss": ("mss", "fast screenshots"),
    "playwright": ("playwright", "browser automation"),
    "httpx": ("httpx", "HTTP client"),
}
_lock = threading.Lock()


def best_table() -> str:
    return "\n".join(f"- {pip}: {why} (import {imp})" for imp, (pip, why) in BEST.items())


def ensure(import_name: str, pip_spec: str | None = None):
    """Import a library, installing it first when missing (outside the frozen EXE)."""
    try:
        return importlib.import_module(import_name)
    except ImportError:
        pass
    from . import runtime
    spec = pip_spec or BEST.get(import_name, (import_name, ""))[0]
    if runtime.frozen():
        raise RuntimeError(f"'{spec}' is not in this build. Run the source version or `wb setup` on a PC with Python.")
    with _lock:
        try:
            return importlib.import_module(import_name)
        except ImportError:
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q", spec],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
            if r.returncode != 0:
                raise RuntimeError(f"could not install {spec}: {(r.stderr or r.stdout)[-300:]}")
            importlib.invalidate_caches()
            return importlib.import_module(import_name)
