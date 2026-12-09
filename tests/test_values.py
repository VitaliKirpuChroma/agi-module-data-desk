"""Reading people's numbers, dates and booleans, and deciding a column's type."""

import unittest

from app import infer, values as V


class Numbers(unittest.TestCase):
    def test_dot_convention(self):
        self.assertEqual(V.number_value("1,234.56"), 1234.56)
        self.assertEqual(V.number_value("$1,234"), 1234)
        self.assertEqual(V.number_value("-12"), -12)
        self.assertEqual(V.number_value("(50.5)"), -50.5)
        self.assertEqual(V.number_value("1.5e3"), 1500.0)
        self.assertAlmostEqual(V.number_value("12.5%"), 0.125)
        self.assertEqual(V.number_value("USD 99"), 99)

    def test_comma_convention(self):
        self.assertEqual(V.number_value("1.234,56", "comma"), 1234.56)
        self.assertEqual(V.number_value("99,5 €", "comma"), 99.5)
        self.assertEqual(V.number_value("1 234,5", "comma"), 1234.5)
        self.assertAlmostEqual(V.number_value("1,5%", "comma"), 0.015)
        self.assertIsNone(V.number_value("1.5", "comma"))

    def test_not_numbers(self):
        for text in ("abc", "", "007", "1,2,3", "12 apples", "--"):
            self.assertIsNone(V.number_value(text), text)

    def test_detect_decimal(self):
        self.assertEqual(V.detect_decimal(["1,5", "2,25", "10"]), "comma")
        self.assertEqual(V.detect_decimal(["1.5", "2.25", "10"]), "dot")
        self.assertEqual(V.detect_decimal(["1.234,50", "99,5"]), "comma")
        self.assertEqual(V.detect_decimal(["10", "20"], hint="comma"), "comma")


class Dates(unittest.TestCase):
    def test_formats(self):
        fmt, ok, _ = V.detect_date_format(["05.01.2024", "13.02.2024"])
        self.assertEqual(fmt, "%d.%m.%Y")
        self.assertEqual(V.iso_date(V.parse_date("13.02.2024", fmt)), "2024-02-13")
        fmt, _, _ = V.detect_date_format(["03/25/2024", "12/01/2024"])
        self.assertEqual(fmt, "%m/%d/%Y")
        fmt, _, has_time = V.detect_date_format(["2024-01-05 10:30:00", "2024-02-01T08:00:00Z"])
        self.assertEqual(fmt, "iso")
        self.assertTrue(has_time)
        fmt, _, _ = V.detect_date_format(["Jan 5, 2024", "Feb 11, 2024"])
        self.assertEqual(fmt, "%b %d %Y")

    def test_ambiguous_order_follows_setting(self):
        self.assertEqual(V.detect_date_format(["01/02/2024", "03/04/2024"])[0], "%d/%m/%Y")
        self.assertEqual(V.detect_date_format(["01/02/2024", "03/04/2024"], "month-first")[0], "%m/%d/%Y")

    def test_excel_serial(self):
        self.assertEqual(V.iso_date(V.excel_serial(45292)), "2024-01-01")
        self.assertEqual(V.iso_datetime(V.excel_serial(45000.5)), "2023-03-15 12:00:00")
        self.assertEqual(V.iso_date(V.excel_serial(0, True)), "1904-01-01")


class Inference(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(infer.decide(["1", "2", "3"]).kind, "integer")
        self.assertEqual(infer.decide(["1,5", "2", "3,25"], hint="comma").kind, "real")
        self.assertEqual(infer.decide(["yes", "no", "Yes"]).kind, "boolean")
        self.assertEqual(infer.decide(["2024-01-01", "2024-02-03"]).kind, "date")
        self.assertEqual(infer.decide(["2024-01-01 10:00", "2024-02-03 11:30"]).kind, "datetime")
        self.assertEqual(infer.decide(["a", "b", "1"]).kind, "text")
        self.assertEqual(infer.decide(["007", "012", "100"]).kind, "text")
        self.assertEqual(infer.decide([None, "", "NA"]).kind, "text")

    def test_mixed_keeps_text_and_counts(self):
        sample = [str(i) for i in range(30)] + ["oops"]
        col = infer.decide(sample)
        self.assertEqual(col.kind, "integer")
        got = [infer.convert(v, col) for v in sample]
        self.assertEqual(got[-1], "oops")
        self.assertEqual(got[3], 3)
        self.assertEqual(col.failures, 1)
        self.assertEqual(col.examples, ["oops"])

    def test_bad_dates_are_kept(self):
        sample = [f"{d:02d}.03.2024" for d in range(1, 25)] + ["31.02.2024"]
        col = infer.decide(sample)
        self.assertEqual(col.kind, "date")
        self.assertEqual(infer.convert("31.02.2024", col), "31.02.2024")
        self.assertEqual(infer.convert("05.03.2024", col), "2024-03-05")
        self.assertEqual(col.failures, 1)


if __name__ == "__main__":
    unittest.main()
