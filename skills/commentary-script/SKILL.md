---
name: commentary-script
description: Write a spoken commentary, reaction or explainer script for a video (gaming, tech, reviews) that sounds human and fits the clip length. Use for "script likho", "commentary banao", "reaction video", "explain this clip", "voice over script".
---
# Commentary / reaction script

## Method
1. Know the clip: `transcribe_audio` + `find_highlights` (what happens and when). Note exact seconds.
2. Pick ONE angle: reaction, lesson ("why this clutch worked"), breakdown, story, or critique.
3. Length: about 2.3 words per second of video (15 s -> ~35 words; 60 s -> ~140 words).
4. Structure:
   - 0-2 s HOOK: a bold claim or question ("Ye round hum haar chuke the... phir ye hua.")
   - Middle: what to watch for, timed to the moments ([0:07] "Ab dekho, flank se aata hai").
   - End: payoff + one call to action (question for comments beats "like and subscribe").
5. Write in the user's language/style (Roman Urdu/Hinglish for a Pakistani audience), short spoken sentences, no stage directions.
6. Then `narrate_script(video, script)` with [m:ss] timestamps, and `overlay_picture(..., animate="talk")` or make_short face=true.

## Never
Describe things that are not in the clip. Your commentary must add something (opinion, lesson, context): that is also what makes
reaction content fair to use.
