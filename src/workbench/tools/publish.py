"""publish_pack: turn a finished video into a READY-TO-UPLOAD package, like a creator prepares a YouTube upload.

exports/<name>_publish/
  <name>.mp4            the video
  thumbnail.jpg         1280x720 (or 1080x1920 cover for vertical): the strongest frame (a kill / the loudest peak), punchy
                        colour, big outlined hook text
  upload.md             copy-paste: 3 title options, description (hook, what happens, chapters, call to action, hashtags),
                        tags, pinned comment, Shorts/Reels caption
  metadata.json         the same as data (for scripts or a future uploader)
Chapters come from the montage's moment list (exports/<name>.moments.json) when there is one; YouTube needs the first at 0:00,
at least 3, each 10 s or longer, so shorter moments are joined. Nothing is uploaded: the user presses Upload (or Studio's bulk)."""
from __future__ import annotations
import json
import re
import shutil
from pathlib import Path
from .base import register, Ctx
from .media import _run, _in

SCHEMA_HINT = ('{"titles": ["", "", ""], "hook": "", "description": "", "tags": [""], "hashtags": ["#..."], '
               '"thumbnail_text": "2-4 WORDS", "pinned_comment": "", "short_caption": ""}')


def _mmss(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def chapters(moments: list[dict], total: float, min_len: float = 10.0) -> list[tuple[float, str]]:
    """YouTube-valid chapters from montage moments: first at 0:00, each >= 10 s (short ones joined), >= 3 or none. Pure (tested)."""
    out: list[list] = []
    for m in moments:
        if not out or (m["at"] - out[-1][0]) >= min_len:
            out.append([m["at"], m["label"]])
        elif len(out[-1][1]) < 50:
            out[-1][1] = f"{out[-1][1]} + {m['label']}"[:60]
    if out:
        out[0][0] = 0.0
    if out and total - out[-1][0] < min_len:                      # last one too short: join it to the one before
        if len(out) > 1:
            out.pop()
    return [(a, t) for a, t in out] if len(out) >= 3 else []


def best_frame_time(ctx: Ctx, src: str, moments: list[dict], dur: float) -> float:
    kills = [(m["hype"], k) for m in moments for k in m.get("kill_at", [])]
    if kills:
        return max(kills)[1] + 0.15                                 # just after the shot: the kill banner is on screen
    try:
        from . import highlights
        motion, loud = highlights.signals(str(ctx.safe_path(src)))
        p = highlights.peak_times(highlights.score(motion, loud), 1)
        if p:
            return p[0]
    except Exception:
        pass
    return dur * 0.4


def thumbnail(ctx: Ctx, src: str, at: float, text: str, out: Path, vertical: bool) -> None:
    from .video_ai import _font
    W, H = (1080, 1920) if vertical else (1280, 720)
    vf = [f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}", "eq=contrast=1.15:saturation=1.45:brightness=0.02",
          "unsharp=5:5:0.9:5:5:0.0", "vignette=PI/4"]
    if text.strip():
        tf = out.with_suffix(".txt")
        tf.write_text(text.strip().upper()[:28], encoding="utf-8")
        font = _font()
        fs = int(min(150 if not vertical else 140, 0.9 * W / (0.58 * max(len(text.strip()), 1))))
        vf.append(f"drawtext={f'fontfile={font}:' if font else ''}textfile='{ctx.rel(tf).replace(chr(92), '/')}':fontcolor=yellow:"
                  f"fontsize={fs}:borderw=10:bordercolor=black:x=(w-text_w)/2:y=h*{0.70 if not vertical else 0.12}")
    _run(ctx, ["-y", "-ss", f"{max(0.0, at):.2f}", "-i", src, "-frames:v", "1", "-vf", ",".join(vf), "-q:v", "2", ctx.rel(out)])


def _write_copy(src: Path, dst: Path) -> None:
    if dst.exists():
        dst.unlink()
    try:
        dst.hardlink_to(src)                                         # same disk: instant, no extra space
    except OSError:
        shutil.copy2(src, dst)


@register("publish_pack", "Make a video READY TO PUBLISH (YouTube/Shorts/Reels/TikTok): folder exports/<name>_publish/ with the video, "
          "a 1280x720 thumbnail from the best frame with big hook text, 3 titles, an SEO description with chapters, tags, hashtags, "
          "a pinned comment and a Shorts caption (upload.md to copy-paste). Use after make_montage/make_short/edit_full, or for "
          "'ready to upload', 'publish ready', 'title description tags', 'thumbnail'. language = the user's language for the text.",
          {"video": {"type": "string"}, "topic": {"type": "string"}, "language": {"type": "string"}, "channel_style": {"type": "string"}},
          ("video",))
