"""Window-targeted tools that work WITHOUT touching your mouse, keyboard or focus.

The window is captured with PrintWindow (works when it is covered by other windows or on another screen) and clicks/keys are
delivered to that window's own message queue (PostMessage). So the assistant can operate Spotify, Notepad, Chrome ... on one
screen while you keep using your mouse on another. Windows only. They do not take the desktop lock, so they run in parallel with you.

Limits (honest): a few apps ignore posted input (games, some elevated/UWP windows) and minimised windows cannot be captured;
for those the tool says so and the agent falls back to the normal click()."""
from __future__ import annotations
import os
import time
from .base import register, Ctx
from .. import access
from . import screen

WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0200, 0x0201, 0x0202, 0x0204, 0x0205
WM_KEYDOWN, WM_KEYUP, WM_CHAR, WM_MOUSEWHEEL = 0x0100, 0x0101, 0x0102, 0x020A
MK_LBUTTON, MK_RBUTTON = 1, 2
VK = {"enter": 0x0D, "tab": 0x09, "escape": 0x1B, "esc": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E,
      "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
      **{f"f{i}": 0x6F + i for i in range(1, 13)},                       # F1..F12 (real run: 'f6' was refused)
      **{chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)}, **{str(d): 0x30 + d for d in range(10)}}
COMBO = ("ctrl", "control", "alt", "shift", "win", "cmd")


def map_point(rect: tuple[int, int, int, int], scale: float, x: float, y: float) -> tuple[int, int]:
    """Screenshot pixel (x, y) -> screen pixel, for a window whose rectangle is `rect` (left, top, right, bottom)."""
    return int(rect[0] + x / scale), int(rect[1] + y / scale)


def make_lparam(x: int, y: int) -> int:
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def _u32():
    import ctypes
    screen._dpi_aware()
    return ctypes.windll.user32


def _find_hwnd(ctx: Ctx, window: str) -> tuple[int, str]:
    screen._refresh_access(ctx.cfg)
    if not ctx.cfg.computer.enabled:
        raise PermissionError("computer control is disabled in config.yaml")
    w = screen._win(window)                      # honours the shared-screens setting
    title = w.window_text() or ""
    if ctx.cfg.computer.mode != "trusted":
        for bad in ctx.cfg.computer.deny_windows:
            if bad in title.lower():
                raise PermissionError(f"blocked: '{title[:60]}' matches the deny list ('{bad}').")
    return int(w.handle), title


