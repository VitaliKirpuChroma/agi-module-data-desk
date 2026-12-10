"""Every tool over MCP (a happy path and a bad input each), the tool checks, the dataset_loaded event, and the page and its routes."""

import http.client
import json
import time
import xml.etree.ElementTree as ET

from kit.testing import KEY, live, tool_problems

from tests.fixtures import Base, sample_xlsx

CSV = "city,month,sales,share\nOslo,2024-01,1200.5,10%\nRome,2024-01,900,5%\nOslo,2024-02,1300,12%\nRome,2024-02,,7%\n"


class Tools(Base):
    def setUp(self):
        super().setUp()
        self.path = self.write("shops.csv", CSV)
        self.c.text("load_file", {"path": str(self.path)})

    def test_checks(self):
        self.assertEqual(tool_problems(self.app), [])
        names = [t["name"] for t in self.c.rpc("tools/list")["tools"]]
        self.assertEqual(names, ["load_file", "list_tables", "profile_table", "query_data", "make_pivot", "clean_table",
                                 "create_chart", "export_table", "forget_table", "get_job", "cancel_job"])
        tools = {t["name"]: t["annotations"] for t in self.c.rpc("tools/list")["tools"]}
        self.assertTrue(tools["query_data"]["readOnlyHint"])
        self.assertTrue(tools["forget_table"]["destructiveHint"])
        self.assertFalse(tools["clean_table"]["destructiveHint"])

    def test_load_file(self):
        text = self.c.text("load_file", {"path": str(self.path), "table": "again"})
        self.assertIn("again: 4 rows × 4 columns", text)
        self.assertIn("share real (percent as fraction)", text)
        self.assertEqual(self.agi.types(), ["dataset_loaded", "dataset_loaded"])
        self.assertIn("no file or folder", self.c.error("load_file", {"path": str(self.tmp / "missing.csv")}))
        self.assertIn("'path' is required", self.c.error("load_file", {}))

    def test_load_xlsx_sheet(self):
        p = sample_xlsx(self.tmp / "book.xlsx")
        text = self.c.text("load_file", {"path": str(p), "sheet": "Sales"})
        self.assertIn("book: 3 rows × 4 columns", text)
        self.assertIn("no sheet", self.c.error("load_file", {"path": str(p), "sheet": "Nope"}))

    def test_list_tables(self):
        text = self.c.text("list_tables")
        self.assertIn("shops: 4 rows × 4 columns from shops.csv", text)
        self.assertIn("city text, month text, sales real, share real", text)
        self.assertIn("'limit' must be at least 1", self.c.error("list_tables", {"limit": 0}))

    def test_profile_table(self):
        text = self.c.text("profile_table", {"table": "shops"})
        self.assertIn("sales | real | 1 |", text)
        self.assertIn("Did you mean shops", self.c.error("profile_table", {"table": "shop"}))

    def test_run_query(self):
        text = self.c.text("query_data", {"sql": "SELECT city, SUM(sales) total FROM shops GROUP BY city ORDER BY city"})
        self.assertIn("2 rows", text)
        self.assertIn("Oslo | 2500.5", text)
        paged = self.c.text("query_data", {"sql": "SELECT * FROM shops", "limit": 1})
        self.assertIn("Showing rows 1-1 of 4", paged)
        self.assertIn("offset=1", paged)
        self.assertIn("Only reading", self.c.error("query_data", {"sql": "DELETE FROM shops"}))
        self.assertEqual(self.c.text("query_data", {"sql": "SELECT COUNT(*) FROM shops"}).splitlines()[-1], "4")

    def test_make_pivot(self):
        text = self.c.text("make_pivot", {"table": "shops", "rows": ["city"], "columns": "month", "value": "sales",
                                          "save_as": "pivot1"})
        self.assertIn("city | 2024-01 | 2024-02 | total", text)
        self.assertIn("Oslo | 1200.5 | 1300 | 2500.5", text)
        self.assertIn("Saved as table pivot1", text)
        self.assertIn("pivot1", self.ws.table_names())
        self.assertIn("already a table", self.c.error("make_pivot", {"table": "shops", "rows": ["city"], "save_as": "pivot1"}))
        self.assertIn("no column 'town'", self.c.error("make_pivot", {"table": "shops", "rows": ["town"]}))

    def test_clean_table(self):
        text = self.c.text("clean_table", {"table": "shops", "operations": [
            {"op": "fill_nulls", "column": "sales", "value": "0"}, {"op": "rename", "column": "share", "to": "pct"}]})
        self.assertIn("Cleaned into table shops_clean (4 rows)", text)
        self.assertIn("pct real", text)
        self.assertIn("must be one of", self.c.error("clean_table", {"table": "shops", "operations": [{"op": "explode"}]}))

    def test_create_chart(self):
        result = self.c.call("create_chart", {"kind": "bar", "table": "shops", "x": "city", "y": ["sales"]})
        text = result["content"][0]["text"]
        self.assertIn("Chart saved:", text)
        path = text.split("Chart saved: ", 1)[1].splitlines()[0]
        ET.parse(path)
        self.assertIn("'kind' must be one of", self.c.error("create_chart", {"kind": "radar", "table": "shops"}))

    def test_export_table(self):
        text = self.c.text("export_table", {"table": "shops", "format": "csv"})
        self.assertIn("Exported 4 rows × 4 columns", text)
        self.assertIn("Give 'table' or 'sql'", self.c.error("export_table", {}))

    def test_forget_table(self):
        text = self.c.text("forget_table", {"tables": ["shops"]})
        self.assertIn("Removed shops", text)
        self.assertIn("workspace is empty", self.c.error("forget_table", {"tables": ["shops"]}))
        self.assertTrue(self.path.exists())


