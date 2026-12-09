"""Always-on listening: turns a stream of mic blocks into utterances (speech, then a pause), with no GUI.

Pure logic so it can be tested without a microphone. `overlay.py` feeds it real audio."""
from __future__ import annotations
import math
import time
import wave
from pathlib import Path
from typing import Callable
import array

RATE = 16000
BLOCK_S = 0.1


def rms_int16(block: bytes) -> float:
    a = array.array("h")
    a.frombytes(block[: len(block) // 2 * 2])
    if not a:
        return 0.0
    return math.sqrt(sum(x * x for x in a) / len(a)) / 32768.0


def write_wav(path: Path, pcm: bytes, rate: int = RATE) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return path


class Segmenter:
    """feed() 100 ms blocks; calls on_utterance(pcm_bytes) after speech followed by `pause_s` of quiet.
    - keeps ~0.5 s of lead-in so the first word isn't clipped
    - adapts to room noise; ignores blips shorter than `min_voiced_s` (coughs, clicks)
    - `muted()` true (e.g. while we are speaking) discards audio so we don't hear ourselves"""
    def __init__(self, on_utterance: Callable[[bytes], None], pause_s: float = 1.4, min_voiced_s: float = 0.4,
                 max_s: float = 45.0, min_level: float = 0.012, muted: Callable[[], bool] = lambda: False, on_level: Callable[[float], None] | None = None):
        self.on_utterance, self.pause_s, self.min_voiced_s, self.max_s = on_utterance, pause_s, min_voiced_s, max_s
        self.muted, self.on_level, self.min_level = muted, on_level, min_level
        self.floor = 0.006
        self._reset()
        self.lead: list[bytes] = []

    def _reset(self) -> None:
        self.buf: list[bytes] = []
        self.heard = False
        self.voiced = 0.0
        self.quiet = 0.0
        self.total = 0.0

    def feed(self, block: bytes) -> None:
        level = rms_int16(block)
        if self.on_level:
            self.on_level(level)
        if self.muted():
            self._reset()
            self.lead.clear()
            return
        talking = level > max(self.min_level, self.floor * 3.5)
        if not talking:
            self.floor = self.floor * 0.97 + level * 0.03
        if not self.heard:
            self.lead.append(block)
            self.lead = self.lead[-5:]
            if talking:
                self.heard = True
                self.buf = list(self.lead)
                self.lead = []
                self.voiced = BLOCK_S
                self.quiet = 0.0
                self.total = len(self.buf) * BLOCK_S
            return
        self.buf.append(block)
        self.total += BLOCK_S
        if talking:
            self.voiced += BLOCK_S
            self.quiet = 0.0
        else:
            self.quiet += BLOCK_S
        if self.quiet >= self.pause_s or self.total >= self.max_s:
            pcm, ok = b"".join(self.buf), self.voiced >= self.min_voiced_s
            self._reset()
            if ok:
                self.on_utterance(pcm)