def publish_pack(ctx: Ctx, video: str, topic: str = "", language: str = "", channel_style: str = "") -> str:
    from .video_ai import _duration, _width
    from ..llm import chat_json
    src = _in(ctx, video)
    p = ctx.safe_path(src)
    dur = _duration(ctx, src)
    try:
        vertical = _width(ctx, src) < 1000 and dur <= 180
    except Exception:
        vertical = False
    side = p.with_suffix(".moments.json")
    info = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
    moments = info.get("moments", [])
    chaps = [] if vertical else chapters(moments, dur)
    facts = "\n".join(f"- {_mmss(m['at'])} {m['label']}" + (f" ({m['kills']} kills)" if m.get("kills") else "") for m in moments[:30])
    lang = language or ctx.lang or "the user's language (Roman Urdu/Hinglish if unsure)"
    prompt = (f"Write the YouTube upload text for this video. Video: {Path(src).name}, {dur:.0f} s, "
              f"{'vertical Short' if vertical else '16:9 video'}. Topic: {topic or info.get('game') or 'gaming highlights'}. "
              f"{('Channel style: ' + channel_style + '. ') if channel_style else ''}"
              f"What happens (ONLY these facts, never invent kills, ranks or names):\n{facts or '- (no moment list; keep it general)'}\n"
              f"Rules: titles <= 60 chars, curiosity + a concrete detail, no clickbait lies; description: first line = hook, then 2-3 "
              f"lines about the video, then a call to subscribe; tags: 10-15 search phrases people type; 3-5 hashtags; "
              f"thumbnail_text: 2-4 punchy words; pinned_comment: a question that gets replies; short_caption: <= 100 chars. "
              f"Language: {lang} (tags may mix English search terms). Return ONLY JSON like {SCHEMA_HINT}")
    meta = {}
    if ctx.llm is not None:
        try:
            meta = chat_json(ctx.llm, prompt, system="You are a YouTube growth strategist and SEO copywriter. Facts only from the user.")
        except Exception:
            meta = {}
    name = topic or info.get("game") or Path(src).stem
    meta = {"titles": [t for t in meta.get("titles", []) if t][:3] or [f"{name} highlights"[:60]],
            "hook": meta.get("hook", ""), "description": meta.get("description", ""), "tags": [t for t in meta.get("tags", []) if t][:20],
            "hashtags": [h if str(h).startswith("#") else f"#{h}" for h in meta.get("hashtags", []) if h][:5],
            "thumbnail_text": meta.get("thumbnail_text") or (moments and max(moments, key=lambda m: m["hype"])["label"].split(" with")[0]) or "",
            "pinned_comment": meta.get("pinned_comment", ""), "short_caption": meta.get("short_caption", "")}
    stem = re.sub("[^0-9A-Za-z_-]+", "_", p.stem)[:50]
    folder = ctx.safe_path(f"exports/{stem}_publish")
    folder.mkdir(parents=True, exist_ok=True)
    _write_copy(p, folder / p.name)
    thumb = folder / "thumbnail.jpg"
    thumbnail(ctx, src, best_frame_time(ctx, src, moments, dur), meta["thumbnail_text"], thumb, vertical)
    desc = meta["description"].strip()
    if chaps:
        desc += "\n\nChapters:\n" + "\n".join(f"{_mmss(a)} {t}" for a, t in chaps)
    if meta["hashtags"]:
        desc += "\n\n" + " ".join(meta["hashtags"])
    meta["description_full"] = desc
    meta["chapters"] = [{"at": _mmss(a), "title": t} for a, t in chaps]
    (folder / "metadata.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    md = [f"# Ready to upload: {p.name}", "", "## Title (pick one)", *[f"- {t}" for t in meta["titles"]], "", "## Description", desc, "",
          "## Tags (paste into the Tags box)", ", ".join(meta["tags"]), "", "## Pinned comment", meta["pinned_comment"], "",
          "## Shorts / Reels / TikTok caption", meta["short_caption"] + (" " + " ".join(meta["hashtags"]) if meta["hashtags"] else ""),
          "", "## Files", f"- video: {p.name}", "- thumbnail: thumbnail.jpg (upload as Custom thumbnail)"]
    (folder / "upload.md").write_text("\n".join(md), encoding="utf-8")
    ctx.outputs.append(ctx.rel(folder / "upload.md"))
    ctx.outputs.append(ctx.rel(thumb))
    return (f"wrote {ctx.rel(folder)}/: video, thumbnail.jpg, upload.md, metadata.json. Titles: {' | '.join(meta['titles'])}. "
            f"{len(meta['tags'])} tags, {len(chaps)} chapters{'' if chaps else ' (need a montage moment list and 3+ parts of 10 s)'}. "
            "Not uploaded: the user uploads it (YouTube Studio > Create > Upload) and pastes upload.md.")
