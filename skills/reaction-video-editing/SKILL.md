---
name: reaction-video-editing
description: Edit reaction videos and put the user INTO them - replace the person reacting on screen with the user's avatar (same spot, size, moves, lip-sync, lighting), never a side box, corner bubble or split screen. Also reaction edit rules (hook, pauses, zooms, captions, fair use). Use for "reaction video", "reactor ki jagah mujhe lagao", "replace the reactor", "is bande ki jagah main", "avatar side pe nahi", "character swap", "face swap in video".
---
# Reaction video editing

## The rule
In a reaction video the user wants to BE the reactor. Replace the on-screen person with the user's avatar where that person was:
same position, scale, framing, head moves, expressions, lip moves and gestures. One person on screen. A side avatar, corner
bubble, picture-in-picture or split screen looks cheap: use add_reactions / overlay_picture only when the user asks for a bubble
or for gameplay with no person in it.

## Method
1. ONE call does it: `replace_reactor(input)`. It understands the video first (the vision model finds the reactor on keyframes:
   facecam box or full frame, which way he looks, his mood; game/movie characters ignored), tracks him every frame, paints his
   head out and puts the user's face there (AI poses in his angles/expressions when an image model or a fal key is there), light
   matched, moving with the voice, hidden when he leaves. With a fal video key: realistic Wan Animate swap of his region.
2. Report EXACTLY what the tool wrote: the exports/ file, the check image (before|after), how it was found, what was used.
3. Then, if asked: captions / 9:16 / `publish_pack`. Other edit ideas and hand prompts: prompts.md (skillpack_read).

## Honest status
Local mode (free) = the user's photo on the reactor's head: clearly him, but a still face (no lip-sync, soft edges). Realistic
moving face/lips = hosted (`wb video set KEY`), AI poses need an image model with quota. Say which one ran.

## Never
Silently fall back to a side avatar. Replace a real person's identity without their OK (the user's own face, or people who agreed).
Cut the content being reacted to; reaction videos need the user's own commentary to be fair use. Platforms need an "AI" label.
