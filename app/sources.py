"""Sources: each file kind (CSV/TSV, an XLSX sheet, JSON, NDJSON) read as a stream of rows, with what the reader learned on the way (encoding, delimiter, merged cells, column names of nested records flattened with dots)."""

import codecs
import csv
import io
import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .xlsx import Workbook

Progress = Callable[[float, float], None]
TEXT_KINDS = {".csv": "csv", ".tsv": "csv", ".tab": "csv", ".txt": "csv"}
KINDS = {**TEXT_KINDS, ".xlsx": "xlsx", ".xlsm": "xlsx", ".json": "json", ".ndjson": "ndjson",
         ".jsonl": "ndjson", ".sqlite": "sqlite", ".sqlite3": "sqlite", ".db": "sqlite"}
csv.field_size_limit(1 << 28)


def kind_of(path: Path) -> Optional[str]:
    kind = KINDS.get(path.suffix.lower())
    if kind is None and path.is_file():
        with open(path, "rb") as f:
            head = f.read(16)
        if head.startswith(b"SQLite format 3"):
            return "sqlite"
    return kind


class Source:
    kind = ""
    named = False

    def __init__(self, path: Path, label: str, base: str):
        self.path = Path(path)
        self.label = label
        self.base = base
        self.names: List[str] = []
        self.merges: List[Tuple[int, int, int, int]] = []
        self.notes: List[str] = []
        self.decimal_hint = "dot"

    def rows(self, progress: Progress) -> Iterator[Tuple[int, List[Any]]]:
        raise NotImplementedError


def detect_encoding(head: bytes) -> str:
    if head.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if head.startswith(codecs.BOM_UTF16_LE) or head.startswith(codecs.BOM_UTF16_BE):
        return "utf-16"
    try:
        codecs.getincrementaldecoder("utf-8")().decode(head, final=False)
        return "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        head.decode("cp1252")
        return "cp1252"
    except UnicodeDecodeError:
        return "latin-1"


def detect_delimiter(sample: str, ext: str = "") -> str:
    if ext in (".tsv", ".tab"):
        return "\t"
    lines = [l for l in sample.splitlines()[:60] if l.strip()]
    if len(lines) > 1:
        lines = lines[:-1]
    best, best_score = ",", -1.0
    for delim in (",", ";", "\t", "|"):
        try:
            rows = list(csv.reader(lines, delimiter=delim))
        except csv.Error:
            continue
        lens = [len(r) for r in rows if r]
        if not lens:
            continue
        mode = max(set(lens), key=lens.count)
        if mode < 2:
            continue
        score = lens.count(mode) / len(lens) + min(mode, 50) / 1000.0
        if score > best_score:
            best, best_score = delim, score
    return best


class CsvSource(Source):
    kind = "csv"

    def __init__(self, path: Path, label: str, base: str, delimiter: str = "", encoding: str = ""):
        super().__init__(path, label, base)
        with open(path, "rb") as f:
            head = f.read(1 << 20)
        self.encoding = encoding or detect_encoding(head)
        try:
            sample = codecs.getincrementaldecoder(self.encoding)(errors="replace").decode(head[:1 << 16], final=False)
        except LookupError:
            raise ValueError(f"unknown encoding '{encoding}'; try utf-8, cp1252, latin-1 or utf-16") from None
        names = {"tab": "\t", "\\t": "\t", "comma": ",", "semicolon": ";", "pipe": "|"}
        self.delimiter = names.get(delimiter.lower(), delimiter) if delimiter else detect_delimiter(sample, self.path.suffix.lower())
        if self.delimiter == ";":
            self.decimal_hint = "comma"
        shown = {"\t": "tab", ",": "comma", ";": "semicolon", "|": "pipe"}.get(self.delimiter, self.delimiter)
        self.notes.append(f"encoding {self.encoding}, {shown}-separated")

    def rows(self, progress: Progress) -> Iterator[Tuple[int, List[Any]]]:
        total = os.path.getsize(self.path) or 1
        with open(self.path, "rb") as raw:
            text = io.TextIOWrapper(raw, encoding=self.encoding, errors="replace", newline="")
            reader = csv.reader(text, delimiter=self.delimiter)
            for i, row in enumerate(reader):
                if i % 2000 == 0:
                    progress(raw.tell(), total)
                yield i, row


