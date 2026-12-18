#!/usr/bin/env python3
"""svgplot - the project's charts, in the paper style of figstyle.py.

A figure is one or more panels under a single legend row, SINGLE or DOUBLE
column wide, with no title: its caption carries what a title would. Each
panel kind (vertical bars, lines, horizontal bars, stacked horizontal bars)
draws itself into a box; `figure` lays the boxes out in a grid, adds the
legend, shared axis titles and the (a), (b) labels, and returns SVG text.
Every machine and series has one look (FILL, STROKE) in every figure.
"""

import math
from xml.sax.saxutils import escape

from figstyle import (DOUBLE, FS_M, FS_S, SINGLE, STYLE, F, L, Svg, legend, marker, n, spines,
                      tw, y_axis)

S = STYLE
__all__ = ["SINGLE", "DOUBLE", "FILL", "STROKE", "ONE", "ONE_LINE", "ticks", "fmt", "gutter",
           "label_width", "bars", "lines", "hbars", "hstack", "figure", "save"]

# --------------------------------------------------------------------------
# One look per machine and per series. Grey is a baseline or a bound, the
# darkest blue the configuration a figure is about.
# --------------------------------------------------------------------------
FILL = {
    **S["cfg"],                                   # nocache, dm, pf-stride, ooo-32, ss
    "2way": F("#9ecae1"), "bp1": F("#4292c6"), "bp2": F("#08519c"),
    "pf-next": F("#c6dbef"),
    "h-l2": F("#08306b"), "h-incl": F("#4292c6"),
    "opt": F("#969696"), "lru": F("#08306b"), "fifo": F("#6baed6"), "random": F("#c6dbef"),
    "plru": F("#2171b5"),
    "wt": F("#c6dbef"), "wt-buf": F("#6baed6"), "wt-merge": F("#2171b5"),
    "wb-na-merge": F("#08306b"),
    "w-wt-a": F("#9ecae1"), "w-wb-na": F("#4292c6"), "w-wt-na": F("#08306b"),
    # associativity, as in the lines of STROKE
    1: F(S["ways"][0]["colour"]), 2: F(S["ways"][1]["colour"]), 4: F(S["ways"][2]["colour"]),
    8: F(S["ways"][3]["colour"]), "full": F(S["ways"][4]["colour"]),
    # the three kinds of miss
    "compulsory": F("#bdbdbd"), "capacity": F("#6baed6"), "conflict": F("#08306b"),
}
STROKE = {**dict(zip((1, 2, 4, 8, "full", "opt"), S["ways"])),
          **dict(zip(("h-l1", "h-l2", "h-incl"), S["stairs"]))}
ONE = F("#2171b5")                                 # the only series of a chart
ONE_LINE = L("#2171b5", "o", True)
REF_DASH = "3 2"


# --------------------------------------------------------------------------
# Scales and tick labels
# --------------------------------------------------------------------------
def ticks(hi, lo=0.0, count=4):
    """Round tick values from at or below `lo` to at or above `hi`."""
    if hi <= lo:
        hi = lo + (abs(lo) or 1)
    raw = (hi - lo) / count
    power = 10 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw - 1e-12)
    out = [round(math.floor(lo / step + 1e-9) * step, 10)]
    while out[-1] < hi - 1e-9:
        out.append(round(out[-1] + step, 10))
    return out


def fmt(values, scale=1, suffix=""):
    """A formatter that prints every one of `values` (times `scale`) with the
    fewest decimals that tell them apart."""
    for places in range(4):
        if all(abs(round(v * scale, places) - v * scale) < 1e-9 for v in values):
            break

    def show(v):
        return f"{v * scale:,.{places}f}" + suffix
    return show


def _tw(text, size=FS_S):
    return tw(text, size, S["face"])


def _scale(lo, hi, a, b, log=False):
    """Map [lo, hi] onto pixels [a, b]."""
    if log:
        return lambda v: a + (b - a) * (math.log(v) - math.log(lo)) / (math.log(hi) - math.log(lo))
    return lambda v: a + (b - a) * (v - lo) / (hi - lo)


def gutter(yticks, yfmt, ytitle):
    """Room left of a plot for its tick labels and, if any, its axis title."""
    return (FS_M + 9 if ytitle else 0) + max(_tw(yfmt(t)) for t in yticks) + 4


def _ytitle(svg, left, y0, y1, title):
    """A vertical axis title whose glyphs start at `left`."""
    svg.text(left + 2 + FS_M * 0.8, (y0 + y1) / 2, title, FS_M, "middle", fill=S["ink"], rotate=-90)


TOP = FS_S * 0.5            # room above a plot for its top tick label


