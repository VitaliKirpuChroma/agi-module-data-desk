"""Charts as clean, self-contained SVG written by hand: bar, line, scatter, pie and histogram, with nice axis ticks, a fixed colour order, a legend for several series, direct labels where they help, and a tooltip on every mark."""

import datetime as dt
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

W, H = 880, 500
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
INK, INK2, GRID, AXIS, SURFACE = "#191919", "#666666", "#ececec", "#c4c4c4", "#ffffff"
FONT = "font-family=\"Segoe UI, system-ui, -apple-system, Helvetica, Arial, sans-serif\""
KINDS = ("bar", "line", "scatter", "pie", "histogram")


def nice_step(span: float, count: int = 5) -> float:
    if span <= 0 or not math.isfinite(span):
        return 1.0
    raw = span / max(1, count)
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def ticks(lo: float, hi: float, count: int = 5) -> List[float]:
    if lo == hi:
        lo, hi = (lo - 1, hi + 1) if lo == 0 else (lo - abs(lo) * 0.1, hi + abs(hi) * 0.1)
    step = nice_step(hi - lo, count)
    start = math.floor(lo / step) * step
    out, v = [], start
    while v < hi + step * 0.5 and len(out) < 50:
        out.append(round(v, 10))
        v += step
    if out[-1] < hi:
        out.append(round(out[-1] + step, 10))
    return out


def label(v: float) -> str:
    a = abs(v)
    if a >= 1e9:
        return f"{v / 1e9:.3g}B"
    if a >= 1e6:
        return f"{v / 1e6:.3g}M"
    if a >= 1e4:
        return f"{v / 1e3:.3g}k"
    if a == int(a):
        return f"{int(v):,}"
    return f"{v:.4g}"


def _t(text: Any, limit: int = 40) -> str:
    s = "" if text is None else str(text)
    if len(s) > limit:
        s = s[: limit - 1] + "…"
    return escape(s)


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    try:
        f = float(str(v).strip())
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def _date(v: Any) -> Optional[dt.datetime]:
    if not isinstance(v, str) or len(v) < 7:
        return None
    s = v.strip()
    try:
        if len(s) == 7:
            return dt.datetime.strptime(s, "%Y-%m")
        return dt.datetime.fromisoformat(s.replace(" ", "T", 1) if len(s) > 10 else s)
    except ValueError:
        return None


class Svg:
    def __init__(self, title: str, subtitle: str = ""):
        self.parts: List[str] = []
        self.title = title
        self.subtitle = subtitle

    def add(self, text: str) -> None:
        self.parts.append(text)

    def text(self, x: float, y: float, s: Any, size: int = 12, fill: str = INK2, anchor: str = "start",
             weight: str = "400", rotate: float = 0, limit: int = 40) -> None:
        rot = f' transform="rotate({rotate:.0f} {x:.1f} {y:.1f})"' if rotate else ""
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
                 f'font-weight="{weight}"{rot}>{_t(s, limit)}</text>')

    def render(self) -> str:
        head = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" {FONT} role="img">',
                f"<title>{_t(self.title, 200)}</title>",
                f'<rect width="{W}" height="{H}" fill="{SURFACE}" rx="8"/>']
        head.append(f'<text x="24" y="34" font-size="17" font-weight="600" fill="{INK}">{_t(self.title, 90)}</text>')
        if self.subtitle:
            head.append(f'<text x="24" y="54" font-size="12" fill="{INK2}">{_t(self.subtitle, 120)}</text>')
        return "\n".join(head + self.parts + ["</svg>"]) + "\n"


class Plot:
    def __init__(self, svg: Svg, left: float = 72, right: float = 28, top: float = 78, bottom: float = 64):
        self.svg = svg
        self.x0, self.x1 = left, W - right
        self.y0, self.y1 = top, H - bottom

    def y_axis(self, lo: float, hi: float, name: str = "", zero: bool = True) -> Tuple[float, float]:
        tk = ticks(min(lo, 0) if zero else lo, hi)
        a, b = tk[0], tk[-1]
        for v in tk:
            y = self.sy(v, a, b)
            self.svg.add(f'<line x1="{self.x0}" x2="{self.x1}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>')
            self.svg.text(self.x0 - 8, y + 4, label(v), 11, anchor="end")
        if name:
            self.svg.text(18, (self.y0 + self.y1) / 2, name, 12, rotate=-90, anchor="middle")
        return a, b

    def sy(self, v: float, a: float, b: float) -> float:
        return self.y1 - (v - a) / ((b - a) or 1) * (self.y1 - self.y0)

    def sx(self, v: float, a: float, b: float) -> float:
        return self.x0 + (v - a) / ((b - a) or 1) * (self.x1 - self.x0)

    def baseline(self) -> None:
        self.svg.add(f'<line x1="{self.x0}" x2="{self.x1}" y1="{self.y1}" y2="{self.y1}" stroke="{AXIS}"/>')

    def x_label(self, name: str) -> None:
        if name:
            self.svg.text((self.x0 + self.x1) / 2, H - 14, name, 12, anchor="middle")


