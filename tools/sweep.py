#!/usr/bin/env python3
"""sweep - design-space sweeps of the cache: analyses, tables and charts.

The sweep itself (RTL grid and model) is run by `python tools/regress.py
sweep`, which writes docs/data/sweeps.json, docs/SWEEPS.md and the charts.

    python tools/sweep.py                # redraw SWEEPS.md and the charts from
                                         # docs/data/sweeps.json, without the RTL
    python tools/sweep.py --dry-run DIR  # the same, written to DIR instead
"""

import argparse
import hashlib
import heapq
import json
import math
import os
import sys
from collections import OrderedDict

import cachesim
import rvasm
import rvsim
import svgplot
from svgplot import DOUBLE, FILL, ONE_LINE, SINGLE, STROKE

LINE = 32
SIZES = (256, 512, 1024, 2048, 4096, 8192, 16384)   # bytes, model
WAYS = (1, 2, 4, 8, "full")
RTL_SIZES = (256, 512, 1024, 2048, 4096)            # bytes, RTL grid
RTL_WAYS = (1, 2, 4)
LINES = (8, 16, 32, 64, 128)                        # line sizes, bytes
BASE = "g-1024-4"           # the machine every other RTL group varies
REPLACEMENT = ("lru", "fifo", "random", "plru")
REPL_CODES = {"lru": cachesim.LRU, "fifo": cachesim.FIFO, "random": cachesim.RANDOM,
              "plru": cachesim.PLRU}
REPL_SIZES = (512, 1024, 2048, 4096, 8192)          # 4 ways each
WRITE = (("w-wb-a", "write-back, allocate"), ("w-wt-a", "write-through, allocate"),
         ("w-wb-na", "write-back, no-allocate"), ("w-wt-na", "write-through, no-allocate"))
IC_SIZES = (256, 512, 1024, 2048, 4096)
L2_KIB = (1, 2, 4, 8, 16, 32)
MIN_ACCESSES = 1000         # kernels with fewer data accesses are left out
# Counters the model on its own must reproduce exactly.
TIED = ("access", "miss", "evict", "writeback", "mem_read", "mem_write", "store_miss")
# Counters of an RTL run that are kept in the data file.
KEPT = ("cycles", "instret", "hold", "ifwait", "dc_access", "dc_miss", "dc_mem_read",
        "dc_mem_write", "dc_writeback", "dc_evict", "dc_store_miss", "dc_wait", "dc_wbuf_full",
        "dc_inval", "ic_access", "ic_miss", "ic_evict", "ic_mem_read", "ic_wait", "ic_inval",
        "l2_access", "l2_miss", "l2_store_miss", "l2_evict", "l2_mem_read", "l2_mem_write",
        "l2_writeback")


# --------------------------------------------------------------------------
# Recording a kernel's accesses
# --------------------------------------------------------------------------
class Recorder(rvsim.Simulator):
    """The golden model, also noting every access to memory."""

    def __init__(self, image):
        super().__init__(image)
        self.data = []          # (address, 1 for a store) in program order
        self.fetch = []         # address of every instruction executed

    def step(self):
        if self.pc % 4 == 0 and self.pc + 4 <= len(self.mem):
            self.fetch.append(self.pc)
        super().step()

    def load(self, addr, size):
        value = super().load(addr, size)
        self.data.append((addr, 0))
        return value

    def store(self, addr, size, value):
        in_ram = super().store(addr, size, value)
        if in_ram:
            self.data.append((addr, 1))
        return in_ram


def record(path, max_instructions=2_000_000):
    """Run a program on the golden model."""
    image, _, _ = rvasm.assemble_file(path)
    sim = Recorder(image)
    if sim.run(max_instructions) != "halt" or sim.exit_code != 0:
        raise RuntimeError(f"{path}: the golden model did not finish with exit code 0")
    return sim


def source_hash(path):
    """Checksum of a program as assembled; comments and layout do not change
    it."""
    image, _, _ = rvasm.assemble_file(path)
    return hashlib.sha256(bytes(image)).hexdigest()[:16]


