import io, json, threading, time, urllib.request, zipfile
from pathlib import Path
import pytest
from workbench import library, importers
from workbench.knowledge import KB
from workbench.tools.base import Ctx, ToolBox
from tests.conftest import FakeLLM


class Echo(FakeLLM):
    def chat(self, prompt, *, system=None, model=None, **kw):
        return "- point about " + prompt[-40:].replace("\n", " ")[:20]


def _pdf(path, text):
    pytest.importorskip("pypdf")
    from pypdf import PdfWriter
    w = PdfWriter(); w.add_blank_page(200, 200); w.write(str(path))


def test_chunks_cover_text():
    t = "\n\n".join(f"Paragraph {i}. " + "word " * 120 for i in range(10))
    ch = library.chunk_text(t)
    assert all(len(c) < 2300 for c in ch) and "Paragraph 9" in "".join(ch) and len(ch) > 3


def test_add_short_text_searchable_no_llm(cfg):
    r = library.add_text(cfg, "Prices", "My Upwork rate is 35 dollars per hour for LLM work.")
    assert r["status"] == "ready" and "35 dollars" in r["summary"]
    kb = KB(cfg); hits = kb.search("upwork rate"); kb.close()
    assert hits and hits[0]["source"] == "library:Prices"
    assert "Upwork" in importers.context_for(cfg, "what is my upwork rate")


def test_long_doc_summary_and_replace(cfg, tmp_path):
    f = tmp_path / "book.txt"
    f.write_text("\n\n".join(f"Chapter {i}. " + "alpha beta gamma " * 150 for i in range(30)))
    library.add_file(cfg, f, llm=Echo(), background=False)
    it = library.list_items(cfg)[0]
    assert it["status"] == "ready" and it["summary"] and it["chunks"] > 5
    out = library.read(cfg, "book.txt")
    assert "SUMMARY" in out and "chunks" in out
    assert "Chapter 0" in library.read(cfg, "book.txt", 1)
    library.add_file(cfg, f, llm=Echo(), background=False)          # same name replaces, no duplicates
    assert len(library.list_items(cfg)) == 1
    kb = KB(cfg); n = kb.db.execute("SELECT count(*) FROM docs WHERE source='library:book.txt'").fetchone()[0]; kb.close()
    assert n == it["chunks"] + 1
    assert library.remove(cfg, "book.txt") and not library.list_items(cfg)


def test_summary_sampling_is_bounded(cfg):
    llm = Echo()
    library.summarize(cfg, "x" * (library.PIECE * 200), llm)
    assert len(llm.calls) <= library.MAX_PIECES + 1


def test_docx_html_and_zip_of_docs(cfg, tmp_path):
    d = tmp_path / "a.docx"
    with zipfile.ZipFile(d, "w") as z:
        z.writestr("word/document.xml", "<w:p><w:r><w:t>Hello docx world</w:t></w:r></w:p>")
    h = tmp_path / "b.html"; h.write_text("<html><script>x=1</script><p>Visible html text</p></html>")
    z = tmp_path / "pack.zip"
    with zipfile.ZipFile(z, "w") as zz:
        zz.write(d, "docs/a.docx"); zz.write(h, "b.html"); zz.writestr("img.png", b"x")
    rows = library.add_file(cfg, z, background=False)
    assert len(rows) == 2
    kb = KB(cfg); assert kb.search("docx world") and kb.search("visible html") and not kb.search("script"); assert "x=1" not in library.read(cfg, "pack / b.html", 1); kb.close()


def test_chatgpt_zip_detected(cfg, tmp_path):
    conv = [{"title": "Trip", "mapping": {"1": {"message": {"author": {"role": "user"}, "content": {"parts": ["plan a trip to Hunza"]}, "create_time": 1}}}}]
    z = tmp_path / "export.zip"
    with zipfile.ZipFile(z, "w") as zz:
        zz.writestr("conversations.json", json.dumps(conv))
    rows = library.add_file(cfg, z, background=False)
    assert rows[0]["kind"] == "chatgpt"


def test_unsupported_and_pdf_errors(cfg, tmp_path):
    f = tmp_path / "x.exe"; f.write_bytes(b"MZ")
    with pytest.raises(ValueError):
        library.add_file(cfg, f)
    p = tmp_path / "blank.pdf"; _pdf(p, "")
    with pytest.raises(RuntimeError):
        library.add_file(cfg, p)


def test_agents_get_library_tools(cfg):
    names = ToolBox.expand(["web_search"])
    assert {"library_list", "library_read", "kb_search"} <= set(names)


def test_library_tools_run(cfg):
    library.add_text(cfg, "Me", "I live in Lahore and prefer small models.")
    ctx = Ctx(cfg, FakeLLM())
    import workbench.tools  # noqa: F401
    from workbench.tools.base import REGISTRY
    assert "Me" in REGISTRY["library_list"].fn(ctx)
    assert "Lahore" in REGISTRY["library_read"].fn(ctx, "Me")


def test_ui_endpoints(cfg, tmp_path):
    import socket, urllib.error
    from http.server import ThreadingHTTPServer
    from workbench import ui
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0)); port = so.getsockname()[1]
    st = ui.State(cfg, "tok", port)
    srv = ThreadingHTTPServer(("127.0.0.1", port), ui.make_handler(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def call(path, data=None, js=None):
        hdr = {"X-WB-Token": "tok"}
        if js is not None:
            data = json.dumps(js).encode(); hdr["Content-Type"] = "application/json"
        req = urllib.request.Request(base + path, data=data, headers=hdr, method="POST" if data is not None else "GET")
        try:
            r = urllib.request.urlopen(req, timeout=15); return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    try:
        code, r = call("/api/library/upload?name=notes.txt", b"Abuzar uses an RTX 3070 with 8GB VRAM.")
        assert code == 200 and r["added"][0]["name"] == "notes.txt"
        assert call("/api/library/upload?name=bad.exe", b"MZ")[0] == 400
        code, r = call("/api/library/text", js={"title": "Pasted", "text": "Client Acme pays on the 5th."})
        assert code == 200
        _, r = call("/api/library")
        assert {i["name"] for i in r["items"]} == {"notes.txt", "Pasted"}
        assert "Acme" in importers.context_for(cfg, "when does acme pay")
        assert call("/api/library/text", js={"text": "  "})[0] == 400
        assert call("/api/library/delete", js={"name": "Pasted"})[1]["removed"] is True
        assert [i["name"] for i in call("/api/library")[1]["items"]] == ["notes.txt"]
        assert not list((st.workspace / "_library_in").iterdir())          # temp upload cleaned
    finally:
        srv.shutdown()


def test_index_html_has_knowledge_tab():
    html = (Path(__file__).resolve().parents[1] / "src/workbench/static/index.html").read_text(encoding="utf-8")
    assert 'data-tab="lib"' in html and "/api/library/upload" in html and "Import ChatGPT export" in html
