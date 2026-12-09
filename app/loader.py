"""Loading files into the workspace: rows are streamed into a temporary staging table (with progress, stoppable), the header rows and title rows are found, each column's type is decided from a sample, and the typed table is written in chunks; SQLite files are copied table by table."""

import datetime as dt
import math
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from kit import Context, ToolError

from . import infer, values as V
from .sources import Source, kind_of, open_sources
from .workspace import Workspace, declared_kind, quote, safe_name, unique

BATCH = 5000
CHUNK = 20000


@dataclass
class Options:
    header: str = "auto"
    decimal: str = "auto"
    date_order: str = "auto"
    delimiter: str = ""
    encoding: str = ""
    sheet: str = ""
    replace: bool = False


@dataclass
class Loaded:
    table: str
    label: str
    rows: int
    columns: List[Dict[str, Any]]
    notes: List[str] = field(default_factory=list)


def _norm(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value if value.strip() else None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, dt.datetime):
        return V.iso_datetime(value)
    if isinstance(value, dt.date):
        return V.iso_date(value)
    return str(value)


def _is_numberish(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    if not isinstance(value, str):
        return False
    if V.parse_number(value, "dot") or V.parse_number(value, "comma"):
        return True
    return V.parse_iso(value) is not None or V.detect_date_format([value])[0] is not None


def looks_like_header(first: Sequence[Any], body: Sequence[Sequence[Any]]) -> bool:
    cells = [c for c in first if c is not None]
    if not cells:
        return False
    if any(_is_numberish(c) for c in cells):
        return False
    for i, head in enumerate(first):
        if head is None:
            continue
        col = [r[i] for r in body[:50] if i < len(r) and r[i] is not None]
        if col and sum(1 for v in col if _is_numberish(v)) >= 0.8 * len(col):
            return True
    if len(set(map(str, cells))) != len(cells) or not body:
        return False
    for i, head in enumerate(first):
        if head is not None and any(i < len(r) and r[i] == head for r in body[:50]):
            return False
    return len(cells) >= max(1, len(first) - 1)


class Loader:
    def __init__(self, ws: Workspace, on_loaded: Optional[Callable[[Loaded], None]] = None):
        self.ws = ws
        self.on_loaded = on_loaded

    def load_path(self, path: Path, opts: Options, ctx: Context, table: str = "") -> List[Loaded]:
        path = Path(path).expanduser()
        if not path.exists():
            raise ToolError(f"There is no file or folder {path}. Give the full path, like C:\\Users\\you\\Downloads\\sales.csv.")
        files = [path] if path.is_file() else sorted(p for p in path.iterdir() if p.is_file() and kind_of(p))
        if not files:
            raise ToolError(f"{path} has no files Data Desk reads (.csv, .tsv, .xlsx, .json, .ndjson, .sqlite).")
        if table and len(files) > 1:
            raise ToolError("'table' names one table; leave it out when loading a folder (names come from the files).")
        out: List[Loaded] = []
        for n, file in enumerate(files):
            ctx.check()
            span = (n / len(files), (n + 1) / len(files))
            out.extend(self.load_file(file, opts, ctx, table, span, file.name if len(files) > 1 else ""))
        return out

    def load_file(self, path: Path, opts: Options, ctx: Context, table: str = "",
                  span: Tuple[float, float] = (0.0, 1.0), label: str = "") -> List[Loaded]:
        kind = kind_of(path)
        base = safe_name(table or path.stem)
        if kind == "sqlite":
            return self._sqlite(path, opts, ctx, table, span)
        try:
            sources = open_sources(path, base, opts.sheet, opts.delimiter, opts.encoding)
        except ValueError as e:
            raise ToolError(f"{path.name}: {e}") from None
        out = []
        try:
            for i, src in enumerate(sources):
                width = (span[1] - span[0]) / len(sources)
                part = (span[0] + i * width, span[0] + (i + 1) * width)
                loaded = self.build(src, opts, ctx, part)
                if loaded is not None:
                    out.append(loaded)
        finally:
            book = getattr(sources[0], "book", None) if sources else None
            if book is not None:
                book.close()
        return out

    def _name(self, conn: sqlite3.Connection, base: str, replace: bool) -> str:
        base = safe_name(base)
        if replace:
            if base.lower() in {t.lower() for t in self.ws.table_names()}:
                self.ws.drop(conn, self.ws.resolve(base))
            return base
        return unique(base, self.ws.table_names() + ["_dd_meta"])

    def build(self, src: Source, opts: Options, ctx: Context, span: Tuple[float, float] = (0.0, 1.0)) -> Optional[Loaded]:
        def report(fraction: float, message: str) -> None:
            ctx.progress(round(100 * (span[0] + (span[1] - span[0]) * fraction), 1), 100, message)

        with self.ws.write() as conn:
            conn.execute("DROP TABLE IF EXISTS temp._dd_stage")
            conn.execute("CREATE TEMP TABLE _dd_stage (r INTEGER)")
            width, batch, staged, empty = 0, [], 0, 0

            def flush():
                nonlocal batch
                if not batch:
                    return
                cols = ", ".join(["r"] + [f"c{i}" for i in range(width)])
                marks = ", ".join(["?"] * (width + 1))
                conn.executemany(f"INSERT INTO temp._dd_stage ({cols}) VALUES ({marks})",
                                 [r + [None] * (width + 1 - len(r)) for r in batch])
                batch = []

            def on_bytes(done, total):
                ctx.check()
                report(0.8 * min(1.0, done / (total or 1)), f"reading {src.label}")

            try:
                for rnum, row in src.rows(on_bytes):
                    vals = [_norm(v) for v in row]
                    while vals and vals[-1] is None:
                        vals.pop()
                    if not vals:
                        empty += 1
                        continue
                    if len(vals) > width:
                        for i in range(width, len(vals)):
                            conn.execute(f"ALTER TABLE temp._dd_stage ADD COLUMN c{i}")
                        width = len(vals)
                    batch.append([rnum] + vals)
                    staged += 1
                    if len(batch) >= BATCH:
                        flush()
                        ctx.check()
            except (ValueError, UnicodeError, OSError) as e:
                raise ToolError(f"{src.label}: could not read it: {e}") from None
            flush()
            if staged == 0 or width == 0:
                conn.execute("DROP TABLE IF EXISTS temp._dd_stage")
                if src.kind == "xlsx":
                    return None
                raise ToolError(f"{src.label} has no rows.")
            if src.named and len(src.names) > width:
                for i in range(width, len(src.names)):
                    conn.execute(f"ALTER TABLE temp._dd_stage ADD COLUMN c{i}")
                width = len(src.names)
            notes = list(src.notes)
            names = self._header(conn, src, opts, width, notes)
            cols = [f"c{i}" for i in range(width)]
            filled = conn.execute("SELECT " + ", ".join(f"COUNT({c})" for c in cols) + " FROM temp._dd_stage").fetchone()
            keep = [i for i in range(width) if filled[i] or names[i]]
            if len(keep) < width:
                notes.append(f"dropped {width - len(keep)} empty columns")
            total = conn.execute("SELECT COUNT(*) FROM temp._dd_stage").fetchone()[0]
            if total == 0:
                conn.execute("DROP TABLE IF EXISTS temp._dd_stage")
                raise ToolError(f"{src.label} has a header but no data rows.")
            report(0.82, f"typing columns of {src.label}")
            step = max(1, total // 3000)
            sample = conn.execute("SELECT " + ", ".join(cols[i] for i in keep) +
                                  f" FROM temp._dd_stage WHERE rowid IN (SELECT rowid FROM temp._dd_stage ORDER BY rowid LIMIT 2000)"
                                  f" OR rowid % {step} = 0 LIMIT 6000").fetchall()
            hint = src.decimal_hint
            types: List[infer.ColumnType] = []
            for j, i in enumerate(keep):
                types.append(infer.decide([r[j] for r in sample], opts.decimal, opts.date_order, hint))
            final_names, taken = [], []
            for i in keep:
                name = unique(safe_name(names[i] or f"column_{i + 1}", "column", keep_dots=src.named), taken)
                taken.append(name)
                final_names.append(name)
            table = self._name(conn, src.base, opts.replace)
            conn.execute(f"CREATE TABLE {quote(table)} (" +
                         ", ".join(f"{quote(n)} {t.declared}" for n, t in zip(final_names, types)) + ")")
            conn.create_function("_dd_conv", 2, lambda v, j: infer.convert(v, types[j]))
            select = ", ".join(f"_dd_conv({cols[i]}, {j})" for j, i in enumerate(keep))
            low, high = conn.execute("SELECT MIN(rowid), MAX(rowid) FROM temp._dd_stage").fetchone()
            start = low
            while start <= high:
                ctx.check()
                conn.execute(f"INSERT INTO {quote(table)} SELECT {select} FROM temp._dd_stage "
                             f"WHERE rowid >= ? AND rowid < ? ORDER BY rowid", (start, start + CHUNK))
                start += CHUNK
                report(0.82 + 0.18 * min(1.0, (start - low) / max(1, high - low + 1)), f"writing {table}")
            conn.execute("DROP TABLE temp._dd_stage")
            if empty:
                notes.append(f"skipped {empty} empty rows")
            for n, t in zip(final_names, types):
                order = V.ambiguous_order(t.date_format)
                if order:
                    notes.append(f"{n}: dates read {order} ({t.date_format}); change the Date order setting if wrong")
            columns = [{"name": n, "source": str(names[i] if names[i] is not None else ""), "type": t.kind,
                        "declared": t.declared, "detail": t.describe(), "failures": t.failures, "examples": t.examples}
                       for n, i, t in zip(final_names, keep, types)]
            self.ws.save_meta(conn, table, src.label, src.kind, total, columns, notes)
        loaded = Loaded(table, src.label, total, columns, notes)
        report(1.0, f"loaded {table}")
        if self.on_loaded is not None:
            self.on_loaded(loaded)
        return loaded

    def _header(self, conn: sqlite3.Connection, src: Source, opts: Options, width: int, notes: List[str]) -> List[Optional[str]]:
        if src.named:
            return [src.names[i] if i < len(src.names) else None for i in range(width)]
        cols = ", ".join(f"c{i}" for i in range(width))
        head = conn.execute(f"SELECT rowid, r, {cols} FROM temp._dd_stage ORDER BY rowid LIMIT 60").fetchall()
        rows = [list(r[2:]) for r in head]
        rnums = [r[1] for r in head]
        filled = [sum(1 for v in r if v is not None) for r in rows]
        for r1, c1, r2, c2 in src.merges:
            for k, rn in enumerate(rnums[:6]):
                if r1 == rn and c2 > c1 and c1 < width:
                    value = rows[k][c1]
                    for c in range(c1 + 1, min(c2, width - 1) + 1):
                        if rows[k][c] is None:
                            rows[k][c] = value
        widest = max(filled[:20]) if filled else 0
        need = 1 if widest <= 1 else max(2, math.ceil(widest / 2))
        skip = 0
        while skip < min(10, len(rows) - 1) and filled[skip] < need:
            skip += 1
        if skip and opts.header != "no":
            notes.append(f"skipped {skip} title rows above the table")
        else:
            skip = 0 if opts.header == "no" else skip
        first = rows[skip] if skip < len(rows) else []
        body = rows[skip + 1:]
        if opts.header == "no":
            count = 0
        elif opts.header == "yes":
            count = 1
        else:
            count = 1 if looks_like_header(first, body) else 0
        merged_first = any(r1 == rnums[skip] and c2 > c1 for r1, c1, r2, c2 in src.merges) if rnums else False
        if count == 1 and merged_first and len(body) > 1 and looks_like_header(body[0], body[1:]):
            count = 2
        names: List[Optional[str]] = [None] * width
        if count:
            parts = rows[skip: skip + count]
            for i in range(width):
                bits = []
                for r in parts:
                    v = r[i] if i < len(r) else None
                    if v is not None and str(v).strip() and str(v).strip() not in bits:
                        bits.append(str(v).strip())
                names[i] = " ".join(bits) or None
            notes.append("2 header rows combined into column names" if count == 2 else "first row is the header")
        else:
            notes.append("no header row: columns are named column_1, column_2, …")
        drop = [head[k][0] for k in range(min(len(head), skip + count))]
        if drop:
            conn.execute(f"DELETE FROM temp._dd_stage WHERE rowid IN ({', '.join('?' * len(drop))})", drop)
        return names

    def _sqlite(self, path: Path, opts: Options, ctx: Context, table: str, span: Tuple[float, float]) -> List[Loaded]:
        try:
            src = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
            names = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        except sqlite3.DatabaseError as e:
            raise ToolError(f"{path.name}: not a readable SQLite database ({e}).") from None
        if not names:
            src.close()
            raise ToolError(f"{path.name} has no tables.")
        wanted = opts.sheet.strip()
        if wanted and wanted.lower() != "all":
            hit = [n for n in names if n.lower() == wanted.lower()]
            if not hit:
                src.close()
                raise ToolError(f"{path.name} has no table '{wanted}'. Its tables: {', '.join(names)}.")
            names = hit
        out: List[Loaded] = []
        try:
            for k, name in enumerate(names):
                info = src.execute(f"PRAGMA table_info({quote(name)})").fetchall()
                total = src.execute(f"SELECT COUNT(*) FROM {quote(name)}").fetchone()[0]
                col_names, decl = [], []
                for c in info:
                    col_names.append(unique(safe_name(c[1], "column"), col_names))
                    decl.append(c[2] or "")
                base = table if (table and len(names) == 1) else name
                with self.ws.write() as conn:
                    target = self._name(conn, base, opts.replace)
                    conn.execute(f"CREATE TABLE {quote(target)} (" +
                                 ", ".join(f"{quote(n)} {d}".strip() for n, d in zip(col_names, decl)) + ")")
                    cur = src.execute(f"SELECT * FROM {quote(name)}")
                    done = 0
                    marks = ", ".join("?" * len(col_names))
                    while True:
                        ctx.check()
                        chunk = cur.fetchmany(BATCH)
                        if not chunk:
                            break
                        conn.executemany(f"INSERT INTO {quote(target)} VALUES ({marks})", chunk)
                        done += len(chunk)
                        frac = (k + done / max(1, total)) / len(names)
                        ctx.progress(round(100 * (span[0] + (span[1] - span[0]) * frac), 1), 100, f"copying {name}")
                    columns = [{"name": n, "source": c[1], "type": declared_kind(d), "declared": d.upper(), "detail": declared_kind(d),
                                "failures": 0, "examples": []} for n, c, d in zip(col_names, info, decl)]
                    self.ws.save_meta(conn, target, f"{path.name} [{name}]", "sqlite", done, columns,
                                      [f"copied from table {name}"])
                loaded = Loaded(target, f"{path.name} [{name}]", done, columns, [f"copied from table {name}"])
                out.append(loaded)
                if self.on_loaded is not None:
                    self.on_loaded(loaded)
        finally:
            src.close()
        return out
