"""AI video tools: download from a URL (yt-dlp), dub into another language (transcribe -> translate -> natural neural voice timed
to each line), and put the user's picture/face-cam on the video as a commentary overlay. All local; ffmpeg via argument lists.

Speed: Kokoro speaks ~4x faster than real time on CPU, translation is one model call per ~25 lines, ffmpeg copies the video
stream when it does not need re-encoding. Big models are only used for the translation/script step."""
from __future__ import annotations
import json
import re
import subprocess
import sys
import wave
from pathlib import Path
from .base import register, Ctx
from .media import _run, _in, _out, _enc
from .. import runtime
from .. import voice as voice_mod      # (dub_video has a parameter called `voice`)

# Kokoro language + voices (female, male). Urdu: Kokoro has no Urdu, so Urdu is written in Devanagari and spoken with the Hindi
# voice (spoken Urdu and Hindi sound the same; the viewer only hears it).
DUB_LANGS = {"en": ("en-us", "af_heart", "am_michael"), "hi": ("hi", "hf_alpha", "hm_omega"), "ur": ("hi", "hf_alpha", "hm_omega"),
             "es": ("es", "ef_dora", "em_alex"), "fr": ("fr-fr", "ff_siwis", "ff_siwis"), "it": ("it", "if_sara", "im_nicola"),
             "pt": ("pt-br", "pf_dora", "pm_alex"), "ja": ("ja", "jf_alpha", "jm_kumo"), "zh": ("cmn", "zf_xiaobei", "zm_yunxi")}
LANG_NAMES = {"en": "English", "hi": "Hindi", "ur": "Urdu", "es": "Spanish", "fr": "French", "it": "Italian", "pt": "Portuguese",
              "ja": "Japanese", "zh": "Mandarin Chinese"}

DUB_SYSTEM = """You are a professional dubbing script writer. Rewrite each numbered line in {lang} so a voice actor can SPEAK it in the
same time as the original: natural, everyday spoken {lang} (how people really talk, contractions, short words), same meaning,
names and numbers unchanged, no stage directions, no translator notes. Keep EVERY point of the line (compress the wording, never
drop content). Each line has "seconds": keep it speakable in that time (about {wps} words per second). {script}
{guide}Return JSON only: {{"lines": [{{"i": <number>, "text": "<dubbed line>"}}, ...]}} with every i."""


def _lang(code: str) -> str:
    c = (code or "").strip().lower()[:2]
    for k, n in LANG_NAMES.items():
        if c == k or (code or "").strip().lower() == n.lower():
            return k
    raise ValueError(f"dubbing languages: {', '.join(f'{k} ({n})' for k, n in LANG_NAMES.items())}")


def _duration(ctx: Ctx, rel: str) -> float:
    out = _run(ctx, ["-v", "error", "-show_entries", "format=duration", "-of", "json", rel], tool="ffprobe")
    return float(json.loads(out)["format"]["duration"])


def _width(ctx: Ctx, rel: str) -> int:
    out = _run(ctx, ["-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width", "-of", "json", rel], tool="ffprobe")
    return int(json.loads(out)["streams"][0]["width"])


# ------------------------------------------------------------------ download
def _yt_dlp():
    from ..deps import ensure
    return ensure("yt_dlp")


@register("video_download", "Download a video (or only its audio) from a URL: YouTube, Instagram, TikTok, X, Facebook and ~1000 other sites. "
          "Saves into downloads/ in the workspace and returns the path, title and length. max_height caps the quality (default 1080).",
          {"url": {"type": "string"}, "audio_only": {"type": "boolean"}, "max_height": {"type": "integer"}}, ("url",))
def video_download(ctx: Ctx, url: str, audio_only: bool = False, max_height: int = 1080) -> str:
    if not re.match(r"^https?://", url or ""):
        raise ValueError("give a full http(s) link to the video")
    yd = _yt_dlp()
    d = ctx.safe_path("downloads")
    d.mkdir(parents=True, exist_ok=True)
    h = max(240, min(int(max_height or 1080), 2160))
    opts = {"outtmpl": str(d / "%(title).70s [%(id)s].%(ext)s"), "restrictfilenames": True, "noplaylist": True, "quiet": True,
            "no_warnings": True, "noprogress": True, "windowsfilenames": True,
            "format": "bestaudio/best" if audio_only else f"bv*[height<={h}]+ba/b[height<={h}]/b",
            "merge_output_format": "mp4"}
    if audio_only:
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}]
    with yd.YoutubeDL(opts) as y:
        info = y.extract_info(url, download=True)
        path = Path(info.get("requested_downloads", [{}])[0].get("filepath") or y.prepare_filename(info))
    if audio_only:
        path = path.with_suffix(".m4a")
    if not path.exists():                                     # merged output may have a different extension
        hits = sorted(d.glob(f"*[[]{info.get('id', '')}[]]*"), key=lambda p: p.stat().st_mtime)
        if not hits:
            raise RuntimeError("download finished but the file was not found")
        path = hits[-1]
    ctx.outputs.append(ctx.rel(path))
    return f"downloaded {ctx.rel(path)} | title: {info.get('title', '')} | length: {int(info.get('duration') or 0)} s"


