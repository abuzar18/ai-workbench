"""Instant skills: common PC commands answered WITHOUT the language model (milliseconds, no GPU, works while big tasks run).

`match(text)` recognises a short command in English, Hinglish/Roman Urdu, Hindi (Devanagari) or Urdu script and returns
(skill, argument); `run(cfg, text, lang)` executes it with the normal tools (so the Permissions panel and computer mode still
apply) and returns the spoken/written reply, or None when it is not a skill (or it could not be done): then dispatch gives it to
the model as before. Nothing here steals focus: apps open in the background, media keys work in any window.

Add a skill: a regex in SKILLS + a branch in `_do`. Keep patterns anchored and short so real tasks never get caught."""
from __future__ import annotations
import re
import time
from datetime import datetime
from .config import Config

MUSIC = r"(?:music|musik|song|songs|gaana|gana|gaane|gane|spotify|गाना|गाने|म्यूजिक|म्यूज़िक|گانا|گانے|میوزک|موسیقی)"
_F = re.I | re.U

SKILLS: list[tuple[str, re.Pattern]] = [
    ("pause", re.compile(rf"^(?:please\s+)?(?:pause|stop)\s+(?:the\s+)?{MUSIC}(?:\s+please)?$|^{MUSIC}\s+(?:roko|rok\s*do|band\s*karo|band\s*kar\s*do|pause\s*karo|रोको|रोक\s*दो|बंद\s*करो|روکو|روک\s*دو|بند\s*کرو)$", _F)),
    ("next", re.compile(r"^(?:next|agla|agli|agle|skip|अगला|اگلا)(?:\s+(?:wala|wali|one))?(?:\s+(?:song|songs|track|gaana|gana|gaane|गाना|گانا))?(?:\s+(?:lagao|laga\s*do|chalao|chala\s*do|bajao|play\s*karo|play|karo|kar\s*do|please|लगाओ|लगा\s*दो|चलाओ|बजाओ|करो|لگاؤ|لگا\s*دو|چلاؤ|بجاؤ|کرو))?$|^(?:gaana|gana|song|music)\s+(?:change|badlo|skip)(?:\s+(?:karo|kar\s*do))?$|^(?:skip|change)\s+(?:this\s+|the\s+)?(?:song|track)$", _F)),
    ("previous", re.compile(r"^(?:previous|prev|last|pichla|pichli|पिछला|پچھلا)(?:\s+(?:wala|wali|one))?(?:\s+(?:song|songs|track|gaana|gana|gaane|गाना|گانا))?(?:\s+(?:lagao|laga\s*do|chalao|chala\s*do|bajao|play\s*karo|play|karo|kar\s*do|please|लगाओ|लगा\s*दो|चलाओ|बजाओ|करो|لگاؤ|لگا\s*دو|چلاؤ|بجاؤ|کرو))?$|^(?:go\s+back|wapas)(?:\s+(?:song|gaana))?(?:\s+(?:lagao|laga\s*do|chalao|chala\s*do|bajao|play\s*karo|play|karo|kar\s*do|please|लगाओ|लगा\s*दो|चलाओ|बजाओ|करो|لگاؤ|لگا\s*دو|چلاؤ|بجاؤ|کرو))?$", _F)),
    ("liked", re.compile(r"^(?:play\s+|start\s+)?(?:my\s+|meri\s+|mera\s+|mere\s+)?(?:liked|like|like\s*kiye\s*hue|favourite|favorite|pasandida|pasand\s*wale|लाइक\s*किए\s*हुए|लाइक्ड|پسندیدہ)\s+(?:songs?|music|gaane|gane|gaana|playlist|tracks?|गाने|گانے)(?:\s+(?:playlist|wali\s+playlist|ki\s+playlist))?(?:\s+(?:lagao|laga\s*do|chalao|chala\s*do|bajao|play\s*karo|play|karo|kar\s*do|please|लगाओ|लगा\s*दो|चलाओ|बजाओ|करो|لگاؤ|لگا\s*دو|چلاؤ|بجاؤ|کرو))?$|^(?:playlist|प्लेलिस्ट)\s+(?:liked|like|लाइक)\s+(?:music|songs|gaane)?(?:\s+(?:lagao|laga\s*do|chalao|chala\s*do|bajao|play\s*karo|play|karo|kar\s*do|please|लगाओ|लगा\s*दो|चलाओ|बजाओ|करो|لگاؤ|لگا\s*دو|چلاؤ|بجاؤ|کرو))?$|^(?:liked|like)\s+(?:music|songs)\s+(?:ki\s+)?playlist(?:\s+(?:lagao|laga\s*do|chalao|chala\s*do|bajao|play\s*karo|play|karo|kar\s*do|please|लगाओ|लगा\s*दो|चलाओ|बजाओ|करो|لگاؤ|لگا\s*دو|چلاؤ|بجاؤ|کرو))?$", _F)),
    ("volume_up", re.compile(r"^(?:volume|sound)\s+(?:up|louder|increase)$|^(?:turn\s+(?:it|the\s+volume)\s+up|louder)$|^(?:awaz|awaaz|aawaz|volume)\s+(?:badhao|barhao|tez\s+karo|oonchi\s+karo|zyada\s+karo)$|^आवाज़?\s+(?:बढ़ाओ|तेज़?\s+करो)$|^آواز\s+(?:بڑھاؤ|تیز\s+کرو)$", _F)),
    ("volume_down", re.compile(r"^(?:volume|sound)\s+(?:down|lower|decrease)$|^(?:turn\s+(?:it|the\s+volume)\s+down|quieter)$|^(?:awaz|awaaz|aawaz|volume)\s+(?:kam\s+karo|dheemi\s+karo|ghatao)$|^आवाज़?\s+(?:कम|धीमी)\s+करो$|^آواز\s+(?:کم|دھیمی)\s+کرو$", _F)),
    ("mute", re.compile(r"^(?:mute|unmute)(?:\s+(?:the\s+)?(?:sound|volume|pc|computer))?$|^(?:awaz|awaaz)\s+band\s+karo$|^आवाज़?\s+बंद\s+करो$|^آواز\s+بند\s+کرو$", _F)),
    ("play", re.compile(rf"^(?:please\s+)?(?:play|start|resume|put\s+on)\s+(?:some\s+|the\s+)?{MUSIC}(?:\s+please)?$|^(?:koi\s+|kuch\s+)?{MUSIC}\s+(?:lagao|laga\s*do|chalao|chala\s*do|bajao|baja\s*do|on\s*karo|kholo|लगाओ|लगा\s*दो|चलाओ|बजाओ|لگاؤ|لگا\s*دو|چلاؤ|بجاؤ)$", _F)),
    ("time", re.compile(r"^(?:what(?:'s|\s+is)\s+the\s+time|what\s+time\s+is\s+it|time\s+(?:kya|kia)\s+(?:hai|hua)|(?:abhi\s+)?kitne\s+baje\s+(?:hain|hai)|(?:टाइम|समय)\s+क्या\s+(?:है|हुआ)|कितने\s+बजे\s+(?:हैं|है)|کیا\s+وقت\s+ہوا?\s*(?:ہے)?|ٹائم\s+کیا\s+(?:ہے|ہوا))\??$", _F)),
    ("date", re.compile(r"^(?:what(?:'s|\s+is)\s+(?:the\s+date|today'?s\s+date)(?:\s+today)?|aaj\s+(?:ki\s+)?(?:date|tareekh|tarikh)\s+(?:kya|kia)\s+hai|आज\s+(?:की\s+)?(?:तारीख|डेट)\s+क्या\s+है|آج\s+(?:کی\s+)?تاریخ\s+کیا\s+ہے)\??$", _F)),
    ("settings", re.compile(r"^(?:please\s+)?(?:open\s+)?(?:the\s+|my\s+)?([a-z][a-z -]{1,24}?)\s+(?:settings?|setting)(?:\s+(?:kholo|khol\s*do|open\s*karo|open|dikhao|खोलो|کھولو))?$", _F)),
    ("open", re.compile(r"^(?:please\s+)?(?:open|launch|start|run)\s+([a-z0-9][a-z0-9 .+&'-]{1,30}?)(?:\s+app)?(?:\s+please)?$|^([a-z0-9][a-z0-9 .+&'-]{1,30}?)\s+(?:kholo|khol\s*do|open\s*karo|chalao|chala\s*do|start\s*karo|खोलो|चलाओ|کھولو|چلاؤ)$", _F)),
]

