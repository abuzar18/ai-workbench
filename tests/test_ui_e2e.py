"""Real-browser check of the web UI: permission banner, Stop all, Permissions tab, screen indicators. No JS errors allowed."""
import threading
import time
import pytest
from workbench import access, jobs
from tests.test_ui import _start

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def page(cfg):
    srv, st = _start(cfg)
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:
            pytest.skip("no chromium")
        pg = b.new_page(viewport={"width": 1300, "height": 800}, bypass_csp=True)   # only so the TEST can poll with wait_for_function
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.goto(f"http://127.0.0.1:{st.port}/?t=tok123")
        pg.wait_for_selector("#permBtn")
        yield pg, cfg, errors
        b.close()
    srv.shutdown()


def test_permission_prompt_is_shown_and_allow_resumes_the_task(page):
    pg, cfg, errors = page
    access.save(cfg, "none")
    res = {}
    t = threading.Thread(target=lambda: res.update(ok=access.ask(cfg, "screens", "2", tool="look_at_screen", timeout=20, task="check linkedin")))
    t.start()
    pg.wait_for_selector(".reqbox", timeout=8000)
    assert "see and use screen 2" in pg.inner_text(".reqbox") and "check linkedin" in pg.inner_text(".reqbox")
    assert "Permission needed" in pg.title()
    pg.click(".reqbox >> text=Allow")
    t.join(10)
    assert res["ok"] is True and access.load(cfg)["screens"] == [2]               # allowed AND applied
    pg.wait_for_function("document.querySelector('.reqbox') === null", timeout=8000)
    assert not errors, errors


def test_deny_blocks(page):
    pg, cfg, errors = page
    res = {}
    t = threading.Thread(target=lambda: res.update(ok=access.ask(cfg, "camera", timeout=20)))
    t.start()
    pg.wait_for_selector(".reqbox")
    pg.click(".reqbox >> text=Deny")
    t.join(10)
    assert res["ok"] is False


def test_permissions_tab_toggles_and_screen_indicators(page):
    pg, cfg, errors = page
    pg.click("#permBtn")
    pg.wait_for_selector(".scrrow")
    assert "visible" in pg.inner_text(".scrrow")                                   # default: shared and labelled as such
    for _ in range(8):                                                             # one row per monitor: stop them all (PCs with 2+ screens)
        btn = pg.query_selector(".scrrow >> text=Stop sharing")
        if not btn:
            break
        btn.click()
        pg.wait_for_timeout(400)
    pg.wait_for_function("[...document.querySelectorAll('.scrrow .badge')].every(b => b.textContent.includes('private'))", timeout=8000)
    assert access.load(cfg)["screens"] == "none" and "no screens" in pg.inner_text("#permBtn")
    pg.click("text=Ask me before sending / posting")
    pg.wait_for_function("true")
    time.sleep(1.2)
    assert access.load(cfg)["perms"]["confirm_send"] is True
    pg.click("text=Camera")
    time.sleep(1.2)
    assert access.load(cfg)["camera"] is False
    assert not errors, errors


def test_stop_all_button(page):
    pg, cfg, errors = page
    ids = [jobs.submit(cfg, f"task {i}", spawn=False) for i in range(2)]
    pg.wait_for_function("!document.querySelector('#stopAll').disabled", timeout=8000)
    assert "(2)" in pg.inner_text("#stopAll")
    pg.click("#stopAll")
    pg.wait_for_function("document.querySelector('#stopAll').disabled", timeout=8000)
    assert all(jobs.read_job(cfg, i)["status"] == "stopped" for i in ids)
    assert not errors, errors


def test_files_tab_lists_folders_and_downloads(page, monkeypatch):
    pg, cfg, errors = page
    from workbench import ui
    ws = cfg.resolve(cfg.paths.workspace)
    (ws / "exports").mkdir(parents=True, exist_ok=True)
    (ws / "exports" / "my short.mp4").write_bytes(b"\x00" * 2048)
    opened = []
    monkeypatch.setattr(ui, "open_in_explorer", lambda w, rel: opened.append(rel) or str(w / rel))
    pg.click(".tab[data-tab=files]")
    pg.wait_for_selector("text=Finished videos & images (ready to post) (1)", timeout=8000)
    assert pg.get_attribute("a.b[download='my short.mp4']", "href") == "/files/exports/my%20short.mp4?dl=1"
    with pg.expect_download() as dl:
        pg.click("a.b[download='my short.mp4']")
    assert dl.value.suggested_filename == "my short.mp4"
    pg.click("#pane .li button:text-is('Show')")
    pg.wait_for_function("document.querySelector('#toast').textContent.includes('Opened')", timeout=5000)
    assert opened == ["exports/my short.mp4"] and not errors, errors
