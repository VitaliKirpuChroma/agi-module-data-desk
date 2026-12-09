"""Test fixtures written on the fly: CSV in several dialects, a multi-sheet XLSX built with zipfile (shared and inline strings, date styles, a merged two-row header, a title row), JSON, NDJSON and a SQLite file."""

import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import main
from kit import RecordingAgi
from kit.testing import Client, config

HERE = Path(__file__).resolve().parent.parent
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmp_dir.name)
        self.agi = RecordingAgi()
        self.app = main.build(config(self.tmp, HERE), self.agi)
        self.desk = self.app.desk
        self.ws = self.desk.ws
        self.c = Client(self.app)

    def tearDown(self):
        self.ws.close()
        self.tmp_dir.cleanup()

    def write(self, name: str, text: str, encoding: str = "utf-8") -> Path:
        path = self.tmp / name
        path.write_bytes(text.encode(encoding))
        return path

    def rows(self, sql: str):
        with self.ws.reader() as conn:
            return conn.execute(sql).fetchall()


def cell_xml(ref: str, value, strings: list, style: int = 0) -> str:
    if value is None:
        return ""
    if isinstance(value, tuple) and value[0] == "inline":
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(value[1])}</t></is></c>'
    if isinstance(value, bool):
        return f'<c r="{ref}" t="b"><v>{int(value)}</v></c>'
    if isinstance(value, (int, float)):
        s = f' s="{style}"' if style else ""
        return f'<c r="{ref}"{s}><v>{value}</v></c>'
    if value not in strings:
        strings.append(value)
    return f'<c r="{ref}" t="s"><v>{strings.index(value)}</v></c>'


def build_xlsx(path: Path, sheets, date1904: bool = False) -> Path:
    strings: list = []
    parts = {}
    for i, (name, rows, merges, styles) in enumerate(sheets, 1):
        body = []
        for r, row in enumerate(rows, 1):
            cells = "".join(cell_xml(f"{chr(65 + c)}{r}", v, strings, (styles or {}).get(c, 0)) for c, v in enumerate(row))
            body.append(f'<row r="{r}">{cells}</row>')
        merge = ""
        if merges:
            merge = f'<mergeCells count="{len(merges)}">' + "".join(f'<mergeCell ref="{m}"/>' for m in merges) + "</mergeCells>"
        parts[f"xl/worksheets/sheet{i}.xml"] = f'<?xml version="1.0"?><worksheet xmlns="{NS}"><sheetData>{"".join(body)}</sheetData>{merge}</worksheet>'
    sst = "".join(f"<si><t>{escape(s)}</t></si>" for s in strings[:-1])
    if strings:
        last = strings[-1]
        sst += f"<si><r><t>{escape(last[:2])}</t></r><r><t>{escape(last[2:])}</t></r></si>"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        sheets_xml = "".join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>' for i, (n, *_r) in enumerate(sheets, 1))
        pr = '<workbookPr date1904="1"/>' if date1904 else ""
        z.writestr("xl/workbook.xml", f'<?xml version="1.0"?><workbook xmlns="{NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">{pr}<sheets>{sheets_xml}</sheets></workbook>')
        rels = "".join(f'<Relationship Id="rId{i}" Type="worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
        z.writestr("xl/_rels/workbook.xml.rels", f'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>')
        z.writestr("xl/sharedStrings.xml", f'<?xml version="1.0"?><sst xmlns="{NS}">{sst}</sst>')
        z.writestr("xl/styles.xml", f'<?xml version="1.0"?><styleSheet xmlns="{NS}"><numFmts count="1"><numFmt numFmtId="170" formatCode="dd/mm/yyyy;@"/></numFmts>'
                   '<cellXfs count="4"><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="170"/><xf numFmtId="4"/></cellXfs></styleSheet>')
        for name, text in parts.items():
            z.writestr(name, text)
    return path


def sample_xlsx(path: Path) -> Path:
    sales = [
        ["Region", "Sales", None, "When"],
        [None, "Q1", "Q2", None],
        ["North", 100, 120.5, 45292],
        ["South", 80, 95, 45323],
        [("inline", "East"), 60, None, 45352],
    ]
    people = [
        ["Staff list 2024"],
        [],
        ["Name", "Active", "Started", "Score"],
        ["Ann", True, 44927, 3.5],
        ["Bob", False, 45000.5, 4],
        ["Cy", True, 45001, 2.25],
    ]
    return build_xlsx(path, [
        ("Sales", sales, ["B1:C1", "A1:A2", "D1:D2"], {3: 1}),
        ("People", people, ["A1:D1"], {2: 2}),
    ])


def sample_sqlite(path: Path) -> Path:
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, price REAL)")
    db.executemany("INSERT INTO items VALUES (?,?,?)", [(1, "pen", 1.5), (2, "ink", 7.25), (3, "pad", 3.0)])
    db.execute("CREATE TABLE \"order lines\" (item INTEGER, qty INTEGER)")
    db.executemany("INSERT INTO \"order lines\" VALUES (?,?)", [(1, 2), (2, 1)])
    db.commit()
    db.close()
    return path


def sample_json(path: Path) -> Path:
    data = {"meta": {"v": 1}, "records": [
        {"id": 1, "user": {"name": "Ann", "address": {"city": "Oslo"}}, "tags": ["a", "b"], "paid": True, "amount": 10.5},
        {"id": 2, "user": {"name": "Bob", "address": {"city": "Rome"}}, "tags": [], "paid": False, "amount": 3},
        {"id": 3, "user": {"name": "Cy"}, "paid": True, "amount": None, "extra": "late key"},
    ]}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path
