"""Every loader with fixtures: CSV dialects and encodings, a multi-sheet XLSX, JSON, NDJSON, SQLite, folders, naming and stopping."""

from kit import Context, Cancelled
from app.loader import Options

from tests.fixtures import Base, sample_json, sample_sqlite, sample_xlsx


class Csv(Base):
    def load(self, path, **opts):
        return self.desk.load(path, Context(), **opts)

    def test_comma_decimals_semicolons_and_dates(self):
        p = self.write("Sales Q1.csv", "Datum;Kunde;Betrag;Anteil\n05.01.2024;Müller;1.234,50 €;12%\n"
                                       "13.01.2024;Schmidt;99,5;8,5%\n20.01.2024;Weber;n/a;1%\n")
        [t] = self.load(p)
        self.assertEqual(t.table, "sales_q1")
        types = {c["name"]: c["type"] for c in t.columns}
        self.assertEqual(types, {"datum": "date", "kunde": "text", "betrag": "real", "anteil": "real"})
        rows = self.rows("SELECT datum, kunde, betrag, anteil FROM sales_q1 ORDER BY datum")
        self.assertEqual(rows[0], ("2024-01-05", "Müller", 1234.5, 0.12))
        self.assertEqual(rows[1][3], 0.085)
        self.assertIsNone(rows[2][2])
        self.assertEqual(self.agi.types(), ["dataset_loaded"])
        self.assertEqual(self.agi.events[0]["key"], "sales_q1")

    def test_mixed_types_and_bad_dates_are_counted(self):
        lines = ["id,when,amount"] + [f"{i},2024-01-{i:02d},{i * 10}" for i in range(1, 29)]
        lines += ["29,not a date,oops", "30,2024-02-30,300"]
        [t] = self.load(self.write("m.csv", "\n".join(lines)))
        cols = {c["name"]: c for c in t.columns}
        self.assertEqual(cols["amount"]["type"], "integer")
        self.assertEqual(cols["amount"]["failures"], 1)
        self.assertEqual(cols["when"]["type"], "date")
        self.assertEqual(cols["when"]["failures"], 2)
        self.assertIn("not a date", cols["when"]["examples"])
        self.assertEqual(self.rows("SELECT amount, typeof(amount) FROM m WHERE id = 29")[0], ("oops", "text"))

    def test_tsv_cp1252_and_no_header(self):
        p = self.write("t.tsv", "1\tcafé\t2,5\n2\tthé\t3\n3\tbière\t4\n", "cp1252")
        [t] = self.load(p)
        self.assertEqual([c["name"] for c in t.columns], ["column_1", "column_2", "column_3"])
        self.assertEqual(self.rows("SELECT column_2 FROM t ORDER BY column_1")[0][0], "café")

    def test_header_forced_and_bom_and_quotes(self):
        p = self.write("q.csv", '﻿name,"note, with comma"\n"Ann","said ""hi"""\n"Bob",x\n')
        [t] = self.load(p, header="yes")
        self.assertEqual([c["name"] for c in t.columns], ["name", "note_with_comma"])
        self.assertEqual(self.rows("SELECT note_with_comma FROM q WHERE name='Ann'")[0][0], 'said "hi"')

    def test_large_file_streams_with_progress(self):
        lines = ["k,v"] + [f"{i},{i * 0.5}" for i in range(60000)]
        p = self.write("big.csv", "\n".join(lines))
        seen = []
        ctx = Context(lambda d, t, m: seen.append((d, t, m)))
        [t] = self.desk.load(p, ctx)
        self.assertEqual(t.rows, 60000)
        self.assertEqual(self.rows("SELECT SUM(v) FROM big")[0][0], sum(i * 0.5 for i in range(60000)))
        self.assertTrue(any("reading" in m for _, _, m in seen))
        self.assertEqual(seen[-1][0], 100)

    def test_stopping_leaves_nothing(self):
        p = self.write("stop.csv", "\n".join(["a,b"] + [f"{i},{i}" for i in range(20000)]))
        ctx = Context()
        ctx.cancel()
        with self.assertRaises(Cancelled):
            self.desk.load(p, ctx)
        self.assertEqual(self.ws.table_names(), [])

    def test_names_are_safe_and_unique(self):
        p = self.write("2024 Report (final).csv", "A b,A-b,,x\n1,2,,3\n")
        [a] = self.load(p)
        [b] = self.load(p)
        self.assertEqual(a.table, "t_2024_report_final")
        self.assertEqual(b.table, "t_2024_report_final_2")
        self.assertEqual([c["name"] for c in a.columns], ["a_b", "a_b_2", "x"])
        [c] = self.load(p, replace=True)
        self.assertEqual(c.table, "t_2024_report_final")

    def test_missing_file(self):
        with self.assertRaises(Exception) as e:
            self.load(self.tmp / "nope.csv")
        self.assertIn("no file or folder", str(e.exception))


