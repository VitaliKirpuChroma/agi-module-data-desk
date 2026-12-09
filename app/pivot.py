"""Pivot tables in SQL: rows grouped by one or more columns, an optional column whose values become the pivot's columns, one value aggregated in each cell, and a total."""

from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple

from kit import ToolError

from . import query
from .workspace import Workspace, quote

AGGREGATES = ("sum", "avg", "count", "min", "max", "median", "count_distinct")
MAX_COLUMNS = 40


@dataclass
class Pivot:
    columns: List[str]
    rows: List[tuple]
    total: Optional[int]
    sql: str
    params: Tuple[Any, ...]


def _cell(agg: str, value: Optional[str], cond: str) -> str:
    target = quote(value) if value else "1"
    inner = f"CASE WHEN {cond} THEN {target} END" if cond else target
    if agg == "count_distinct":
        return f"COUNT(DISTINCT {inner})"
    if agg == "count":
        return f"COUNT({inner})"
    return f"{agg.upper() if agg != 'median' else 'median'}({inner})"


def build(ws: Workspace, table: str, rows: Sequence[str], column: str = "", value: str = "", aggregate: str = "sum",
          where: str = "", seconds: float = 20) -> Tuple[str, Tuple[Any, ...], List[str]]:
    table = ws.resolve(table)
    rows = [ws.resolve_column(table, r) for r in rows]
    if not rows:
        raise ToolError("Give at least one column in 'rows' to group by.")
    value = ws.resolve_column(table, value) if value else ""
    if not value and aggregate not in ("count",):
        aggregate = "count"
    filt = f" WHERE {where}" if where.strip() else ""
    heads: List[Any] = []
    if column:
        column = ws.resolve_column(table, column)
        got = query.run(ws, f"SELECT DISTINCT {quote(column)} FROM {quote(table)}{filt} ORDER BY 1",
                        limit=MAX_COLUMNS + 1, seconds=seconds, count=False)
        heads = [r[0] for r in got.rows]
        if len(heads) > MAX_COLUMNS:
            raise ToolError(f"{column} has more than {MAX_COLUMNS} different values: too many pivot columns. "
                            f"Pick a column with fewer values, or narrow it with 'where'.")
    select = [quote(r) for r in rows]
    params: List[Any] = []
    names = list(rows)
    taken = {n.lower() for n in names}
    for h in heads:
        select.append(_cell(aggregate, value, f"{quote(column)} IS ?"))
        params.append(h)
        name = "(empty)" if h is None else str(h)
        while name.lower() in taken:
            name += "_"
        taken.add(name.lower())
        names.append(name)
    select.append(_cell(aggregate, value, ""))
    names.append("total")
    group = ", ".join(quote(r) for r in rows)
    sql = f"SELECT {', '.join(select)} FROM {quote(table)}{filt} GROUP BY {group} ORDER BY {group}"
    return sql, tuple(params), names


def run(ws: Workspace, table: str, rows: Sequence[str], column: str = "", value: str = "", aggregate: str = "sum",
        where: str = "", limit: int = 50, offset: int = 0, seconds: float = 20) -> Pivot:
    sql, params, names = build(ws, table, rows, column, value, aggregate, where, seconds)
    got = query.run(ws, sql, params, limit=limit, offset=offset, seconds=seconds)
    return Pivot(names, got.rows, got.total, sql, params)