REPLIES = {
    "pause": ("Paused.", "Ruk gaya.", "रोक दिया।", "روک دیا۔"),
    "next": ("Next song.", "Agla gaana laga diya.", "अगला गाना लगा दिया।", "اگلا گانا لگا دیا۔"),
    "previous": ("Previous song.", "Pichla gaana laga diya.", "पिछला गाना लगा दिया।", "پچھلا گانا لگا دیا۔"),
    "volume_up": ("Volume up.", "Awaz badha di.", "आवाज़ बढ़ा दी।", "آواز بڑھا دی۔"),
    "volume_down": ("Volume down.", "Awaz kam kar di.", "आवाज़ कम कर दी।", "آواز کم کر دی۔"),
    "mute": ("Done.", "Ho gaya.", "हो गया।", "ہو گیا۔"),
    "play": ("Playing music on Spotify in the background.", "Spotify par gaana background mein laga diya.",
             "Spotify पर गाना बैकग्राउंड में लगा दिया।", "Spotify پر گانا بیک گراؤنڈ میں لگا دیا۔"),
    "liked": ("Playing your Liked Songs on Spotify in the background.", "Liked songs ki playlist background mein laga di.",
              "लाइक किए हुए गाने बैकग्राउंड में लगा दिए।", "پسندیدہ گانے بیک گراؤنڈ میں لگا دیے۔"),
    "settings": ("Opened {0} settings.", "{0} settings khol di.", "{0} सेटिंग्स खोल दी।", "{0} سیٹنگز کھول دی۔"),
    "playing": ("Music is already playing.", "Gaana pehle se chal raha hai.", "गाना पहले से चल रहा है।", "گانا پہلے سے چل رہا ہے۔"),
    "open": ("Opened {0} in the background.", "{0} background mein khol diya.", "{0} बैकग्राउंड में खोल दिया।", "{0} بیک گراؤنڈ میں کھول دیا۔"),
    "time": ("It is {0}.", "Abhi {0} baje hain.", "अभी {0} बजे हैं।", "ابھی {0} بجے ہیں۔"),
    "date": ("Today is {0}.", "Aaj {0} hai.", "आज {0} है।", "آج {0} ہے۔"),
}
SETTINGS = {"wifi": "network-wifi", "wi fi": "network-wifi", "wi-fi": "network-wifi", "internet": "network-status", "network": "network-status",
            "bluetooth": "bluetooth", "display": "display", "screen": "display", "brightness": "display", "sound": "sound", "audio": "sound",
            "volume": "sound", "night light": "nightlight", "battery": "batterysaver", "power": "powersleep", "update": "windowsupdate",
            "windows update": "windowsupdate", "apps": "appsfeatures", "mic": "privacy-microphone", "microphone": "privacy-microphone",
            "camera": "privacy-webcam", "webcam": "privacy-webcam", "wallpaper": "personalization-background",
            "background": "personalization-background", "airplane mode": "network-airplanemode", "printer": "printers",
            "printers": "printers", "mouse": "mousetouchpad", "touchpad": "devices-touchpad", "keyboard": "typing", "date": "dateandtime",
            "time": "dateandtime", "language": "regionlanguage", "storage": "storagesense", "notifications": "notifications",
            "display language": "regionlanguage", "vpn": "network-vpn", "hotspot": "network-mobilehotspot", "themes": "themes",
            "taskbar": "taskbar", "default apps": "defaultapps", "startup": "startupapps", "startup apps": "startupapps"}
