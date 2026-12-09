"""Use YOUR Chrome logins in the agent browser.

Chrome (v136+) refuses remote control of your everyday profile, and a second window on the same profile is not possible while
Chrome is open. So instead we COPY the files that hold your sign-ins (cookies, saved logins, local storage) into the agent
browser's own profile once. After that the agent is signed in to LinkedIn, Upwork, Gmail... as you, without opening your real Chrome.
Re-run it whenever a site logs the agent out. Your real profile is only read, never changed."""
from __future__ import annotations
import json
import os
import shutil
import subprocess
from pathlib import Path
from .config import Config

# Files/folders inside a profile that carry the logged-in state
PROFILE_ITEMS = ["Network/Cookies", "Cookies", "Login Data", "Login Data For Account", "Web Data", "Preferences", "Secure Preferences",
                 "Local Storage", "Session Storage", "IndexedDB", "Extension Cookies", "Sessions"]


def chrome_root() -> Path:
    env = os.environ.get("WB_CHROME_USER_DATA")
    if env:
        return Path(env)
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".config"))) / "Google" / "Chrome" / "User Data"


def list_profiles(root: Path | None = None) -> list[dict]:
    """[{dir: 'Profile 1', name: 'Abuzar', email: '...', last_used: bool}]"""
    root = root or chrome_root()
    try:
        state = json.loads((root / "Local State").read_text(encoding="utf-8"))
    except Exception:
        return []
    cache = state.get("profile", {}).get("info_cache", {})
    last = state.get("profile", {}).get("last_used", "Default")
    return [{"dir": d, "name": v.get("name", d), "email": v.get("user_name", ""), "last_used": d == last} for d, v in sorted(cache.items())]


def pick_profile(wanted: str = "", default: str = "", root: Path | None = None) -> str:
    """The profile folder to open Chrome with, so Chrome never stops on its 'Who is using Chrome?' picker (real: 11 profiles ->
    the picker every time). wanted = what the user said ('work', 'abuzar', an email, 'Profile 3'); else the configured
    default; else the profile used last. '' when Chrome has no profiles yet."""
    profs = list_profiles(root)
    if not profs:
        return ""
    for w in (wanted, default):
        w = (w or "").strip().lower()
        if not w:
            continue
        for key in ("dir", "name", "email"):
            hit = next((p for p in profs if p[key].lower() == w), None)
            if hit:
                return hit["dir"]
        hit = next((p for p in profs if w in p["name"].lower() or w in p["email"].lower()), None)
        if hit:
            return hit["dir"]
    return next((p["dir"] for p in profs if p["last_used"]), profs[0]["dir"])


def chrome_args(wanted: str = "", default: str = "") -> list[str]:
    prof = pick_profile(wanted, default)
    return [f"--profile-directory={prof}"] if prof else []


def chrome_running() -> bool:
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq chrome.exe"], capture_output=True, text=True).stdout
            return "chrome.exe" in out.lower()
        return subprocess.run(["pgrep", "-x", "chrome"], capture_output=True).returncode == 0
    except Exception:
        return False


def _copy(src: Path, dst: Path) -> bool:
    try:
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True, ignore_dangling_symlinks=True)
        elif src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        else:
            return False
        return True
    except (OSError, shutil.Error):
        return False


def clone(cfg: Config, profile: str | None = None, root: Path | None = None, close_chrome: bool = False,
          agent_profile: Path | None = None) -> str:
    """Copy sign-in state from your Chrome profile into data/browser_profile. Returns a human-readable result."""
    root = root or chrome_root()
    profiles = list_profiles(root)
    if profile is None:
        profile = next((p["dir"] for p in profiles if p["last_used"]), "Default")
    src = root / profile
    if not src.is_dir():
        names = ", ".join(f"{p['dir']} ({p['name']})" for p in profiles) or "none found"
        return f"Chrome profile '{profile}' not found. Available: {names}"
    if chrome_running():
        if not close_chrome:
            return ("Chrome is open, so its login files are locked. Close Chrome completely (or allow me to close it) and run this again. "
                    "Your tabs come back with Ctrl+Shift+T.")
        if os.name == "nt":
            subprocess.run(["taskkill", "/IM", "chrome.exe", "/F"], capture_output=True)
        else:
            subprocess.run(["pkill", "-x", "chrome"], capture_output=True)
    dst_root = agent_profile or cfg.resolve("data/browser_profile")
    copied, missed = [], []
    ls = root / "Local State"
    if ls.exists():
        _copy(ls, dst_root / "Local State")                      # holds the key that decrypts the cookies
    for item in PROFILE_ITEMS:
        (copied if _copy(src / item, dst_root / "Default" / item) else missed).append(item)
    got_cookies = any(c in copied for c in ("Network/Cookies", "Cookies"))
    return (f"Copied your '{profile}' sign-ins into the agent browser ({len(copied)} items)."
            + ("" if got_cookies else " WARNING: the cookie file could not be copied (is Chrome still running?), so you may need to sign in once.")
            + " If a site still asks you to sign in, sign in once in the agent browser.")
