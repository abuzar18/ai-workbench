"""Voice in (mic -> faster-whisper, on CPU) and voice out (pyttsx3 or Piper)."""
from __future__ import annotations
import threading
import os
import re
import time
import wave
from pathlib import Path
from .config import Config

_whisper = None


def _need(pkg: str, extra: str):
    raise RuntimeError(f"'{pkg}' is not installed. Run: pip install -e \".[{extra}]\"")


LANG_NAMES = {"en": "English", "ur": "Urdu", "hi": "Hindi", "ar": "Arabic", "fa": "Persian", "pa": "Punjabi",
              "bn": "Bengali", "ps": "Pashto", "sd": "Sindhi", "tr": "Turkish", "es": "Spanish", "fr": "French",
              "de": "German", "it": "Italian", "pt": "Portuguese", "ru": "Russian", "zh": "Chinese", "ja": "Japanese",
              "ko": "Korean", "id": "Indonesian", "ms": "Malay", "ta": "Tamil", "te": "Telugu", "nl": "Dutch",
              "pl": "Polish", "uk": "Ukrainian", "vi": "Vietnamese", "th": "Thai", "sw": "Swahili"}


def lang_name(code: str | None) -> str | None:
    return LANG_NAMES.get((code or "").lower()[:2], code) if code else None


os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")   # Windows without developer mode: harmless, just noisy
_whisper = None
stt_status = {"state": "idle", "error": "", "device": ""}      # idle | loading | ready | error


_last_use = [0.0]


def _idle_unloader(cfg: Config) -> None:
    """Free the speech model's RAM when the mic has been idle for a while (RAM is the scarce resource next to Ollama)."""
    global _whisper
    while True:
        time.sleep(60)
        if _whisper is not None and time.time() - _last_use[0] > cfg.voice.unload_after_s:
            _whisper = None
            stt_status.update(state="idle")


def _add_cuda_dlls() -> None:
    """pip's nvidia-cublas-cu12 / nvidia-cudnn-cu12 put their DLLs in site-packages/nvidia/*/bin: make Windows find them."""
    if os.name != "nt":
        return
    import importlib.util as u
    spec = u.find_spec("nvidia")
    for base in (list(spec.submodule_search_locations) if spec and spec.submodule_search_locations else []):
        for sub in Path(base).glob("*/bin"):
            try:
                os.add_dll_directory(str(sub))
                os.environ["PATH"] = str(sub) + os.pathsep + os.environ.get("PATH", "")
            except OSError:
                pass


_load_lock = threading.Lock()
_unloader_started = [False]


def _load(cfg: Config):
    """One speech model per process, loaded once: concurrent callers (UI preload, overlay preload, first request) wait for the same load."""
    with _load_lock:
        return _load_locked(cfg)


def _load_locked(cfg: Config):
    global _whisper
    from faster_whisper import WhisperModel
    _last_use[0] = time.time()
    if _whisper is None:
        v = cfg.voice
        threads = max(2, (os.cpu_count() or 4) - 2)
        m = None
        if v.stt_device in ("auto", "cuda"):
            _add_cuda_dlls()
            try:                                                   # GPU: validate with a real (silent) decode, cuBLAS/cuDNN errors only show then
                import numpy as np
                m = WhisperModel(v.stt_model, device="cuda", compute_type="int8_float16")
                list(m.transcribe(np.zeros(16000, dtype="float32"), beam_size=1)[0])
                stt_status["device"] = f"GPU ({v.stt_model})"
            except Exception as e:
                m = None
                stt_status["device"] = f"CPU ({v.stt_cpu_model}); GPU unavailable: {type(e).__name__}"
        if m is None:
            cpu_model = v.stt_cpu_model if v.stt_device == "auto" else v.stt_model
            kw = dict(device="cpu", compute_type=v.stt_compute, cpu_threads=threads)
            try:
                m = WhisperModel(cpu_model, **kw)
            except Exception:                                      # offline / old faster-whisper: use a model that is surely cached
                m = WhisperModel("small", **kw)
            if v.stt_device != "auto":
                stt_status["device"] = f"CPU ({cpu_model})"
        _whisper = m
        if not _unloader_started[0]:
            _unloader_started[0] = True
            threading.Thread(target=_idle_unloader, args=(cfg,), daemon=True).start()
    return _whisper