HINGLISH = re.compile(r"\b(karo|kar\s*do|lagao|chalao|kholo|roko|gaana|gana|awaz|awaaz|kya|hai|baje|aaj|agla|pichla|badhao|kam)\b", re.I)


def _norm(text: str) -> str:
    t = re.sub(r"[\s]+", " ", (text or "").strip().lower())
    return t.strip(" .!?,،۔।")


COMPLAINT = re.compile(r"\b(nai|nahi|nahin|nhi|na|not|didn'?t|didnt|doesn'?t|isn'?t|never|still|abhi bhi|phir bhi|wrong|galat)\b.{0,25}"
                       r"\b(ho[ay]?|hu[ae]|chal[aie]?|chal raha|play(ed|ing)?|bad?j[ae]|work(ed|ing)?|kaam|lag[ae]|started|being)\b|"
                       r"\b(ho[ay]?|hu[ae]|chal[aie]|played|worked|laga)\s+(nai|nahi|nahin|nhi)\b|नहीं|نہیں", re.I)
LIKED_LOOSE = re.compile(r"^(?:(?:i\s+said\s+)?(?:to\s+|please\s+)?(?:play|start|lagao|chalao)\s+)?(?:my\s+|meri\s+|mere\s+)?(?:liked|like)\s+"
                         r"(?:\w{3,6}\s+)?(?:playlist|songs?|music|gaane|gane)(?:\s+(?:playlist|lagao|laga\s*do|chalao|chala\s*do|play|karo))*$", re.I)