class Page(Base):
    def wait(self, job_id):
        for _ in range(100):
            job = self.c.get(f"api/_kit/jobs/{job_id}")
            if job["state"] in ("done", "failed", "cancelled"):
                return job
            time.sleep(0.05)
        self.fail("job did not finish")

    def test_upload_browse_and_query(self):
        got = self.c.post("api/upload", body=CSV.encode("utf-8"), name="My Shops.csv")
        job = self.wait(got["job"])
        self.assertEqual(job["state"], "done", job.get("text"))
        tables = self.c.get("api/tables")["tables"]
        self.assertEqual(tables[0]["name"], "my_shops")
        page = self.c.get("api/rows", table="my_shops", sort="sales", desc="1", limit="2")
        self.assertEqual(page["total"], 4)
        self.assertEqual([r[2] for r in page["rows"]], [1300, 1200.5])
        prof = self.c.get("api/profile", table="my_shops")
        self.assertEqual(len(prof["columns"]), 4)
        q = self.c.post("api/query", {"sql": "SELECT city FROM my_shops", "limit": 2})
        self.assertEqual(q["total"], 4)
        chart = self.c.post("api/chart", {"kind": "pie", "sql": "SELECT city, SUM(sales) FROM my_shops GROUP BY 1"})
        svg = self.c.get("api/charts/" + chart["name"])
        ET.fromstring(svg)
        sql = "SELECT city, SUM(sales) s FROM my_shops GROUP BY 1"
        self.c.post("api/query", {"sql": sql, "table": "my_shops"})
        drawn = self.c.post("api/chart", {"kind": "bar", "sql": sql, "x": "city", "y": ["s"]})
        last = self.c.get("api/last")
        self.assertEqual((last["table"], last["sql"], last["chart"]["name"]), ("my_shops", sql, drawn["name"]))
        with self.assertRaises(AssertionError):
            self.c.get("api/charts/..%5Cmodule.json")
        with self.assertRaises(AssertionError):
            self.c.post("api/query", {"sql": "DROP TABLE my_shops"})
        exp = self.c.post("api/export", {"table": "my_shops", "format": "xlsx"})
        self.assertEqual(self.wait(exp["job"])["state"], "done")
        self.assertEqual(self.c.post("api/forget", {"table": "my_shops"})["removed"], ["my_shops"])

    def test_load_by_path(self):
        p = self.write("x.csv", "a,b\n1,2\n")
        job = self.wait(self.c.post("api/load", {"path": str(p)})["job"])
        self.assertEqual(job["state"], "done")
        with self.assertRaises(AssertionError):
            self.c.post("api/load", {"path": str(self.tmp / "nope.csv")})

    def test_page_is_served(self):
        with live(self.app) as url:
            conn = http.client.HTTPConnection(url[7:], timeout=5)
            for path in ("/ui/", "/ui/static/app.js", "/ui/static/app.css", "/ui/kit/kit.js"):
                conn.request("GET", path, headers={"Authorization": "Bearer " + KEY})
                r = conn.getresponse()
                body = r.read().decode("utf-8")
                self.assertEqual(r.status, 200, path)
            conn.request("GET", "/ui/", headers={"Authorization": "Bearer " + KEY})
            r = conn.getresponse()
            page = r.read().decode("utf-8")
            self.assertIn("Data Desk", page)
            self.assertIn('href="static/app.css"', page)
            conn.request("GET", "/ui/api/tables")
            r = conn.getresponse()
            r.read()
            self.assertEqual(r.status, 401)
            conn.request("GET", "/health")
            r = conn.getresponse()
            self.assertEqual(json.loads(r.read())["module"], "data-desk")
            conn.close()
        self.assertTrue(body)
