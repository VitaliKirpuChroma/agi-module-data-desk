"""The read-only guard and the time limit, the extra SQL functions, profiles, pivots, cleaning, charts (every kind is valid SVG) and exports (an XLSX export loads back)."""

import csv
import json
import xml.etree.ElementTree as ET

from kit import Context, ToolError

from app import charts, pivot, profile, query
from tests.fixtures import Base

SALES = ("day,region,product,units,price\n"
         "2024-01-05,North,pen,10,1.5\n2024-01-06,South,pen,5,1.5\n2024-02-01,North,ink,2,7.25\n"
         "2024-02-03,East ,pad,8,3\n2024-03-09,North,pen,,1.5\n2024-03-10,South,ink,4,7.25\n"
         "2024-03-10,South,ink,4,7.25\n2024-03-11,north,pad,1000,3\n")


class Loaded(Base):
    def setUp(self):
        super().setUp()
        self.desk.load(self.write("sales.csv", SALES), Context())


class ReadOnly(Loaded):
    def test_writes_are_refused(self):
        for sql in ("DELETE FROM sales", "UPDATE sales SET units = 0", "DROP TABLE sales",
                    "CREATE TABLE x (a)", "INSERT INTO sales (units) VALUES (1)", "ATTACH DATABASE ':memory:' AS m",
                    "PRAGMA journal_mode=DELETE", "PRAGMA user_version = 3"):
            with self.assertRaises(ToolError, msg=sql) as e:
                query.run(self.ws, sql)
            self.assertTrue("Only reading" in str(e.exception) or "one SELECT" in str(e.exception)
                            or "no rows" in str(e.exception), (sql, str(e.exception)))
        self.assertEqual(self.ws.count("sales"), 8)

    def test_two_statements_refused(self):
        with self.assertRaises(ToolError):
            query.run(self.ws, "SELECT 1; DELETE FROM sales")
        self.assertEqual(self.ws.count("sales"), 8)

    def test_reading_pragmas_allowed(self):
        got = query.run(self.ws, "SELECT name FROM pragma_table_info('sales')")
        self.assertEqual([r[0] for r in got.rows][:2], ["day", "region"])

    def test_time_limit(self):
        with self.assertRaises(ToolError) as e:
            query.run(self.ws, "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM c) SELECT COUNT(*) FROM c",
                      seconds=0.3)
        self.assertIn("longer than 0.3 seconds", str(e.exception))

    def test_paging_and_totals(self):
        got = query.run(self.ws, "SELECT * FROM sales ORDER BY day", limit=3, offset=2)
        self.assertEqual(len(got.rows), 3)
        self.assertEqual(got.total, 8)
        self.assertTrue(got.more)

    def test_errors_give_advice(self):
        with self.assertRaises(ToolError) as e:
            query.run(self.ws, "SELECT nope FROM sales")
        self.assertIn("list_tables", str(e.exception))


class Functions(Loaded):
    def one(self, sql):
        return query.run(self.ws, sql).rows[0]

    def test_aggregates(self):
        self.assertEqual(self.one("SELECT median(price) FROM sales")[0], 3.0)
        self.assertEqual(self.one("SELECT percentile(price, 100), percentile(price, 0) FROM sales"), (7.25, 1.5))
        self.assertAlmostEqual(self.one("SELECT stdev(x) FROM (SELECT 2 x UNION ALL SELECT 4 UNION ALL SELECT 4 "
                                        "UNION ALL SELECT 4 UNION ALL SELECT 5 UNION ALL SELECT 5 UNION ALL SELECT 7 "
                                        "UNION ALL SELECT 9)")[0], 2.138089935)
        self.assertEqual(self.one("SELECT mode(region) FROM sales")[0], "North")

    def test_regexp_and_dates(self):
        self.assertEqual(self.one("SELECT COUNT(*) FROM sales WHERE product REGEXP '^p'")[0], 5)
        self.assertEqual(self.one("SELECT year('2024-03-10'), month('2024-03-10'), quarter('2024-03-10'), "
                                  "weekday('2024-03-10'), month_start('2024-03-10')"), (2024, 3, 1, "Sunday", "2024-03-01"))
        self.assertEqual(self.one("SELECT date_diff('2024-01-01', '2024-03-01'), date_diff('2024-01-01', '2024-03-01', 'months')"), (60, 2))
        self.assertEqual(self.one("SELECT to_date('05/03/2024', '%d/%m/%Y'), to_date('2024-03-05 10:00')"), ("2024-03-05", "2024-03-05"))