def is_complaint(text: str) -> bool:
    """'nai hoa play', 'liked playlist nai chali', 'is not being played': the LAST action failed. Never answer that with a canned
    skill reply (real chat: a saved skill said 'chal raha hai' three times while nothing played); the agent must look and fix it."""
    return bool(COMPLAINT.search(_norm(text)))


def match(text: str) -> tuple[str, str] | None:
    t = _norm(text)
    if not t or len(t) > 60 or is_complaint(t):
        return None
    if LIKED_LOOSE.match(t):                          # typos seen in real chats: 'play liked aong playlist'
        return "liked", ""
    for name, rx in SKILLS:
        m = rx.match(t)
        if m:
            arg = next((g for g in m.groups() if g), "") if m.groups() else ""
            if name == "open" and re.search(r"\b(and|then|aur|phir|or|with|to|ke|ki|ka|mein|me|par|for|file|folder|link|page|website)\b|\.\w{2,4}$", arg):
                return None                           # "open notepad and type ..." / "open report.docx" are real tasks
            return name, arg.strip()
    return None


def style(text: str, lang: str | None) -> int:
    """0 English, 1 Roman Hinglish/Urdu, 2 Hindi (Devanagari), 3 Urdu script: reply the way the user spoke/wrote."""
    if re.search(r"[ऀ-ॿ]", text):
        return 2
    if re.search(r"[؀-ۿ]", text):
        return 3
    if HINGLISH.search(text) or (lang or "en")[:2] in ("hi", "ur", "pa"):
        return 1
    return 0


def _reply(key: str, text: str, lang: str | None, *fmt) -> str:
    return REPLIES[key][style(text, lang)].format(*fmt)


# ------------------------------------------------------------------ actions (through the registered tools)
def _ctx(cfg: Config):
    from .tools.base import Ctx
    return Ctx(cfg, None)


def _media(cfg: Config, action: str, times: int = 1) -> None:
    from .tools import REGISTRY
    REGISTRY["media_key"].fn(_ctx(cfg), action, times)


