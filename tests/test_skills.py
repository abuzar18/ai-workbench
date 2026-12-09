"""Instant skills: recognised in English, Hinglish, Hindi and Urdu; real tasks are never caught; actions go through the tools."""
import pytest
from workbench import skills, dispatch, jobs, access


@pytest.mark.parametrize("text,want", [
    ("pause the music", "pause"), ("gaana roko", "pause"), ("गाना रोको", "pause"), ("گانا روکو", "pause"),
    ("next song", "next"), ("agla gaana", "next"), ("अगला गाना", "next"), ("اگلا گانا", "next"),
    ("previous song", "previous"), ("pichla gaana", "previous"),
    ("volume up", "volume_up"), ("awaz badhao", "volume_up"), ("آواز بڑھاؤ", "volume_up"), ("आवाज़ कम करो", "volume_down"),
    ("mute", "mute"), ("play music", "play"), ("gaana lagao", "play"), ("Spotify chalao", "play"), ("गाना लगाओ", "play"),
    ("گانا لگاؤ", "play"), ("koi music lagao", "play"),
    ("what time is it?", "time"), ("time kya hai", "time"), ("aaj ki date kya hai", "date"),
    ("open notepad", "open"), ("notepad kholo", "open"), ("Open Spotify.", "play" if False else "open"),
])
def test_recognised(text, want):
    m = skills.match(text)
    assert m and m[0] == want, (text, m)


@pytest.mark.parametrize("text", [
    "open the report.docx and summarise it for my assignment", "play the latest video from MrBeast and review it",
    "write a song about rain", "what time does the bank close", "next week plan banao", "stop", "review my linkedin profile",
    "download this video and dub it in urdu", "open notepad and type my notes", "open report.docx", "notepad kholo aur likho",
])
def test_real_tasks_are_not_skills(text):
    assert skills.match(text) is None


def test_open_arg_and_reply_language():
    assert skills.match("please open google chrome") == ("open", "google chrome")
    assert skills.style("gaana lagao", None) == 1 and skills.style("गाना लगाओ", None) == 2 and skills.style("گانا لگاؤ", None) == 3
    assert skills.style("play music", "en") == 0


def test_dispatch_runs_skill_without_model_or_job_process(cfg, monkeypatch):
    pressed = []
    monkeypatch.setattr(skills, "_media", lambda c, a, t=1: pressed.append((a, t)))
    monkeypatch.setattr(skills, "spotify_state", lambda: "playing")
    orig = jobs.submit
    def no_runner(c, t, **k):
        assert k.get("spawn") is False, "a skill must not start a runner process"
        return orig(c, t, **k)
    monkeypatch.setattr(jobs, "submit", no_runner)
    r = dispatch.dispatch(cfg, "agla gaana", via_voice=True)
    assert r["reply"] == "Agla gaana laga diya." and pressed == [("next", 1)]
    assert jobs.read_job(cfg, r["id"])["used_model"].startswith("skill")
    r = dispatch.dispatch(cfg, "volume up")
    assert pressed[-1] == ("volume_up", 5)


def test_play_opens_spotify_in_background_when_off(cfg, monkeypatch):
    from workbench.tools import REGISTRY
    states = iter(["off", "paused", "paused"])
    monkeypatch.setattr(skills, "spotify_state", lambda: next(states, "paused"))
    monkeypatch.setattr(skills.time, "sleep", lambda s: None)
    opened, pressed = [], []
    monkeypatch.setitem(REGISTRY, "open_app", type("T", (), {"fn": staticmethod(lambda ctx, n, bg: opened.append((n, bg)))})())
    monkeypatch.setattr(skills, "_media", lambda c, a, t=1: pressed.append(a))
    assert "background" in skills.run(cfg, "play music")
    assert opened == [("spotify", True)] and pressed == ["play_pause"]


