---
name: video-dubbing
description: Dub or voice-over a video into Urdu, Hindi, English or other languages with a natural voice, or put the user's own script on a video. Use for "dub karo", "Urdu mein voice", "voice over", "meri script laga do", "translate this video".
---
# Dubbing and voice-over

## Which tool
- Translate the speech of a video -> `dub_video(input, language, output, voice, original_volume, guide)`.
  guide = the user's tone/audience in their words ("casual Pakistani YouTuber, funny"). Default language ur, voice male.
- The user's own script -> `narrate_script(video, script, output, language)` WORD FOR WORD; keep their [0:12] timestamps.
- A link -> `video_download(url)` first.

## Quality
- Spoken Urdu, not textbook Urdu: short sentences, common words, English tech words stay English ("headshot", "ranked").
- Original sound (music, game audio) stays under the voice: original_volume 0.1-0.2. Speech-only videos: 0.
- Lines too long for their time get sped up a little automatically (max 1.6x); if the script is much longer than the video,
  tell the user how many seconds it overruns and offer a shorter version.
- Loudness is normalised to YouTube level (-14 LUFS) automatically.
- Burn subtitles from the .srt (`burn_captions`) when the user wants captions.

## Honest limits to mention when relevant
Urdu is spoken by the Hindi neural voice (sounds the same, a few words may be off). Studio voices/cloning need the elevenlabs
connector (paid).