# ------------------------------------------------------------------ dubbing
def writer_model(ctx: Ctx) -> str | None:
    """Dubbing quality depends on the writer: the small default model shortens lines and drops points. Use the big model
    (models.main) when it is installed; a one-off model swap costs seconds, a bad dub costs the video."""
    try:
        name = ctx.cfg.models.main.name
        return name if name in ctx.llm.installed() else None
    except Exception:
        return None


def translate_lines(ctx: Ctx, segs: list[dict], lang: str, guide: str = "", script: str = "") -> list[str]:
    """One model call per 25 lines; any line the model drops keeps a safe fallback (the original text)."""
    out = [s["text"] for s in segs]
    model = writer_model(ctx)
    name = LANG_NAMES[lang]
    script_rule = {"ur": "SCRIPT: write ONLY in Devanagari letters (a Hindi voice reads it aloud), with natural Urdu words. Never Roman/Latin letters.",
                   "hi": "SCRIPT: write ONLY in Devanagari letters. Never Roman/Latin letters."}.get(lang, script)
    system = DUB_SYSTEM.format(lang=name, wps=2.8, script=script_rule,
                               guide=f"Direction from the user (follow it): {guide.strip()}\n" if guide.strip() else "")
    for a in range(0, len(segs), 25):
        part = [{"i": i, "seconds": round(segs[i]["end"] - segs[i]["start"], 1), "text": segs[i]["text"]}
                for i in range(a, min(a + 25, len(segs)))]
        raw = ctx.llm.chat(json.dumps(part, ensure_ascii=False), system=system, model=model, think=False, json_mode=True)
        m = re.search(r"\{.*\}", raw or "", re.S)
        try:
            for row in json.loads(m.group(0)).get("lines", []) if m else []:
                i = int(row.get("i", -1))
                if a <= i < a + 25 and str(row.get("text", "")).strip():
                    out[i] = str(row["text"]).strip()
        except (ValueError, json.JSONDecodeError):
            continue
    if lang in ("ur", "hi"):
        out = _to_devanagari(ctx, out)
    return out


DEVA = re.compile(r"[ऀ-ॿ]")


def _to_devanagari(ctx: Ctx, lines: list[str]) -> list[str]:
    """Small models often answer in Roman Urdu ('aaj main batata hoon') even when told otherwise; the Hindi voice would then
    mispronounce it. Transliterate those lines in one extra call (sound unchanged, only the letters)."""
    other = re.compile(r"[A-Za-z؀-ۿ]")              # Roman letters or Urdu (Arabic) script: the Hindi voice cannot read either
    bad = [i for i, t in enumerate(lines) if len(DEVA.findall(t)) < 3 * len(other.findall(t))]
    if not bad:
        return lines
    out = list(lines)
    rows = [{"i": i, "text": lines[i]} for i in bad]
    raw = ctx.llm.chat(json.dumps(rows, ensure_ascii=False), think=False, json_mode=True,
                       system="Transliterate each line into Devanagari letters exactly as it is pronounced (Roman letters or Urdu/Arabic script "
                              "-> Devanagari). Do not translate or change words. Return JSON only: {\"lines\": [{\"i\": n, \"text\": \"...\"}]}")
    m = re.search(r"\{.*\}", raw or "", re.S)
    try:
        for row in json.loads(m.group(0)).get("lines", []) if m else []:
            i, t = int(row.get("i", -1)), str(row.get("text", "")).strip()
            if i in bad and DEVA.search(t):
                out[i] = t
    except (ValueError, json.JSONDecodeError):
        pass
    return out


def _speak_line(k, text: str, voice_name: str, lang_code: str, slot: float):
    """Neural voice for one line, sped up (max 1.6x) only when it would overrun its time slot."""
    samples, sr = k.create(text, voice=voice_name, lang=lang_code, speed=1.0)
    dur = len(samples) / sr
    if slot > 0.3 and dur > slot * 1.05:
        samples, sr = k.create(text, voice=voice_name, lang=lang_code, speed=min(1.6, dur / slot))
    return samples, sr


def build_track(pieces: list[tuple[float, "object"]], sr: int, total: float):
    """Place each line at its start time; a line that would overlap the previous one starts right after it."""
    import numpy as np
    track = np.zeros(int((total + 2) * sr), dtype=np.float32)
    cursor = 0
    for start, s in pieces:
        i = max(int(start * sr), cursor)
        j = min(i + len(s), len(track))
        track[i:j] += s[: j - i]
        cursor = j + int(0.05 * sr)
    return np.clip(track[: int(total * sr)], -1, 1)


def _write_wav(path: Path, samples, sr: int) -> None:
    import numpy as np
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.asarray(samples) * 32767).astype("<i2").tobytes())


