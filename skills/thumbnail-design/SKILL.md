---
name: thumbnail-design
description: Design YouTube thumbnails and cover images - prompt for generate_image (ComfyUI), composition, text, faces, colours, A/B ideas. Use for "thumbnail banao", "cover image", "poster", "YouTube thumbnail".
---
# Thumbnail design

## Rules that get clicks
- ONE subject, big (face or object fills 40-60% of the frame), readable at phone size.
- Max 3-4 words of text, huge, high contrast (white/yellow with a thick black outline). Text must not repeat the title.
- Emotion: surprised/excited face, or a clear "before vs after".
- Contrast: bright subject on a darker or blurred background; complementary colours (orange/teal, yellow/purple).

## With the tools
1. Ask yourself what the video promises in 3 words.
2. `generate_image(prompt=..., width=1344, height=768)` (16:9) - write the prompt in English:
   subject + action + emotion + background + light + style, e.g. "close-up of a shocked young gamer with glasses, neon purple
   and orange rim light, blurred futuristic shooter map behind, high contrast, cinematic, sharp focus, no text".
   Never ask the image model for text: it misspells it.
3. The user's own face: `gallery_list` (gallery/me) - describe it in the prompt or suggest using the real photo.
4. Give 2 variants (different emotion or colour) so the user can A/B test.

## Report
The image paths, the 3-4 words to put on top, and which variant you would pick and why.