def legend(svg: Svg, names: Sequence[str], x: float = 24, y: float = 66) -> None:
    if len(names) < 2:
        return
    cx = x
    for i, n in enumerate(names):
        color = PALETTE[i % len(PALETTE)]
        svg.add(f'<rect x="{cx:.1f}" y="{y - 9}" width="10" height="10" rx="2" fill="{color}"/>')
        svg.text(cx + 14, y, n, 12, fill=INK, limit=24)
        cx += 26 + 7 * min(24, len(str(n)))
        if cx > W - 120:
            break


def bar(categories: Sequence[Any], series: Dict[str, Sequence[float]], title: str, x_name: str = "", y_name: str = "",
        subtitle: str = "") -> str:
    svg = Svg(title, subtitle)
    names = list(series)[: len(PALETTE)]
    n = len(categories)
    rotate = n > 8 or max((len(str(c)) for c in categories), default=0) * n > 90
    p = Plot(svg, top=86 if len(names) > 1 else 78, bottom=110 if rotate else 64)
    values = [v for s in names for v in series[s] if v is not None]
    lo, hi = (min(values + [0]), max(values + [0])) if values else (0, 1)
    a, b = p.y_axis(lo, hi, y_name)
    legend(svg, names)
    band = (p.x1 - p.x0) / max(1, n)
    gap = 2
    inner = band * 0.72
    bw = max(1.0, (inner - gap * (len(names) - 1)) / max(1, len(names)))
    zero = p.sy(0, a, b)
    show_values = len(names) == 1 and n <= 16
    for i, cat in enumerate(categories):
        left = p.x0 + i * band + (band - inner) / 2
        for k, s in enumerate(names):
            v = series[s][i]
            if v is None:
                continue
            x = left + k * (bw + gap)
            y = p.sy(v, a, b)
            top, height = min(y, zero), abs(zero - y)
            r = min(4, bw / 2, height)
            color = PALETTE[k]
            svg.add(f'<path d="{_bar_path(x, top, bw, height, r, v >= 0)}" fill="{color}">'
                    f'<title>{_t(cat, 80)} · {_t(s, 40)}: {escape(label(v))}</title></path>')
            if show_values and bw > 14:
                ty = top - 5 if v >= 0 else top + height + 13
                svg.text(x + bw / 2, ty, label(v), 11, fill=INK, anchor="middle")
        cx = p.x0 + (i + 0.5) * band
        if rotate:
            svg.text(cx, p.y1 + 14, cat, 11, anchor="end", rotate=-40, limit=18)
        elif n <= 40:
            svg.text(cx, p.y1 + 18, cat, 11, anchor="middle", limit=max(4, int(band / 7)))
    svg.add(f'<line x1="{p.x0}" x2="{p.x1}" y1="{zero:.1f}" y2="{zero:.1f}" stroke="{AXIS}"/>')
    p.x_label("" if rotate else x_name)
    return svg.render()


def _bar_path(x: float, y: float, w: float, h: float, r: float, up: bool) -> str:
    if h <= 0:
        return f"M{x:.1f},{y:.1f}h{w:.1f}"
    if up:
        return (f"M{x:.1f},{y + h:.1f}V{y + r:.1f}Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f}H{x + w - r:.1f}"
                f"Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f}V{y + h:.1f}Z")
    return (f"M{x:.1f},{y:.1f}V{y + h - r:.1f}Q{x:.1f},{y + h:.1f} {x + r:.1f},{y + h:.1f}H{x + w - r:.1f}"
            f"Q{x + w:.1f},{y + h:.1f} {x + w:.1f},{y + h - r:.1f}V{y:.1f}Z")


