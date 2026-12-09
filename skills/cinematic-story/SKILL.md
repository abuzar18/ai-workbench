---
name: cinematic-story
description: Make cinematic AI story videos and image prompts - animated, anime or realistic characters that stay consistent, a director's storyboard (shot size, angle, ONE camera move, mood lighting), series in parts. Use for "story banao", "kahani", "AI story", "cartoon story", "cinematic", "storyboard", "part 2", "film", "trailer".
---
# Cinematic story method (distilled from Veo/Kling prompting guides, ViMax, open cinematic-prompt skills)

## Do it with the tool
`make_story(idea=..., language=<user's>, look=auto|animated|anime|realistic|comic)`; continue with `make_story(series=<name>)`.
The tool already builds every image prompt with the formula below, makes character sheets, renders the camera moves and the voice.
Then offer `publish_pack(video=...)`.

## Look
- animated (3D film style): kids, fantasy, comedy, gaming, animals, magic. anime: when asked. comic: graphic-novel feel.
- realistic (cinematic film still, 35mm): drama, crime, romance, history, thriller.

## Prompt formula (one shot)
[shot size + angle], [character + FIXED look], [visible action], [setting + time + weather], [lighting], [style + colour], [mood],
[lens], no text. One camera move per shot; 2-3 camera terms max; repeat the same character description in every shot (faces
drift otherwise); lighting must match the time/weather; write what you WANT to see; titles/subtitles are added in the edit.

## Storyboard like a director
Establishing wide -> medium -> close-up on the emotion -> detail insert. push_in = tension/realisation, pull_out = loneliness/ending,
pan = reveal, tilt_up = power, static = dialogue. Low angle = power, high angle = weakness, dutch = unease.
Mood -> light: tense = low-key single hard light; scary = under-light + fog, cold blue; sad = overcast/blue hour, desaturated;
hopeful = golden hour backlight; romantic = soft window light, warm pastel; action = hard rim light, teal-orange; epic = god rays.

## Story
Hook in the first 2 seconds, one conflict, a twist, a cliffhanger at the end of every part; next part opens with a 1-line recap.
One spoken sentence (8-18 words) per shot in the user's language.

## Deep reference
The imported packs `cinematic-video-prompt` (700+ camera/light/colour terms, genre combos, common AI mistakes) and
`shortfilm-prompt` (genre templates) - read them with skillpack_read when the user wants prompts for Veo/Kling/Sora themselves.
