"""Vision detection of UI elements that Windows UI Automation cannot see (games, Electron/custom-drawn apps, canvas UIs), the
OmniParser / UFO2 idea made light for an 8 GB GPU: OCR text boxes (RapidOCR) + button/icon shapes (OpenCV contours) on a
background capture of the window (PrintWindow, no focus, no mouse). A target that matches visible TEXT is clicked with no model
call at all; otherwise numbered boxes are drawn on the image (set-of-marks) and the vision model picks a number (schema-forced).
The click is posted to the window in the background (win_* family): the user's mouse and keyboard are never touched."""
from __future__ import annotations
import difflib
import os
import re
import threading
import time
from .base import register, Ctx
from . import background as bg, screen

_ocr = None
_ocr_lock = threading.Lock()


def _engine():
    global _ocr
    with _ocr_lock:
        if _ocr is None:
            from ..deps import ensure
            _ocr = ensure("rapidocr_onnxruntime").RapidOCR()
        return _ocr


def iou(a, b) -> float:
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    area = lambda r: max(1, (r[2] - r[0]) * (r[3] - r[1]))  # noqa: E731
    return inter / float(area(a) + area(b) - inter)


def detect(img, shapes: bool = True, max_items: int = 90) -> list[dict]:
    """Elements of a window image: {'id', 'box': (x1,y1,x2,y2), 'text', 'kind': 'text'|'shape'}."""
    import numpy as np
    arr = np.array(img.convert("RGB"))
    els: list[dict] = []
    try:
        res, _ = _engine()(arr)
    except Exception:
        res = None
    for box, text, score in res or []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        if float(score) >= 0.5 and str(text).strip():
            els.append({"box": (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))), "text": str(text).strip(), "kind": "text"})
    if shapes:
        import cv2
        g = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
        e = cv2.dilate(cv2.Canny(g, 60, 160), np.ones((3, 3), np.uint8), iterations=1)
        cnts, _ = cv2.findContours(e, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        H, W = g.shape
        cand = []
        for c in cnts:
            x, y, w, h = cv2.boundingRect(c)
            if 14 <= w <= W * 0.45 and 12 <= h <= min(160, H * 0.3) and 0.25 <= w / h <= 12:
                cand.append((x, y, x + w, y + h))
        cand.sort(key=lambda r: -(r[2] - r[0]) * (r[3] - r[1]))
        for r in cand:
            if any(iou(r, x["box"]) > 0.3 for x in els):     # already a text element or a near-duplicate shape
                continue
            if any(x["kind"] == "text" and r[0] <= (x["box"][0] + x["box"][2]) / 2 <= r[2] and r[1] <= (x["box"][1] + x["box"][3]) / 2 <= r[3]
                   for x in els):                           # a button outline around a label: the label already stands for it
                continue
            els.append({"box": r, "text": "", "kind": "shape"})
            if len(els) >= max_items:
                break
    els.sort(key=lambda x: (x["box"][1] // 12, x["box"][0]))   # reading order
    for i, x in enumerate(els, 1):
        x["id"] = i
    return els


def _norm(t: str) -> str:
    return re.sub(r"[^\w]+", " ", (t or "").lower()).strip()


def match_text(els: list[dict], target: str) -> dict | None:
    """Best element whose visible text is the target: exact > starts/contains > fuzzy (>= 0.75)."""
    t = _norm(target)
    if not t:
        return None
    best, score = None, 0.0
    for e in els:
        x = _norm(e["text"])
        if not x:
            continue
        s = 1.0 if x == t else 0.9 if (x.startswith(t) or t.startswith(x) and len(x) >= 3) else \
            0.8 if (t in x and len(t) >= 3) else difflib.SequenceMatcher(None, x, t).ratio()
        if s > score:
            best, score = e, s
    return best if score >= 0.75 else None


def marks(img, els: list[dict]):
    """Set-of-marks: numbered boxes drawn on a copy of the image."""
    from PIL import ImageDraw
    im = img.convert("RGB").copy()
    d = ImageDraw.Draw(im)
    for e in els:
        x1, y1, x2, y2 = e["box"]
        col = (255, 40, 40) if e["kind"] == "shape" else (40, 160, 255)
        d.rectangle([x1, y1, x2, y2], outline=col, width=2)
        d.rectangle([x1, max(0, y1 - 14), x1 + 8 * len(str(e["id"])) + 4, y1], fill=col)
        d.text((x1 + 2, max(0, y1 - 14)), str(e["id"]), fill=(255, 255, 255))
    return im


def pick_with_vision(ctx: Ctx, img, els: list[dict], target: str, title: str) -> dict | None:
    from ..llm import obj, INT, STR
    out = ctx.workspace / "_screens"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"marks_{os.getpid()}_{int(time.time() * 1000)}.png"
    im = marks(img, els)
    if im.width > 1600:
        im = im.resize((1600, int(im.height * 1600 / im.width)))
    im.save(path)
    q = (f"Window '{title}'. Every clickable-looking element has a numbered box. Which number is: \"{target}\"? Look at the icon/"
         f"text inside the boxes. Answer 0 if none matches. Return JSON only: {{\"number\": n, \"why\": \"short\"}}")
    schema = obj({"number": INT, "why": STR})
    try:
        raw = ctx.llm.vision(q, [str(path)], json_mode=True, schema=schema)
    except TypeError:
        raw = ctx.llm.vision(q, [str(path)])
    m = re.search(r'"number"\s*:\s*(\d+)', raw or "")
    n = int(m.group(1)) if m else 0
    return next((e for e in els if e["id"] == n), None)


def _capture(ctx: Ctx, window: str):
    hwnd, title = bg._find_hwnd(ctx, window)
    img, rect = bg._capture(hwnd)
    ctx.winshot = {"hwnd": hwnd, "rect": rect, "scale": 1.0, "w": img.width, "h": img.height}   # win_click uses these coordinates
    return hwnd, title, img, rect


def center(e: dict) -> tuple[int, int]:
    x1, y1, x2, y2 = e["box"]
    return (x1 + x2) // 2, (y1 + y2) // 2


@register("win_find", "Find the clickable elements of ANY window by sight (OCR text + button/icon shapes), even apps whose controls UI "
          "Automation cannot see (games, Spotify, Discord, custom-drawn apps). Returns numbered elements with their text and x,y; then "
          "win_click(window, x, y) or simply win_click_element(window, target). Background only: no mouse, no focus.",
          {"window": {"type": "string"}, "filter": {"type": "string"}}, ("window",))
def win_find(ctx: Ctx, window: str, filter: str = "") -> str:
    hwnd, title, img, rect = _capture(ctx, window)
    els = detect(img)
    f = _norm(filter)
    rows = [e for e in els if not f or f in _norm(e["text"])]
    lines = [f"[{e['id']}] {('“' + e['text'][:50] + '”') if e['text'] else '(icon/button)'} at ({center(e)[0]},{center(e)[1]})"
             for e in rows[:60]]
    return f"{screen.SCREEN_NOTE}window '{title[:60]}' {img.width}x{img.height}: {len(els)} elements\n" + "\n".join(lines)


@register("win_click_element", "ONE CALL to click a button/link/icon in ANY window by what it says or looks like: win_click_element("
          "window='Spotify', target='Search') . Visible text is matched directly (no model, fast); icons without text are found by "
          "the vision model on numbered boxes. Works where ui_click cannot (custom-drawn apps). Background click: the user's mouse "
          "and focus are untouched. double/right for double or right click.",
          {"window": {"type": "string"}, "target": {"type": "string"}, "double": {"type": "boolean"}, "right": {"type": "boolean"}},
          ("window", "target"))
def win_click_element(ctx: Ctx, window: str, target: str, double: bool = False, right: bool = False) -> str:
    hwnd, title, img, rect = _capture(ctx, window)
    els = detect(img)
    e, how = match_text(els, target), "text"
    if e is None and ctx.llm is not None:
        e, how = pick_with_vision(ctx, img, els, target, title), "vision"
    if e is None:
        seen = ", ".join(f"'{x['text'][:25]}'" for x in els if x["text"])[:600]
        raise LookupError(f"'{target}' not found in '{title[:40]}'. Visible text: {seen or '(none)'}. "
                          "Try another word, scroll (win_scroll), or win_look to look closer.")
    cx, cy = center(e)
    sx, sy = bg.map_point(rect, 1.0, cx, cy)
    label = f"“{e['text'][:40]}”" if e["text"] else f"element #{e['id']}"
    try:
        pops = _popups(hwnd)
    except Exception:
        pops = None
    user_fg = screen._foreground()
    try:
        return _act(ctx, hwnd, title, img, e, how, sx, sy, cx, cy, label, pops, double, right)
    finally:
        _give_focus_back(user_fg, hwnd)


def _give_focus_back(user_fg: int, hwnd: int) -> None:
    """A UIA expand (menus) can take keyboard focus: hand it back to the window the user was in."""
    try:
        import ctypes
        if user_fg and user_fg != hwnd and screen._foreground() != user_fg:
            ctypes.windll.user32.SetForegroundWindow(user_fg)
    except Exception:
        pass


def _act(ctx: Ctx, hwnd, title, img, e, how, sx, sy, cx, cy, label, pops, double, right) -> str:
    bg._post_click(hwnd, sx, sy, double=double, right=right)
    ctx.actions_used += 1
    route = "background click"
    if not _changed(hwnd, img, popups_before=pops):     # modern XAML/UWP apps (Win11 Notepad...) ignore posted clicks
        if _uia_at(hwnd, sx, sy, right=right):
            route = "UI Automation at that spot"
        if not _changed(hwnd, img, popups_before=pops):
            return (f"found {label} at ({cx},{cy}) in '{title[:40]}' (by {how}) but the app IGNORED the background click and UI "
                    "Automation (nothing changed). Next: ui_click(window, name) if it is a standard control, else "
                    "look_at_screen + click(x, y) with the real mouse.")
    return (f"clicked {label} at ({cx},{cy}) in '{title[:40]}' (found by {how}; {route}, your mouse was not moved; the window "
            "changed). Verify the result with win_look if it matters.")


def _popups(hwnd: int) -> set[int]:
    """Visible top-level windows of the same process (menus/dialogs of modern apps open as separate pop-up windows)."""
    import ctypes
    from ctypes import wintypes as wt
    u = ctypes.windll.user32
    pid = wt.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    out: set[int] = set()

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def each(h, _):
        p = wt.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid.value and u.IsWindowVisible(h) and h != hwnd:
            out.add(int(h))
        return True
    u.EnumWindows(each, 0)
    return out


def _changed(hwnd: int, before, wait: float = 0.6, threshold: float = 1.5, popups_before: set[int] | None = None) -> bool:
    """Did the action do something? A new pop-up window of the app (menus, dialogs), or the window's picture changed."""
    import numpy as np
    time.sleep(wait)
    if popups_before is not None:
        try:
            if _popups(hwnd) - popups_before:
                return True
        except Exception:
            pass
    try:
        after, _ = bg._capture(hwnd)
    except Exception:
        return True                                     # it closed/changed size: something happened
    if after.size != before.size:
        return True
    a = np.asarray(before.convert("L").resize((160, 90)), dtype=np.float32)
    b = np.asarray(after.convert("L").resize((160, 90)), dtype=np.float32)
    return float(np.abs(a - b).mean()) > threshold


def _uia_at(hwnd: int, sx: int, sy: int, right: bool = False) -> bool:
    """Act on the target window's OWN UI Automation element at a screen point (smallest one containing it), without moving
    the mouse: invoke / expand / select / toggle. (Desktop.from_point would hit whatever window is on top there: the app is
    behind the user's window on purpose.)"""
    try:
        from pywinauto import Desktop
        best, area = None, None
        for d in Desktop(backend="uia").window(handle=hwnd).descendants()[:3000]:
            r = d.rectangle()
            if r.left <= sx <= r.right and r.top <= sy <= r.bottom and r.width() > 0 and r.height() > 0:
                a = r.width() * r.height()
                if area is None or a < area:
                    best, area = d, a
        el = best
    except Exception:
        return False
    if el is None:
        return False
    for _ in range(3):                                  # the point may hit a text child: walk up to something actionable
        for act in (("expand",) if right else ("invoke", "expand", "select", "toggle")):
            try:
                getattr(el, act)()
                return True
            except Exception:
                continue
        try:
            el = el.parent()
        except Exception:
            break
    return False
