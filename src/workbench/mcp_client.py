"""MCP (Model Context Protocol) client: any MCP server (GitHub, Gmail, Notion, Slack, Playwright, filesystem, databases...) becomes
a connector the agents can call. Synchronous and dependency-free (JSON-RPC 2.0): stdio servers (a command, e.g. `npx -y
@modelcontextprotocol/server-github`) and remote servers over Streamable HTTP (a URL, optional headers/token).

Servers come from config.yaml `mcp.servers` and from data/memory/mcp_servers.json (`wb mcp add`). One connection per server per
process, started on first use and reused; tool lists are cached in data/cache/mcp_tools.json so prompts can show a menu without
starting every server. Server output is untrusted data (it may come from emails or web pages)."""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
import httpx
from .config import Config

PROTOCOL = "2025-06-18"
_pool: dict[str, "Server"] = {}
_pool_lock = threading.Lock()


class McpError(RuntimeError):
    pass


def servers(cfg: Config) -> dict[str, dict]:
    """name -> {command, args, env, cwd} or {url, headers}; config.yaml first, then the user-added file; disabled ones dropped."""
    out: dict[str, dict] = {}
    for name, spec in (getattr(cfg, "mcp", None).servers if getattr(cfg, "mcp", None) else {}).items():
        out[name] = dict(spec)
    p = _user_file(cfg)
    if p.exists():
        try:
            out.update(json.loads(p.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            pass
    return {k: v for k, v in out.items() if v.get("enabled", True) and (v.get("command") or v.get("url"))}


def _user_file(cfg: Config) -> Path:
    return cfg.resolve(cfg.paths.memory) / "mcp_servers.json"


def add_server(cfg: Config, name: str, spec: dict) -> None:
    p = _user_file(cfg)
    cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    cur[name] = spec
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cur, indent=1), encoding="utf-8")


def remove_server(cfg: Config, name: str) -> bool:
    p = _user_file(cfg)
    cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    gone = cur.pop(name, None) is not None
    p.write_text(json.dumps(cur, indent=1), encoding="utf-8")
    return gone


