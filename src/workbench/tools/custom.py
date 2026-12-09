"""Tool-builder: when no existing tool can do the job the assistant must (1) search the web for how,
(2) create the tool, (3) use it. Step 1 is enforced in code: create_tool refuses unless this task
actually searched/opened at least one of the source URLs it cites.

Custom tools are plain Python files in data/custom_tools/. Each runs in its own process with a timeout and a
stripped-down environment (no API keys or tokens inherited). They are NOT a security sandbox: a tool can still
read and write your files. Read what the assistant built (`wb tools show <name>`)."""
from __future__ import annotations
import ast
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from .. import runtime
from .base import register, Ctx, Tool, REGISTRY
from ..config import Config

NAME = re.compile(r"^[a-z][a-z0-9_]{2,40}$")
PKG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}(==[0-9A-Za-z.]{1,20})?$")
MARK = "\x00WB_RESULT\x00"
ENV_KEEP = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "COMSPEC",
            "PATHEXT", "HOME", "LANG", "LC_ALL", "PROGRAMFILES", "PROGRAMDATA")


def tools_dir(cfg: Config) -> Path:
    d = cfg.resolve("data/custom_tools")
    d.mkdir(parents=True, exist_ok=True)
    return d


def clean_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k.upper() in ENV_KEEP}
    env["PYTHONUTF8"] = "1"
    return env


def _norm(u: str) -> str:
    return u.strip().rstrip("/.,);").lower()


def run_custom(cfg: Config, name: str, args: dict, timeout: int, workdir: Path) -> str:
    path = tools_dir(cfg) / f"{name}.py"
    runner = Path(__file__).resolve().parent.parent / "custom_runner.py"
    try:
        p = subprocess.run(runtime.spawn_cmd("--custom-run", str(path)), input=json.dumps(args), capture_output=True, text=True,
                           timeout=timeout, cwd=str(workdir), env=clean_env(), encoding="utf-8", errors="replace", check=False)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"custom tool '{name}' timed out after {timeout}s") from None
    out = p.stdout.rsplit(MARK, 1)
    if len(out) < 2:
        raise RuntimeError(f"custom tool '{name}' crashed: {(p.stderr or p.stdout)[-500:]}")
    res = json.loads(out[1])
    if not res["ok"]:
        raise RuntimeError(f"custom tool '{name}' failed:\n{res['error']}")
    return res["result"]


def _register(cfg: Config, meta: dict) -> None:
    name, timeout = meta["name"], int(meta.get("timeout_s", 120))

    def fn(ctx: Ctx, **kw) -> str:
        return run_custom(ctx.cfg, name, kw, timeout, ctx.workspace)

    props = meta.get("parameters", {})
    REGISTRY[f"custom_{name}"] = Tool(f"custom_{name}", f"[custom] {meta['description']}",
                                      {"type": "object", "properties": props, "required": meta.get("required", list(props))}, fn)


def load_all(cfg: Config) -> None:
    for k in [k for k in REGISTRY if k.startswith("custom_")]:
        REGISTRY.pop(k)                                    # re-sync with disk (handles deletes/disables)
    for mp in sorted(tools_dir(cfg).glob("*.json")):
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
            if meta.get("enabled", True) and (tools_dir(cfg) / f"{meta['name']}.py").exists():
                _register(cfg, meta)
        except Exception:
            continue


def list_meta(cfg: Config) -> list[dict]:
    out = []
    for mp in sorted(tools_dir(cfg).glob("*.json")):
        try:
            out.append(json.loads(mp.read_text(encoding="utf-8")))
        except Exception:
            continue
    return out


@register("create_tool",
          "Create a NEW reusable tool in Python. Rules: FIRST web_search/fetch_url to learn how it is done, THEN call this with "
          "sources = URLs you actually opened. code must define run(**kwargs) -> str using the parameters you declare. "
          "After creating, call it as custom_<name>.",
          {"name": {"type": "string", "description": "lowercase_with_underscores"},
           "description": {"type": "string"},
           "parameters": {"type": "object", "description": "{param: {type:'string', description:'...'}}"},
           "code": {"type": "string", "description": "complete Python source defining run(**kwargs)"},
           "sources": {"type": "array", "items": {"type": "string"}, "description": "URLs you searched/opened for this"},
           "timeout_s": {"type": "integer"}}, ("name", "description", "parameters", "code", "sources"))