def line(xs: Sequence[Any], series: Dict[str, Sequence[float]], title: str, x_name: str = "", y_name: str = "",
         subtitle: str = "") -> str:
    svg = Svg(title, subtitle)
    names = list(series)[: len(PALETTE)]
    p = Plot(svg, top=86 if len(names) > 1 else 78)
    values = [v for s in names for v in series[s] if v is not None]
    lo, hi = (min(values), max(values)) if values else (0, 1)
    a, b = p.y_axis(lo, hi, y_name, zero=0 <= lo < hi * 0.5)
    legend(svg, names)
    dates = [_date(x) for x in xs]
    nums = [_num(x) for x in xs]
    if xs and all(d is not None for d in dates):
        pos = [d.timestamp() for d in dates]
        xa, xb = min(pos), max(pos)
        for v in _date_ticks(min(dates), max(dates)):
            x = p.sx(v[0], xa, xb)
            svg.text(x, p.y1 + 18, v[1], 11, anchor="middle")
    elif xs and all(v is not None for v in nums):
        pos = list(nums)
        xa, xb = min(pos), max(pos)
        for v in ticks(xa, xb, 6):
            if xa <= v <= xb:
                svg.text(p.sx(v, xa, xb), p.y1 + 18, label(v), 11, anchor="middle")
    else:
        pos = list(range(len(xs)))
        xa, xb = 0, max(1, len(xs) - 1)
        every = max(1, math.ceil(len(xs) / 10))
        for i, x in enumerate(xs):
            if i % every == 0:
                svg.text(p.sx(i, xa, xb), p.y1 + 18, x, 11, anchor="middle", limit=14)
    p.baseline()
    for k, s in enumerate(names):
        color = PALETTE[k]
        pts = [(p.sx(pos[i], xa, xb), p.sy(v, a, b), xs[i], v) for i, v in enumerate(series[s]) if v is not None]
        pts.sort(key=lambda t: t[0])
        if not pts:
            continue
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y, _, _ in pts)
        svg.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
        if len(pts) <= 60:
            for x, y, xv, v in pts:
                svg.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{color}" stroke="{SURFACE}" stroke-width="2">'
                        f'<title>{_t(xv, 40)} · {_t(s, 40)}: {escape(label(v))}</title></circle>')
        x, y, _, v = pts[-1]
        if len(names) <= 4:
            svg.text(min(x + 6, W - 4), y - 6, label(v), 11, fill=INK, anchor="end" if x > W - 80 else "start")
    p.x_label(x_name)
    return svg.render()


