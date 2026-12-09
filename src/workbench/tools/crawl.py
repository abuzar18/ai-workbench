"""Local, free Firecrawl/Crawl4AI-style tools on our own Playwright pipeline (web.fetch_text): crawl a site, and extract structured
data (a table of products, a list of jobs...) into a JSON schema the model is FORCED to follow (Ollama structured outputs).
Works on any site, local or international; JavaScript pages and bot-walled pages go through the headless browser."""
from __future__ import annotations
import csv
import json
import re
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urldefrag, urlparse
from .base import register, Ctx
from . import web

SKIP = re.compile(r"\.(jpg|jpeg|png|gif|webp|svg|ico|css|js|pdf|zip|rar|mp4|mp3|woff2?)(\?|$)|/(login|signin|signup|cart|checkout|account|wp-admin)\b",
                  re.I)


def norm(u: str) -> str:
    """One URL per page: /docs/index.html == /docs == /docs/."""
    return re.sub(r"/(index|default)\.(html?|php|aspx?)$", "", u, flags=re.I).rstrip("/")


def relevance(url: str, words: set[str]) -> int:
    path = urlparse(url).path.lower()
    return sum(1 for w in words if w in path)


def links(raw_html: str, base: str) -> list[str]:
    out = []
    for href in re.findall(r"""href\s*=\s*["']([^"'#]+)""", raw_html, re.I):
        u = urldefrag(urljoin(base, href.strip()))[0]
        if u.startswith(("http://", "https://")) and not SKIP.search(u):
            out.append(u)                                  # the real URL (fetch it as is); norm() is only for duplicates
    return list(dict.fromkeys(out))


def _page(ctx: Ctx, url: str) -> tuple[str, list[str]]:
    """(text, links) of one page: plain HTTP first, the headless browser for JS pages / blocks."""
    raw = ""
    try:
        status, final, raw = web._http_get(url)
        if status >= 400 or web.thin(web._to_text(raw, final), raw):
            raw = web._browser_get(url)
    except Exception:
        raw = web._browser_get(url)
    return web._to_text(raw, url), links(raw, url)


@register("crawl_site", "Crawl a website (like Firecrawl/Crawl4AI, local): start at a URL, follow links on the SAME site, read up to "
          "max_pages pages in parallel (JavaScript pages via an invisible browser), and return each page's relevant text for `query`. "
          "Use for 'everything about X on this site', docs sections, all products in a category. path: only follow URLs containing it.",
          {"url": {"type": "string"}, "query": {"type": "string"}, "max_pages": {"type": "integer"}, "path": {"type": "string"}},
          ("url",))
def crawl_site(ctx: Ctx, url: str, query: str = "", max_pages: int = 8, path: str = "") -> str:
    web.check_url(url)
    host = urlparse(url).hostname
    limit = max(1, min(int(max_pages or 8), 25))
    words = {w for w in re.findall(r"[a-z0-9]{3,}", (query or "").lower())} | \
            {w[:-1] for w in re.findall(r"[a-z0-9]{4,}", (query or "").lower()) if w.endswith("s")}
    queue, seen, pages = deque([url]), {norm(url)}, []
    with ThreadPoolExecutor(4) as ex:
        while queue and len(pages) < limit:
            batch = [queue.popleft() for _ in range(min(4, len(queue), limit - len(pages)))]
            for u, res in zip(batch, ex.map(lambda x: _safe(ctx, x), batch)):
                text, found = res
                if text:
                    pages.append((u, text))
                for v in found:
                    if norm(v) not in seen and urlparse(v).hostname == host and (not path or path in v):
                        seen.add(norm(v))
                        queue.append(v)
            if words:                                       # pages whose address matches the query are read first
                queue = deque(sorted(queue, key=lambda v: -relevance(v, words)))
    if not pages:
        return f"could not read any page of {url}"
    budget = max(400, 6500 // len(pages))
    q = query or urlparse(url).path.replace("/", " ")
    body = "\n\n".join(f"[{i}] {u}\n{web.passages(t, q, budget) if q.strip() else t[:budget]}" for i, (u, t) in enumerate(pages, 1))
    for u, _ in pages:
        ctx.visited.add(u)
    return f"{web.NOTE}Crawled {len(pages)} pages of {host} ({len(seen)} links found).\n{body}"


def _safe(ctx: Ctx, url: str) -> tuple[str, list[str]]:
    try:
        web.check_url(url)
        return _page(ctx, url)
    except Exception:
        return "", []


def schema_for(fields: list[str], many: bool) -> dict:
    item = {"type": "object", "properties": {f: {"type": "string"} for f in fields}, "required": list(fields)}
    return {"type": "object", "properties": {"items": {"type": "array", "items": item}}, "required": ["items"]} if many else item


@register("extract_data", "Extract STRUCTURED data from a web page into fields you name (like Firecrawl extract): e.g. fields "
          "['name','price','sensor','weight'] with many=true gives one row per product on a shop page. Only values that are on the page; "
          "missing ones are empty. save_csv: a workspace path (e.g. exports/mice.csv) to also save the rows as a spreadsheet.",
          {"url": {"type": "string"}, "fields": {"type": "array", "items": {"type": "string"}}, "many": {"type": "boolean"},
           "instructions": {"type": "string"}, "save_csv": {"type": "string"}}, ("url", "fields"))
def extract_data(ctx: Ctx, url: str, fields: list, many: bool = True, instructions: str = "", save_csv: str = "") -> str:
    from ..llm import chat_json
    names = [re.sub(r"[^\w]+", "_", str(f).strip().lower()).strip("_") for f in (fields or []) if str(f).strip()][:12]
    if not names:
        raise ValueError("give at least one field name, e.g. ['name', 'price']")
    text, how = web.fetch_text(ctx, url)
    q = " ".join(names) + " " + instructions
    page = web.passages(text, q, 9000) if len(text) > 9000 else text
    system = ("Extract data from the PAGE TEXT into the JSON schema. Copy values exactly as written on the page (prices with their "
              "currency, units included). A value that is not on the page is an empty string: NEVER guess or use outside knowledge. "
              + ("One item per distinct product/entry on the page. " if many else "") + (instructions or ""))
    data = chat_json(ctx.llm, f"PAGE ({url}):\n{page}", system=system, schema=schema_for(names, many))
    rows = data.get("items", []) if many else [data]
    rows = [{k: str(r.get(k, "")).strip() for k in names} for r in rows if isinstance(r, dict)]
    rows = [r for r in rows if any(r.values())]
    ctx.visited.add(url)
    note = ""
    if save_csv and rows:
        p = ctx.safe_path(save_csv if save_csv.lower().endswith(".csv") else save_csv + ".csv")
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", newline="", encoding="utf-8-sig") as f:          # utf-8-sig: Excel shows Urdu/₨ correctly
            w = csv.DictWriter(f, fieldnames=names)
            w.writeheader()
            w.writerows(rows)
        ctx.outputs.append(ctx.rel(p))
        note = f"\nsaved {len(rows)} rows to {ctx.rel(p)}"
    if not rows:
        return f"no {', '.join(names)} found on {url} (read via {how})."
    return (f"{web.NOTE}{len(rows)} row(s) from {url} (read via {how}):\n" + json.dumps(rows[:40], ensure_ascii=False, indent=0)[:6000]
            + note)