def _label(svg, x, y, text, anchor="middle", fill=None, rotate=None):
    """A value label, haloed in white so that a reference line it sits on
    stays out of its way."""
    tr = f"rotate({n(rotate)} {n(x)} {n(y)})" if rotate else None
    svg.el("text", dict(x=float(x), y=float(y), font_size=float(FS_S), text_anchor=anchor,
                        fill=fill or S["ink"], stroke="#ffffff", stroke_width=2.4,
                        stroke_linejoin="round", paint_order="stroke", transform=tr),
           escape(str(text)), over=True)


def _ref(svg, x0, y0, x1, y1):
    """A reference value (1.00, 1 per cycle): a dashed line over the data."""
    svg.line(x0, y0, x1, y1, S["axis"], 0.6, dash=REF_DASH, nc=True, over=True)


def _x_labels_height(groups, rotate):
    if rotate:
        a = math.radians(abs(rotate))
        return max(_tw(g.replace("\n", " ")) * math.sin(a) + FS_S * math.cos(a)
                   for g in groups) + 7
    return max(len(g.split("\n")) for g in groups) * FS_S * 1.15 + 4


# --------------------------------------------------------------------------
# Panels: each draws itself into box = (left, top, right, bottom)
# --------------------------------------------------------------------------
def bars(svg, box, groups, series, yticks, yfmt, ytitle=None, *, sep_before=None, weights=None,
         value_labels=None, vl_rotate=False, rotate=0, frac=0.8, ref=None, left=None):
    """Grouped vertical bars from 0. series: (name, values, fill or a fill per
    group); value_labels(g, s, value) -> lines of text above that bar, or
    None; sep_before: index of a group set apart (gmean) by a dashed line."""
    bx0, by0, bx1, by1 = box
    x0 = bx0 + (left if left is not None else gutter(yticks, yfmt, ytitle))
    x1 = bx1
    weights = weights or [1] * len(groups)
    if rotate:                  # the first label, slanting left, stays in the box
        a = math.radians(abs(rotate))
        reach = _tw(groups[0].replace("\n", " ")) * math.cos(a) + FS_S * math.sin(a)
        x0 = max(x0, (bx0 + reach - x1 * weights[0] / 2 / sum(weights))
                 / (1 - weights[0] / 2 / sum(weights)))
    y0, y1 = by0 + TOP, by1 - _x_labels_height(groups, rotate)
    y_of = _scale(yticks[0], yticks[-1], y1, y0)
    y_axis(svg, S, x0, x1, y0, y1, yticks, y_of, yfmt)
    unit = (x1 - x0) / sum(weights)
    starts = [x0 + unit * sum(weights[:g]) for g in range(len(groups))]
    labels = []
    for g, group in enumerate(groups):
        slot = unit * weights[g]
        inner = unit * frac * min(weights[g], 1) + unit * (weights[g] - 1) * 0.9
        bw = inner / len(series)
        gx = starts[g] + (slot - inner) / 2
        for s, (_, values, spec) in enumerate(series):
            v = values[g]
            bx, by = gx + s * bw, y_of(v)
            fill = spec[g] if isinstance(spec, list) else spec
            svg.rect(bx, by, bw, y1 - by, fill=svg.fill(fill), stroke=S["edge"],
                     width=S["edge_w"])
            text = value_labels(g, s, v) if value_labels else None
            if text:
                labels.append((bx + bw / 2, by, text))
        cx = starts[g] + slot / 2
        if rotate:
            svg.text(cx + 2, y1 + 8, group.replace("\n", " "), FS_S, "end", fill=S["ink"],
                     rotate=rotate)
        else:
            for i, part in enumerate(group.split("\n")):
                svg.text(cx, y1 + 3 + FS_S * (0.85 + 1.15 * i), part, FS_S, "middle",
                         fill=S["ink"])
    if sep_before is not None:
        sx = starts[sep_before]
        svg.line(sx, y0, sx, y1, S["axis"], 0.6, dash=S["sep_dash"], nc=True)
    if ref is not None:
        _ref(svg, x0, y_of(ref), x1, y_of(ref))
    spines(svg, S, x0, x1, y0, y1)
    for cx, by, text in labels:
        if vl_rotate:
            _label(svg, cx + 0.35 * FS_S, by - 2.5, text[0], "start", rotate=-90)
            continue
        y = by - 2.5 - FS_S * 1.1 * (len(text) - 1)
        for i, part in enumerate(text):
            _label(svg, cx, y + FS_S * 1.1 * i, part, fill=S["muted"] if i else S["ink"])
    if ytitle:
        _ytitle(svg, bx0, y0, y1, ytitle)
    return dict(x0=x0, x1=x1, y0=y0, y1=y1, y_of=y_of, starts=starts, unit=unit)