def preload(cfg: Config) -> None:
    """Load (and on first run download) the speech model in the background so the first mic click isn't a long hang."""
    if stt_status["state"] in ("loading", "ready") and _whisper is not None or stt_status["state"] == "loading":
        return                                                  # already loading/loaded in this process
    def run():
        stt_status.update(state="loading", error="")
        try:
            _load(cfg)
            stt_status.update(state="ready")
        except Exception as e:
            stt_status.update(state="error", error=f"{type(e).__name__}: {e}")
    threading.Thread(target=run, daemon=True).start()


def transcribe_full(cfg: Config, path: str | Path, language: str | None = None, keep_unclear: bool = False) -> dict:
    """Speech to text in ANY language (Whisper auto-detects). Returns text, segments, language, probability.
    keep_unclear=True (video captions): never drop real but unclear speech (noisy voice, shouting over gunfire): keep it, marked
    with "(?)", so the subtitles still show it; only known silence hallucinations are removed. Mic commands stay strict."""
    global _whisper
    if cfg.voice.stt != "local":                           # Gemini connected: more accurate (mixed Urdu/Hindi/English)
        from . import providers
        try:
            prov = providers.get(cfg)
            r = prov.transcribe(path, language or cfg.voice.language, keep_unclear) if prov and prov.can("stt") else None
            if r is not None:
                return r
        except Exception:
            if cfg.voice.stt == "cloud":
                raise
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        _need("faster-whisper", "voice")
    v = cfg.voice

    def run(lang: str | None):
        return _load(cfg).transcribe(
            str(path), language=lang, beam_size=v.stt_beam, best_of=v.stt_beam, temperature=0.0,
            vad_filter=True, vad_parameters={"min_speech_duration_ms": 300, "min_silence_duration_ms": 500, "speech_pad_ms": 200, "threshold": 0.5},
            condition_on_previous_text=False,          # avoids repeated-phrase hallucination loops
            no_speech_threshold=0.5, log_prob_threshold=-0.8, compression_ratio_threshold=2.2)
    segs, info = run(language or v.language)
    allowed = [a for a in (v.allowed_languages or []) if a]
    if not (language or v.language) and allowed and info.language not in allowed:
        # Real run: short Urdu speech came back as Danish ("Nej, men jeg ..."). Re-do it in the user's most likely language.
        probs = dict(getattr(info, "all_language_probs", None) or [])
        best = max(allowed, key=lambda a: probs.get(a, 0.0))
        segs, info = run(best)
    out = [{"start": s.start, "end": s.end, "text": s.text.strip(), "nsp": float(getattr(s, "no_speech_prob", 0) or 0),
            "lp": float(getattr(s, "avg_logprob", 0) or 0)} for s in segs]
    if keep_unclear:
        kept = []
        for s in out:
            t = re.sub(r"[^\w ]", "", s["text"].lower()).strip()
            if not t or (t in HALLUCINATIONS[:6]) or (s.get("nsp", 0) > 0.85 and s.get("lp", 0) < -1.0):
                continue
            if not keep_segment(s):
                s["text"], s["unclear"] = s["text"] + " (?)", True
            kept.append(s)
        out = kept
    else:
        out = [s for s in out if keep_segment(s)]
    text = " ".join(s["text"] for s in out).strip()
    lang, prob = info.language, round(float(info.language_probability), 2)
    if not (language or cfg.voice.language):
        lang = fix_language(text, lang, prob)
        if prob < v.min_confidence and len(text.split()) < 4:   # short + unsure language = noise, not a command
            text, out = "", []
    return {"text": text, "segments": out, "language": lang, "probability": prob}


