#!/usr/bin/env python3
"""The nine block diagrams of the Cache-22 processor, in the paper style.

Standard library only. `build(bugs_total)` returns {file name: SVG text};
`CAPTIONS` holds one formal caption per diagram. The style and the drawing
primitives come from figstyle.py; the few primitives only these diagrams need
(right-pointing muxes, pipeline-register bars, state circles, curved arrows)
are in `D` below. figures.py wires them in and previews them
(`python tools/figures.py --preview DIR --only diagrams`).
"""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from figstyle import STYLE, Dg, FS_M, FS_S, DOUBLE, n  # noqa: E402

IT = dict(italic=True)


# --------------------------------------------------------------------------
# Diagram-only primitives
# --------------------------------------------------------------------------
class D(Dg):
    def __init__(self, width, height, uid):
        super().__init__(width, height, STYLE, uid)

    def it(self, x, y, s, anchor="middle", size=FS_S):
        self.t(x, y, s, size, anchor, italic=True)

    def mux_r(self, x, ys, w=10, pad=6, dash=None):
        """Mux pointing right; data inputs enter the left edge at the given ys.
        Returns the output point on the right edge."""
        top, bot = min(ys) - pad, max(ys) + pad
        inset = (bot - top) * 0.22
        self.svg.poly([(x, top), (x + w, top + inset), (x + w, bot - inset), (x, bot)],
                      fill=self.G["box"], stroke=self.G["stroke"], width=0.75, nc=True,
                      dash=dash)
        return (x + w, (top + bot) / 2)

    def bar(self, x, y0, y1, label=None, w=6):
        """A pipeline register: a tall thin bar, its name underneath."""
        self.svg.rect(x, y0, w, y1 - y0, fill=self.G["key"], stroke=self.G["stroke"],
                      width=0.75)
        if label:
            self.t(x + w / 2, y1 + 8, label, FS_S)

    def state(self, cx, cy, r, label, kind="plain"):
        fill, _ = self.kind_fill(kind)
        self.svg.circle(cx, cy, r, fill=fill, stroke=self.G["stroke"], width=0.75)
        self.t(cx, cy, label, FS_M)

    def _curve_head(self, p1, c):
        (x1, y1), (cx, cy) = p1, c
        dx, dy = x1 - cx, y1 - cy
        d = math.hypot(dx, dy) or 1
        return (x1 - dx / d * 4.2, y1 - dy / d * 4.2)

    def curve(self, p0, p1, bend, dash=None):
        """Quadratic arrow from p0 to p1, bowed `bend` px to the left of the
        direction of travel. Returns the apex of the curve."""
        (x0, y0), (x1, y1) = p0, p1
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        nx, ny = dy / length, -dx / length
        c = ((x0 + x1) / 2 + nx * bend * 2, (y0 + y1) / 2 + ny * bend * 2)
        end = self._curve_head(p1, c)
        self.svg.path(f"M{n(x0)},{n(y0)} Q{n(c[0])},{n(c[1])} {n(end[0])},{n(end[1])}",
                      stroke=self.G["wire"], width=0.75, dash=dash, nc=True)
        self.head(x1, y1, x1 - c[0], y1 - c[1])
        return (0.25 * x0 + 0.5 * c[0] + 0.25 * x1, 0.25 * y0 + 0.5 * c[1] + 0.25 * y1)

    def loop(self, cx, cy, r, ang, spread=28, reach=20):
        """Self-loop on a state circle, centred on angle `ang` (degrees, 0 = right,
        90 = down). Returns the outermost point."""
        a1, a2 = math.radians(ang - spread), math.radians(ang + spread)
        p0 = (cx + r * math.cos(a1), cy + r * math.sin(a1))
        p1 = (cx + r * math.cos(a2), cy + r * math.sin(a2))
        c1 = (p0[0] + reach * math.cos(a1), p0[1] + reach * math.sin(a1))
        c2 = (p1[0] + reach * math.cos(a2), p1[1] + reach * math.sin(a2))
        end = self._curve_head(p1, c2)
        self.svg.path(f"M{n(p0[0])},{n(p0[1])} C{n(c1[0])},{n(c1[1])} {n(c2[0])},{n(c2[1])} "
                      f"{n(end[0])},{n(end[1])}", stroke=self.G["wire"], width=0.75, nc=True)
        self.head(p1[0], p1[1], p1[0] - c2[0], p1[1] - c2[1])
        a = math.radians(ang)
        out = r + reach * 0.75
        return (cx + out * math.cos(a), cy + out * math.sin(a))

    def brace(self, x0, x1, y, label, up=False):
        """A thin square bracket under (or over) a span, with a label."""
        h = -3 if up else 3
        self.svg.path(f"M{n(x0)},{n(y - h)} V{n(y)} H{n(x1)} V{n(y - h)}",
                      stroke=self.G["region"], width=0.6, nc=True)
        self.it((x0 + x1) / 2, y + (-7 if up else 7.5), label)


def pt(angle, cx, cy, r):
    a = math.radians(angle)
    return (cx + r * math.cos(a), cy + r * math.sin(a))


# --------------------------------------------------------------------------
# 1. The whole machine
# --------------------------------------------------------------------------
def system():
    W, H = DOUBLE, 300
    d = D(W, H, "system")
    dash = "3 2"

    d.vsep(512, 4, 236)
    d.it(256, 9, "processor (rtl/)")
    d.it(592, 9, "testbench (tb/)")
    d.region(184, 22, 318, 214, "memory subsystem")

    # predictor and core
    d.box(20, 34, 110, 32, [("Branch predictor", FS_M), ("BTB, 64 entries", FS_S)], dash=dash)
    d.box(20, 88, 110, 108, [("Core", FS_M), ("in-order, 5 stages", FS_S),
                             ("or out-of-order,", FS_S), ("1 or 2 wide", FS_S)], kind="key")
    d.wire([(50, 66), (50, 88)])
    d.it(46, 77, "next pc", "end")
    d.wire([(100, 88), (100, 66)])
    d.it(104, 77, "train", "start")

    # first-level caches and their prefetchers
    cx0, cw = 200, 108
    mid = cx0 + cw / 2
    d.box(cx0, 38, cw, 28, [("Prefetcher", FS_M), ("next line", FS_S)], dash=dash)
    d.box(cx0, 84, cw, 36, [("I-cache", FS_M), ("1 KiB", FS_S)])
    d.box(cx0, 138, cw, 60, kind="plain")
    d.lines(mid, 152, [("D-cache", FS_M), ("1 KiB", FS_S)])
    d.box(cx0 + 3, 172, 50, 18, [("Write buf.", FS_S)], kind="white", dash=dash)
    d.box(cx0 + 55, 172, 50, 18, [("Victim buf.", FS_S)], kind="white", dash=dash)
    d.box(cx0, 208, cw, 28, [("Prefetcher", FS_M), ("next line or stride", FS_S)], dash=dash)
    d.wire([(mid, 66), (mid, 84)])
    d.wire([(mid, 208), (mid, 198)])
    d.wire([(130, 102), (cx0, 102)])
    d.it(157, 96, "fetch")
    d.wire([(130, 166), (cx0, 166)])
    d.it(157, 160, "load, store")

    # arbiter, second level, memory
    d.box(332, 104, 58, 50, [("Line", FS_M), ("arbiter", FS_M)], dash=dash)
    d.wire([(cx0 + cw, 102), (320, 102), (320, 118), (332, 118)])
    d.wire([(cx0 + cw, 154), (320, 154), (320, 140), (332, 140)])
    d.box(412, 98, 78, 62, [("L2 cache", FS_M), ("8 KiB, 4-way", FS_S),
                            ("incl. or not", FS_S)], dash=dash)
    d.wire([(390, 129), (412, 129)])
    d.box(528, 98, 128, 62, [("Main memory", FS_M), ("64 KiB", FS_S),
                             ("10 or 50 cycles / line", FS_S)])
    d.wire([(490, 129), (528, 129)])

    # what every run writes for the checks
    d.box(20, 254, 110, 36, [("Commit trace", FS_M), ("vs. golden model", FS_S)])
    d.wire([(75, 196), (75, 254)])
    d.it(80, 225, "commit report", "start")
    d.box(273, 254, 140, 36, [("Cache event logs", FS_M), ("vs. cache model", FS_S)])
    d.wire([(343, 236), (343, 254)])
    d.it(348, 245, "each cache", "start")
    return d.render("The whole machine")


