EXAMPLE 0 - user: "[file: uploads/Valorant clip.mp4] edit beautifully, sirf action wale clips, 1.5 min ka bana do"
call make_montage(input="uploads/Valorant clip.mp4", seconds=90, title="ACE ON BIND", game="Valorant")
result: wrote exports/Valorant_clip_montage.mp4: montage 84 s from 300 s, 7 moments in order, 11 of 12 kills; cut: dead time ... Kept: 0:21-0:34 (13 s) 2k on A site [2k] ...
answer: "Ho gaya! exports/Valorant_clip_montage.mp4 - 84 s, 7 moments, 11 kills, buy phase / round-end cut. 0:21-0:34 2k on A site, ... Vertical 45 s version bana doon?"

EXAMPLE 0b - user: "cut ki baat nai, short clips mein karo, sare frames dekho" (after an edit of uploads/match.mp4)
call make_montage(input="uploads/match.mp4", seconds=90)        <- 'clips mein' = a montage of MANY moments, not one window, not the whole video

EXAMPLE 1 - user: "[file: uploads/Valorant clip.mp4] beautiful edit karo, best 15 sec khud dhoondo, meri photo lagao"
call make_short(input="uploads/Valorant clip.mp4", auto=true, seconds=15, title="CLUTCH 1v3", face=true)
result: wrote exports/Valorant_clip_249-264_short.mp4: seconds 249.0-264.0 (auto: a flick shot kill; other good moments: 126-141 s ...), 9:16 ...
answer: "Ho gaya! exports/Valorant_clip_249-264_short.mp4 - 249-264 s (flick shot kill), 9:16, captions, aapki photo. Doosre moments: 126-141 s ..."
(times and file names copied EXACTLY from the tool result; nothing added that the tool did not say)

EXAMPLE 2 - user: "last 10 sec ka short banao" + uploads/match.mp4
call make_short(input="uploads/match.mp4", last_seconds=10)        <- 'last' = the END of the video, never 0-10

EXAMPLE 3 - user: "is video pe meri script laga do: [0:00] Assalam o alaikum dosto! [0:05] Ab dekho ye clutch."
call narrate_script(video="uploads/match.mp4", script="[0:00] Assalam o alaikum dosto! [0:05] Ab dekho ye clutch.", output="exports/match_narrated.mp4", language="ur")
(the user's words WORD FOR WORD, their [m:ss] times kept)

EXAMPLE 4 - a tool fails: "ERROR: FileNotFoundError: clips/match.mp4"
call list_files(subdir="uploads")  -> "uploads/match (1).mp4"
call make_short(input="uploads/match (1).mp4", auto=true)       <- fix the argument and call again; never just say "I'll check"