def create_tool(ctx: Ctx, name: str, description: str, parameters, code: str, sources, timeout_s: int = 120) -> str:
    if not ctx.visited:
        raise PermissionError("Search first: call web_search (and fetch_url on the best result) to learn how this is done, "
                              "then call create_tool again citing those URLs in sources.")
    if isinstance(sources, str):
        sources = [sources]
    cited = {_norm(u) for u in sources}
    seen = {_norm(u) for u in ctx.visited}
    if not cited & seen:
        raise PermissionError("none of your sources were opened or returned by a search in this task. "
                              f"Cite real URLs you saw. Seen so far: {sorted(seen)[:6]}")
    if not NAME.match(name):
        raise ValueError("name must be lowercase letters, digits and underscores, 3-41 chars, starting with a letter")
    if isinstance(parameters, str):
        parameters = json.loads(parameters or "{}")
    if len(code) > 30_000:
        raise ValueError("code too long (30 KB max). Split it into smaller tools.")
    tree = ast.parse(code)                                  # syntax check; raises SyntaxError with a useful message
    if not any(isinstance(n, ast.FunctionDef) and n.name == "run" for n in tree.body):
        raise ValueError("code must define a top-level function run(**kwargs) that returns a string")
    d = tools_dir(ctx.cfg)
    (d / f"{name}.py").write_text(code, encoding="utf-8")
    meta = {"name": name, "description": description, "parameters": parameters, "required": list(parameters),
            "timeout_s": max(5, min(int(timeout_s), 900)), "sources": sources, "created": time.time(), "enabled": True}
    (d / f"{name}.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    with (d / "created.log").open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} created {name} from {sources}\n")
    _register(ctx.cfg, meta)
    return f"created custom_{name}. Call it now with its parameters ({', '.join(parameters) or 'none'}). If it errors, fix the code and call create_tool again with the same name."


@register("list_custom_tools", "List the tools you have built before, so you can reuse them instead of rebuilding.", {})
def list_custom_tools(ctx: Ctx) -> str:
    m = [x for x in list_meta(ctx.cfg) if x.get("enabled", True)]
    return "\n".join(f"custom_{x['name']}({', '.join(x.get('parameters', {}))}): {x['description']}" for x in m) or "none yet"


@register("pip_install", "Install a Python package needed by a custom tool (name or name==version).",
          {"package": {"type": "string"}}, ("package",))
def pip_install(ctx: Ctx, package: str) -> str:
    if runtime.frozen():
        return ("pip is not available inside Workbench.exe. Write the tool using only the bundled libraries "
                "(httpx, pyyaml, pillow, numpy, mss, pyautogui, ...), or run the source version for extra packages.")
    if not PKG.match(package):
        raise ValueError("that does not look like a plain PyPI package name")
    p = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", package],
                       capture_output=True, text=True, timeout=900, check=False)
    with (tools_dir(ctx.cfg) / "installs.log").open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} pip install {package} -> rc={p.returncode}\n")
    return ("installed " + package) if p.returncode == 0 else f"pip failed:\n{p.stderr[-600:]}"


@register("use_library", "Make sure the BEST Python library for a job is installed (installs it once if missing) and say how to "
          "import it. Call with a purpose ('ocr', 'scene detection', 'excel', 'pdf', 'loudness', 'charts'...) or a package name. "
          "Use before create_tool so self-built tools use proven libraries.",
          {"what": {"type": "string"}}, ("what",))
def use_library(ctx: Ctx, what: str) -> str:
    from .. import deps
    w = (what or "").lower().strip()
    hits = [imp for imp, (pip, why) in deps.BEST.items() if w and (w in why.lower() or w in pip.lower() or w == imp.lower())]
    if not hits:
        return "No exact match. The proven libraries are:\n" + deps.best_table()
    out = []
    for imp in hits[:3]:
        try:
            deps.ensure(imp)
            out.append(f"ready: import {imp}  ({deps.BEST[imp][0]}: {deps.BEST[imp][1]})")
        except RuntimeError as e:
            out.append(f"NOT available: {deps.BEST[imp][0]} ({e})")
    return "\n".join(out)
