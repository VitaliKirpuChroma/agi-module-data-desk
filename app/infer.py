"""Column types: from a sample of a column's values, decide whether it holds booleans, integers, reals, dates, datetimes or text (and which number and date convention), then convert each value, keeping the original text and counting it when it does not parse."""

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence

from . import values as V

KINDS = ("integer", "real", "boolean", "date", "datetime", "text")
DECLARED = {"integer": "INTEGER", "real": "REAL", "boolean": "BOOLEAN", "date": "DATE",
            "datetime": "DATETIME", "text": "TEXT"}
SHARE = 0.9


@dataclass
class ColumnType:
    kind: str = "text"
    decimal: str = "dot"
    date_format: Optional[str] = None
    percent: bool = False
    failures: int = 0
    examples: List[str] = field(default_factory=list)

    @property
    def declared(self) -> str:
        return DECLARED[self.kind]

    def describe(self) -> str:
        out = self.kind
        if self.kind == "real" and self.decimal == "comma":
            out += " (comma decimals)"
        if self.percent:
            out += " (percent as fraction)"
        if self.kind in ("date", "datetime") and self.date_format not in (None, "iso"):
            out += f" (from {self.date_format})"
        return out


def kind_of(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "integer" if value.is_integer() else "real"
    return "text"


def decide(sample: Sequence[Any], decimal: str = "auto", date_order: str = "auto", hint: str = "dot") -> ColumnType:
    vals = [v for v in sample if not V.is_null(v)]
    if not vals:
        return ColumnType("text")
    n = len(vals)
    texts = [v for v in vals if isinstance(v, str)]
    mode = decimal if decimal in ("dot", "comma") else V.detect_decimal(texts, hint)
    bools = sum(1 for v in vals if isinstance(v, bool) or (isinstance(v, str) and V.parse_bool(v) is not None))
    if bools >= SHARE * n and any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in vals):
        return ColumnType("boolean")
    nums = ints = pct = 0
    for v in vals:
        got = V.parse_number(v, mode)
        if got is not None:
            nums += 1
            ints += 1 if got[1] else 0
            pct += 1 if got[2] else 0
    if nums >= SHARE * n:
        kind = "integer" if ints == nums else "real"
        return ColumnType(kind, decimal=mode, percent=pct > nums / 2)
    fmt, ok, has_time = V.detect_date_format(texts, date_order)
    if fmt and ok >= SHARE * n:
        return ColumnType("datetime" if has_time else "date", date_format=fmt)
    return ColumnType("text")


def convert(value: Any, col: ColumnType) -> Any:
    if value is None:
        return None
    if isinstance(value, str) and V.is_null(value):
        return None
    kind = col.kind
    if kind == "text":
        return value if isinstance(value, str) else _text(value)
    got: Any = None
    if kind in ("integer", "real"):
        got = V.number_value(value, col.decimal)
        if got is not None and kind == "real":
            got = float(got)
        elif isinstance(got, float) and got.is_integer() and abs(got) < 2 ** 63:
            got = int(got)
    elif kind == "boolean":
        b = V.parse_bool(value)
        if b is None and isinstance(value, (int, float)) and value in (0, 1):
            b = bool(value)
        got = None if b is None else int(b)
    elif kind in ("date", "datetime"):
        when = V.parse_date(value, col.date_format) if isinstance(value, str) else V.parse_date(value, None)
        if when is None and isinstance(value, str) and col.date_format not in (None, "iso"):
            when = V.parse_iso(value)
        if when is not None:
            got = V.iso_date(when) if kind == "date" else V.iso_datetime(when)
    if got is None:
        col.failures += 1
        text = _text(value)
        if len(col.examples) < 3 and text not in col.examples:
            col.examples.append(text)
        return text
    return got


def _text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat(sep=" ")
    return str(value)
