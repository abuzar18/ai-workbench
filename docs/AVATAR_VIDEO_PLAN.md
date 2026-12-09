# Avatar video plan: realistic videos of the user (ON HOLD)

Status: researched and planned on 2026-11-21, **not built**. The user put it on hold. Read this file instead of researching again.

Goal: marketing and knowledge-base videos of **the user himself**: his face, his voice, natural gestures and real actions
(walking, picking things up, pointing, driving), not "a photo with a moving mouth". Quality comes first: hosted models are fine
when they are clearly better than local ones.

## 1. What already exists for video (v0.36.0)

| Area | Code | Verified on the PC |
|---|---|---|
| Gameplay montage: whole video watched, every kill kept, dead time cut, OCR text check, focus/skip guidance | `tools/montage.py`, `video_brain.py` | montage yes; focus/skip no |
| Full-length animated edit | `edit_full` | yes (5-min Valorant clip) |
| Shorts: find_highlights + make_short(auto) + talking face | `tools/` shorts tools | yes |
| Dub / narrate / overlay (Kokoro voice) | voice tools | yes |
| Publish pack (title, hashtags, caption) | `tools/publish.py` | mocks only |
| Story / movie: outline, parts, character sheets, images, shot language, queue_next | `tools/story.py`, `cinema.py`, `imagegen.py` | mocks only |
| Real motion: fal Seedance/Kling -> Gemini Omni -> local Wan 2.2 -> camera move; action beats; last-frame chaining | `videogen.py` (`hosted_clip`, `animate`, `last_frame`) | mocks only |
| Avatar: photo -> cartoon cut-out that reacts | `tools/avatar.py` (`make_avatar`, `add_reactions`) | mocks only |
| Attach video + guidance, Examples tab, dictation, yt-dlp | `static/index.html`, tools | yt-dlp yes |

Missing for this goal: voice clone, photo-to-talking-with-gestures, **reference-to-video** (videogen is image-to-video only: it
cannot put the user into a new scene from his photos), a realistic (not cartoon) avatar.

## 2. Chosen pipeline (best quality)

No single model does long talking AND free actions well, and real ads cut between both every 2-4 s. So every video mixes 3 shot types:

| Shot | Model | Why | Price (Nov 2026) |
|---|---|---|---|
| A: talking to camera with gestures | **OmniHuman v2** (ByteDance, on fal) | photo + audio -> lips, head, hands and body follow the speech; up to 5 min per request | ~$0.105/s |
| B: the user in action | **Seedance 2.0 reference-to-video** (`bytedance/seedance-2.0/reference-to-video` on fal) | up to 9 image + 3 video + 3 audio refs, `@Image1` tags lock identity; acting beats; 4-15 s; lip-sync from `@Audio1` (refs <= 15 s total audio) | ~$0.24-0.30/s |
| C: B-roll | existing editor | product, screen recording, KB stats, captions, music, zooms | free |
| Voice for all | **ElevenLabs eleven_v3** (Professional Voice Clone; Instant clone to start) | most accurate clone; v3 supports **Urdu**, Hindi, English (70+ languages) | Creator plan ~$22/mo for PVC |

Rules:
- One continuous ElevenLabs voice track over the whole video. Seedance clips use `generate_audio: false` (its native voice drifts shot to shot).
- Switch shot type every 2-4 s; never more than ~8 s of only talking.
- First real run: same line through OmniHuman v2, HeyGen Avatar 6 (`heygen/avatar-6/image-to-video`, has a motion prompt) and
  Kling AI Avatar v2 Pro (`fal-ai/kling-video/ai-avatar/v2/pro`, ~$0.115/s); keep the one that looks most like the user (~$3).
- Cost: about $10-13 per 1-minute video (half A, half B) + ElevenLabs plan.

Seedance ref2v prompt template (from fal/Medium guides): IDENTITY (@Image1 primary anchor, do not alter facial proportions) /
WARDROBE / STYLE PLATE (@Image2) / optional CAMERA (@Video1) / AUDIO (@Audio1) / SHOT (duration, aspect, camera, timed acting
beats 0-Xs...) / CONSTRAINTS (no identity drift, wardrobe change, warping hands, actions not described).

## 3. Build steps (when resumed)

1. **Me pack**: portal upload or `wb me add`; `data/memory/me/` holds 10-15 photos (front, 3/4, side, full body, 2-3 outfits),
   a 2-3 min talking video, face crops, the ElevenLabs voice id.
2. **Voice connector**: ElevenLabs key in cloud.json; tool `speak_as_me(text, lang)` (eleven_v3); fallback local Chatterbox.
3. **Talking shot**: `videogen.talking_clip(photo, audio)` on the same fal key; presets omnihuman-v2 / heygen-avatar-6 / kling-avatar-v2-pro.
4. **Action shot**: `videogen.reference_clip(refs, prompt, audio=None)` for Seedance reference-to-video (reuse `hosted_clip` queue code).
5. **`make_presenter` tool**: KB script (`kb_search`) -> shot list A/B/C with beats -> parallel render (cloud slots) -> assemble
   (captions, music, cuts) -> `publish_pack`. Add to shorts_editor YAML (watch the 4000-char prompt and the context budget),
   Examples tab, Connect tab section, CLI.
6. Tests with fakes (fal queue + ElevenLabs), CHANGELOG, then a first real run with the user's keys (~$5).

Needs from the user: fal key, ElevenLabs key, the Me pack.

## 4. Local / open-source fallback (researched, lower quality)

- Voice: Chatterbox Multilingual (MIT, 23 langs incl. Hindi, ~8 GB, watermark, unmaintained since Aug 2026); Qwen3-TTS /
  Chatterbox-Turbo (English); RVC (MIT) to convert any Urdu speech into the user's voice. Avoid XTTS-v2 and F5-TTS weights (non-commercial).
- Face: LatentSync 1.6 (re-lip a real recording of the user: most realistic local option), MuseTalk (faster), SoulX-FlashHead
  (1.3B, photo -> talking head, ~5.8 GB peak), InfiniteTalk via Wan2GP (head+body, slow on 8 GB).
- Paid services mostly run these same models on rented GPUs; local = free but minutes per 10-20 s and weaker gestures/actions.

## 5. Honest limits

Hands can still warp in fast actions (regenerate that shot); one action shot max 15 s; platforms require the "AI-generated" label
for realistic synthetic people; use only the user's own face/voice or people who agreed.

## 6. Reaction videos: replace the reactor (researched 2026-11-21, guide 0.36.1, tool `replace_reactor` BUILT in 0.36.2)

The user wants to BE the person in a reaction video, not a side avatar. Guide + 10 prompts: `skills/reaction-video-editing/`
(SKILL.md + prompts.md). Engines: MiniMax Recast (`minimax/h3-max/recast`, keeps motion/camera/cuts/sound), Wan 2.2 Animate
Replace (`fal-ai/wan/v2.2-14b/animate/replace`: video_url + image_url, 480p/720p, keeps scene light; also a ComfyUI workflow),
Kling O3 Edit (3-15 s, up to 4 refs). Swaps keep the ORIGINAL voice -> lip-sync pass with the user's voice afterwards.
Built (tools/reactor.py, see CHANGELOG 0.36.2); original design: find the reactor (webcam box or full frame), crop the box, 5-10 s
chunks with 0.5 s overlap, same refs + seed, fal queue (reuse `videogen.hosted_clip`), paste back, cross-fade, optional
lip-sync, 9:16 1080x1920, QA check (prompts.md Prompt 10).
