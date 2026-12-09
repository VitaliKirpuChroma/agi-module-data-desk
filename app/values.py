"""Reading values written by people: locale-aware numbers (comma decimals, thousands separators, currency, percents), booleans and dates in many formats, and the per-column guesses of which convention a column uses."""

import datetime as dt
import re
from typing import Any, Iterable, List, Optional, Sequence, Tuple

NULLS = {"", "na", "n/a", "n.a.", "null", "none", "nan", "#n/a", "-", "--", "nil", "(blank)"}
TRUE = {"true", "yes", "y", "t", "on", "ja", "oui", "si", "sí", "да"}
FALSE = {"false", "no", "n", "f", "off", "nein", "non", "нет"}
_SYMBOLS = "$€£¥₹₽₩₪₺¢"
_CODES = r"usd|eur|gbp|jpy|chf|sek|nok|dkk|pln|cad|aud|nzd|czk|huf|rub|inr|cny|kr|zł|rs|r\$"
_PREFIX = re.compile(rf"^(?:[{_SYMBOLS}]|(?:{_CODES})\.?(?=[\s\d.,+-]))\s*", re.I)
_SUFFIX = re.compile(rf"\s*(?:[{_SYMBOLS}]|(?<=[\d\s.,])(?:{_CODES})\.?|,-)$", re.I)
_DOT = re.compile(r"^(\d{1,3}(?:,\d{3})+|\d+)?(?:\.(\d+))?([eE][+-]?\d+)?$")
_COMMA = re.compile(r"^(\d{1,3}(?:\.\d{3})+|\d+)?(?:,(\d+))?$")
_DATEISH = re.compile(r"\d{1,4}[-/. ]\w|[A-Za-z]{3,9}[ .-]+\d|^\d{8}$")
_SPACED = re.compile(r"^\d{1,3}(?:[ '’]\d{3})+(?:[.,]\d+)?$")

DATE_FORMATS = [
    "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%d.%m.%Y", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%m-%d-%Y",
    "%d.%m.%y", "%d/%m/%y", "%m/%d/%y", "%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y", "%d-%b-%Y",
    "%d-%b-%y", "%Y%m%d",
]
TIME_PARTS = ["", " %H:%M:%S", " %H:%M", "T%H:%M:%S", "T%H:%M", " %I:%M %p", " %I:%M:%S %p", " %H:%M:%S.%f"]
MONTH_FIRST = {"%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y"}
DAY_FIRST = {"%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d.%m.%Y", "%d.%m.%y"}


def is_null(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() in NULLS)


def parse_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in TRUE:
            return True
        if low in FALSE:
            return False
    return None


def parse_number(text: Any, decimal: str = "dot") -> Optional[Tuple[float, bool, bool]]:
    if isinstance(text, bool) or text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text), isinstance(text, int) or float(text).is_integer(), False
    s = str(text).strip().replace(" ", " ").replace(" ", " ")
    if not s or len(s) > 40:
        return None
    neg = False
    if s[0] == "(" and s[-1] == ")":
        neg, s = True, s[1:-1].strip()
    pct = s.endswith("%")
    if pct:
        s = s[:-1].strip()
    for _ in range(2):
        if s[:1] in ("+", "-", "−"):
            neg ^= s[0] != "+"
            s = s[1:].strip()
        s = _PREFIX.sub("", s, count=1)
        s = _SUFFIX.sub("", s, count=1)
    if s[:1] in ("+", "-", "−"):
        neg ^= s[0] != "+"
        s = s[1:].strip()
    if _SPACED.match(s):
        s = re.sub(r"[ '’]", "", s)
    if not s or not any(ch.isdigit() for ch in s):
        return None
    if decimal == "comma":
        m = _COMMA.match(s)
        if not m or not (m.group(1) or m.group(2)):
            return None
        whole, frac, exp = (m.group(1) or "0").replace(".", ""), m.group(2), None
    else:
        m = _DOT.match(s)
        if not m or not (m.group(1) or m.group(2)):
            return None
        whole, frac, exp = (m.group(1) or "0").replace(",", ""), m.group(2), m.group(3)
    if len(whole) > 1 and whole.startswith("0") and not frac and not exp:
        return None
    value = float(f"{whole}.{frac or '0'}{exp or ''}")
    if neg:
        value = -value
    integral = not frac and not exp and not pct
    if pct:
        value = value / 100.0
    return value, integral, pct


def number_value(text: Any, decimal: str = "dot") -> Optional[float]:
    got = parse_number(text, decimal)
    if got is None:
        return None
    value, integral, _ = got
    return int(value) if integral and abs(value) < 2 ** 63 else value


