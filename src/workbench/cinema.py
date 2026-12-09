"""Cinematic language for story videos, distilled from the open guides (Google's Veo prompting guide, Kling's guide, the MIT
'cinematic-video-prompt' skill, ViMax's director/storyboard pipeline):

- ONE prompt formula: [shot size + angle], [subject + fixed look], [action], [setting + weather + time], [lighting],
  [style + colour], [mood], [lens/tech]. One camera move per shot, 2-3 camera terms max, the same character description
  repeated in every shot (faces drift otherwise), lighting that matches the weather/time, no on-screen text (titles are added
  in the edit), describe what you WANT to see.
- Mood decides angle, lighting and colour (tables below); the look (animated / anime / realistic / comic) decides the style words.
- The camera move is rendered for real on the still image (push in, pull out, pan, tilt) by `move_filter`."""
from __future__ import annotations

SHOTS = {"extreme_wide": "extreme wide establishing shot", "wide": "wide shot, full body", "medium": "medium shot, waist up",
         "medium_close": "medium close-up, shoulders up", "close": "close-up on the face", "extreme_close": "extreme close-up detail",
         "over_shoulder": "over-the-shoulder shot", "pov": "first-person POV shot"}
ANGLES = {"eye": "eye-level", "low": "low angle hero shot", "high": "high angle looking down", "dutch": "dutch tilt",
          "top": "top-down bird's-eye view", "worm": "worm's-eye view"}
MOVES = ("push_in", "pull_out", "pan_left", "pan_right", "tilt_up", "tilt_down", "static")
MOODS = {  # mood -> (lighting, colour)
    "tense": ("low-key lighting, single hard light source, deep shadows", "cool desaturated palette"),
    "scary": ("under-lighting, fog, single candle or flickering light", "cold blue-green, crushed blacks"),
    "sad": ("overcast soft light, blue hour", "muted cool desaturated colours"),
    "hopeful": ("golden hour backlight, soft lens flare", "warm palette, lifted blacks"),
    "romantic": ("soft window light, warm practical lamps, bokeh", "warm pastel tones"),
    "action": ("hard light, rim light, sparks and dust in the air", "teal and orange, high contrast"),
    "epic": ("volumetric god rays, dramatic sky", "rich saturated HDR colours"),
    "mysterious": ("moonlight, mist, rim light", "deep blue and violet"),
    "happy": ("bright high-key sunlight", "vibrant saturated colours"),
    "calm": ("soft morning light, gentle haze", "natural earth tones"),
    "nostalgic": ("warm dappled afternoon light", "faded film colours, slight grain"),
    "night_city": ("neon glow, wet street reflections, rim light from signs", "magenta and cyan neon"),
}
LOOKS = {  # look -> (style words, negative words)
    "animated": ("3D animated movie still, stylized cartoon characters with big expressive eyes and soft rounded features, smooth "
                 "stylized skin, vibrant animation lighting, high quality 3D animation render",
                 "photo, photorealistic, live action, realistic skin, text, watermark, blurry, deformed hands"),
    "anime": ("anime film still, clean line art, cel shading, detailed painted background",
              "photo, 3D render, text, watermark, blurry, extra fingers"),
    "realistic": ("cinematic film still, photorealistic, natural skin texture, shot on 35mm, shallow depth of field, film grain",
                  "cartoon, anime, illustration, text, watermark, blurry, distorted face, extra fingers"),
    "comic": ("graphic novel panel, bold ink lines, halftone shading, dramatic colours",
              "photo, text bubbles, watermark, blurry"),
}
LENS = {"extreme_wide": "24mm lens, deep focus", "wide": "24mm lens", "medium": "35mm lens", "medium_close": "50mm lens",
        "close": "85mm lens, shallow depth of field", "extreme_close": "macro lens, shallow depth of field",
        "over_shoulder": "50mm lens", "pov": "28mm lens"}


def pick_look(text: str) -> str:
    """'animated' for kids/fantasy/funny/gaming, 'anime' when asked, else 'realistic' for drama/crime/romance/history."""
    t = (text or "").lower()
    for k in ("anime", "comic", "realistic", "animated"):
        if k in t:
            return k
    if any(w in t for w in ("cartoon", "kids", "bachon", "bachay", "pixar", "fairy", "pari", "jadu", "magic", "funny", "game", "gamer",
                            "animal", "robot", "dragon")):
        return "animated"
    return "realistic"


