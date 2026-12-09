"""Cleaning: a list of operations (trim, dedupe, fill or drop nulls, rename, cast, split a column, standardise dates, drop columns) applied in order to a copy of a table, in one transaction, so the source table and the source file stay as they were."""

import statistics
from typing import Any, Dict, List, Optional, Tuple

from kit import ToolError

from . import infer, values as V
from .workspace import Workspace, declared_kind, quote, safe_name, unique

OPS = ("trim", "dedupe", "fill_nulls", "drop_nulls", "rename", "cast", "split", "standardise_dates", "drop_columns")
CASTS = ("integer", "real", "text", "date", "datetime", "boolean")
FILLS = ("value", "mean", "median", "mode", "previous")


class Cleaner:
    def __init__(self, ws: Workspace, decimal: str = "auto", date_order: str = "auto"):
        self.ws = ws
        self.decimal = decimal
        self.date_order = date_order

    def run(self, table: str, ops: List[Dict[str, Any]], into: str = "", replace: bool = False) -> Tuple[str, List[str], int]:
        src = self.ws.resolve(table)
        if not ops:
            raise ToolError("Give at least one operation, like [{\"op\": \"trim\"}, {\"op\": \"dedupe\"}].")
        target = safe_name(into or f"{src}_clean")
        if target.lower() == src.lower():
            raise ToolError("clean_table writes a new table: give 'into' a name other than the source table.")
        source_cols = self.ws.columns(src)
        report: List[str] = []
        with self.ws.write() as conn:
            names = self.ws.table_names()
            if target.lower() in {n.lower() for n in names}:
                if replace:
                    self.ws.drop(conn, self.ws.resolve(target))
                else:
                    target = unique(target, names)
            self.t = quote(target)
            self.conn = conn
            self.cols: List[List[str]] = [[c["name"], c.get("declared") or "", c.get("type") or declared_kind(c.get("declared"))]
                                          for c in source_cols]
            conn.execute(f"CREATE TABLE {self.t} (" + ", ".join(f"{quote(n)} {d}".strip() for n, d, _ in self.cols) + ")")
            conn.execute(f"INSERT INTO {self.t} SELECT * FROM {quote(src)}")
            for n, op in enumerate(ops, 1):
                kind = str(op.get("op") or "").lower().replace("standardize", "standardise")
                if kind not in OPS:
                    raise ToolError(f"Operation {n}: '{op.get('op')}' is not one of {', '.join(OPS)}.")
                try:
                    report.append(f"{n}. {getattr(self, '_' + kind)(op)}")
                except ToolError as e:
                    raise ToolError(f"Operation {n} ({kind}): {e}") from None
            rows = conn.execute(f"SELECT COUNT(*) FROM {self.t}").fetchone()[0]
            columns = [{"name": n, "source": n, "type": k, "declared": d, "detail": k, "failures": 0, "examples": []}
                       for n, d, k in self.cols]
            self.ws.save_meta(conn, target, f"{src} (cleaned)", "derived", rows, columns,
                              [f"cleaned from {src}"] + [r.split(". ", 1)[1] for r in report])
        return target, report, rows

    def _names(self) -> List[str]:
        return [c[0] for c in self.cols]

    def _col(self, name: Any) -> str:
        wanted = str(name or "").strip().strip('"')
        for c in self._names():
            if c == wanted:
                return c
        for c in self._names():
            if c.lower() == wanted.lower():
                return c
        raise ToolError(f"there is no column '{wanted}'; the columns now: {', '.join(self._names())}")

    def _list(self, op: Dict[str, Any], default_all: bool = True, kinds: Optional[Tuple[str, ...]] = None) -> List[str]:
        given = op.get("columns") or ([op["column"]] if op.get("column") else [])
        if given:
            return [self._col(c) for c in given]
        if not default_all:
            raise ToolError("say which column: give 'column' or 'columns'")
        return [n for n, _, k in self.cols if kinds is None or k in kinds]

    def _changes(self, sql: str, params=()) -> int:
        return self.conn.execute(sql, params).rowcount

    def _rebuild(self, cols: List[List[str]], select: Optional[List[str]] = None) -> None:
        tmp = quote("_dd_rebuild")
        self.conn.execute(f"DROP TABLE IF EXISTS {tmp}")
        self.conn.execute(f"CREATE TABLE {tmp} (" + ", ".join(f"{quote(n)} {d}".strip() for n, d, _ in cols) + ")")
        exprs = select or [quote(n) for n, _, _ in cols]
        self.conn.execute(f"INSERT INTO {tmp} SELECT {', '.join(exprs)} FROM {self.t}")
        self.conn.execute(f"DROP TABLE {self.t}")
        self.conn.execute(f"ALTER TABLE {tmp} RENAME TO {self.t}")
        self.cols = cols

    def _trim(self, op):
        total = 0
        for c in self._list(op, kinds=("text",)):
            q = quote(c)
            total += self._changes(f"UPDATE {self.t} SET {q} = TRIM({q}) WHERE typeof({q}) = 'text' AND {q} <> TRIM({q})")
            total += self._changes(f"UPDATE {self.t} SET {q} = NULL WHERE typeof({q}) = 'text' AND {q} = ''")
        return f"trim: {total} values trimmed"

    def _dedupe(self, op):
        cols = self._list(op)
        group = ", ".join(quote(c) for c in cols)
        n = self._changes(f"DELETE FROM {self.t} WHERE rowid NOT IN (SELECT MIN(rowid) FROM {self.t} GROUP BY {group})")
        return f"dedupe: {n} duplicate rows removed" + ("" if len(cols) == len(self.cols) else f" (by {', '.join(cols)})")

    def _drop_nulls(self, op):
        cols = self._list(op)
        cond = " OR ".join(f"{quote(c)} IS NULL" for c in cols)
        n = self._changes(f"DELETE FROM {self.t} WHERE {cond}")
        return f"drop_nulls: {n} rows with empty {', '.join(cols) if len(cols) < 6 else 'values'} removed"

    def _fill_nulls(self, op):
        method = str(op.get("method") or ("value" if "value" in op else "")).lower()
        if method not in FILLS:
            raise ToolError(f"give 'value', or 'method' as one of {', '.join(FILLS)}")
        out = []
        for c in self._list(op, default_all=False):
            q = quote(c)
            if method == "previous":
                rows = self.conn.execute(f"SELECT rowid, {q} FROM {self.t} ORDER BY rowid").fetchall()
                last, fixes = None, []
                for rid, v in rows:
                    if v is None and last is not None:
                        fixes.append((last, rid))
                    elif v is not None:
                        last = v
                self.conn.executemany(f"UPDATE {self.t} SET {q} = ? WHERE rowid = ?", fixes)
                out.append(f"{c}: {len(fixes)} filled from the row above")
                continue
            if method == "value":
                fill = op.get("value")
                if fill is None:
                    raise ToolError("method 'value' needs 'value'")
            else:
                vals = [r[0] for r in self.conn.execute(f"SELECT {q} FROM {self.t} WHERE {q} IS NOT NULL")]
                if method in ("mean", "median"):
                    nums = [float(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
                    if not nums:
                        raise ToolError(f"{c} has no numbers to take the {method} of")
                    fill = statistics.fmean(nums) if method == "mean" else statistics.median(nums)
                else:
                    if not vals:
                        raise ToolError(f"{c} has no values to take the mode of")
                    fill = statistics.mode(vals)
            n = self._changes(f"UPDATE {self.t} SET {q} = ? WHERE {q} IS NULL", (fill,))
            out.append(f"{c}: {n} filled with {fill!r}")
        return "fill_nulls: " + "; ".join(out)

    def _rename(self, op):
        old = self._col(op.get("column"))
        new = str(op.get("to") or "").strip()
        if not new:
            raise ToolError("give 'to', the new name")
        if new.lower() in {n.lower() for n in self._names() if n != old}:
            raise ToolError(f"there is already a column {new}")
        self.conn.execute(f"ALTER TABLE {self.t} RENAME COLUMN {quote(old)} TO {quote(new)}")
        for c in self.cols:
            if c[0] == old:
                c[0] = new
        return f"rename: {old} → {new}"

    def _convert(self, column: str, col_type: infer.ColumnType) -> int:
        q = quote(column)
        self._rebuild([[n, col_type.declared if n == column else d, col_type.kind if n == column else k]
                       for n, d, k in self.cols])
        self.conn.create_function("_dd_cast", 1, lambda v: infer.convert(v, col_type))
        self._changes(f"UPDATE {self.t} SET {q} = _dd_cast({q}) WHERE {q} IS NOT NULL")
        return col_type.failures

    def _sample(self, column: str) -> List[Any]:
        q = quote(column)
        return [r[0] for r in self.conn.execute(f"SELECT {q} FROM {self.t} WHERE {q} IS NOT NULL LIMIT 3000")]

    def _cast(self, op):
        c = self._col(op.get("column"))
        kind = str(op.get("type") or "").lower()
        if kind not in CASTS:
            raise ToolError(f"give 'type' as one of {', '.join(CASTS)}")
        sample = [str(v) if not isinstance(v, (int, float)) else v for v in self._sample(c)]
        texts = [v for v in sample if isinstance(v, str)]
        col_type = infer.ColumnType(kind)
        if kind in ("integer", "real"):
            col_type.decimal = self.decimal if self.decimal in ("dot", "comma") else V.detect_decimal(texts)
        if kind in ("date", "datetime"):
            col_type.date_format = op.get("format") or V.detect_date_format(texts, self.date_order)[0]
        bad = self._convert(c, col_type)
        return f"cast: {c} to {kind}" + (f"; {bad} values did not convert and were kept as text" if bad else "")

    def _standardise_dates(self, op):
        out = []
        for c in self._list(op, kinds=("text", "date", "datetime")):
            texts = [v for v in self._sample(c) if isinstance(v, str)]
            fmt = op.get("format") or V.detect_date_format(texts, self.date_order)[0]
            if not fmt:
                if op.get("column") or op.get("columns"):
                    raise ToolError(f"{c} does not look like dates; give 'format', like %d/%m/%Y")
                continue
            has_time = any((d := V.parse_date(s, fmt)) is not None and (d.hour or d.minute or d.second) for s in texts[:200])
            bad = self._convert(c, infer.ColumnType("datetime" if has_time else "date", date_format=fmt))
            out.append(f"{c} from {fmt} to ISO" + (f" ({bad} kept as text)" if bad else ""))
        if not out:
            return "standardise_dates: no date columns found"
        return "standardise_dates: " + "; ".join(out)

    def _split(self, op):
        c = self._col(op.get("column"))
        sep = op.get("separator")
        if sep is None or sep == "":
            sep = " "
        sep = str(sep)
        into = [str(n).strip() for n in (op.get("into") or []) if str(n).strip()]
        if not into:
            most = 0
            for v in self._sample(c):
                most = max(most, len(str(v).split(sep)))
            into = [f"{c}_{i + 1}" for i in range(max(2, min(most, 8)))]
        for n in into:
            if n.lower() in {x.lower() for x in self._names()}:
                raise ToolError(f"there is already a column {n}; give other names in 'into'")
        parts = len(into)

        def piece(v, i):
            if v is None:
                return None
            bits = str(v).split(sep, parts - 1)
            if i >= len(bits):
                return None
            s = bits[i].strip()
            return s or None
        self.conn.create_function("_dd_piece", 2, piece)
        for i, n in enumerate(into):
            self.conn.execute(f"ALTER TABLE {self.t} ADD COLUMN {quote(n)} TEXT")
            self.cols.append([n, "TEXT", "text"])
            self.conn.execute(f"UPDATE {self.t} SET {quote(n)} = _dd_piece({quote(c)}, {i})")
        return f"split: {c} on {sep!r} into {', '.join(into)}"

    def _drop_columns(self, op):
        drop = set(self._list(op, default_all=False))
        keep = [c for c in self.cols if c[0] not in drop]
        if not keep:
            raise ToolError("that would drop every column")
        self._rebuild(keep)
        return f"drop_columns: {', '.join(sorted(drop))}"
