"""One heavy GPU job at a time. Entering a different owner unloads Ollama first."""
from __future__ import annotations
import threading
from contextlib import contextmanager
from .llm import Ollama

_lock = threading.Lock()


@contextmanager
def gpu(owner: str, ollama: Ollama):
    """owner: 'ollama' | 'comfyui' | 'tts' | 'whisper'. Non-ollama owners free VRAM first."""
    with _lock:
        if owner != "ollama":
            ollama.unload_all()
        yield