def _capture(hwnd: int):
    import ctypes
    from ctypes import wintypes as wt
    from PIL import Image
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    if u.IsIconic(hwnd):                                # minimised windows render nothing: restore it BEHIND the user's window
        screen.send_behind(hwnd)
        time.sleep(0.4)
    r = wt.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0 or u.IsIconic(hwnd):
        raise RuntimeError("the window is minimised or has no size; restore it first (focus_window) or use another window")
    hdc = u.GetWindowDC(hwnd)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    g.SelectObject(mdc, bmp)
    try:
        if not u.PrintWindow(hwnd, mdc, 2):          # 2 = PW_RENDERFULLCONTENT (Chromium/Electron/UWP)
            raise RuntimeError("the window refused to be captured")

        class BIH(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                        ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                        ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]
        bi = BIH(ctypes.sizeof(BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
        img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    finally:
        g.DeleteObject(bmp)
        g.DeleteDC(mdc)
        u.ReleaseDC(hwnd, hdc)
    return img, (r.left, r.top, r.right, r.bottom)


def _child_at(hwnd: int, sx: int, sy: int) -> int:
    """Deepest child window of hwnd containing screen point (sx, sy), by geometry (ignores what is covering it)."""
    import ctypes
    from ctypes import wintypes as wt
    u = ctypes.windll.user32
    cur = hwnd
    for _ in range(8):
        pt = wt.POINT(sx, sy)
        u.ScreenToClient(cur, ctypes.byref(pt))
        nxt = u.ChildWindowFromPointEx(cur, pt, 0x0001 | 0x0004)       # skip invisible + disabled
        if not nxt or nxt == cur:
            break
        cur = nxt
    return cur


def _render_target(hwnd: int) -> int:
    """Chromium/Electron apps take input on their render widget child."""
    import ctypes
    from ctypes import wintypes as wt
    found = []
    cb = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)(lambda h, l: (found.append(h) if _cls(h).startswith("Chrome_RenderWidgetHostHWND") else None) or True)
    ctypes.windll.user32.EnumChildWindows(hwnd, cb, 0)
    return found[0] if found else hwnd


def _cls(h) -> str:
    import ctypes
    b = ctypes.create_unicode_buffer(128)
    ctypes.windll.user32.GetClassNameW(h, b, 128)
    return b.value


@register("win_look", "Look at ONE window (even if it is behind other windows or on another screen) WITHOUT touching the user's mouse or keyboard. "
          "Returns an answer and a coordinate grid; use win_click(window, x, y) with those coordinates.",
          {"window": {"type": "string"}, "question": {"type": "string"}}, ("window", "question"))
def win_look(ctx: Ctx, window: str, question: str) -> str:
    from PIL import ImageDraw
    hwnd, title = _find_hwnd(ctx, window)
    img, rect = _capture(hwnd)
    scale = min(1.0, ctx.cfg.computer.shot_max_width / img.width)
    if scale < 1.0:
        img = img.resize((int(img.width * scale), int(img.height * scale)))
    d = ImageDraw.Draw(img)
    for gx in range(0, img.width, 100):
        d.line([(gx, 0), (gx, img.height)], fill=(255, 0, 0)); d.text((gx + 2, 2), str(gx), fill=(255, 255, 0))
    for gy in range(0, img.height, 100):
        d.line([(0, gy), (img.width, gy)], fill=(255, 0, 0)); d.text((2, gy + 2), str(gy), fill=(255, 255, 0))
    out = ctx.workspace / "_screens"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"win_{os.getpid()}_{int(time.time() * 1000)}.png"
    img.save(path)
    for old in sorted(out.glob(f"win_{os.getpid()}_*.png"))[:-10]:
        old.unlink(missing_ok=True)
    ctx.winshot = {"hwnd": hwnd, "rect": rect, "scale": scale, "w": img.width, "h": img.height}
    ans = ctx.llm.vision(f"This is a screenshot of the window '{title}' with a coordinate grid (pixels). {question}", [path])
    return f"{screen.SCREEN_NOTE}window '{title[:60]}' {img.width}x{img.height}, saved {ctx.rel(path)}\n{ans}"


def _post_click(hwnd: int, sx: int, sy: int, *, double: bool = False, right: bool = False) -> int:
    import ctypes
    from ctypes import wintypes as wt
    u = ctypes.windll.user32
    target = _child_at(hwnd, sx, sy)
    pt = wt.POINT(sx, sy)
    u.ScreenToClient(target, ctypes.byref(pt))
    lp = make_lparam(pt.x, pt.y)
    down, up, mk = (WM_RBUTTONDOWN, WM_RBUTTONUP, MK_RBUTTON) if right else (WM_LBUTTONDOWN, WM_LBUTTONUP, MK_LBUTTON)
    u.PostMessageW(target, WM_MOUSEMOVE, 0, lp)
    for _ in range(2 if double else 1):
        u.PostMessageW(target, down, mk, lp)
        time.sleep(0.04)
        u.PostMessageW(target, up, 0, lp)
        time.sleep(0.04)
    return target


@register("win_click", "Click at x,y (from win_look's grid) inside a window WITHOUT moving the user's mouse or stealing focus.",
          {"window": {"type": "string"}, "x": {"type": "number"}, "y": {"type": "number"}, "double": {"type": "boolean"}, "right": {"type": "boolean"}},
          ("window", "x", "y"))
def win_click(ctx: Ctx, window: str, x: float, y: float, double: bool = False, right: bool = False) -> str:
    hwnd, title = _find_hwnd(ctx, window)
    s = getattr(ctx, "winshot", None)
    if not s or s["hwnd"] != hwnd:
        raise ValueError("call win_look on this window first, then use the coordinates from its grid")
    if not (0 <= x <= s["w"] and 0 <= y <= s["h"]):
        raise ValueError(f"({x},{y}) is outside the window image ({s['w']}x{s['h']})")
    sx, sy = map_point(s["rect"], s["scale"], x, y)
    _post_click(hwnd, sx, sy, double=double, right=right)
    ctx.actions_used += 1
    return f"clicked ({int(x)},{int(y)}) in '{title[:40]}' in the background (your mouse was not moved). Verify with win_look."


@register("win_type", "Type text into a window WITHOUT touching the user's keyboard (works for any language). Click the text box first with win_click.",
          {"window": {"type": "string"}, "text": {"type": "string"}}, ("window", "text"))
def win_type(ctx: Ctx, window: str, text: str) -> str:
    hwnd, title = _find_hwnd(ctx, window)
    u = _u32()
    target = _render_target(hwnd)
    for ch in text:
        for unit in _utf16(ch):
            u.PostMessageW(target, WM_CHAR, unit, 1)
        time.sleep(0.005)
    ctx.actions_used += 1
    return f"typed {len(text)} chars into '{title[:40]}' in the background"


def _utf16(ch: str) -> list[int]:
    b = ch.encode("utf-16-le")
    return [int.from_bytes(b[i:i + 2], "little") for i in range(0, len(b), 2)]


@register("win_key", "Press a named key in a window WITHOUT touching the user's keyboard: enter, tab, escape, space, backspace, delete, up, down, left, right, home, end, pageup, pagedown.",
          {"window": {"type": "string"}, "key": {"type": "string"}, "times": {"type": "integer"}}, ("window", "key"))
def win_key(ctx: Ctx, window: str, key: str, times: int = 1) -> str:
    k = key.strip().lower()
    if any(k.startswith(m + "+") or f"+{m}" in k for m in COMBO):
        raise ValueError(f"'{key}' is a key COMBO: it cannot be sent in the background (Windows reads Ctrl/Alt/Shift from the real "
                         "keyboard). Use press_keys for combos, or for a web address use browser_open / open_url instead of Ctrl+L.")
    code = VK.get(k)
    if code is None:
        raise ValueError(f"unknown key '{key}'. Use: enter, tab, escape, space, backspace, delete, arrows, home, end, pageup, "
                         "pagedown, f1-f12, a-z, 0-9")
    hwnd, title = _find_hwnd(ctx, window)
    u = _u32()
    target = _render_target(hwnd)
    for _ in range(max(1, min(int(times or 1), 50))):
        u.PostMessageW(target, WM_KEYDOWN, code, 1)
        u.PostMessageW(target, WM_KEYUP, code, 0xC0000001)
        time.sleep(0.03)
    ctx.actions_used += 1
    return f"pressed {key} x{times or 1} in '{title[:40]}' in the background"


@register("win_scroll", "Scroll a window WITHOUT moving the user's mouse. Positive = up, negative = down (in notches).",
          {"window": {"type": "string"}, "amount": {"type": "integer"}}, ("window", "amount"))
def win_scroll(ctx: Ctx, window: str, amount: int) -> str:
    hwnd, title = _find_hwnd(ctx, window)
    u = _u32()
    s = getattr(ctx, "winshot", None)
    r = s["rect"] if s and s["hwnd"] == hwnd else (0, 0, 0, 0)
    cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
    target = _child_at(hwnd, cx, cy) if r[2] else _render_target(hwnd)
    u.PostMessageW(target, WM_MOUSEWHEEL, (int(amount) * 120 & 0xFFFF) << 16, make_lparam(cx, cy))
    return f"scrolled {amount} in '{title[:40]}' in the background"


def _fingerprint(img) -> bytes:
    return img.convert("L").resize((48, 27)).tobytes()


@register("win_scan", "Read a WHOLE window top to bottom, in the background: scrolls page by page until the end, looks at every page, and returns what is on each. "
          "Use it for 'review / read / check this profile, document, page, list' in ANY app or site before concluding anything. Never judge a page from one screen.",
          {"window": {"type": "string"}, "question": {"type": "string"}, "max_pages": {"type": "integer"}}, ("window", "question"))
def win_scan(ctx: Ctx, window: str, question: str, max_pages: int = 10) -> str:
    from concurrent.futures import ThreadPoolExecutor
    hwnd, title = _find_hwnd(ctx, window)
    max_pages = max(1, min(int(max_pages or 10), 20))
    out = ctx.workspace / "_screens"
    out.mkdir(parents=True, exist_ok=True)
    shots, prints = [], []
    for i in range(max_pages):
        img, rect = _capture(hwnd)
        fp = _fingerprint(img)
        if prints and fp == prints[-1]:                       # the last scroll changed nothing: we are at the end
            break
        prints.append(fp)
        if img.width > ctx.cfg.computer.shot_max_width:
            img = img.resize((ctx.cfg.computer.shot_max_width, int(img.height * ctx.cfg.computer.shot_max_width / img.width)))
        path = out / f"scan_{os.getpid()}_{int(time.time() * 1000)}_{i}.png"
        img.save(path)
        shots.append(path)
        cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        _u32().PostMessageW(_child_at(hwnd, cx, cy), WM_MOUSEWHEEL, ((-4 * 120) & 0xFFFF) << 16, make_lparam(cx, cy))
        time.sleep(0.6)
    if not shots:
        raise RuntimeError("could not capture the window")
    ask = (f"Page {{n}} of {len(shots)} of the window '{title}'. List EVERY section heading and the key content you can read on this page "
           f"(names, titles, numbers, text). Then note anything relevant to: {question}. Be complete, do not guess about what is not visible.")
    def one(a):
        n, p = a
        return n, ctx.llm.vision(ask.format(n=n), [p])
    from ..cloud import slots
    with ThreadPoolExecutor(max_workers=max(1, min(len(shots), slots(ctx.cfg)))) as ex:     # pages are read in parallel
        notes = [t for _, t in sorted(ex.map(one, enumerate(shots, 1)))]
    for old in shots:
        old.unlink(missing_ok=True)
    body = "\n\n".join(f"--- page {i} ---\n{t}" for i, t in enumerate(notes, 1))
    return f"{screen.SCREEN_NOTE}scanned '{title[:50]}': {len(shots)} page(s), reached the end. Answer the question from ALL pages below.\n{body}"
