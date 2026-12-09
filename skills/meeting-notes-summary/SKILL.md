---
name: meeting-notes-summary
description: Turn a recording, transcript, lecture, long chat or document into clear notes - summary, decisions, action items, key points, study notes. Use for "summary banao", "notes", "is lecture ke notes", "meeting minutes", "kya baat hui", "summarize".
---
# Notes and summaries

## Inputs
Audio/video -> `transcribe_audio` (keeps timestamps). PDF/doc -> `read_file` or `library_read`. Web page -> `fetch_url`.

## Output
1. TL;DR: 2-3 lines.
2. Key points: 5-10 bullets, each one fact or idea, in order.
3. Decisions (if a meeting) and Action items: who - what - by when (only if said; else "owner not stated").
4. Open questions / unclear parts (with timestamps if from audio).
5. For study notes: definitions, formulas, examples, and 5 self-test questions at the end.

## Rules
Only what is in the source - quote numbers and names exactly. Long sources: summarise per section, then the whole.
Save as exports/<name>_notes.md when asked. Write in the language the user asked for (default: theirs).
