"""Local knowledge base (SQLite FTS5, no extra model needed). `wb learn` fills it; agents search it first."""
from __future__ import annotations
import re
import sqlite3
import time
from .config import Config


class KB:
    def __init__(self, cfg: Config):
        d = cfg.resolve(cfg.paths.memory)
        d.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(d / "kb.sqlite")
        self.db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(title, body, source, ts UNINDEXED)")

    def close(self) -> None:
        self.db.close()

    def add(self, title: str, body: str, source: str = "") -> None:
        self.db.execute("INSERT INTO docs VALUES (?,?,?,?)", (title, body, source, str(int(time.time()))))
        self.db.commit()

    STOP = frozenset("""a an the and or of to in on at for with from by is are was were be been am do does did have has had i me my mine we our you your it its
this that these those what which who whom how why when where can could should would will shall may might must not no yes about into than then so as if
please tell show give get make want need like just also any some all more most very ke ka ki ko se me hai hain tha thi ho kya aur ye wo""".split())

    def search(self, query: str, n: int = 3, source_prefix: str = "", since: int = 0) -> list[dict]:
        """Best matches first. Tries ALL meaningful words together (precise), then widens to ANY of them, so a long question
        still finds the right chunk instead of whatever contains 'what is my'. `source_prefix` filters by source, `since` by unix time."""
        words = re.findall(r"\w+", query.lower())
        toks = [t for t in words if t not in self.STOP and len(t) > 1][:12] or words[:12]
        if not toks:
            return []
        where, extra = "", []
        if source_prefix:
            where += " AND source LIKE ?"; extra.append(source_prefix.replace("%", "") + "%")
        if since:
            where += " AND CAST(ts AS INTEGER) >= ?"; extra.append(int(since))
        out: list[dict] = []
        seen: set[tuple] = set()
        for joiner in ((" AND ", " OR ") if len(toks) > 1 else (" OR ",)):
            q = joiner.join(f'"{t}"' for t in toks)
            rows = self.db.execute("SELECT title, snippet(docs,1,'[',']','...',40), source, ts FROM docs "
                                   "WHERE docs MATCH ?" + where + " ORDER BY rank LIMIT ?", (q, *extra, n)).fetchall()
            for r in rows:
                key = (r[0], r[2])
                if key not in seen:
                    seen.add(key)
                    out.append({"title": r[0], "snippet": r[1], "source": r[2], "ts": r[3]})
            if len(out) >= n:
                break
        return out[:n]