# --------------------------------------------------------------------------
# 2. The in-order core
# --------------------------------------------------------------------------
def core_inorder():
    W, H = DOUBLE, 296
    d = D(W, H, "core-inorder")
    BT, BB = 92, 244                       # pipeline-register bars
    b1, b2, b3, b4 = 170, 300, 480, 590
    FL, RD, TR = 12, 26, 40                # backward channels along the top
    MEMY, WBY = 262, 274                   # forwarding channels along the bottom
    for x, name in ((b1, "IF/ID"), (b2, "ID/EX"), (b3, "EX/MEM"), (b4, "MEM/WB")):
        d.bar(x, BT, BB, name)
    for cx, s in ((85, "IF"), (238, "ID"), (390, "EX"), (535, "MEM"), (630, "WB")):
        d.t(cx, H - 8, s, FS_M)

    # --- IF ---------------------------------------------------------------------
    d.mux_down(50, 92, w_top=48, w_bot=28, h=12)
    d.register(34, 114, 32, 20, "PC")
    d.wire([(50, 104), (50, 114)])
    d.box(92, 54, 60, 30, [("Branch", FS_M), ("predictor", FS_M)])
    d.wire([(66, 124), (b1, 124)], end=False)
    d.dot(122, 124)
    d.wire([(122, 124), (122, 84)])
    d.wire([(92, 66), (66, 66), (66, 92)])
    d.wire([(152, 72), (161, 72), (161, 106), (b1, 106)], end=False)
    d.box(22, 160, 56, 36, [("I-cache", FS_M), ("1 KiB", FS_S)])
    d.wire([(50, 134), (50, 160)])
    d.wire([(78, 178), (b1, 178)], end=False)
    d.it(124, 172, "instr")
    d.it(95, 118, "pc")
    d.wire([(8, 124), (34, 124)])
    d.it(19, 117, "stall")

    # --- backward channels: train, redirect, flush ------------------------------
    d.wire([(400, 98), (400, TR), (138, TR), (138, 54)])
    d.wire([(430, 98), (430, RD), (50, RD), (50, 92)])
    d.wire([(542, 98), (542, FL), (34, FL), (34, 92)])
    d.it(250, FL - 6.5, "flush: trap or mret, to mtvec or mepc")
    d.it(250, RD - 6.5, "redirect: misprediction")
    d.it(250, TR - 6.5, "train")

    # --- ID ----------------------------------------------------------------------
    d.box(196, 50, 70, 22, [("Hazard unit", FS_M)])
    d.wire([(196, 58), (173, 58), (173, BT)])
    d.it(184.5, 52, "stall")
    d.wire([(b1 + 6, 98), (212, 98), (212, 72)])
    d.wire([(b2 + 6, 98), (313, 98), (313, 56), (266, 56)])
    d.wire([(266, 66), (303, 66), (303, BT)])
    d.it(285, 80, "bubble")
    d.box(212, 128, 60, 20, [("Decoder", FS_M)])
    d.wire([(b1 + 6, 178), (212, 178)])
    d.dot(192, 178)
    d.wire([(192, 178), (192, 138), (212, 138)])
    d.box(212, 158, 60, 66, ["Register", "file", ("32 \u00d7 64 b", FS_S)])
    d.wire([(272, 138), (b2, 138)], end=False)
    d.wire([(272, 170), (b2, 170)], end=False)
    d.wire([(272, 210), (b2, 210)], end=False)
    d.wire([(b1 + 6, 106), (b2, 106)], end=False)
    d.wire([(b1 + 6, 124), (b2, 124)], end=False)
    d.it(245, 101, "pred. next pc")
    d.it(245, 119, "pc")
    d.it(286, 133, "imm")
    d.it(286, 165, "rs1")
    d.it(286, 205, "rs2")

    # --- EX ----------------------------------------------------------------------
    d.box(362, 98, 90, 34, [("Branch unit", FS_M)])
    d.wire([(b2 + 6, 106), (362, 106)])
    d.wire([(b2 + 6, 124), (362, 124)])
    d.wire([(b2 + 6, 138), (356, 138), (356, 204), (392, 204)])
    fa = d.mux_r(338, (170, 180, 190))
    fb = d.mux_r(338, (210, 220, 230))
    d.wire([(b2 + 6, 170), (338, 170)])
    d.wire([(b2 + 6, 210), (338, 210)])
    d.wire([fa, (414, 180)])
    d.dot(404, 180)
    d.wire([(404, 180), (404, 132)])
    d.wire([fb, (392, 220)])
    d.dot(370, 220)
    d.wire([(370, 220), (370, 132)])
    d.dot(382, 220)
    d.wire([(382, 220), (382, 236), (b3, 236)], end=False)
    bm = d.mux_r(392, (204, 220), w=8)
    d.wire([bm, (414, 212)])
    d.alu(414, 164, 36, 64, "ALU")
    d.wire([(450, 196), (b3, 196)], end=False)
    # forwarding paths
    d.wire([(508, 196), (508, MEMY), (327, MEMY), (327, 190), (338, 190)])
    d.dot(327, 230)
    d.wire([(327, 230), (338, 230)])
    d.dot(318, WBY)
    d.wire([(318, WBY), (318, 180), (338, 180)])
    d.dot(318, 220)
    d.wire([(318, 220), (338, 220)])

    # --- MEM ---------------------------------------------------------------------
    d.box(498, 98, 82, 30, [("Trap, CSRs", FS_M)])
    d.wire([(b3 + 6, 196), (522, 196)])
    d.dot(508, 196)
    d.wire([(508, 196), (508, 128)])
    d.dot(508, 150)
    d.wire([(508, 150), (b4, 150)], end=False)
    d.wire([(580, 116), (b4, 116)], end=False)
    d.box(522, 182, 56, 60, [("D-cache", FS_M), ("1 KiB", FS_S)])
    d.wire([(b3 + 6, 236), (522, 236)])
    d.wire([(578, 210), (b4, 210)], end=False)

    # --- WB ----------------------------------------------------------------------
    d.wire([(b4 + 6, 116), (604, 116), (604, 140), (612, 140)])
    d.wire([(b4 + 6, 150), (612, 150)])
    d.wire([(b4 + 6, 210), (604, 210), (604, 160), (612, 160)])
    wm = d.mux_r(612, (140, 150, 160), w=8)
    d.wire([wm, (652, 150), (652, WBY), (242, WBY), (242, 224)])
    d.it(247, 236, "rd, value", "start")
    return d.render("The in-order core")