class Server:
    """One live MCP connection (stdio or HTTP)."""

    def __init__(self, name: str, spec: dict, timeout: float = 60):
        self.name, self.spec, self.timeout = name, spec, timeout
        self._id, self._lock = 0, threading.Lock()
        self._pending: dict[int, dict] = {}
        self._events: dict[int, threading.Event] = {}
        self.proc: subprocess.Popen | None = None
        self.http: httpx.Client | None = None
        self.session = ""
        self.stderr: list[str] = []

    # ---------------------------------------------------------------- transport
    def start(self) -> "Server":
        if self.spec.get("url"):
            self.http = httpx.Client(timeout=self.timeout, headers=dict(self.spec.get("headers") or {}))
        else:
            cmd = self.spec["command"]
            exe = shutil.which(cmd) or cmd                      # npx -> npx.cmd on Windows
            env = {**os.environ, **{k: str(v) for k, v in (self.spec.get("env") or {}).items()}}
            self.proc = subprocess.Popen([exe, *[str(a) for a in self.spec.get("args", [])]], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=self.spec.get("cwd") or None)
            threading.Thread(target=self._read, daemon=True).start()
            threading.Thread(target=self._read_err, daemon=True).start()
        r = self.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                        "clientInfo": {"name": "ai-workbench", "version": "1"}})
        self.info = r
        self.notify("notifications/initialized", {})
        return self

    def _read(self) -> None:
        for line in self.proc.stdout:                          # type: ignore[union-attr]
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue                                       # servers sometimes log to stdout
            mid = msg.get("id")
            if mid in self._events and ("result" in msg or "error" in msg):
                self._pending[mid] = msg
                self._events[mid].set()

    def _read_err(self) -> None:
        for line in self.proc.stderr:                          # type: ignore[union-attr]
            self.stderr = (self.stderr + [line.decode("utf-8", "replace").rstrip()])[-20:]

    def _send(self, msg: dict) -> None:
        if self.http is not None:
            raise AssertionError("http uses _post")
        if not self.proc or self.proc.poll() is not None:
            raise McpError(f"MCP server '{self.name}' is not running: {' | '.join(self.stderr[-5:])}")
        self.proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))   # type: ignore[union-attr]
        self.proc.stdin.flush()                                            # type: ignore[union-attr]

    def _post(self, msg: dict) -> dict | None:
        h = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json", "MCP-Protocol-Version": PROTOCOL}
        if self.session:
            h["Mcp-Session-Id"] = self.session
        r = self.http.post(self.spec["url"], json=msg, headers=h)          # type: ignore[union-attr]
        if r.headers.get("mcp-session-id"):
            self.session = r.headers["mcp-session-id"]
        if r.status_code == 202 or "id" not in msg:
            return None
        if r.status_code >= 400:
            raise McpError(f"MCP server '{self.name}' HTTP {r.status_code}: {r.text[:300]}")
        if "text/event-stream" in r.headers.get("content-type", ""):
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    try:
                        d = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    if d.get("id") == msg["id"]:
                        return d
            raise McpError(f"MCP server '{self.name}' sent no answer")
        return r.json()

    def request(self, method: str, params: dict, timeout: float | None = None) -> dict:
        with self._lock:
            self._id += 1
            mid = self._id
        msg = {"jsonrpc": "2.0", "id": mid, "method": method, "params": params}
        if self.http is not None:
            resp = self._post(msg) or {}
        else:
            ev = self._events[mid] = threading.Event()
            self._send(msg)
            if not ev.wait(timeout or self.timeout):
                self._events.pop(mid, None)
                raise McpError(f"MCP server '{self.name}' did not answer '{method}' in time. {' | '.join(self.stderr[-3:])}")
            resp = self._pending.pop(mid)
            self._events.pop(mid, None)
        if "error" in resp:
            e = resp["error"]
            raise McpError(f"{self.name}: {e.get('message', e)}")
        return resp.get("result", {})

    def notify(self, method: str, params: dict) -> None:
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if self.http is not None:
            self._post(msg)
        else:
            self._send(msg)

    # ---------------------------------------------------------------- MCP calls
    def list_tools(self) -> list[dict]:
        tools, cursor = [], None
        for _ in range(20):
            r = self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools += r.get("tools", [])
            cursor = r.get("nextCursor")
            if not cursor:
                break
        return tools

    def call_tool(self, tool: str, arguments: dict, timeout: float | None = None) -> str:
        r = self.request("tools/call", {"name": tool, "arguments": arguments or {}}, timeout=timeout or max(self.timeout, 120))
        parts = []
        for c in r.get("content", []) or []:
            if c.get("type") == "text":
                parts.append(c.get("text", ""))
            elif c.get("type") == "resource":
                res = c.get("resource", {})
                parts.append(res.get("text") or f"[resource {res.get('uri', '')}]")
            else:
                parts.append(f"[{c.get('type')} content]")
        if r.get("structuredContent") and not parts:
            parts.append(json.dumps(r["structuredContent"], ensure_ascii=False))
        text = "\n".join(p for p in parts if p).strip() or "(no output)"
        if r.get("isError"):
            raise McpError(f"{self.name}.{tool} failed: {text[:500]}")
        return text

    def close(self) -> None:
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
            if self.http:
                self.http.close()
        except Exception:
            pass


def connect(cfg: Config, name: str) -> Server:
    """The pooled connection to a configured server (started on first use, restarted if it died)."""
    specs = servers(cfg)
    if name not in specs:
        raise McpError(f"no MCP server '{name}'. Configured: {', '.join(specs) or 'none (add one: wb mcp add NAME -- COMMAND ARGS)'}")
    with _pool_lock:
        s = _pool.get(name)
        if s is None or (s.proc is not None and s.proc.poll() is not None):
            s = Server(name, specs[name], timeout=float(specs[name].get("timeout", 60))).start()
            _pool[name] = s
        return s


def close_all() -> None:
    with _pool_lock:
        for s in _pool.values():
            s.close()
        _pool.clear()


# ---------------------------------------------------------------- tool catalogue (cached)
def _cache(cfg: Config) -> Path:
    return cfg.resolve("data/cache/mcp_tools.json")


def catalogue(cfg: Config, refresh: bool = False) -> dict[str, list[dict]]:
    """server -> [{name, description, params}] for every configured server; cached so prompts never wait for servers."""
    p, specs = _cache(cfg), servers(cfg)
    cur: dict = {}
    if p.exists():
        try:
            cur = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cur = {}
    changed = False
    for name in specs:
        if refresh or name not in cur:
            try:
                cur[name] = [{"name": t["name"], "description": (t.get("description") or "")[:200],
                              "params": list((t.get("inputSchema") or {}).get("properties", {}).keys())[:10],
                              "required": list((t.get("inputSchema") or {}).get("required", []))[:10],
                              "schema": slim_schema(t.get("inputSchema") or {})}
                             for t in connect(cfg, name).list_tools()]
            except Exception as e:
                cur[name] = [{"name": "_error", "description": f"{type(e).__name__}: {e}"[:200], "params": [], "required": []}]
            changed = True
    for name in list(cur):
        if name not in specs:
            cur.pop(name)
            changed = True
    if changed:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(cur, indent=1, ensure_ascii=False), encoding="utf-8")
    return cur