class Profiles(Loaded):
    def test_profile_finds_the_problems(self):
        got = profile.profile(self.ws, "sales")
        cols = {c["name"]: c for c in got["columns"]}
        self.assertEqual(got["rows"], 8)
        self.assertEqual(cols["units"]["nulls"], 1)
        self.assertEqual(cols["units"]["median"], 5)
        self.assertEqual(cols["units"]["max"], 1000)
        self.assertTrue(any("spaces" in f for f in cols["region"]["flags"]))
        self.assertTrue(any("more than one way" in f for f in cols["region"]["flags"]))
        self.assertEqual(cols["day"]["min"], "2024-01-05")
        self.assertEqual(cols["day"]["histogram"]["labels"], ["2024-01", "2024-02", "2024-03"])
        self.assertEqual(sum(cols["units"]["histogram"]["bins"]), 7)
        self.assertEqual(cols["product"]["top"][0], {"value": "ink", "count": 3})

    def test_profile_flags_mixed_types(self):
        lines = ["n"] + [str(i) for i in range(40)] + ["x1"]
        self.desk.load(self.write("mixed.csv", "\n".join(lines)), Context())
        [col] = profile.profile(self.ws, "mixed")["columns"]
        self.assertTrue(any("mixed types: 1 values are not integer" in f for f in col["flags"]), col["flags"])


class Pivots(Loaded):
    def test_pivot_with_columns(self):
        got = pivot.run(self.ws, "sales", ["product"], "region", "units", "sum")
        self.assertEqual(got.columns, ["product", "East ", "North", "South", "north_", "total"])
        rows = {r[0]: r for r in got.rows}
        self.assertEqual(rows["pen"][2], 10)
        self.assertEqual(rows["ink"][3], 8)
        self.assertEqual(rows["pen"][-1], 15)

    def test_count_without_value_and_where(self):
        got = pivot.run(self.ws, "sales", ["region"], where="price > 2")
        self.assertEqual(dict((r[0], r[-1]) for r in got.rows), {"East ": 1, "North": 1, "South": 2, "north": 1})

    def test_too_many_columns(self):
        with self.assertRaises(ToolError):
            lines = ["k,v"] + [f"{i},{i}" for i in range(60)]
            self.desk.load(self.write("wide.csv", "\n".join(lines)), Context())
            pivot.run(self.ws, "wide", ["v"], "k", "v")


class Cleaning(Loaded):
    def test_operations_in_order(self):
        target, report, rows = self.desk.cleaner().run("sales", [
            {"op": "trim"}, {"op": "dedupe"}, {"op": "fill_nulls", "column": "units", "method": "median"},
            {"op": "rename", "column": "price", "to": "unit_price"},
            {"op": "split", "column": "day", "separator": "-", "into": ["y", "m", "d"]},
            {"op": "cast", "column": "y", "type": "integer"},
            {"op": "drop_columns", "columns": ["d"]},
        ])
        self.assertEqual(target, "sales_clean")
        self.assertEqual(rows, 7)
        self.assertIn("dedupe: 1 duplicate rows removed", report[1])
        got = self.rows("SELECT region, units, unit_price, y, typeof(y), m FROM sales_clean WHERE region = 'East'")
        self.assertEqual(got[0], ("East", 8, 3.0, 2024, "integer", "02"))
        self.assertEqual(self.rows("SELECT units FROM sales_clean WHERE day = '2024-03-09'")[0][0], 6.5)
        self.assertEqual(self.ws.count("sales"), 8)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sales WHERE region = 'East '")[0][0], 1)
        self.assertEqual([c["name"] for c in self.ws.columns("sales_clean")][-2:], ["y", "m"])

    def test_standardise_dates_drop_nulls_and_fill_previous(self):
        self.desk.load(self.write("d.csv", "when,v\n05/03/2024,1\n06/03/2024,\n,3\nsoon,4\n"), Context())
        target, report, rows = self.desk.cleaner().run("d", [
            {"op": "fill_nulls", "column": "v", "method": "previous"},
            {"op": "cast", "column": "when", "type": "date", "format": "%d/%m/%Y"},
            {"op": "drop_nulls", "columns": ["when"]}], into="d2")
        self.assertEqual(target, "d2")
        self.assertEqual(self.rows("SELECT \"when\", v FROM d2"), [("2024-03-05", 1), ("2024-03-06", 1), ("soon", 4)])
        self.assertIn("1 values did not convert", report[1])

    def test_standardise_dates_detects(self):
        self.desk.load(self.write("e.csv", "id,when\n1,03/25/2024\n2,12/01/2024\n"), Context())
        _, report, _ = self.desk.cleaner().run("e", [{"op": "standardise_dates"}])
        self.assertEqual(self.rows("SELECT \"when\" FROM e_clean ORDER BY id"), [("2024-03-25",), ("2024-12-01",)])

    def test_bad_operation_rolls_back(self):
        with self.assertRaises(ToolError) as e:
            self.desk.cleaner().run("sales", [{"op": "trim"}, {"op": "rename", "column": "nope", "to": "x"}])
        self.assertIn("Operation 2 (rename)", str(e.exception))
        self.assertNotIn("sales_clean", self.ws.table_names())
        with self.assertRaises(ToolError):
            self.desk.cleaner().run("sales", [{"op": "trim"}], into="sales")


