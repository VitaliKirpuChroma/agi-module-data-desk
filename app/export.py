"""Writing results to files with the standard library only: CSV (UTF-8 with a BOM so Excel opens it right), JSON, and XLSX built with zipfile (a bold frozen header with filters, real dates, sensible column widths), streamed row by row."""

import csv
import datetime as dt
import json
import re
import zipfile
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional, Sequence
from xml.sax.saxutils import escape

from . import values as V
from .xlsx import col_letters

MAX_XLSX_ROWS = 1_048_575
_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>"""
RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>"""
WB_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>"""
STYLES = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="{NS}"><numFmts count="2"><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/><numFmt numFmtId="165" formatCode="yyyy-mm-dd hh:mm:ss"/></numFmts><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="4"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/><xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>"""

Check = Callable[[int], None]


def free_path(folder: Path, stem: str, ext: str) -> Path:
    path = folder / f"{stem}.{ext}"
    n = 2
    while path.exists():
        path = folder / f"{stem}-{n}.{ext}"
        n += 1
    return path


def write_csv(path: Path, columns: Sequence[str], rows: Iterable[Sequence[Any]], delimiter: str = ",",
              check: Optional[Check] = None) -> int:
    n = 0
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=delimiter)
        w.writerow(columns)
        for row in rows:
            w.writerow(["" if v is None else v for v in row])
            n += 1
            if check is not None and n % 5000 == 0:
                check(n)
    return n


def write_json(path: Path, columns: Sequence[str], rows: Iterable[Sequence[Any]], check: Optional[Check] = None) -> int:
    n = 0
    with open(path, "w", encoding="utf-8") as f:
        f.write("[")
        for row in rows:
            f.write(("," if n else "") + "\n  " + json.dumps(dict(zip(columns, row)), ensure_ascii=False, default=str))
            n += 1
            if check is not None and n % 5000 == 0:
                check(n)
        f.write("\n]\n" if n else "]\n")
    return n


def _serial(when: dt.datetime) -> float:
    delta = when - dt.datetime(1899, 12, 30)
    return delta.days + delta.seconds / 86400


def _cell(ref: str, value: Any, kind: str) -> str:
    if value is None:
        return ""
    if isinstance(value, bool) or (kind == "boolean" and value in (0, 1)):
        return f'<c r="{ref}" t="b"><v>{1 if value else 0}</v></c>'
    if isinstance(value, (int, float)):
        return f'<c r="{ref}"><v>{value!r}</v></c>'
    if isinstance(value, bytes):
        value = f"<{len(value)} bytes>"
    if kind in ("date", "datetime") and isinstance(value, str):
        when = V.parse_iso(value)
        if when is not None and when.year >= 1900:
            style = 2 if kind == "datetime" else 1
            return f'<c r="{ref}" s="{style}"><v>{_serial(when)!r}</v></c>'
    text = _BAD_XML.sub("", str(value))[:32767]
    return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'


def write_xlsx(path: Path, columns: Sequence[str], rows: Iterable[Sequence[Any]], kinds: Optional[Sequence[str]] = None,
               sheet: str = "Data", check: Optional[Check] = None, widths_from: Optional[List[Sequence[Any]]] = None) -> int:
    kinds = list(kinds or ["text"] * len(columns))
    sheet = re.sub(r"[\[\]:*?/\\]", "_", sheet)[:31] or "Data"
    last = col_letters(max(0, len(columns) - 1))
    widths = [min(60, max(8, len(str(c)) + 2)) for c in columns]
    for r in widths_from or []:
        for i, v in enumerate(r[: len(widths)]):
            widths[i] = min(60, max(widths[i], len(str(v if v is not None else "")) + 2))
    n = 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("docProps/core.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<cp:coreProperties '
                   'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                   'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Data Desk</dc:creator></cp:coreProperties>')
        z.writestr("xl/workbook.xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<workbook xmlns="{NS}" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   f'<sheet name="{escape(sheet)}" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", WB_RELS)
        z.writestr("xl/styles.xml", STYLES)
        with z.open("xl/worksheets/sheet1.xml", "w") as f:
            def put(text: str) -> None:
                f.write(text.encode("utf-8"))
            put(f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="{NS}">')
            put('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
                'state="frozen"/></sheetView></sheetViews><cols>')
            put("".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths)))
            put("</cols><sheetData>")
            put('<row r="1">' + "".join(
                f'<c r="{col_letters(i)}1" t="inlineStr" s="3"><is><t>{escape(_BAD_XML.sub("", str(c)))}</t></is></c>'
                for i, c in enumerate(columns)) + "</row>")
            for row in rows:
                n += 1
                if n > MAX_XLSX_ROWS:
                    raise ValueError(f"more than {MAX_XLSX_ROWS:,} rows do not fit in one Excel sheet; export as CSV")
                r = n + 1
                put(f'<row r="{r}">' + "".join(_cell(f"{col_letters(i)}{r}", v, kinds[i] if i < len(kinds) else "text")
                                               for i, v in enumerate(row)) + "</row>")
                if check is not None and n % 5000 == 0:
                    check(n)
            put("</sheetData>")
            put(f'<autoFilter ref="A1:{last}{n + 1}"/></worksheet>')
    return n