# --------------------------------------------------------------------------
# 3. The out-of-order core (ported from the approved prototype)
# --------------------------------------------------------------------------
def core_ooo():
    W, H = DOUBLE, 312
    d = D(W, H, "ooo")

    d.vsep(204, 6, 262)
    d.vsep(466, 6, 262)
    d.t(102, 9, "in order", FS_S, italic=True)
    d.t(335, 9, "out of order", FS_S, italic=True)
    d.t(568, 9, "in order", FS_S, italic=True)

    # fetch
    d.box(14, 34, 70, 30, [("Branch", FS_M), ("predictor", FS_M)])
    d.register(24, 86, 50, 18, "PC")
    d.box(14, 130, 70, 34, [("I-cache", FS_M), ("1 KiB", FS_S)])
    d.wire([(49, 64), (49, 86)])
    d.t(53, 75, "target", FS_S, "start", **IT)
    d.wire([(49, 104), (49, 130)])

    # decode / rename
    d.t(132, 40, "RAT", FS_M)
    rat = d.table(102, 46, [(24, "reg"), (36, "tag")], 4, 10,
                  cells={(0, 0): "x1", (1, 0): "x2", (2, 0): "\u22ee", (3, 0): "x31",
                         (1, 1): "7", (3, 1): "3"})
    d.box(102, 130, 84, 34, [("Decode,", FS_M), ("rename", FS_M)])
    d.wire([(84, 147), (102, 147)])
    d.wire([(132, 130), (132, rat["bottom"])], start=True)

    # reservation stations and load/store queue
    d.t(222, 41, "Reservation stations", FS_M, "start")
    rs = d.table(222, 46, [(26, "op"), (26, "Qj"), (26, "Vj"), (26, "Qk"), (26, "Vk")], 8, 8,
                 shade=(0, 2, 3, 6))
    d.t(222, 147, "Load/store queue", FS_M, "start")
    lsq = d.table(222, 152, [(26, "L/S"), (52, "addr"), (52, "data")], 8, 8, shade=(2, 3, 4))
    fork = 212
    rs_in = rs["row"](4)
    tail = lsq["row"](5)
    d.wire([(186, 147), (fork, 147), (fork, rs_in), (222, rs_in)])
    d.wire([(fork, 147), (fork, tail), (222, tail)])
    d.dot(fork, 147)
    d.t(198, tail - 6, "tail", FS_S, "middle", **IT)

    # execution
    alu_x, alu_w, alu_h = 378, 40, 30
    for top, dash in ((50, None), (88, "2.5 1.5")):
        d.alu(alu_x, top, alu_w, alu_h, "ALU", dash=dash)
        for f in (0.25, 0.75):
            yy = top + alu_h * f
            d.wire([(352, yy), (alu_x, yy)])
    d.it(398, 126, "width 2")
    d.box(378, 175, 50, 32, [("D-cache", FS_M), ("1 KiB", FS_S)])
    mem_row = lsq["row"](3)
    d.wire([(352, mem_row), (378, mem_row)])

    # common data bus
    riser = 444
    d.bus([(riser, 26), (riser, 250)])
    d.bus([(339, 26), (riser, 26)])
    d.bus([(339, 250), (riser, 250)])
    d.wire([(339, 26), (339, 46)], width=1.4)
    d.wire([(339, 250), (339, lsq["bottom"])], width=1.4)
    for yy, x_from in ((65, alu_x + alu_w), (103, alu_x + alu_w), (191, 428)):
        d.wire([(x_from, yy), (riser, yy)], end=False)
        d.dot(riser, yy, 2.1)
    d.t(riser - 4, 152, "CDB", FS_M, "end")

    # reorder buffer and retirement
    d.t(494, 41, "Reorder buffer", FS_M, "start")
    rob = d.table(494, 46, [(24, "dest"), (32, "value"), (24, "done")], 16, 7,
                  shade=range(3, 11))
    rob_head, rob_tail = rob["row"](3), rob["row"](10)
    d.wire([(riser, 84), (494, 84)], width=1.4)
    d.dot(riser, 84, 2.1)
    d.t(612 + 26, 41, "ARF", FS_M)
    d.table(612, 46, [(20, ""), (32, "value")], 4, 10,
            cells={(0, 0): "x0", (1, 0): "x1", (2, 0): "\u22ee", (3, 0): "x31"})
    d.wire([(574, rob_head), (612, rob_head)])
    d.t(593, rob_head - 5.5, "head", FS_S, "middle", **IT)
    d.t(593, rob_head + 6.5, "retire", FS_S, "middle", **IT)

    # allocation at dispatch, along the bottom
    d.wire([(144, 164), (144, 274), (476, 274), (476, rob_tail), (494, rob_tail)])
    d.t(310, 268, "allocate ROB entry", FS_S, "middle", **IT)
    d.t(485, rob_tail - 6, "tail", FS_S, "middle", **IT)

    # recovery from the head
    d.wire([(534, rob["bottom"]), (534, 292), (6, 292), (6, 95), (24, 95)], dash="3 1.8")
    d.t(270, 302, "flush and redirect fetch (misprediction or trap at the ROB head)", FS_S,
        "middle", **IT)
    return d.render("The out-of-order core")


