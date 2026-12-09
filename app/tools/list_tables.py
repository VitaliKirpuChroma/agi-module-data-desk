"""list_tables: what the workspace holds, with row and column counts and each table's columns and types."""

from kit import Result, Tool, integer, obj
from kit.text import ago, more

from .common import schema_line


class ListTables(Tool):
    name = "list_tables"
    title = "List the tables"
    description = ("List the tables in the workspace with their row and column counts, where each came from, and their "
                   "columns with types, ready for writing SQL. Use it first to see what is loaded.")
    input_schema = obj({
        "limit": integer("How many tables to show.", minimum=1, maximum=200, default=30),
        "offset": integer("How many tables to skip, for paging.", minimum=0, default=0),
    })
    read_only = True

    def __init__(self, desk):
        self.desk = desk

    def run(self, args, ctx):
        tables = self.desk.ws.tables()
        if not tables:
            return "The workspace is empty. Load a file with load_file (CSV, Excel, JSON, NDJSON or SQLite)."
        page = tables[args["offset"]: args["offset"] + args["limit"]]
        lines = [f"{len(tables)} table{'s' if len(tables) != 1 else ''} in the workspace:"]
        for t in page:
            when = f", loaded {ago(t['loaded_at'])}" if t.get("loaded_at") else ""
            src = f" from {t['source']}" if t["source"] else ""
            lines.append(f"- {t['name']}: {t['rows']:,} rows × {t['columns']} columns{src}{when}\n  {schema_line(t['schema'])}")
        tail = more(len(page), len(tables), args["offset"], "tables")
        if tail:
            lines.append(tail)
        return Result("\n".join(lines), data={"tables": page})