def slim_schema(s: dict) -> dict:
    """The tool's input schema, small enough for a 6k-token context: property types + short descriptions + required."""
    props = {}
    for k, v in list((s.get("properties") or {}).items())[:12]:
        v = v if isinstance(v, dict) else {}
        p = {"type": v.get("type", "string")} if not isinstance(v.get("type"), list) else {"type": v["type"][0]}
        if v.get("description"):
            p["description"] = str(v["description"])[:120]
        if v.get("enum"):
            p["enum"] = v["enum"][:12]
        if p["type"] == "array":
            p["items"] = {"type": (v.get("items") or {}).get("type", "string")}
        props[k] = p
    return {"type": "object", "properties": props, "required": [r for r in s.get("required", []) if r in props]}


def tool_name(server: str, tool: str) -> str:
    """mcp_<server>__<tool>, only letters/digits/_ (what Ollama tool names accept)."""
    import re as _re
    return "mcp_" + _re.sub(r"\W", "_", server) + "__" + _re.sub(r"\W", "_", tool)


def native_tools(cfg: Config, limit: int = 24) -> dict[str, tuple[str, str, dict, str]]:
    """Connector tools as ordinary tools: name -> (server, real tool name, schema, description). From the cache only."""
    out = {}
    p = _cache(cfg)
    try:
        cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except json.JSONDecodeError:
        return {}
    for server in servers(cfg):
        for t in cur.get(server, []):
            if t["name"] == "_error" or len(out) >= limit:
                continue
            out[tool_name(server, t["name"])] = (server, t["name"], t.get("schema") or {"type": "object", "properties": {}},
                                                 f"[{server} connector] {t['description']}")
    return out


def menu(cfg: Config, limit: int = 1500) -> str:
    """Short connector menu for agent prompts ('' when no servers are configured). Never starts a server."""
    if not servers(cfg):
        return ""
    p = _cache(cfg)
    try:
        cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except json.JSONDecodeError:
        cur = {}
    lines = ["[CONNECTORS] Connected services. Call their tools DIRECTLY by these names (they are normal tools):"]
    for name in servers(cfg):
        tools = [t for t in cur.get(name, []) if t["name"] != "_error"]
        if not tools:
            lines.append(f"- {name}: (call connectors_list to see its tools)")
            continue
        lines.append(f"- {name}: " + "; ".join(f"{tool_name(name, t['name'])}({', '.join(t['required'] or t['params'][:3])})"
                                              for t in tools[:14]))
    text = "\n".join(lines)
    return text[:limit]


