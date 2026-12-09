"""load_file: a file or a folder of files into the workspace, as a job with progress."""

import time

from kit import Result, Tool, boolean, obj, string

from .common import loaded_text


class LoadFile(Tool):
    name = "load_file"
    title = "Load a data file"
    description = ("Load a data file, or every data file in a folder, into the local SQL workspace: CSV/TSV, Excel .xlsx "
                   "(each sheet a table), JSON, NDJSON or SQLite. Finds the delimiter, encoding, header and each "
                   "column's type (comma decimals, currency, percents, many date formats). Gives back the tables with "
                   "their columns and types; then use query_data or profile_table. Big files run as a job.")
    input_schema = obj({
        "path": string("Full path of the file or folder, like C:\\Users\\me\\Downloads\\sales.csv."),
        "table": string("Name for the new table (one file only). Default: from the file name."),
        "sheet": string("Excel: the sheet to load, or 'all'. SQLite: one table name, or 'all'.", default="all"),
        "header": string("Is the first row the column names?", enum=["auto", "yes", "no"], default="auto"),
        "delimiter": string("CSV delimiter: comma, semicolon, tab, pipe or a character. Default: detected.", default=""),
        "encoding": string("Text encoding like utf-8 or cp1252. Default: detected.", default=""),
        "replace": boolean("Replace a table of the same name instead of adding _2.", default=False),
    }, required=["path"])

    def __init__(self, desk):
        self.desk = desk

    def run(self, args, ctx):
        path = args["path"].strip().strip('"')
        opts = {"header": args["header"], "delimiter": args["delimiter"], "encoding": args["encoding"],
                "sheet": "" if args["sheet"].lower() == "all" else args["sheet"], "replace": args["replace"]}

        def work(jctx):
            started = time.monotonic()
            loaded = self.desk.load(path, jctx, args.get("table", ""), **opts)
            lines = [f"Loaded {len(loaded)} table{'s' if len(loaded) != 1 else ''} in {time.monotonic() - started:.1f} s:"]
            lines += [loaded_text(item) for item in loaded]
            first = loaded[0]
            lines.append(f"Next: profile_table with table \"{first.table}\" to check it, or query_data, "
                         f"like SELECT * FROM {first.table} LIMIT 10.")
            return Result("\n".join(lines), data={"tables": [{"table": i.table, "rows": i.rows,
                                                              "columns": [c["name"] for c in i.columns]} for i in loaded]})
        return self.desk.jobs.run(ctx, "load", f"Load {path}", work, wait=20)
