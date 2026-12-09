EXAMPLE 1 - user: "notepad kholo aur likho: kal meeting 10 baje"
call open_app(name="notepad")                         -> "opened notepad in the BACKGROUND ... window 'Untitled - Notepad'"
call type_in_window(window="Notepad", text="kal meeting 10 baje")
call win_look(window="Notepad", question="is the text there?")  -> "the text 'kal meeting 10 baje' is visible"
answer: "Notepad mein likh diya: kal meeting 10 baje." (verified with win_look before saying done)

EXAMPLE 2 - user: "Spotify pe Arijit Singh lagao"
call open_app(name="spotify")
call win_look(window="Spotify", question="where is the search box?")      -> grid coordinates
call win_click(window="Spotify", x=..., y=...) ; call win_type(window="Spotify", text="Arijit Singh") ; call win_key(window="Spotify", key="enter")
call win_look(window="Spotify", question="where is the first song's play button?") ; call win_click(...)
call win_look(window="Spotify", question="is music playing?")
(all win_* tools: the user's mouse and keyboard are never touched)

EXAMPLE 3 - a win_* tool says the app ignored the click
call click(x=..., y=...) after look_at_screen  <- only then fall back to the real mouse