class Charts(Loaded):
    def parse(self, path):
        root = ET.parse(path).getroot()
        self.assertTrue(root.tag.endswith("svg"))
        return root

    def test_every_kind_is_valid_svg(self):
        made = [
            self.desk.chart("bar", table="sales", x="region", y=["units"]),
            self.desk.chart("line", table="sales", x="day", y=["units"]),
            self.desk.chart("scatter", table="sales", x="price", y=["units"]),
            self.desk.chart("pie", table="sales", x="product", y=["units"]),
            self.desk.chart("histogram", table="sales", x="price"),
            self.desk.chart("bar", sql="SELECT product, SUM(units) u, COUNT(*) n FROM sales GROUP BY 1"),
            self.desk.chart("line", sql="SELECT units, price FROM sales WHERE units IS NOT NULL"),
        ]
        for got in made:
            root = self.parse(got["path"])
            marks = [el for el in root.iter() if el.tag.split("}")[-1] in ("path", "circle")]
            self.assertTrue(marks, got["kind"])
        self.assertEqual(len({m["path"] for m in made}), len(made))

    def test_renderers_directly(self):
        for svg in (charts.bar(["a & b", "<c>"], {"s1": [1, -2], "s2": [3, None]}, "T"),
                    charts.line(["x", "y", "z"], {"s": [1, 2, 3]}, "Line", "x", "y"),
                    charts.scatter([(1, 2), (2, 4), (3, 7)], "S"),
                    charts.pie([f"p{i}" for i in range(12)], list(range(1, 13)), "Pie"),
                    charts.histogram([1, 1, 2, 3, 5, 8, 13], "H", bins=5),
                    charts.histogram([4, 4, 4], "Flat")):
            ET.fromstring(svg)
        self.assertIn("Other", charts.pie([f"p{i}" for i in range(12)], list(range(1, 13)), "Pie"))

    def test_chart_errors(self):
        with self.assertRaises(ToolError):
            self.desk.chart("bar", table="sales")
        with self.assertRaises(ToolError):
            self.desk.chart("bar", sql="DELETE FROM sales")
        with self.assertRaises(ToolError):
            self.desk.chart("radar", table="sales", x="region")


class Exports(Loaded):
    def test_xlsx_round_trip(self):
        got = self.desk.export(Context(), "xlsx", table="sales")
        self.assertEqual(got["rows"], 8)
        [back] = self.desk.load(got["path"], Context(), table="again")
        types = {c["name"]: c["type"] for c in back.columns}
        self.assertEqual(types["day"], "date")
        self.assertEqual(types["price"], "real")
        self.assertEqual(self.rows("SELECT day, region, units, price FROM again ORDER BY rowid")[:2],
                         self.rows("SELECT day, region, units, price FROM sales ORDER BY rowid")[:2])
        self.assertEqual(self.rows("SELECT SUM(units) FROM again"), self.rows("SELECT SUM(units) FROM sales"))

    def test_csv_and_json_from_sql(self):
        c = self.desk.export(Context(), "csv", sql="SELECT region, SUM(units) u FROM sales GROUP BY 1", name="by region")
        with open(c["path"], encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], ["region", "u"])
        self.assertTrue(c["path"].endswith("by-region.csv"))
        j = self.desk.export(Context(), "json", table="sales")
        with open(j["path"], encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(len(data), 8)
        self.assertEqual(data[0]["region"], "North")
        again = self.desk.export(Context(), "json", table="sales")
        self.assertNotEqual(again["path"], j["path"])
