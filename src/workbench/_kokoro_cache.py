"""Loads kokoro-onnx once per process; raises a clear error if the package or model files are missing."""
from __future__ import annotations
_k = None


def get(cfg):
    global _k
    if _k is None:
        from kokoro_onnx import Kokoro
        d = cfg.resolve("data/models")
        model, voices = d / "kokoro-v1.0.onnx", d / "voices-v1.0.bin"
        if not model.exists() or not voices.exists():
            raise FileNotFoundError(f"put kokoro-v1.0.onnx and voices-v1.0.bin in {d}")
        _k = Kokoro(str(model), str(voices))
    return _k, 24000
