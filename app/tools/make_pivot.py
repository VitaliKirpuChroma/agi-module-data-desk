"""make_pivot: a pivot table of a table, shown and optionally saved as a new table."""

from kit import Result, Tool, ToolError, array, boolean, integer, obj, string

from .. import pivot as P, query
from ..workspace import quote, safe_name, unique


class MakePivot(Tool):
    name = "make_pivot"
    title = "Make a pivot table"
    description = ("Make a pivot table: rows grouped by one or more columns, optionally one column's values spread as "
                   "columns, and a value aggregated in each cell (sum, avg, count, min, max, median, count_distinct) "
                   "with a total. Gives back the table; save_as keeps it as a new table.")
    input_schema = obj({
        "table": string("The table to pivot."),
        "rows": array("Column(s) to group rows by.", string("A column name."), min_items=1),
        "columns": string("Column whose values become the pivot's columns (at most 40 values)."),
        "value": string("Column to aggregate. Leave out to count rows."),
        "aggregate": string("How the values are combined.", enum=list(P.AGGREGATES), default="sum"),
        "where": string("SQL filter applied first, like region = 'North' AND year(date) = 2024."),
        "limit": integer("Rows to show.", minimum=1, maximum=1000),
        "offset": integer("Rows to skip, for paging.", minimum=0, default=0),
        "save_as": string("Also save the whole pivot as a table with this name."),
        "replace": boolean("With save_as: replace a table of that name.", default=False),
    }, required=["table", "rows"])

    def __init__(self, desk):
        self.desk = desk

    def run(self, args, ctx):
        ws = self.desk.ws
        limit = args.get("limit") or self.desk.max_rows
        got = P.run(ws, args["table"], args["rows"], args.get("columns", ""), args.get("value", ""), args["aggregate"],
                    args.get("where", ""), limit, args["offset"], self.desk.seconds)
        what = f"{args['aggregate']} of {args['value']}" if args.get("value") else "count of rows"
        lines = [f"Pivot of {ws.resolve(args['table'])}: {what} by {', '.join(args['rows'])}"
                 + (f" and {args['columns']}" if args.get("columns") else "")
                 + (f" ({got.total:,} rows)" if got.total is not None else "") + ".",
                 query.as_table(got.columns, got.rows, 30)]
        if got.total and args["offset"] + len(got.rows) < got.total:
            lines.append(f"Showing {args['offset'] + 1}-{args['offset'] + len(got.rows)}; offset={args['offset'] + len(got.rows)} for more.")
        if args.get("save_as"):
            name = self._save(args, got)
            lines.append(f"Saved as table {name}.")
        return Result("\n".join(lines), data={"columns": got.columns, "rows": [list(r) for r in got.rows], "total": got.total})

    def _save(self, args, got) -> str:
        ws = self.desk.ws
        rows = list(query.iterate(ws, got.sql, got.params, seconds=self.desk.seconds))[1:]
        names, taken = [], []
        for c in got.columns:
            n = unique(safe_name(c, "column"), taken)
            taken.append(n)
            names.append(n)
        target = safe_name(args["save_as"])
        with ws.write() as conn:
            existing = ws.table_names()
            if target.lower() in {t.lower() for t in existing}:
                if not args["replace"]:
                    raise ToolError(f"There is already a table {target}: pick another save_as or pass replace=true.")
                ws.drop(conn, ws.resolve(target))
            conn.execute(f"CREATE TABLE {quote(target)} (" + ", ".join(quote(n) for n in names) + ")")
            conn.executemany(f"INSERT INTO {quote(target)} VALUES ({', '.join('?' * len(names))})", rows)
            cols = [{"name": n, "source": c, "type": "text" if i < len(args["rows"]) else "real", "declared": "",
                     "detail": "", "failures": 0, "examples": []} for i, (n, c) in enumerate(zip(names, got.columns))]
            ws.save_meta(conn, target, f"pivot of {args['table']}", "derived", len(rows), cols, [])
        return target
