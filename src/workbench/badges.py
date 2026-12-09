"""A small label on EVERY monitor that says what the assistant may do with that screen right now:
  👁 visible (shared)   ⛔ private (not shared)   🤖 working (a task is using it)
Drawn by the floating mic process. `states()` is pure logic (tested); `Badges` draws it with tkinter."""
from __future__ import annotations
from . import access, jobs
from .config import Config

TEXT = {"on": "\U0001F441 Screen {n}: visible to assistant", "off": "⛔ Screen {n}: private",
        "work": "\U0001F916 Working on screen {n}"}
COLOR = {"on": ("#0f3d2e", "#34d399"), "off": ("#2a2f38", "#96a0af"), "work": ("#4a2a0a", "#fb923c")}


def states(cfg: Config, count: int, busy: bool) -> dict[int, str]:
    shared = access.allowed(cfg, count)
    return {n: ("work" if busy and n in shared else "on" if n in shared else "off") for n in range(1, count + 1)}


class Badges:
    def __init__(self, tk, root):
        self.tk, self.root = tk, root
        self.wins: dict[int, tuple] = {}

    def update(self, cfg: Config, enabled: bool = True) -> None:
        rects = access.monitor_rects()
        if not enabled or not rects:
            self.hide()
            return
        st = states(cfg, len(rects), jobs.desktop_busy(cfg))
        for n, state in st.items():
            r = rects[n - 1]
            if n not in self.wins:
                w = self.tk.Toplevel(self.root)
                w.overrideredirect(True)
                w.attributes("-topmost", True)
                w.attributes("-alpha", 0.88)
                lab = self.tk.Label(w, font=("Segoe UI", 9, "bold"), padx=10, pady=3)
                lab.pack()
                self.wins[n] = (w, lab)
            w, lab = self.wins[n]
            bg, fg = COLOR[state]
            lab.config(text=TEXT[state].format(n=n), bg=bg, fg=fg)
            w.geometry(f"+{r['left'] + r['width'] // 2 - 120}+{r['top'] + 6}")
            w.deiconify()

    def hide(self) -> None:
        for w, _ in self.wins.values():
            try:
                w.withdraw()
            except Exception:
                pass
