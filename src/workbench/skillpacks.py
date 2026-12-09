"""Skill packs in the Claude Agent Skills format: a folder with SKILL.md (YAML frontmatter `name`, `description`, then the
instructions) and optional extra files. Built-in packs live in skills/ (repo), packs the user adds in data/memory/skillpacks/
(`wb skills import <folder|zip>`; Claude skills from GitHub work as-is).

Progressive disclosure, like Claude: only names + descriptions are scanned; for each task the 1-2 packs whose description
matches best are injected ([SKILL PACK] block, trimmed for a 6k-token context); agents can open the full pack or its files with
`skillpack_read`. Different from skillbook.py (self-built instant PC commands) and skills.py (built-in instant commands)."""
from __future__ import annotations
import re
import shutil
import zipfile
from pathlib import Path
import yaml
from .config import Config

REPO_DIR = Path(__file__).resolve().parents[2] / "skills"
STOP = set("the a an and or to of in on for with is are be this that it my me i you use when what how do does from into your as at by "
           "karo kar do ko ka ki ke se mein me hai please make made create file files folder any all some get give new one "
           "did already check answer honestly last first want need write save line lines exports urdu english hindi roman short "
           "using called".split())   # generic words must not pick a pack


def user_dir(cfg: Config) -> Path:
    return cfg.resolve(cfg.paths.memory) / "skillpacks"


def parse(md: Path) -> dict | None:
    text = md.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        return None
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:                            # real packs often have an unquoted ':' in the description: read the lines
        meta = {}
        for line in m.group(1).splitlines():
            k, sep, v = line.partition(":")
            if sep and k.strip() in ("name", "description") and k.strip() not in meta:
                meta[k.strip()] = v.strip().strip("'\"")
    if not meta.get("name") or not meta.get("description"):
        return None
    return {"name": str(meta["name"]).strip(), "description": str(meta["description"]).strip()[:1024],
            "body": m.group(2).strip(), "dir": md.parent, "builtin": REPO_DIR in md.parents,
            "files": sorted(p.relative_to(md.parent).as_posix() for p in md.parent.rglob("*") if p.is_file() and p.name != "SKILL.md")[:30]}


def load(cfg: Config) -> list[dict]:
    """All packs; a user pack with the same name overrides the built-in one."""
    packs: dict[str, dict] = {}
    for base in (REPO_DIR, user_dir(cfg)):
        if base.is_dir():
            for md in sorted(base.rglob("SKILL.md")):
                p = parse(md)
                if p:
                    packs[p["name"]] = p
    return list(packs.values())


def words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if len(w) >= 2 and w not in STOP}   # 2 letters: cv, pc, ai


def pick(cfg: Config, task: str, n: int = 2, min_score: float = 2.0) -> list[dict]:
    """Packs whose name/description share the most words with the task (name words count double)."""
    tw = words(task)
    scored = []
    for p in load(cfg):
        nw, dw = words(p["name"].replace("-", " ")), words(p["description"])
        s = 2 * len(tw & nw) + len(tw & dw)
        if s >= min_score:
            scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    return [p for _, p in scored[:n]]


def brief_for(cfg: Config, task: str, budget: int = 1500) -> str:
    """The [SKILL PACK] block for a task ('' when none matches)."""
    packs = pick(cfg, task)
    if not packs:
        return ""
    per = budget // len(packs)
    out = []
    for p in packs:
        body = p["body"] if len(p["body"]) <= per else p["body"][:per] + f"\n...(full pack: skillpack_read('{p['name']}'))"
        extra = f"\n(files in this pack: {', '.join(p['files'][:8])} - open with skillpack_read)" if p["files"] else ""
        out.append(f"[SKILL PACK: {p['name']}] follow this method for this task.\n{body}{extra}")
    return "\n\n".join(out)


def import_from(cfg: Config, src: str) -> list[str]:
    """Copy every folder with a SKILL.md from a folder or a .zip (e.g. a downloaded GitHub skills repo) into the user's packs."""
    s = Path(src).expanduser()
    dest = user_dir(cfg)
    dest.mkdir(parents=True, exist_ok=True)
    tmp = None
    if s.suffix.lower() == ".zip":
        tmp = dest / "_import_tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(s) as z:
            for info in z.infolist():                     # no absolute paths / .. escapes
                if info.filename.startswith(("/", "\\")) or ".." in Path(info.filename).parts:
                    continue
                z.extract(info, tmp)
        s = tmp
    if not s.is_dir():
        raise FileNotFoundError(f"{src} is not a folder or .zip")
    added = []
    for md in s.rglob("SKILL.md"):
        p = parse(md)
        if not p:
            continue
        name = re.sub(r"[^a-z0-9-]+", "-", p["name"].lower()).strip("-")[:64] or md.parent.name
        target = dest / name
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(md.parent, target)
        added.append(name)
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    return added


def remove(cfg: Config, name: str) -> bool:
    t = user_dir(cfg) / name
    if t.is_dir():
        shutil.rmtree(t)
        return True
    return False
