"""Shared style and drawing primitives for the Cache-22 figures.

Paper-style ("monochrome accent") figures written as SVG with the standard
library only: one blue ramp plus greys, Helvetica/Arial, white background,
no titles inside figures (the caption carries them). `STYLE` is the one style;
`Svg` builds a figure, `legend`/`y_axis`/`spines`/`marker` are chart pieces
(svgplot.py draws the charts), `Dg` draws block diagrams. Used by svgplot.py,
figures.py, sweep.py and diagrams.py.
"""

import math
from xml.sax.saxutils import escape

PT = 96 / 72                 # px per point at 96 dpi
FS_S = round(7 * PT, 2)      # 7 pt: ticks, legends, annotations, table fields
FS_M = round(8 * PT, 2)      # 8 pt: axis titles, block names
SINGLE, DOUBLE = 330, 670    # 3.4 in and 7 in at 96 dpi

# --------------------------------------------------------------------------
# Text metrics (Adobe AFM widths of Helvetica and Times-Roman, per 1000 em)
# --------------------------------------------------------------------------
_ASCII = "".join(chr(c) for c in range(32, 127))
_HELV = dict(zip(_ASCII, [
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278]
    + [556] * 10 + [278, 278, 584, 584, 584, 556, 1015,
    667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722,
    667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333,
    556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333,
    500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]))
_TIMES = dict(zip(_ASCII, [
    250, 333, 408, 500, 500, 833, 778, 180, 333, 333, 500, 564, 250, 333, 250, 278]
    + [500] * 10 + [278, 278, 564, 564, 564, 444, 921,
    722, 667, 667, 722, 611, 556, 722, 722, 333, 389, 722, 611, 889, 722, 722, 556, 722, 667,
    556, 611, 722, 722, 944, 722, 722, 611, 333, 278, 333, 469, 500, 333,
    444, 500, 444, 500, 444, 333, 500, 500, 278, 278, 500, 278, 778, 500, 500, 500, 500, 333,
    389, 278, 500, 500, 722, 500, 500, 444, 480, 200, 480, 541]))
_EXTRA = {"\u00d7": (584, 564), "\u2013": (556, 500), "\u2014": (1000, 1000),
          "\u22ee": (500, 500), "\u2192": (1000, 1000), "\u2264": (584, 549), "\u2265": (584, 549)}


def tw(text, size, face="helv", bold=False):
    """Estimated advance width of `text` in px."""
    table = _HELV if face == "helv" else _TIMES
    total = 0
    for ch in str(text):
        if ch in table:
            total += table[ch]
        else:
            total += _EXTRA.get(ch, (600, 560))[0 if face == "helv" else 1]
    return total / 1000 * size * (1.07 if bold else 1.0)


def n(v):
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# --------------------------------------------------------------------------
# Styles
# --------------------------------------------------------------------------
def F(fill=None, pattern=None):
    return {"fill": fill, "pattern": pattern}


def L(colour, marker, filled, dash="", width=1.5, size=2.6):
    return {"colour": colour, "marker": marker, "filled": filled, "dash": dash,
            "width": width, "size": size}


HELV_STACK = 'Helvetica, Arial, "Nimbus Sans", "Liberation Sans", sans-serif'
TIMES_STACK = '"Times New Roman", Times, "Nimbus Roman", serif'

STYLE = dict(
    key="C", name="Monochrome accent", font=HELV_STACK, face="helv",
    ink="#0e2238", muted="#4a5a6a", axis="#24405e", axis_w=0.75,
    frame="base", ticks=None, grid="#dde6ef", legend_frame=False, sep_dash="2.5 1.5",
    edge="#24405e", edge_w=0.4,
    cfg={"nocache": F("#d9d9d9"), "dm": F("#c6dbef"), "pf-stride": F("#6baed6"),
         "ooo-32": F("#2171b5"), "ss": F("#08306b")},
    ways=[L("#9ecae1", "o", True), L("#6baed6", "s", True), L("#3182bd", "^", True),
          L("#08519c", "D", True), L("#08306b", "v", True), L("#737373", "x", False, "3 2", 1.0)],
    stairs=[L("#969696", "o", True), L("#08306b", "s", True, size=2.3),
            L("#4292c6", "^", False, "4 2", size=3.3)],
    ann="#4a5a6a",
    dg=dict(stroke="#24405e", wire="#24405e", text="#0e2238", box="#eef4fa", key="#d3e3f2",
            key_w=0.75, hl=F("#8dbbe0"), head="#d3e3f2", region="#7f97ad",
            dim="#4a5a6a", ghost="#24405e"),
)