# --------------------------------------------------------------------------
# 4. The life of one instruction in the out-of-order core
# --------------------------------------------------------------------------
def ooo_life():
    W, H = DOUBLE, 222
    d = D(W, H, "life")
    x0, cw, ncyc = 80, 38, 15
    lanes = ("RAT", "RS", "ALU", "CDB", "ROB", "ARF")
    top, pitch, bh = 40, 26, 14
    ly = {name: top + i * pitch for i, name in enumerate(lanes)}
    dsp, cap, exe, ret = 1, 5, 6, 13          # illustrative cycles

    def cx(c):
        return x0 + (c + 0.5) * cw

    def xl(c):
        return x0 + c * cw

    # cycle grid, and a guide under each event
    y_lo, y_hi = top - 13, ly["ARF"] + 13
    for c in range(ncyc + 1):
        d.svg.line(xl(c), y_lo, xl(c), y_hi, STYLE["grid"], 0.5, nc=True)
    for c, label in ((dsp, "dispatch, rename"), (exe, "issue, execute, broadcast"),
                     (ret, "retire at the ROB head")):
        d.t(cx(c), 12, label, FS_S)
        d.svg.line(cx(c), 18, cx(c), y_hi, d.G["region"], 0.6, dash="2 1.5", nc=True)
    for name, y in ly.items():
        d.t(x0 - 8, y, name, FS_M, "end")

    def seg(name, c0, c1, label="", kind="plain"):
        y = ly[name]
        d.box(xl(c0) + 1, y - bh / 2, (c1 - c0 + 1) * cw - 2, bh, kind=kind)
        if label:
            d.t((xl(c0) + xl(c1 + 1)) / 2, y, label, FS_S)

    seg("RAT", dsp, ret, "a0 \u2192 5")
    seg("RS", dsp, cap, "waits for tag 3")
    seg("RS", exe, exe, "issue", kind="key")
    seg("ALU", exe, exe, "add", kind="key")
    seg("CDB", cap, cap, "3")
    seg("CDB", exe, exe, "5", kind="key")
    seg("ROB", dsp, exe, "entry 5: busy")
    seg("ROB", exe + 1, ret - 1, "done, waits to reach the head")
    seg("ROB", ret, ret, "head", kind="key")
    seg("ARF", ret, ret, "a0", kind="key")

    # what moves between the structures
    d.wire([(cx(cap), ly["CDB"] - bh / 2), (cx(cap), ly["RS"] + bh / 2)])
    d.it(xl(cap) + 4, ly["ALU"], "capture", "end")
    d.wire([(cx(exe), ly["ALU"] + bh / 2), (cx(exe), ly["CDB"] - bh / 2)])
    d.wire([(cx(exe), ly["CDB"] + bh / 2), (cx(exe), ly["ROB"] - bh / 2)])
    d.wire([(cx(ret), ly["ROB"] + bh / 2), (cx(ret), ly["ARF"] - bh / 2)])
    d.it(xl(ret + 1) + 3, ly["ARF"], "write", "start")

    # program-order brackets
    yb = y_hi + 6
    d.brace(xl(dsp) + 2, xl(dsp + 1) - 2, yb, "in order")
    d.brace(xl(dsp + 1) + 2, xl(exe + 1) - 2, yb, "out of order")
    d.brace(xl(ret) + 2, xl(ret + 1) - 2, yb, "in order")
    d.it(xl(ncyc), yb + 7.5, "time →", "end")
    return d.render("The life of an instruction")


# --------------------------------------------------------------------------
# 5. What the second slot of the two-wide core may do
# --------------------------------------------------------------------------
def ooo_pair():
    W, H = DOUBLE, 230
    d = D(W, H, "pair")
    G = d.G
    cols = (76, 224, 372, 520)                 # left edges
    cwid = 146
    ty = 140                                   # top of the rule table
    for x in cols[1:]:
        d.vsep(x - 4, 4, H - 6)
    d.vsep(cols[0] - 4, ty, H - 6)
    for x, name in zip(cols, ("Fetch", "Rename, dispatch", "Execute", "Retire")):
        d.t(x + cwid / 2, 10, name, FS_M)

    # fetch: one cache line, eight instructions
    cell = 16
    x = cols[0] + (cwid - 8 * cell) / 2
    ly = 56
    for i in range(8):
        d.box(x + i * cell, ly, cell, 16, kind="key" if i in (2, 3) else "plain")
    d.t(x + 2.5 * cell, ly + 8, "s0", FS_S)
    d.t(x + 3.5 * cell, ly + 8, "s1", FS_S)
    d.wire([(x + 2.5 * cell, 32), (x + 2.5 * cell, ly)])
    d.it(x + 2.5 * cell - 4, 38, "pc", "end")
    d.wire([(x + 3.5 * cell, 44), (x + 3.5 * cell, ly)], dash="2 1.5")
    d.it(x + 3.5 * cell + 4, 38, "pc + 4", "start")
    d.brace(x, x + 8 * cell, ly + 22, "one 32 B line: 8 instructions")

    # rename: where slot 1's source tag comes from; the RAT's two write ports
    x = cols[1]
    d.t(x + 32, 36, "RAT", FS_M)
    rat = d.table(x + 8, 44, [(22, "reg"), (26, "tag")], 3, 11,
                  cells={(0, 0): "a0", (1, 0): "a1", (2, 0): "\u22ee",
                         (0, 1): "4", (1, 1): "2"})
    y0 = rat["row"](0)
    mx = x + 90
    out = d.mux_r(mx, (y0, y0 + 22), w=9)
    d.wire([(x + 56, y0), (mx, y0)])
    d.wire([(x + 80, 104), (x + 80, y0 + 22), (mx, y0 + 22)])
    d.it(x + 84, 100, "s0's tag", "start")
    d.wire([out, (x + 136, out[1])])
    d.it(x + 121, out[1] - 7, "s1 src")
    d.svg.line(mx + 4.5, y0 - 15, mx + 4.5, y0 - 5.5, G["wire"], 0.75)
    d.it(mx + 4.5, y0 - 21, "s1 reads s0's rd?")
    for xx, s in ((x + 20, "s0"), (x + 44, "s1")):
        d.wire([(xx, 104), (xx, rat["bottom"])])
        d.it(xx, 110, s)
    d.it(x + 38, 122, "same rd: s1 kept")

    # execute: two units, two buses
    x = cols[2]
    d.table(x + 6, 36, [(36, "RS")], 8, 7, shade=(1, 4))
    for top in (36, 72):
        d.alu(x + 58, top, 26, 24, "U0" if top == 36 else "U1")
        for f in (0.25, 0.75):
            d.wire([(x + 42, top + 24 * f), (x + 58, top + 24 * f)])
        d.wire([(x + 84, top + 12), (x + 106, top + 12)], width=1.4, end=False)
        d.it(x + 109, top + 12, "CDB " + ("0" if top == 36 else "1"), "start")
    d.box(x + 6, 112, 36, 14, [("LSQ", FS_S)])
    d.wire([(x + 42, 119), (x + 96, 119), (x + 96, 84)], end=False)
    d.dot(x + 96, 84)
    d.it(x + 69, 113, "load")

    # retire: the head and the entry behind it
    x = cols[3]
    rob = d.table(x + 36, 36, [(30, "ROB")], 8, 7, shade=(2, 3))
    r2, r3 = rob["row"](2), rob["row"](3)
    d.it(x + 32, r2, "head", "end")
    d.box(x + 96, 44, 40, 48, [("ARF", FS_M)], kind="key")
    d.wire([(x + 66, r2), (x + 96, r2)])
    d.wire([(x + 66, r3), (x + 78, r3), (x + 78, 84), (x + 96, 84)])
    d.it(x + 81, r2 - 6, "s0")
    d.it(x + 87, 78, "s1")
    d.it(x + 73, 116, "same rd: younger kept")

    # the rules
    rows = (("slot 0", (("pc",), ("RAT lookup",), ("oldest ready, unit 0",), ("ROB head",))),
            ("slot 1 (width 2)", (("pc + 4, same access",), ("sees slot 0's write",),
                                  ("next oldest, unit 1",), ("entry behind head",))),
            ("slot 1 waits if", (("s0 predicted taken", "s0 last in its line"),
                                 ("no room for both", "system instruction"),
                                 ("a load takes a CDB",),
                                 ("s0 redirects or mret", "s1 not done or faulted",
                                  "s1 store or system"))))
    y = ty
    for (head, cells), h in zip(rows, (20, 20, 44)):
        d.svg.line(0, y, W, y, G["region"], 0.5, nc=True)
        d.t(cols[0] - 10, y + h / 2, head, FS_S, "end", italic=head.endswith("if"))
        for x, lines in zip(cols, cells):
            d.lines(x + cwid / 2, y + h / 2, [(s, FS_S) for s in lines])
        y += h
    d.svg.line(0, y, W, y, G["region"], 0.5, nc=True)
    return d.render("Two instructions per cycle")