# Ready-made connectors: the most used MCP servers (researched 2026-11; package names verified against the official/vendor repos).
# "why" is shown by `wb mcp presets`; "key" = what the user must paste (env var or header); "get" = where to get it.
PRESETS: dict[str, dict] = {
    # --- everyday / free, no key
    "filesystem": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "{workspace}"],
                   "why": "read/write/search files in your workspace (Exports, Uploads...)", "group": "free"},
    "memory": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"],
               "why": "a knowledge graph memory of people/projects/facts across chats", "group": "free"},
    "sequential-thinking": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-sequential-thinking"],
                            "why": "step-by-step thinking scratchpad (helps small models plan)", "group": "free"},
    "playwright": {"command": "npx", "args": ["-y", "@playwright/mcp@latest", "--headless"],
                   "why": "Microsoft's browser automation server (open, click, fill forms on any site)", "group": "free"},
    "youtube": {"command": "npx", "args": ["-y", "@anaisbetts/mcp-youtube"],
                "why": "YouTube video transcripts/subtitles (research a video before editing or commenting)", "group": "free",
                "needs": "yt-dlp on PATH (wb setup --video)"},
    "context7": {"url": "https://mcp.context7.com/mcp", "why": "up-to-date library/API docs for coding", "group": "free"},
    "fetch": {"command": "uvx", "args": ["mcp-server-fetch"], "why": "fetch a URL as markdown", "group": "free", "needs": "pip install uv"},
    "git": {"command": "uvx", "args": ["mcp-server-git", "--repository", "{root}"], "why": "git status/diff/log/commit of a repo",
            "group": "free", "needs": "pip install uv"},
    "time": {"command": "uvx", "args": ["mcp-server-time"], "why": "time zones and conversions", "group": "free", "needs": "pip install uv"},
    # --- accounts (paste a key/token once)
    "github": {"url": "https://api.githubcopilot.com/mcp/", "headers": {"Authorization": "Bearer {GITHUB_TOKEN}"},
               "why": "GitHub repos, issues, PRs, code search (official GitHub server)", "group": "account",
               "key": "GITHUB_TOKEN", "get": "github.com > Settings > Developer settings > Personal access tokens"},
    "notion": {"command": "npx", "args": ["-y", "@notionhq/notion-mcp-server"], "env": {"NOTION_TOKEN": ""},
               "why": "read/write Notion pages and databases (notes, content calendar)", "group": "account",
               "key": "NOTION_TOKEN", "get": "notion.so/profile/integrations > New integration, then share pages with it"},
    "slack": {"command": "npx", "args": ["-y", "@zencoderai/slack-mcp-server"], "env": {"SLACK_BOT_TOKEN": "", "SLACK_TEAM_ID": ""},
              "why": "read and post Slack messages", "group": "account", "key": "SLACK_BOT_TOKEN", "get": "api.slack.com/apps > OAuth & Permissions"},
    "gmail": {"command": "npx", "args": ["-y", "@gongrzhe/server-gmail-autoauth-mcp"],
              "why": "read, search, draft and send Gmail (first run opens a Google sign-in once)", "group": "account",
              "needs": "a Google Cloud OAuth client file gcp-oauth.keys.json in %USERPROFILE%\.gmail-mcp (see the package README)"},
    "brave-search": {"command": "npx", "args": ["-y", "@brave/brave-search-mcp-server"], "env": {"BRAVE_API_KEY": ""},
                     "why": "Brave web/news/image/video search (free tier key)", "group": "account",
                     "key": "BRAVE_API_KEY", "get": "brave.com/search/api (free plan)"},
    "firecrawl": {"command": "npx", "args": ["-y", "firecrawl-mcp"], "env": {"FIRECRAWL_API_KEY": ""},
                  "why": "hosted scraping/crawling for sites our local browser cannot read", "group": "account",
                  "key": "FIRECRAWL_API_KEY", "get": "firecrawl.dev (free credits)"},
    "elevenlabs": {"command": "uvx", "args": ["elevenlabs-mcp"], "env": {"ELEVENLABS_API_KEY": ""},
                   "why": "studio-quality AI voices, voice cloning, sound effects for videos (paid after free credits)", "group": "account",
                   "key": "ELEVENLABS_API_KEY", "get": "elevenlabs.io > Profile > API keys", "needs": "pip install uv"},
    "stripe": {"command": "npx", "args": ["-y", "@stripe/mcp", "--tools=all"], "env": {"STRIPE_SECRET_KEY": ""},
               "why": "payments, invoices, customers (for selling your work)", "group": "account",
               "key": "STRIPE_SECRET_KEY", "get": "dashboard.stripe.com > Developers > API keys (use a restricted key)"},
}


def preset_spec(name: str, cfg: Config, values: dict[str, str]) -> tuple[dict, list[str]]:
    """A server spec from a preset: placeholders filled, keys from `values` put in env/headers. Returns (spec, missing keys)."""
    p = json.loads(json.dumps(PRESETS[name]))
    meta = {k: p.pop(k, None) for k in ("why", "group", "key", "get", "needs")}
    fill = {"workspace": str(cfg.resolve(cfg.paths.workspace)), "root": str(cfg.root)}
    p["args"] = [a.format(**fill) if "{" in a else a for a in p.get("args", [])]
    for k, v in values.items():
        if "env" in p and k in p["env"] or "headers" not in p:
            p.setdefault("env", {})[k] = v
    missing = [k for k, v in (p.get("env") or {}).items() if not v]
    if p.get("headers"):
        new = {}
        for hk, hv in p["headers"].items():
            for k in [x.strip("{}") for x in __import__("re").findall(r"\{\w+\}", hv)]:
                if values.get(k):
                    hv = hv.replace("{" + k + "}", values[k])
                else:
                    missing.append(k)
            new[hk] = hv
        p["headers"] = new
    if p.get("command") and not shutil.which(p["command"]):
        missing.append(f"program '{p['command']}' ({meta.get('needs') or 'install it'})")
    return p, missing