class Svg:
    def __init__(self, width, height, S, uid):
        self.w, self.h, self.S, self.uid = width, height, S, uid
        self.defs, self.parts, self.over = {}, [], []

    def _attrs(self, attrs):
        out = []
        for key, value in attrs.items():
            if value is None or value is False:
                continue
            if isinstance(value, float):
                value = n(value)
            out.append(f'{key.replace("_", "-")}="{value}"')
        return " ".join(out)

    def el(self, tag, attrs, content=None, over=False):
        body = f"<{tag} {self._attrs(attrs)}"
        body += "/>" if content is None else f">{content}</{tag}>"
        (self.over if over else self.parts).append(body)

    def line(self, x1, y1, x2, y2, stroke, width=0.75, dash=None, nc=False, cap=None, over=False):
        self.el("line", dict(x1=float(x1), y1=float(y1), x2=float(x2), y2=float(y2),
                             stroke=stroke, stroke_width=float(width), stroke_dasharray=dash,
                             stroke_linecap=cap, data_nc="1" if nc else None), over=over)

    def rect(self, x, y, w, h, fill="none", stroke=None, width=0.75, dash=None, nc=False,
             over=False):
        self.el("rect", dict(x=float(x), y=float(y), width=float(w), height=float(h), fill=fill,
                             stroke=stroke, stroke_width=float(width) if stroke else None,
                             stroke_dasharray=dash, data_nc="1" if nc else None), over=over)

    def path(self, d, fill="none", stroke=None, width=0.75, dash=None, nc=False, join="miter",
             over=False, cap=None):
        self.el("path", dict(d=d, fill=fill, stroke=stroke,
                             stroke_width=float(width) if stroke else None,
                             stroke_dasharray=dash, stroke_linejoin=join if stroke else None,
                             stroke_linecap=cap, data_nc="1" if nc else None), over=over)

    def poly(self, pts, fill="none", stroke=None, width=0.75, dash=None, nc=False, over=False):
        self.el("polygon", dict(points=" ".join(f"{n(x)},{n(y)}" for x, y in pts), fill=fill,
                                stroke=stroke, stroke_width=float(width) if stroke else None,
                                stroke_dasharray=dash, stroke_linejoin="miter",
                                data_nc="1" if nc else None), over=over)

    def circle(self, cx, cy, r, fill="none", stroke=None, width=0.75, nc=True, over=False):
        self.el("circle", dict(cx=float(cx), cy=float(cy), r=float(r), fill=fill, stroke=stroke,
                               stroke_width=float(width) if stroke else None,
                               data_nc="1" if nc else None), over=over)

    def text(self, x, y, s, size=FS_S, anchor="start", fill=None, weight=None, italic=False,
             rotate=None, over=True):
        tr = f"rotate({n(rotate)} {n(x)} {n(y)})" if rotate else None
        self.el("text", dict(x=float(x), y=float(y), font_size=float(size), text_anchor=anchor,
                             fill=fill or self.S["ink"], font_weight=weight,
                             font_style="italic" if italic else None, transform=tr),
                escape(str(s)), over=over)

    def tw(self, s, size=FS_S, bold=False):
        return tw(s, size, self.S["face"], bold)

    # ---- fills ---------------------------------------------------------------
    def fill(self, spec):
        if spec.get("pattern"):
            return self.pattern(spec["pattern"])
        return spec["fill"]

    def pattern(self, name):
        pid = f"{self.uid}-{name}"
        if pid not in self.defs:
            if name == "hatch":            # dense 45 degree hatch, for bars
                body = ('<rect width="3.2" height="3.2" fill="#fff"/>'
                        '<line x1="0" y1="0" x2="0" y2="3.2" stroke="#000" stroke-width="0.8"/>')
                size, rot = 3.2, 45
            elif name == "hatch_l":        # light hatch, for highlighted diagram cells
                body = ('<rect width="3" height="3" fill="#fff"/>'
                        '<line x1="0" y1="0" x2="0" y2="3" stroke="#000" stroke-width="0.45"/>')
                size, rot = 3, 45
            else:
                raise KeyError(name)
            self.defs[pid] = (f'<pattern id="{pid}" patternUnits="userSpaceOnUse" '
                              f'width="{size}" height="{size}" patternTransform="rotate({rot})">'
                              f"{body}</pattern>")
        return f"url(#{pid})"

    def render(self, label, crop=0):
        defs = f"<defs>{''.join(self.defs.values())}</defs>" if self.defs else ""
        h = self.h - crop
        body = "".join(self.parts) + "".join(self.over)
        if crop:
            body = f'<g transform="translate(0 {n(-crop)})">{body}</g>'
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{n(self.w)}" '
                f'height="{n(h)}" viewBox="0 0 {n(self.w)} {n(h)}" '
                f'font-family="{escape(self.S["font"], {chr(34): "&quot;"})}" role="img" '
                f'aria-label="{escape(label)}">'
                f'<rect width="100%" height="100%" fill="#ffffff" data-nc="1"/>{defs}'
                f'{body}</svg>\n')


