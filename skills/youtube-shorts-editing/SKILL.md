---
name: youtube-shorts-editing
description: Edit gaming or vlog clips into montages, YouTube Shorts, Reels or TikToks - every kill/action moment in order with the dead time cut, or one best moment, 9:16, captions, hook title, effects, the user's face as commentary. Use for "edit this video", "clips banao", "montage", "highlights", "short banao", "best moment", "reel", "beautiful edit".
---
# YouTube Shorts editing

## Method (one call does most of it)
1. Find the file: copy the name from the task; if unsure `list_files("uploads")`.
2. Gameplay / "edit this" / "clips" / "best parts" / "action only" / a length like "1.5 min" ->
   `make_montage(input, seconds=<their length or 90>, title=HOOK, game=...)`: every kill and fight in order, buy phase, walking,
   death cam and round-end screens cut (Gemini watches every second when connected). Shorts/Reels: add vertical=true, seconds 30-60.
   ONE moment ("best 15 sec", "last 10 sec", "1:10-1:30") -> `make_short` (`auto=true` with no times; `last_seconds` = the END).
   "Full video, no cuts" -> `edit_full`.
   User wants their photo/commentary -> add `face=true`.
3. Report: the file in exports/, the seconds used and why, the other good moments EXACTLY as the tool listed them.

## What makes a Short work
- Length: 15-35 s for gaming clips, max 60 s. Cut dead time (menus, buy phase, walking).
- First 1.5 s decides everything: start ON the action, never on a loading screen.
- Hook title: 2-5 words, CAPS, a promise or a number: "1v4 CLUTCH", "ONE TAP ONLY", "IS THIS LEGAL?".
- Captions always on (most people watch muted). Unclear speech stays in the captions marked (?), never cut.
- One idea per Short. Many good moments -> make_montage (all of them in order), or 3 separate Shorts.

## Weak footage
Say it honestly (e.g. "most of this clip is the buy phase") and suggest: a different part, a montage of the 3 best seconds-ranges,
or a commentary angle (narrate_script with the user's opinion).

## Never
Invent seconds, kills or files. Mirror/pitch-shift to dodge copyright (commentary is the honest way).
