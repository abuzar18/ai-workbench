"""Video/audio tools. ffmpeg is called with argument lists (never a shell), inside the workspace."""
from __future__ import annotations
import json
import shutil
import subprocess
from pathlib import Path
from .base import register, Ctx
from .. import voice


_NVENC: bool | None = None


def nvenc_ok() -> bool:
    """Can this PC encode H.264 on the NVIDIA GPU? Probed once per process with a 1-frame test (cheap)."""
    global _NVENC
    if _NVENC is None:
        try:
            r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=256x256:duration=0.1", "-frames:v", "1",
                                "-c:v", "h264_nvenc", "-f", "null", "-"], capture_output=True, timeout=30)
            _NVENC = r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            _NVENC = False
    return _NVENC


def _enc(ctx: Ctx) -> list[str]:
    """Video encoder args. 'auto' (default) = NVENC on the GPU when it works (frees the CPU for decoding/filters), else x264."""
    e = ctx.cfg.video.encoder
    if e == "auto":
        e = "h264_nvenc" if nvenc_ok() else "libx264"
    if e == "libx264":
        return ["-c:v", e, "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    if e.endswith("_nvenc"):
        return ["-c:v", e, "-preset", "p5", "-rc", "vbr", "-cq", "23", "-b:v", "10M", "-maxrate", "14M", "-bufsize", "20M", "-pix_fmt", "yuv420p"]
    return ["-c:v", e, "-b:v", "8M"]


def _run(ctx: Ctx, args: list[str], tool: str = "ffmpeg") -> str:
    if not shutil.which(tool):
        raise RuntimeError(f"{tool} not found on PATH")
    r = subprocess.run([tool, *args], cwd=ctx.workspace, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=1800)   # non-English file names in ffmpeg output
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-600:])
    return r.stdout


def _in(ctx: Ctx, rel: str) -> str:
    p = ctx.safe_path(rel)
    if not p.exists():                      # small models often give the right name in the wrong folder (clips/ vs uploads/)
        name = Path(rel).name
        for d in ("uploads", "clips", "downloads", "exports", "edits", "gallery/me", "images"):
            q = ctx.safe_path(f"{d}/{name}")
            if q.exists():
                return ctx.rel(q)
        raise FileNotFoundError(f"{rel} (list_files('uploads') shows what the user added)")
    return ctx.rel(p)


def _out(ctx: Ctx, rel: str) -> str:
    p = ctx.safe_path(rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    ctx.outputs.append(ctx.rel(p))
    return ctx.rel(p)


def _ts(t: float) -> str:
    h, rem = divmod(int(t * 1000), 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def segments_to_srt(segs: list[dict]) -> str:
    return "\n".join(f"{i}\n{_ts(s['start'])} --> {_ts(s['end'])}\n{s['text']}\n" for i, s in enumerate(segs, 1))


@register("video_info", "Duration, resolution and streams of a media file.", {"path": {"type": "string"}}, ("path",))
def video_info(ctx: Ctx, path: str) -> str:
    out = _run(ctx, ["-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,width,height",
                     "-of", "json", _in(ctx, path)], tool="ffprobe")
    return json.dumps(json.loads(out))


@register("transcribe_audio", "Speech-to-text with timestamps for an audio or video file. Saves <name>.transcript.json.",
          {"path": {"type": "string"}}, ("path",))
def transcribe_audio(ctx: Ctx, path: str) -> str:
    p = ctx.safe_path(path)
    text, segs = voice.transcribe(ctx.cfg, p)
    p.with_suffix(".transcript.json").write_text(json.dumps(segs, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in segs]
    return "\n".join(lines) or "(no speech detected)"


@register("make_captions", "Transcribe a video and write an .srt caption file.",
          {"video": {"type": "string"}, "srt_out": {"type": "string"}}, ("video", "srt_out"))
def make_captions(ctx: Ctx, video: str, srt_out: str) -> str:
    _, segs = voice.transcribe(ctx.cfg, ctx.safe_path(video), keep_unclear=True)
    o = ctx.safe_path(srt_out)
    o.write_text(segments_to_srt(segs), encoding="utf-8")
    return f"wrote {len(segs)} caption lines to {ctx.rel(o)}"


@register("video_cut", "Cut a clip between start and end (seconds or HH:MM:SS).",
          {"input": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
           "output": {"type": "string"}}, ("input", "start", "end", "output"))
def video_cut(ctx: Ctx, input: str, start: str, end: str, output: str) -> str:
    o = _out(ctx, output)
    _run(ctx, ["-y", "-ss", str(start), "-to", str(end), "-i", _in(ctx, input), *_enc(ctx), "-c:a", "aac", o])
    return f"wrote {o}"


@register("video_vertical", "Center-crop a video to 9:16 and scale to 1080x1920 for Shorts.",
          {"input": {"type": "string"}, "output": {"type": "string"}}, ("input", "output"))
def video_vertical(ctx: Ctx, input: str, output: str) -> str:
    o = _out(ctx, output)
    vf = "crop='min(iw,ih*9/16)':'min(ih,iw*16/9)',scale=1080:1920,setsar=1"
    _run(ctx, ["-y", "-i", _in(ctx, input), "-vf", vf, *_enc(ctx), "-c:a", "aac", o])
    return f"wrote {o}"


@register("burn_captions", "Burn an .srt file into a video (bold, bottom-center, large for Shorts).",
          {"input": {"type": "string"}, "srt": {"type": "string"}, "output": {"type": "string"}},
          ("input", "srt", "output"))
def burn_captions(ctx: Ctx, input: str, srt: str, output: str) -> str:
    o = _out(ctx, output)
    style = "FontSize=14,Bold=1,Outline=2,Alignment=2,MarginV=120"
    _run(ctx, ["-y", "-i", _in(ctx, input), "-vf", f"subtitles={_in(ctx, srt)}:force_style='{style}'",
               *_enc(ctx), "-c:a", "copy", o])
    return f"wrote {o}"


@register("mix_voiceover", "Lay a narration audio file over a video; original audio is lowered.",
          {"video": {"type": "string"}, "narration": {"type": "string"}, "output": {"type": "string"},
           "original_volume": {"type": "number"}}, ("video", "narration", "output"))
def mix_voiceover(ctx: Ctx, video: str, narration: str, output: str, original_volume: float = 0.25) -> str:
    o = _out(ctx, output)
    fc = f"[0:a]volume={original_volume}[a0];[a0][1:a]amix=inputs=2:duration=first[a]"
    _run(ctx, ["-y", "-i", _in(ctx, video), "-i", _in(ctx, narration), "-filter_complex", fc,
               "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", o])
    return f"wrote {o}"


@register("text_to_speech", "Turn text into a narration audio file (generic system voice).",
          {"text": {"type": "string"}, "output": {"type": "string"}}, ("text", "output"))
def text_to_speech(ctx: Ctx, text: str, output: str) -> str:
    o = ctx.safe_path(output)
    voice.tts_file(ctx.cfg, text, o)
    ctx.outputs.append(ctx.rel(o))
    return f"wrote {ctx.rel(o)}"