# --------------------------------------------------------------------------
# Chart pieces
# --------------------------------------------------------------------------
def marker(svg, kind, x, y, r, colour, filled, over=False):
    fill = colour if filled else "#ffffff"
    sw = 0.8
    if kind == "o":
        svg.circle(x, y, r, fill=fill, stroke=colour, width=sw, over=over)
    elif kind == "s":
        a = r * 0.9
        svg.rect(x - a, y - a, 2 * a, 2 * a, fill=fill, stroke=colour, width=sw, nc=True, over=over)
    elif kind in ("^", "v"):
        a = r * 1.2
        s = -1 if kind == "^" else 1
        svg.poly([(x, y + s * a), (x - a * 0.95, y - s * a * 0.6), (x + a * 0.95, y - s * a * 0.6)],
                 fill=fill, stroke=colour, width=sw, nc=True, over=over)
    elif kind == "D":
        a = r * 1.2
        svg.poly([(x, y - a), (x + a * 0.8, y), (x, y + a), (x - a * 0.8, y)], fill=fill,
                 stroke=colour, width=sw, nc=True, over=over)
    elif kind == "x":
        a = r * 0.85
        svg.path(f"M{n(x - a)},{n(y - a)} L{n(x + a)},{n(y + a)} M{n(x - a)},{n(y + a)} "
                 f"L{n(x + a)},{n(y - a)}", stroke=colour, width=1.0, nc=True, over=over)


def legend(svg, S, entries, cx, top, max_w, fig_w):
    """One centred row (wrapping if needed) of legend entries; returns its height."""
    fs, gap = FS_S, 9
    items = []
    for name, kind, spec in entries:
        sw = 10 if kind == "bar" else 18
        items.append((name, kind, spec, sw, sw + 3 + svg.tw(name, fs)))
    rows, row, width = [], [], 0
    for it in items:
        need = it[4] + (gap if row else 0)
        if row and width + need > max_w - 8:
            rows.append((row, width))
            row, width = [], 0
            need = it[4]
        row.append(it)
        width += need
    rows.append((row, width))
    rh = fs * 1.35
    pad = 3 if S["legend_frame"] else 0
    total_h = rh * len(rows) + 2 * pad
    fw = max(w for _, w in rows) + 2 * pad + 6
    cx = min(max(cx, fw / 2 + 2), fig_w - fw / 2 - 2)     # keep the legend inside the figure
    if S["legend_frame"]:
        svg.rect(cx - fw / 2, top, fw, total_h, fill="#fff", stroke=S["axis"], width=0.6)
    y = top + pad
    for row, width in rows:
        x = cx - width / 2
        mid = y + rh / 2
        for name, kind, spec, sw, w in row:
            if kind == "bar":
                svg.rect(x, mid - 3.5, sw, 7, fill=svg.fill(spec), stroke=S["edge"],
                         width=S["edge_w"], nc=True)
            else:
                svg.line(x, mid, x + sw, mid, spec["colour"], spec["width"],
                         dash=spec["dash"] or None, nc=True)
                marker(svg, spec["marker"], x + sw / 2, mid, spec["size"], spec["colour"],
                       spec["filled"])
            svg.text(x + sw + 3, mid + 0.35 * fs, name, fs, fill=S["ink"])
            x += w + gap
        y += rh
    return total_h