def spotify_state() -> str:
    """'off' (not running), 'paused' or 'playing'. Spotify's window title is 'Spotify Premium/Free' when paused and
    'Artist - Song' while playing. Windows only; elsewhere 'unknown'."""
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return "unknown"
    if not hasattr(ctypes, "windll"):
        return "unknown"
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    titles: list[str] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        n = u.GetWindowTextLengthW(hwnd)
        if n:
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            h = k.OpenProcess(0x1000, False, pid.value)
            if h:
                buf, size = ctypes.create_unicode_buffer(520), wintypes.DWORD(520)
                if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) and buf.value.lower().endswith("spotify.exe"):
                    t = ctypes.create_unicode_buffer(n + 1)
                    u.GetWindowTextW(hwnd, t, n + 1)
                    titles.append(t.value)
                k.CloseHandle(h)
        return True
    u.EnumWindows(each, 0)
    real = [t for t in titles if t and t not in ("Default IME", "MSCTFIME UI", "GDI+ Window (Spotify.exe)")]
    if not real:
        return "off"
    return "paused" if any(t.lower().startswith("spotify") for t in real) else "playing"


def _play(cfg: Config) -> str:
    from .tools import REGISTRY
    st = spotify_state()
    if st == "playing":
        return "playing"
    if st == "off":
        REGISTRY["open_app"].fn(_ctx(cfg), "spotify", True)
        for _ in range(20):                           # Spotify needs a moment before it accepts the play key
            time.sleep(0.5)
            if spotify_state() == "paused":
                break
        time.sleep(1.0)
    _media(cfg, "play_pause")
    return "play"


def _start_uri(uri: str) -> None:
    import os
    if not hasattr(os, "startfile"):
        raise OSError("needs Windows")
    from .tools import screen
    prev = screen._foreground()
    os.startfile(uri, "open", show_cmd=screen.SW_SHOWNOACTIVATE)
    screen.keep_user_focus(prev, "spotify", timeout=4.0)


def _start_settings(page: str) -> None:
    import os
    if not hasattr(os, "startfile"):
        raise OSError("needs Windows")
    os.startfile("ms-settings:" + page, "open", show_cmd=4)


def spotify_title() -> str:
    """Spotify's main window title ('Spotify Premium' = paused, 'Artist - Song' = playing), '' when not running."""
    try:
        from .tools import screen
        return screen._win("spotify").window_text() or ""
    except Exception:
        return ""


def green_play_button(img) -> tuple[int, int] | None:
    """Centre (window pixels) of Spotify's big round green Play button: the largest roughly square blob of Spotify green
    (#1ED760). Measured on the PC: a 56x56 blob, ~2300 px; the other green bits (icons, the 'playing' bars) are < 250 px."""
    import numpy as np
    a = np.asarray(img.convert("RGB")).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mask = ((g > 170) & (r < 90) & (b < 140) & (g - r > 100)).astype("uint8")
    try:
        import cv2
        n, _, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
        best = None
        for i in range(1, n):
            x, y, w, h, area = stats[i]
            if area >= 600 and 0.75 <= w / max(h, 1) <= 1.33 and area >= 0.6 * w * h and (best is None or area > best[0]):
                best = (area, int(cent[i][0]), int(cent[i][1]))
        return (best[1], best[2]) if best else None
    except ImportError:
        ys, xs = np.nonzero(mask)
        return (int(xs.mean()), int(ys.mean())) if len(xs) >= 600 else None


def _press_green_play(cfg: Config, wait_s: float = 25.0) -> str:
    """Press the playlist Play button in the background: colour detection (exact, no model) -> posted click (mouse untouched).
    Verified on the PC: the posted click starts Liked Songs. A cold start draws the page only after ~14 s (measured), so poll
    for the button. Falls back to the vision tool when the colour never shows."""
    from .tools import background as bg, screen
    end = time.time() + wait_s
    while True:
        try:
            hwnd = int(screen._win("spotify").handle)
            img, rect = bg._capture(hwnd)
            if (pt := green_play_button(img)) is not None:
                bg._post_click(hwnd, rect[0] + pt[0], rect[1] + pt[1])
                return "colour"
        except (LookupError, RuntimeError):
            pass                                          # window not there / not drawable yet
        if time.time() > end:
            break
        time.sleep(1.0)
    from .llm import Ollama
    from .tools import Ctx, REGISTRY
    REGISTRY["win_click_element"].fn(Ctx(cfg, Ollama(cfg)), "spotify", "the big round green Play button at the top of the Liked Songs playlist (not a single song)")
    return "vision"


