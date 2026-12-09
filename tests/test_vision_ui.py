"""Vision detection of custom UI elements (OCR + shapes + set-of-marks) and background clicking by target."""
import pytest
from workbench.tools import vision_ui as v, REGISTRY, Ctx

pytest.importorskip("rapidocr_onnxruntime")
pytest.importorskip("cv2")


def app_image():
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (800, 300), (30, 30, 36))
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 22)
    except OSError:
        f = ImageFont.truetype("DejaVuSans.ttf", 22)
    for x, t in ((40, "Home"), (200, "Search"), (380, "Your Library"), (600, "Settings")):
        d.rounded_rectangle([x - 10, 40, x + 140, 90], 12, outline=(200, 200, 200), width=2)
        d.text((x, 50), t, font=f, fill=(240, 240, 240))
    d.ellipse([360, 180, 420, 240], outline=(30, 215, 96), width=4)        # a play icon with no text
    d.polygon([(382, 195), (382, 225), (405, 210)], fill=(30, 215, 96))
    return img


def test_detect_reads_labels_and_finds_icons():
    els = v.detect(app_image())
    texts = [e["text"] for e in els if e["kind"] == "text"]
    assert {"Home", "Search", "Your Library", "Settings"} <= set(texts)
    shapes = [e for e in els if e["kind"] == "shape"]
    assert any(350 <= v.center(e)[0] <= 430 and 170 <= v.center(e)[1] <= 250 for e in shapes)      # the play icon
    assert not any(e["kind"] == "shape" and 180 <= v.center(e)[0] <= 350 and v.center(e)[1] < 100 for e in els)  # outline around 'Search' dropped
    assert v.match_text(els, "library")["text"] == "Your Library" and v.match_text(els, "SETTINGS")["text"] == "Settings"
    assert v.match_text(els, "logout") is None


def test_click_by_text_without_model_and_by_vision_for_icons(cfg, monkeypatch):
    img = app_image()
    clicks = []
    monkeypatch.setattr(v, "_capture", lambda ctx, w: (11, "Spotify", img, (100, 50, 900, 350)))
    monkeypatch.setattr(v.bg, "_post_click", lambda h, x, y, double=False, right=False: clicks.append((h, x, y)))
    out = REGISTRY["win_click_element"].fn(Ctx(cfg, None), "Spotify", "search")
    assert "“Search”" in out and "found by text" in out
    h, x, y = clicks[-1]
    assert h == 11 and 290 <= x <= 380 and 100 <= y <= 135                    # screen coords = window rect + element centre

    class Eyes:
        def vision(self, prompt, images, **k):
            assert "Which number is" in prompt and images[0].endswith(".png")
            els = v.detect(img)
            icon = next(e for e in els if e["kind"] == "shape" and 350 <= v.center(e)[0] <= 430)
            return '{"number": %d, "why": "green play circle"}' % icon["id"]
    out = REGISTRY["win_click_element"].fn(Ctx(cfg, Eyes()), "Spotify", "the green play button")
    assert "found by vision" in out and 450 <= clicks[-1][1] <= 530 and 230 <= clicks[-1][2] <= 300
    with pytest.raises(LookupError, match="Visible text"):
        REGISTRY["win_click_element"].fn(Ctx(cfg, None), "Spotify", "logout")


def test_win_find_lists_elements_with_coordinates(cfg, monkeypatch):
    img = app_image()
    monkeypatch.setattr(v, "_capture", lambda ctx, w: (11, "Spotify", img, (0, 0, 800, 300)))
    out = REGISTRY["win_find"].fn(Ctx(cfg, None), "Spotify")
    assert "“Search” at (" in out and "(icon/button) at (" in out
    assert "“Settings”" in REGISTRY["win_find"].fn(Ctx(cfg, None), "Spotify", filter="sett")