def y_axis(svg, S, x0, x1, y0, y1, ticks, y_of, fmt, minor=()):
    fs = FS_S
    gap = {"in": 3, "out": 5.5, None: 4}[S["ticks"]]
    for t in ticks:
        y = y_of(t)
        if S["grid"] and abs(y - y1) > 0.5:
            svg.line(x0, y, x1, y, S["grid"], 0.5, nc=True)
        if S["ticks"] == "in":
            svg.line(x0, y, x0 + 3, y, S["axis"], S["axis_w"])
            svg.line(x1, y, x1 - 3, y, S["axis"], S["axis_w"])
        elif S["ticks"] == "out":
            svg.line(x0 - 3, y, x0, y, S["axis"], S["axis_w"])
        svg.text(x0 - gap, y + 0.35 * fs, fmt(t), fs, "end", fill=S["ink"])
    for t in minor:
        y = y_of(t)
        if S["ticks"] == "in":
            svg.line(x0, y, x0 + 1.8, y, S["axis"], 0.6)
            svg.line(x1, y, x1 - 1.8, y, S["axis"], 0.6)
        elif S["ticks"] == "out":
            svg.line(x0 - 1.8, y, x0, y, S["axis"], 0.6)
    return gap


def spines(svg, S, x0, x1, y0, y1):
    w = S["axis_w"]
    if S["frame"] == "box":
        svg.rect(x0, y0, x1 - x0, y1 - y0, fill="none", stroke=S["axis"], width=w)
    elif S["frame"] == "open":
        svg.path(f"M{n(x0)},{n(y0)} V{n(y1)} H{n(x1)}", stroke=S["axis"], width=w)
    else:
        svg.line(x0, y1, x1, y1, S["axis"], w)


