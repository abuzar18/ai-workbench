"""make_story: cinematic AI story videos in PARTS that continue (a series), with ANIMATED or REAL-LOOKING characters.

Pipeline (the same stages as the open-source story-to-video projects, e.g. ViMax: script -> storyboard -> characters -> shots -> voice
-> assembly):
1. Series bible (saved, so "part 4" continues the same story): title, genre, LOOK (animated 3D / anime / realistic / comic; picked
   from the idea or the user's words), characters with a FIXED visual description and a fixed seed, setting, tone, story so far.
2. Character sheets: one portrait per main character, made first and reused as the reference for every shot (faces stay the same).
3. Storyboard per part: 5-9 shots; each = one spoken narration line in the user's language + characters + visible action + setting +
   time + shot size + angle + ONE camera move + mood (cinema.py turns this into the image prompt with the proven formula).
4. Images: Gemini (with the character sheets as references) -> free Pollinations Flux (same seed per character) -> ComfyUI ->
   a designed title card. The camera move is rendered for real (push in, pull out, pan, tilt), a flash between shots, subtitles,
   then narrate_script adds the neural voice at each shot's time. exports/<series>_story/part<N>.mp4 (+ story.json, storyboard)."""
from __future__ import annotations
import json
import re
import zlib
from pathlib import Path
from .base import register, Ctx
from .media import _run
from .. import cinema

WPS = 2.3          # spoken words per second (narrate_script speeds up a little if a line is longer)


def slug(t: str) -> str:
    return (re.sub(r"[^0-9A-Za-z]+", "_", t).strip("_").lower() or "story")[:40]


def scene_times(scenes: list[dict], min_s: float = 3.0) -> list[tuple[float, float]]:
    """(start, length) per scene from its narration length. Pure (tested)."""
    out, t = [], 0.0
    for s in scenes:
        n = len(str(s.get("narration", "")).split())
        d = max(min_s, n / WPS + 0.8)
        out.append((round(t, 2), round(d, 2)))
        t += d
    return out


def seed_of(name: str) -> int:
    return zlib.crc32(name.strip().lower().encode()) % 1_000_000 + 1