# --------------------------------------------------------------------------
# 6. The memory hierarchy
# --------------------------------------------------------------------------
def memory():
    W, H = DOUBLE, 288
    d = D(W, H, "memory")
    dash = "3 2"
    d.box(14, 40, 58, 156, kind="plain")
    d.t(43, 118, "Core", FS_M)
    d.it(67, 62, "fetch", "end")
    d.it(67, 150, "data", "end")

    d.box(104, 40, 96, 44, [("L1 I-cache", FS_M), ("1 KiB, direct-mapped", FS_S)])
    d.box(104, 128, 96, 44, [("L1 D-cache", FS_M), ("1 KiB, 4-way", FS_S)])
    d.wire([(72, 62), (104, 62)])
    d.wire([(72, 150), (104, 150)])

    # victim buffer under the data cache, write buffer on its way down
    d.table(111, 194, [(54, "")], 4, 6, kind="key", header=False)
    d.svg.rect(108, 191, 60, 30, fill="none", stroke=d.G["stroke"], width=0.6, dash=dash)
    d.t(138, 229, "Victim buffer", FS_S)
    d.it(138, 240, "2 cycles / load")
    d.wire([(124, 172), (124, 191)])
    d.wire([(152, 191), (152, 172)])
    d.table(226, 176, [(13, "")] * 4, 1, 14, kind="key", header=False)
    d.svg.rect(222, 172, 60, 22, fill="none", stroke=d.G["stroke"], width=0.6, dash=dash)
    d.t(252, 202, "Write buffer", FS_S)
    d.wire([(200, 164), (212, 164), (212, 183), (226, 183)])
    d.wire([(278, 183), (306, 183), (306, 124), (318, 124)])

    # arbiter, L2, memory
    d.box(318, 88, 50, 48, [("Arbiter", FS_M)])
    d.wire([(200, 62), (296, 62), (296, 100), (318, 100)])
    d.wire([(200, 140), (284, 140), (284, 112), (318, 112)])
    d.box(400, 76, 98, 72, [("L2 cache", FS_M), ("8 KiB, 4-way", FS_S), ("hit: 4 cycles", FS_S)])
    d.wire([(368, 112), (400, 112)])
    d.box(548, 76, 108, 72, [("Main memory", FS_M), ("64 KiB", FS_S),
                             ("50 cycles / line", FS_S)])
    d.wire([(498, 112), (548, 112)])

    # inclusion: the L2 takes a line back from both first-level caches
    d.wire([(449, 76), (449, 22), (152, 22), (152, 40)], dash="3 1.8")
    d.wire([(449, 148), (449, 250), (188, 250), (188, 172)], dash="3 1.8")
    d.it(300, 16, "inclusive L2 only: recall a line before evicting it")

    # what a load costs, by where its line is
    y = 270
    d.it(8, y, "cycles per load:", "start")
    for x, s in ((152, "1 (L1 hit)"), (449, "7 (L2 hit)"), (602, "59 (memory)")):
        d.t(x, y, s, FS_S)
    d.it(602, y + 11, "53 without the L2")
    return d.render("The memory hierarchy")


