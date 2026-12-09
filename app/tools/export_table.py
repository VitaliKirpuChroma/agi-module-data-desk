"""export_table: a table or a query's result written to CSV, XLSX or JSON in the work folder."""

from kit import Result, Tool, obj, string


class ExportTable(Tool):
    name = "export_table"
    title = "Export a table"
    description = ("Write a whole table, or every row of a query, to a CSV, Excel .xlsx or JSON file in the work folder "
                   "(never overwrites a file). Gives back the file path and the row count. Big exports run as a job.")
    input_schema = obj({
        "table": string("The table to export. Leave out when giving sql."),
        "sql": string("A SELECT whose result to export instead of a table."),
        "format": string("The file type.", enum=["csv", "xlsx", "json"], default="xlsx"),
        "name": string("File name without extension. Default: the table name."),
        "delimiter": string("CSV only: the delimiter, like , or ;", default=","),
    })

    def __init__(self, desk):
        self.desk = desk

    def run(self, args, ctx):
        fmt = args["format"]
        label = args.get("table") or "query"

        def work(jctx):
            got = self.desk.export(jctx, fmt, args.get("table", ""), args.get("sql", ""), args.get("name", ""),
                                   args["delimiter"])
            text = f"Exported {got['rows']:,} rows × {got['columns']} columns to {got['path']}"
            return Result(text, data=got, files=[got["path"]])
        if not args.get("table") and not args.get("sql"):
            return Result("Give 'table' or 'sql' to export.", is_error=True)
        self.desk.source_sql(args.get("table", ""), args.get("sql", ""))
        return self.desk.jobs.run(ctx, "export", f"Export {label} to {fmt}", work, wait=20)
