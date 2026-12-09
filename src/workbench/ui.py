"""Local web UI: type or speak a task, watch jobs live, open the files/dashboards the assistant made.

Security (this UI can drive your PC, so it must not be reachable by other websites):
- binds 127.0.0.1 only; Host header must be localhost:<port> (blocks DNS-rebinding)
- every API call needs a random per-launch token in a custom header (cross-site pages cannot set it)
- files/dashboards are served with a sandboxing CSP: generated pages cannot run network requests or touch the UI
- the UI never runs the model in-process: tasks are background jobs, one at a time"""
from __future__ import annotations
import hmac
import json
import mimetypes
import os
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from . import jobs
from .agents.spec import AgentStore
from .config import Config
from .llm import Ollama

MAX_AUDIO = 25 * 1024 * 1024
STATIC = Path(__file__).resolve().parent / "static" / "index.html"   # bundled inside the exe by workbench.spec
SAFE_TYPES = {".html": "text/html; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
              ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".mp3": "audio/mpeg", ".wav": "audio/wav",
              ".mp4": "video/mp4", ".webm": "video/webm", ".pdf": "application/pdf", ".json": "application/json",
              ".md": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".csv": "text/plain; charset=utf-8",
              ".srt": "text/plain; charset=utf-8", ".log": "text/plain; charset=utf-8",
              ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".m4a": "audio/mp4", ".aac": "audio/aac"}
SANDBOX_CSP = ("sandbox allow-scripts; default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
               "img-src data: blob:; media-src data: blob:; font-src data:")
_stt_lock = threading.Lock()


class State:
    def __init__(self, cfg: Config, token: str, port: int):
        self.cfg, self.token, self.port = cfg, token, port
        self.workspace = cfg.resolve(cfg.paths.workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)


FILE_FOLDERS = (("exports", "Finished videos & images (ready to post)"), ("edits", "Work in progress"),
                ("uploads", "Uploaded by you"), ("downloads", "Downloaded from links"), ("gallery/me", "Your photos"),
                ("images", "Generated images"), ("clips", "Older uploads"), ("out", "Older outputs"))


def file_folders(ws: Path, per: int = 60) -> list[dict]:
    """The media folders with their newest files (for the Files tab)."""
    from .tools.gallery import ensure_folders
    ensure_folders(ws)
    out = []
    for rel, label in FILE_FOLDERS:
        d = ws / rel
        if not d.is_dir():
            continue
        files = sorted((f for f in d.iterdir() if f.is_file() and not f.name.startswith((".", "_"))
                        and f.suffix.lower() not in (".json", ".tmp", ".txt")), key=lambda f: -f.stat().st_mtime)
        if rel in ("clips", "out") and not files:
            continue
        out.append({"folder": rel, "label": label, "count": len(files),
                    "files": [{"path": f"{rel}/{f.name}", "name": f.name, "size": f.stat().st_size, "mtime": f.stat().st_mtime}
                              for f in files[:per]]})
    return out


def open_in_explorer(ws: Path, rel: str) -> str:
    """Opens the folder in Windows Explorer (selecting the file when a file is given). Only inside the workspace."""
    import subprocess
    p = (ws / (rel or ".")).resolve()
    if p != ws and ws not in p.parents or not p.exists():
        raise ValueError("not in the workspace")
    if os.name != "nt":
        return str(p)
    if p.is_file():
        subprocess.Popen(["explorer", "/select,", str(p)], creationflags=0x00000008)
    else:
        os.startfile(str(p))
    return str(p)


def _job_view(cfg: Config, j: dict) -> dict:
    return {k: j.get(k) for k in ("id", "task", "status", "created", "started", "finished", "agent", "used_agent", "used_model",
                                  "error", "lang", "outputs", "spoken", "via_voice", "task_en", "answer_en")}


_ok_cache = {"t": 0.0, "ok": False, "fails": 0}


