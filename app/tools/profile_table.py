"""profile_table: what each column of a table holds, and what looks wrong in it."""

from kit import Result, Tool, array, obj, string

from .. import profile as P
from .common import sql_name


class ProfileTable(Tool):
    name = "profile_table"
    title = "Profile a table"
    description = ("Profile a table column by column: type, empty values, distinct values, min/max/mean/median, top "
                   "values, a sample, and suspicious things (mixed types, values that did not parse, outliers, stray "
                   "spaces, constant or id-like columns). Use it before analysing or cleaning a table.")
    input_schema = obj({
        "table": string("The table to profile."),
        "columns": array("Only these columns. Default: all.", string("A column name.")),
    }, required=["table"])
    read_only = True

    def __init__(self, desk):
        self.desk = desk

    def run(self, args, ctx):
        table = self.desk.ws.resolve(args["table"])
        got = P.profile(self.desk.ws, table, args.get("columns"), max(60.0, self.desk.seconds))
        lines = [f"{table}: {got['rows']:,} rows, {len(got['columns'])} columns profiled.",
                 "column | type | empty | distinct | min | max | mean | median | top values"]
        flags = []
        for c in got["columns"]:
            top = ", ".join(f"{P.short(t['value'])} ({t['count']})" for t in c["top"][:3])
            lines.append(" | ".join([sql_name(c["name"]), c["detail"], f"{c['nulls']:,}", f"{c['distinct']:,}",
                                     P.short(c.get("min")), P.short(c.get("max")), P.short(c.get("mean")),
                                     P.short(c.get("median")), top]))
            flags += [f"- {c['name']}: {f}" for f in c["flags"]]
        if flags:
            lines.append("Worth a look:")
            lines += flags
            lines.append("clean_table can trim, dedupe, fill or drop empty values, cast and standardise dates.")
        else:
            lines.append("Nothing suspicious found.")
        return Result("\n".join(lines), data=got)
