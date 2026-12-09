"""Knowledge library: everything the user adds (ChatGPT export .zip, PDF, DOCX, text/markdown/CSV/JSON/HTML files, folders, pasted notes)
becomes searchable local memory plus a short summary the assistant can read instead of the whole document.

- Text is split into ~1800-char chunks in the SQLite full-text index (knowledge.py), source `library:<name>`.
- Long documents also get a map-reduce SUMMARY (small model, a few parallel calls) stored in the index and in library.json.
- Agents see it automatically: `importers.context_for` adds matching chunks/summaries to every task; tools `kb_search`, `library_list`, `library_read`.
Runs fully on this PC. Re-adding a file with the same name replaces it."""
from __future__ import annotations
import hashlib
import html
import json
import re
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from .config import Config
from .knowledge import KB
from .locks import file_lock

PREFIX = "library:"
CHUNK = 1800
SUMMARY_MIN = 3000            # shorter documents need no summary
PIECE = 5000                  # map step input size
MAX_PIECES = 24               # a 1000-page book is sampled evenly instead of costing hundreds of calls
TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".log", ".srt", ".vtt", ".xml", ".yaml", ".yml", ".ini", ".py", ".js", ".ts", ".sql", ".rtf"}
HTML_EXT = {".html", ".htm"}
SUPPORTED = TEXT_EXT | HTML_EXT | {".pdf", ".docx", ".zip"}
MAX_BYTES = 200 * 1024 * 1024


def _index_path(cfg: Config) -> Path:
    d = cfg.resolve(cfg.paths.memory)
    d.mkdir(parents=True, exist_ok=True)
    return d / "library.json"


def _load(cfg: Config) -> dict:
    p = _index_path(cfg)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _mutate(cfg: Config, fn) -> dict:
    p = _index_path(cfg)
    with file_lock(p.with_suffix(".lock"), timeout=15):
        data = _load(cfg)
        fn(data)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)
        return data


