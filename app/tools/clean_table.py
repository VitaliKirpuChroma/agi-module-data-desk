"""clean_table: cleaning operations applied to a copy of a table."""

from kit import Result, Tool, array, boolean, mapping, obj, string

from ..clean import CASTS, FILLS, OPS
from .common import schema_line


class CleanTable(Tool):
    name = "clean_table"
    title = "Clean a table"
    description = ("Clean a table into a new table (the source table and file are never changed) with operations applied "
                   "in order: trim, dedupe, fill_nulls, drop_nulls, rename, cast, split, standardise_dates, drop_columns. "
                   "Gives back what each step changed and the new table's columns.")
    input_schema = obj({
        "table": string("The table to clean."),
        "operations": array("Steps in order, like [{\"op\":\"trim\"},{\"op\":\"cast\",\"column\":\"price\",\"type\":\"real\"}].", mapping(
            "One step.", {
                "op": string("The operation.", enum=list(OPS)),
                "column": string("The column it works on."),
                "columns": array("Columns it works on (trim, dedupe, drop_nulls, fill_nulls, standardise_dates, "
                                 "drop_columns). Default for trim/dedupe/drop_nulls: all.", string("A column name.")),
                "value": string("fill_nulls: the value to fill in."),
                "method": string("fill_nulls: how to fill.", enum=list(FILLS)),
                "to": string("rename: the new name."),
                "type": string("cast: the new type.", enum=list(CASTS)),
                "format": string("cast/standardise_dates: the input date format, like %d/%m/%Y. Default: detected."),
                "separator": string("split: the text to split on. Default: a space."),
                "into": array("split: names of the new columns.", string("A column name.")),
            }, required=["op"]), min_items=1),
        "into": string("Name of the new table. Default: <table>_clean."),
        "replace": boolean("Replace an existing table named like 'into'.", default=False),
    }, required=["table", "operations"])

    def __init__(self, desk):
        self.desk = desk

    def run(self, args, ctx):
        target, report, rows = self.desk.cleaner().run(args["table"], args["operations"], args.get("into", ""), args["replace"])
        cols = self.desk.ws.columns(target)
        lines = [f"Cleaned into table {target} ({rows:,} rows):"] + report
        lines.append("Columns: " + schema_line(cols))
        lines.append(f"Next: profile_table with table \"{target}\" to check it, or export_table to save it.")
        return Result("\n".join(lines), data={"table": target, "rows": rows, "steps": report})
