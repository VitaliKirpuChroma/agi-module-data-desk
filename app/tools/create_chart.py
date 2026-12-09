"""create_chart: a bar, line, scatter, pie or histogram chart as an SVG file."""

from kit import Result, Tool, array, integer, obj, string

from ..charts import KINDS


class CreateChart(Tool):
    name = "create_chart"
    title = "Create a chart"
    description = ("Draw a bar, line, scatter, pie or histogram chart as a clean SVG file in the work folder, from a table "
                   "(x, y, aggregate) or from a query (first column = x, the rest = y). Gives back the file path; the "
                   "AGI window shows SVG files.")
    input_schema = obj({
        "kind": string("The chart type.", enum=list(KINDS)),
        "table": string("Table to chart (with x and y). Leave out when giving sql."),
        "sql": string("A SELECT whose first column is the x/labels and the other columns the numbers."),
        "x": string("Column along the bottom (labels for pie; the values for a histogram)."),
        "y": array("Numeric column(s) to draw.", string("A column name.")),
        "aggregate": string("How y is combined per x value, for a table.", enum=["sum", "avg", "count", "min", "max", "median", "none"]),
        "title": string("Chart title. Default: made from the columns."),
        "bins": integer("Histogram bars.", minimum=2, maximum=100, default=20),
        "limit": integer("Most bars/slices/points from a table.", minimum=1, maximum=5000),
    }, required=["kind"])

    def __init__(self, desk):
        self.desk = desk

    def run(self, args, ctx):
        got = self.desk.chart(args["kind"], args.get("table", ""), args.get("sql", ""), args.get("x", ""),
                              args.get("y") or [], args.get("aggregate", ""), args.get("title", ""), args["bins"],
                              args.get("limit") or 0, cancelled=lambda: ctx.cancelled)
        text = f"Chart saved: {got['path']}\n{got['kind']} chart \"{got['title']}\" from {got['points']:,} rows."
        return Result(text, data=got, files=[got["path"]])
