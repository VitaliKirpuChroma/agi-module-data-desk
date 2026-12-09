"""The desk: the workspace and everything around it that tools and the page share (the loader, the settings, the AGI client for events, the jobs, where files go), with the few operations both of them call."""

import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from kit import Config, Context, Jobs, ToolError

from . import charts, export, query
from .clean import Cleaner
from .loader import Loaded, Loader, Options
from .workspace import Workspace, quote, safe_name


class Desk:
    def __init__(self, cfg: Config, agi: Any, jobs: Jobs, workspace: Optional[Workspace] = None):
        self.cfg = cfg
        self.agi = agi
        self.jobs = jobs
        self.ws = workspace or Workspace(cfg.data_path("workspace.db"))
        self.loader = Loader(self.ws, self._loaded)

    @property
    def max_rows(self) -> int:
        return int(max(1, min(1000, self.cfg.number("max_rows", 50))))

    @property
    def seconds(self) -> float:
        return max(1.0, min(600.0, self.cfg.number("query_seconds", 20)))

    @property
    def decimal(self) -> str:
        return self.cfg.setting("decimal", "auto")

    @property
    def date_order(self) -> str:
        return self.cfg.setting("date_order", "auto")

    def options(self, **kw: Any) -> Options:
        return Options(decimal=self.decimal, date_order=self.date_order, **kw)

    def cleaner(self) -> Cleaner:
        return Cleaner(self.ws, self.decimal, self.date_order)

    def _loaded(self, item: Loaded) -> None:
        text = f"{item.table}: {item.rows:,} rows, {len(item.columns)} columns from {item.label}"
        self.agi.event("dataset_loaded", text, key=item.table, name=item.label)

    def load(self, path: Path, ctx: Context, table: str = "", **opts: Any) -> List[Loaded]:
        return self.loader.load_path(Path(path), self.options(**opts), ctx, table)

    def charts_dir(self) -> Path:
        return self.cfg.out_dir("charts")

    def exports_dir(self) -> Path:
        return self.cfg.out_dir("exports")

    def uploads_dir(self) -> Path:
        path = self.cfg.data_path("uploads", "x").parent
        path.mkdir(parents=True, exist_ok=True)
        return path

    def source_sql(self, table: str = "", sql: str = "") -> tuple:
        if sql and sql.strip():
            if not query.is_select(sql):
                raise ToolError("'sql' must be one SELECT (or WITH … SELECT) query.")
            return sql, None, "query"
        if not table:
            raise ToolError("Give 'table' or 'sql'.")
        name = self.ws.resolve(table)
        return f"SELECT * FROM {quote(name)}", name, name

    def chart(self, kind: str, table: str = "", sql: str = "", x: str = "", y: Sequence[str] = (),
              aggregate: str = "", title: str = "", bins: int = 20, limit: int = 0, name: str = "",
              cancelled=None) -> Dict[str, Any]:
        if kind not in charts.KINDS:
            raise ToolError(f"'kind' must be one of {', '.join(charts.KINDS)}.")
        y = [c for c in y if c]
        subtitle = ""
        if sql and sql.strip():
            if not query.is_select(sql):
                raise ToolError("'sql' must be one SELECT (or WITH … SELECT) query.")
            text, params = sql, ()
            subtitle = "From a query"
        else:
            if not table:
                raise ToolError("Give 'table' (with 'x' and 'y') or 'sql'.")
            t = self.ws.resolve(table)
            text, params, subtitle = self._chart_sql(kind, t, x, y, aggregate, limit)
            x, y = "", []
        cap = 50000 if kind in ("scatter", "histogram", "line") else 500
        got = query.run(self.ws, text, params, limit=cap, seconds=self.seconds, cancelled=cancelled, count=False)
        if not got.rows:
            raise ToolError("The data for the chart is empty: check the filter or the columns.")
        cols = got.columns
        idx = {c.lower(): i for i, c in enumerate(cols)}

        def col(name: str, default: int) -> int:
            if name and name.lower() in idx:
                return idx[name.lower()]
            if name and not table:
                raise ToolError(f"The query gives back no column '{name}'; its columns: {', '.join(cols)}.")
            return default

        rows = got.rows
        if got.total is None:
            subtitle += f" · first {len(rows):,} rows"
        if kind == "histogram":
            i = col(y[0] if y else x, len(cols) - 1)
            vals = [charts._num(r[i]) for r in rows]
            vals = [v for v in vals if v is not None]
            if not vals:
                raise ToolError(f"{cols[i]} has no numbers to draw a histogram of.")
            title = title or f"Distribution of {cols[i]}"
            svg = charts.histogram(vals, title, cols[i], max(2, min(100, bins)), f"{subtitle} · {len(vals):,} values")
        elif kind == "scatter":
            xi = col(x, 0)
            yi = col(y[0] if y else "", 1 if len(cols) > 1 else 0)
            pts = [(charts._num(r[xi]), charts._num(r[yi])) for r in rows]
            title = title or f"{cols[yi]} vs {cols[xi]}"
            svg = charts.scatter(pts, title, cols[xi], cols[yi], subtitle)
        else:
            xi = col(x, 0)
            ys = [col(n, -1) for n in y] if y else [i for i in range(len(cols)) if i != xi]
            ys = [i for i in ys if i >= 0 and i != xi]
            if not ys:
                raise ToolError("Say which numeric column to draw in 'y', or give a query with a label column and a number column.")
            series = {cols[i]: [charts._num(r[i]) for r in rows] for i in ys}
            series = {k: v for k, v in series.items() if any(n is not None for n in v)}
            if not series:
                raise ToolError("The y columns hold no numbers.")
            cats = [r[xi] for r in rows]
            first = next(iter(series))
            title = title or (f"{first} by {cols[xi]}" if len(series) == 1 else f"{', '.join(series)} by {cols[xi]}")
            if kind == "pie":
                svg = charts.pie(cats, series[first], title, subtitle)
            elif kind == "bar":
                if len(cats) > 60:
                    cats, series = cats[:60], {k: v[:60] for k, v in series.items()}
                    subtitle += " · first 60 bars"
                svg = charts.bar(cats, series, title, cols[xi], first if len(series) == 1 else "", subtitle)
            else:
                svg = charts.line(cats, series, title, cols[xi], first if len(series) == 1 else "", subtitle)
        stem = safe_name(name or title, "chart").replace("_", "-")[:60] + time.strftime("-%Y%m%d-%H%M%S")
        path = export.free_path(self.charts_dir(), stem, "svg")
        path.write_text(svg, encoding="utf-8")
        return {"path": str(path), "name": path.name, "title": title, "kind": kind, "points": len(rows)}

    def _chart_sql(self, kind: str, table: str, x: str, y: Sequence[str], aggregate: str, limit: int):
        t = quote(table)
        agg = (aggregate or ("none" if kind in ("scatter", "histogram") else "sum")).lower()
        if kind == "histogram":
            target = y[0] if y else x
            if not target:
                raise ToolError("Give the numeric column to draw in 'x' (or 'y').")
            c = quote(self.ws.resolve_column(table, target))
            return f"SELECT {c} FROM {t} WHERE {c} IS NOT NULL", (), f"{table}"
        if not x:
            raise ToolError("Give 'x', the column along the bottom (or the labels of a pie).")
        xq = quote(self.ws.resolve_column(table, x))
        ys = [quote(self.ws.resolve_column(table, c)) for c in y]
        if kind == "scatter":
            if not ys:
                raise ToolError("A scatter chart needs 'y', a second numeric column.")
            return f"SELECT {xq}, {ys[0]} FROM {t} WHERE {xq} IS NOT NULL AND {ys[0]} IS NOT NULL", (), table
        if agg == "count" or not ys:
            sel = "COUNT(*) AS count"
        elif agg == "none":
            sel = ", ".join(ys)
        else:
            if agg not in ("sum", "avg", "min", "max", "median"):
                raise ToolError("'aggregate' must be sum, avg, count, min, max, median or none.")
            sel = ", ".join(f"{agg}({c}) AS {quote(agg + ' of ' + c.strip(chr(34)))}" for c in ys)
        n = limit or (30 if kind == "bar" else 12 if kind == "pie" else 2000)
        if agg == "none":
            order = xq
            return f"SELECT {xq}, {sel} FROM {t} ORDER BY {order} LIMIT {n}", (), table
        order = xq if kind == "line" else "2 DESC"
        return f"SELECT {xq}, {sel} FROM {t} GROUP BY {xq} ORDER BY {order} LIMIT {n}", (), table

    def export(self, ctx: Context, fmt: str, table: str = "", sql: str = "", name: str = "", delimiter: str = ",") -> Dict[str, Any]:
        text, source, label = self.source_sql(table, sql)
        kinds = None
        if source:
            kinds = [c.get("type") or "text" for c in self.ws.columns(source)]
        stem = safe_name(name or label, "export").replace("_", "-")
        path = export.free_path(self.exports_dir(), stem, fmt)
        total = self.ws.count(source) if source else None
        rows = query.iterate(self.ws, text, cancelled=lambda: ctx.cancelled)
        columns = next(rows)

        def check(n: int) -> None:
            ctx.check()
            ctx.progress(n, total, f"{n:,} rows written")
        try:
            if fmt == "csv":
                n = export.write_csv(path, columns, rows, delimiter or ",", check)
            elif fmt == "json":
                n = export.write_json(path, columns, rows, check)
            else:
                n = export.write_xlsx(path, columns, rows, kinds, sheet=label, check=check)
        except BaseException as e:
            rows.close()
            try:
                path.unlink()
            except OSError:
                pass
            if isinstance(e, ValueError):
                raise ToolError(str(e)) from None
            raise
        return {"path": str(path), "rows": n, "columns": len(columns), "format": fmt}

    def forget(self, tables: Sequence[str]) -> List[str]:
        names = [self.ws.resolve(t) for t in tables]
        with self.ws.write() as conn:
            for n in names:
                self.ws.drop(conn, n)
        return names

    def rows_page(self, table: str, offset: int, limit: int, sort: str = "", desc: bool = False) -> Dict[str, Any]:
        t = self.ws.resolve(table)
        order = ""
        if sort:
            order = f" ORDER BY {quote(self.ws.resolve_column(t, sort))} {'DESC' if desc else 'ASC'} NULLS LAST"
        got = query.run(self.ws, f"SELECT * FROM {quote(t)}{order} LIMIT ? OFFSET ?", (limit, offset), limit=limit,
                        seconds=self.seconds, count=False)
        cols = self.ws.columns(t)
        return {"table": t, "columns": [{"name": c["name"], "type": c.get("type") or "text"} for c in cols],
                "rows": [list(r) for r in got.rows], "total": self.ws.count(t), "offset": offset}
