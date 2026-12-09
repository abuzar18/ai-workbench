"""Ways to hand results back: a structured dashboard (rendered by us, so a small model only has to supply data)
or a free-form page. Output is one self-contained HTML file: no external scripts, nothing fetched.
Every text value is HTML-escaped, so web-sourced text can never inject markup or script into a dashboard."""
from __future__ import annotations
import base64
import html
import json
import re
from .base import register, Ctx

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--fg:#14171c;--mut:#667085;--line:#e4e7ec;--acc:#2f6fed}
@media(prefers-color-scheme:dark){:root{--bg:#0f1318;--card:#171c24;--fg:#e8ecf1;--mut:#97a1b0;--line:#27303c;--acc:#6ea0ff}}
*{box-sizing:border-box}body{margin:0;padding:24px;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,Segoe UI,Roboto,sans-serif}
h1{font-size:22px;margin:0 0 4px}.sub{color:var(--mut);margin-bottom:20px;font-size:13px}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));margin-bottom:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:14px}
.grid .card{margin:0}.lbl{color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.04em}
.val{font-size:26px;font-weight:650;margin-top:2px}.note{color:var(--mut);font-size:12px}
h2{font-size:14px;margin:0 0 10px;color:var(--mut);font-weight:600}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:start}
th{color:var(--mut);font-weight:600;font-size:12px}svg{width:100%;height:auto;display:block}
.bar{fill:var(--acc)}.axis{stroke:var(--line)}.t{fill:var(--fg);font-size:11px}.tm{fill:var(--mut);font-size:10px}
p{margin:0 0 10px;white-space:pre-wrap}ul{margin:0;padding-inline-start:20px}img{max-width:100%;border-radius:8px}
"""
MAX_ROWS, MAX_POINTS = 200, 60


def e(v) -> str:
    return html.escape(str(v), quote=True)


def _nums(vals) -> list[float]:
    out = []
    for v in vals:
        try:
            out.append(float(str(v).replace(",", "").replace("%", "").replace("$", "")))
        except ValueError:
            raise ValueError(f"chart value '{v}' is not a number")
    return out


def _fmt(x: float) -> str:
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:,.2f}".rstrip("0").rstrip(".")


def _bar(b: dict) -> str:
    labels, vals = [str(x) for x in b.get("labels", [])][:MAX_POINTS], _nums(b.get("values", []))[:MAX_POINTS]
    if not labels or len(labels) != len(vals):
        raise ValueError("bar chart needs labels and values of the same length")
    mx, row, lw = max(max(vals), 1e-9), 26, 150
    h = row * len(vals) + 6
    rows = "".join(
        f'<text class="t" x="0" y="{i * row + 17}">{e(l[:22])}</text>'
        f'<rect class="bar" x="{lw}" y="{i * row + 5}" height="16" rx="3" width="{max(2, (v / mx) * 360):.1f}"/>'
        f'<text class="tm" x="{lw + max(2, (v / mx) * 360) + 6:.1f}" y="{i * row + 17}">{e(_fmt(v))}</text>'
        for i, (l, v) in enumerate(zip(labels, vals)))
    return f'<svg viewBox="0 0 620 {h}" role="img">{rows}</svg>'


def _line(b: dict) -> str:
    labels, vals = [str(x) for x in b.get("labels", [])][:MAX_POINTS], _nums(b.get("values", []))[:MAX_POINTS]
    if len(vals) < 2 or len(labels) != len(vals):
        raise ValueError("line chart needs 2+ labels and values of the same length")
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    W, H, px, py = 620, 220, 40, 20
    pts = [(px + i * (W - 2 * px) / (len(vals) - 1), H - py - (v - lo) / span * (H - 2 * py)) for i, v in enumerate(vals)]
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    step = max(1, len(labels) // 8)
    ticks = "".join(f'<text class="tm" x="{pts[i][0]:.1f}" y="{H - 4}" text-anchor="middle">{e(labels[i][:10])}</text>'
                    for i in range(0, len(labels), step))
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="var(--acc)"/>' for x, y in pts)
    return (f'<svg viewBox="0 0 {W} {H}" role="img"><line class="axis" x1="{px}" y1="{H - py}" x2="{W - px}" y2="{H - py}"/>'
            f'<polyline points="{poly}" fill="none" stroke="var(--acc)" stroke-width="2.5"/>{dots}{ticks}'
            f'<text class="tm" x="2" y="{py}">{e(_fmt(hi))}</text><text class="tm" x="2" y="{H - py}">{e(_fmt(lo))}</text></svg>')


def render_blocks(title: str, blocks: list[dict], subtitle: str = "") -> str:
    out, stats = [], []

    def flush():
        if stats:
            out.append('<div class="grid">' + "".join(stats) + "</div>")
            stats.clear()

    for b in blocks:
        if not isinstance(b, dict):
            raise ValueError("each block must be an object like {\"type\":\"stat\",...}")
        t = b.get("type")
        if t == "stat":
            stats.append(f'<div class="card"><div class="lbl" dir="auto">{e(b.get("label", ""))}</div>'
                         f'<div class="val" dir="auto">{e(b.get("value", ""))}</div><div class="note" dir="auto">{e(b.get("note", ""))}</div></div>')
            continue
        flush()
        head = f'<h2 dir="auto">{e(b["title"])}</h2>' if b.get("title") else ""
        if t == "table":
            cols, rows = b.get("columns", []), b.get("rows", [])[:MAX_ROWS]
            body = "".join("<tr>" + "".join(f'<td dir="auto">{e(c)}</td>' for c in r) + "</tr>" for r in rows)
            out.append(f'<div class="card">{head}<table><thead><tr>' + "".join(f'<th dir="auto">{e(c)}</th>' for c in cols)
                       + f"</tr></thead><tbody>{body}</tbody></table></div>")
        elif t == "bar":
            out.append(f'<div class="card">{head}{_bar(b)}</div>')
        elif t == "line":
            out.append(f'<div class="card">{head}{_line(b)}</div>')
        elif t == "text":
            paras = "".join(f'<p dir="auto">{e(p)}</p>' for p in str(b.get("text", "")).split("\n\n"))
            out.append(f'<div class="card">{head}{paras}</div>')
        elif t == "list":
            out.append(f'<div class="card">{head}<ul>' + "".join(f'<li dir="auto">{e(i)}</li>' for i in b.get("items", [])) + "</ul></div>")
        elif t == "image":
            out.append(f'<div class="card">{head}<img alt="{e(b.get("caption", ""))}" src="{b["_data_uri"]}"><div class="note">{e(b.get("caption", ""))}</div></div>')
        else:
            raise ValueError(f"unknown block type '{t}'. Use stat, table, bar, line, text, list or image.")
    flush()
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(title)}</title><style>{CSS}</style></head><body><h1 dir="auto">{e(title)}</h1>'
            f'<div class="sub" dir="auto">{e(subtitle)}</div>{"".join(out)}</body></html>')


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:48] or "page"


def _save(ctx: Ctx, folder: str, name: str, content: str) -> str:
    rel = f"{folder}/{_slug(name)}.html"
    p = ctx.safe_path(rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    ctx.outputs.append(ctx.rel(p))
    return ctx.rel(p)


@register("create_dashboard",
          "Present results as a dashboard page. blocks = list of objects: "
          '{"type":"stat","label":"","value":"","note":""} | {"type":"table","title":"","columns":[],"rows":[[]]} | '
          '{"type":"bar","title":"","labels":[],"values":[]} | {"type":"line","title":"","labels":[],"values":[]} | '
          '{"type":"text","title":"","text":""} | {"type":"list","title":"","items":[]} | {"type":"image","path":"workspace file","caption":""}. '
          "Use only real numbers you obtained; never invent data.",
          {"title": {"type": "string"}, "blocks": {"type": "array", "items": {"type": "object"}},
           "subtitle": {"type": "string"}, "filename": {"type": "string"}}, ("title", "blocks"))
def create_dashboard(ctx: Ctx, title: str, blocks, subtitle: str = "", filename: str = "") -> str:
    if isinstance(blocks, str):
        blocks = json.loads(blocks)
    if not isinstance(blocks, list) or not blocks:
        raise ValueError("blocks must be a non-empty list")
    for b in blocks:
        if isinstance(b, dict) and b.get("type") == "image":
            p = ctx.safe_path(b.get("path", ""))
            if p.stat().st_size > 2_000_000:
                raise ValueError("image too large for a dashboard (2 MB max)")
            mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}.get(p.suffix[1:].lower())
            if not mime:
                raise ValueError("image must be png, jpg, gif or webp")
            b["_data_uri"] = f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode()
    rel = _save(ctx, "dashboards", filename or title, render_blocks(title, blocks, subtitle))
    return f"dashboard saved as {rel}. It opens in the UI viewer. Tell the user in one line what it shows."


@register("create_page",
          "Create a free-form self-contained HTML page (inline CSS/JS only; external scripts and network access are blocked). "
          "Use for something interactive or visual that a dashboard cannot express.",
          {"title": {"type": "string"}, "html": {"type": "string"}, "filename": {"type": "string"}}, ("title", "html"))
def create_page(ctx: Ctx, title: str, html: str, filename: str = "") -> str:  # noqa: A002
    if len(html) > 400_000:
        raise ValueError("page too large (400 KB max)")
    if "<html" not in html.lower():
        html = (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{e(title)}</title><style>{CSS}</style></head><body>{html}</body></html>')
    rel = _save(ctx, "pages", filename or title, html)
    return f"page saved as {rel}. It opens in the UI viewer."