def detect_decimal(samples: Iterable[Any], hint: str = "dot") -> str:
    dot = comma = 0
    for s in samples:
        if not isinstance(s, str):
            continue
        a, b = parse_number(s, "dot"), parse_number(s, "comma")
        if a and not b:
            dot += 1
        elif b and not a:
            comma += 1
        elif a and b and a[0] != b[0]:
            low = s.strip()
            if re.search(r"\d,\d{1,2}$", low) or re.search(r"\d,\d{4,}$", low):
                comma += 1
            elif re.search(r"\d\.\d{1,2}$", low) or re.search(r"\d\.\d{4,}$", low):
                dot += 1
    if comma > dot:
        return "comma"
    if dot > comma:
        return "dot"
    return hint


def _clean_date_text(text: str) -> str:
    s = " ".join(text.strip().replace(",", " ").split())
    return s


def parse_iso(text: str) -> Optional[dt.datetime]:
    s = text.strip()
    if len(s) < 8 or not s[:4].isdigit() or s[4] != "-":
        return None
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    try:
        value = dt.datetime.fromisoformat(s.replace(" ", "T", 1) if len(s) > 10 else s)
    except ValueError:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return value


def parse_date(text: Any, fmt: Optional[str]) -> Optional[dt.datetime]:
    if isinstance(text, dt.datetime):
        return text
    if isinstance(text, dt.date):
        return dt.datetime(text.year, text.month, text.day)
    if not isinstance(text, str):
        return None
    if fmt in (None, "iso"):
        got = parse_iso(text)
        if got is not None or fmt == "iso":
            return got
        return None
    try:
        return dt.datetime.strptime(_clean_date_text(text), fmt)
    except ValueError:
        return None


def date_formats(order: str = "auto") -> List[str]:
    out = []
    for date in DATE_FORMATS:
        for time in TIME_PARTS:
            out.append(date + time)
    if order == "month-first":
        out.sort(key=lambda f: 0 if f.split(" ")[0].split("T")[0] in MONTH_FIRST else 1)
    return out


def detect_date_format(samples: Sequence[str], order: str = "auto") -> Tuple[Optional[str], int, bool]:
    texts = [s for s in samples if isinstance(s, str) and s.strip()]
    if not texts:
        return None, 0, False
    probe = texts[:300]
    shaped = [s for s in probe if 6 <= len(s.strip()) <= 40 and _DATEISH.search(s)]
    if len(shaped) * 2 < len(probe):
        return None, 0, False
    best, best_ok = None, 0
    iso_ok = sum(1 for s in probe if parse_iso(s) is not None)
    if iso_ok:
        best, best_ok = "iso", iso_ok
    if iso_ok < len(probe):
        cleaned = [_clean_date_text(s) for s in shaped[:40]]
        search_ok = 0 if best is None else sum(1 for s in shaped[:40] if parse_iso(s) is not None)
        search_best = best
        for fmt in date_formats(order):
            if fmt == "%Y%m%d" and not all(len(s) == 8 for s in cleaned):
                continue
            ok = 0
            for s in cleaned:
                try:
                    dt.datetime.strptime(s, fmt)
                    ok += 1
                except ValueError:
                    pass
            if ok > search_ok:
                search_best, search_ok = fmt, ok
            if ok == len(cleaned):
                break
        if search_best not in (None, "iso"):
            ok = sum(1 for s in probe if parse_date(s, search_best) is not None)
            if ok > best_ok:
                best, best_ok = search_best, ok
    if best is None:
        return None, 0, False
    has_time = False
    for s in probe[:100]:
        got = parse_date(s, best)
        if got is not None and (got.hour or got.minute or got.second):
            has_time = True
            break
    return best, best_ok * len(texts) // max(1, len(probe)), has_time


def ambiguous_order(fmt: Optional[str]) -> str:
    if not fmt:
        return ""
    head = fmt.split(" ")[0].split("T")[0]
    if head in MONTH_FIRST:
        return "month-first"
    if head in DAY_FIRST and "." not in head:
        return "day-first"
    return ""


def iso_date(value: dt.datetime) -> str:
    return value.strftime("%Y-%m-%d")


def iso_datetime(value: dt.datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")


def excel_serial(serial: float, date1904: bool = False) -> dt.datetime:
    base = dt.datetime(1904, 1, 1) if date1904 else dt.datetime(1899, 12, 30)
    return base + dt.timedelta(seconds=round(serial * 86400))