def _liked(cfg: Config) -> str:
    """Liked Songs, verified. Real run: the old version reported success because SOMETHING was playing (the previous song kept
    playing). Spotify has no public way to start Liked Songs without its Web API, so: open the Liked Songs page in the background,
    press the playlist's big Play button (found by its colour, clicked with a posted message: mouse untouched), then
    check that playback started or the song changed. Otherwise raise -> the agent takes over."""
    from .tools import screen
    before_state, before_title = spotify_state(), spotify_title()
    prev = screen._foreground()
    _start_uri("spotify:collection:tracks")
    time.sleep(1.0)
    if prev and screen._foreground() != prev:              # Spotify jumped to the front on a cold start: hand focus back
        screen.keep_user_focus(prev, "spotify", timeout=1.0)
    for attempt in range(2):                               # the page may still be drawing on the first try
        _press_green_play(cfg, 25.0 if attempt == 0 else 5.0)
        for _ in range(8):
            time.sleep(0.5)
            st, title = spotify_state(), spotify_title()
            if st == "playing" and (before_state != "playing" or title != before_title):
                return "liked"
    raise RuntimeError("Liked Songs page opened but playback did not start or change")


def _open(cfg: Config, name: str) -> str | None:
    from .tools import screen, REGISTRY
    apps = cfg.computer.apps
    key = screen._app_key(name, apps)
    if key not in apps and not screen._start_menu_shortcut(name):
        return None                                   # not an installed app (a website, a file...): let the model handle it
    REGISTRY["open_app"].fn(_ctx(cfg), name, True)
    return key


def _do(cfg: Config, skill: str, arg: str) -> tuple[str, tuple]:
    if skill in ("pause", "next", "previous", "volume_up", "volume_down", "mute"):
        if skill == "pause" and spotify_state() == "paused":
            return "pause", ()
        action = {"pause": "play_pause", "mute": "mute"}.get(skill, skill)
        _media(cfg, action, 5 if skill.startswith("volume") else 1)
        return skill, ()
    if skill == "play":
        return _play(cfg), ()
    if skill == "liked":
        return _liked(cfg), ()
    if skill == "time":
        return "time", (datetime.now().strftime("%I:%M %p").lstrip("0"),)
    if skill == "date":
        return "date", (datetime.now().strftime("%A, %d %B %Y"),)
    if skill == "settings":
        page = SETTINGS.get(re.sub(r"\s+", " ", arg.strip().lower()))
        if not page:
            raise LookupError(arg)
        _start_settings(page)
        return "settings", (arg.strip(),)
    if skill == "open":
        key = _open(cfg, arg)
        if key is None:
            raise LookupError(arg)
        return "open", (key,)
    raise LookupError(skill)


NEEDS_CONTROL = {"pause", "next", "previous", "volume_up", "volume_down", "mute", "play", "liked", "open", "settings"}


def run(cfg: Config, text: str, lang: str | None = None) -> str | None:
    """The reply if `text` is an instant skill that worked; None means 'not a skill here, use the model'."""
    if is_complaint(text):
        return None                                   # 'nai hoa play': the agent looks at what went wrong and fixes it
    m = match(text)
    if not m:
        from . import skillbook                        # skills the assistant built itself
        return skillbook.run_learned(cfg, text, lang)
    skill, arg = m
    from . import access
    if skill in NEEDS_CONTROL and not access.perm(cfg, "control"):
        return None                                   # the normal path asks for permission with Allow/Deny
    try:
        key, fmt = _do(cfg, skill, arg)
    except Exception:
        return None                                   # anything odd: the agent does it properly (it can look and retry)
    return _reply(key, text, lang, *fmt)
