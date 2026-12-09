"""Floating always-on mic that sits on top of ANY window (LinkedIn, Upwork, a game, your editor...).

Talk whenever you like; every pause sends what you said as a background task, tagged with the window you were
looking at so "add a comment on this post" knows what "this" is. Shows what it heard and the reply, and speaks short
replies. Separate from the web UI: it needs no browser tab. Start it with overlay.bat or `wb overlay`."""
from __future__ import annotations
import json
import queue
import re
import threading
import time
import tkinter as tk
from . import access, jobs, voice
from .dispatch import dispatch
from .llm import Ollama
from .config import Config
from .listener import Segmenter, RATE, write_wav

BG, FG, MUT, ACC, BAD, OK = "#14171c", "#e8ecf1", "#96a0af", "#6ea0ff", "#f87171", "#34d399"
MODES = [("auto", "Auto (best model per task)"), ("chat", "Chat: light model, no tools, instant"), ("fast", "Fast: small model for everything"), ("main", "Main model"),
         ("vision", "Vision model"), ("quality", "Quality: big 27B (slow)"), ("multi", "Multi-model: tick the ones below")]
MULTI_KEYS = ("fast", "main", "quality")
YES_WORDS = {"yes", "allow", "ok", "okay", "sure", "go ahead", "do it", "yes allow", "haan", "han", "ji", "ji haan", "theek hai", "\u0647\u0627\u06BA", "\u06C1\u0627\u06BA", "\u0939\u093E\u0901", "\u0939\u093E\u0902"}
NO_WORDS = {"no", "deny", "dont", "don't", "do not", "nahi", "nahin", "na", "mat karo", "\u0646\u06C1\u06CC\u06BA", "\u0928\u0939\u0940\u0902"}
STOP_WORDS = {"stop", "stop all", "stop everything", "cancel", "cancel that", "stop that", "never mind", "nevermind"}


def active_title(own: str = "Workbench mic") -> str:
    try:
        import pygetwindow as gw
        w = gw.getActiveWindow()
        t = (w.title or "").strip() if w else ""
        return "" if t == own else t
    except Exception:
        return ""


def context_note(title: str) -> str:
    if not title:
        return ""
    return (f"The user is currently looking at the window titled '{title}'. If they say 'this page', 'here', 'this post' or "
            "'this', they mean that window: use screenshot / UI tools on it, and do the task there.")