# --------------------------------------------------------------------------
# 7. One access to the cache (ported from the approved prototype)
# --------------------------------------------------------------------------
def cache():
    W, H = DOUBLE, 330
    d = D(W, H, "cache")
    G = d.G

    ay, ah = 24, 16
    fields = ((150, 340, "Tag"), (340, 400, "Index"), (400, 450, "Offset"))
    for x0, x1, name in fields:
        d.box(x0, ay, x1 - x0, ah, kind="plain")
        d.t((x0 + x1) / 2, ay + ah / 2, name, FS_S)
    for x, s, anc in ((152, "63", "start"), (337, "9", "end"), (343, "8", "start"),
                      (397, "5", "end"), (403, "4", "start"), (448, "0", "end")):
        d.svg.text(x, ay - 2.5, s, FS_S * 0.85, anc, fill=G["text"])
    d.t(144, ay + ah / 2, "Address", FS_M, "end")

    top, rows, rh, sel = 72, 16, 6, 5
    head_h = 12
    word = 44
    way0 = [(word, ""), (word, ""), (word, ""), (word, ""), (12, "D"), (12, "V"), (76, "Tag")]
    way1 = [(76, "Tag"), (12, "V"), (12, "D"), (word, ""), (word, ""), (word, ""), (word, "")]
    d.table(40, top - head_h, way0, rows, rh, head_h=head_h, shade=(sel,))
    d.table(346, top - head_h, way1, rows, rh, head_h=head_h, shade=(sel,))
    for x in (40, 446):
        d.svg.rect(x + 0.5, top - head_h + 0.5, 4 * word - 1, head_h - 1,
                   fill=G["head"], stroke=None, nc=True)
        d.t(x + 2 * word, top - head_h / 2, "Data: 4 \u00d7 64 b", FS_S)
    d.t(178, top - head_h - 8, "Way 0", FS_M)
    d.t(484, top - head_h - 8, "Way 1", FS_M)
    bottom = top + rows * rh
    ysel = top + sel * rh + rh / 2

    for dx in (14, 634):
        d.box(dx, top, 15, rows * rh, kind="plain")
        d.t(dx + 7.5, top + rows * rh / 2, "decoder", FS_S, rotate=-90)
    d.wire([(29, ysel), (40, ysel)])
    d.wire([(634, ysel), (622, ysel)])
    d.wire([(370, ay), (370, 10), (21.5, 10), (21.5, top)], end=True)
    d.wire([(370, 10), (641.5, 10), (641.5, top)], end=True)
    d.dot(370, 10)

    ccy = 188
    cmp0, cmp1 = 278, 384
    d.wire([(331, ay + ah), (331, ccy), (cmp0 + 7, ccy)])
    d.wire([(331, ccy), (cmp1 - 7, ccy)])
    d.dot(331, ccy)
    d.wire([(cmp0, bottom), (cmp0, ccy - 7)])
    d.wire([(cmp1, bottom), (cmp1, ccy - 7)])
    d.comparator(cmp0, ccy)
    d.comparator(cmp1, ccy)
    and_top, jog = 208, 201
    a0, a1 = 256, 406
    d.wire([(234, bottom), (234, jog), (a0 - 4, jog), (a0 - 4, and_top)], end=False)
    d.wire([(cmp0, ccy + 7), (cmp0, jog), (a0 + 4, jog), (a0 + 4, and_top)], end=False)
    d.wire([(428, bottom), (428, jog), (a1 + 4, jog), (a1 + 4, and_top)], end=False)
    d.wire([(cmp1, ccy + 7), (cmp1, jog), (a1 - 4, jog), (a1 - 4, and_top)], end=False)
    o0 = d.and_down(a0, and_top)
    o1 = d.and_down(a1, and_top)
    hy = 236
    d.wire([o0, (a0, hy)], end=False)
    d.wire([o1, (a1, hy)], end=False)
    d.t(a0 - 4, 228, "hit\u2080", FS_S, "end", **IT)
    d.t(a1 + 4, 228, "hit\u2081", FS_S, "start", **IT)
    or_top = 244
    d.wire([(a0, hy), (325, hy), (325, or_top + 3)], end=False)
    d.wire([(a1, hy), (337, hy), (337, or_top + 3)], end=False)
    d.dot(a0, hy)
    d.dot(a1, hy)
    ox, oy = d.or_down(331, or_top)
    d.wire([(ox, oy), (ox, oy + 10)])
    d.t(ox + 5, oy + 6, "Hit", FS_M, "start")

    tri_top = 230
    for xd, xa, side in ((150, a0, -1), (512, a1, 1)):
        d.wire([(xd, bottom), (xd, tri_top)], end=False)
        tx, ty = d.tristate_down(xd, tri_top)
        edge = xd - side * 3.6
        d.wire([(xa, hy), (edge, hy)], end=False)
        d.wire([(tx, ty), (tx, 284), (331, 284)], end=False)
    d.dot(331, 284)
    d.wire([(331, 284), (331, 292)], end=False)
    d.mux_down(331, 292)
    d.wire([(292, 298.5), (331 - 13, 298.5)], end=False)
    d.t(289, 298.5, "Offset[4:3]", FS_S, "end", **IT)
    d.wire([(331, 305), (331, 320)])
    d.t(337, 316, "Data (64 b)", FS_M, "start")
    return d.render("Cache access")


# --------------------------------------------------------------------------
# 8. The branch predictor
# --------------------------------------------------------------------------
def predictor():
    W, H = DOUBLE, 282
    d = D(W, H, "bpred")
    G = d.G
    d.t(8, 9, "(a)", FS_M, "start")
    d.t(420, 9, "(b)", FS_M, "start")
    d.vsep(412, 4, 276)

    # (a) lookup ---------------------------------------------------------------
    ay, ah = 28, 16
    for x0, x1, name in ((20, 120, "Tag"), (120, 170, "Index"), (170, 190, "00")):
        d.box(x0, ay, x1 - x0, ah, kind="plain")
        d.t((x0 + x1) / 2, ay + ah / 2, name, FS_S)
    for x, s, anc in ((22, "63", "start"), (117, "8", "end"), (123, "7", "start"),
                      (167, "2", "end"), (172, "1", "start"), (188, "0", "end")):
        d.svg.text(x, ay - 2.5, s, FS_S * 0.85, anc, fill=G["text"])
    d.t(16, ay + ah / 2, "pc", FS_M, "end")

    top, rh, nrow, sel = 68, 10, 7, 3
    cols = [(80, "Tag"), (14, "V"), (26, "Ctr"), (84, "Target")]
    x0 = 160
    tb = d.table(x0, top - 12, cols, nrow, rh, head_h=12, shade=(sel,))
    for r, s in enumerate(("0", "1", "\u22ee", "i", "\u22ee", "62", "63")):
        d.t(x0 + 208, tb["row"](r), s, FS_S * 0.9, "start", italic=(s == "i"))
    d.t(x0 + 102, top - 22, "BTB: 64 entries", FS_M)
    bottom = tb["bottom"]
    d.box(138, top, 14, nrow * rh, kind="plain")
    d.t(145, top + nrow * rh / 2, "decoder", FS_S, rotate=-90)
    d.wire([(145, ay + ah), (145, top)])
    d.wire([(152, tb["row"](sel)), (x0, tb["row"](sel))])

    c_tag, c_v, c_ctr, c_tgt = x0 + 40, x0 + 87, x0 + 107, x0 + 162
    ccy = 160
    d.wire([(c_tag, bottom), (c_tag, ccy - 7)])
    d.wire([(70, ay + ah), (70, ccy), (c_tag - 7, ccy)])
    d.comparator(c_tag, ccy)
    and1, jog1 = c_tag + 24, 176
    d.wire([(c_tag, ccy + 7), (c_tag, jog1), (and1 - 4, jog1), (and1 - 4, 182)], end=False)
    d.wire([(c_v, bottom), (c_v, jog1), (and1 + 4, jog1), (and1 + 4, 182)], end=False)
    o1 = d.and_down(and1, 182)
    d.it(and1 - 5, 199, "hit", "end")
    and2 = c_ctr - 4
    d.wire([o1, (and1, 205), (and2 - 4, 205), (and2 - 4, 212)], end=False)
    d.wire([(c_ctr, bottom), (c_ctr, 212)], end=False)
    o2 = d.and_down(and2, 212)
    d.it(c_ctr + 5, 166, "Ctr[1]", "start")
    mcx, mtop = c_tgt + 8, 248
    d.wire([(c_tgt, bottom), (c_tgt, mtop)], end=False)
    d.mux_down(mcx, mtop)
    d.t(mcx - 7, mtop + 5, "1", FS_S * 0.75)
    d.t(mcx + 7, mtop + 5, "0", FS_S * 0.75)
    d.wire([o2, (and2, mtop + 6.5), (mcx - 12, mtop + 6.5)], end=False)
    d.it(and2 + 5, mtop - 2, "taken", "start")
    d.box(372, 196, 30, 16, [("+4", FS_S)])
    d.wire([(190, ay + ah / 2), (387, ay + ah / 2), (387, 196)])
    d.wire([(387, 212), (387, 232), (mcx + 8, 232), (mcx + 8, mtop)], end=False)
    d.wire([(mcx, mtop + 13), (mcx, 274)])
    d.t(mcx + 6, 270, "next pc", FS_M, "start")

    # (b) the 2-bit counter of one entry ------------------------------------------
    r, cy = 15, 140
    xs = (456, 512, 568, 624)
    names = (("strongly", "not taken"), ("weakly", "not taken"), ("weakly", "taken"),
             ("strongly", "taken"))
    for i, (x, (a, b)) in enumerate(zip(xs, names)):
        d.state(x, cy, r, format(i, "02b"), kind="key" if i >= 2 else "plain")
        d.lines(x, cy + r + 24, [(a, FS_S), (b, FS_S)])
    for i in range(3):
        apex = d.curve(pt(-40, xs[i], cy, r), pt(-140, xs[i + 1], cy, r), 7)
        d.t(apex[0], apex[1] - 6, "T", FS_S)
        apex = d.curve(pt(140, xs[i + 1], cy, r), pt(40, xs[i], cy, r), 7)
        d.t(apex[0], apex[1] + 6.5, "N", FS_S)
    p = d.loop(xs[0], cy, r, 180)
    d.t(p[0] - 5, p[1], "N", FS_S, "end")
    p = d.loop(xs[3], cy, r, 0)
    d.t(p[0] + 5, p[1], "T", FS_S, "start")
    d.wire([(xs[3], 98), (xs[3], cy - r)])
    d.it(xs[3], 92, "new entry")
    d.brace(xs[0] - 22, xs[1] + 22, 210, "predict not taken")
    d.brace(xs[2] - 22, xs[3] + 22, 210, "predict taken")
    return d.render("The branch predictor")