def lines(svg, box, xlabels, series, yticks, yfmt, ytitle=None, xtitle=None, *, log=False,
          minor=(), ref=None, annotate=None, xpad=10, left=None):
    """Lines with a marker at each of the evenly spaced x positions.
    series: (name, values, line style). annotate(svg, geometry, layer) draws
    extra marks "under" or "over" the data."""
    bx0, by0, bx1, by1 = box
    x0 = bx0 + (left if left is not None else gutter(yticks, yfmt, ytitle))
    x1 = bx1 - 1
    # the first and last x labels stay clear of the tick labels and the box
    xpad = max(xpad, _tw(xlabels[0]) / 2 + 1, _tw(xlabels[-1]) / 2)
    y0 = by0 + TOP
    y1 = by1 - (FS_S + 8) - (FS_M + 4 if xtitle else 0)
    y_of = _scale(yticks[0], yticks[-1], y1, y0, log)

    def x_of(i):
        return x0 + xpad + (x1 - x0 - 2 * xpad) * i / (len(xlabels) - 1)

    y_axis(svg, S, x0, x1, y0, y1, yticks, y_of, yfmt, minor)
    for i, label in enumerate(xlabels):
        svg.text(x_of(i), y1 + 5 + FS_S * 0.85, label, FS_S, "middle", fill=S["ink"])
    if xtitle:
        svg.text((x0 + x1) / 2, by1 - 2.5, xtitle, FS_M, "middle", fill=S["ink"])
    if ytitle:
        _ytitle(svg, bx0, y0, y1, ytitle)
    geo = dict(x0=x0, x1=x1, y0=y0, y1=y1, x_of=x_of, y_of=y_of)
    if annotate:
        annotate(svg, geo, "under")
    if ref is not None:
        _ref(svg, x0, y_of(ref), x1, y_of(ref))
    for _, values, sp in series:
        d = " ".join(f"{'M' if i == 0 else 'L'}{n(x_of(i))},{n(y_of(v))}"
                     for i, v in enumerate(values))
        svg.path(d, stroke=sp["colour"], width=sp["width"], dash=sp["dash"] or None, nc=True,
                 join="round")
    for _, values, sp in series:
        for i, v in enumerate(values):
            marker(svg, sp["marker"], x_of(i), y_of(v), sp["size"], sp["colour"], sp["filled"])
    spines(svg, S, x0, x1, y0, y1)
    if annotate:
        annotate(svg, geo, "over")
    return geo


def _x_axis(svg, x0, x1, y0, y1, xticks, x_of, xfmt, xtitle, bottom):
    """The value axis of a horizontal chart: a baseline at x0, light
    gridlines, tick labels underneath."""
    for t in xticks:
        x = x_of(t)
        if abs(x - x0) > 0.5:
            svg.line(x, y0, x, y1, S["grid"], 0.5, nc=True)
        svg.text(x, y1 + 2 + FS_S * 0.85, xfmt(t), FS_S, "middle", fill=S["ink"])
    svg.line(x0, y0, x0, y1, S["axis"], S["axis_w"])
    if xtitle:
        svg.text((x0 + x1) / 2, bottom - 2.5, xtitle, FS_M, "middle", fill=S["ink"])


def _row_labels(svg, rows, x, y_of_row):
    for r, label in enumerate(rows):
        svg.text(x, y_of_row(r) + 0.35 * FS_S, label, FS_S, "end", fill=S["ink"])


def label_width(rows):
    return max(_tw(r) for r in rows) + 6


def hbars(svg, box, rows, xticks, xfmt, xtitle=None, *, value_fmt=None, ref=None, label_w=None,
          tail=None, thick=0.62):
    """One horizontal bar per row from 0, its value at the tip.
    rows: (label, value, fill)."""
    bx0, by0, bx1, by1 = box
    label_w = label_w if label_w is not None else label_width([r[0] for r in rows])
    x0 = bx0 + label_w
    if tail is None:
        tail = max(_tw(value_fmt(r[1])) for r in rows) + 5 if value_fmt else 0
    x1 = bx1 - max(tail, _tw(xfmt(xticks[-1])) / 2 + 1)
    y0, y1 = by0, by1 - (FS_S + 5) - (FS_M + 2 if xtitle else 0)
    x_of = _scale(xticks[0], xticks[-1], x0, x1)
    pitch = (y1 - y0) / len(rows)

    def mid(r):
        return y0 + pitch * (r + 0.5)

    _x_axis(svg, x0, x1, y0, y1, xticks, x_of, xfmt, xtitle, by1)
    _row_labels(svg, [r[0] for r in rows], x0 - 4, mid)
    h = pitch * thick
    for r, (_, value, spec) in enumerate(rows):
        svg.rect(x0, mid(r) - h / 2, x_of(value) - x0, h, fill=svg.fill(spec), stroke=S["edge"],
                 width=S["edge_w"])
        if value_fmt:
            _label(svg, x_of(value) + 3, mid(r) + 0.35 * FS_S, value_fmt(value), "start")
    if ref is not None:
        _ref(svg, x_of(ref), y0, x_of(ref), y1)
    return dict(x0=x0, x1=x1, y0=y0, y1=y1, x_of=x_of, mid=mid)