def flatten(obj: Any, prefix: str = "", out: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out = {} if out is None else out
    if not isinstance(obj, dict):
        out[prefix or "value"] = obj
        return out
    for key, value in obj.items():
        name = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict) and value:
            flatten(value, name, out)
        elif isinstance(value, (list, dict)):
            out[name] = json.dumps(value, ensure_ascii=False) if value else None
        else:
            out[name] = value
    return out


class _Records(Source):
    named = True

    def _emit(self, records: Iterator[Any], progress: Progress, total: float, done: Callable[[], float]) -> Iterator[Tuple[int, List[Any]]]:
        index: Dict[str, int] = {}
        for i, rec in enumerate(records):
            flat = flatten(rec)
            row: List[Any] = [None] * len(index)
            for key, value in flat.items():
                at = index.get(key)
                if at is None:
                    at = index[key] = len(index)
                    self.names.append(key)
                    row.append(None)
                row[at] = value
            if i % 2000 == 0:
                progress(done(), total)
            yield i, row


class JsonSource(_Records):
    kind = "json"

    def rows(self, progress: Progress) -> Iterator[Tuple[int, List[Any]]]:
        size = os.path.getsize(self.path) or 1
        progress(0, size)
        with open(self.path, "rb") as f:
            raw = f.read()
        try:
            data = json.loads(raw.decode(detect_encoding(raw[:4096])))
        except (ValueError, UnicodeDecodeError) as e:
            raise ValueError(f"this is not valid JSON ({e}); for one record per line name it .ndjson") from None
        if isinstance(data, dict):
            lists = [(k, v) for k, v in data.items() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v[:50])]
            if lists:
                key, data = max(lists, key=lambda kv: len(kv[1]))
                self.notes.append(f"records from its '{key}' list")
            else:
                data = [data]
        if not isinstance(data, list):
            data = [data]
        counter = {"i": 0}

        def records():
            for rec in data:
                counter["i"] += 1
                yield rec
        yield from self._emit(records(), progress, len(data) or 1, lambda: counter["i"])


class NdjsonSource(_Records):
    kind = "ndjson"

    def rows(self, progress: Progress) -> Iterator[Tuple[int, List[Any]]]:
        size = os.path.getsize(self.path) or 1
        with open(self.path, "rb") as f:
            enc = detect_encoding(f.read(4096))
            f.seek(0)
            text = io.TextIOWrapper(f, encoding=enc, errors="replace")
            bad = {"n": 0}

            def records():
                for line in text:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except ValueError:
                        bad["n"] += 1
            yield from self._emit(records(), progress, size, f.tell)
            if bad["n"]:
                self.notes.append(f"{bad['n']} lines were not JSON and were skipped")


class XlsxSource(Source):
    kind = "xlsx"

    def __init__(self, path: Path, label: str, base: str, book: Workbook, sheet: str, target: str):
        super().__init__(path, label, base)
        self.book = book
        self.sheet = sheet
        self.target = target

    def rows(self, progress: Progress) -> Iterator[Tuple[int, List[Any]]]:
        yield from self.book.rows(self.target, progress, self.merges)


def open_sources(path: Path, base: str, sheet: str = "", delimiter: str = "", encoding: str = "") -> List[Source]:
    path = Path(path)
    kind = kind_of(path)
    if kind == "csv":
        return [CsvSource(path, path.name, base, delimiter, encoding)]
    if kind == "json":
        return [JsonSource(path, path.name, base)]
    if kind == "ndjson":
        return [NdjsonSource(path, path.name, base)]
    if kind == "xlsx":
        book = Workbook(path)
        if not book.sheets:
            book.close()
            raise ValueError("the workbook has no sheets")
        try:
            chosen = book.sheets if not sheet or sheet.lower() == "all" else [book.find(sheet)]
        except ValueError:
            book.close()
            raise
        multi = len(chosen) > 1
        return [XlsxSource(path, f"{path.name} [{name}]", f"{base}_{name}" if multi else base, book, name, target)
                for name, target in chosen]
    raise ValueError(f"{path.name}: Data Desk reads .csv, .tsv, .txt, .xlsx, .json, .ndjson/.jsonl and SQLite files")
