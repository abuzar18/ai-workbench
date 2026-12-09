# Reaction video prompt library

Copy a prompt, fill the <...> parts with what you SAW in the video (seconds, box position, light), and send it to the engine.
Researched 2026-11-21. Prices and models change: check before a big run.

## Words you need (what editing actually is)

| Term | What it means | In a reaction video |
|---|---|---|
| Cut / jump cut | remove a piece, join the rest | cut silences, "umm", dead air between reactions |
| Punch-in zoom | scale up 110-130% for a moment | on the reactor's face at the big reaction |
| J-cut / L-cut | sound starts before / continues after the picture changes | reactor's "WHAT?!" starts over the clip |
| Pause-and-react | freeze or pause the content, the reactor talks, content resumes | the core rhythm of a reaction video |
| B-roll | extra footage over the voice | screenshots, memes, proof of what they said |
| Overlay / PiP | a second picture on top (corner box, bubble) | what the user does NOT want for his avatar |
| Mask / rotoscope | outline of one object per frame | the reactor's body, so only he is replaced |
| Tracking | follow a point or a box over time | keep the replacement glued to the head and body |
| Compositing | layer pieces into one picture | paste the replaced webcam box back into the frame |
| Relight / color match | make light direction, color and shadows agree | the avatar must take the room's light |
| Face swap | only the face changes, body and clothes stay | fastest, keeps the original body and outfit |
| Character swap (replace) | the whole person changes, scene stays | the user's own body, outfit and face in his place |
| Motion transfer (move) | a new clip of the avatar copying the moves, new scene | when the background should change too |
| Lip-sync | re-time mouth shapes to an audio track | after the swap, to the user's voice |

## Engines (best first)

| Need | Engine | Notes |
|---|---|---|
| Replace the person, keep everything else | **MiniMax Recast** (`minimax/h3-max/recast` on fal) | keeps motion, camera, cuts and sound; reference image(s) of the user |
| Same, open-source weights | **Wan 2.2 Animate - Replace** (`fal-ai/wan/v2.2-14b/animate/replace`, or ComfyUI "Wan2.2 Animate: Automatic Character Replacement") | keeps scene lighting/colour; 480p-720p, short chunks; 14B is heavy for 8 GB (GGUF + offload = slow) |
| Short shot swapped by a written instruction | **Kling O3 Edit** | 3-15 s, >= 720 px, up to 4 reference images, keep audio |
| New clip copying the moves | Kling 3.0 Motion Control / Runway Act-Two / Wan Animate - Move | not a replacement: the scene changes |
| Lip-sync afterwards | LatentSync 1.6 (local), Kling / Sync lip-sync (hosted) | run on the replaced clip with the final voice |
| Restyle or relight only | Runway Aleph 2 | weak for putting a specific person in |

Swaps keep the ORIGINAL voice. For the user's voice: make the voice track (ElevenLabs clone, see docs/AVATAR_VIDEO_PLAN.md),
then run the lip-sync pass.

---

## Prompt 1: replace the reactor (main prompt)

Do NOT place my avatar as a side overlay, picture-in-picture box or corner inset. REPLACE the person who appears inside the
reaction video with my avatar.
1. Detect the on-screen reactor (the person reacting) in every frame and track them through the whole clip.
2. Replace that person's face and body with my avatar at the SAME position, scale and framing: my avatar occupies exactly the
   space the original person occupied.
3. Match the original person's head movements, facial expressions, lip movements and gestures frame by frame, so my avatar is
   the one reacting.
4. Lip-sync my avatar to the audio / voiceover track.
5. Match the lighting, colour grading, shadows and camera angle of the original scene so the replacement blends in. No visible
   edges, halos or flicker.
6. Keep everything else unchanged: background, the content being reacted to, captions, on-screen text, audio and timing.
7. Do NOT add any extra avatar window, border or split screen. Only ONE person on screen, and that person is my avatar.
8. Output: 9:16 vertical (Shorts), 1080x1920, same duration as the source.
9. If the reactor leaves the frame or is partially hidden (hand over the face, a cup, a mic, turned away), keep the avatar hidden
   the same way and bring it back when they return: never invent a person where there was none, never show a half-made face.
10. If there are several people, replace only <the reactor: left / right / the one with the headset>; leave the others as they are.
11. Keep my identity identical in every frame: same face shape, skin tone, hair, beard, outfit <describe> across all chunks.