def _date_ticks(lo: dt.datetime, hi: dt.datetime) -> List[Tuple[float, str]]:
    days = (hi - lo).days
    out = []
    if days > 365 * 3:
        for y in range(lo.year, hi.year + 1, max(1, (hi.year - lo.year) // 8 + 1)):
            d = dt.datetime(y, 1, 1)
            if lo <= d <= hi:
                out.append((d.timestamp(), str(y)))
    elif days > 60:
        step = max(1, (days // 30) // 8 + 1)
        y, m = lo.year, lo.month
        while True:
            d = dt.datetime(y, m, 1)
            if d > hi:
                break
            if d >= lo:
                out.append((d.timestamp(), d.strftime("%b %Y" if m == 1 or not out else "%b")))
            m += step
            while m > 12:
                m -= 12
                y += 1
    else:
        step = max(1, days // 8 + 1)
        d = dt.datetime(lo.year, lo.month, lo.day)
        while d <= hi:
            out.append((d.timestamp(), d.strftime("%d %b")))
            d += dt.timedelta(days=step)
    if not out:
        out = [(lo.timestamp(), lo.strftime("%Y-%m-%d")), (hi.timestamp(), hi.strftime("%Y-%m-%d"))]
    return out


def scatter(points: Sequence[Tuple[float, float]], title: str, x_name: str = "", y_name: str = "",
            subtitle: str = "") -> str:
    svg = Svg(title, subtitle)
    p = Plot(svg)
    pts = [(x, y) for x, y in points if x is not None and y is not None]
    ys = [y for _, y in pts] or [0, 1]
    xs = [x for x, _ in pts] or [0, 1]
    tk_y = ticks(min(ys), max(ys))
    a, b = tk_y[0], tk_y[-1]
    for v in tk_y:
        y = p.sy(v, a, b)
        svg.add(f'<line x1="{p.x0}" x2="{p.x1}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>')
        svg.text(p.x0 - 8, y + 4, label(v), 11, anchor="end")
    tk_x = ticks(min(xs), max(xs), 6)
    xa, xb = tk_x[0], tk_x[-1]
    for v in tk_x:
        x = p.sx(v, xa, xb)
        svg.add(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{p.y0}" y2="{p.y1}" stroke="{GRID}"/>')
        svg.text(x, p.y1 + 18, label(v), 11, anchor="middle")
    if y_name:
        svg.text(18, (p.y0 + p.y1) / 2, y_name, 12, rotate=-90, anchor="middle")
    p.baseline()
    tip = len(pts) <= 1500
    for x, y in pts:
        cx, cy = p.sx(x, xa, xb), p.sy(y, a, b)
        t = f"<title>{escape(label(x))}, {escape(label(y))}</title>" if tip else ""
        svg.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{PALETTE[0]}" fill-opacity="0.7" stroke="{SURFACE}" stroke-width="1">{t}</circle>')
    if len(pts) >= 3:
        n = len(pts)
        mx, my = sum(xs) / n, sum(ys) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        syy = sum((y - my) ** 2 for y in ys)
        sxy = sum((x - mx) * (y - my) for x, y in pts)
        if sxx > 0 and syy > 0:
            r = sxy / math.sqrt(sxx * syy)
            svg.text(p.x1, 54, f"r = {r:.2f} (n = {n:,})", 12, anchor="end")
    p.x_label(x_name)
    return svg.render()


def pie(labels: Sequence[Any], values: Sequence[float], title: str, subtitle: str = "", limit: int = 7) -> str:
    svg = Svg(title, subtitle)
    pairs = [(str(l), float(v)) for l, v in zip(labels, values) if v is not None and v > 0]
    pairs.sort(key=lambda t: -t[1])
    if len(pairs) > limit:
        rest = sum(v for _, v in pairs[limit - 1:])
        pairs = pairs[: limit - 1] + [("Other", rest)]
    total = sum(v for _, v in pairs) or 1
    cx, cy, r, inner = 290, 280, 170, 100
    angle = -math.pi / 2
    for i, (name, v) in enumerate(pairs):
        sweep = 2 * math.pi * v / total
        color = PALETTE[i % len(PALETTE)] if name != "Other" or i < len(PALETTE) else "#9c9c9c"
        if name == "Other":
            color = "#9c9c9c"
        if sweep >= 2 * math.pi - 1e-9:
            svg.add(f'<circle cx="{cx}" cy="{cy}" r="{(r + inner) / 2}" fill="none" stroke="{color}" stroke-width="{r - inner}">'
                    f'<title>{_t(name, 60)}: {escape(label(v))} (100%)</title></circle>')
        else:
            a1, a2 = angle, angle + sweep
            large = 1 if sweep > math.pi else 0
            p1 = (cx + r * math.cos(a1), cy + r * math.sin(a1))
            p2 = (cx + r * math.cos(a2), cy + r * math.sin(a2))
            q1 = (cx + inner * math.cos(a2), cy + inner * math.sin(a2))
            q2 = (cx + inner * math.cos(a1), cy + inner * math.sin(a1))
            d = (f"M{p1[0]:.1f},{p1[1]:.1f} A{r},{r} 0 {large} 1 {p2[0]:.1f},{p2[1]:.1f} "
                 f"L{q1[0]:.1f},{q1[1]:.1f} A{inner},{inner} 0 {large} 0 {q2[0]:.1f},{q2[1]:.1f} Z")
            svg.add(f'<path d="{d}" fill="{color}" stroke="{SURFACE}" stroke-width="2">'
                    f'<title>{_t(name, 60)}: {escape(label(v))} ({100 * v / total:.1f}%)</title></path>')
        angle += sweep
    svg.text(cx, cy - 2, label(total), 22, fill=INK, anchor="middle", weight="600")
    svg.text(cx, cy + 18, "total", 12, anchor="middle")
    ly = 130
    for i, (name, v) in enumerate(pairs):
        color = "#9c9c9c" if name == "Other" else PALETTE[i % len(PALETTE)]
        svg.add(f'<rect x="520" y="{ly - 10}" width="12" height="12" rx="2" fill="{color}"/>')
        svg.text(540, ly, name, 13, fill=INK, limit=26)
        svg.text(W - 30, ly, f"{label(v)}  ·  {100 * v / total:.1f}%", 12, anchor="end")
        ly += 28
    return svg.render()


def histogram(values: Sequence[float], title: str, x_name: str = "", bins: int = 20, subtitle: str = "") -> str:
    svg = Svg(title, subtitle)
    xs = [float(v) for v in values if v is not None]
    p = Plot(svg)
    if not xs:
        xs = [0.0]
    lo, hi = min(xs), max(xs)
    if lo == hi:
        lo, hi = lo - 0.5, hi + 0.5
    tk = ticks(lo, hi, min(bins, 8))
    xa, xb = tk[0], tk[-1]
    step = (xb - xa) / bins
    counts = [0] * bins
    for x in xs:
        i = int((x - xa) / step) if step else 0
        counts[min(max(i, 0), bins - 1)] += 1
    a, b = p.y_axis(0, max(counts) or 1, "count")
    for i, n in enumerate(counts):
        if not n:
            continue
        x = p.sx(xa + i * step, xa, xb) + 1
        w = max(1.0, p.sx(xa + (i + 1) * step, xa, xb) - x - 1)
        y = p.sy(n, a, b)
        svg.add(f'<path d="{_bar_path(x, y, w, p.y1 - y, min(4, w / 2, p.y1 - y), True)}" fill="{PALETTE[0]}">'
                f'<title>{escape(label(xa + i * step))} – {escape(label(xa + (i + 1) * step))}: {n:,}</title></path>')
    for v in tk:
        svg.text(p.sx(v, xa, xb), p.y1 + 18, label(v), 11, anchor="middle")
    p.baseline()
    p.x_label(x_name)
    return svg.render()