@register("dub_video", "AI-dub a video into another language with a natural neural voice timed to the original speech: transcribe, "
          "rewrite every line as natural spoken target language, speak it, mix it over the video. language: en, hi, ur, es, fr, it, pt, ja, zh. "
          "voice: female|male. original_volume 0-1 (default 0.12 keeps music/ambience under the dub; 0 removes the original sound). "
          "guide: the user's direction for tone/style (e.g. 'energetic YouTuber, Pakistani audience'). Also writes the dubbed .srt.",
          {"input": {"type": "string"}, "language": {"type": "string"}, "output": {"type": "string"}, "voice": {"type": "string"},
           "original_volume": {"type": "number"}, "guide": {"type": "string"}}, ("input", "language", "output"))
def dub_video(ctx: Ctx, input: str, language: str, output: str, voice: str = "female", original_volume: float = 0.12,
              guide: str = "") -> str:
    from .media import segments_to_srt
    from .. import _kokoro_cache
    lang = _lang(language)
    src = _in(ctx, input)
    _, segs = voice_mod.transcribe(ctx.cfg, ctx.safe_path(input))
    segs = [s for s in segs if s.get("text", "").strip()]
    if not segs:
        raise RuntimeError("no speech found in the video, nothing to dub")
    lines = translate_lines(ctx, segs, lang, guide)
    try:
        k, _ = _kokoro_cache.get(ctx.cfg)
    except Exception as e:
        raise RuntimeError(f"the neural voice (Kokoro) is not installed: run `wb setup --kokoro` ({e})") from None
    code, female, male = DUB_LANGS[lang]
    vname = male if str(voice).lower().startswith(("m", "male")) else female
    pieces, sr = [], 24000
    for s, text in zip(segs, lines):
        samples, sr = _speak_line(k, text, vname, code, s["end"] - s["start"])
        pieces.append((s["start"], samples))
    total = _duration(ctx, src)
    o = Path(_out(ctx, output))
    wav = ctx.safe_path(str(o.with_suffix(".dub.wav")))
    _write_wav(wav, build_track(pieces, sr, total), sr)
    ctx.safe_path(str(o.with_suffix(".srt"))).write_text(
        segments_to_srt([{**s, "text": t} for s, t in zip(segs, lines)]), encoding="utf-8")
    vol = max(0.0, min(float(original_volume), 1.0))
    if vol > 0:
        fc = f"[0:a]volume={vol}[a0];[1:a]volume=1.0[a1];[a0][a1]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]"
        maps = ["-filter_complex", fc, "-map", "0:v", "-map", "[a]"]
    else:
        maps = ["-map", "0:v", "-map", "1:a"]
    _run(ctx, ["-y", "-i", src, "-i", ctx.rel(wav), *maps, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(o)])
    return (f"wrote {o} ({len(segs)} lines dubbed into {LANG_NAMES[lang]}, voice {vname}); captions {o.with_suffix('.srt')}; "
            f"voice track {ctx.rel(wav)}")



# ------------------------------------------------------------------ commentary overlay (picture / face-cam)
POSITIONS = {"bottom-right": ("W-w-{m}", "H-h-{m}"), "bottom-left": ("{m}", "H-h-{m}"), "top-right": ("W-w-{m}", "{m}"),
             "top-left": ("{m}", "{m}"), "center": ("(W-w)/2", "(H-h)/2"), "middle-right": ("W-w-{m}", "(H-h)/2"),
             "middle-left": ("{m}", "(H-h)/2")}


