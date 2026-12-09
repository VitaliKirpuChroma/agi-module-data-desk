"""The workspace: one SQLite file holding every loaded table and what is known about it, one writing connection behind a lock, and read-only connections for questions, guarded by an authorizer that refuses anything but reading and by a time limit."""

import difflib
import json
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

from kit import ToolError

from . import sqlfuncs

META = "_dd_meta"
READ_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                getattr(sqlite3, "SQLITE_RECURSIVE", 33)}
READ_PRAGMAS = {"table_info", "table_xinfo", "table_list", "index_list", "index_info", "foreign_key_list"}


def quote(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def safe_name(text: str, fallback: str = "data", keep_dots: bool = False) -> str:
    allowed = r"[^0-9a-zA-Z_.]+" if keep_dots else r"[^0-9a-zA-Z_]+"
    s = re.sub(allowed, "_", str(text or "").strip().lower())
    s = re.sub(r"_+", "_", s).strip("_.")
    if not s:
        s = fallback
    if s[0].isdigit():
        s = ("t_" if fallback == "data" else "c_") + s
    return s[:60]


def unique(name: str, taken) -> str:
    low = {t.lower() for t in taken}
    if name.lower() not in low:
        return name
    i = 2
    while f"{name}_{i}".lower() in low:
        i += 1
    return f"{name}_{i}"


def authorizer(action, arg1, arg2, db, trigger):
    if action in READ_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and str(arg1 or "").lower() in READ_PRAGMAS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


class Workspace:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.execute("PRAGMA temp_store=FILE")
        sqlfuncs.register(self.db)
        self.db.execute(f"CREATE TABLE IF NOT EXISTS {META} (name TEXT PRIMARY KEY, source TEXT, kind TEXT, "
                        "loaded_at REAL, rows INTEGER, columns TEXT, notes TEXT)")

    def close(self) -> None:
        with self.lock:
            self.db.close()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
            except BaseException:
                if self.db.in_transaction:
                    self.db.execute("ROLLBACK")
                raise
            else:
                self.db.execute("COMMIT")

    @contextmanager
    def reader(self, seconds: float = 0, cancelled: Optional[Callable[[], bool]] = None) -> Iterator[sqlite3.Connection]:
        try:
            conn = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False)
        except sqlite3.Error:
            conn = sqlite3.connect(str(self.path), check_same_thread=False)
        try:
            conn.execute("PRAGMA busy_timeout=10000")
            sqlfuncs.register(conn)
            conn.set_authorizer(authorizer)
            deadline = time.monotonic() + seconds if seconds and seconds > 0 else None
            if deadline is not None or cancelled is not None:
                def tick():
                    if deadline is not None and time.monotonic() > deadline:
                        return 1
                    return 1 if cancelled is not None and cancelled() else 0
                conn.set_progress_handler(tick, 4000)
            yield conn
        finally:
            conn.close()

    def table_names(self) -> List[str]:
        with self.lock:
            rows = self.db.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') "
                                   "AND name NOT LIKE '\\_dd\\_%' ESCAPE '\\' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
        return [r[0] for r in rows]

    def resolve(self, name: str) -> str:
        names = self.table_names()
        wanted = str(name or "").strip().strip('"').strip()
        for n in names:
            if n == wanted:
                return n
        for n in names:
            if n.lower() == wanted.lower():
                return n
        if not names:
            raise ToolError("The workspace is empty. Load a file first with load_file.")
        near = difflib.get_close_matches(wanted.lower(), [n.lower() for n in names], 3, 0.5)
        hint = f" Did you mean {', '.join(near)}?" if near else ""
        raise ToolError(f"There is no table '{wanted}'.{hint} Tables: {', '.join(names[:20])}.")

    def columns(self, table: str) -> List[Dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(f"PRAGMA table_info({quote(table)})").fetchall()
        meta = self.meta(table)
        known = {c["name"]: c for c in (meta or {}).get("columns", [])}
        out = []
        for r in rows:
            info = dict(known.get(r[1], {}))
            info.update({"name": r[1], "declared": (r[2] or "").upper()})
            info.setdefault("type", declared_kind(r[2]))
            out.append(info)
        return out

    def resolve_column(self, table: str, name: str) -> str:
        cols = [c["name"] for c in self.columns(table)]
        wanted = str(name or "").strip().strip('"')
        for c in cols:
            if c == wanted:
                return c
        for c in cols:
            if c.lower() == wanted.lower():
                return c
        near = difflib.get_close_matches(wanted, cols, 3, 0.5)
        hint = f" Did you mean {', '.join(near)}?" if near else ""
        raise ToolError(f"Table {table} has no column '{wanted}'.{hint} Its columns: {', '.join(cols[:40])}.")

    def meta(self, table: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            row = self.db.execute(f"SELECT name, source, kind, loaded_at, rows, columns, notes FROM {META} WHERE name = ?",
                                  (table,)).fetchone()
        if row is None:
            return None
        return {"name": row[0], "source": row[1], "kind": row[2], "loaded_at": row[3], "rows": row[4],
                "columns": json.loads(row[5] or "[]"), "notes": json.loads(row[6] or "[]")}

    def save_meta(self, conn: sqlite3.Connection, table: str, source: str, kind: str, rows: int,
                  columns: List[Dict[str, Any]], notes: List[str]) -> None:
        conn.execute(f"INSERT OR REPLACE INTO {META} VALUES (?,?,?,?,?,?,?)",
                     (table, source, kind, time.time(), rows, json.dumps(columns, ensure_ascii=False),
                      json.dumps(notes, ensure_ascii=False)))

    def drop(self, conn: sqlite3.Connection, table: str) -> None:
        conn.execute(f"DROP TABLE IF EXISTS {quote(table)}")
        conn.execute(f"DELETE FROM {META} WHERE name = ?", (table,))

    def count(self, table: str) -> int:
        with self.lock:
            return int(self.db.execute(f"SELECT COUNT(*) FROM {quote(table)}").fetchone()[0])

    def tables(self) -> List[Dict[str, Any]]:
        out = []
        for name in self.table_names():
            cols = self.columns(name)
            meta = self.meta(name) or {}
            out.append({"name": name, "rows": self.count(name), "columns": len(cols),
                        "source": meta.get("source") or "", "kind": meta.get("kind") or "",
                        "loaded_at": meta.get("loaded_at"),
                        "schema": [{"name": c["name"], "type": c.get("type") or "text"} for c in cols]})
        return out


def declared_kind(declared: str) -> str:
    d = (declared or "").upper()
    if "INT" in d:
        return "integer"
    if any(k in d for k in ("REAL", "FLOA", "DOUB", "NUM", "DEC")):
        return "real"
    if "BOOL" in d:
        return "boolean"
    if "DATETIME" in d or "TIMESTAMP" in d:
        return "datetime"
    if "DATE" in d:
        return "date"
    return "text"