# --------------------------------------------------------------------------
# 9. How every run is checked (ported, with the block testbenches added)
# --------------------------------------------------------------------------
def verification(bugs_total):
    W, H = DOUBLE, 300
    d = D(W, H, "verif")

    d.para(6, 104, 92, 48, [("Test program", FS_M), ("directed, kernel", FS_S),
                            ("or random", FS_S)])
    d.box(124, 32, 120, 40, [("Golden model", FS_M), ("ISA simulator, in order", FS_S)])
    d.box(124, 168, 120, 50, [("RTL simulation", FS_M), ("3 cores, 30+ machines,", FS_S),
                              ("random latencies", FS_S)], kind="key")
    d.box(124, 238, 120, 30, [("Mutation tool", FS_M),
                              (f"{bugs_total} bugs, one at a time", FS_S)])
    d.wire([(95, 128), (110, 128), (110, 52), (124, 52)])
    d.wire([(110, 128), (110, 193), (124, 193)])
    d.dot(110, 128)
    d.wire([(184, 238), (184, 218)])
    d.t(189, 228, "plant bug", FS_S, "start", **IT)

    cx, cw = 370, 136
    checks = ((30, 44, "Trace & memory compare", "every commit, every byte"),
              (98, 44, "Cache-model replay", "every hit, miss, eviction"),
              (158, 44, "In-RTL assertions", "inclusion, fairness, ..."))
    for y, h, name, sub in checks:
        d.box(cx, y, cw, h, [(name, FS_M), (sub, FS_S)])
    d.box(cx, 220, cw, 50, [("Block testbenches", FS_M), ("cache, hierarchy,", FS_S),
                            ("predictor, prefetcher", FS_S)])
    gy = 44
    d.wire([(244, gy), (cx, gy)])
    d.t(311, gy - 6.5, "expected trace, memory", FS_S, "middle", **IT)
    spine = 290
    d.wire([(244, 193), (spine, 193), (spine, 180), (cx, 180)])
    d.wire([(spine, 193), (spine, 62), (cx, 62)])
    d.wire([(spine, 120), (cx, 120)])
    d.dot(spine, 120)
    d.dot(spine, 180)
    for y, label in ((62, "trace, memory"), (120, "cache event logs"), (180, "assertion status")):
        d.t((spine + cx) / 2, y - 6.5, label, FS_S, "middle", **IT)
    d.wire([(244, 253), (cx, 253)])
    d.t((244 + cx) / 2, 253 - 6.5, "bug in a block", FS_S, "middle", **IT)

    merge, dcx, dcy = 522, 568, 120
    for y, h in ((30, 44), (98, 44), (158, 44), (220, 50)):
        mid = y + h / 2
        d.wire([(cx + cw, mid), (merge, mid), (merge, dcy)], end=False)
    d.dot(merge, dcy)
    d.wire([(merge, dcy), (dcx - 34, dcy)])
    d.diamond(dcx, dcy, 68, 50, [("All", FS_M), ("pass?", FS_M)])
    d.wire([(dcx + 34, dcy), (626, dcy)])
    d.t(613, dcy - 6.5, "yes", FS_S, "middle", **IT)
    d.box(626, dcy - 12, 38, 24, [("Pass", FS_M)])
    d.wire([(dcx, dcy + 25), (dcx, 178)])
    d.t(dcx + 5, 164, "no", FS_S, "start", **IT)
    d.box(dcx - 24, 178, 48, 24, [("Fail", FS_M)])
    d.wire([(dcx, 202), (dcx, 286), (184, 286), (184, 268)], dash="3 1.8")
    d.t(376, 280, "a failing check catches the bug; plant the next one", FS_S, "middle", **IT)
    return d.render("Verification flow", crop=22)


# --------------------------------------------------------------------------
# Public interface
# --------------------------------------------------------------------------
def build(bugs_total):
    """{file name: SVG text} for the nine diagrams."""
    return {"system.svg": system(), "core_inorder.svg": core_inorder(),
            "core_ooo.svg": core_ooo(), "ooo_life.svg": ooo_life(),
            "ooo_pair.svg": ooo_pair(), "memory.svg": memory(), "cache.svg": cache(),
            "predictor.svg": predictor(), "verification.svg": verification(bugs_total)}