# Whisper invents these on silence / music / video audio
HALLUCINATIONS = ("thanks for watching", "thank you for watching", "subscribe", "like and subscribe", "please subscribe", "subtitles by",
                  "amara.org", "you", "thank you", "thanks", "bye", "okay", "ok", "uh", "hmm", "mm", "the end",
                  "\u0634\u0643\u0631\u0627", "\u0927\u0928\u094d\u092f\u0935\u093e\u0926")


def keep_segment(s: dict) -> bool:
    t = re.sub(r"[^\w ]", "", s["text"].lower()).strip()
    if not t:
        return False
    if s.get("nsp", 0) > 0.6 and s.get("lp", 0) < -0.5:       # the model itself says "this is not speech"
        return False
    if s.get("lp", 0) < -1.4:                                  # very unsure
        return False
    return t not in HALLUCINATIONS


NON_LATIN = {"ur", "hi", "bn", "ar", "fa", "ps", "pa", "ru", "uk", "zh", "ja", "ko", "th", "ta", "te", "mr", "gu", "ne", "he", "el", "sd"}


def fix_language(text: str, lang: str, prob: float) -> str:
    """Whisper sometimes tags clear English as Bengali/Urdu/etc. If the words are Latin letters but the tag is a non-Latin
    language (or it was a low-confidence guess), trust the words."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return lang
    latin = sum(c.isascii() for c in letters) / len(letters)
    if latin > 0.9 and (lang in NON_LATIN or prob < 0.5):
        return "en"
    return lang


def transcribe(cfg: Config, path: str | Path, keep_unclear: bool = False) -> tuple[str, list[dict]]:
    r = transcribe_full(cfg, path, keep_unclear=keep_unclear)
    return r["text"], r["segments"]


def to_speakable(text: str, max_chars: int = 600) -> str:
    """What gets read aloud: no markdown, code, tables or URLs; cut at a sentence boundary."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"^\s*\|.*\|\s*$", "", t, flags=re.M)                 # table rows
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*[-*\u2022]\s+", "", t, flags=re.M)
    t = re.sub(r"[*_~>]+", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= max_chars:
        return t
    cut = t[:max_chars]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "), cut.rfind("\u06d4"), cut.rfind("\u0964"))
    return (cut[:end + 1] if end > max_chars * 0.4 else cut.rsplit(" ", 1)[0]).strip()


def voice_available(lang: str | None) -> bool:
    """Best effort: does an installed system voice (pyttsx3/SAPI) mention this language?"""
    if not lang or lang.lower().startswith("en"):
        return True
    try:
        import pyttsx3
        name = (lang_name(lang) or lang).lower()
        for v in pyttsx3.init().getProperty("voices"):
            if name in (v.name or "").lower() or lang.lower() in str(getattr(v, "languages", "")).lower():
                return True
    except Exception:
        return False
    return False


def record(cfg: Config, *, wait_s: float = 8.0) -> Path | None:
    """Record until the speaker stops. Returns a wav path, or None if nothing was said."""
    try:
        import numpy as np
        import sounddevice as sd
    except ImportError:
        _need("sounddevice/numpy", "voice")
    sr, block = 16000, 1600  # 0.1 s blocks
    frames, preroll = [], []
    started, silent, elapsed = False, 0.0, 0.0
    with sd.InputStream(samplerate=sr, channels=1, dtype="float32", blocksize=block) as stream:
        noise = max(float(np.sqrt(np.mean(stream.read(block * 3)[0] ** 2))), 0.003)
        thr = min(max(noise * 3.0, 0.01), 0.05)   # capped: starting to talk right away must not raise the bar
        while elapsed < cfg.voice.max_record_s:
            data, _ = stream.read(block)
            elapsed += 0.1
            loud = float(np.sqrt(np.mean(data ** 2))) > thr
            if loud:
                if not started:
                    frames.extend(preroll)
                started, silent = True, 0.0
            elif started:
                silent += 0.1
            if started:
                frames.append(data.copy())
                if silent >= cfg.voice.silence_s:
                    break
            else:
                preroll = (preroll + [data.copy()])[-3:]
                if elapsed >= wait_s:
                    return None
    audio = (np.concatenate(frames)[:, 0] * 32767).astype("int16")
    out_dir = cfg.resolve(cfg.paths.workspace) / "_voice"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"in_{int(time.time())}.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(audio.tobytes())
    return path


def tts_file(cfg: Config, text: str, out: str | Path) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if cfg.voice.tts_backend == "piper":
        import subprocess
        if not cfg.voice.piper_model:
            raise RuntimeError("voice.piper_model is not set in config.yaml")
        subprocess.run(["piper", "--model", cfg.voice.piper_model, "--output_file", str(out)],
                       input=text, text=True, encoding="utf-8", check=True, timeout=300)   # Urdu/Hindi: cp1252 cannot encode them
        return out
    try:
        import pyttsx3
    except ImportError:
        _need("pyttsx3", "voice")
    eng = pyttsx3.init()
    eng.save_to_file(text, str(out))
    eng.runAndWait()
    return out


def _log_say(cfg: Config, msg: str) -> None:
    try:
        d = cfg.root / "data"; d.mkdir(exist_ok=True)
        with (d / "say.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    except Exception:
        pass


def _speak_sapi(text: str, rate_wpm: int = 175) -> None:
    """Windows built-in voices through PowerShell: needs no pip package, so it works when pyttsx3 doesn't."""
    import base64, subprocess
    rate = max(-10, min(10, round((rate_wpm - 175) / 15)))
    script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              f"$s.Rate = {rate}; $s.Volume = 100; $t = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{base64.b64encode(text.encode()).decode()}')); $s.Speak($t)")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True, timeout=90,
                   creationflags=0x08000000 if os.name == "nt" else 0)