def _ollama_ok(cfg: Config) -> bool:
    """Cached for 4 s, and only reported DOWN after two failures in a row: a busy GPU can answer slowly without being dead,
    and this call must never make /api/state slow."""
    c = _ok_cache
    if time.time() - c["t"] < 4:
        return c["ok"]
    try:
        import httpx
        up = httpx.get(f"{cfg.ollama.url}/api/tags", timeout=3).status_code == 200
    except Exception:
        up = False
    c["fails"] = 0 if up else c["fails"] + 1
    c["ok"] = up or (c["fails"] < 2 and c["ok"])
    c["t"] = time.time()
    return c["ok"]


def make_handler(st: State):
    cfg = st.cfg
    allowed_hosts = {f"127.0.0.1:{st.port}", f"localhost:{st.port}"}
    allowed_origins = {f"http://{h}" for h in allowed_hosts}

    class H(BaseHTTPRequestHandler):
        server_version = "wb-ui"

        def log_message(self, *a):  # quiet
            pass

        # ------------------------------------------------------------ helpers
        def _send(self, code: int, body: bytes, ctype: str = "application/json", extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (ConnectionError, BrokenPipeError):
                pass                       # browser closed/reloaded mid-response: not an error

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "").lower() in allowed_hosts

        def _cookie_ok(self) -> bool:
            for part in self.headers.get("Cookie", "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == "wb" and hmac.compare_digest(v, st.token):
                    return True
            return False

        def _api_ok(self) -> bool:
            return hmac.compare_digest(self.headers.get("X-WB-Token", ""), st.token)

        def _origin_ok(self) -> bool:
            o = self.headers.get("Origin")
            return o is None or o in allowed_origins

        def _body(self, limit: int = 1_000_000) -> bytes:
            n = int(self.headers.get("Content-Length", "0") or 0)
            if n > limit:
                raise ValueError("body too large")
            return self.rfile.read(n)

        # -------------------------------------------------------------- GET
        def do_GET(self):  # noqa: N802
            try:
                self._do_get()
            except (ConnectionError, BrokenPipeError):
                pass
            except Exception as e:                 # never leave the browser hanging on an unhandled error
                try:
                    self._json(500, {"error": f"{type(e).__name__}: {e}"})
                except Exception:
                    pass

        def _do_get(self):
            if not self._host_ok():
                return self._json(403, {"error": "bad host"})
            u = urlparse(self.path)
            if u.path == "/":
                t = parse_qs(u.query).get("t", [""])[0]
                if not (hmac.compare_digest(t, st.token) or self._cookie_ok()):
                    return self._send(401, b"Open the UI with start.bat or `wb ui` (it adds the access token).", "text/plain")
                page = STATIC.read_text(encoding="utf-8").replace("__WB_TOKEN__", st.token)
                return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8",
                                  {"Set-Cookie": f"wb={st.token}; HttpOnly; SameSite=Strict; Path=/",
                                   "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                                              "img-src 'self' data: blob:; media-src 'self' blob:; frame-src 'self'; connect-src 'self'"})
            if u.path.startswith("/files/"):
                if not (self._cookie_ok() or self._api_ok()):
                    return self._json(401, {"error": "unauthorized"})
                return self._file(unquote(u.path[len("/files/"):]), download=parse_qs(u.query).get("dl", ["0"])[0] == "1")
            if not self._api_ok():
                return self._json(401, {"error": "unauthorized"})
            if u.path == "/api/state":
                return self._json(200, self._state())
            if u.path == "/api/connect":                     # the Connect tab: brain (cloud), connectors, skill packs
                return self._json(200, connect_view(cfg))
            if u.path == "/api/files":
                return self._json(200, {"folders": file_folders(st.workspace)})
            if u.path == "/api/library":
                from . import library
                return self._json(200, {"items": library.list_items(cfg)})
            if u.path.startswith("/api/job/"):
                jid = u.path.rsplit("/", 1)[1]
                try:
                    j = jobs.read_job(cfg, jid)
                except Exception:
                    return self._json(404, {"error": "no such job"})
                return self._json(200, {**_job_view(cfg, j), "steps": jobs.steps(cfg, jid), "result": jobs.result(cfg, jid)})
            return self._json(404, {"error": "not found"})

        def _file(self, rel: str, download: bool = False):
            p = (st.workspace / rel).resolve()
            if st.workspace not in p.parents or not p.is_file():
                return self._json(404, {"error": "not found"})
            ctype = SAFE_TYPES.get(p.suffix.lower())
            if not ctype:
                return self._json(415, {"error": "file type not viewable here"})
            size = p.stat().st_size
            if size > 20 * 1024 * 1024:                          # big media (edited videos): stream with Range support, never read it all into RAM
                return self._stream(p, ctype, size, download)
            data = p.read_bytes()
            extra = {"Content-Security-Policy": SANDBOX_CSP} if p.suffix.lower() in (".html", ".svg") else {}
            extra["Content-Disposition"] = (f'{"attachment" if download else "inline"}; filename="{p.name.encode("ascii", "replace").decode()}"; '
                                            f"filename*=UTF-8''{quote(p.name)}")
            return self._send(200, data, ctype or mimetypes.guess_type(p.name)[0] or "application/octet-stream", extra)

        def _stream(self, p, ctype: str, size: int, download: bool = False):
            start, end, code = 0, size - 1, 200
            rng = self.headers.get("Range", "")
            if rng.startswith("bytes="):
                a, _, b = rng[6:].partition("-")
                try:
                    start = int(a) if a else max(0, size - int(b))
                    end = int(b) if (a and b) else size - 1
                    code = 206
                except ValueError:
                    start, end, code = 0, size - 1, 200
            end = min(end, size - 1)
            if start > end:
                return self._json(416, {"error": "bad range"})
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if code == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("X-Content-Type-Options", "nosniff")
            if download:
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(p.name)}")
            self.end_headers()
            try:
                with p.open("rb") as f:
                    f.seek(start)
                    left = end - start + 1
                    while left > 0:
                        chunk = f.read(min(1 << 20, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (ConnectionError, BrokenPipeError):
                pass

        def _state(self) -> dict:
            store = AgentStore(cfg)
            dash = []
            for sub in ("dashboards", "pages"):
                d = st.workspace / sub
                if d.is_dir():
                    dash += [{"path": f"{sub}/{f.name}", "mtime": f.stat().st_mtime} for f in d.glob("*.html")]
            dash.sort(key=lambda x: -x["mtime"])
            from .tools import custom
            try:
                import faster_whisper  # noqa: F401
                stt = True
            except ImportError:
                stt = False
            from . import voice, access
            def safe(fn, default):                 # one failing part must not blank the whole UI
                try:
                    return fn()
                except Exception:
                    return default

            from . import sessions as _sessions
            sid = safe(lambda: _sessions.current(cfg), "main")

            def job_rows():
                jobs.reap(cfg)
                rows = []
                for j in jobs.list_jobs(cfg, 80):
                    if (j.get("session") or _sessions.MAIN) != sid:   # only this chat's messages (chats are isolated)
                        continue
                    try:
                        rows.append(_job_view(cfg, j))
                    except Exception:
                        continue
                    if len(rows) >= 25:
                        break
                return rows

            from . import observer, perf, prefs
            from . import cloud as _cloud
            return {"prefs": safe(lambda: prefs.load(cfg), {"mode": "auto", "multi": ["main"], "chat_since": 0}),
                    "session": sid, "sessions": safe(lambda: [{k: r.get(k) for k in ("id", "title", "last")}
                                                               for r in _sessions.list_sessions(cfg)][:40], []),
                    "cloud": safe(lambda: {**{k: v for k, v in _cloud.settings(cfg).items() if k != "key"}, "has_key": bool(_cloud.settings(cfg)["key"]),
                                           "on": bool(_cloud.active(cfg)), "providers": list(_cloud.PROVIDERS)}, {"on": False}),
                    "requests": safe(lambda: access.pending(cfg), []),
                    "parallel": safe(lambda: perf.concurrency_hint(cfg), {"configured": cfg.jobs.parallel, "observed": None, "message": ""}),
                    "desktop_busy": safe(lambda: jobs.desktop_busy(cfg), False),
                    "observe": safe(lambda: dict(observer.load(cfg), learned=len(observer.style_rows(cfg, 500))), {"on": False, "screen": 1, "learned": 0}),
                    "access": safe(lambda: access.load(cfg), {"screens": "all", "camera": False}),
                    "screens": safe(lambda: max(1, len(access.monitor_rects())), 1),
                    "ollama": safe(lambda: _ollama_ok(cfg), False), "stt": stt, "stt_state": voice.stt_status["state"],
                    "stt_error": voice.stt_status["error"], "stt_model": cfg.voice.stt_model,
                    "jobs": safe(job_rows, []),
                    "agents": safe(lambda: [{"name": a.name, "description": a.description} for a in store.list_active()], []),
                    "proposals": safe(lambda: [{"name": a.name, "description": a.description, "replaces": a.replaces} for a in store.list_proposed()], []),
                    "tools": safe(lambda: [{"name": m["name"], "description": m["description"], "enabled": m.get("enabled", True)} for m in custom.list_meta(cfg)], []),
                    "dashboards": dash[:30]}

        # ------------------------------------------------------------- POST
        def do_POST(self):  # noqa: N802
            if not self._host_ok() or not self._origin_ok():
                return self._json(403, {"error": "bad host or origin"})
            if not self._api_ok():
                return self._json(401, {"error": "unauthorized"})
            u = urlparse(self.path)
            try:
                if u.path == "/api/upload":
                    return self._upload(parse_qs(u.query).get("name", ["file"])[0])
                if u.path == "/api/library/upload":
                    return self._library_upload(parse_qs(u.query).get("name", ["file"])[0])
                if u.path == "/api/transcribe":
                    return self._transcribe(parse_qs(u.query).get("lang", [""])[0] or None)
                body = json.loads(self._body() or b"{}")
                if u.path == "/api/prefs":
                    from . import prefs, sessions
                    if body.get("new_chat"):                    # "New chat" = a NEW isolated chat session (the old one stays in the list)
                        sessions.new(cfg)
                    return self._json(200, {"prefs": prefs.save(cfg, mode=body.get("mode"), multi=body.get("multi"))})
                if u.path == "/api/sessions":                    # chats: new | switch | rename | delete
                    from . import sessions
                    act, sid = str(body.get("action", "")), str(body.get("id", ""))
                    if act == "new":
                        sid = sessions.new(cfg, str(body.get("title", "")))
                    elif act == "switch":
                        sessions.switch(cfg, sid)
                    elif act == "rename":
                        sessions.rename(cfg, sid, str(body.get("title", "")))
                    elif act == "delete":
                        sessions.delete(cfg, sid)
                    else:
                        return self._json(400, {"error": "action must be new, switch, rename or delete"})
                    return self._json(200, {"session": sessions.current(cfg)})
                if u.path == "/api/cloud/models":                # the model dropdown: real list for this key, or suggestions
                    from . import cloud
                    return self._json(200, {"models": cloud.models(cfg, str(body.get("provider", "")), str(body.get("key", "")))})
                if u.path == "/api/cloud":                       # switch the brain: local Ollama <-> Gemini / OpenAI / Groq / ...
                    from . import cloud
                    if body.get("test"):
                        try:
                            best = cloud.pick_best(cfg) if body.get("best") else ""
                            res = cloud.test(cfg)
                            cloud.free_gpu(cfg)
                            return self._json(200, {"result": (f"best model for your key: {best}. " if best else "") + res})
                        except Exception as e:
                            return self._json(200, {"result": f"FAILED: {e}"})
                    ch = {k: (str(body[k]).strip() or None) for k in ("provider", "key", "model", "use_for", "base_url") if k in body}
                    if (ch.get("model") or "").lower() == "auto":
                        ch["model"] = None                           # 'auto' = the test call picks the best model for this key
                    if "enabled" in body:
                        ch["enabled"] = bool(body["enabled"])
                    s2 = cloud.save(cfg, **ch)
                    return self._json(200, {"cloud": {**{k: v for k, v in s2.items() if k != "key"}, "has_key": bool(s2["key"]), "on": bool(cloud.active(cfg))}})
                if u.path == "/api/connect":                     # add/remove a connector, import/remove a skill pack (same tools the chat uses)
                    return self._json(200, {"result": connect_action(cfg, body), **connect_view(cfg)})
                if u.path == "/api/files/open":                  # show a workspace folder (or a file in it) in Explorer
                    return self._json(200, {"opened": open_in_explorer(st.workspace, str(body.get("path", "")))})
                if u.path == "/api/library/text":
                    from . import library
                    text = str(body.get("text", ""))
                    if not text.strip():
                        return self._json(400, {"error": "nothing to add"})
                    return self._json(200, {"added": [library.add_text(cfg, str(body.get("title", "")), text[:5_000_000])]})
                if u.path == "/api/library/delete":
                    from . import library
                    return self._json(200, {"removed": library.remove(cfg, str(body.get("name", "")))})
                if u.path == "/api/ask":
                    task = str(body.get("task", "")).strip()
                    if not task:
                        return self._json(400, {"error": "empty task"})
                    from .dispatch import dispatch
                    r = dispatch(cfg, task[:8000], agent=body.get("agent") or None, slow=bool(body.get("slow")),
                                 lang=body.get("lang") or None, via_voice=bool(body.get("via_voice")),
                                 model=body.get("model") or None, models=[str(m) for m in (body.get("models") or [])][:4])
                    return self._json(200, r)
                if u.path == "/api/access":
                    from . import access
                    sel = body.get("screens")
                    cam = body.get("camera")
                    if sel is not None:
                        access.save(cfg, sel if sel in ("all", "none") else [int(x) for x in sel])
                    if cam is not None:
                        access.save(cfg, camera=bool(cam))
                    return self._json(200, {"access": access.load(cfg)})
                if u.path == "/api/observe":
                    from . import observer
                    if body.get("forget"):
                        observer.forget(cfg)
                    observer.save(cfg, on=body.get("on"), screen=body.get("screen"))
                    return self._json(200, {"observe": observer.load(cfg)})
                if u.path == "/api/browser/open":
                    from .tools import browser
                    return self._json(200, {"result": browser.open_for_login(cfg, str(body.get("url") or "https://www.linkedin.com/login"))})
                if u.path == "/api/translate":
                    j = jobs.translate_job(cfg, str(body.get("id", "")))
                    return self._json(200, {"task_en": j.get("task_en", ""), "answer_en": j.get("answer_en", "")})
                if u.path == "/api/stop":
                    if body.get("all"):
                        return self._json(200, {"result": f"stopped {jobs.stop_all(cfg)} task(s)"})
                    return self._json(200, {"result": jobs.stop(cfg, str(body.get("id", "")))})
                if u.path == "/api/requests/answer":
                    from . import access
                    dec = str(body.get("decision", "deny"))
                    return self._json(200, {"result": access.answer(cfg, str(body.get("id", "")), dec if dec in ("allow", "always") else "deny")})
                if u.path == "/api/perms":
                    from . import access
                    access.save(cfg, perms={k: bool(v) for k, v in (body.get("perms") or {}).items()})
                    return self._json(200, {"access": access.load(cfg)})
                if u.path == "/api/browser/clone":
                    from . import chrome_profile
                    return self._json(200, {"result": chrome_profile.clone(cfg, body.get("profile") or None, close_chrome=bool(body.get("close_chrome"))),
                                            "profiles": chrome_profile.list_profiles()})
                if u.path in ("/api/agents/approve", "/api/agents/reject"):
                    store = AgentStore(cfg)
                    name = str(body.get("name", ""))
                    store.approve(name) if u.path.endswith("approve") else store.reject(name)
                    return self._json(200, {"ok": True})
            except KeyError as e:
                return self._json(404, {"error": str(e)})
            except Exception as e:
                return self._json(500, {"error": f"{type(e).__name__}: {e}"})
            return self._json(404, {"error": "not found"})

        def _upload(self, name: str):
            """Raw body -> workspace/clips/<name>, streamed to disk in chunks (clips can be GBs)."""
            import re as _re
            n = int(self.headers.get("Content-Length", "0") or 0)
            if n <= 0 or n > 8 * 1024 ** 3:
                return self._json(400, {"error": "empty or too large (max 8 GB)"})
            safe = _re.sub(r"[^\w.\- ]", "_", Path(name).name)[:120] or "file"
            d = st.workspace / "uploads"
            d.mkdir(parents=True, exist_ok=True)
            same = d / safe                  # the same file sent again (attached to a new task): reuse it, never copy GBs again
            if same.is_file() and same.stat().st_size == n:
                left = n
                while left > 0:              # drain the body so the browser gets its answer
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    left -= len(chunk)
                return self._json(200, {"path": "uploads/" + same.name, "bytes": n, "reused": True})
            dst, k = d / safe, 1
            while dst.exists():
                dst = d / f"{Path(safe).stem}_{k}{Path(safe).suffix}"; k += 1
            left = n
            with dst.open("wb") as f:
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    f.write(chunk); left -= len(chunk)
            return self._json(200, {"path": "uploads/" + dst.name, "bytes": n - left})

        def _library_upload(self, name: str):
            """Raw body -> temp file -> library.add_file (ChatGPT zip / PDF / DOCX / text ...). Summaries run in the background."""
            import re as _re
            from . import library
            n = int(self.headers.get("Content-Length", "0") or 0)
            if n <= 0 or n > library.MAX_BYTES:
                return self._json(400, {"error": f"empty or larger than {library.MAX_BYTES // 2**20} MB"})
            safe = _re.sub(r"[^\w.\- ]", "_", Path(name).name)[:120] or "file"
            d = st.workspace / "_library_in"
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / f"{int(time.time() * 1000)}_{safe}"
            left = n
            try:
                with tmp.open("wb") as f:
                    while left > 0:
                        chunk = self.rfile.read(min(1 << 20, left))
                        if not chunk:
                            break
                        f.write(chunk); left -= len(chunk)
                try:
                    return self._json(200, {"added": library.add_file(cfg, tmp, name=Path(name).name)})
                except (ValueError, RuntimeError, FileNotFoundError) as e:
                    return self._json(400, {"error": str(e)})
            finally:
                tmp.unlink(missing_ok=True)

        def _transcribe(self, lang: str | None):
            from . import voice
            if voice.stt_status["state"] == "loading":
                return self._json(503, {"error": "Speech model is still loading (first run downloads ~1.5 GB). Watch the Voice pill at the top."})
            if voice.stt_status["state"] == "error":
                return self._json(501, {"error": "Speech model failed to load: " + voice.stt_status["error"]})
            raw = self._body(MAX_AUDIO)
            if not raw:
                return self._json(400, {"error": "no audio"})
            d = st.workspace / "_voice"
            d.mkdir(exist_ok=True)
            f = d / f"ui_{int(time.time() * 1000)}.webm"
            f.write_bytes(raw)
            try:
                with _stt_lock:                                   # one transcription at a time
                    r = voice.transcribe_full(cfg, f, language=lang)
            except RuntimeError as e:
                return self._json(501, {"error": str(e)})
            finally:
                f.unlink(missing_ok=True)
                for old in sorted(d.glob("*"))[:-20]:
                    old.unlink(missing_ok=True)
            return self._json(200, {"text": r["text"], "language": r["language"], "probability": r["probability"],
                                    "language_name": voice.lang_name(r["language"])})

    return H


def serve(cfg: Config, port: int = 8765, open_browser: bool = True, block: bool = True, url_file: Path | None = None):
    token = secrets.token_urlsafe(24)
    server = None
    for p in range(port, port + 15):
        try:
            st = State(cfg, token, p)
            server = ThreadingHTTPServer(("127.0.0.1", p), make_handler(st))
            break
        except OSError:
            continue
    if server is None:
        raise RuntimeError(f"no free port in {port}-{port + 14}")
    # The speech model is NOT loaded here: the floating mic (same process or another one) owns it, and a second copy would double
    # RAM/VRAM. A browser-mic request loads it on first use.
    jobs.prune(cfg)
    from . import observer
    observer.start(cfg)
    Ollama(cfg).warm_once(cfg.default_model)
    url = f"http://127.0.0.1:{st.port}/?t={token}"
    print(f"Workbench UI: {url}\n(keep this window open; Ctrl+C to stop. Background jobs keep running.)")
    if url_file:
        try:
            url_file.write_text(url, encoding="utf-8")
        except OSError:
            pass
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    if not block:
        return server
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def connect_view(cfg) -> dict:
    """Everything the Connect tab shows. Keys are never sent to the page (only whether one is saved)."""
    from . import cloud, mcp_client as mc, skillpacks
    c = cloud.settings(cfg)
    have = mc.servers(cfg)
    try:
        cat = mc.catalogue(cfg)
    except Exception:
        cat = {}
    return {
        "cloud": {**{k: v for k, v in c.items() if k != "key"}, "has_key": bool(c["key"]), "on": bool(cloud.active(cfg)),
                  "providers": [{"name": n, "default_model": "auto" if n != "custom" else p[2], "get": p[3],
                                "can": sorted(__import__("workbench.providers", fromlist=["x"]).REGISTRY[n].capabilities)}
                               for n, p in cloud.PROVIDERS.items()]},
        "connectors": [{"name": n, "why": p.get("why", ""), "group": p.get("group", ""), "key": p.get("key", ""), "get": p.get("get", ""),
                        "needs": p.get("needs", ""), "added": n in have, "tools": len(cat.get(n, []))} for n, p in mc.PRESETS.items()]
                      + [{"name": n, "why": "custom connector", "group": "custom", "key": "", "get": "", "needs": "", "added": True,
                          "tools": len(cat.get(n, []))} for n in have if n not in mc.PRESETS],
        "packs": [{"name": p["name"], "description": str(p.get("description", ""))[:160]} for p in skillpacks.load(cfg)],
        "video": (lambda e: {"on": bool(e), "model": e["model"] if e else "", "audio": bool(e and e["audio"]),
                             "presets": __import__("workbench.videogen", fromlist=["x"]).VIDEO_PRESETS})(
                  __import__("workbench.videogen", fromlist=["x"]).engine(cfg)),
    }


def connect_action(cfg, body: dict) -> str:
    from .llm import Ollama
    from .tools import REGISTRY, Ctx
    ctx = Ctx(cfg, Ollama(cfg))
    act = str(body.get("action", ""))
    if act == "connector_add":
        keys = {str(k): str(v) for k, v in (body.get("keys") or {}).items() if str(v).strip()}
        return REGISTRY["connector_add"].fn(ctx, preset=str(body.get("preset", "")), keys=keys, name=str(body.get("name", "")),
                                            command=str(body.get("command", "")), url=str(body.get("url", "")))
    if act == "connector_remove":
        return REGISTRY["connector_remove"].fn(ctx, str(body.get("name", "")))
    if act == "skillpack_import":
        return REGISTRY["skillpack_import"].fn(ctx, str(body.get("source", "")))
    if act == "video_engine":
        return REGISTRY["video_engine"].fn(ctx, key=str(body.get("key", "")), model=str(body.get("model", "")),
                                           audio=body.get("audio"), off=bool(body.get("off")))
    if act == "skillpack_remove":
        from . import skillpacks
        return "removed" if skillpacks.remove(cfg, str(body.get("name", ""))) else "not found (built-in packs cannot be removed)"
    raise ValueError(f"unknown action '{act}'")