def hstack(svg, box, rows, parts, xticks, xfmt, xtitle=None, *, label_w=None, thick=0.66):
    """Stacked horizontal bars, one per row; parts: (name, values, fill),
    the first at the left."""
    bx0, by0, bx1, by1 = box
    label_w = label_w if label_w is not None else label_width(rows)
    x0 = bx0 + label_w
    x1 = bx1 - _tw(xfmt(xticks[-1])) / 2 - 1
    y0, y1 = by0, by1 - (FS_S + 5) - (FS_M + 2 if xtitle else 0)
    x_of = _scale(xticks[0], xticks[-1], x0, x1)
    pitch = (y1 - y0) / len(rows)

    def mid(r):
        return y0 + pitch * (r + 0.5)

    _x_axis(svg, x0, x1, y0, y1, xticks, x_of, xfmt, xtitle, by1)
    if label_w:
        _row_labels(svg, rows, x0 - 4, mid)
    h = pitch * thick
    for r in range(len(rows)):
        before = 0
        for _, values, spec in parts:
            if values[r] > 0:
                svg.rect(x_of(before), mid(r) - h / 2, x_of(before + values[r]) - x_of(before), h,
                         fill=svg.fill(spec), stroke=S["edge"], width=S["edge_w"])
            before += values[r]
    return dict(x0=x0, x1=x1, y0=y0, y1=y1, x_of=x_of, mid=mid)


# --------------------------------------------------------------------------
# Figures
# --------------------------------------------------------------------------
def figure(label, width, cells, height, *, cols=1, widths=None, legend_entries=(), heads=None,
           subs=None, ytitle=None, xtitle=None, gap_x=14, gap_y=8):
    """Lay out panels in a grid and return the SVG text.

    cells: one draw(svg, box) per panel, returning its geometry (at least
    x0, x1 of the plot); height: of each box, or a list with the height of
    each row;
    widths: relative widths of the columns; legend_entries: (name, "bar" or
    "line", style) for one row on top; heads: a name above each panel
    (small multiples); subs: a label under each panel, "(a) ..."; ytitle,
    xtitle: one axis title for the whole grid."""
    svg = Svg(width, 0, S, "".join(ch for ch in label.lower() if ch.isalnum())[:16])
    top = 3
    if legend_entries:
        top += legend(svg, S, list(legend_entries), width / 2, top, width - 10, width) + 6
    left = FS_M + 10 if ytitle else 0
    widths = widths or [1] * cols
    unit = (width - left - gap_x * (cols - 1)) / sum(widths)
    head_h = FS_S * 1.35 if heads else 0
    sub_h = FS_M + 7 if subs else 0
    rows = math.ceil(len(cells) / cols)
    heights = list(height) if isinstance(height, (list, tuple)) else [height] * rows
    y = top
    for r in range(rows):
        x = left
        for c in range(cols):
            i = r * cols + c
            if i >= len(cells):
                break
            box = (x, y + head_h, x + unit * widths[c], y + head_h + heights[r])
            x = box[2] + gap_x
            geo = cells[i](svg, box)
            if heads:
                svg.text((geo["x0"] + geo["x1"]) / 2, y + FS_S * 0.95, heads[i], FS_S, "middle",
                         fill=S["ink"])
            if subs:
                svg.text((geo["x0"] + geo["x1"]) / 2, box[3] + FS_M + 3,
                         subs[i], FS_M, "middle", fill=S["ink"])
        y += head_h + heights[r] + sub_h + (gap_y if r < rows - 1 else 0)
    if xtitle:
        y += FS_M + 6
        svg.text(left + (width - left) / 2, y - 3, xtitle, FS_M, "middle", fill=S["ink"])
    if ytitle:
        _ytitle(svg, 0, top, y - (FS_M + 6 if xtitle else 0), ytitle)
    svg.h = math.ceil(y + 3)
    return svg.render(label)


def save(path, svg):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(svg)
