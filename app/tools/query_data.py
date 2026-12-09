"""query_data: one read-only SQL query over the workspace, answered as a compact table."""

from kit import Result, Tool, integer, obj, string

from .. import query
from ..sqlfuncs import FUNCTIONS_HELP


class QueryData(Tool):
    name = "query_data"
    title = "Run an SQL query"
    description = ("Answer a question exactly with one read-only SQLite SELECT over the loaded tables (writes are refused; "
                   "there is a time limit). Gives back the rows as a compact table with 'showing N of M'. "
                   + FUNCTIONS_HELP)
    input_schema = obj({
        "sql": string("One SELECT (or WITH … SELECT) statement. Quote names with spaces or dots: \"user.name\"."),
        "limit": integer("Rows to show. Default: the Rows per answer setting.", minimum=1, maximum=1000),
        "offset": integer("Rows to skip, for the next page.", minimum=0, default=0),
    }, required=["sql"])
    read_only = True

    def __init__(self, desk):
        self.desk = desk

    def run(self, args, ctx):
        limit = args.get("limit") or self.desk.max_rows
        got = query.run(self.desk.ws, args["sql"], limit=limit, offset=args["offset"], seconds=self.desk.seconds,
                        cancelled=lambda: ctx.cancelled)
        shown = len(got.rows)
        if got.total is None:
            head = f"Showing rows {got.offset + 1}-{got.offset + shown} of more than {got.offset + shown:,} ({got.seconds:.2f} s)."
        elif got.total == 0 or (shown == 0 and got.offset):
            head = f"No rows{' past offset ' + str(got.offset) if got.offset else ''} ({got.total:,} in all)."
        elif got.more or got.offset:
            head = f"Showing rows {got.offset + 1}-{got.offset + shown} of {got.total:,} ({got.seconds:.2f} s)."
        else:
            head = f"{got.total:,} row{'s' if got.total != 1 else ''} ({got.seconds:.2f} s)."
        lines = [head, query.as_table(got.columns, got.rows)]
        if got.more and shown:
            lines.append(f"For more: offset={got.offset + shown}; or aggregate with GROUP BY; export_table with this "
                         f"sql writes every row to a file.")
        return Result("\n".join(lines), data={"columns": got.columns, "rows": [list(r) for r in got.rows],
                                              "total": got.total, "offset": got.offset})
