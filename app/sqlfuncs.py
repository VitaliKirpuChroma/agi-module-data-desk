"""Functions SQLite lacks, registered on every workspace connection: median, stdev, variance, percentile and mode aggregates, regexp, and date helpers (year, month, quarter, week, weekday, date_diff, to_date)."""

import datetime as dt
import math
import re
import sqlite3
from functools import lru_cache
from typing import Any, List, Optional

from . import values as V


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    return None


def quantile(values: List[float], q: float) -> Optional[float]:
    if not values:
        return None
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    pos = max(0.0, min(1.0, q)) * (len(xs) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


class _Collect:
    def __init__(self):
        self.xs: List[float] = []

    def step(self, value):
        x = _num(value)
        if x is not None:
            self.xs.append(x)


class Median(_Collect):
    def finalize(self):
        return quantile(self.xs, 0.5)


class Percentile(_Collect):
    def __init__(self):
        super().__init__()
        self.p = 50.0

    def step(self, value, p=50):
        super().step(value)
        if isinstance(p, (int, float)) and not isinstance(p, bool):
            self.p = float(p)

    def finalize(self):
        p = self.p / 100.0 if self.p > 1 else self.p
        return quantile(self.xs, p)


class Variance:
    def __init__(self):
        self.n, self.mean, self.m2 = 0, 0.0, 0.0

    def step(self, value):
        x = _num(value)
        if x is None:
            return
        self.n += 1
        d = x - self.mean
        self.mean += d / self.n
        self.m2 += d * (x - self.mean)

    def finalize(self):
        return self.m2 / (self.n - 1) if self.n > 1 else None


class Stdev(Variance):
    def finalize(self):
        v = super().finalize()
        return math.sqrt(v) if v is not None else None


class Mode:
    def __init__(self):
        self.counts = {}

    def step(self, value):
        if value is not None:
            self.counts[value] = self.counts.get(value, 0) + 1

    def finalize(self):
        if not self.counts:
            return None
        return max(self.counts.items(), key=lambda kv: kv[1])[0]


@lru_cache(maxsize=256)
def _pattern(text: str):
    return re.compile(text)


def regexp(pattern, value):
    if pattern is None or value is None:
        return None
    try:
        return 1 if _pattern(str(pattern)).search(str(value)) else 0
    except re.error as e:
        raise ValueError(f"bad regular expression: {e}") from None


def regexp_replace(value, pattern, repl):
    if value is None or pattern is None:
        return value
    return _pattern(str(pattern)).sub(str(repl or ""), str(value))


def _when(value) -> Optional[dt.datetime]:
    if value is None:
        return None
    if isinstance(value, str):
        got = V.parse_iso(value)
        if got is None:
            fmt, ok, _ = V.detect_date_format([value])
            got = V.parse_date(value, fmt) if fmt else None
        return got
    return None


def _part(fn):
    def call(value):
        when = _when(value)
        return None if when is None else fn(when)
    return call


def date_diff(a, b, unit="days"):
    x, y = _when(a), _when(b)
    if x is None or y is None:
        return None
    seconds = (y - x).total_seconds()
    unit = str(unit or "days").lower().rstrip("s")
    if unit == "month":
        return (y.year - x.year) * 12 + (y.month - x.month)
    if unit == "year":
        return y.year - x.year - ((y.month, y.day) < (x.month, x.day))
    div = {"second": 1, "minute": 60, "hour": 3600, "week": 604800}.get(unit, 86400)
    out = seconds / div
    return int(out) if out.is_integer() else out


def to_date(value, fmt=None):
    if value is None:
        return None
    if fmt:
        got = V.parse_date(str(value), str(fmt))
    else:
        got = _when(value)
    return None if got is None else V.iso_date(got)


def register(conn: sqlite3.Connection) -> None:
    det = {"deterministic": True}
    conn.create_aggregate("median", 1, Median)
    conn.create_aggregate("percentile", 2, Percentile)
    conn.create_aggregate("stdev", 1, Stdev)
    conn.create_aggregate("stddev", 1, Stdev)
    conn.create_aggregate("variance", 1, Variance)
    conn.create_aggregate("mode", 1, Mode)
    conn.create_function("regexp", 2, regexp, **det)
    conn.create_function("regexp_replace", 3, regexp_replace, **det)
    conn.create_function("year", 1, _part(lambda d: d.year), **det)
    conn.create_function("month", 1, _part(lambda d: d.month), **det)
    conn.create_function("day", 1, _part(lambda d: d.day), **det)
    conn.create_function("quarter", 1, _part(lambda d: (d.month - 1) // 3 + 1), **det)
    conn.create_function("week", 1, _part(lambda d: d.isocalendar()[1]), **det)
    conn.create_function("weekday", 1, _part(lambda d: d.strftime("%A")), **det)
    conn.create_function("month_start", 1, _part(lambda d: d.strftime("%Y-%m-01")), **det)
    conn.create_function("date_diff", 2, date_diff, **det)
    conn.create_function("date_diff", 3, date_diff, **det)
    conn.create_function("to_date", 1, to_date, **det)
    conn.create_function("to_date", 2, to_date, **det)


FUNCTIONS_HELP = ("Extra SQL functions: median(x), percentile(x, p) with p 0-100, stdev(x), variance(x), mode(x), "
                  "x REGEXP 'pattern', regexp_replace(x, pattern, repl), year/month/day/quarter/week/weekday/month_start(date), "
                  "date_diff(a, b[, 'days'|'weeks'|'months'|'years'|'hours']), to_date(text[, '%d/%m/%Y']).")