class Xlsx(Base):
    def test_all_sheets_merged_header_title_rows_and_dates(self):
        p = sample_xlsx(self.tmp / "book.xlsx")
        got = {t.table: t for t in self.desk.load(p, Context())}
        self.assertEqual(set(got), {"book_sales", "book_people"})
        sales = got["book_sales"]
        self.assertEqual([c["name"] for c in sales.columns], ["region", "sales_q1", "sales_q2", "when"])
        self.assertIn("2 header rows combined into column names", sales.notes)
        self.assertEqual(self.rows("SELECT region, sales_q1, sales_q2, \"when\" FROM book_sales")[0],
                         ("North", 100, 120.5, "2024-01-01"))
        self.assertEqual(self.rows("SELECT region FROM book_sales")[2][0], "East")
        people = got["book_people"]
        self.assertEqual([c["name"] for c in people.columns], ["name", "active", "started", "score"])
        self.assertTrue(any("title rows" in n for n in people.notes))
        types = {c["name"]: c["type"] for c in people.columns}
        self.assertEqual(types, {"name": "text", "active": "boolean", "started": "datetime", "score": "real"})
        self.assertEqual(self.rows("SELECT active, started FROM book_people WHERE name='Bob'")[0],
                         (0, "2023-03-15 12:00:00"))

    def test_one_sheet(self):
        p = sample_xlsx(self.tmp / "book.xlsx")
        [t] = self.desk.load(p, Context(), sheet="People")
        self.assertEqual(t.table, "book")
        self.assertEqual(t.rows, 3)

    def test_not_a_workbook(self):
        p = self.write("fake.xlsx", "not a zip")
        with self.assertRaises(Exception) as e:
            self.desk.load(p, Context())
        self.assertIn("not an .xlsx", str(e.exception))


class JsonAndNdjson(Base):
    def test_nested_json_is_flattened(self):
        [t] = self.desk.load(sample_json(self.tmp / "people.json"), Context())
        names = [c["name"] for c in t.columns]
        self.assertEqual(names, ["id", "user.name", "user.address.city", "tags", "paid", "amount", "extra"])
        rows = self.rows('SELECT "user.name", "user.address.city", tags, paid, extra FROM people ORDER BY id')
        self.assertEqual(rows[0], ("Ann", "Oslo", '["a", "b"]', 1, None))
        self.assertEqual(rows[2], ("Cy", None, None, 1, "late key"))
        self.assertIn("records from its 'records' list", t.notes)

    def test_ndjson_with_a_bad_line(self):
        text = '{"a": 1, "b": {"c": "x"}}\n\nnot json\n{"a": 2, "d": 1.5}\n'
        [t] = self.desk.load(self.write("ev.ndjson", text), Context())
        self.assertEqual([c["name"] for c in t.columns], ["a", "b.c", "d"])
        self.assertEqual(t.rows, 2)
        self.assertTrue(any("1 lines were not JSON" in n for n in t.notes))

    def test_bad_json(self):
        with self.assertRaises(Exception) as e:
            self.desk.load(self.write("bad.json", "{oops"), Context())
        self.assertIn("not valid JSON", str(e.exception))


class SqliteAndFolders(Base):
    def test_sqlite_tables_are_copied(self):
        got = self.desk.load(sample_sqlite(self.tmp / "shop.sqlite"), Context())
        self.assertEqual(sorted(t.table for t in got), ["items", "order_lines"])
        self.assertEqual(self.rows("SELECT SUM(price) FROM items")[0][0], 11.75)
        self.assertEqual(self.ws.columns("items")[2]["type"], "real")

    def test_folder_loads_every_data_file(self):
        folder = self.tmp / "in"
        folder.mkdir()
        (folder / "a.csv").write_text("x\n1\n2\n", encoding="utf-8")
        (folder / "b.ndjson").write_text('{"y": 1}\n', encoding="utf-8")
        (folder / "notes.md").write_text("skip me", encoding="utf-8")
        got = self.desk.loader.load_path(folder, Options(), Context())
        self.assertEqual(sorted(t.table for t in got), ["a", "b"])