def shot_prompt(scene: dict, characters: list[dict], look: str, style_extra: str = "") -> str:
    """The image prompt for one shot, built with the formula (never left to a small model to remember)."""
    shot = SHOTS.get(scene.get("shot", ""), SHOTS["medium"])
    angle = ANGLES.get(scene.get("angle", ""), ANGLES["eye"])
    who = [c for c in characters if c.get("name", "").lower() in " ".join(map(str, scene.get("characters", []))).lower()] or \
        ([c for c in characters if c.get("name", "").lower() in str(scene.get("action", "")).lower()])
    looks = "; ".join(f"{c['name']}: {c.get('look', '')}" for c in who[:3])
    light, colour = MOODS.get(scene.get("mood", ""), MOODS["calm"])
    style, _ = LOOKS.get(look, LOOKS["realistic"])
    lead = [style] if look in ("animated", "anime", "comic") else []      # image models weigh the start most: style first
    parts = [*lead, f"{shot}, {angle}", looks, str(scene.get("action", "")).strip(), str(scene.get("setting", "")).strip(),
             str(scene.get("time", "")).strip(), light, f"{style if not lead else 'same 3D/drawn style throughout'}{', ' + style_extra if style_extra else ''}", colour,
             f"{scene.get('mood', 'calm').replace('_', ' ')} mood", LENS.get(scene.get("shot", ""), "35mm lens"),
             "no text, no subtitles, no watermark"]
    return ", ".join(p for p in parts if p)


def negative(look: str) -> str:
    return LOOKS.get(look, LOOKS["realistic"])[1]


def move_filter(move: str, frames: int, W: int, H: int) -> str:
    """The camera move as an ffmpeg zoompan on a still (input scaled to 2W x 2H first)."""
    z_in, z_out = f"min(1.0+0.0012*on,1.22)", f"max(1.22-0.0012*on,1.0)"
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    span = max(frames - 1, 1)
    m = (move or "push_in").lower()
    if m == "pull_out":
        z, x, y = z_out, cx, cy
    elif m in ("pan_left", "pan_right"):
        z = "1.18"
        x = f"(iw-iw/zoom)*{'(1-on/' + str(span) + ')' if m == 'pan_left' else '(on/' + str(span) + ')'}"
        y = cy
    elif m in ("tilt_up", "tilt_down"):
        z = "1.18"
        x = cx
        y = f"(ih-ih/zoom)*{'(1-on/' + str(span) + ')' if m == 'tilt_up' else '(on/' + str(span) + ')'}"
    elif m == "static":
        z, x, y = "1.04", cx, cy
    else:
        z, x, y = z_in, cx, cy
    return f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps=30"


SCENE_SCHEMA_HINT = (
    '{"part_title": "", "summary": "", "scenes": [{"narration": "ONE spoken sentence", "characters": ["names in this shot"], '
    '"action": "what they visibly do (English)", "setting": "where (English)", "time": "e.g. night, rain", '
    f'"shot": "{"|".join(SHOTS)}", "angle": "{"|".join(ANGLES)}", "move": "{"|".join(MOVES)}", "mood": "{"|".join(MOODS)}", '
    '"beats": ["2-4 short physical actions in order, e.g. he ducks a punch", "counters with an elbow", "the thug crashes into crates"], '
    '"continues": false}]}')

DIRECTOR_RULES = """Direct it like a film: open with an establishing wide shot, then mix shot sizes (wide -> medium -> close-up on
emotion -> detail), one camera move per shot (push_in for tension or realisation, pull_out for loneliness or an ending, pan to
reveal, tilt_up for power, static for dialogue), low angle for power, high angle for weakness, dutch for unease. Mood sets the light.
Every shot shows a VISIBLE action. Keep characters' looks identical in every shot. No text in images.
ACTION: each shot is 5-10 s of real movement: write 2-4 'beats' (concrete physical actions in order: run, jump, punch, dodge, grab,
fall, turn, draw a weapon, chase, crash), with weight and consequence. A fight or chase spans several shots: set "continues": true
on a shot that picks up exactly where the previous one ended (same place, same moment), false after a cut to somewhere else."""