class Dg:
    def __init__(self, width, height, S, uid):
        self.svg = Svg(width, height, S, uid)
        self.S, self.G = S, S["dg"]

    # text ---------------------------------------------------------------------
    def t(self, x, y, s, size=FS_S, anchor="middle", italic=False, colour=None, rotate=None,
          weight=None):
        """y is the vertical centre of the text."""
        self.svg.text(x, y + 0.35 * size, s, size, anchor, fill=colour or self.G["text"],
                      italic=italic, rotate=rotate, weight=weight)

    def lines(self, cx, cy, rows):
        """Centred block of (text, size[, italic]) rows."""
        heights = [r[1] * 1.18 for r in rows]
        y = cy - sum(heights) / 2
        for r, h in zip(rows, heights):
            self.t(cx, y + h / 2, r[0], r[1], italic=len(r) > 2 and r[2])
            y += h

    # shapes -------------------------------------------------------------------
    def kind_fill(self, kind):
        G = self.G
        if kind == "key":
            return G["key"], G["key_w"]
        if kind == "hl":
            return self.svg.fill(G["hl"]), 0.75
        if kind == "white":
            return "#ffffff", 0.75
        return G["box"], 0.75

    def box(self, x, y, w, h, rows=(), kind="plain", dash=None):
        fill, sw = self.kind_fill(kind)
        self.svg.rect(x, y, w, h, fill=fill, stroke=self.G["stroke"], width=sw, dash=dash)
        if rows:
            self.lines(x + w / 2, y + h / 2, [(r, FS_M) if isinstance(r, str) else r for r in rows])

    def region(self, x, y, w, h, label=None, anchor="start"):
        self.svg.rect(x, y, w, h, fill="none", stroke=self.G["region"], width=0.6, dash="3 2")
        if label:
            self.t(x + 5 if anchor == "start" else x + w / 2, y + 8, label, FS_S, anchor,
                   italic=True)

    def vsep(self, x, y0, y1):
        self.svg.line(x, y0, x, y1, self.G["region"], 0.6, dash="3 2", nc=True)

    def table(self, x, y, cols, nrows, rh, kind="key", head_h=11, shade=(), cells=None,
              header=True):
        """A slotted structure: columns (width, header), nrows entries of height rh."""
        G = self.G
        w = sum(c[0] for c in cols)
        fill, sw = self.kind_fill(kind)
        top = y
        if header:
            self.svg.rect(x, y, w, head_h, fill=G["head"] if kind == "key" else G["box"],
                          stroke=G["stroke"], width=0.75)
            cx = x
            for cw, name in cols:
                if name:
                    self.t(cx + cw / 2, y + head_h / 2, name, FS_S)
                cx += cw
            top = y + head_h
        self.svg.rect(x, top, w, nrows * rh, fill=fill, stroke=None)
        hl = self.svg.fill(G["hl"])
        for r in shade:
            self.svg.rect(x, top + r * rh, w, rh, fill=hl, stroke=None, nc=True)
        for r in range(1, nrows):
            self.svg.line(x, top + r * rh, x + w, top + r * rh, G["stroke"], 0.4, nc=True)
        cx = x
        for cw, _ in cols[:-1]:
            cx += cw
            self.svg.line(cx, y if header else top, cx, top + nrows * rh, G["stroke"], 0.4,
                          nc=True)
        self.svg.rect(x, y, w, top - y + nrows * rh, fill="none", stroke=G["stroke"], width=sw)
        if cells:
            for (r, c), text in cells.items():
                cx = x + sum(cc[0] for cc in cols[:c])
                self.t(cx + cols[c][0] / 2, top + r * rh + rh / 2, text, FS_S * 0.9)
        return dict(x=x, y=y, w=w, top=top, bottom=top + nrows * rh, rh=rh,
                    row=lambda r: top + r * rh + rh / 2)

    def head(self, x, y, dx, dy, colour=None):
        """Filled arrowhead with its tip at (x, y), pointing along (dx, dy)."""
        length, half = 5.0, 2.1
        d = math.hypot(dx, dy) or 1
        ux, uy = dx / d, dy / d
        bx, by = x - ux * length, y - uy * length
        self.svg.poly([(x, y), (bx - uy * half, by + ux * half), (bx + uy * half, by - ux * half)],
                      fill=colour or self.G["wire"], stroke=None, nc=True)

    def wire(self, pts, end=True, start=False, dash=None, width=0.75, colour=None, nc=False):
        colour = colour or self.G["wire"]
        pts = [tuple(map(float, p)) for p in pts]
        draw = list(pts)
        if end:
            (ax, ay), (bx, by) = pts[-2], pts[-1]
            d = math.hypot(bx - ax, by - ay)
            draw[-1] = (bx - (bx - ax) / d * 4.2, by - (by - ay) / d * 4.2)
        if start:
            (ax, ay), (bx, by) = pts[1], pts[0]
            d = math.hypot(bx - ax, by - ay)
            draw[0] = (bx - (bx - ax) / d * 4.2, by - (by - ay) / d * 4.2)
        d = " ".join(f"{'M' if i == 0 else 'L'}{n(x)},{n(y)}" for i, (x, y) in enumerate(draw))
        self.svg.path(d, stroke=colour, width=width, dash=dash, nc=nc)
        if end:
            (ax, ay), (bx, by) = pts[-2], pts[-1]
            self.head(bx, by, bx - ax, by - ay, colour)
        if start:
            (ax, ay), (bx, by) = pts[1], pts[0]
            self.head(bx, by, bx - ax, by - ay, colour)

    def bus(self, pts, width=2.4):
        d = " ".join(f"{'M' if i == 0 else 'L'}{n(x)},{n(y)}" for i, (x, y) in enumerate(pts))
        self.svg.path(d, stroke=self.G["wire"], width=width, cap="square")

    def dot(self, x, y, r=1.7):
        self.svg.circle(x, y, r, fill=self.G["wire"])

    def alu(self, x, y, w, h, label, dash=None):
        """ALU symbol pointing right; operand inputs at y+h/4 and y+3h/4."""
        pts = [(x, y), (x + w, y + h * 0.28), (x + w, y + h * 0.72), (x, y + h),
               (x, y + h * 0.6), (x + w * 0.22, y + h * 0.5), (x, y + h * 0.4)]
        self.svg.poly(pts, fill=self.G["box"], stroke=self.G["stroke"], width=0.75, dash=dash)
        self.t(x + w * 0.58, y + h / 2, label, FS_S)

    def register(self, x, y, w, h, label):
        self.box(x, y, w, h, [(label, FS_S)], kind="white" if self.S["key"] != "C" else "plain")
        c = x + 9
        self.svg.path(f"M{n(c - 3)},{n(y + h)} L{n(c)},{n(y + h - 3.5)} L{n(c + 3)},{n(y + h)}",
                      stroke=self.G["stroke"], width=0.6, nc=True)

    def comparator(self, cx, cy, r=7):
        self.svg.circle(cx, cy, r, fill=self.G["box"], stroke=self.G["stroke"], width=0.75,
                        nc=False)
        self.svg.text(cx, cy + 0.36 * FS_M, "=", FS_M, "middle", fill=self.G["text"])

    def and_down(self, cx, top, w=16, h=14):
        r = w / 2
        d = (f"M{n(cx - r)},{n(top)} H{n(cx + r)} V{n(top + h - r)} "
             f"A{n(r)},{n(r)} 0 0 1 {n(cx - r)},{n(top + h - r)} Z")
        self.svg.path(d, fill=self.G["box"], stroke=self.G["stroke"], width=0.75, nc=True)
        return (cx, top + h)

    def or_down(self, cx, top, w=18, h=15):
        r = w / 2
        d = (f"M{n(cx - r)},{n(top)} Q{n(cx)},{n(top + 4)} {n(cx + r)},{n(top)} "
             f"Q{n(cx + r)},{n(top + h * 0.7)} {n(cx)},{n(top + h)} "
             f"Q{n(cx - r)},{n(top + h * 0.7)} {n(cx - r)},{n(top)} Z")
        self.svg.path(d, fill=self.G["box"], stroke=self.G["stroke"], width=0.75, nc=True)
        return (cx, top + h)

    def tristate_down(self, cx, top, w=14, h=12):
        self.svg.poly([(cx - w / 2, top), (cx + w / 2, top), (cx, top + h)], fill=self.G["box"],
                      stroke=self.G["stroke"], width=0.75, nc=True)
        return (cx, top + h)

    def mux_down(self, cx, top, w_top=30, w_bot=18, h=13):
        self.svg.poly([(cx - w_top / 2, top), (cx + w_top / 2, top), (cx + w_bot / 2, top + h),
                       (cx - w_bot / 2, top + h)], fill=self.G["box"], stroke=self.G["stroke"],
                      width=0.75, nc=True)

    def diamond(self, cx, cy, w, h, rows):
        self.svg.poly([(cx, cy - h / 2), (cx + w / 2, cy), (cx, cy + h / 2), (cx - w / 2, cy)],
                      fill=self.G["box"], stroke=self.G["stroke"], width=0.75, nc=True)
        self.lines(cx, cy, rows)

    def para(self, x, y, w, h, rows, slant=7):
        self.svg.poly([(x + slant, y), (x + w, y), (x + w - slant, y + h), (x, y + h)],
                      fill=self.G["box"], stroke=self.G["stroke"], width=0.75, nc=True)
        self.lines(x + w / 2, y + h / 2, rows)

    def render(self, label, crop=0):
        return self.svg.render(label, crop)
