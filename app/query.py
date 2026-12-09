"""Asking the workspace: one read-only SQL statement at a time, under a time limit, giving back a page of rows and how many there are in all, with errors turned into advice."""

import re
import sqlite3
import time
from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Sequence

from kit import ToolError

from .workspace import Workspace

COUNT_CAP = 5_000_000


@dataclass
class Answer:
    columns: List[str]
    rows: List[tuple]
    total: Optional[int]
    offset: int
    seconds: float

    @property
    def more(self) -> bool:
        return self.total is None or self.offset + len(self.rows) < self.total


def explain_error(e: Exception, sql: str = "") -> str:
    text = str(e)
    low = text.lower()
    if "not authorized" in low or "readonly" in low or "read-only" in low:
        return ("Only reading queries run here (SELECT or WITH … SELECT). To change data use clean_table, "
                "to save a result use make_pivot with save_as or export_table.")
    if "interrupted" in low:
        return ""
    if "no such table" in low:
        return f"{text}. Call list_tables for the table names (names with spaces or dots need \"double quotes\")."
    if "no such column" in low:
        return f"{text}. Call list_tables or profile_table for the column names; quote names with dots like \"user.name\"."
    if "one statement at a time" in low:
        return "Send one SQL statement at a time."
    if "no such function" in low:
        from .sqlfuncs import FUNCTIONS_HELP
        return f"{text}. {FUNCTIONS_HELP}"
    return f"The query failed: {text}."


def run(ws: Workspace, sql: str, params: Sequence[Any] = (), limit: int = 50, offset: int = 0,
        seconds: float = 20, cancelled: Optional[Callable[[], bool]] = None, count: bool = True) -> Answer:
    sql = (sql or "").strip().rstrip(";").strip()
    if not sql:
        raise ToolError("Give an SQL query, like SELECT * FROM sales LIMIT 10.")
    started = time.monotonic()
    with ws.reader(seconds, cancelled) as conn:
        try:
            cur = conn.execute(sql, tuple(params))
            columns = [d[0] for d in (cur.description or [])]
            if not columns:
                raise ToolError("The statement gives back no rows: only SELECT queries run here.")
            skipped = 0
            while skipped < offset:
                got = cur.fetchmany(min(10000, offset - skipped))
                if not got:
                    break
                skipped += len(got)
            rows = cur.fetchmany(limit) if limit > 0 else []
            total: Optional[int] = skipped + len(rows)
            if len(rows) == limit and count:
                try:
                    while True:
                        got = cur.fetchmany(10000)
                        if not got:
                            break
                        total += len(got)
                        if total > COUNT_CAP:
                            total = None
                            break
                except sqlite3.OperationalError as e:
                    if "interrupted" not in str(e).lower():
                        raise
                    total = None
            elif len(rows) == limit:
                total = None if cur.fetchone() is not None else total
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e).lower():
                if cancelled is not None and cancelled():
                    raise ToolError("The query was stopped.") from None
                raise ToolError(f"The query took longer than {seconds:g} seconds and was stopped. Narrow it with WHERE, "
                                f"aggregate with GROUP BY, or add LIMIT.") from None
            raise ToolError(explain_error(e, sql)) from None
        except sqlite3.DatabaseError as e:
            raise ToolError(explain_error(e, sql)) from None
        except (ValueError, OverflowError) as e:
            raise ToolError(f"The query failed: {e}.") from None
    return Answer(columns, rows, total, offset, time.monotonic() - started)


def iterate(ws: Workspace, sql: str, params: Sequence[Any] = (), cancelled: Optional[Callable[[], bool]] = None,
            seconds: float = 0):
    sql = (sql or "").strip().rstrip(";").strip()
    with ws.reader(seconds, cancelled) as conn:
        try:
            cur = conn.execute(sql, tuple(params))
            yield [d[0] for d in (cur.description or [])]
            while True:
                chunk = cur.fetchmany(2000)
                if not chunk:
                    break
                yield from chunk
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e).lower():
                raise ToolError("Stopped before it finished.") from None
            raise ToolError(explain_error(e, sql)) from None
        except sqlite3.DatabaseError as e:
            raise ToolError(explain_error(e, sql)) from None


def fmt(value: Any, width: int = 80) -> str:
    if value is None:
        return "null"
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.10g}"
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    text = " ".join(str(value).replace("|", "/").split())
    return text if len(text) <= width else text[: width - 1] + "…"


def as_table(columns: Sequence[str], rows: Sequence[Sequence[Any]], width: int = 60) -> str:
    lines = [" | ".join(columns)]
    for r in rows:
        lines.append(" | ".join(fmt(v, width) for v in r))
    return "\n".join(lines)


def is_select(sql: str) -> bool:
    return bool(re.match(r"^\s*(\(|select\b|with\b|values\b)", sql or "", re.I))