## Prompt 2: reactor inside a webcam box (most reaction videos)

The reactor sits in a webcam box at <top-right, x=.., y=.., w=.., h=..> from <0:00> to <end>. Work ONLY inside that box: crop it,
replace the person with my avatar (Prompt 1 rules 2-5 and 9), then paste the box back at the exact same pixels. The content
outside the box (the video being reacted to, captions, logos) must stay byte-for-byte the same. Keep the box border, shadow and
rounded corners as they were.

## Prompt 3: full-frame reactor (talking-head style)

The reactor fills the frame <waist-up / head and shoulders>. Replace the person only (mask = their body and hair); keep the room,
furniture, lights, screen glow on the face and the camera's handheld shake. Match the key light from <left/right/front> and the
colour temperature <warm/cool>. Keep the clothes as <their clothes | my outfit: ...>.

## Prompt 4: face swap only (keep body and outfit)

Swap only the face of the reactor with my face from the reference photos. Keep their body, hands, clothes, hair line if it hides
the forehead, and every expression and mouth shape. Match skin tone at the neck line; no colour seam at the jaw or ears.

## Prompt 5: lip-sync pass (after the swap)

Re-sync the mouth of the person in this clip to <voice.wav>. Change only the lower face (lips, jaw, cheeks); keep head motion,
eyes, blinks, expression and everything else. Closed mouth on silence, clear consonants (p, b, m close the lips).

## Prompt 6: blend fix pass (when edges, halos or flicker show)

The replaced person shows <a halo around the hair / flicker on the face / wrong shadow / different colour from the room> at
<0:03-0:05>. Fix only that: feather the mask edge 2-4 px, match the colour grade and grain of the background, add the contact
shadow on <the chair / the desk>, and keep the face stable from frame to frame. Change nothing else.

## Prompt 7: chunking (long videos)

Split the source into <8> s chunks with 0.5 s overlap. Use the SAME avatar reference images, the same prompt and the same seed
for every chunk. Cross-fade the overlaps by 0.5 s so the face and light do not jump. Re-check the first frame of each chunk
against the last frame of the previous one.

## Prompt 8: the reaction EDIT itself (after the swap)

Edit this reaction video for <YouTube Shorts / long-form>:
- Hook in the first 1.5 s: start on the biggest reaction (the "WHAT?!" moment), then rewind to the content.
- Rhythm: content plays -> pause or slow-down -> reactor speaks (3-8 s) -> content resumes. Never more than ~8 s of content
  without a reaction, never more than ~10 s of only talking.
- Cut silences, fillers and repeated lines (jump cuts), but keep real laughs and gasps.
- Punch-in zoom 115-125% on the reactor at each big reaction; quick zoom-out back. Max one zoom per 4-5 s.
- J-cut the reactor's first word over the end of the content clip.
- Captions: the reactor's words, big, 2-4 words per line, key word coloured; keep the original content's subtitles as they are.
- SFX only on the 2-3 biggest moments (whoosh on a zoom, a "vine boom" on a shock); music bed under 15% when someone speaks.
- End on a question to the viewer, not "like and subscribe".
- 9:16 1080x1920 for Shorts; the reacted content stays readable (scale, do not crop away its key part).

## Prompt 9: horizontal source to 9:16 without split screen

The source is 16:9 with the reactor in a box. Make 9:16 with ONE person on screen: content scaled to fill the top <60%> with the
replaced reactor box placed <lower-right corner of the content, inside the frame> at the same size relative to the content. No
second panel, no blurred bars with a duplicate face. Captions in the lower third, clear of the reactor's face.

## Prompt 10: quality check (run on every output)

Watch the whole output and list problems with timestamps: identity drift (does not look like me), face or hands warping, halo or
visible mask edge, flicker, lighting that does not match the room, lips out of sync by more than ~2 frames, a second person or an
extra avatar box, content / captions / audio changed, wrong length or not 1080x1920. Give "PASS" only when none are found;
otherwise name the chunk to redo and the fix prompt (Prompt 6).

## Negative prompt (paste into every swap)

side overlay, picture-in-picture, corner bubble, split screen, second person, extra limbs, warped hands, melted face, face
flicker, halo, visible mask edge, colour seam, identity drift, outfit change, text changed, captions removed, background changed,
cartoon look (unless asked), plastic skin, dead eyes
