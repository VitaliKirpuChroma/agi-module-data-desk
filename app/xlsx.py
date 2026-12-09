"""Reading .xlsx workbooks with zipfile and XML only: the sheets, shared strings, cell styles (to tell dates from numbers, from the serial and its number format), the 1904 date system, merged cells, and rows streamed one at a time."""

import re
import zipfile
import posixpath
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from . import values as V

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
DATE_IDS = set(range(14, 23)) | set(range(27, 37)) | {45, 46, 47} | set(range(50, 59))
_REF = re.compile(r"^([A-Z]+)(\d+)$")


def col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def col_letters(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def split_ref(ref: str) -> Tuple[int, int]:
    m = _REF.match(ref.upper().replace("$", ""))
    if not m:
        raise ValueError(f"bad cell reference {ref}")
    return int(m.group(2)) - 1, col_index(m.group(1))


def is_date_format(code: str) -> bool:
    s = re.sub(r'"[^"]*"', "", code or "")
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(r"\\.", "", s).lower()
    if s.strip() in ("general", "@", ""):
        return False
    return bool(re.search(r"[dmyhs]", s))


def _tag(el) -> str:
    return el.tag.rsplit("}", 1)[-1]


def _text_of(el) -> str:
    return "".join(t.text or "" for t in el.iter() if _tag(t) == "t")


class Workbook:
    def __init__(self, path):
        self.path = path
        try:
            self.zip = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise ValueError("this is not an .xlsx workbook (it is not a zip file); save it as .xlsx or .csv") from None
        names = set(self.zip.namelist())
        if "xl/workbook.xml" not in names:
            raise ValueError("this zip has no xl/workbook.xml: it is not an Excel workbook")
        wb = ET.fromstring(self.zip.read("xl/workbook.xml"))
        self.date1904 = False
        for el in wb.iter():
            if _tag(el) == "workbookPr":
                self.date1904 = str(el.get("date1904", "")).lower() in ("1", "true")
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            for rel in ET.fromstring(self.zip.read("xl/_rels/workbook.xml.rels")):
                target = rel.get("Target", "")
                target = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
                rels[rel.get("Id")] = target
        self.sheets: List[Tuple[str, str]] = []
        for el in wb.iter():
            if _tag(el) == "sheet":
                rid = el.get(f"{{{NS_REL}}}id")
                target = rels.get(rid) or f"xl/worksheets/sheet{len(self.sheets) + 1}.xml"
                if target in names:
                    self.sheets.append((el.get("name") or f"Sheet{len(self.sheets) + 1}", target))
        self.strings = self._shared(names)
        self.date_styles = self._styles(names)

    def close(self) -> None:
        self.zip.close()

    def _shared(self, names: Set[str]) -> List[str]:
        if "xl/sharedStrings.xml" not in names:
            return []
        out = []
        with self.zip.open("xl/sharedStrings.xml") as f:
            for _, el in ET.iterparse(f):
                if _tag(el) == "si":
                    out.append(_text_of(el))
                    el.clear()
        return out

    def _styles(self, names: Set[str]) -> Set[int]:
        if "xl/styles.xml" not in names:
            return set()
        root = ET.fromstring(self.zip.read("xl/styles.xml"))
        custom: Dict[int, str] = {}
        dates: Set[int] = set()
        for el in root.iter():
            if _tag(el) == "numFmt":
                try:
                    custom[int(el.get("numFmtId", "0"))] = el.get("formatCode", "")
                except ValueError:
                    pass
        for el in root:
            if _tag(el) == "cellXfs":
                for i, xf in enumerate(x for x in el if _tag(x) == "xf"):
                    try:
                        fid = int(xf.get("numFmtId", "0"))
                    except ValueError:
                        continue
                    if fid in DATE_IDS or (fid in custom and is_date_format(custom[fid])):
                        dates.add(i)
        return dates

    def find(self, name: str) -> Tuple[str, str]:
        for sheet in self.sheets:
            if sheet[0] == name:
                return sheet
        for sheet in self.sheets:
            if sheet[0].lower() == str(name).strip().lower():
                return sheet
        raise ValueError(f"the workbook has no sheet '{name}'; its sheets: {', '.join(s for s, _ in self.sheets)}")

    def size(self, target: str) -> int:
        return self.zip.getinfo(target).file_size

    def cell_value(self, c) -> Any:
        t = c.get("t", "n")
        v = None
        inline = None
        for kid in c:
            tag = _tag(kid)
            if tag == "v":
                v = kid.text
            elif tag == "is":
                inline = _text_of(kid)
        if t == "inlineStr":
            return inline
        if v is None:
            return None
        if t == "s":
            try:
                return self.strings[int(v)]
            except (ValueError, IndexError):
                return None
        if t in ("str", "d"):
            return v
        if t == "b":
            return v.strip() == "1"
        if t == "e":
            return None
        try:
            num = float(v)
        except ValueError:
            return v
        try:
            style = int(c.get("s", "0"))
        except ValueError:
            style = 0
        if style in self.date_styles:
            if 0 <= num < 1:
                when = V.excel_serial(num, False)
                return when.strftime("%H:%M:%S")
            when = V.excel_serial(num, self.date1904)
            return V.iso_date(when) if when.hour == when.minute == when.second == 0 else V.iso_datetime(when)
        return int(num) if num.is_integer() and abs(num) < 2 ** 53 else num

    def rows(self, target: str, progress=None,
             merges: Optional[List[Tuple[int, int, int, int]]] = None) -> Iterator[Tuple[int, List[Any]]]:
        total = self.size(target)
        counter = 0
        with self.zip.open(target) as f:
            for _, el in ET.iterparse(f):
                tag = _tag(el)
                if tag == "row":
                    try:
                        rnum = int(el.get("r")) - 1 if el.get("r") else counter
                    except ValueError:
                        rnum = counter
                    counter = rnum + 1
                    out: List[Any] = []
                    nxt = 0
                    for c in el:
                        if _tag(c) != "c":
                            continue
                        ref = c.get("r")
                        idx = split_ref(ref)[1] if ref else nxt
                        nxt = idx + 1
                        value = self.cell_value(c)
                        if value is None:
                            continue
                        while len(out) < idx:
                            out.append(None)
                        out.append(value)
                    el.clear()
                    if progress is not None:
                        progress(f.tell() if hasattr(f, "tell") else 0, total)
                    yield rnum, out
                elif tag == "mergeCell" and merges is not None:
                    ref = el.get("ref", "")
                    if ":" in ref:
                        a, b = ref.split(":", 1)
                        try:
                            (r1, c1), (r2, c2) = split_ref(a), split_ref(b)
                            merges.append((r1, c1, r2, c2))
                        except ValueError:
                            pass