CAPTIONS = {
    "system.svg":
        "The whole machine. Either core connects to the same memory subsystem. Dashed "
        "outlines mark blocks that are optional or parameterised: the branch predictor, "
        "the prefetchers, the D-cache's write and victim buffers, and the line arbiter "
        "and L2, which exist only together; without the L2 each first-level cache has "
        "its own port to main memory. Every simulation run writes the commit trace, "
        "compared with the golden model, and an event log per cache, replayed by the "
        "cache model. Sizes are the defaults: 1 KiB first-level caches, an 8 KiB 4-way "
        "L2 and 64 KiB of RAM, at 10 or 50 cycles per 32 B line in the measured "
        "machines. BTB: branch target buffer; L2: second-level cache.",
    "core_inorder.svg":
        "The in-order five-stage pipeline; bars are the pipeline registers. Each "
        "instruction carries the next pc that fetch predicted for it, and the branch unit "
        "in EX compares it with the real one: if they differ it redirects fetch and "
        "squashes the two younger instructions. Traps and mret are taken in MEM, which "
        "redirects fetch to mtvec or mepc and squashes three; a flush has priority over a "
        "redirect. The hazard unit stalls PC and IF/ID and inserts a bubble into ID/EX "
        "when an instruction needs the result of a load or CSR read directly ahead of it. "
        "The forwarding muxes prefer the EX/MEM ALU result to the MEM/WB value, and the "
        "register file passes a write through to its read ports. The predictor is "
        "trained from EX. A D-cache miss holds every stage; an I-cache miss sends "
        "bubbles into ID. Omitted for clarity: the ALU's other operand choices (pc or 0 "
        "for the first, 4 for the second) and the commit report from MEM/WB. IF, ID, EX, "
        "MEM, WB: fetch, decode, execute, memory, write-back; CSR: control and status "
        "register; mtvec, mepc: trap vector and exception pc.",
    "core_ooo.svg":
        "The out-of-order core: Tomasulo's algorithm with a reorder buffer. Instructions "
        "are renamed and dispatched in order, issue from the reservation stations when "
        "their operands are ready, broadcast results with their tag on the common data "
        "bus, and retire in order from the ROB head, where mispredictions and traps are "
        "also recovered. Shaded slots are occupied and the RAT tags are examples; both "
        "are illustrative. Default sizes: ROB 16, RS 8, LSQ 8 (the benchmark machines use "
        "32, 16 and 16). The dashed ALU, and a second CDB, exist only at width 2. A load "
        "reads the D-cache once every older store address is known and none overlaps it; "
        "a store writes it at retirement. RAT: register alias table; Qj/Qk: tags of "
        "pending operands, Vj/Vk: their values; LSQ: load/store queue; CDB: common data "
        "bus; ROB: reorder buffer; ARF: architectural register file.",
    "ooo_life.svg":
        "The life of one instruction in the out-of-order core, an add that writes a0, "
        "one column per cycle. At dispatch it receives ROB entry 5, the RAT maps a0 to "
        "tag 5, and it waits in a reservation station for an operand produced by entry 3. "
        "When tag 3 appears on the CDB the station captures the value; in the next cycle "
        "the instruction issues to the ALU and broadcasts its own result with tag 5, "
        "which also marks its ROB entry done. It retires when it reaches the ROB head, "
        "writing a0 to the ARF and clearing the RAT mapping if that still names entry 5. "
        "Tags and cycle counts are illustrative. RAT: register alias table; RS: "
        "reservation station; CDB: common data bus; ROB: reorder buffer; ARF: "
        "architectural register file.",
    "ooo_pair.svg":
        "What the second slot of the two-wide core may do; slot 0 always holds the older "
        "instruction of a pair (s0, s1). Fetch: one I-cache access returns the "
        "instruction at pc + 4 as well, if both lie in one 32 B line and s0 is not "
        "predicted taken. Rename: if s1 reads the register s0 writes, it takes s0's tag "
        "(the ROB tail) instead of the RAT's; if both write the same register the RAT "
        "keeps s1's tag. Execute: unit U0 takes the oldest ready reservation station and "
        "U1 the next oldest, each with its own CDB; a load that completes takes a bus and "
        "U1 waits. Retire: the entry behind the head retires in the same cycle only "
        "under the conditions listed; when both write one register the ARF keeps the "
        "younger value. Table entries and shading are illustrative. RAT: register alias "
        "table; RS: reservation stations; CDB: common data bus; LSQ: load/store queue; "
        "ROB: reorder buffer; ARF: architectural register file.",
    "memory.svg":
        "The memory hierarchy of the second-level-cache measurements: the in-order core, "
        "a 1 KiB direct-mapped I-cache, a 1 KiB 4-way D-cache (8 sets), a shared 8 KiB "
        "4-way L2 (64 sets, LRU, write-back) that answers a hit 4 cycles after the "
        "request, and main memory at 50 cycles per 32 B line. The arbiter passes one "
        "first-level request at a time to the L2. Dashed blocks are optional: a victim "
        "buffer that swaps a recently evicted line back in one extra cycle, and a write "
        "buffer that queues dirty victims and write-through stores (four entries drawn). "
        "With an inclusive L2 (dashed arrows) the L2 recalls a line from both first-level "
        "caches before evicting it. A load costs 1 cycle while its working set fits the "
        "D-cache, 7 while it fits the L2 (1 + 4 + 2, the D-cache adding 2 cycles to each "
        "miss) and 59 from memory, or 53 with no L2. L1, L2: first- and second-level "
        "cache.",
    "cache.svg":
        "One access to the 1 KiB, 2-way set-associative data cache of the benchmark "
        "machines (16 sets of 32 B lines). The index selects one set (shaded) in both "
        "ways; each way compares its stored tag with the address tag, qualified by the "
        "valid bit; the matching way drives the line onto the output and the offset "
        "selects one 64-bit doubleword. A miss chooses a victim by the replacement policy "
        "(LRU, FIFO, random or pseudo-LRU) and refills the line from the next level in "
        "its latency plus 2 cycles. D: dirty bit; V: valid bit.",
    "predictor.svg":
        "The branch predictor. (a) Lookup at fetch, from the pc alone: pc bits 7:2 "
        "select one of the 64 entries of the branch target buffer (BTB); if the entry is "
        "valid (V), its tag matches pc bits 63:8 and the upper bit of its 2-bit counter "
        "(Ctr) is set, the next pc is the stored target, otherwise pc + 4. Each "
        "instruction trains the table with its real outcome, from EX in the in-order "
        "core and at retirement in the out-of-order core; a taken branch with no entry "
        "takes one over. The two-wide core has a second lookup and a second training "
        "port on the same table. (b) The 2-bit saturating counter of one entry. T: "
        "taken; N: not taken. A new entry starts at 11; states 10 and 11 predict taken.",
    "verification.svg":
        "How every run is checked. The golden model defines correct results; the RTL's "
        "commit trace and final memory must match it exactly. What the trace cannot see "
        "(which line a cache evicts, whether two cache levels agree) is checked by a "
        "second reference, the cache model, and by assertions inside the RTL. Bugs "
        "planted in the cache, the cache hierarchy, the branch predictor or the "
        "prefetcher also run against that block's own testbench and behavioural model. "
        "Mutation testing plants each bug in turn; every one must make some check fail, "
        "and all of them are caught.",
}