# ----------------------------------------------------------------------------- reading files
def _strip_html(t: str) -> str:
    t = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", t)
    t = re.sub(r"(?i)</(p|div|h\d|li|tr|br)\s*>|<br\s*/?>", "\n", t)
    return re.sub(r"[ \t]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t)))


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    return html.unescape(re.sub(r"<[^>]+>", "", xml))


def _pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise RuntimeError('PDF support needs: pip install pypdf   (or: pip install -e ".[all]")')
    out = []
    for i, page in enumerate(PdfReader(str(path)).pages, 1):
        t = (page.extract_text() or "").strip()
        if t:
            out.append(f"[page {i}]\n{t}")
    text = "\n\n".join(out)
    if not text.strip():
        raise RuntimeError("no text in this PDF (a scan?). Add it as images and ask the assistant to read them, or OCR it first.")
    return text


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return _pdf_text(path)
    if ext == ".docx":
        return _docx_text(path)
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", "replace") if b"\x00" not in raw[:2000] else raw.decode("utf-16", "replace")
    return _strip_html(text) if ext in HTML_EXT else text


def chunk_text(text: str, size: int = CHUNK) -> list[str]:
    """Paragraph-aware chunks of about `size` characters."""
    out, cur = [], ""
    for para in re.split(r"\n\s*\n", text.replace("\r", "")):
        para = para.strip()
        while len(para) > size:
            cut = max(para.rfind(". ", 0, size), para.rfind("\n", 0, size), para.rfind(" ", 0, size))
            cut = cut if cut > size * 0.4 else size
            if cur:
                out.append(cur); cur = ""
            out.append(para[:cut + 1].strip()); para = para[cut + 1:].strip()
        if len(cur) + len(para) + 2 > size and cur:
            out.append(cur); cur = ""
        cur = (cur + "\n\n" + para).strip() if para else cur
    if cur.strip():
        out.append(cur)
    return out


# ----------------------------------------------------------------------------- summaries
def summarize(cfg: Config, text: str, llm=None, name: str = "", goal: str = "") -> str:
    """Map-reduce: summarise evenly spaced pieces (in parallel), then merge. Keeps names, numbers and decisions."""
    if len(text) < SUMMARY_MIN:
        return " ".join(text.split())[:400]
    if llm is None:
        from .llm import Ollama
        llm = Ollama(cfg)
    pieces = [text[i:i + PIECE] for i in range(0, len(text), PIECE)]
    if len(pieces) > MAX_PIECES:
        step = len(pieces) / MAX_PIECES
        pieces = [pieces[int(i * step)] for i in range(MAX_PIECES)]
    sysm = "You condense documents for a personal knowledge base. Be factual; keep names, numbers, dates, decisions. No preamble."

    def one(p: str) -> str:
        return llm.chat(f"Summarise this part in at most 4 short bullet points:\n\n{p}", system=sysm, model=cfg.default_model).strip()
    with ThreadPoolExecutor(max_workers=max(1, min(3, cfg.jobs.parallel))) as ex:
        parts = [s for s in ex.map(one, pieces) if s]
    joined = "\n".join(parts)
    if len(joined) < 1500:
        return joined[:1500]
    final = llm.chat(f"Merge these notes about '{name}' into one summary of at most 200 words, then a line 'KEY FACTS:' with up to 8 short facts."
                     f"{(' Focus: ' + goal) if goal else ''}\n\n{joined[:12000]}",
                     system=sysm, model=cfg.default_model).strip()
    return final or joined[:1500]


# ----------------------------------------------------------------------------- adding
def _ingest(cfg: Config, name: str, text: str, kind: str, llm=None, background: bool = True) -> dict:
    text = text.strip()
    if not text:
        raise ValueError("no readable text in it")
    sha = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
    old = _load(cfg).get(name)
    if old and old.get("sha") == sha and old.get("status") == "ready":
        return {**old, "unchanged": True}                       # same content again: nothing to redo
    chunks = chunk_text(text)
    src = PREFIX + name
    kb = KB(cfg)
    try:
        kb.db.execute("DELETE FROM docs WHERE source = ?", (src,))
        for i, c in enumerate(chunks, 1):
            kb.db.execute("INSERT INTO docs VALUES (?,?,?,?)", (f"{name} #{i}/{len(chunks)}", c, src, str(int(time.time()))))
        kb.db.commit()
    finally:
        kb.close()
    need = len(text) >= SUMMARY_MIN
    rec = {"name": name, "kind": kind, "chars": len(text), "chunks": len(chunks), "added": time.time(),
           "status": "summarizing" if need else "ready", "summary": "" if need else " ".join(text.split())[:400], "error": "", "sha": sha}
    _mutate(cfg, lambda d: d.__setitem__(name, rec))
    if need:
        def work():
            try:
                s = summarize(cfg, text, llm, name)
                kb2 = KB(cfg)
                try:
                    kb2.db.execute("DELETE FROM docs WHERE source = ? AND title LIKE 'SUMMARY:%'", (src,))
                    kb2.db.execute("INSERT INTO docs VALUES (?,?,?,?)", (f"SUMMARY: {name}", s, src, str(int(time.time()))))
                    kb2.db.commit()
                finally:
                    kb2.close()
                _mutate(cfg, lambda d: d.get(name) and d[name].update(status="ready", summary=s))
            except Exception as e:
                _mutate(cfg, lambda d: d.get(name) and d[name].update(status="ready", error=f"no summary: {type(e).__name__}: {e}"[:200]))
        if background:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()
    return rec


def add_text(cfg: Config, title: str, text: str, llm=None, background: bool = True) -> dict:
    title = re.sub(r"\s+", " ", title).strip()[:120] or "Note " + time.strftime("%Y-%m-%d %H:%M")
    return _ingest(cfg, title, text, "note", llm, background)


def _is_chatgpt_zip(path: Path) -> bool:
    try:
        from .importers import _conv_files
        with zipfile.ZipFile(path) as z:
            return bool(_conv_files(z))
    except zipfile.BadZipFile:
        return False


def add_file(cfg: Config, path: str | Path, name: str | None = None, llm=None, background: bool = True) -> list[dict]:
    """Add one file (or a zip). Returns the library records created."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(str(p))
    if p.stat().st_size > MAX_BYTES:
        raise ValueError(f"{p.name} is larger than {MAX_BYTES // 2**20} MB")
    name = (name or p.name).strip()
    ext = p.suffix.lower()
    if ext == ".zip":
        if _is_chatgpt_zip(p):
            from .importers import import_chatgpt
            r = import_chatgpt(cfg, p, llm=llm, background=background)
            rec = {"name": name, "kind": "chatgpt", "chars": 0, "chunks": r["chunks"], "added": time.time(), "status": "summarizing" if r.get("digesting") else "ready",
                   "summary": (f"ChatGPT export: {r['new']} new, {r['updated']} updated, {r['unchanged']} unchanged chats ({r['total']} in memory, "
                               f"{len(r['projects'])} project group(s)). Digests by year/project are being written." if r.get("digesting") else
                               f"ChatGPT export: {r['new']} new, {r['updated']} updated, {r['unchanged']} unchanged chats ({r['total']} in memory)."), "error": ""}
            _mutate(cfg, lambda d: d.__setitem__(name, rec))
            return [rec]
        out = []
        with zipfile.ZipFile(p) as z:
            for info in z.infolist()[:500]:
                if info.is_dir() or Path(info.filename).suffix.lower() not in SUPPORTED - {".zip"} or info.file_size > MAX_BYTES:
                    continue
                tmp = cfg.resolve(cfg.paths.workspace) / "_library_tmp" / Path(info.filename).name
                tmp.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(z.read(info))
                try:
                    out += add_file(cfg, tmp, f"{p.stem} / {info.filename}", llm, background)
                except Exception as e:
                    out.append({"name": f"{p.stem} / {info.filename}", "status": "failed", "error": str(e)[:200]})
                finally:
                    tmp.unlink(missing_ok=True)
        if not out:
            raise ValueError("nothing readable in that zip (pdf, docx, txt, md, csv, json, html are supported)")
        return out
    if ext not in SUPPORTED:
        raise ValueError(f"'{ext or p.name}' is not supported. Supported: PDF, DOCX, TXT, MD, CSV, JSON, HTML, SRT, ZIP (ChatGPT export or a zip of documents).")
    return [_ingest(cfg, name, extract_text(p), ext.lstrip(".") or "text", llm, background)]


# ----------------------------------------------------------------------------- reading back
def list_items(cfg: Config) -> list[dict]:
    now = time.time()
    rows = []
    for rec in _load(cfg).values():
        r = dict(rec)
        if r.get("status") == "summarizing" and now - r.get("added", now) > 900:      # the process that was summarising died
            r["status"] = "ready"; r["error"] = r.get("error") or "no summary (interrupted)"
        rows.append(r)
    return sorted(rows, key=lambda r: -r.get("added", 0))


def remove(cfg: Config, name: str) -> bool:
    kb = KB(cfg)
    try:
        n = kb.db.execute("DELETE FROM docs WHERE source = ?", (PREFIX + name,)).rowcount
        if _load(cfg).get(name, {}).get("kind") == "chatgpt":
            n += kb.db.execute("DELETE FROM docs WHERE source LIKE 'chatgpt:%'").rowcount
            from . import importers
            importers.manifest_path(cfg).unlink(missing_ok=True)
        kb.db.commit()
    finally:
        kb.close()
    had = name in _load(cfg)
    _mutate(cfg, lambda d: d.pop(name, None))
    return bool(n or had)


def read(cfg: Config, name: str, part: int = 0) -> str:
    """part 0 = summary (+ how many sections); part N = the Nth 3000-char section of the full text."""
    rec = _load(cfg).get(name)
    if not rec:
        close = [k for k in _load(cfg) if name.lower() in k.lower()]
        if len(close) == 1:
            name, rec = close[0], _load(cfg)[close[0]]
        else:
            raise KeyError(f"no library item '{name}'. Items: {', '.join(list(_load(cfg))[:20]) or '(empty)'}")
    kb = KB(cfg)
    try:
        rows = kb.db.execute("SELECT title, body FROM docs WHERE source = ? AND title NOT LIKE 'SUMMARY:%' ORDER BY rowid", (PREFIX + name,)).fetchall()
    finally:
        kb.close()
    if part <= 0:
        return f"{name} ({rec['kind']}, {rec['chars']} chars, {len(rows)} chunks)\nSUMMARY:\n{rec.get('summary') or '(summary pending)'}\n\nRead more with library_read(name, part=1..{max(1, len(rows) // 2)})."
    body = "\n\n".join(b for _, b in rows)
    sec = body[(part - 1) * 3000: part * 3000]
    return sec or "(past the end)"
