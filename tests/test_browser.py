import http.server
import os
import threading
import pytest
from workbench.tools import browser, REGISTRY, Ctx
from workbench import observer, access

pw = pytest.importorskip("playwright.sync_api")

PAGE = b"""<html><title>T</title><body><h1>Hello page</h1><input placeholder="Name"><button onclick="document.title='clicked'">Go</button>
<div contenteditable="true" aria-label="Comment box"></div><a href="#x">A link</a></body></html>"""


@pytest.fixture
def site():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(PAGE)
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/"
    srv.shutdown()


def test_agent_browser_end_to_end(cfg, site, monkeypatch):
    if not browser.find_browser():
        pytest.skip("no chromium available")
    monkeypatch.setenv("WB_BROWSER_HEADLESS", "1")
    monkeypatch.setenv("WB_BROWSER_NOSANDBOX", "1")
    cfg.browser_port = 9341
    ctx = Ctx(cfg, None)
    try:
        out = REGISTRY["browser_open"].fn(ctx, site)
        assert "Hello page" in out and "button: Go" in out and "untrusted" in out
        n_btn = int([l for l in out.splitlines() if "button: Go" in l][0].split("]")[0][1:])
        n_in = int([l for l in out.splitlines() if "input" in l and "Name" in l][0].split("]")[0][1:])
        n_box = int([l for l in out.splitlines() if "Comment box" in l][0].split("]")[0][1:])
        REGISTRY["browser_type"].fn(ctx, n_in, "Abuzar")
        REGISTRY["browser_type"].fn(ctx, n_box, "nice post")                 # contenteditable
        REGISTRY["browser_click"].fn(ctx, n_btn)
        pg = browser._S["page"]
        assert pg.title() == "clicked"
        assert pg.input_value('[placeholder="Name"]') == "Abuzar"
        assert pg.inner_text('[aria-label="Comment box"]') == "nice post"
        assert pg.evaluate("!!document.getElementById('__wb_cursor')")       # the visible live cursor was drawn
        # a second process-like consumer reuses the same running browser instead of starting another
        browser.shutdown()
        assert "Hello page" in REGISTRY["browser_open"].fn(ctx, site)
    finally:
        browser.shutdown()
        import subprocess
        from tests.conftest import kill_test_browsers
        kill_test_browsers()                     # shutdown() keeps the window open by design; close the test's Chrome


def test_browser_refuses_when_screens_off(cfg):
    access.save(cfg, screens="none")
    with pytest.raises(PermissionError):
        browser.ensure(cfg)


def test_non_http_urls_are_refused(cfg):
    with pytest.raises(ValueError):
        REGISTRY["browser_open"].fn(Ctx(cfg, None), "file:///etc/passwd")


# ------------------------------------------------------------------ observer
class VisionLLM:
    def __init__(self, reply): self.reply, self.calls = reply, 0
    def vision(self, prompt, images):
        self.calls += 1
        assert all(os.path.exists(i) for i in images)             # the image exists while the model looks at it
        return self.reply


def _img(color):
    from PIL import Image
    return lambda cfg, m: Image.new("RGB", (400, 300), color)


def test_observer_learns_replies_and_deletes_screenshots(cfg):
    observer._state["prev"] = None
    observer.save(cfg, on=True, screen=1)
    llm = VisionLLM('{"app":"LinkedIn","partner":"Sara","their_message":"Are you open to a call?","user_reply":"Sure, Thursday works.","summary":"chat"}')
    assert observer.tick(cfg, llm, grab=_img("white"), title=lambda: "Sara | LinkedIn - Chrome") == "saved"
    assert not list((cfg.resolve(cfg.paths.memory) / "_obs").glob("*.png"))
    assert observer.tick(cfg, llm, grab=_img("white"), title=lambda: "x") == "unchanged" and llm.calls == 1
    ex = observer.style_examples(cfg)
    assert "Are you open to a call?" in ex and "Sure, Thursday works." in ex
    from workbench import humanize
    assert "Sure, Thursday works." in humanize.style_guide(cfg)            # reaches the writing agents
    observer.forget(cfg)
    assert observer.style_examples(cfg) == ""


def test_observer_respects_privacy_switches(cfg):
    observer._state["prev"] = None
    llm = VisionLLM("NONE")
    assert observer.tick(cfg, llm, grab=_img("white")) == "off"
    observer.save(cfg, on=True, screen=1)
    assert observer.tick(cfg, llm, grab=_img("white"), title=lambda: "My Bank - Incognito") == "private window"
    access.save(cfg, screens=[2])
    assert observer.tick(cfg, llm, grab=_img("white"), title=lambda: "x") in ("screen not shared", "no screen")
    assert llm.calls == 0
    assert observer.parse("NONE") is None and observer.parse("garbage") is None
    assert observer.parse('x {"user_reply":"","summary":""} y') is None


def test_read_all_loads_lazy_sections_below_the_fold(cfg, monkeypatch):
    if not browser.find_browser():
        pytest.skip("no chromium available")
    long_page = (b"<html><title>P</title><body><h1>Top</h1><div style='height:3000px'>filler</div><div id=more></div>"
                 b"<script>addEventListener('scroll',()=>{if(scrollY>500&&!window.d){window.d=1;document.getElementById('more').innerHTML="
                 b"'<h2>Experience</h2><div style=\"height:2500px\">Senior engineer</div><h2>Skills</h2><p>Python</p>'}})</script></body></html>")
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(long_page)
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("WB_BROWSER_HEADLESS", "1"); monkeypatch.setenv("WB_BROWSER_NOSANDBOX", "1")
    cfg.browser_port = 9342
    ctx = Ctx(cfg, None)
    try:
        first = REGISTRY["browser_open"].fn(ctx, f"http://127.0.0.1:{srv.server_port}/")
        assert "Experience" not in first                                      # the first screen alone would say it is missing
        full = REGISTRY["browser_read_all"].fn(ctx)
        assert "Experience" in full and "Skills" in full and "Python" in full
        assert browser._S["page"].evaluate("window.scrollY") == 0             # went back to the top
    finally:
        browser.shutdown()
        srv.shutdown()
        from tests.conftest import kill_test_browsers
        kill_test_browsers()
