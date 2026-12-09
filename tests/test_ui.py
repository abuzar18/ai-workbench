import json
import threading
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
import pytest
from workbench import ui, jobs


def _start(cfg):
    st = ui.State(cfg, "tok123", 0)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ui.make_handler(st))
    st.port = srv.server_address[1]
    srv.RequestHandlerClass = ui.make_handler(st)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, st


def req(st, path, method="GET", body=None, headers=None, host=None):
    h = {"Host": host or f"127.0.0.1:{st.port}"}
    h.update(headers or {})
    r = urllib.request.Request(f"http://127.0.0.1:{st.port}{path}", data=body, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def test_auth_and_host(cfg):
    srv, st = _start(cfg)
    try:
        assert req(st, "/api/state")[0] == 401
        assert req(st, "/api/state", headers={"X-WB-Token": "tok123"}, host="evil.com")[0] == 403
        code, body, _ = req(st, "/api/state", headers={"X-WB-Token": "tok123"})
        assert code == 200 and "jobs" in json.loads(body)
        assert req(st, "/")[0] == 401
        code, page, hdr = req(st, "/?t=tok123")
        assert code == 200 and b"tok123" in page and b"__WB_TOKEN__" not in page and "HttpOnly" in hdr["Set-Cookie"]
        # cross-site POST (bad origin) refused even with token
        assert req(st, "/api/ask", "POST", b'{"task":"x"}', {"X-WB-Token": "tok123", "Origin": "http://evil.com"})[0] == 403
    finally:
        srv.shutdown()


def test_ask_creates_queued_job(cfg, monkeypatch):
    orig = jobs.submit
    monkeypatch.setattr(jobs, "submit", lambda c, t, **kw: orig(c, t, **{**kw, "spawn": False}))
    from workbench import dispatch
    monkeypatch.setattr(dispatch, "triage", lambda *a, **k: ("task", "", ""))      # a real Ollama on the PC would answer it as chat
    srv, st = _start(cfg)
    try:
        H = {"X-WB-Token": "tok123", "Content-Type": "application/json"}
        code, body, _ = req(st, "/api/ask", "POST", json.dumps({"task": "اردو میں جواب دو", "lang": "ur", "via_voice": True}).encode(), H)
        jid = json.loads(body)["id"]
        assert code == 200
        code, body, _ = req(st, "/api/job/" + jid, headers=H)
        j = json.loads(body)
        assert j["status"] == "queued" and j["lang"] == "ur" and j["task"].startswith("اردو")
        assert req(st, "/api/ask", "POST", b'{"task":"  "}', H)[0] == 400
    finally:
        srv.shutdown()


def test_transcribe(cfg, monkeypatch):
    from workbench import voice
    monkeypatch.setattr(voice, "transcribe_full", lambda c, p, language=None: {"text": "hello", "language": language or "en", "probability": 0.9})
    srv, st = _start(cfg)
    try:
        H = {"X-WB-Token": "tok123"}
        code, body, _ = req(st, "/api/transcribe?lang=ur", "POST", b"RIFFfake", H)
        assert code == 200 and json.loads(body)["language"] == "ur"
        assert req(st, "/api/transcribe", "POST", b"", H)[0] == 400
    finally:
        srv.shutdown()


def test_files_sandboxed_and_traversal(cfg):
    srv, st = _start(cfg)
    try:
        d = st.workspace / "dashboards"
        d.mkdir()
        (d / "a.html").write_text("<h1>hi</h1>")
        (st.workspace / "x.exe").write_bytes(b"MZ")
        (cfg.root / "secret.txt").write_text("nope")
        H = {"X-WB-Token": "tok123"}
        code, body, hdr = req(st, "/files/dashboards/a.html", headers=H)
        assert code == 200 and "sandbox" in hdr["Content-Security-Policy"] and "default-src 'none'" in hdr["Content-Security-Policy"]
        assert req(st, "/files/dashboards/a.html")[0] == 401
        assert req(st, "/files/x.exe", headers=H)[0] == 415
        assert req(st, "/files/..%2Fsecret.txt", headers=H)[0] == 404
        assert req(st, "/files/%2e%2e/secret.txt", headers=H)[0] == 404
    finally:
        srv.shutdown()


def test_static_page_never_uses_innerhtml():
    html = (ui.STATIC).read_text(encoding="utf-8")
    assert "innerHTML" not in html and "document.write" not in html and "eval(" not in html