# --------------------------------------------------------------------------
# Simulators
# --------------------------------------------------------------------------
def lines_of(addresses, line_bytes=LINE):
    return [addr // line_bytes for addr in addresses]


def shape(size, ways, line_bytes=LINE):
    """(sets, ways) of a cache of `size` bytes; ways may be "full"."""
    total = size // line_bytes
    return (1, total) if ways == "full" else (total // ways, ways)


def lru_misses(lines, sets, ways):
    """Misses of an LRU cache on a sequence of line numbers."""
    table = [OrderedDict() for _ in range(sets)]
    misses = 0
    for line in lines:
        entry = table[line % sets]
        if line in entry:
            entry.move_to_end(line)
        else:
            misses += 1
            if len(entry) >= ways:
                entry.popitem(last=False)
            entry[line] = True
    return misses


def opt_misses(lines, sets, ways):
    """Misses of the optimal replacement policy: on a miss in a full set,
    evict the line whose next use is furthest away."""
    never = len(lines)
    next_use = [never] * len(lines)
    seen = {}
    for index in range(len(lines) - 1, -1, -1):
        next_use[index] = seen.get(lines[index], never)
        seen[lines[index]] = index
    content = [{} for _ in range(sets)]         # line -> its next use
    order = [[] for _ in range(sets)]           # heap of (-next use, line); stale entries stay
    misses = 0
    for index, line in enumerate(lines):
        held, heap = content[line % sets], order[line % sets]
        if line not in held:
            misses += 1
            if len(held) >= ways:
                while True:
                    use, victim = heapq.heappop(heap)
                    if held.get(victim) == -use:
                        del held[victim]
                        break
        held[line] = next_use[index]
        heapq.heappush(heap, (-next_use[index], line))
    return misses


def classify(lines, sets, ways):
    compulsory = len(set(lines))
    floor = opt_misses(lines, 1, sets * ways)
    return compulsory, floor - compulsory, lru_misses(lines, sets, ways) - floor


def model_counters(accesses, **params):
    """The reference model on its own: every counter after `accesses`, which
    are (address, 1 for a store)."""
    cache = cachesim.Cache(**params)
    for addr, write in accesses:
        cache.access(addr, write)
    return cache.count


def replay_fetches(log_lines, **params):
    cache = cachesim.Cache(**params)
    for text in log_lines:
        if text.startswith(("F r ", "H r ")):
            cache.access(int(text.split()[2], 16))
        elif text.startswith("X "):
            line = cache.line_of(int(text.split()[1], 16))
            way = cache.find(line)
            if way is not None:
                cache.line[cache.set_of(line)][way] = None
                cache.count["inval"] += 1
    return cache.count


def model_results(recorded):
    """Every number the model contributes. recorded: {kernel: Recorder}."""
    model = {"size": {}, "floor": {}, "line": {}, "repl": {}, "classes": {}, "fetch": {}}
    for kernel, sim in recorded.items():
        addresses = [addr for addr, _ in sim.data]
        lines = lines_of(addresses)
        if len(addresses) >= MIN_ACCESSES:
            model["size"][kernel] = {
                f"{size}-{ways}": lru_misses(lines, *shape(size, ways))
                for size in SIZES for ways in WAYS}
            model["floor"][kernel] = {str(size): opt_misses(lines, *shape(size, "full"))
                                      for size in SIZES}
            model["line"][kernel] = {
                str(line): lru_misses(lines_of(addresses, line), *shape(1024, 4, line))
                for line in LINES}
            model["repl"][kernel] = {}
            for size in REPL_SIZES:
                sets, ways = shape(size, 4)
                entry = {"opt": opt_misses(lines, sets, ways)}
                for name, code in REPL_CODES.items():
                    entry[name] = model_counters(sim.data, sets=sets, ways=ways,
                                                 repl=code)["miss"]
                model["repl"][kernel][str(size)] = entry
            model["classes"][kernel] = {str(ways): list(classify(lines, *shape(1024, ways)))
                                        for ways in (1, 2, 4)}
        fetched = lines_of(sim.fetch)
        model["fetch"][kernel] = {str(size): lru_misses(fetched, size // LINE, 1)
                                  for size in IC_SIZES}
    return model


def stream_facts(recorded):
    return {kernel: {"instr": sim.retired, "accesses": len(sim.data),
                     "stores": sum(write for _, write in sim.data),
                     "lines": len({addr // LINE for addr, _ in sim.data}),
                     "code_lines": len({addr // LINE for addr in sim.fetch})}
            for kernel, sim in recorded.items()}


# --------------------------------------------------------------------------
# The data file
# --------------------------------------------------------------------------
def dump(data):
    """The data file's text: one line per entry of each section."""
    out = ["{"]
    sections = sorted(data)
    for section in sections:
        out.append(f' {json.dumps(section)}: {{')
        keys = sorted(data[section])
        for key in keys:
            value = json.dumps(data[section][key], sort_keys=True, separators=(",", ":"))
            out.append(f"  {json.dumps(key)}: {value}" + ("," if key != keys[-1] else ""))
        out.append(" }" + ("," if section != sections[-1] else ""))
    out.append("}")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
# The document
# --------------------------------------------------------------------------
def size_text(size, short=False):
    if size < 1024:
        return str(size) if short else f"{size} B"
    return f"{size // 1024}K" if short else f"{size // 1024} KiB"


def ways_text(ways):
    return {1: "direct-mapped", "full": "fully associative"}.get(ways, f"{ways}-way")


def percent(value):
    return f"{100 * value:.1f}%"


def ratio(value):
    return f"{value:.2f}"


def geomean(values):
    values = list(values)
    return math.exp(sum(map(math.log, values)) / len(values)) if values else 1.0


def table(header, rows, align=None):
    align = align or ["---"] + ["---:"] * (len(header) - 1)
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join(align) + " |"]
    out += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return out


CAPTIONS = {
    "sweep_size.svg":
        "Data-cache miss rate against capacity and associativity: all data accesses of the "
        "{kernels} kernels with at least 1,000 of them, pooled; LRU replacement, 32 B lines; "
        "trace-driven cache model. DM: direct-mapped; FA: fully associative (LRU); OPT: "
        "fully associative with Belady's optimal replacement, a lower bound for any cache "
        "of that capacity.",
    "sweep_size_kernels.svg":
        "Data-cache miss rate against capacity, per kernel: misses per data access of a "
        "direct-mapped (DM), a 4-way and a fully associative (FA) cache of 256 B to 16 KiB; "
        "LRU, 32 B lines; trace-driven cache model. Each panel has its own vertical scale.",
    "sweep_size_cycles.svg":
        "Cycles against data-cache capacity and associativity, normalized to a 1 KiB "
        "direct-mapped data cache (dashed line at 1.0): geometric mean over the {kernels} "
        "kernels in RTL simulation. In-order core, 2-bit branch predictor, no prefetchers, "
        "1 KiB direct-mapped instruction cache, LRU, 32 B lines, memory 10 cycles per line. "
        "DM: direct-mapped.",
    "sweep_line.svg":
        "Data-cache miss rate against line size, per kernel: misses per data access of a "
        "1 KiB 4-way LRU data cache divided into lines of 8 to 128 B, so that larger lines "
        "mean fewer of them; trace-driven cache model. Each panel has its own vertical "
        "scale.",
    "sweep_repl.svg":
        "Data-cache miss rate under each replacement policy in 8 sets of 4 ways (1 KiB, "
        "32 B lines), trace-driven cache model, for the {shown} kernels on which the "
        "policies differ most; all: the data accesses of all {kernels} kernels pooled "
        "(labelled). OPT: Belady's optimal policy, the lowest miss rate any policy can "
        "reach with these sets and ways; PLRU: tree pseudo-LRU.",
    "sweep_classes.svg":
        "Misses per data access of a 1 KiB data cache (LRU, 32 B lines), (a) direct-mapped "
        "and (b) 4-way, split into the three kinds of miss of DDCA lecture 22; trace-driven "
        "cache model. Compulsory: the first use of a line; capacity: the further misses of "
        "a fully associative cache of the same size with optimal replacement; conflict: "
        "every other miss, including what LRU loses to optimal replacement.",
    "sweep_write.svg":
        "Cycles under three write policies, normalized to write-back with write-allocate "
        "(dashed line at 1.0), for the {storing} kernels that send at least 100 writes to "
        "memory under write-through; gmean: geometric mean over all {kernels} kernels "
        "(labelled). RTL simulation; in-order core, 1 KiB data cache of 8 sets of 4 ways, "
        "4-entry write buffer that does not merge, memory 10 cycles per line. WT: "
        "write-through; WB: write-back; no-allocate: a store miss does not fetch the line.",
    "sweep_l2.svg":
        "Cycles against the capacity of a 4-way second-level cache (L2) that answers in 4 "
        "cycles, normalized to the same machine without an L2 (dashed line at 1.0): "
        "geometric mean over all {all} kernels, since the L2 also serves the instruction "
        "cache. RTL simulation; in-order core, 1 KiB first-level caches (data cache 4-way), "
        "memory 50 cycles per line. Inclusive: the L2 takes a line back from a first-level "
        "cache before evicting it.",
}


def replacement_kernels(data):
    """The kernels on which the replacement policies differ at 1 KiB, and the
    (at most) 8 of them on which they differ most, in kernel order."""
    model, facts = data["model"], data["streams"]
    kernels = sorted(model["size"])
    differ = [k for k in kernels if len(set(model["repl"][k]["1024"].values())) > 1]
    widest = sorted(differ, key=lambda k: -(max(model["repl"][k]["1024"].values())
                                            - model["repl"][k]["1024"]["opt"])
                    / facts[k]["accesses"])[:8]
    return differ, [k for k in kernels if k in widest]


def storing_kernels(data):
    """Kernels that send at least 100 writes to memory under write-through."""
    return [k for k in sorted(data["model"]["size"])
            if data["rtl"]["w-wt-a"][k]["dc_mem_write"] >= 100]


def captions(data):
    """{chart file name: caption}, with the counts of `data` filled in."""
    fields = dict(kernels=len(data["model"]["size"]), all=len(data["streams"]),
                  shown=len(replacement_kernels(data)[1]), storing=len(storing_kernels(data)))
    return {name: text.format(**fields) for name, text in CAPTIONS.items()}


def size_ticks(values, count=4):
    """Miss-rate ticks from 0 for the fractions `values`, labelled in percent."""
    top = [t / 100 for t in svgplot.ticks(100 * max(max(values), 1e-9), count=count)]
    return top, svgplot.fmt(top, 100)


SMALL_H = 96                                    # one panel of a grid of kernels
SMALL_LEFT = svgplot.gutter([100], str, None)   # room for the widest tick label, "100"


def small_multiple(xlabels, series):
    """One kernel's panel: miss rate from 0, on its own scale."""
    yt, yfmt = size_ticks([v for _, values, _ in series for v in values], count=3)
    return lambda svg, box: svgplot.lines(svg, box, xlabels, series, yt, yfmt, xpad=6,
                                          left=SMALL_LEFT)


def normalized_lines(label, xlabels, series, xtitle):
    """A single-column line chart of cycles relative to a baseline at 1.0."""
    values = [v for _, vs, _ in series for v in vs] + [1.0]
    yt = svgplot.ticks(max(values), lo=min(values))
    return svgplot.figure(
        label, SINGLE,
        [lambda svg, box: svgplot.lines(svg, box, xlabels, series, yt, svgplot.fmt(yt),
                                        "Normalized cycles", xtitle, ref=1.0, xpad=14)],
        170, legend_entries=[(name, "line", style) for name, _, style in series])


def document(data):
    """Returns (markdown, {chart file name: SVG text})."""
    model, rtl, facts = data["model"], data["rtl"], data["streams"]
    agreement = data["agreement"]["summary"]
    kernels = sorted(model["size"])                 # kernels with data accesses
    everything = sorted(facts)
    charts = {}
    caption = captions(data)
    total = sum(facts[k]["accesses"] for k in kernels)

    def image(alt, name):
        """An image and its caption under it."""
        return [f"![{alt}](img/{name})", "", f"*{caption[name]}*"]

    def pooled(pick):
        """Misses of all kernels together, per data access."""
        return sum(pick(k) for k in kernels) / total

    def cycles(config, kernel):
        return rtl[config][kernel]["cycles"]

    def relative(config, base, among=None):
        return geomean(cycles(config, k) / cycles(base, k) for k in (among or kernels))

    out = [
        "# Design-space sweeps", "",
        "<!-- Generated by `python tools/regress.py sweep`. Do not edit: change",
        "tools/sweep.py and run `python tools/sweep.py`, which redraws this page",
        "and its charts from docs/data/sweeps.json without the RTL. -->", "",
        "What the cache's parameters do, one at a time: its size, its",
        "associativity, the size of a line, the replacement policy, the write",
        "policy, and the size and inclusion of a second level. Every table and",
        "chart here is written by one command, `python tools/regress.py sweep`.",
        "What the numbers mean for the design is in [RESULTS.md](RESULTS.md).", "",
        "## How the numbers are made", "",
        "Two engines produce them.", "",
        "- **The model** gives misses. Each kernel is run once on the golden model,",
        "  which notes every load and store. That sequence of accesses is then",
        "  replayed through a simulator of the cache, which takes a few",
        "  milliseconds per configuration and can also do what no hardware can:",
        "  evict the line that will be used furthest in the future (the optimal",
        "  policy, Belady's).",
        "- **The RTL** gives cycles. The in-order core runs every kernel on a",
        f"  smaller grid of {len(rtl)} machines, with the predictor of `bp2`, no",
        "  prefetchers and a 1 KiB direct-mapped instruction cache unless the",
        "  table says otherwise. Every run is checked as in the regression: commit",
        "  trace, final memory image and the caches' event logs.", "",
        "The two must agree exactly. At every point of the RTL grid the reference",
        "model (`tools/cachesim.py`) replays the same kernel on its own, from the",
        "golden model's accesses, knowing nothing of what the RTL did, and its",
        "counters are compared with the RTL's:", ""]
    out += table(["What is compared", "Runs", "Agree"], [
        ["Data cache: accesses, misses, evictions, write-backs, lines read from memory, "
         "writes to memory, stores that missed", agreement["data_points"],
         agreement["data_points"]],
        ["Instruction cache: misses, evictions, lines read from memory and lines taken "
         "back, the model replaying the fetches the RTL made", agreement["fetch_points"],
         agreement["fetch_points"]]],
        ["---", "---:", "---:"])
    out += [
        "",
        "The data side is compared wherever the model applies: every run without an",
        "inclusive second level, which takes lines out of the data cache for",
        "reasons the model of one cache cannot know. The instruction side cannot",
        "be replayed from the golden model at all, because fetch also reads",
        "instructions down mispredicted paths that the golden model never sees;",
        "there the model replays the fetches recorded in the RTL's own log and",
        "must miss exactly where the RTL did.",
        "",
        f"Lines are {LINE} bytes unless stated. The data-side sweeps use the "
        f"{len(kernels)} kernels",
        f"with at least {MIN_ACCESSES} data accesses:", ""]
    out += table(["Kernel", "Instructions", "Data accesses", "Stores", "Lines touched"],
                 [[f"`{k}`", facts[k]["instr"], facts[k]["accesses"], facts[k]["stores"],
                   facts[k]["lines"]] for k in kernels])

    # ---- size and associativity ------------------------------------------
    def misses(kernel, size, ways):
        return model["size"][kernel][f"{size}-{ways}"]

    out += ["", "## Cache size and associativity", "",
            "Model, LRU replacement. Miss rate of all data accesses of the kernels",
            "together. The last column is the floor: a fully associative cache with",
            "optimal replacement.", ""]
    out += image("Miss rate against cache size", "sweep_size.svg") + [""]
    rows = []
    for size in SIZES:
        rows.append([size_text(size)]
                    + [percent(pooled(lambda k, w=ways: misses(k, size, w))) for ways in WAYS]
                    + [percent(pooled(lambda k: model["floor"][k][str(size)]))])
    out += table(["Data cache"] + [ways_text(w).capitalize() for w in WAYS]
                 + ["Fully associative, optimal"], rows)
    short = {1: "DM", 2: "2-way", 4: "4-way", 8: "8-way", "full": "FA", "opt": "OPT"}
    series = [(short[w], [pooled(lambda k, s=size, w=w: misses(k, s, w)) for size in SIZES],
               STROKE[w]) for w in WAYS]
    series.append(("OPT", [pooled(lambda k, s=size: model["floor"][k][str(s)])
                           for size in SIZES], STROKE["opt"]))
    yt, yfmt = size_ticks([v for _, values, _ in series for v in values], count=6)
    charts["sweep_size.svg"] = svgplot.figure("Miss rate against cache size", SINGLE, [
        lambda svg, box: svgplot.lines(svg, box, [size_text(s) for s in SIZES], series, yt, yfmt,
                                       "Miss rate (%)", "Data-cache capacity", xpad=14)],
        185, legend_entries=[(name, "line", style) for name, _, style in series])

    shown = (1, 4, "full")
    cells = []
    for kernel in kernels:
        accesses = facts[kernel]["accesses"]
        series = [(short[w], [misses(kernel, s, w) / accesses for s in SIZES], STROKE[w])
                  for w in shown]
        cells.append(small_multiple([size_text(s, short=True) for s in SIZES], series))
    charts["sweep_size_kernels.svg"] = svgplot.figure(
        "Miss rate against cache size, per kernel", DOUBLE, cells, SMALL_H, cols=3,
        heads=kernels, ytitle="Miss rate (%)", xtitle="Data-cache capacity (bytes)",
        legend_entries=[(short[w], "line", STROKE[w]) for w in shown])
    out += ["", "Kernel by kernel, each on its own scale:", ""]
    out += image("Miss rate against cache size, per kernel", "sweep_size_kernels.svg")
    out += ["", "Misses at 1 KiB:", ""]
    out += table(["Kernel"] + [ways_text(w).capitalize() for w in WAYS]
                 + ["Fully associative, optimal"],
                 [[f"`{k}`"] + [misses(k, 1024, w) for w in WAYS] + [model["floor"][k]["1024"]]
                  for k in kernels])

    # More associativity is not always better.
    worse = []
    for kernel in kernels:
        cases = [(misses(kernel, size, b) - misses(kernel, size, a), size, a, b)
                 for size in SIZES for a, b in zip(WAYS, WAYS[1:])
                 if shape(size, a) != shape(size, b)
                 and misses(kernel, size, b) > misses(kernel, size, a)]
        if cases:
            extra, size, a, b = max(cases)
            worse.append([f"`{kernel}`", len(cases),
                          f"{size_text(size)}: {misses(kernel, size, a)} misses "
                          f"{ways_text(a)}, {misses(kernel, size, b)} {ways_text(b)}"])
    out += ["", "At the same size, more ways are not always fewer misses. Each step is",
            "from one associativity to the next in the table above, at one size:", ""]
    out += (table(["Kernel", "Steps that added misses", "Largest"], worse, ["---", "---:", "---"])
            if worse else ["No kernel has such a step."])

    base = "g-1024-1"
    out += ["", "RTL: cycles relative to the 1 KiB direct-mapped data cache, geometric mean",
            f"over the same {len(kernels)} kernels (below 1.00 is faster). Memory takes 10 "
            "cycles per line.", ""]
    out += image("Cycles against cache size", "sweep_size_cycles.svg") + [""]
    out += table(["Data cache"] + [ways_text(w).capitalize() for w in RTL_WAYS],
                 [[size_text(size)] + [ratio(relative(f"g-{size}-{w}", base)) for w in RTL_WAYS]
                  for size in RTL_SIZES])
    series = [(short[w], [relative(f"g-{size}-{w}", base) for size in RTL_SIZES], STROKE[w])
              for w in RTL_WAYS]
    charts["sweep_size_cycles.svg"] = normalized_lines(
        "Cycles against cache size", [size_text(s) for s in RTL_SIZES], series,
        "Data-cache capacity")

    # ---- line size ---------------------------------------------------------
    out += ["", "## Line size", "",
            "Model: a 1 KiB, 4-way LRU data cache divided into lines of each size, so",
            "larger lines mean fewer of them.", ""]
    out += image("Miss rate against line size", "sweep_line.svg") + [""]
    out += table(["Kernel"] + [f"{line} B" for line in LINES],
                 [[f"`{k}`"] + [percent(model["line"][k][str(line)] / facts[k]["accesses"])
                                for line in LINES] for k in kernels]
                 + [["All together"] + [percent(pooled(lambda k, l=line: model["line"][k][str(l)]))
                                        for line in LINES]])
    cells = [small_multiple([str(line) for line in LINES],
                            [("", [model["line"][k][str(line)] / facts[k]["accesses"]
                                   for line in LINES], ONE_LINE)]) for k in kernels]
    charts["sweep_line.svg"] = svgplot.figure(
        "Miss rate against line size, per kernel", DOUBLE, cells, SMALL_H, cols=3,
        heads=kernels, ytitle="Miss rate (%)", xtitle="Line size (bytes)")
    out += ["",
            "RTL: cycles relative to 32-byte lines, both caches 1 KiB (the data cache",
            "4-way). Memory takes 10 cycles per line whatever the line's size, so in",
            "these runs a larger line is fetched for free; the table shows what the",
            "misses cost, not what the wider transfer would.", ""]
    out += table(["Kernel"] + [f"{line} B" for line in LINES],
                 [[f"`{k}`"] + [ratio(cycles(BASE if line == LINE else f"b-{line}", k)
                                      / cycles(BASE, k)) for line in LINES] for k in kernels]
                 + [["Geometric mean"]
                    + [f"**{ratio(relative(BASE if line == LINE else f'b-{line}', BASE))}**"
                       for line in LINES]])

    # ---- replacement -------------------------------------------------------
    names = {"opt": "Optimal", "lru": "LRU", "fifo": "FIFO", "random": "Random",
             "plru": "Pseudo-LRU"}
    order = ("opt",) + REPLACEMENT
    differ, widest = replacement_kernels(data)
    same = [k for k in kernels if k not in differ]
    out += ["", "## Replacement policy against the optimal one", "",
            "Model: data cache misses in 8 sets of 4 ways (1 KiB). The optimal policy",
            "evicts the line whose next use is furthest in the future; no cache can",
            "miss less often with the same sets and ways. The four real policies are",
            "also in the RTL grid, where their counters equal the model's.", ""]
    out += image("Replacement policies", "sweep_repl.svg") + [""]
    out += table(["Kernel", "Data accesses"] + [names[p] for p in order],
                 [[f"`{k}`", facts[k]["accesses"]] + [model["repl"][k]["1024"][p] for p in order]
                  for k in differ]
                 + [[f"All {len(kernels)} kernels", total]
                    + [sum(model["repl"][k]["1024"][p] for k in kernels) for p in order]])
    if same:
        out += ["", "Left out, because every policy including the optimal one misses equally",
                "often: " + ", ".join(f"`{k}`" for k in same) + "."]
    labels = {"opt": "OPT", "lru": "LRU", "fifo": "FIFO", "random": "Random", "plru": "PLRU"}
    series = [(labels[p], [model["repl"][k]["1024"][p] / facts[k]["accesses"] for k in widest]
               + [pooled(lambda k, p=p: model["repl"][k]["1024"][p])], FILL[p]) for p in order]
    yt, yfmt = size_ticks([v for _, values, _ in series for v in values], count=5)
    last = len(widest)
    charts["sweep_repl.svg"] = svgplot.figure("Replacement policies", DOUBLE, [
        lambda svg, box: svgplot.bars(
            svg, box, widest + ["all"], series, yt, yfmt, "Miss rate (%)", sep_before=last,
            frac=0.8, weights=[1] * last + [2.4],
            value_labels=lambda g, s, v: [f"{100 * v:.1f}"] if g == last else None)],
        150, legend_entries=[(name, "bar", spec) for name, _, spec in series])
    out += ["", "The same comparison at other sizes (4 ways each): misses of all kernels",
            "together, relative to the optimal policy.", ""]
    out += table(["Data cache", "Optimal: misses"] + [names[p] for p in REPLACEMENT],
                 [[size_text(size), sum(model["repl"][k][str(size)]["opt"] for k in kernels)]
                  + [ratio(sum(model["repl"][k][str(size)][p] for k in kernels)
                           / sum(model["repl"][k][str(size)]["opt"] for k in kernels))
                     for p in REPLACEMENT] for size in REPL_SIZES])
    repl_config = {"lru": BASE, "fifo": "r-fifo", "random": "r-random", "plru": "r-plru"}
    out += ["", "RTL: cycles relative to LRU, at 8 sets of 4 ways.", ""]
    out += table(["Kernel"] + [names[p] for p in REPLACEMENT[1:]],
                 [[f"`{k}`"] + [ratio(cycles(repl_config[p], k) / cycles(BASE, k))
                                for p in REPLACEMENT[1:]] for k in differ]
                 + [[f"Geometric mean, all {len(kernels)} kernels"]
                    + [f"**{relative(repl_config[p], BASE):.3f}**" for p in REPLACEMENT[1:]]])

    # ---- classes of miss -----------------------------------------------------
    out += ["", "## Three kinds of miss", "",
            "Model, with the definitions of DDCA lecture 22. Compulsory: the first use",
            "of a line. Capacity: the further misses of a fully associative cache of",
            "the same size with optimal replacement. Conflict: every other miss of the",
            "cache itself. By these definitions what LRU loses to the optimal policy",
            "counts as conflict, too. A 1 KiB data cache, LRU.", ""]
    out += image("Kinds of miss", "sweep_classes.svg") + [""]
    rows = []
    for kernel in kernels:
        cells = [f"`{kernel}`", facts[kernel]["accesses"]]
        for ways in (1, 2, 4):
            cells.append(" / ".join(str(n) for n in model["classes"][kernel][str(ways)]))
        rows.append(cells)
    out += table(["Kernel", "Data accesses"]
                 + [f"{ways_text(w).capitalize()}: compulsory / capacity / conflict"
                    for w in (1, 2, 4)], rows)
    kinds = ("compulsory", "capacity", "conflict")
    xt = [0, 0.25, 0.5, 0.75, 1.0]

    def classes(ways):
        parts = [(kind.capitalize(), [model["classes"][k][str(ways)][i] / facts[k]["accesses"]
                                      for k in kernels], FILL[kind])
                 for i, kind in enumerate(kinds)]
        return lambda svg, box: svgplot.hstack(svg, box, kernels, parts, xt,
                                               svgplot.fmt(xt, 100), "Miss rate (%)")

    charts["sweep_classes.svg"] = svgplot.figure(
        "Three kinds of miss", DOUBLE, [classes(1), classes(4)], 15 * len(kernels) + 30, cols=2,
        subs=["(a) Direct-mapped", "(b) 4-way"],
        legend_entries=[(kind.capitalize(), "bar", FILL[kind]) for kind in kinds])

    # ---- write policy ----------------------------------------------------------
    storing = storing_kernels(data)
    out += ["", "## Write policy", "",
            "RTL: the four combinations of what a store does on a hit (write-back or",
            "write-through) and on a miss (allocate the line or not), each with a",
            "4-entry write buffer that does not merge. Data cache of 8 sets x 4 ways.",
            "Kernels that send fewer than 100 writes to memory under write-through are",
            "left out. Cycles are relative to write-back with allocation.", ""]
    out += image("Write policies", "sweep_write.svg") + [""]
    out += table(["Kernel", "Stores"] + [f"{text.capitalize()}: cycles" for _, text in WRITE],
                 [[f"`{k}`", facts[k]["stores"]]
                  + [f"{cycles(c, k)} ({ratio(cycles(c, k) / cycles(WRITE[0][0], k))})"
                     for c, _ in WRITE] for k in storing]
                 + [[f"Geometric mean, all {len(kernels)} kernels", ""]
                    + [f"**{ratio(relative(c, WRITE[0][0]))}**" for c, _ in WRITE]])
    out += ["", "Traffic: writes sent to memory / lines read from memory. A write is a",
            "whole line when a dirty line is evicted and the bytes of one store",
            "otherwise. The model gives the same numbers.", ""]
    out += table(["Kernel"] + [text.capitalize() for _, text in WRITE],
                 [[f"`{k}`"] + [f"{rtl[c][k]['dc_mem_write']} / {rtl[c][k]['dc_mem_read']}"
                                for c, _ in WRITE] for k in storing])
    base = WRITE[0][0]
    series = [(text.replace("write-through", "WT").replace("write-back", "WB"),
               [cycles(c, k) / cycles(base, k) for k in storing] + [relative(c, base)], FILL[c])
              for c, text in WRITE[1:]]
    yt = svgplot.ticks(max(v for _, values, _ in series for v in values))
    last = len(storing)
    charts["sweep_write.svg"] = svgplot.figure("Cycles under each write policy", DOUBLE, [
        lambda svg, box: svgplot.bars(
            svg, box, storing + ["gmean"], series, yt, svgplot.fmt(yt), "Normalized cycles",
            sep_before=last, rotate=-35, frac=0.78, ref=1.0, weights=[1] * last + [2.2],
            value_labels=lambda g, s, v: [f"{v:.2f}"] if g == last else None)],
        172, legend_entries=[(name, "bar", spec) for name, _, spec in series])

    # ---- second level ------------------------------------------------------------
    none = "l-none"
    out += ["", "## Second-level cache: size and inclusion", "",
            "RTL: the slow-memory machine of the hierarchy results (memory takes 50",
            "cycles per line; 1 KiB first-level caches, the data cache 4-way) with a",
            "4-way second-level cache of each size that answers in 4 cycles. Cycles",
            f"are relative to the machine without a second level: geometric mean over "
            f"all {len(everything)}",
            "kernels, since the second level serves the instruction cache as well.",
            "Lines taken back are those an inclusive second level removed from a",
            "first-level cache in order to evict them itself, summed over the kernels.", ""]
    out += image("Second-level cache", "sweep_l2.svg") + [""]

    def taken(config):
        return sum(rtl[config][k]["ic_inval"] + rtl[config][k]["dc_inval"] for k in everything)

    out += table(["Second-level cache", "Non-inclusive", "Inclusive", "Inclusive / non-inclusive",
                  "Lines taken back"],
                 [[f"{kib} KiB", ratio(relative(f"l-{kib}-n", none, everything)),
                   ratio(relative(f"l-{kib}-i", none, everything)),
                   ratio(relative(f"l-{kib}-i", f"l-{kib}-n", everything)),
                   taken(f"l-{kib}-i")] for kib in L2_KIB])
    series = [(f"{label} L2", [relative(f"l-{kib}-{kind}", none, everything) for kib in L2_KIB],
               STROKE[config])
              for kind, label, config in (("n", "Non-inclusive", "h-l2"),
                                          ("i", "Inclusive", "h-incl"))]
    charts["sweep_l2.svg"] = normalized_lines(
        "Cycles against second-level cache size", [f"{kib} KiB" for kib in L2_KIB], series,
        "L2 capacity")
    for kind, title in (("n", "Non-inclusive"), ("i", "Inclusive")):
        out += ["", f"{title}, kernel by kernel:", ""]
        out += table(["Kernel", "No second level: cycles"] + [f"{kib} KiB" for kib in L2_KIB],
                     [[f"`{k}`", cycles(none, k)]
                      + [ratio(cycles(f"l-{kib}-{kind}", k) / cycles(none, k)) for kib in L2_KIB]
                      for k in everything])

    # ---- instruction cache ---------------------------------------------------------
    busy = [k for k in everything
            if max(rtl[BASE if size == 1024 else f"i-{size}"][k]["ic_miss"]
                   for size in IC_SIZES) >= 50]
    out += ["", "## Instruction cache", "",
            "A direct-mapped instruction cache of each size. Each cell is the misses",
            "of the model replaying the instructions the program executed, then the",
            "misses of the RTL, which also fetches down mispredicted paths. The",
            "difference is what those fetches add, or save when they bring a line in",
            "early. Kernels that never reach 50 misses are left out.", ""]
    out += table(["Kernel", "Code, in 32-byte lines"] + [size_text(size) for size in IC_SIZES],
                 [[f"`{k}`", facts[k]["code_lines"]]
                  + [f"{model['fetch'][k][str(size)]} / "
                     f"{rtl[BASE if size == 1024 else f'i-{size}'][k]['ic_miss']}"
                     for size in IC_SIZES] for k in busy])
    return "\n".join(out) + "\n", charts


def write_outputs(root, data):
    """Write the data file, the document and the charts."""
    markdown, charts = document(data)
    paths = {os.path.join(root, "docs", "data", "sweeps.json"): dump(data),
             os.path.join(root, "docs", "SWEEPS.md"): markdown}
    for name, svg in charts.items():
        paths[os.path.join(root, "docs", "img", name)] = svg
    for path, content in paths.items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
    return sorted(paths)


def save_data(root, data):
    """Write the data file alone."""
    path = os.path.join(root, "docs", "data", "sweeps.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(dump(data))
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Redraw docs/SWEEPS.md and its charts from docs/data/sweeps.json, "
                    "without running the RTL sweep.")
    parser.add_argument("--dry-run", metavar="DIR",
                        help="write SWEEPS.md and the charts to DIR instead of docs/")
    args = parser.parse_args(argv)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "docs", "data", "sweeps.json"), encoding="utf-8") as handle:
        data = json.load(handle)
    if not args.dry_run:
        print(f"wrote {len(write_outputs(root, data))} files under docs/")
        return 0
    markdown, charts = document(data)
    os.makedirs(args.dry_run, exist_ok=True)
    for name, text in {"SWEEPS.md": markdown, **charts}.items():
        with open(os.path.join(args.dry_run, name), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    print(f"wrote SWEEPS.md and {len(charts)} charts to {args.dry_run}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