def speech_spans(ctx: Ctx, rel: str, min_gap: float = 0.35, limit: int = 60) -> list[tuple[float, float]]:
    """Where someone is talking (loudness above the clip's own level), merged into spans: drives the 'talking' bubble."""
    import numpy as np
    from .highlights import _pipe
    try:
        pcm = np.frombuffer(_pipe(["ffmpeg", "-v", "error", "-i", str(ctx.safe_path(rel)), "-vn", "-ac", "1", "-ar", "8000",
                                   "-f", "s16le", "-"]), np.int16).astype(np.float32) / 32768
    except RuntimeError:
        return []
    n = 800                                                  # 0.1 s
    if len(pcm) < n:
        return []
    rms = np.sqrt((pcm[: len(pcm) // n * n].reshape(-1, n) ** 2).mean(axis=1))
    on = rms > max(0.02, float(np.percentile(rms, 60)))
    spans, s0 = [], None
    for i, v in enumerate(on):
        t = i * 0.1
        if v and s0 is None:
            s0 = t
        elif not v and s0 is not None:
            if spans and s0 - spans[-1][1] < min_gap:
                spans[-1] = (spans[-1][0], t)
            else:
                spans.append((s0, t))
            s0 = None
    if s0 is not None:
        spans.append((s0, len(on) * 0.1))
    return [(round(a, 2), round(b, 2)) for a, b in spans if b - a >= 0.2][:limit]


@register("overlay_picture", "Put the user's photo (or a face-cam clip) on a video as a commentary bubble. picture: empty = the user's "
          "own face from the gallery (gallery/me). animate: 'talk' = the bubble bobs while someone speaks (use with a voice-over: "
          "talk_audio = that narration/dub audio, else the video's own sound), 'pop' = pops in, 'none'. position: bottom-right, "
          "bottom-left, top-right, top-left, middle-right, middle-left, center. size: fraction of the width (default 0.28). shape: "
          "circle|square. start/end (seconds) limit when it shows. Save finished videos in exports/.",
          {"input": {"type": "string"}, "output": {"type": "string"}, "picture": {"type": "string"}, "position": {"type": "string"},
           "size": {"type": "number"}, "shape": {"type": "string"}, "animate": {"type": "string"}, "talk_audio": {"type": "string"},
           "start": {"type": "number"}, "end": {"type": "number"}}, ("input", "output"))
def overlay_picture(ctx: Ctx, input: str, output: str, picture: str = "", position: str = "bottom-right", size: float = 0.28,
                    shape: str = "circle", animate: str = "talk", talk_audio: str = "", start: float | None = None,
                    end: float | None = None) -> str:
    from .gallery import default_face
    pic_raw = (picture or "").strip().strip("/")
    if pic_raw.lower() in ("", "me", "my photo", "my face", "gallery", "gallery/me"):
        pic_raw = ""
    elif ctx.safe_path(pic_raw).is_dir():                    # a folder (e.g. gallery/me or gallery/ali): its default face
        who = Path(pic_raw).name if Path(pic_raw).parent.name == "gallery" else "me"
        pic_raw = default_face(ctx.workspace, who) or ""
    if not pic_raw:
        pic_raw = default_face(ctx.workspace) or ""
        if not pic_raw:
            raise ValueError("no picture given and the gallery has no photo of the user yet: ask them to add one (gallery_add)")
    src, pic = _in(ctx, input), _in(ctx, pic_raw)
    o = _out(ctx, output)
    w = _width(ctx, src)
    if start is not None or end is not None:                 # times from the ORIGINAL long video make no sense on a 15 s short
        dur = _duration(ctx, src)
        if (start is not None and float(start) >= dur) or (end is not None and float(end) > dur + 0.5):
            start = end = None
    sz = max(64, int(w * max(0.08, min(float(size or 0.28), 0.6))) // 2 * 2)
    m = max(12, w // 40)
    px, py = (v.format(m=m) for v in POSITIONS.get((position or "bottom-right").lower(), POSITIONS["bottom-right"]))
    still = Path(pic).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp")
    r = sz / 2
    circle = (shape or "circle").lower().startswith("c")
    ring = 6
    if circle:      # face disc + a white ring around it
        shape_f = (f",format=rgba,geq=r='if(lte(hypot(X-{r},Y-{r}),{r - ring}),r(X,Y),255)':g='if(lte(hypot(X-{r},Y-{r}),{r - ring}),g(X,Y),255)'"
                   f":b='if(lte(hypot(X-{r},Y-{r}),{r - ring}),b(X,Y),255)':a='if(lte(hypot(X-{r},Y-{r}),{r - 1}),255,0)'")
    else:
        shape_f = ""
    anim = (animate or "none").lower()
    yexpr = py
    note = ""
    if anim == "talk":
        spans = speech_spans(ctx, talk_audio or src)
        if spans:
            on = "+".join(f"between(t,{a},{b})" for a, b in spans)
            yexpr = f"{py}-{max(4, sz // 18)}*abs(sin(t*9))*gt({on},0)"
            note = f", talking on {len(spans)} speech parts"
    elif anim == "pop":
        t0 = float(start) if start is not None else 0.0
        yexpr = f"{py}+{sz}*max(0,1-(t-{t0})/0.35)"
    enable = f":enable='between(t,{float(start)},{float(end)})'" if start is not None and end is not None else ""
    fc = (f"[1:v]scale={sz}:{sz}:force_original_aspect_ratio=increase,crop={sz}:{sz}{shape_f}[pip];"
          f"[0:v][pip]overlay=x='{px}':y='{yexpr}':shortest=1:eval=frame{enable}[v]")
    inputs = ["-loop", "1", "-i", pic] if still else ["-stream_loop", "-1", "-i", pic]
    _run(ctx, ["-y", "-i", src, *inputs, "-filter_complex", fc, "-map", "[v]", "-map", "0:a?", *_enc(ctx), "-c:a", "copy", o])
    return f"wrote {o} (picture {Path(pic).name}, {sz}px {'circle' if circle else 'square'}, {position}{note})"


# ------------------------------------------------------------------ the user's own script -> voice on the video
STAMP = re.compile(r"^\s*\[?\s*((?:\d{1,2}:)?\d{1,2}:\d{2}(?:\.\d+)?|\d+(?:\.\d+)?s)\s*\]?\s*[-–:)]?\s*(.*)$")


def _secs(stamp: str) -> float:
    if stamp.endswith("s"):
        return float(stamp[:-1])
    parts = [float(x) for x in stamp.split(":")]
    return parts[-1] + 60 * parts[-2] + (3600 * parts[-3] if len(parts) > 2 else 0)


def parse_script(script: str) -> list[tuple[float | None, str]]:
    """Lines like '[0:12] text' or '1:05 - text' are placed at that time; everything else is split into sentences that
    follow one another."""
    out: list[tuple[float | None, str]] = []
    for line in (script or "").splitlines():
        if not line.strip():
            continue
        m = STAMP.match(line)
        at, text = (_secs(m.group(1)), m.group(2)) if m and m.group(2).strip() else (None, line)
        parts = [p.strip() for p in re.split(r"(?<=[.!?۔।])\s+", text) if p.strip()]
        for k, ptxt in enumerate(parts):
            out.append((at if k == 0 else None, ptxt))
    return out


@register("narrate_script", "Turn the USER'S OWN SCRIPT into a natural neural voice-over and lay it on a video (commentary, explainer, dub "
          "from their script). script: the text itself or a .txt/.md file in the workspace. Lines starting with a time like '[0:12]' or "
          "'1:05 -' are spoken at that moment; other lines follow each other. language: ur, hi, en, es, fr, it, pt, ja, zh (Urdu/Hindi "
          "in any script is fine). voice: male|female. original_volume: 0-1 (default 0.15). fit=true speeds the voice up (max 1.35x) "
          "if the script is longer than the video.",
          {"video": {"type": "string"}, "script": {"type": "string"}, "output": {"type": "string"}, "language": {"type": "string"},
           "voice": {"type": "string"}, "original_volume": {"type": "number"}, "fit": {"type": "boolean"}},
          ("video", "script", "output"))
def narrate_script(ctx: Ctx, video: str, script: str, output: str, language: str = "ur", voice: str = "male",
                   original_volume: float = 0.15, fit: bool = True) -> str:
    from .. import _kokoro_cache
    lang = _lang(language)
    if re.fullmatch(r"[\w\-./\ ]+\.(txt|md)", (script or "").strip()):
        script = ctx.safe_path(script.strip()).read_text(encoding="utf-8")
    rows = parse_script(script)
    if not rows:
        raise ValueError("the script is empty")
    texts = [t for _, t in rows]
    if lang in ("ur", "hi"):
        texts = _to_devanagari(ctx, texts)                    # Urdu script / Roman Urdu -> Devanagari for the Hindi voice
    src = _in(ctx, video)
    total = _duration(ctx, src)
    try:
        k, _ = _kokoro_cache.get(ctx.cfg)
    except Exception as e:
        raise RuntimeError(f"the neural voice (Kokoro) is not installed: run `wb setup --kokoro` ({e})") from None
    code, female, male = DUB_LANGS[lang]
    vname = male if str(voice).lower().startswith("m") else female

    def render(speed: float):
        pieces, t, sr = [], 0.3, 24000
        for (at, _), text in zip(rows, texts):
            samples, sr = k.create(text, voice=vname, lang=code, speed=speed)
            t = max(t, at) if at is not None else t
            pieces.append((t, samples))
            t += len(samples) / sr + 0.25
        return pieces, sr, t

    speed = 1.0
    pieces, sr, end = render(speed)
    if fit and end > total + 0.2:
        speed = min(1.35, end / total)
        pieces, sr, end = render(speed)
    o = Path(_out(ctx, output))
    wav = ctx.safe_path(str(o.with_suffix(".voice.wav")))
    _write_wav(wav, build_track(pieces, sr, total), sr)
    vol = max(0.0, min(float(original_volume), 1.0))
    maps = (["-filter_complex", f"[0:a]volume={vol}[a0];[a0][1:a]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]", "-map", "0:v", "-map", "[a]"]
            if vol > 0 else ["-map", "0:v", "-map", "1:a"])
    try:
        _run(ctx, ["-y", "-i", src, "-i", ctx.rel(wav), *maps, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(o)])
    except RuntimeError:                                       # the video has no sound track: use the voice alone
        _run(ctx, ["-y", "-i", src, "-i", ctx.rel(wav), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest", str(o)])
    note = f" (voice sped up {speed:.2f}x to fit)" if speed > 1 else ""
    cut = f" WARNING: the script runs {end - total:.0f} s longer than the video; the end was cut." if end > total + 0.5 else ""
    return f"wrote {o}: {len(rows)} lines voiced in {LANG_NAMES[lang]} ({vname}){note}; voice track {ctx.rel(wav)}.{cut}"


# ------------------------------------------------------------------ one-call short (reliable even for small models)
def window(duration: float, start=None, end=None, last_seconds=None, first_seconds=None) -> tuple[float, float]:
    """The time range to keep. 'last 15 s' of a 300 s video = 285..300 (the END), never 15..30."""
    if last_seconds:
        n = min(float(last_seconds), duration)
        return max(0.0, duration - n), duration
    if first_seconds:
        return 0.0, min(float(first_seconds), duration)
    a = float(start) if start not in (None, "") else 0.0
    b = float(end) if end not in (None, "") else duration
    a, b = max(0.0, min(a, duration)), max(0.0, min(b, duration))
    if b <= a:
        raise ValueError(f"end ({b}) must be after start ({a}); the video is {duration:.1f} s long")
    return a, b


def _font() -> str:
    for f in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(f).exists():
            return "'" + f.replace(":", chr(92) + ":") + "'"
    return ""


def effects(dur: float, peak: float | None, vertical: bool) -> tuple[list[str], list[str]]:
    """'punchy' style: slow push-in, zoom punch + flash on the peak second, fade in/out, progress bar. Pure ffmpeg expressions
    (commas inside the quoted expressions need no escaping)."""
    D = max(dur, 0.5)
    P = peak if peak is not None else D / 2
    W, H = (1080, 1920) if vertical else (1920, 1080)
    zoom = f"0.05*t/{D:.3f}+0.12*exp(-pow((t-{P:.3f})*5,2))"
    vf = [f"scale=w='trunc({W}*(1+{zoom})/2)*2':h=-2:eval=frame", f"crop={W}:{H}",
          f"eq=brightness='0.30*exp(-pow((t-{P:.3f})*9,2))':eval=frame",
          f"drawbox=x=0:y=ih-12:w='iw*t/{D:.3f}':h=12:color=yellow@0.9:t=fill",
          "fade=t=in:st=0:d=0.3", f"fade=t=out:st={max(0.0, D - 0.4):.3f}:d=0.4"]
    af = ["afade=t=in:d=0.3", f"afade=t=out:st={max(0.0, D - 0.4):.3f}:d=0.4", "loudnorm=I=-14:TP=-1.5:LRA=11"]   # YouTube loudness (-14 LUFS)
    return vf, af


@register("make_short", "ONE CALL for a finished Short/Reel, saved in exports/. auto=true FINDS THE BEST moment itself (motion + sound "
          "over the whole video + the vision model looks at the candidates): use it when the user did not give exact times. Or pick the "
          "part with last_seconds (the END: 'last 15 sec' -> last_seconds=15), first_seconds, or start/end (+ peak from find_highlights). "
          "Crops 9:16 1080x1920, burns big captions, an animated title; style='punchy' (default) adds a slow push-in, a zoom punch + "
          "flash on the peak, fades and a progress bar ('clean' = none). seconds = length for auto (default 15). face=true adds the "
          "user's own photo (gallery/me) as a talking commentary bubble in the same call: use it whenever they mention their photo/face.",
          {"input": {"type": "string"}, "output": {"type": "string"}, "auto": {"type": "boolean"}, "seconds": {"type": "number"},
           "last_seconds": {"type": "number"}, "first_seconds": {"type": "number"}, "start": {"type": "number"}, "end": {"type": "number"},
           "peak": {"type": "number"}, "vertical": {"type": "boolean"}, "captions": {"type": "boolean"}, "title": {"type": "string"},
           "style": {"type": "string"}, "face": {"type": "boolean"}}, ("input",))
def make_short(ctx: Ctx, input: str, output: str = "", auto: bool = False, seconds: float = 15, last_seconds: float | None = None,
               first_seconds: float | None = None, start: float | None = None, end: float | None = None, peak: float | None = None,
               vertical: bool = True, captions: bool = True, title: str = "", style: str = "punchy", face: bool = False) -> str:
    from .media import segments_to_srt
    src = _in(ctx, input)
    dur = _duration(ctx, src)
    why = ""
    no_times = not (last_seconds or first_seconds or start not in (None, "") or end not in (None, ""))
    if no_times and dur > max(60.0, float(seconds or 15) * 2):
        auto = True                     # never render a whole long video as a "short" (the 8B model forgot auto and times)
    if auto and no_times:
        from . import highlights
        found = highlights.find(ctx, src, seconds or 15, 3, look=ctx.llm is not None)
        best = found[0]
        start, end, peak = best["start"], best["end"], best["peak"]
        alts = "; ".join(f"{r['start']:.0f}-{r['end']:.0f} s{': ' + r['what'] if r.get('what') else ''}" for r in found[1:3])
        why = f" (auto: best moment{': ' + best['what'] if best.get('what') else ''}{'; other good moments: ' + alts if alts else ''})"
    a, b = window(dur, start, end, last_seconds, first_seconds)
    stem = re.sub("[^0-9A-Za-z_-]+", "_", Path(input).stem)[:40]
    o = _out(ctx, output or f"exports/{stem}_{int(a)}-{int(b)}{'_short' if vertical else ''}.mp4")
    work = ctx.safe_path(f"edits/{Path(o).stem}")
    work.parent.mkdir(parents=True, exist_ok=True)
    cut = work.with_suffix(".cut.mp4")
    vf = "crop='min(iw,ih*9/16)':'min(ih,iw*16/9)',scale=1080:1920,setsar=1" if vertical else "null"
    _run(ctx, ["-y", "-ss", f"{a:.3f}", "-i", src, "-t", f"{b - a:.3f}", "-vf", vf, *_enc(ctx), "-c:a", "aac", "-b:a", "192k", ctx.rel(cut)])
    lines, filters, afilters = 0, [], []
    if (style or "punchy").lower() != "clean":
        pk = (peak - a) if peak is not None and a <= peak <= b else None
        filters, afilters = effects(b - a, pk, vertical)
    if captions:
        try:
            _, segs = voice_mod.transcribe(ctx.cfg, cut, keep_unclear=True)   # bad voice is kept in the subtitles, never cut
            segs = [x for x in segs if x.get("text", "").strip()]
        except Exception:
            segs = []
        if segs:
            srt = work.with_suffix(".srt")
            srt.write_text(segments_to_srt(segs), encoding="utf-8")
            st = "FontSize=14,Bold=1,Outline=2,Alignment=2,MarginV=120" if vertical else "FontSize=20,Bold=1,Outline=2,Alignment=2,MarginV=40"
            filters.append(f"subtitles={ctx.rel(srt).replace(chr(92), '/')}:force_style='{st}'")
            lines = len(segs)
    if title.strip():
        t = title.strip()[:60]
        tfile = work.with_suffix(".title.txt")             # a file: no escaping of : ' % in the title can break ffmpeg
        tfile.write_text(t, encoding="utf-8")
        font = _font()
        fs = int(min(96 if vertical else 72, 0.92 * (1080 if vertical else 1920) / (0.6 * max(len(t), 1))))
        filters.append(f"drawtext={f'fontfile={font}:' if font else ''}textfile='{ctx.rel(tfile).replace(chr(92), '/')}':fontcolor=white:"
                       f"fontsize={fs}:borderw=6:bordercolor=black:x=(w-text_w)/2:"
                       "y='h*0.08-(1-min(t/0.45,1))*h*0.12':alpha='min(t/0.45,1)'")
    if filters or afilters:
        _run(ctx, ["-y", "-i", ctx.rel(cut), *(["-vf", ",".join(filters)] if filters else []),
                   *(["-af", ",".join(afilters)] if afilters else []), *_enc(ctx), "-c:a", "aac", "-b:a", "192k", o])
    else:
        cut.replace(ctx.safe_path(o))
    face_note = ""
    face = bool(face) and asked(ctx, "face")
    if face:
        plain = work.with_suffix(".noface.mp4")
        ctx.safe_path(o).replace(plain)
        try:
            face_note = ", " + overlay_picture(ctx, ctx.rel(plain), o, animate="talk").split("(", 1)[-1].rstrip(")") + " (your face)"
        except Exception as e:                               # never lose the finished short because of the bubble
            face_note = f", face NOT added ({type(e).__name__}: {str(e)[:120]})"
        finally:
            if not ctx.safe_path(o).exists():
                plain.replace(ctx.safe_path(o))             # the face failed: keep the short without it
    return (f"wrote {o}: seconds {a:.1f}-{b:.1f} of {dur:.1f} ({b - a:.1f} s){why}{', 9:16' if vertical else ''}"
            f"{f', {lines} caption lines' if lines else (', no speech for captions' if captions else '')}"
            f"{', animated title' if title.strip() else ''}{', punchy effects' if (style or 'punchy').lower() != 'clean' else ''}{face_note}")


# ------------------------------------------------------------------ full-length animated edit (no cuts)
def full_effects(dur: float, peaks: list[float], W: int, H: int, grade: bool = True) -> list[str]:
    """Whole-video 'gaming' look: colour grade + sharpen + vignette, a zoom punch and a flash on every peak, fades."""
    D = max(dur, 0.5)
    bumps = "+".join(f"exp(-pow((t-{p:.2f})*4,2))" for p in peaks) or "0"
    flash = "+".join(f"exp(-pow((t-{p:.2f})*9,2))" for p in peaks) or "0"
    vf = []
    if grade:
        vf += ["eq=contrast=1.08:saturation=1.28:gamma=0.97", "unsharp=5:5:0.55:5:5:0.0", "vignette=PI/5"]
    vf += [f"scale=w='trunc({W}*(1+0.11*({bumps}))/2)*2':h=-2:eval=frame", f"crop={W}:{H}",
           f"eq=brightness='0.22*({flash})':eval=frame",
           "fade=t=in:st=0:d=0.6", f"fade=t=out:st={max(0.0, D - 0.8):.3f}:d=0.8"]
    return vf


@register("edit_full", "ONE CALL to edit a WHOLE video beautifully WITHOUT cutting it (the full sequence stays): finds the best action "
          "moments over the whole video and adds a zoom punch + flash on each, a gaming colour grade (contrast, saturation, sharpen, "
          "vignette), an animated intro title, captions (unclear speech kept), fades and YouTube loudness. Use for 'edit this video', "
          "'beautiful/animated edit', 'gaming edit', 'don't cut', 'full video'. vertical=true makes 9:16; face=true adds the user's "
          "talking photo; moments = how many highlight punches (default 8). Saved in exports/.",
          {"input": {"type": "string"}, "output": {"type": "string"}, "title": {"type": "string"}, "vertical": {"type": "boolean"},
           "captions": {"type": "boolean"}, "face": {"type": "boolean"}, "moments": {"type": "integer"}, "grade": {"type": "boolean"}},
          ("input",))
def edit_full(ctx: Ctx, input: str, output: str = "", title: str = "", vertical: bool = False, captions: bool = True,
              face: bool = False, moments: int = 8, grade: bool = True) -> str:
    from .media import segments_to_srt
    from . import highlights
    vertical, face = bool(vertical) and asked(ctx, "vertical"), bool(face) and asked(ctx, "face")
    src = _in(ctx, input)
    dur = _duration(ctx, src)
    try:
        motion, loud = highlights.signals(str(ctx.safe_path(src)))
        peaks = highlights.peak_times(highlights.score(motion, loud), max(1, min(int(moments or 8), 20)),
                                      min_gap_s=max(6.0, dur / 25))
    except Exception:
        peaks = []
    stem = re.sub("[^0-9A-Za-z_-]+", "_", Path(input).stem)[:40]
    o = _out(ctx, output or f"exports/{stem}_edit{'_9x16' if vertical else ''}.mp4")
    work = ctx.safe_path(f"edits/{Path(o).stem}")
    work.parent.mkdir(parents=True, exist_ok=True)
    W, H = (1080, 1920) if vertical else (1920, 1080)
    base = ("crop='min(iw,ih*9/16)':'min(ih,iw*16/9)'," if vertical else "") + f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
    filters = [base] + full_effects(dur, peaks, W, H, grade)
    lines = 0
    if captions:
        try:
            _, segs = voice_mod.transcribe(ctx.cfg, ctx.safe_path(src), keep_unclear=True)
            segs = [x for x in segs if x.get("text", "").strip()]
        except Exception:
            segs = []
        if segs:
            srt = work.with_suffix(".srt")
            srt.write_text(segments_to_srt(segs), encoding="utf-8")
            st = "FontSize=14,Bold=1,Outline=2,Alignment=2,MarginV=120" if vertical else "FontSize=18,Bold=1,Outline=2,Alignment=2,MarginV=36"
            filters.append(f"subtitles={ctx.rel(srt).replace(chr(92), '/')}:force_style='{st}'")
            lines = len(segs)
    if title.strip():
        t = title.strip()[:60]
        tfile = work.with_suffix(".title.txt")
        tfile.write_text(t, encoding="utf-8")
        font = _font()
        fs = int(min(96 if vertical else 84, 0.92 * W / (0.6 * max(len(t), 1))))
        filters.append(f"drawtext={f'fontfile={font}:' if font else ''}textfile='{ctx.rel(tfile).replace(chr(92), '/')}':fontcolor=white:"
                       f"fontsize={fs}:borderw=6:bordercolor=black:x=(w-text_w)/2:"
                       "y='h*0.1-(1-min(t/0.5,1))*h*0.12':alpha='if(lt(t,3),min(t/0.5,1),max(0,1-(t-3)/0.6))'")
    af = ["afade=t=in:d=0.6", f"afade=t=out:st={max(0.0, dur - 0.8):.3f}:d=0.8", "loudnorm=I=-14:TP=-1.5:LRA=11"]
    _run(ctx, ["-y", "-i", src, "-vf", ",".join(filters), "-af", ",".join(af), *_enc(ctx), "-c:a", "aac", "-b:a", "192k", o])
    face_note = ""
    if face:
        plain = work.with_suffix(".noface.mp4")
        ctx.safe_path(o).replace(plain)
        try:
            face_note = ", your talking face"
            overlay_picture(ctx, ctx.rel(plain), o, animate="talk")
        except Exception as e:
            face_note = f", face NOT added ({type(e).__name__}: {str(e)[:100]})"
        finally:
            if not ctx.safe_path(o).exists():
                plain.replace(ctx.safe_path(o))
    when = ", ".join(f"{int(p) // 60}:{int(p) % 60:02d}" for p in peaks) or "none found"
    return (f"wrote {o}: the FULL video {dur:.1f} s kept (no cuts){', 9:16' if vertical else ', 16:9'}, gaming grade" if grade else
            f"wrote {o}: the FULL video {dur:.1f} s kept (no cuts)") + \
        (f", zoom+flash on {len(peaks)} action moments at {when}, {f'{lines} caption lines' if lines else 'no speech for captions'}"
         f"{', animated title' if title.strip() else ''}{face_note}")


VERTICAL_WORDS = re.compile(r"\b(shorts?|reels?|tiktok|9\s*[:x/]\s*16|vertical|portrait|story|stories)\b", re.I)


def asked(ctx: Ctx, option: str) -> bool:
    """Did the USER ask for this option? Real run: the 8B model turned on 9:16 (it cut off the scoreboard) and the face bubble
    for 'edit this video beautifully, don't cut'. With the user's words available, extra options need the user's words."""
    t = getattr(ctx, "task", "") or ""
    if not t:
        return True                                    # called directly (tests, CLI): trust the arguments
    if option == "vertical":
        return bool(VERTICAL_WORDS.search(t))
    if option == "face":
        from ..agents.loop import WANTS_FACE
        return bool(WANTS_FACE.search(t))
    return True