def _speak_kokoro(cfg: Config, text: str) -> None:
    """Neural offline TTS (kokoro-onnx, ~80M params, real-time on CPU). Needs `pip install kokoro-onnx sounddevice` and the two
    model files (kokoro-v1.0.onnx, voices-v1.0.bin) in data/models/. English voice; other languages fall through to system voices."""
    from . import _kokoro_cache
    k, sr = _kokoro_cache.get(cfg)
    import sounddevice as sd
    samples, rate = k.create(text, voice=cfg.voice.kokoro_voice, speed=cfg.voice.tts_rate / 175, lang="en-us")
    sd.play(samples, rate)
    sd.wait()


def speak(cfg: Config, text: str) -> None:
    """Read text aloud. Tries Piper (if configured), then pyttsx3, then Windows SAPI via PowerShell. Errors go to data/say.log."""
    text = to_speakable(text, cfg.voice.speak_max_chars) or text[: cfg.voice.speak_max_chars]
    errors = []
    if cfg.voice.tts_backend == "piper" and cfg.voice.piper_model:
        try:
            import tempfile
            p = tts_file(cfg, text, Path(tempfile.gettempdir()) / "wb_say.wav")
            import winsound
            winsound.PlaySound(str(p), winsound.SND_FILENAME)
            return
        except Exception as e:
            errors.append(f"piper: {type(e).__name__}: {e}")
    if cfg.voice.tts_backend in ("kokoro", "auto"):
        try:
            _speak_kokoro(cfg, text)
            return
        except Exception as e:
            errors.append(f"kokoro: {type(e).__name__}: {e}")
    try:
        import pyttsx3
        eng = pyttsx3.init()
        eng.setProperty("rate", cfg.voice.tts_rate)
        eng.say(text)
        eng.runAndWait()
        return
    except Exception as e:
        errors.append(f"pyttsx3: {type(e).__name__}: {e}")
    try:
        _speak_sapi(text, cfg.voice.tts_rate)
        _log_say(cfg, "pyttsx3 failed, SAPI used: " + "; ".join(errors))
        return
    except Exception as e:
        errors.append(f"sapi: {type(e).__name__}: {e}")
    _log_say(cfg, "ALL TTS FAILED: " + "; ".join(errors))
    raise RuntimeError("; ".join(errors))
