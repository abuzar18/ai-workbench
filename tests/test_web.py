"""Web research: parallel engines, JS/bot-wall detection, listing pages keep product cards, one-call research with sources."""
import sys
import types
from workbench.tools import web, REGISTRY, Ctx
from tests.conftest import FakeLLM


def test_listing_page_keeps_product_cards_and_tables():
    cards = "".join(f'<div class="card"><a>Redragon M{i} Gaming Mouse 12400 DPI</a><span>Rs. {3000 + i * 100}</span></div>' for i in range(30))
    raw = f"<html><body><header>Menu</header><main><p>Mice</p>{cards}<table><tr><td>Weight</td><td>85 g</td></tr></table></main></body></html>"
    t = web._to_text(raw)
    assert "Redragon M7 Gaming Mouse" in t and "Rs. 3700" in t and "85 g" in t


def test_thin_detects_js_shells_and_bot_walls():
    shell = "<html><script>" + "x" * 40000 + "</script><body>STRN Number : 1</body></html>"
    assert web.thin(web._to_text(shell), shell)
    assert web.thin("Performing security verification. Please wait.", "<html>...</html>")
    real = "<html><body>" + "<p>" + "A real paragraph with content. " * 40 + "</p>" * 3 + "</body></html>"
    assert not web.thin(web._to_text(real), real)


def test_passages_picks_relevant_rows_and_dedupes():
    text = "\n".join(["Free delivery all over Pakistan and easy returns.", "Logitech G102 LightSync 8000 DPI 85g Rs. 4,400",
                      "Logitech G102 LightSync 8000 DPI 85g Rs. 4,400", "About our company and our mission statement here.",
                      "Razer DeathAdder Essential 6400 DPI 96g price Rs. 5,999"])
    p = web.passages(text, "gaming mouse price weight dpi", 400)
    assert "G102" in p and "DeathAdder" in p and p.count("G102 LightSync") == 1 and "mission" not in p


def test_research_one_call_parallel_with_sources(cfg, monkeypatch):
    class DDGS:
        def __init__(self, **k): pass
        def text(self, q, max_results=8, backend="duckduckgo", **k):
            return [{"title": f"Shop {i} {backend}", "href": f"https://shop{i}.example/p", "body": "mouse"} for i in range(3)] + \
                   [{"title": "Video", "href": "https://www.youtube.com/watch?v=1", "body": "x"}]
    monkeypatch.setitem(sys.modules, "ddgs", types.SimpleNamespace(DDGS=DDGS))
    monkeypatch.setattr(web, "check_url", lambda u: None)
    pages = {f"https://shop{i}.example/p": f"Header\nG{i} Gaming Mouse 26000 DPI 59g Rs. {4000 + i}\nFooter text about returns and policies here."
             for i in range(3)}
    monkeypatch.setattr(web, "fetch_text", lambda ctx, u, **k: (pages[u], "http") if u != "https://shop2.example/p" else (_ for _ in ()).throw(RuntimeError("bot check")))
    llm = FakeLLM(['{"queries": ["gaming mouse under 10000 pkr", "best budget mouse pakistan price", "mouse specs weight"]}'])
    ctx = Ctx(cfg, llm)
    out = REGISTRY["research"].fn(ctx, "best budget gaming mouse in Pakistan under 10000 PKR", sources=3)
    assert "[1]" in out and "[2]" in out and "Rs. 4000" in out and "youtube" not in out
    assert "1 could not be read" in out and "https://shop0.example/p" in ctx.visited
    assert "gaming mouse under 10000 pkr" in out                                   # the model's extra phrasings were searched


def test_fetch_falls_back_to_the_browser_when_blocked(cfg, monkeypatch):
    monkeypatch.setattr(web, "_http_get", lambda u: (403, u, "Forbidden"))
    monkeypatch.setattr(web, "_browser_get", lambda u, wait_ms=2500: "<html><body>" + "<p>Spec table: 26000 DPI, 59 g, Rs. 7,999</p>" * 30 + "</body></html>")
    text, how = web.fetch_text(Ctx(cfg, None), "https://shop.example/p")
    assert how == "browser" and "26000 DPI" in text
    assert web.fetch_text(Ctx(cfg, None), "https://shop.example/p")[1] == "cache"             # second read: no network
    monkeypatch.setattr(web, "_http_get", lambda u: (404, u, "nope"))
    try:
        web.fetch_text(Ctx(cfg, None), "https://shop.example/missing")
        raise AssertionError("404 must raise")
    except RuntimeError as e:
        assert "HTTP 404" in str(e)


def test_crawl_dedupes_index_pages_and_reads_relevant_links_first(cfg, monkeypatch):
    from workbench.tools import crawl
    site = {
        "https://d.example/docs/": ('<a href="intro.html">i</a><a href="index.html">x</a><a href="lists.html">l</a>'
                                    '<a href="/login">x</a><a href="https://other.example/a">o</a>', "Docs home"),
        "https://d.example/docs/lists.html": ("", "List comprehensions make lists from loops."),
        "https://d.example/docs/intro.html": ("", "Introduction text."),
    }
    read = []
    def page(ctx, url):
        read.append(url)
        raw, text = site.get(url, ("", ""))
        return text, crawl.links(raw, url)
    monkeypatch.setattr(crawl, "_page", page)
    monkeypatch.setattr(crawl.web, "check_url", lambda u: None)
    out = REGISTRY["crawl_site"].fn(Ctx(cfg, None), "https://d.example/docs/", query="list comprehension", max_pages=2)
    assert read == ["https://d.example/docs/", "https://d.example/docs/lists.html"]     # relevant page before intro; index.html = home
    assert "List comprehensions" in out and "other.example" not in out


def test_extract_data_forces_the_schema_and_saves_csv(cfg, monkeypatch):
    import json as _json
    monkeypatch.setattr(web, "fetch_text", lambda ctx, u, **k: ("G102 Rs. 4,400\nM711 Rs 4,700", "http"))
    seen = {}
    class L:
        def chat(self, prompt, *, system=None, model=None, think=False, json_mode=False, schema=None):
            seen["schema"] = schema
            return _json.dumps({"items": [{"name": "G102", "price": "Rs. 4,400"}, {"name": "M711", "price": "Rs 4,700"}, {"name": "", "price": ""}]})
    ctx = Ctx(cfg, L())
    out = REGISTRY["extract_data"].fn(ctx, "https://shop.example/mice", ["Name", "Price"], save_csv="exports/m.csv")
    assert "2 row(s)" in out and "saved 2 rows to exports/m.csv" in out
    assert seen["schema"]["properties"]["items"]["items"]["required"] == ["name", "price"]
    assert ctx.safe_path("exports/m.csv").read_text(encoding="utf-8-sig").splitlines()[1] == "G102,\"Rs. 4,400\""


def test_chat_json_sends_schema_and_falls_back(cfg):
    from workbench.llm import chat_json, obj, STR
    class WithSchema:
        def chat(self, p, **k):
            assert k["schema"] == obj({"a": STR})
            return '{"a": "x"}'
    class Old:
        def chat(self, p, *, system=None, model=None, think=False, json_mode=False):
            return 'here: {"a": "y"} done'
    assert chat_json(WithSchema(), "q", system="s", schema=obj({"a": STR})) == {"a": "x"}
    assert chat_json(Old(), "q", system="s", schema=obj({"a": STR})) == {"a": "y"}
    class Broken:
        def chat(self, p, **k):
            return "not json"
    assert chat_json(Broken(), "q", system="s") == {}
