"""Profiles: for each column of a table its type, nulls, distinct values, range, mean and median, top values, a sample, a small histogram, and the suspicious things worth a look (mixed types, values that did not parse, outliers, stray spaces, constant or id-like columns)."""

import math
from typing import Any, Dict, List, Optional

from .sqlfuncs import quantile
from .workspace import Workspace, quote

NUMERIC = ("integer", "real")
BINS = 12


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    return float(v) if isinstance(v, (int, float)) else None


def profile_column(conn, table: str, col: Dict[str, Any], rows: int) -> Dict[str, Any]:
    q, t = quote(col["name"]), quote(table)
    kind = col.get("type") or "text"
    out: Dict[str, Any] = {"name": col["name"], "type": kind, "detail": col.get("detail") or kind}
    nulls, distinct = conn.execute(f"SELECT SUM({q} IS NULL), COUNT(DISTINCT {q}) FROM {t}").fetchone()
    out["nulls"], out["distinct"] = int(nulls or 0), int(distinct or 0)
    typed = {r[0]: r[1] for r in conn.execute(f"SELECT typeof({q}), COUNT(*) FROM {t} WHERE {q} IS NOT NULL GROUP BY 1")}
    out["storage"] = typed
    top = conn.execute(f"SELECT {q}, COUNT(*) n FROM {t} WHERE {q} IS NOT NULL GROUP BY {q} ORDER BY n DESC, {q} LIMIT 5").fetchall()
    out["top"] = [{"value": r[0], "count": r[1]} for r in top]
    out["sample"] = [r[0] for r in conn.execute(f"SELECT DISTINCT {q} FROM {t} WHERE {q} IS NOT NULL LIMIT 3")]
    flags: List[str] = []
    present = rows - out["nulls"]
    if kind in NUMERIC or (kind == "boolean"):
        lo, hi, mean, sd = conn.execute(
            f"SELECT MIN({q}), MAX({q}), AVG({q}), stdev({q}) FROM {t} WHERE typeof({q}) IN ('integer','real')").fetchone()
        xs = [r[0] for r in conn.execute(f"SELECT {q} FROM {t} WHERE typeof({q}) IN ('integer','real')")]
        out.update({"min": lo, "max": hi, "mean": mean, "stdev": sd})
        if xs:
            fl = [float(x) for x in xs]
            q1, med, q3 = quantile(fl, 0.25), quantile(fl, 0.5), quantile(fl, 0.75)
            out["median"] = med
            if kind in NUMERIC:
                iqr = (q3 or 0) - (q1 or 0)
                if iqr > 0:
                    low, high = q1 - 3 * iqr, q3 + 3 * iqr
                    outliers = sum(1 for x in fl if x < low or x > high)
                    if outliers and out["distinct"] >= 10 and outliers <= 0.05 * len(fl):
                        flags.append(f"{outliers} outliers beyond 3×IQR ({low:.6g} … {high:.6g})")
                out["histogram"] = histogram(fl, lo, hi)
                if lo is not None and lo < 0 <= (mean or 0) and sum(1 for x in fl if x < 0) < 0.01 * len(fl):
                    flags.append("a few negative values in a mostly positive column")
    elif kind in ("date", "datetime"):
        lo, hi = conn.execute(f"SELECT MIN({q}), MAX({q}) FROM {t} WHERE typeof({q}) = 'text' "
                              f"AND {q} GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*'").fetchone()
        out.update({"min": lo, "max": hi})
        out["histogram"] = date_histogram(conn, table, col["name"])
        if lo and lo[:4] < "1900":
            flags.append(f"dates as early as {lo}")
        if hi and hi[:4] > "2100":
            flags.append(f"dates as late as {hi}")
    else:
        lo, hi, avg_len = conn.execute(f"SELECT MIN({q}), MAX({q}), AVG(LENGTH({q})) FROM {t} WHERE {q} IS NOT NULL").fetchone()
        out.update({"min": lo, "max": hi, "avg_length": avg_len})
        spaced = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE typeof({q}) = 'text' AND {q} <> TRIM({q})").fetchone()[0]
        if spaced:
            flags.append(f"{spaced} values with leading/trailing spaces (clean_table trim)")
        cased = conn.execute(f"SELECT COUNT(*) FROM (SELECT LOWER(TRIM({q})) k FROM {t} WHERE typeof({q}) = 'text' "
                             f"GROUP BY k HAVING COUNT(DISTINCT {q}) > 1)").fetchone()[0]
        if cased:
            flags.append(f"{cased} values written in more than one way (case or spaces)")
    failures = int(col.get("failures") or 0)
    off = sum(n for k, n in typed.items() if _odd(kind, k))
    if off:
        ex = ", ".join(repr(e) for e in (col.get("examples") or [])[:3])
        flags.append(f"mixed types: {off} values are not {kind}" + (f" (like {ex})" if ex else ""))
    elif failures:
        flags.append(f"{failures} values did not parse as {kind} when loaded")
    if present and out["distinct"] == 1 and rows > 1:
        flags.append("constant: every value is the same")
    if present and out["distinct"] == present and rows > 20 and kind in ("integer", "text"):
        flags.append("every value is unique (an id?)")
    if rows and out["nulls"] > 0.5 * rows:
        flags.append(f"{100 * out['nulls'] / rows:.0f}% empty")
    out["flags"] = flags
    return out


def _odd(kind: str, storage: str) -> bool:
    if kind in NUMERIC or kind == "boolean":
        return storage not in ("integer", "real")
    if kind in ("date", "datetime"):
        return storage != "text"
    return False


def histogram(xs: List[float], lo: Any, hi: Any) -> Dict[str, Any]:
    if not xs or lo is None or hi is None:
        return {"bins": [], "start": None, "width": None}
    lo, hi = float(lo), float(hi)
    if hi == lo:
        return {"bins": [len(xs)], "start": lo, "width": 0}
    width = (hi - lo) / BINS
    bins = [0] * BINS
    for x in xs:
        i = int((x - lo) / width)
        bins[min(max(i, 0), BINS - 1)] += 1
    return {"bins": bins, "start": lo, "width": width}


def date_histogram(conn, table: str, name: str) -> Dict[str, Any]:
    q, t = quote(name), quote(table)
    rows = conn.execute(f"SELECT substr({q}, 1, 7) m, COUNT(*) FROM {t} WHERE typeof({q}) = 'text' AND {q} GLOB "
                        f"'[0-9][0-9][0-9][0-9]-[0-9][0-9]*' GROUP BY m ORDER BY m").fetchall()
    if len(rows) > 24:
        years: Dict[str, int] = {}
        for m, n in rows:
            years[m[:4]] = years.get(m[:4], 0) + n
        rows = sorted(years.items())
    return {"bins": [n for _, n in rows], "labels": [m for m, _ in rows]}


def profile(ws: Workspace, table: str, columns: Optional[List[str]] = None, seconds: float = 60) -> Dict[str, Any]:
    cols = ws.columns(table)
    if columns:
        wanted = [ws.resolve_column(table, c) for c in columns]
        cols = [c for c in cols if c["name"] in wanted]
    rows = ws.count(table)
    with ws.reader(seconds) as conn:
        result = [profile_column(conn, table, c, rows) for c in cols]
    return {"table": table, "rows": rows, "columns": result}


def short(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        return f"{value:.6g}"
    text = " ".join(str(value).split())
    return text if len(text) <= 24 else text[:23] + "…"
