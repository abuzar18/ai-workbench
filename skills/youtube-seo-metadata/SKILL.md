---
name: youtube-seo-metadata
description: Write YouTube titles, descriptions, tags, hashtags and chapters that rank and get clicks, in English, Urdu or Hinglish. Use for "title likho", "description banao", "tags", "SEO for my video", "hashtags".
---
# YouTube SEO and metadata

## Inputs
What the video is about (from the user, the transcript via `transcribe_audio`, or a YouTube link via the youtube connector if
connected). Check what ranks now: `research("<topic> youtube")` - look at titles of popular videos, do not copy them.

## Output (always all of these)
1. 5 title options, <= 60 characters, main keyword in the first 3 words, one with a number, one with a question,
   one in Roman Urdu/Hinglish if the audience is Pakistani/Indian. No fake clickbait.
2. Description: first 2 lines = the hook + main keyword (shown above "more"); then 3-5 lines on what is inside;
   chapters if longer than 2 minutes (`0:00 Intro` format, from real timestamps only); links placeholder [ADD: links].
3. 10-15 tags: exact keyword, variations, game/topic name, creator-style tags. No unrelated trending tags.
4. 3-5 hashtags (first 3 show above the title). #Shorts for Shorts.
5. Best upload time suggestion for the audience's time zone (Pakistan: evenings 7-10 pm PKT) - say it is a heuristic.

Save it with write_file as exports/<video>_metadata.md when asked.