def _mmss(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def _card(ctx: Ctx, text: str, out: Path, W: int, H: int, i: int) -> None:
    """Last resort 'image': a designed gradient card with the scene's words."""
    from .video_ai import _font
    tf = out.with_suffix(".txt")
    tf.write_text(text[:90], encoding="utf-8")
    font = _font()
    hue = (i * 47) % 360
    _run(ctx, ["-y", "-f", "lavfi", "-i", f"gradients=s={W}x{H}:c0=0x101030:c1=0x{(hue * 7) % 255:02x}3060:x0=0:y0=0:x1={W}:y1={H}:d=1",
               "-frames:v", "1", "-vf", f"drawtext={f'fontfile={font}:' if font else ''}textfile='{ctx.rel(tf).replace(chr(92), '/')}':"
               f"fontcolor=white:fontsize={int(W / 18)}:borderw=4:bordercolor=black:x=(w-text_w)/2:y=(h-text_h)/2", ctx.rel(out)])


def make_image(ctx: Ctx, prompt: str, out: Path, W: int, H: int, seed: int, look: str, refs: list[Path], card_text: str, i: int) -> str:
    from ..imagegen import pollinations_image
    from .. import providers
    try:                                                     # the connected provider's image model (Gemini, OpenAI...)
        p = providers.get(ctx.cfg)
        if p and p.can("image") and p.image(prompt, out, "9:16" if H > W else "16:9", refs=refs):
            return p.name
    except Exception:
        pass
    try:
        pw, ph = (768, 1344) if H > W else (1344, 768)
        if pollinations_image(ctx.cfg, prompt, out, pw, ph, seed=seed, negative=cinema.negative(look)):
            return "flux"
    except Exception:
        pass
    try:
        from .comfy import generate_image
        res = generate_image(ctx, prompt, negative=cinema.negative(look), width=768 if H > W else 1344,
                             height=1344 if H > W else 768, wait_s=180)
        m = re.search(r"(images/[^\s]+\.png)", res)
        if m and ctx.safe_path(m.group(1)).exists():
            out.write_bytes(ctx.safe_path(m.group(1)).read_bytes())
            return "comfyui"
    except Exception:
        pass
    _card(ctx, card_text, out, W, H, i)
    return "card"


STORY_CRAFT = """Story craft (this is what makes people watch to the end): a protagonist who WANTS something concrete, a clear
obstacle, rising stakes every part, a midpoint twist, a climax and a satisfying (or shocking) ending. Show, don't tell: visible
actions and specific details (a cracked phone, the smell of chai, rain on a tin roof), local and believable for the setting.
Every part has its own mini-arc and ends on a cliffhanger. No cliches, no generic morals spelled out."""


def new_bible(ctx: Ctx, idea: str, look: str, language: str, planned: int = 1) -> dict:
    from ..llm import chat_json
    d = chat_json(ctx.llm, f"Create a short-video story SERIES of {planned} part(s) (30-60 s each) from this idea: {idea}\n"
                  f"Narration language: {language}.\n{STORY_CRAFT}\n"
                  "Characters: 1-4, each with a FIXED visual description an artist can draw the same way every time: age, gender, "
                  "build, skin tone, face, hair, clothes with colours, one signature item. English.\n"
                  f"outline: exactly {planned} items, one per part: what happens in that part (2 sentences) following the arc above.\n"
                  'Return ONLY JSON: {"title": "", "genre": "drama|thriller|horror|romance|comedy|fantasy|action|kids|sci-fi", '
                  '"logline": "1 line", "characters": [{"name": "", "look": ""}], "setting": "English, visual", "tone": "", '
                  '"outline": ["part 1: ...", "part 2: ..."]}',
                  system="You are an award-winning screenwriter who designs serialized stories for YouTube Shorts. JSON only.")
    lk = look if look in cinema.LOOKS else cinema.pick_look(f"{getattr(ctx, 'task', '')} {idea} {d.get('genre', '')}")
    chars = [{"name": str(c.get("name", "")).strip(), "look": str(c.get("look", "")).strip(), "seed": seed_of(str(c.get("name", "x")))}
             for c in d.get("characters", [])[:4] if str(c.get("name", "")).strip()]
    outline = [str(x)[:400] for x in (d.get("outline") or [])][:planned]
    return {"title": str(d.get("title") or idea[:40]), "genre": d.get("genre", ""), "logline": d.get("logline", ""), "look": lk,
            "characters": chars, "setting": d.get("setting", ""), "tone": d.get("tone", ""), "language": language, "parts": [],
            "outline": outline, "planned": max(planned, len(outline))}


def write_part(ctx: Ctx, bible: dict, part: int, scenes_n: int, language: str, idea: str) -> dict:
    from ..llm import chat_json
    so_far = "\n".join(f"Part {p['part']}: {p['summary']}" for p in bible.get("parts", []))
    plan = bible.get("outline") or []
    beat = plan[part - 1] if 0 < part <= len(plan) else ""
    last = part >= int(bible.get("planned") or 1) > 1
    prompt = (f"You are a film director and short-form story writer (retention: a hook in the first 2 seconds, one clear conflict, "
              f"a twist, a cliffhanger).\n{STORY_CRAFT}\n"
              f"SERIES: {json.dumps({k: bible.get(k) for k in ('title', 'genre', 'logline', 'characters', 'setting', 'tone')}, ensure_ascii=False)}\n"
              f"{'STORY SO FAR:' + chr(10) + so_far if so_far else 'This is PART 1. The idea: ' + idea}\n"
              f"{'THIS PART MUST COVER: ' + beat + chr(10) if beat else ''}"
              f"{'This is the LAST part: the climax and a strong ending, no cliffhanger.' + chr(10) if last else ''}"
              f"Write the STORYBOARD of PART {part}: {scenes_n} shots. 'narration' = ONE spoken sentence (8-18 words) in {language}, "
              f"natural and emotional. Everything else in English. {cinema.DIRECTOR_RULES}\n"
              f"{'Shot 1 recaps the last part in one line. ' if part > 1 else 'Shot 1 is the hook. '}The last shot is a cliffhanger (unless this is the last part).\n"
              f"Return ONLY JSON: {cinema.SCENE_SCHEMA_HINT}")
    d = chat_json(ctx.llm, prompt, system="You direct cinematic serialized stories. JSON only.")
    scenes = [s for s in d.get("scenes", []) if str(s.get("narration", "")).strip()][: max(3, scenes_n + 2)]
    if not scenes:
        raise RuntimeError("the model returned no scenes")
    title = re.sub(r"^\s*(part|hissa|episode)\s*\d+\s*[:\-.]\s*", "", str(d.get("part_title") or ""), flags=re.I) or f"Part {part}"
    return {"part": part, "title": title[:60], "summary": str(d.get("summary", ""))[:400], "scenes": scenes}


def character_sheets(ctx: Ctx, bible: dict, folder: Path) -> list[str]:
    """One portrait per character (made once per series), reused as the reference for every shot."""
    made = []
    for c in bible.get("characters", []):
        p = folder / f"char_{slug(c['name'])}.png"
        if p.exists():
            continue
        prompt = cinema.shot_prompt({"shot": "medium_close", "angle": "eye", "characters": [c["name"]],
                                     "action": f"{c['name']} character portrait, looking at the camera, neutral expression",
                                     "setting": "plain studio background", "mood": "calm"}, bible["characters"], bible["look"])
        src = make_image(ctx, prompt, p, 1080, 1920, c["seed"], bible["look"], [], c["name"], 0)
        if src != "card":
            made.append(f"{c['name']} ({src})")
        else:
            p.unlink(missing_ok=True)
    return made


def queue_next(ctx: Ctx, bible: dict) -> str:
    """More parts planned: start the next one as its OWN task in the same chat, so each part arrives as soon as it is ready."""
    done, planned = len(bible.get("parts", [])), int(bible.get("planned") or 1)
    if done >= planned:
        return f"All {planned} parts done. " if planned > 1 else ""
    import os
    from .. import jobs
    session = None
    if jid := os.environ.get("WB_JOB_ID"):
        try:
            session = jobs.read_job(ctx.cfg, jid).get("session")
        except Exception:
            session = None
    try:
        nid = jobs.submit(ctx.cfg, f"make_story(series='{slug(bible['title'])}') - part {done + 1} of {planned}, continue the story",
                          agent="shorts_editor", lang=ctx.lang, session=session)
        return f"Part {done + 1} of {planned} has started by itself (task {nid}); it will appear when ready. "
    except Exception as e:
        return f"(could not start part {done + 1} automatically: {e}; ask for it) "


@register("make_story", "CINEMATIC AI STORY VIDEOS in parts that continue (a series for Shorts/Reels/YouTube) with ANIMATED or "
          "REAL-LOOKING characters: writes the series (fixed characters), character sheets, a director's storyboard (shot size, "
          "angle, camera move, mood per shot), images (Gemini / free Flux / ComfyUI), real camera motion, subtitles and a neural "
          "voice in the user's language. idea: new series; or series=<name> to CONTINUE. look: auto|animated|anime|realistic|comic. "
          "parts: how many parts the whole story/movie has (each call makes ONE part and hands it over; the next part starts by "
          "itself as a new task). Saved in exports/<series>_story/. Use for 'story banao', 'kahani', 'AI story', 'movie', 'part 2', "
          "'series', 'cartoon story'.",
          {"idea": {"type": "string"}, "series": {"type": "string"}, "parts": {"type": "integer"}, "scenes": {"type": "integer"},
           "language": {"type": "string"}, "voice": {"type": "string"}, "look": {"type": "string"}, "vertical": {"type": "boolean"},
           "motion": {"type": "boolean"}},
          ())
def make_story(ctx: Ctx, idea: str = "", series: str = "", parts: int = 1, scenes: int = 7, language: str = "",
               voice: str = "male", look: str = "auto", vertical: bool = True, motion: bool = True) -> str:
    from .video_ai import narrate_script, _font
    from .media import _enc, segments_to_srt
    lang = (language or ctx.lang or "ur")[:2]
    look = (look or "auto").lower()
    folder = ctx.safe_path(f"exports/{slug(series or idea[:40])}_story")
    bible_file = folder / "story.json"
    if bible_file.exists():
        bible = json.loads(bible_file.read_text(encoding="utf-8"))
    elif idea.strip():
        bible = new_bible(ctx, idea, look, lang, max(1, min(int(parts or 1), 12)))
        folder = ctx.safe_path(f"exports/{slug(series or bible['title'])}_story")
        bible_file = folder / "story.json"
    else:
        have = sorted(p.parent.name for p in ctx.safe_path("exports").glob("*_story/story.json"))
        raise ValueError(f"no series '{series}' yet; give an idea. Existing: {', '.join(have) or 'none'}")
    if look in cinema.LOOKS:
        bible["look"] = look
    bible.setdefault("look", "realistic")
    for c in bible.get("characters", []):
        c.setdefault("seed", seed_of(c.get("name", "x")))
    folder.mkdir(parents=True, exist_ok=True)
    sheets = character_sheets(ctx, bible, folder)
    refs = sorted(folder.glob("char_*.png"))
    W, H = (1080, 1920) if vertical else (1920, 1080)
    made = []
    if int(parts or 1) > int(bible.get("planned") or 1):
        bible["planned"] = min(int(parts), 12)
    for _ in range(1):                                     # ONE part per call: delivered at once, the next comes as its own task
        n = len(bible.get("parts", [])) + 1
        part = write_part(ctx, bible, n, max(3, min(int(scenes or 7), 12)), {"ur": "Urdu", "hi": "Hindi", "en": "English"}.get(lang, lang), idea)
        from .. import videogen
        moving = motion and (videogen.engine(ctx.cfg) is not None or videogen.wan_ready(ctx.cfg))
        times = scene_times(part["scenes"], min_s=5.0 if moving else 3.0)    # real clips: at least 5 s of action per shot
        prev_clip = None
        total = sum(d for _, d in times) + 0.5
        sources, ins, flt, moved = [], [], [], []
        for i, (sc, (_, d)) in enumerate(zip(part["scenes"], times)):
            img = folder / f"part{n}_shot{i + 1}.png"
            prompt = cinema.shot_prompt(sc, bible["characters"], bible["look"])
            sc["prompt"] = prompt
            names = " ".join(map(str, sc.get("characters", []))).lower()
            in_shot = [c for c in bible["characters"] if c["name"].lower() in names]
            seed = in_shot[0]["seed"] if in_shot else seed_of(bible["title"]) + i
            my_refs = [r for r in refs if any(slug(c["name"]) in r.stem for c in in_shot)] or refs[:1]
            clip = folder / f"part{n}_shot{i + 1}.mp4"
            start = None
            if moving and sc.get("continues") and prev_clip:      # the action flows on from where the last clip ended
                start = videogen.last_frame(prev_clip, folder / f"part{n}_shot{i + 1}_start.png")
            if start:
                img.write_bytes(start.read_bytes())
                sources.append("previous shot")
            else:
                sources.append(make_image(ctx, prompt, img, W, H, seed, bible["look"], my_refs, sc["narration"], i))
            how = None
            if motion and sources[-1] != "card":                   # REAL motion: characters, hands and camera move
                from .. import videogen
                how = videogen.animate(ctx.cfg, img, videogen.motion_prompt(sc, prompt), clip, seconds=d, refs=my_refs,
                                       vertical=vertical)
            moved.append(how or "camera move on the still")
            prev_clip = clip if how else None
            if how:
                ins += ["-i", ctx.rel(clip)]
                flt.append(f"[{i}:v]fps=30,scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                           f"tpad=stop_mode=clone:stop_duration={d:.2f},trim=duration={d:.2f},setpts=PTS-STARTPTS,"
                           f"eq=brightness='0.22*exp(-pow(t*10,2))':eval=frame,setsar=1,format=yuv420p[s{i}]")
                continue
            ins += ["-i", ctx.rel(img)]                              # ONE still: the camera move makes d seconds of motion from it
            frames = int(d * 30)
            flt.append(f"[{i}:v]scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
                       f"{cinema.move_filter(str(sc.get('move', 'push_in')), frames, W, H)},"
                       f"eq=brightness='0.22*exp(-pow(t*10,2))':eval=frame,setsar=1,format=yuv420p[s{i}]")
        k = len(part["scenes"])
        srt = folder / f"part{n}.srt"
        srt.write_text(segments_to_srt([{"start": a, "end": a + d - 0.1, "text": sc["narration"]}
                                        for sc, (a, d) in zip(part["scenes"], times)]), encoding="utf-8")
        st = "FontSize=13,Bold=1,Outline=2,Alignment=2,MarginV=160" if vertical else "FontSize=20,Bold=1,Outline=2,Alignment=2,MarginV=50"
        tf = folder / f"part{n}.title.txt"
        tf.write_text(f"{bible['title']} - Part {n}"[:60], encoding="utf-8")
        font = _font()
        flt.append("".join(f"[s{i}]" for i in range(k)) + f"concat=n={k}:v=1:a=0,subtitles={ctx.rel(srt).replace(chr(92), '/')}:"
                   f"force_style='{st}',drawtext={f'fontfile={font}:' if font else ''}textfile='{ctx.rel(tf).replace(chr(92), '/')}':"
                   f"fontcolor=white:fontsize={int(W / 16)}:borderw=5:bordercolor=black:x=(w-text_w)/2:y=h*0.08:"
                   "alpha='if(lt(t,2.5),1,max(0,1-(t-2.5)/0.5))'[v]")
        silent = folder / f"part{n}.silent.mp4"
        gf = folder / f"part{n}.graph.txt"
        gf.write_text(";\n".join(flt), encoding="utf-8")
        common = ["-f", "lavfi", "-t", f"{total:.2f}", "-i", "anullsrc=r=48000:cl=stereo"]
        tail = ["-map", "[v]", "-map", f"{k}:a", "-shortest", *_enc(ctx), "-c:a", "aac", ctx.rel(silent)]
        try:
            _run(ctx, ["-y", *ins, *common, "-/filter_complex", ctx.rel(gf), *tail])
        except RuntimeError as e:
            if "Unrecognized option" not in str(e) and "Option not found" not in str(e):
                raise
            _run(ctx, ["-y", *ins, *common, "-filter_complex_script", ctx.rel(gf), *tail])
        script = "\n".join(f"[{_mmss(a)}] {sc['narration']}" for sc, (a, _) in zip(part["scenes"], times))
        board = "\n".join(f"{i + 1}. [{sc.get('shot', '')}, {sc.get('angle', '')}, {sc.get('move', '')}, {sc.get('mood', '')}] "
                          f"{sc['narration']}\n   image: {sc.get('prompt', '')}" for i, sc in enumerate(part["scenes"]))
        (folder / f"part{n}_storyboard.md").write_text(f"# {bible['title']} - Part {n}: {part['title']}\nLook: {bible['look']}\n\n{board}\n",
                                                        encoding="utf-8")
        out = f"{ctx.rel(folder)}/part{n}.mp4"
        try:
            narrate_script(ctx, ctx.rel(silent), script, out, language=lang, voice=voice, original_volume=0.0, fit=True)
            voiced = "neural voice"
        except Exception as e:                                       # no voice engine: keep the subtitled video
            ctx.safe_path(out).write_bytes(silent.read_bytes())
            voiced = f"NO voice ({type(e).__name__}: {str(e)[:80]})"
        bible.setdefault("parts", []).append({"part": n, "title": part["title"], "summary": part["summary"], "file": out,
                                              "scenes": part["scenes"]})
        bible_file.write_text(json.dumps(bible, indent=1, ensure_ascii=False), encoding="utf-8")
        ctx.outputs.append(out)
        img_src = ", ".join(f"{sources.count(s)} {s}" for s in dict.fromkeys(sources))
        mv = ", ".join(f"{moved.count(m)} {m}" for m in dict.fromkeys(moved))
        made.append(f"{out}: Part {n} '{part['title']}', {k} shots, {total:.0f} s, images: {img_src}, motion: {mv}, {voiced}")
    queued = queue_next(ctx, bible)
    return (f"{queued}series '{bible['title']}' ({bible['look']} look, {len(bible['characters'])} characters"
            f"{', character sheets: ' + ', '.join(sheets) if sheets else ''}; {ctx.rel(folder)}/story.json, {len(bible['parts'])} parts):\n- "
            + "\n- ".join(made) + f"\nStoryboard: {ctx.rel(folder)}/part{len(bible['parts'])}_storyboard.md. Next part: "
            f"make_story(series='{slug(bible['title'])}'). Upload-ready: publish_pack(video=...).")