class Overlay:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.ui: queue.Queue = queue.Queue()
        self.pcm_q: queue.Queue = queue.Queue()
        self.utt_q: queue.Queue = queue.Queue()
        self.listening = threading.Event()
        self.speaking = threading.Event()
        self.pending: dict[str, float] = {}
        self.plock = threading.Lock()
        self.level = 0.0
        self.stream = None
        self.log = cfg.resolve(cfg.paths.memory) / "transcripts.log"
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.prefs_file = self.log.parent / "overlay.json"
        self.prefs = self._load_prefs()
        self.seg = Segmenter(self._on_utterance, pause_s=self.cfg.voice.silence_s, min_voiced_s=self.cfg.voice.min_voiced_s, min_level=self.cfg.voice.min_level,
                             muted=self.speaking.is_set, on_level=self._on_level)
        self._build()

    def _load_prefs(self) -> dict:
        try:
            d = json.loads(self.prefs_file.read_text(encoding="utf-8"))
        except Exception:
            d = {}
        from . import prefs
        sh = prefs.load(self.cfg)                      # model/mode live in ONE shared file (the web page uses it too)
        self._prefs_mtime = prefs.mtime(self.cfg)
        return {"mode": sh["mode"], "multi": sh["multi"], "badges": bool(d.get("badges", True))}

    def _save_prefs(self) -> None:
        try:
            from . import prefs
            self.prefs_file.write_text(json.dumps({"badges": self.prefs.get("badges", True)}), encoding="utf-8")
            prefs.save(self.cfg, mode=self.prefs["mode"], multi=self.prefs["multi"])
            self._prefs_mtime = prefs.mtime(self.cfg)
        except Exception as e:
            self._err("prefs", e)

    def _new_chat(self) -> None:
        from . import prefs
        prefs.save(self.cfg, new_chat=True)
        self._prefs_mtime = prefs.mtime(self.cfg)
        self._set(status="New conversation")

    def _sync_shared_prefs(self) -> None:
        """The web page changed the model: follow it (called once a second)."""
        from . import prefs
        mt = prefs.mtime(self.cfg)
        if mt == getattr(self, "_prefs_mtime", 0):
            return
        self._prefs_mtime = mt
        sh = prefs.load(self.cfg)
        self.prefs["mode"], self.prefs["multi"] = sh["mode"], sh["multi"]
        self.mode_var.set(sh["mode"])
        for k, v in self.multi_vars.items():
            v.set(k in sh["multi"])
        self._refresh_info()

    def selection(self) -> tuple[str | None, list[str]]:
        """(single model key or None for auto, list of keys for multi-model runs)."""
        mode = self.prefs["mode"]
        if mode == "auto":
            return None, []
        if mode == "multi":
            return None, list(self.prefs["multi"])
        # "chat" is a single pseudo-model handled by dispatch
        return mode, []

    def _mode_label(self) -> str:
        mode = self.prefs["mode"]
        return "Multi:" + "+".join(self.prefs["multi"]) if mode == "multi" else dict(MODES)[mode].split(":")[0].split(" (")[0]

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        r = self.root = tk.Tk()
        r.title("Workbench mic")
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.attributes("-alpha", 0.94)
        r.configure(bg=BG)
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        r.geometry(f"+{sw - 490}+{sh - 300}")                      # height follows the content (status line, prompts)
        tk.Frame(r, width=460, height=1, bg=BG).pack()
        top = tk.Frame(r, bg=BG)
        top.pack(fill="x", padx=10, pady=(8, 0))
        self.mic = tk.Label(top, text="\U0001F3A4", font=("Segoe UI Emoji", 16), bg=OK, fg="white", width=3, cursor="hand2")
        self.mic.pack(side="left")
        self.mic.bind("<Button-1>", lambda e: self.toggle())
        self.stop_btn = tk.Label(top, text="\u23F9", font=("Segoe UI Symbol", 14), bg=BAD, fg="white", width=3, cursor="hand2")
        self.stop_btn.pack(side="left", padx=(6, 0))
        self.stop_btn.bind("<Button-1>", lambda e: self._stop_all())
        self.status = tk.Label(top, text="Loading voice model...", bg=BG, fg=MUT, font=("Segoe UI", 9), anchor="w")
        self.status.pack(side="left", padx=8, fill="x", expand=True)
        self.meter = tk.Canvas(top, width=40, height=8, bg="#252d38", highlightthickness=0)
        self.meter.pack(side="left", padx=4)
        self.bar = self.meter.create_rectangle(0, 0, 0, 8, fill=ACC, width=0)
        self._build_menus(top)
        x = tk.Label(top, text="✕", bg=BG, fg=MUT, cursor="hand2")
        x.pack(side="left", padx=(6, 0))
        x.bind("<Button-1>", lambda e: self.quit())
        self.info = tk.Label(r, text="", bg="#1b2028", fg=MUT, anchor="w", font=("Segoe UI", 8))
        self.info.pack(fill="x", padx=10, pady=(4, 0))
        self.reqf = tk.Frame(r, bg="#3b2f0f")
        self.reqtext = tk.Label(self.reqf, text="", bg="#3b2f0f", fg="#fde68a", wraplength=300, justify="left", anchor="w", font=("Segoe UI", 9, "bold"))
        self.reqtext.pack(side="left", padx=8, pady=6, fill="x", expand=True)
        tk.Button(self.reqf, text="Deny", command=lambda: self._answer("deny"), bg="#7f1d1d", fg="white", relief="flat").pack(side="right", padx=4)
        tk.Button(self.reqf, text="Allow", command=lambda: self._answer("allow"), bg="#166534", fg="white", relief="flat").pack(side="right", padx=4)
        self.req_id = ""
        self.heard = tk.Label(r, text="", bg=BG, fg=FG, wraplength=400, justify="left", anchor="w", font=("Segoe UI", 10, "bold"))
        self.heard.pack(fill="x", padx=12, pady=(6, 0))
        self.reply = tk.Label(r, text="", bg=BG, fg=MUT, wraplength=400, justify="left", anchor="w", font=("Segoe UI", 9))
        self.reply.pack(fill="x", padx=12, pady=(2, 0))
        for w in (r, top, self.status, self.heard, self.reply):       # drag from anywhere except the buttons
            w.bind("<ButtonPress-1>", self._drag_start, add="+")
            w.bind("<B1-Motion>", self._drag, add="+")
        from .badges import Badges
        self.badges = Badges(tk, r)
        r.after(100, self._pump)
        r.after(1000, self._poll_jobs)

    def _build_menus(self, top) -> None:
        """Two always-readable buttons. Native Windows menus hide check marks on dark themes, so state is written INTO the
        labels (● / ○ and ☑ / ☐) and summarised on the buttons themselves, plus a one-line status under the pill."""
        font = ("Segoe UI", 10)
        self.mode_var = tk.StringVar(value=self.prefs["mode"])
        self.multi_vars = {k: tk.BooleanVar(value=k in self.prefs["multi"]) for k in MULTI_KEYS}
        n = max(1, len(access.monitor_rects()))
        self.scr_vars = {i: tk.BooleanVar(value=True) for i in range(1, n + 1)}
        self.cam_var = tk.BooleanVar(value=True)
        self.obs_var = tk.BooleanVar(value=False)
        self.obs_screen = 1
        kw = dict(bg="#252d38", fg=FG, activebackground="#2f3a48", activeforeground=FG, relief="flat", cursor="hand2")
        self.mb = tk.Menubutton(top, text=self._mode_label(), font=("Segoe UI", 9, "bold"), **kw)
        self.mm = tk.Menu(self.mb, tearoff=0, bg=BG, fg=FG, font=font, postcommand=self._rebuild_menus)
        self.mb["menu"] = self.mm
        self.mb.pack(side="left", padx=2)
        self.sb = tk.Menubutton(top, text="\U0001F5A5", font=("Segoe UI Emoji", 10), **kw)
        self.sm = tk.Menu(self.sb, tearoff=0, bg=BG, fg=FG, font=font, postcommand=self._rebuild_menus)
        self.sb["menu"] = self.sm
        self.sb.pack(side="left", padx=2)
        self._rebuild_menus()

    @staticmethod
    def _mark(on: bool, radio: bool = False) -> str:
        return ("\u25CF " if on else "\u25CB ") if radio else ("\u2611 " if on else "\u2610 ")

    def _rebuild_menus(self) -> None:
        """Re-read the real settings (they can also be changed from the web UI) and redraw every label with its state."""
        self._sync_screens()
        mm, sm = self.mm, self.sm
        mm.delete(0, "end")
        mm.add_command(label="MODEL  (what answers your tasks)", state="disabled")
        for key, label in MODES:
            mm.add_command(label=self._mark(self.mode_var.get() == key, True) + label,
                           command=lambda k=key: (self.mode_var.set(k), self._mode_changed()))
        mm.add_separator()
        mm.add_command(label="\u21BB New conversation (forget earlier turns; shared with the web page)", command=self._new_chat)
        mm.add_separator()
        mm.add_command(label="MULTI-MODEL  (used when mode = Multi)", state="disabled")
        for k in MULTI_KEYS:
            mm.add_command(label=self._mark(self.multi_vars[k].get()) + k,
                           command=lambda k=k: (self.multi_vars[k].set(not self.multi_vars[k].get()), self._mode_changed()))
        sm.delete(0, "end")
        sm.add_command(label="SCREENS THE ASSISTANT MAY USE", state="disabled")
        for i, v in self.scr_vars.items():
            sm.add_command(label=self._mark(v.get()) + f"Screen {i}" + ("  (shared)" if v.get() else "  (not shared)"),
                           command=lambda i=i: (self.scr_vars[i].set(not self.scr_vars[i].get()), self._screens_ticked()))
        sm.add_command(label="\u2192 Share all screens", command=lambda: self._set_screens("all"))
        sm.add_command(label="\u2192 Share no screens", command=lambda: self._set_screens("none"))
        sm.add_separator()
        sm.add_command(label="CAMERA", state="disabled")
        sm.add_command(label=self._mark(self.cam_var.get()) + ("Camera allowed" if self.cam_var.get() else "Camera blocked"),
                       command=self._camera_toggled)
        sm.add_separator()
        sm.add_command(label="LEARN HOW I REPLY  (text only, screenshots deleted)", state="disabled")
        sm.add_command(label=self._mark(not self.obs_var.get(), True) + "Off", command=lambda: self._observe_set(False))
        for i in self.scr_vars:
            sm.add_command(label=self._mark(self.obs_var.get() and self.obs_screen == i, True) + f"Learn from screen {i}",
                           command=lambda i=i: self._observe_set(True, i))
        sm.add_separator()
        sm.add_command(label="THE ASSISTANT MAY", state="disabled")
        perms = access.load(self.cfg)["perms"]
        for key, label in access.PERM_LABELS.items():
            sm.add_command(label=self._mark(perms[key]) + label, command=lambda k=key, v=perms[key]: (access.save(self.cfg, perms={k: not v}), self._refresh_info()))
        sm.add_separator()
        sm.add_command(label=self._mark(self.prefs.get("badges", True)) + "Show a badge on each screen (visible / private)", command=self._badges_toggled)
        sm.add_command(label="Open agent browser (sign in once)", command=self._open_agent_browser)
        sm.add_command(label="Use my Chrome logins in the agent browser", command=self._clone_logins)
        self._refresh_info()

    def _screens_summary(self) -> str:
        sel = [i for i, v in self.scr_vars.items() if v.get()]
        if not sel:
            return "none"
        return "all" if len(sel) == len(self.scr_vars) else "+".join(map(str, sel))

    def _refresh_info(self) -> None:
        """Buttons + a status line that always say what is selected right now."""
        learn = f"learning screen {self.obs_screen}" if self.obs_var.get() else "learning off"
        cam = "camera on" if self.cam_var.get() else "camera off"
        try:
            self.mb.config(text=self._mode_label() + " \u25BE")
            self.sb.config(text=f"\U0001F5A5 {self._screens_summary()}" + (" \U0001F4F7" if self.cam_var.get() else "") + (" \U0001F9E0" if self.obs_var.get() else "") + " \u25BE")
            self.info.config(text=f"Model: {self._mode_label()}  \u00B7  Screens: {self._screens_summary()}  \u00B7  {cam}  \u00B7  {learn}")
        except Exception:
            pass

    def _camera_toggled(self) -> None:
        self.cam_var.set(not self.cam_var.get())
        access.save(self.cfg, camera=self.cam_var.get())
        self._refresh_info()
        self._set(status="Camera " + ("allowed" if self.cam_var.get() else "blocked"))

    def _observe_set(self, on: bool, screen: int | None = None) -> None:
        from . import observer
        if screen:
            self.obs_screen = screen
        self.obs_var.set(on)
        observer.save(self.cfg, on=on, screen=self.obs_screen)
        if on:
            observer.start(self.cfg)                   # no-op if the UI process already runs it
        self._refresh_info()
        self._set(status=f"Learning how you reply from screen {self.obs_screen}" if on else "Learning off")

    def _badges_toggled(self) -> None:
        self.prefs["badges"] = not self.prefs.get("badges", True)
        self._save_prefs()
        self.badges.update(self.cfg, self.prefs["badges"])

    def _clone_logins(self) -> None:
        def go():
            from . import chrome_profile
            msg = chrome_profile.clone(self.cfg)
            self._set(status=msg[:140], reply=msg)
        threading.Thread(target=go, daemon=True).start()

    def _open_agent_browser(self) -> None:
        def go():
            try:
                from .tools import browser
                self._set(status=browser.open_for_login(self.cfg))
            except Exception as e:
                self._set(status=f"Agent browser: {e}")
        threading.Thread(target=go, daemon=True).start()

    def _stop_all(self) -> None:
        """The red button / the word 'stop': every task, and the voice, right now."""
        n = 0
        with self.plock:
            mine = list(self.pending)
            self.pending.clear()
        for jid in mine:
            try:
                jobs.stop(self.cfg, jid)
                n += 1
            except Exception:
                pass
        try:
            n += jobs.stop_all(self.cfg)                       # and anything else still running (started from the web UI, say)
        except Exception as e:
            self._err("stop", e)
        p = getattr(self, "say_proc", None)
        if p is not None and p.poll() is None:
            try:
                p.kill()
            except Exception:
                pass
        self._set(status=f"Stopped {n} task(s)." if n else "Nothing was running.", reply="Stopped.")

    def _answer(self, decision: str) -> None:
        rid, self.req_id = self.req_id, ""
        if rid:
            try:
                access.answer(self.cfg, rid, decision)
            except Exception as e:
                self._err("answer", e)
        self.reqf.pack_forget()
        self._set(status="Allowed." if decision == "allow" else "Denied.")

    def _show_requests(self) -> None:
        """Show the oldest pending Allow/Deny prompt on the pill (task paused until you answer) and speak/flash it."""
        reqs = access.pending(self.cfg)
        if not reqs:
            if self.req_id:
                self.req_id = ""
                self.reqf.pack_forget()
            return
        r = reqs[0]
        if r["id"] != self.req_id:
            self.req_id = r["id"]
            self.reqtext.config(text="\U0001F514 Allow Workbench to " + r["text"] + "?  (say yes / no)")
            self.reqf.pack(fill="x", padx=10, pady=(6, 0), before=self.heard)

    def _mode_changed(self) -> None:
        self.prefs["mode"] = self.mode_var.get()
        self.prefs["multi"] = [k for k in MULTI_KEYS if self.multi_vars[k].get()] or ["main"]
        self._save_prefs()
        self._refresh_info()
        self._set(status="Model: " + self._mode_label())

    def _sync_screens(self) -> None:
        sel = access.load(self.cfg)["screens"]
        self.cam_var.set(access.camera_allowed(self.cfg))
        try:
            from . import observer
            o = observer.load(self.cfg)
            self.obs_var.set(o["on"])
            self.obs_screen = o["screen"]
        except Exception:
            pass
        for i, v in self.scr_vars.items():
            v.set(sel == "all" or (isinstance(sel, list) and i in sel))

    def _set_screens(self, sel) -> None:
        access.save(self.cfg, sel)
        self._sync_screens()
        self._refresh_info()
        self._set(status="Screens shared: " + access.describe(self.cfg))

    def _screens_ticked(self) -> None:
        cur = [i for i, v in self.scr_vars.items() if v.get()]
        self._set_screens("all" if len(cur) == len(self.scr_vars) else cur or "none")

    def _drag_start(self, e) -> None:
        self._dx, self._dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def _drag(self, e) -> None:
        if getattr(self, "_dx", None) is None:      # motion without a recorded press: start from here
            self._drag_start(e)
        self.root.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _set(self, status: str | None = None, heard: str | None = None, reply: str | None = None) -> None:
        self.ui.put((status, heard, reply))

    def _err(self, where: str, e: Exception) -> None:
        try:
            with (self.log.parent / "overlay.log").open("a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%F %T')} {where}: {type(e).__name__}: {e}\n")
        except Exception:
            pass

    def _pump(self) -> None:
        try:
            while True:
                st, he, re_ = self.ui.get_nowait()
                if st is not None:
                    self.status.config(text=st)
                if he is not None:
                    self.heard.config(text=he)
                if re_ is not None:
                    self.reply.config(text=re_)
        except queue.Empty:
            pass
        try:
            self.meter.coords(self.bar, 0, 0, min(40, self.level * 400), 8)
            self.mic.config(bg=OK if self.listening.is_set() else BAD)
        except Exception as e:
            self._err("pump", e)
        self.root.after(100, self._pump)             # always reschedule: one bad frame must not freeze the window

    # --------------------------------------------------------------- audio
    def _on_level(self, v: float) -> None:
        self.level = v

    def toggle(self) -> None:
        if self.listening.is_set():
            self.listening.clear()
            self._set(status="Mic off (click to resume)")
        else:
            self.listening.set()
            self._set(status="Listening...")

    def start_audio(self) -> None:
        try:
            import sounddevice as sd
        except ImportError:
            self._set(status="Install voice libs: pip install -e \".[voice]\"")
            return

        def cb(indata, frames, t, status):
            if self.listening.is_set():
                self.pcm_q.put(bytes(indata))
        try:
            self.stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=int(RATE * 0.1), callback=cb)
            self.stream.start()
        except Exception as e:
            self._set(status=f"No microphone: {e}")
            return
        threading.Thread(target=self._feed_loop, daemon=True).start()
        threading.Thread(target=self._transcribe_loop, daemon=True).start()

    def _feed_loop(self) -> None:
        while True:
            self.seg.feed(self.pcm_q.get())

    def _on_utterance(self, pcm: bytes) -> None:
        self.utt_q.put((pcm, active_title(), time.time()))
        self._set(status="Transcribing...")

    def _transcribe_loop(self) -> None:
        d = self.cfg.resolve(self.cfg.paths.workspace) / "_voice"
        d.mkdir(parents=True, exist_ok=True)
        while True:
            pcm, title, t = self.utt_q.get()
            f = d / f"ov_{int(t * 1000)}.wav"
            try:
                write_wav(f, pcm)
                t_stt = time.time()
                r = voice.transcribe_full(self.cfg, f)
                took = time.time() - t_stt
            except Exception as e:
                self._set(status=f"Voice error: {type(e).__name__}: {e}"[:120])
                continue
            finally:
                f.unlink(missing_ok=True)
            text = r["text"].strip()
            if not text:
                self._set(status="Listening...")
                continue
            lang = r["language"]
            with self.log.open("a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t))}\t{lang}\t{title}\t{text}\n")
            self._set(status=f"Heard in {took:.1f}s on {voice.stt_status.get('device') or 'CPU'}", heard=f"You ({voice.lang_name(lang) or lang}): {text}")
            self._handle(text, lang, title)

    def _wake(self, text: str) -> str | None:
        """None = ignore this sentence. With a wake word set, only sentences that start with it count."""
        w = self.cfg.voice.wake_word.strip().lower()
        if not w:
            return text
        m = re.match(rf"^\W*(?:hey |ok |okay )?{re.escape(w)}\b[\s,.:;!-]*(.*)$", text.strip(), re.I | re.S)
        return m.group(1).strip() if m and m.group(1).strip() else None

    def _handle(self, text: str, lang: str, title: str) -> None:
        text = self._wake(text)
        if text is None:
            self._set(status="Listening... (say '" + self.cfg.voice.wake_word + "' first)")
            return
        norm = re.sub(r"[^\w ]", "", text.lower()).strip()
        if norm in STOP_WORDS:
            self._stop_all()
            return
        if self.req_id and norm in YES_WORDS | NO_WORDS:           # answering a permission prompt by voice
            self._answer("allow" if norm in YES_WORDS else "deny")
            return
        if norm in ("stop listening", "go to sleep", "mute"):
            self.toggle() if self.listening.is_set() else None
            self._set(reply="Mic off. Click the mic icon to resume.")
            return
        try:
            model, models = self.selection()
            r = dispatch(self.cfg, text, lang=lang, via_voice=True, context=context_note(title), model=model, models=models)
        except Exception as e:
            self._set(reply=f"Could not start the task: {e}")
            return
        if r["reply"]:                                   # instant answer, no background job
            self._set(reply="Bot: " + r["reply"])
            threading.Thread(target=self._say, args=(r["reply"], lang), daemon=True).start()
            return
        with self.plock:
            self.pending[r["id"]] = time.time()
        self._set(reply="Working on it...")
        if r["ack"]:
            threading.Thread(target=self._say, args=(r["ack"], lang), daemon=True).start()

    # ---------------------------------------------------------------- jobs
    def _poll_jobs(self) -> None:
        try:
            self._sync_screens()                 # the web UI may have changed sharing: keep the status line truthful
            self._refresh_info()
            self._show_requests()
            self.badges.update(self.cfg, self.prefs.get("badges", True))
        except Exception as e:
            self._err("poll-ui", e)
        try:
            jobs.reap(self.cfg)
            with self.plock:
                ids = list(self.pending)
            for jid in ids:
                try:
                    j = jobs.read_job(self.cfg, jid)
                except Exception:
                    with self.plock:
                        self.pending.pop(jid, None)
                    continue
                if j["status"] in ("done", "failed", "stopped"):
                    with self.plock:
                        self.pending.pop(jid, None)
                    text = jobs.result(self.cfg, jid) if j["status"] == "done" else (j.get("error") or j["status"])
                    heard = f"You: {j['task']}" + (f"\nEN: {j['task_en']}" if j.get("task_en") else "")
                    reply = "Bot: " + text + (f"\nEN: {j['answer_en']}" if j.get("answer_en") else "")
                    self._set(heard=heard[:300], reply=reply[:600], status="Listening...")
                    if j["status"] == "done" and j.get("spoken"):
                        threading.Thread(target=self._say, args=(j["spoken"], j.get("lang")), daemon=True).start()
                else:
                    self._set(status=f"Working ({j['status']})...")
        except Exception as e:
            self._err("poll", e)
        try:
            self._sync_shared_prefs()
        except Exception as e:
            self._err("prefs-sync", e)
        self.root.after(1000, self._poll_jobs)

    def _say(self, text: str, lang: str | None) -> None:
        """Speak in a separate process with a hard timeout: a hung Windows speech engine can never freeze the mic."""
        if not voice.voice_available(lang):      # e.g. Windows has no Urdu voice: show text only, don't read it in English
            return
        import subprocess
        from . import runtime
        self.speaking.set()
        try:
            self.say_proc = subprocess.Popen(runtime.spawn_cmd("--say", text[: self.cfg.voice.speak_max_chars]), cwd=str(self.cfg.root),
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                             creationflags=0x08000000 if hasattr(subprocess, "CREATE_NO_WINDOW") else 0)
            self.say_proc.wait(timeout=60)
        except Exception as e:
            self._err("say", e)
            try:
                self.say_proc.kill()
            except Exception:
                pass
        finally:
            time.sleep(1.0)                      # let the room tail die before listening again
            self.speaking.clear()

    # ----------------------------------------------------------------- run
    def quit(self) -> None:
        try:
            if self.stream:
                self.stream.stop()
        finally:
            self.root.destroy()

    def run(self) -> None:
        voice.preload(self.cfg)
        jobs.prune(self.cfg)
        Ollama(self.cfg).warm_once(self.cfg.models.chat.name if self.prefs['mode'] == 'chat' else self.cfg.default_model)

        def wait_ready():
            while voice.stt_status["state"] == "loading" or voice.stt_status["state"] == "idle":
                time.sleep(0.3)
            if voice.stt_status["state"] == "error":
                self._set(status="Voice model error: " + voice.stt_status["error"][:100])
                return
            self.listening.set()
            self.start_audio()
            if self.stream:
                self._set(status="Listening... just talk")
        threading.Thread(target=wait_ready, daemon=True).start()
        self.root.mainloop()


def run(cfg: Config) -> None:
    Overlay(cfg).run()