def test_pause_does_not_resume_already_paused_music(cfg, monkeypatch):
    pressed = []
    monkeypatch.setattr(skills, "_media", lambda c, a, t=1: pressed.append(a))
    monkeypatch.setattr(skills, "spotify_state", lambda: "paused")
    assert skills.run(cfg, "pause music") == "Paused." and pressed == []


def test_skill_respects_permissions_and_falls_back(cfg, monkeypatch):
    access.save(cfg, perms={**access.load(cfg)["perms"], "control": False})
    assert skills.run(cfg, "next song") is None                       # falls through: the normal path asks Allow/Deny
    access.save(cfg, perms={**access.load(cfg)["perms"], "control": True})
    monkeypatch.setattr(skills, "_media", lambda *a, **k: (_ for _ in ()).throw(OSError("no windows")))
    assert skills.run(cfg, "next song") is None                       # failure -> the agent handles it
    assert skills.run(cfg, "open totallyunknownapp123") is None       # not installed -> model


@pytest.mark.parametrize("text,want", [
    ("next gaana lagao", "next"), ("next song play karo", "next"), ("agla gaana chalao", "next"), ("skip karo", "next"),
    ("gaana change karo", "next"), ("pichla gaana lagao", "previous"), ("playlist like music lagao", "liked"),
    ("liked songs lagao", "liked"), ("play my liked songs", "liked"), ("meri liked songs wali playlist lagao", "liked"),
    ("wifi settings kholo", "settings"), ("open bluetooth settings", "settings"),
])
def test_user_reported_commands_now_match(text, want):
    assert skills.match(text)[0] == want


def test_settings_skill_opens_the_right_page_and_unknown_goes_on(cfg, monkeypatch):
    opened = []
    monkeypatch.setattr(skills, "_start_settings", lambda page: opened.append(page))
    assert skills.run(cfg, "wifi settings kholo") == "wifi settings khol di." and opened == ["network-wifi"]
    assert skills.run(cfg, "my account settings kholo") is None            # not in the table -> skill builder / model


def test_liked_songs_presses_play_and_verifies_the_change(cfg, monkeypatch):
    """Real run: 'success' was reported because the previous song kept playing. Now: page + Play click + a verified change."""
    uris, presses = [], []
    monkeypatch.setattr(skills, "_start_uri", lambda u: uris.append(u))
    monkeypatch.setattr(skills.time, "sleep", lambda s: None)
    monkeypatch.setattr(skills, "_press_green_play", lambda c, w=25.0: presses.append(w) or "colour")
    state = {"s": "playing", "t": "Old Artist - Old Song"}
    monkeypatch.setattr(skills, "spotify_state", lambda: state["s"])
    monkeypatch.setattr(skills, "spotify_title", lambda: state["t"])
    assert skills.run(cfg, "liked songs lagao") is None                    # same song still playing = NOT a success
    assert uris == ["spotify:collection:tracks"] and len(presses) == 2      # one retry, then the agent takes over
    def press(c, w=25.0):
        state["t"] = "Liked Artist - Liked Song"                           # the playlist really started
        return "colour"
    monkeypatch.setattr(skills, "_press_green_play", press)
    assert "Liked" in skills.run(cfg, "play my liked songs")


def test_green_play_button_found_by_colour_not_small_icons():
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (800, 500), (18, 18, 18))
    d = ImageDraw.Draw(img)
    d.ellipse((400, 350, 456, 406), fill=(30, 215, 96))                    # the big Play button (56 px, measured on the PC)
    d.rectangle((90, 250, 102, 262), fill=(30, 215, 96))                   # small green icon
    d.rectangle((600, 100, 640, 104), fill=(30, 215, 96))                  # thin 'now playing' bar
    x, y = skills.green_play_button(img)
    assert abs(x - 428) <= 2 and abs(y - 378) <= 2
    assert skills.green_play_button(Image.new("RGB", (300, 200), (18, 18, 18))) is None
