#!/usr/bin/env python3
"""figures - the charts and diagrams that tell the project's story.

    python tools/figures.py                # write docs/img/*.svg
    python tools/figures.py --collect      # first refresh docs/data/project.json
    python tools/figures.py --png FOLDER   # also PNG copies of every figure
    python tools/figures.py --preview DIR  # every figure, sweep charts too, as SVG and
                                           # PNG in DIR, checked for overlapping text

The sweep charts and docs/SWEEPS.md are written by tools/sweep.py, the charts
of docs/REAL_PROGRAMS.md (real_*.svg) by tools/real.py.
"""

import argparse
import ast
import html
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import real     # noqa: E402
import svgplot  # noqa: E402
import sweep    # noqa: E402
from figstyle import FS_M, FS_S  # noqa: E402
from svgplot import DOUBLE, FILL, ONE, ONE_LINE, SINGLE, STROKE, S  # noqa: E402

DATA = os.path.join(ROOT, "docs", "data", "project.json")
SWEEPS = os.path.join(ROOT, "docs", "data", "sweeps.json")
IMG = os.path.join(ROOT, "docs", "img")

# Counters of a bench run that the charts use.
KEPT = ("cycles", "instret", "branches", "branch_mis", "jumps", "jump_mis", "dc_access",
        "dc_miss", "ic_miss")
# The commit at which each phase was finished, in the repository the project was
# developed in (several phases share one).
COMMITS = (("1", "145dbce"), ("3", "5b97a91"), ("5", "93efe68"), ("6", "3fed68a"),
           ("7", "5d6cabd"), ("8", "2110880"), ("9", "81a9df8"))
LAST_PHASE = "10"           # measured from the files as they are
BUG_GROUPS = (("Pipeline", 14), ("Exceptions and CSRs", 16), ("Memory stalls", 6),
              ("Cache", 8), ("Misprediction recovery", 6), ("Predictor policy", 9),
              ("Prefetching in the cache", 7), ("Prefetcher policy", 7),
              ("Out-of-order core", 29), ("Two instructions per cycle", 36),
              ("Cache policies that lose data", 14), ("Cache policies that only misbehave", 12),
              ("Between the cache levels", 9), ("Inclusion", 15), ("Victim buffer", 10))


# --------------------------------------------------------------------------
# Collecting the numbers
# --------------------------------------------------------------------------
def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout


def code_lines(text, python):
    """Lines that hold code: no blank lines, comments or docstrings."""
    if not python:
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        return sum(bool(line.split("//")[0].strip()) for line in text.splitlines())
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return sum(bool(line.strip()) and not line.strip().startswith("#")
                   for line in text.splitlines())
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                skip.update(range(first.lineno, first.end_lineno + 1))
    used = set()
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type in (tokenize.NAME, tokenize.OP, tokenize.NUMBER, tokenize.STRING):
            used.update(range(token.start[0], token.end[0] + 1))
    return len(used - skip)


def size_of(files, read):
    """Lines of code in each part of the project. files: paths; read(path):
    text."""
    def lines(prefixes, suffixes, without=()):
        return sum(code_lines(read(path), path.endswith(".py")) for path in files
                   if path.startswith(prefixes) and path.endswith(suffixes)
                   and not path.startswith(without))
    tests = ("tests/", "tools/tests/")      # where the unit tests have lived
    return {"rtl": lines("rtl/", (".sv",)), "tb": lines("tb/", (".sv", ".v")),
            "tools": lines("tools/", (".py",), without=tests), "tests": lines(tests, (".py",)),
            "directed": sum(p.startswith("sw/tests/") and p.endswith(".S") for p in files),
            "kernels": sum(p.startswith("sw/bench/") and p.endswith(".S") for p in files)}


def bugs_in(verification_text):
    found = re.findall(r"All (\d+) are currently caught", verification_text)
    return int(found[0]) if found else 0


def collect_history(recorded=()):
    """Sizes at the end of each phase. Without the commits, the recorded
    sizes of the earlier phases are kept and only the last one is measured."""
    history = []
    for phase, commit in COMMITS:
        files = git("ls-tree", "-r", "--name-only", commit).splitlines()
        if not files:
            history = [entry for entry in recorded if entry["phase"] != LAST_PHASE]
            if not history:
                return None
            break
        entry = size_of(files, lambda path, c=commit: git("show", f"{c}:{path}"))
        entry.update(phase=phase, bugs=bugs_in(git("show", f"{commit}:docs/VERIFICATION.md")))
        history.append(entry)
    files = []
    for folder in ("rtl", "tb", "tools", "sw"):
        for base, _, names in os.walk(os.path.join(ROOT, folder)):
            files += [os.path.relpath(os.path.join(base, name), ROOT).replace("\\", "/")
                      for name in names]

    def read(path):
        with open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as handle:
            return handle.read()

    entry = size_of(sorted(files), read)
    entry.update(phase=LAST_PHASE, bugs=bugs_in(read("docs/VERIFICATION.md")))
    return history + [entry]


def collect_bench():
    path = os.path.join(ROOT, "build", "bench_stats.json")
    if not os.path.exists(path):
        return None
    import regress
    with open(path, encoding="utf-8") as handle:
        saved = json.load(handle)
    runs = {key: {name: stats[name] for name in KEPT if name in stats}
            for key, stats in saved["table"].items()}
    stairs = {}
    for size in regress.WS_SIZES:
        for name in regress.STAIR_CONFIGS:
            short = saved["staircase"][f"{size}/{regress.WS_READS}@{name}"]
            long = saved["staircase"][f"{size}/{2 * regress.WS_READS}@{name}"]
            stairs[f"{size}@{name}"] = round(
                1 + (long["dc_wait"] - short["dc_wait"])
                / (long["dc_access"] - short["dc_access"]), 4)
    first = [k for k in saved["kernels"]
             if k not in regress.POLICY_KERNELS and k not in regress.HIER_KERNELS]
    return {"runs": runs, "staircase": stairs,
            "kernels": {"first": first, "all": saved["kernels"]}}


def collect_mutation(path):
    if not path or not os.path.exists(path):
        return None
    seen = {"results": 0, "model": 0, "invariant": 0, "blocks": 0}
    total = 0
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if not line.startswith("CAUGHT"):
                if line.startswith(("MISSED", "INVALID")):
                    raise SystemExit(f"{path}: not the report of a clean run: {line.strip()}")
                continue
            total += 1
            tags = re.search(r"\[([^\]]*)\]\s*$", line)
            tags = {tag.strip() for tag in tags.group(1).split(",")} if tags else set()
            if tags & {"trace", "memory"}:
                seen["results"] += 1
            elif "model" in tags:
                seen["model"] += 1
            elif "invariant" in tags:
                seen["invariant"] += 1
            else:
                seen["blocks"] += 1
    if total != sum(count for _, count in BUG_GROUPS):
        raise SystemExit(f"{path}: {total} bugs, but the groups add up to "
                         f"{sum(count for _, count in BUG_GROUPS)}")
    return {"total": total, "seen": seen}


def collect(mutation_log):
    data = load() if os.path.exists(DATA) else {}
    for section, value in (("bench", collect_bench()), ("mutation", collect_mutation(mutation_log)),
                           ("history", collect_history(data.get("history", ())))):
        if value is None:
            print(f"{section}: source not available, kept as it was")
        else:
            data[section] = value
    os.makedirs(os.path.dirname(DATA), exist_ok=True)
    with open(DATA, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(dump(data))
    return data


def dump(data):
    """One line per run or entry, so that a change shows as a small diff."""
    def block(value, indent):
        pad = " " * indent
        if isinstance(value, dict) and value and all(isinstance(v, (dict, list))
                                                     for v in value.values()):
            keys = list(value)
            inner = [f"{pad} {json.dumps(key)}: {block(value[key], indent + 1)}"
                     + ("," if key != keys[-1] else "") for key in keys]
            return "{\n" + "\n".join(inner) + f"\n{pad}}}"
        if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            inner = [f"{pad} {json.dumps(item, separators=(',', ':'))}"
                     + ("," if index != len(value) - 1 else "")
                     for index, item in enumerate(value)]
            return "[\n" + "\n".join(inner) + f"\n{pad}]"
        return json.dumps(value, separators=(",", ":"))
    return block(data, 0) + "\n"


def load():
    with open(DATA, encoding="utf-8") as handle:
        return json.load(handle)


def load_sweeps():
    with open(SWEEPS, encoding="utf-8") as handle:
        return json.load(handle)


# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------
def geomean(values):
    values = list(values)
    return math.exp(sum(map(math.log, values)) / len(values))


TIMES = "×"
# The cumulative steps from the machine without caches to the finished one.
STEPS = (("nocache", "Base"), ("dm", "+L1 I/D"), ("pf-stride", "+2-way,\nBP, PF"),
         ("ooo-32", "+OoO"), ("ss", "+2-wide"))
# Each component on the kernel written to show what it is for: (label,
# kernel, configuration, the same machine without the component).
GAINS = (("2-way (conflict)", "conflict", "2way", "dm"),
         ("Victim buffer (conflict)", "conflict", "dm-vb", "dm"),
         ("2-bit BP (calls)", "calls", "bp2", "2way"),
         ("2-bit BP (loop_nest)", "loop_nest", "bp2", "2way"),
         ("Stride PF (array_sum)", "array_sum", "pf-stride", "bp2"),
         ("Stride vs next-line (stride_walk)", "stride_walk", "pf-stride", "pf-next"),
         ("I-prefetch (code_walk)", "code_walk", "pf-next", "bp2"),
         ("OoO (miss_indep)", "miss_indep", "ooo-32", "pf-stride"),
         ("2-wide (ilp_chains)", "ilp_chains", "ss", "ooo-32"),
         ("LRU vs FIFO (lru_fifo)", "lru_fifo", "lru", "fifo"),
         ("Random vs LRU (ways_plus_one)", "ways_plus_one", "random", "lru"),
         ("WT + buffer (store_hot)", "store_hot", "wt-buf", "wt"),
         ("No-alloc. + merging (fill)", "fill", "wb-na-merge", "lru"),
         ("L2 (ws_walk)", "ws_walk", "h-l2", "h-l1"),
         ("L2 + victim buffer (incl_victim)", "incl_victim", "h-vb", "h-l2"))
# ... and on the kernels written to show its limits.
LIMITS = (("2-wide (code_walk)", "code_walk", "ss", "ooo-32"),
          ("2-way (sieve)", "sieve", "2way", "dm"),
          ("OoO (branch_alt)", "branch_alt", "ooo-32", "pf-stride"),
          ("L2 (stride_walk)", "stride_walk", "h-l2", "h-l1"),
          ("32-entry ROB (array_sum)", "array_sum", "ooo-32", "ooo"),
          ("Next-line PF (list_walk)", "list_walk", "pf-next", "bp2"),
          ("Next-line PF (stride_walk)", "stride_walk", "pf-next", "bp2"),
          ("Inclusive L2 (incl_victim)", "incl_victim", "h-incl", "h-l1"),
          ("LRU vs random (ways_plus_one)", "ways_plus_one", "lru", "random"),
          ("FIFO vs LRU (lru_fifo)", "lru_fifo", "fifo", "lru"),
          ("WT, no buffer (store_hot)", "store_hot", "wt", "lru"),
          ("PF above L2 (lru_fifo)", "lru_fifo", "h-pf", "h-l2"),
          ("PF above L2 (incl_victim)", "incl_victim", "h-pf", "h-l2"))
DETECTED = (("results", "Wrong result"), ("model", "Cache model only"),
            ("invariant", "RTL invariant only"), ("blocks", "Block testbench only"))

CAPTIONS = {
    "speedup.svg":
        "Cumulative speedup of each design step over the same five-stage in-order pipeline "
        "with no caches and a 10-cycle memory: geometric mean of the cycle counts of the "
        "{first} kernels in RTL simulation, every run checked against the golden model. "
        "Labels give the cumulative speedup and, in parentheses, the gain of that step alone. "
        "L1 I/D: 1 KiB direct-mapped instruction and data caches; 2-way: a 2-way data cache; "
        "BP: 64-entry BTB with 2-bit counters; PF: next-line instruction and stride data "
        "prefetchers; OoO: out-of-order core with a 32-entry ROB; 2-wide: two instructions "
        "per cycle.",
    "speedup_kernels.svg":
        "Per-kernel speedup over the in-order pipeline with no caches and a 10-cycle memory "
        "after each cumulative design step, kernels sorted by final speedup; RTL simulation. "
        "gmean: geometric mean over the {first} kernels (labelled). L1 I/D: 1 KiB "
        "direct-mapped instruction and data caches; 2-way: a 2-way data cache; BP: 2-bit "
        "branch predictor; PF: next-line instruction and stride data prefetchers; OoO: "
        "out-of-order core with a 32-entry ROB; 2-wide: two instructions per cycle.",
    "staircase.svg":
        "Average cost of a load as one loop reads a working set of growing size (log scale). "
        "In-order core, 1 KiB 4-way L1D, 8 KiB 4-way L2 answering in 4 cycles, memory 50 "
        "cycles per line. Dotted lines mark the cache capacities: a load costs {l1} cycle "
        "while the set fits the L1D, {l2} while it fits the L2, and {mem_l1} (L1 only), "
        "{mem_l2} (L2) or {mem_incl} (inclusive L2) once it comes from memory.",
    "branch.svg":
        "Branch and jump mispredictions per 1,000 retired instructions (MPKI) of the "
        "in-order core, for the {branchy} kernels with at least 60 MPKI without a predictor. "
        "None: fetch always predicts not taken, so every taken branch and every jump is "
        "mispredicted; 1-bit: a 64-entry BTB that repeats the last outcome; 2-bit: the same "
        "BTB with 2-bit saturating counters. A misprediction costs two cycles. 1 KiB "
        "caches (2-way data cache), memory 10 cycles per line.",
    "prefetch.svg":
        "Cycles with prefetching, normalized to the same in-order machine without "
        "prefetchers (2-bit predictor, 1 KiB caches, 2-way data cache, memory 10 cycles per "
        "line); below 1.0 is faster. Kernels that either prefetcher changes by more than 3%. "
        "Next-line: both caches fetch the next line on a miss; stride: the instruction cache "
        "keeps next-line and the data cache learns a constant stride per load.",
    "cores.svg":
        "Instructions per cycle (IPC) of three cores on the same memory system (1 KiB "
        "caches, 2-way data cache, 2-bit predictor, next-line and stride prefetchers, memory "
        "10 cycles per line), kernels sorted by the 2-wide IPC. The dashed line at 1 is the "
        "ceiling of any one-wide core. OoO: out-of-order (Tomasulo with a 32-entry ROB, "
        "16 reservation stations, 16-entry load/store queue); gmean: geometric mean over "
        "the {first} kernels (labelled).",
    "hierarchy.svg":
        "Cycles with an 8 KiB 4-way second-level cache (L2) that answers in 4 cycles, "
        "normalized to the two 1 KiB first-level caches alone, for all {all} kernels "
        "(sorted by the non-inclusive result); memory 50 cycles per line, in-order core. "
        "Below the dashed line at 1.0 the L2 helps; above it, it hurts. Inclusive: the L2 "
        "takes a line back from the first level before evicting it. gmean: geometric mean "
        "over the {all} kernels (labelled).",
    "caches.svg":
        "Data-cache miss rate of a 1 KiB data cache, direct-mapped and 2-way set-associative "
        "(32 B lines, LRU), for the {busy} kernels with at least 1,000 data accesses; RTL "
        "counters, in-order core. Rates below 5% are labelled. conflict alternates between "
        "two arrays that map to the same sets; stride_walk touches 512 lines in turn, far "
        "more than 1 KiB holds.",
    "policy_repl.svg":
        "Cycles under three replacement policies, normalized to LRU, in a 1 KiB data cache "
        "of 8 sets of 4 ways (in-order core, memory 10 cycles per line); below 1.0 is faster "
        "than LRU. Only the {differ} kernels on which a policy differs from LRU by more than "
        "1.5% are shown; the other {same} are within 1.5% under all four. PLRU: tree "
        "pseudo-LRU. lru_fifo was written for LRU, ways_plus_one against it.",
    "policy_write.svg":
        "Cycles under four store policies, normalized to write-back with write-allocate and "
        "no write buffer, for the {storing} kernels that write-through slows by more than "
        "10%. 1 KiB data cache of 8 sets of 4 ways, in-order core, memory 10 cycles per "
        "line. WT: write-through; WB: write-back; buffer: 4-entry write buffer; merging: "
        "4-entry buffer that merges stores to the same line; no-alloc.: a store miss does "
        "not fetch the line.",
    "gains.svg":
        "Where each component helped most: speedup of the same machine with the component "
        "over without it, each on the kernel (in parentheses) written to show what it is "
        "for; the dashed line marks no change. 2-way vs a direct-mapped data cache; victim "
        "buffer: 4 entries beside a direct-mapped data cache; BP: 2-bit branch predictor vs "
        "none; PF: prefetcher vs none (stride vs next-line: the stride data prefetcher in "
        "place of next-line; I-prefetch: next-line prefetching of both caches); OoO: "
        "out-of-order vs in-order core; 2-wide vs one-wide out-of-order; LRU vs FIFO and "
        "random vs LRU replacement; WT + buffer: a 4-entry write buffer under write-through; "
        "no-alloc. + merging: write-back without write-allocate and with a merging buffer, "
        "vs write-back with allocation; L2: an 8 KiB second level vs none, memory 50 "
        "cycles per line; L2 + victim buffer: a data victim buffer added above that L2.",
    "no_help.svg":
        "Where a component did not help: cycles of the same machine with the component, "
        "normalized to without it, each on a kernel (in parentheses) written to show its "
        "limit; the dashed line at 1.0 marks no change and longer bars are slower. 2-wide "
        "vs one-wide out-of-order; 2-way vs a direct-mapped data cache; OoO: out-of-order "
        "vs in-order core; L2: an 8 KiB second level vs none, memory 50 cycles per line; "
        "32-entry ROB: the out-of-order core with a 32-entry instead of a 16-entry ROB; "
        "next-line PF: next-line prefetching of both caches vs none; inclusive L2 vs no "
        "L2; LRU vs random and FIFO vs LRU replacement; WT, no buffer: write-through "
        "without a write buffer vs write-back; PF above L2: next-line and stride "
        "prefetchers added to the machine with an L2.",
    "planted_bugs.svg":
        "Mutation testing: {bugs} bugs planted in the RTL one at a time, all {bugs} caught. "
        "(a) Planted bugs by the part of the design they break. (b) The first check that "
        "noticed each: a wrong result (the commit trace or final memory image differs from "
        "the golden model), or, for the {silent} bugs that change no program's result, "
        "only the cache model replaying the caches' event logs, only an invariant checked "
        "inside the RTL, or only a block's own testbench.",
    "growth.svg":
        "How the project grew, at the end of each phase that has its own commit: (a) lines "
        "of RTL, (b) lines of the code that checks it (testbenches, tools and unit tests), "
        "(c) bugs planted by the mutation check, (d) programs (directed tests and "
        "benchmark kernels). kLoC: thousands of lines of code, without blank lines, "
        "comments or docstrings.",
    "anomalies.svg":
        "Three results against the rule of thumb, as data-cache misses counted by the "
        "trace-driven cache model (which matched the RTL's counters in every run where the "
        "two were compared); bars from 0, values labelled. (a) ways_plus_one cycles over "
        "five lines (4,005 accesses) in a 1 KiB cache: more ways, more misses, until a set "
        "holds all five. (b) stride_walk reads one value every 64 bytes, 512 lines in all "
        "(7,680 accesses): a 16 KiB cache as large as the data still misses on every access "
        "unless fully associative. (c) ways_plus_one in 8 sets of 4 ways under each "
        "replacement policy: LRU is the worst choice. DM: direct-mapped; FA: fully "
        "associative (LRU); PLRU: tree pseudo-LRU; OPT: Belady's optimal policy.",
}


def charts(data):
    """{file name: SVG text} for every chart."""
    runs, kernels = data["bench"]["runs"], data["bench"]["kernels"]
    first, everything = kernels["first"], kernels["all"]
    out = {}

    def run(kernel, config):
        return runs[f"{kernel}@{config}"]

    def cycles(kernel, config):
        return run(kernel, config)["cycles"]

    def relative(kernel, config, base):
        return cycles(kernel, config) / cycles(kernel, base)

    def short(g, s, v):
        return [f"{v:.2f}"]

    # ---- the whole journey ------------------------------------------------
    speed = {c: geomean(cycles(k, "nocache") / cycles(k, c) for k in first) for c, _ in STEPS}
    steps = [speed[c] for c, _ in STEPS]

    def step_labels(g, s, v):
        return [f"{v:.1f}{TIMES}"] + ([f"({TIMES}{v / steps[g - 1]:.2f})"] if g else [])

    yt = svgplot.ticks(steps[-1] * 1.2, count=3)
    out["speedup.svg"] = svgplot.figure("Speedup of each design step", SINGLE, [
        lambda svg, box: svgplot.bars(
            svg, box, [label for _, label in STEPS],
            [("", steps, [FILL[c] for c, _ in STEPS])], yt, svgplot.fmt(yt),
            f"Speedup ({TIMES})", value_labels=step_labels, frac=0.62)], 172)

    per = {k: {c: cycles(k, "nocache") / cycles(k, c) for c, _ in STEPS} for k in first}
    order = sorted(first, key=lambda k: -per[k]["ss"])
    gm = len(order)
    yt = svgplot.ticks(max(per[k]["ss"] for k in first), count=5)
    out["speedup_kernels.svg"] = svgplot.figure(
        "Speedup of each step, per kernel", DOUBLE, [
            lambda svg, box: svgplot.bars(
                svg, box, order + ["gmean"],
                [(label, [per[k][c] for k in order] + [speed[c]], FILL[c])
                 for c, label in STEPS[1:]],
                yt, svgplot.fmt(yt), f"Speedup ({TIMES})", sep_before=gm, rotate=-35, frac=0.78,
                weights=[1] * gm + [2.1],
                value_labels=lambda g, s, v: [f"{v:.1f}"] if g == gm else None)],
        196, legend_entries=[(label.replace("\n", " "), "bar", FILL[c])
                             for c, label in STEPS[1:]])

    # ---- the staircase -----------------------------------------------------
    stairs = data["bench"]["staircase"]
    sizes = sorted({int(key.split("@")[0]) for key in stairs})
    levels = (("h-l1", "L1 only"), ("h-l2", "+8 KiB L2"), ("h-incl", "+8 KiB L2, inclusive"))
    big = sizes[-1]
    cost = dict(l1=stairs[f"{sizes[0]}@h-l1"], l2=stairs["2048@h-l2"],
                mem_l1=stairs[f"{big}@h-l1"], mem_l2=stairs[f"{big}@h-l2"],
                mem_incl=stairs[f"{big}@h-incl"])

    def annotate(svg, g, layer):
        x_of, y_of, ink = g["x_of"], g["y_of"], S["ann"]
        if layer == "under":
            for size, text in ((1024, "L1D size"), (8192, "L2 size")):
                i = sizes.index(size)
                x = (x_of(i) + x_of(i + 1)) / 2
                svg.line(x, g["y0"], x, g["y1"], ink, 0.6, dash="1.5 1.5", nc=True)
                svg.text(x - 3, g["y0"] + 4 + FS_S * 0.8, text, FS_S, "end", fill=ink)
            return
        svg.text(x_of(1), y_of(cost["l1"]) - 5, f"{cost['l1']:g} (L1 hit)", FS_S, "middle",
                 fill=ink)
        svg.text((x_of(3) + x_of(4)) / 2, y_of(cost["l2"]) - 5, f"{cost['l2']:g} (L2 hit)",
                 FS_S, "middle", fill=ink)
        svg.text(x_of(4), y_of(cost["mem_l1"]) + 10.5, f"{cost['mem_l1']:g}", FS_S, "middle",
                 fill=ink)
        svg.text((x_of(len(sizes) - 2) + x_of(len(sizes) - 1)) / 2,
                 y_of(cost["mem_incl"]) - 5, f"{cost['mem_l2']:g} / {cost['mem_incl']:g}",
                 FS_S, "middle", fill=ink)

    out["staircase.svg"] = svgplot.figure("Cycles per load against working-set size", SINGLE, [
        lambda svg, box: svgplot.lines(
            svg, box, [size_label(s) for s in sizes],
            [(label, [stairs[f"{s}@{c}"] for s in sizes], STROKE[c]) for c, label in levels],
            [1, 2, 5, 10, 20, 50, 100], lambda t: f"{t:g}", "Cycles per load",
            "Working-set size (bytes)", log=True, xpad=14, annotate=annotate,
            minor=[3, 4, 6, 7, 8, 9, 30, 40, 60, 70, 80, 90])],
        185, legend_entries=[(label, "line", STROKE[c]) for c, label in levels])

    # ---- branch prediction ---------------------------------------------------
    def mpki(kernel, config):
        stats = run(kernel, config)
        return 1000 * (stats["branch_mis"] + stats["jump_mis"]) / stats["instret"]

    branchy = [k for k in first if mpki(k, "2way") >= 60]
    predictors = (("2way", "None"), ("bp1", "1-bit"), ("bp2", "2-bit"))
    yt = svgplot.ticks(max(mpki(k, "2way") for k in branchy), count=5)
    out["branch.svg"] = svgplot.figure("Branch mispredictions per kilo-instruction", SINGLE, [
        lambda svg, box: svgplot.bars(
            svg, box, branchy,
            [(label, [mpki(k, c) for k in branchy], FILL[c]) for c, label in predictors],
            yt, svgplot.fmt(yt), "MPKI", rotate=-35, frac=0.8)],
        168, legend_entries=[(label, "bar", FILL[c]) for c, label in predictors])

    # ---- prefetching -----------------------------------------------------------
    prefetchers = (("pf-next", "Next-line"), ("pf-stride", "Stride"))
    moved = [k for k in first
             if any(abs(relative(k, c, "bp2") - 1) > 0.03 for c, _ in prefetchers)]
    yt = svgplot.ticks(max(relative(k, c, "bp2") for k in moved for c, _ in prefetchers))
    out["prefetch.svg"] = svgplot.figure("Cycles with prefetching", SINGLE, [
        lambda svg, box: svgplot.bars(
            svg, box, moved,
            [(label, [relative(k, c, "bp2") for k in moved], FILL[c]) for c, label in prefetchers],
            yt, svgplot.fmt(yt), "Normalized cycles", rotate=-35, frac=0.74, ref=1.0)],
        168, legend_entries=[(label, "bar", FILL[c]) for c, label in prefetchers])

    # ---- the cores ---------------------------------------------------------------
    cores = (("pf-stride", "In-order"), ("ooo-32", "OoO, 1-wide"), ("ss", "OoO, 2-wide"))

    def ipc(kernel, config):
        stats = run(kernel, config)
        return stats["instret"] / stats["cycles"]

    order = sorted(first, key=lambda k: -ipc(k, "ss"))
    yt = svgplot.ticks(max(ipc(k, "ss") for k in first))
    out["cores.svg"] = svgplot.figure("Instructions per cycle of three cores", DOUBLE, [
        lambda svg, box: svgplot.bars(
            svg, box, order + ["gmean"],
            [(label, [ipc(k, c) for k in order] + [geomean(ipc(k, c) for k in first)], FILL[c])
             for c, label in cores],
            yt, svgplot.fmt(yt), "IPC", sep_before=gm, rotate=-35, frac=0.78, ref=1.0,
            weights=[1] * gm + [2.4], value_labels=lambda g, s, v: short(g, s, v) if g == gm
            else None)],
        178, legend_entries=[(label, "bar", FILL[c]) for c, label in cores])

    # ---- the second level ------------------------------------------------------------
    l2s = (("h-l2", "+8 KiB L2"), ("h-incl", "+8 KiB L2, inclusive"))
    order = sorted(everything, key=lambda k: (relative(k, "h-l2", "h-l1"), k))
    yt = svgplot.ticks(max(relative(k, c, "h-l1") for k in everything for c, _ in l2s))
    na = len(order)
    out["hierarchy.svg"] = svgplot.figure("Cycles with a second-level cache", DOUBLE, [
        lambda svg, box: svgplot.bars(
            svg, box, order + ["gmean"],
            [(label, [relative(k, c, "h-l1") for k in order]
              + [geomean(relative(k, c, "h-l1") for k in everything)], FILL[c])
             for c, label in l2s],
            yt, svgplot.fmt(yt), "Normalized cycles", sep_before=na, rotate=-35, frac=0.74,
            ref=1.0, weights=[1] * na + [2.4],
            value_labels=lambda g, s, v: short(g, s, v) if g == na else None)],
        178, legend_entries=[(label, "bar", FILL[c]) for c, label in l2s])

    # ---- the first-level data cache ------------------------------------------------------
    def miss_rate(kernel, config):
        stats = run(kernel, config)
        return 100 * stats["dc_miss"] / stats["dc_access"]

    busy = [k for k in first if run(k, "dm")["dc_access"] >= 1000]
    shapes = (("dm", "Direct-mapped"), ("2way", "2-way"))
    out["caches.svg"] = svgplot.figure("Data-cache miss rate, direct-mapped and 2-way", SINGLE, [
        lambda svg, box: svgplot.bars(
            svg, box, busy,
            [(label, [miss_rate(k, c) for k in busy], FILL[c]) for c, label in shapes],
            [0, 25, 50, 75, 100], lambda t: f"{t:g}", "Miss rate (%)", rotate=-35, frac=0.72,
            value_labels=lambda g, s, v: [f"{v:.1f}"] if v < 5 else None, vl_rotate=True)],
        168, legend_entries=[(label, "bar", FILL[c]) for c, label in shapes])

    # ---- cache policies --------------------------------------------------------------------
    policy_kernels = [k for k in everything if f"{k}@lru" in runs]
    policies = (("fifo", "FIFO"), ("random", "Random"), ("plru", "PLRU"))
    differ = [k for k in policy_kernels
              if any(abs(relative(k, c, "lru") - 1) > 0.015 for c, _ in policies)]
    yt = svgplot.ticks(max(relative(k, c, "lru") for k in differ for c, _ in policies) * 1.12)
    out["policy_repl.svg"] = svgplot.figure("Cycles under each replacement policy", SINGLE, [
        lambda svg, box: svgplot.bars(
            svg, box, differ,
            [(label, [relative(k, c, "lru") for k in differ], FILL[c]) for c, label in policies],
            yt, svgplot.fmt(yt), "Normalized cycles", frac=0.84, ref=1.0, value_labels=short,
            vl_rotate=True)],
        160, legend_entries=[(label, "bar", FILL[c]) for c, label in policies])

    stores = (("wt", "WT"), ("wt-buf", "WT + buffer"), ("wt-merge", "WT + merging"),
              ("wb-na-merge", "WB, no-alloc. + merging"))
    storing = [k for k in policy_kernels if relative(k, "wt", "lru") > 1.1]
    yt = svgplot.ticks(max(relative(k, c, "lru") for k in storing for c, _ in stores))
    out["policy_write.svg"] = svgplot.figure("Cycles under each store policy", SINGLE, [
        lambda svg, box: svgplot.bars(
            svg, box, storing,
            [(label, [relative(k, c, "lru") for k in storing], FILL[c]) for c, label in stores],
            yt, svgplot.fmt(yt), "Normalized cycles", rotate=-35, frac=0.8, ref=1.0)],
        168, legend_entries=[(label, "bar", FILL[c]) for c, label in stores])

    # ---- where it helped most, and where it did not ----------------------------------------
    rows = sorted(((label, cycles(kernel, base) / cycles(kernel, config), ONE)
                   for label, kernel, config, base in GAINS), key=lambda row: -row[1])
    xt = svgplot.ticks(max(row[1] for row in rows))
    out["gains.svg"] = svgplot.figure(
        "Where each component helped most", SINGLE,
        [lambda svg, box: svgplot.hbars(svg, box, rows, xt, svgplot.fmt(xt), f"Speedup ({TIMES})",
                                        value_fmt=lambda v: f"{v:.2f}", ref=1.0)],
        14 * len(rows) + 30)
    rows = sorted(((label, relative(kernel, config, base), ONE)
                   for label, kernel, config, base in LIMITS), key=lambda row: row[1])
    xt = svgplot.ticks(max(row[1] for row in rows), count=7)
    out["no_help.svg"] = svgplot.figure(
        "Where a component did not help", SINGLE,
        [lambda svg, box: svgplot.hbars(svg, box, rows, xt, svgplot.fmt(xt), "Normalized cycles",
                                        value_fmt=lambda v: f"{v:.2f}", ref=1.0)],
        14 * len(rows) + 30)

    # ---- verification --------------------------------------------------------------------
    mutation = data["mutation"]
    groups = [(name, count, ONE) for name, count in BUG_GROUPS]
    found = [(label, mutation["seen"][key], ONE) for key, label in DETECTED]
    pitch = 13
    label_w = svgplot.label_width([row[0] for row in groups + found])
    axis_h = FS_S + FS_M + 7

    def bug_cell(rows):
        xt = svgplot.ticks(max(count for _, count, _ in rows))
        return lambda svg, box: svgplot.hbars(svg, box, rows, xt, svgplot.fmt(xt), "Planted bugs",
                                              value_fmt=str, label_w=label_w)

    out["planted_bugs.svg"] = svgplot.figure(
        "Planted bugs and what caught them", SINGLE, [bug_cell(groups), bug_cell(found)],
        [pitch * len(groups) + axis_h, pitch * len(found) + axis_h],
        subs=["(a) Bugs per part of the design", "(b) The check that first noticed each"])

    # ---- the project over time ---------------------------------------------------------------
    history = data["history"]
    phases = [entry["phase"] for entry in history]
    measures = (("kLoC", [e["rtl"] / 1000 for e in history], "(a) RTL"),
                ("kLoC", [(e["tb"] + e["tools"] + e["tests"]) / 1000 for e in history],
                 "(b) Checking code"),
                ("Planted bugs", [e["bugs"] for e in history], "(c) Planted bugs"),
                ("Programs", [e["directed"] + e["kernels"] for e in history], "(d) Programs"))

    def growth_cell(title, values):
        yt = svgplot.ticks(max(values), count=5)
        return lambda svg, box: svgplot.lines(svg, box, phases, [("", values, ONE_LINE)], yt,
                                              svgplot.fmt(yt), title, "Phase", xpad=6)

    out["growth.svg"] = svgplot.figure(
        "How the project grew", DOUBLE, [growth_cell(t, v) for t, v, _ in measures], 120,
        cols=4, subs=[sub for _, _, sub in measures], gap_x=12)
    return out


def size_label(size):
    return str(size) if size < 1024 else f"{size // 1024}K"


def anomaly_chart(sweeps):
    size, repl = sweeps["model"]["size"], sweeps["model"]["repl"]
    ways = ((1, "DM"), (2, "2-way"), (4, "4-way"), (8, "8-way"), ("full", "FA"))
    policies = (("lru", "LRU"), ("fifo", "FIFO"), ("plru", "PLRU"), ("random", "Random"),
                ("opt", "OPT"))
    panels = ([(label, size["ways_plus_one"][f"1024-{w}"], FILL[w]) for w, label in ways],
              [(label, size["stride_walk"][f"16384-{w}"], FILL[w]) for w, label in ways],
              [(label, repl["ways_plus_one"]["1024"][p], FILL[p]) for p, label in policies])

    def cell(index):
        bars = panels[index]
        yt = svgplot.ticks(max(v for _, v, _ in bars) * 1.1)
        return lambda svg, box: svgplot.bars(
            svg, box, [label for label, _, _ in bars],
            [("", [v for _, v, _ in bars], [spec for _, _, spec in bars])], yt,
            svgplot.fmt(yt), "Misses" if index == 0 else None, frac=0.66,
            value_labels=lambda g, s, v: [f"{v:,}"])

    return svgplot.figure(
        "Three results against the rule of thumb", DOUBLE, [cell(i) for i in range(3)], 140,
        cols=3, subs=["(a) ways_plus_one, 1 KiB", "(b) stride_walk, 16 KiB",
                      "(c) ways_plus_one, 1 KiB, 4-way"])


def chart_captions(data):
    """CAPTIONS with the counts that depend on the data filled in."""
    runs, kernels = data["bench"]["runs"], data["bench"]["kernels"]
    first, everything = kernels["first"], kernels["all"]

    def run(kernel, config):
        return runs[f"{kernel}@{config}"]

    def relative(kernel, config, base):
        return run(kernel, config)["cycles"] / run(kernel, base)["cycles"]

    def mpki(kernel):
        stats = run(kernel, "2way")
        return 1000 * (stats["branch_mis"] + stats["jump_mis"]) / stats["instret"]

    stairs = data["bench"]["staircase"]
    big = max(int(key.split("@")[0]) for key in stairs)
    policy_kernels = [k for k in everything if f"{k}@lru" in runs]
    differ = [k for k in policy_kernels if any(abs(relative(k, c, "lru") - 1) > 0.015
                                               for c in ("fifo", "random", "plru"))]
    mutation = data["mutation"]
    fields = dict(
        first=len(first), all=len(everything), bugs=mutation["total"],
        silent=mutation["total"] - mutation["seen"]["results"],
        branchy=sum(mpki(k) >= 60 for k in first),
        busy=sum(run(k, "dm")["dc_access"] >= 1000 for k in first),
        differ=len(differ), same=len(policy_kernels) - len(differ),
        storing=sum(relative(k, "wt", "lru") > 1.1 for k in policy_kernels),
        l1=f"{stairs['256@h-l1']:g}", l2=f"{stairs['2048@h-l2']:g}",
        mem_l1=f"{stairs[f'{big}@h-l1']:g}", mem_l2=f"{stairs[f'{big}@h-l2']:g}",
        mem_incl=f"{stairs[f'{big}@h-incl']:g}")
    return {name: text.format(**fields) for name, text in CAPTIONS.items()}


def diagrams(data):
    import diagrams as drawings
    return drawings.build(data["mutation"]["total"])


def captions(data=None, sweeps=None):
    """{file name: caption} for every figure in docs/img/."""
    import diagrams as drawings
    return {**chart_captions(data or load()), **sweep.captions(sweeps or load_sweeps()),
            **real.captions(), **drawings.CAPTIONS}


def build(data, sweeps=None):
    """{file name: SVG text} for every figure this file writes. The sweep
    charts are written with docs/SWEEPS.md, by sweep.py."""
    return {**charts(data), "anomalies.svg": anomaly_chart(sweeps or load_sweeps()),
            **diagrams(data)}


# --------------------------------------------------------------------------
# PNG copies and the overlap check
# --------------------------------------------------------------------------
BROWSERS = (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "msedge", "google-chrome", "chromium", "chrome")


def find_browser():
    for candidate in BROWSERS:
        if os.path.isfile(candidate):
            return candidate
        found = shutil.which(candidate)
        if found:
            return found
    return None


def png_copy(browser, svg_path, png_path, scale=2):
    """Draw one SVG at `scale` times its size, with greyscale text
    antialiasing (no colour fringes)."""
    with open(svg_path, encoding="utf-8") as handle:
        box = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', handle.read())
    width, height = (float(v) for v in box.groups())
    source = "file:///" + os.path.abspath(svg_path).replace(os.sep, "/")
    page = ('<!doctype html><meta charset="utf-8"><meta name="color-scheme" content="light">'
            "<style>html,body{margin:0;background:#fff}img{display:block}</style>"
            f'<img src="{source}" width="{width}" height="{height}">')
    folder = tempfile.mkdtemp(prefix="figures-png-")
    try:
        page_path = os.path.join(folder, "page.html")
        with open(page_path, "w", encoding="utf-8") as handle:
            handle.write(page)
        if os.path.exists(png_path):
            os.remove(png_path)
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        "--disable-lcd-text", "--force-color-profile=srgb",
                        f"--user-data-dir={os.path.join(folder, 'profile')}",
                        f"--force-device-scale-factor={scale}",
                        f"--window-size={math.ceil(width)},{math.ceil(height)}",
                        f"--screenshot={os.path.abspath(png_path)}",
                        "file:///" + page_path.replace(os.sep, "/")],
                       capture_output=True, timeout=120)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return os.path.exists(png_path)


def png_copies(browser, svg_folder, png_folder):
    os.makedirs(png_folder, exist_ok=True)
    names = sorted(name for name in os.listdir(svg_folder) if name.endswith(".svg"))
    failed = [name for name in names
              if not png_copy(browser, os.path.join(svg_folder, name),
                              os.path.join(png_folder, name[:-4] + ".png"))]
    print(f"wrote {len(names) - len(failed)} PNG copies to {png_folder}"
          + (f"; failed: {', '.join(failed)}" if failed else ""))
    return not failed


# Run in a browser over every figure: each text that runs outside its figure,
# overlaps another text, or is crossed by a line or the edge of a shape.
# Shapes marked data-nc (gridlines, data lines, markers) may lie under text.
CHECK_JS = r"""
function corners(b, m){
  return [[b.x,b.y],[b.x+b.width,b.y],[b.x+b.width,b.y+b.height],[b.x,b.y+b.height]]
    .map(([x,y]) => [m.a*x+m.c*y+m.e, m.b*x+m.d*y+m.f]);
}
function sat(P, Q){
  for (const poly of [P,Q]) for (let i=0;i<4;i++){
    const [x1,y1]=poly[i], [x2,y2]=poly[(i+1)%4]; const nx=y2-y1, ny=x1-x2;
    let a1=1e9,a2=-1e9,b1=1e9,b2=-1e9;
    for (const [x,y] of P){const v=nx*x+ny*y; a1=Math.min(a1,v); a2=Math.max(a2,v);}
    for (const [x,y] of Q){const v=nx*x+ny*y; b1=Math.min(b1,v); b2=Math.max(b2,v);}
    if (a2<=b1 || b2<=a1) return false;
  }
  return true;
}
function segs(el){
  const m = el.getCTM(); const T = ([x,y]) => [m.a*x+m.c*y+m.e, m.b*x+m.d*y+m.f];
  const t = el.tagName, out=[];
  const g = a => parseFloat(el.getAttribute(a)||0);
  if (t==='line') out.push([T([g('x1'),g('y1')]),T([g('x2'),g('y2')])]);
  else if (t==='rect'){ if (el.getAttribute('stroke')==null) return out;
    const x=g('x'),y=g('y'),w=g('width'),h=g('height');
    const p=[[x,y],[x+w,y],[x+w,y+h],[x,y+h]].map(T);
    for(let i=0;i<4;i++) out.push([p[i],p[(i+1)%4]]); }
  else if (t==='path'){ const d=el.getAttribute('d'); if (/[AQCaqc]/.test(d)) return out;
    const tok=d.match(/[MLHVZ]|-?[\d.]+/g); let cur=[0,0], start=[0,0], cmd='M', i=0;
    while(i<tok.length){ const k=tok[i];
      if (/[MLHVZ]/.test(k)){ cmd=k; i++; if (k==='Z'){ out.push([T(cur),T(start)]); cur=start;} continue; }
      let nxt;
      if (cmd==='M'){ cur=[+tok[i],+tok[i+1]]; start=cur; i+=2; cmd='L'; continue; }
      if (cmd==='L'){ nxt=[+tok[i],+tok[i+1]]; i+=2; }
      else if (cmd==='H'){ nxt=[+tok[i],cur[1]]; i+=1; }
      else if (cmd==='V'){ nxt=[cur[0],+tok[i]]; i+=1; }
      out.push([T(cur),T(nxt)]); cur=nxt; } }
  else if (t==='polygon'){ const p=el.getAttribute('points').trim().split(/\s+/).map(s=>s.split(',').map(Number)).map(T);
    for(let i=0;i<p.length;i++) out.push([p[i],p[(i+1)%p.length]]); }
  return out;
}
function segHitsPoly(s, P){
  const inside = ([x,y]) => { let sgn=0; for(let i=0;i<4;i++){const [x1,y1]=P[i],[x2,y2]=P[(i+1)%4];
      const c=(x2-x1)*(y-y1)-(y2-y1)*(x-x1); if (Math.abs(c)<1e-9) continue; const s2=Math.sign(c);
      if(!sgn) sgn=s2; else if (s2!==sgn) return false;} return true; };
  if (inside(s[0])||inside(s[1])) return true;
  const cross=(a,b,c)=> (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
  for(let i=0;i<4;i++){ const a=P[i], b=P[(i+1)%4];
    const d1=cross(s[0],s[1],a), d2=cross(s[0],s[1],b), d3=cross(a,b,s[0]), d4=cross(a,b,s[1]);
    if (((d1>0&&d2<0)||(d1<0&&d2>0)) && ((d3>0&&d4<0)||(d3<0&&d4>0))) return true; }
  return false;
}
const report = [];
for (const svg of document.querySelectorAll('svg[data-name]')){
  const name = svg.dataset.name, vb = svg.viewBox.baseVal;
  const texts = [...svg.querySelectorAll('text')].map(t => {
    const b = t.getBBox(); const s=1.5; // horizontal clearance; vertical: ink, not line box
    const bb = {x:b.x-s, y:b.y+b.height*0.18, width:b.width+2*s, height:b.height*0.70};
    return {el:t, txt:t.textContent, P:corners(bb, t.getCTM()),
            F:corners({x:b.x, y:b.y+b.height*0.08, width:b.width, height:b.height*0.84}, t.getCTM())};
  });
  for (const t of texts){
    for (const [x,y] of t.F) if (x < -0.5 || y < -0.5 || x > vb.width+0.5 || y > vb.height+0.5){
      report.push(`${name}: CLIPPED "${t.txt}"`); break; }
  }
  for (let i=0;i<texts.length;i++) for (let j=i+1;j<texts.length;j++)
    if (sat(texts[i].P, texts[j].P)) report.push(`${name}: TEXT/TEXT "${texts[i].txt}" x "${texts[j].txt}"`);
  const shapes = [...svg.querySelectorAll('line,rect,path,polygon')].filter(e => !e.closest('defs') && !e.hasAttribute('data-nc'));
  for (const t of texts) for (const e of shapes) for (const s of segs(e))
    if (segHitsPoly(s, t.P)) { report.push(`${name}: TEXT/LINE "${t.txt}" x <${e.tagName}>`); break; }
}
document.getElementById('out').textContent = report.length ? report.join('\n') : 'OK: no overlaps';
"""


def check(browser, svgs):
    """The overlap and clipping report of {name: SVG text}, from a browser's
    layout of the text."""
    body = "".join("<div>" + svg.replace("<svg ", f'<svg data-name="{name}" ', 1) + "</div>"
                   for name, svg in sorted(svgs.items()))
    page = (f'<!doctype html><meta charset="utf-8"><body>{body}<pre id="out">pending</pre>'
            f"<script>{CHECK_JS}</script></body>")
    folder = tempfile.mkdtemp(prefix="figures-check-")
    try:
        path = os.path.join(folder, "check.html")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(page)
        dom = subprocess.run([browser, "--headless=new", "--disable-gpu",
                              f"--user-data-dir={os.path.join(folder, 'profile')}",
                              "--virtual-time-budget=3000", "--dump-dom",
                              "file:///" + path.replace(os.sep, "/")],
                             capture_output=True, text=True, encoding="utf-8",
                             timeout=120).stdout
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    start, end = dom.find('<pre id="out">'), dom.find("</pre>")
    if start < 0:
        return "check failed: the browser returned no report"
    return html.unescape(dom[start + len('<pre id="out">'):end])


def preview(folder, data, only=None):
    """Every figure, the sweep charts included, as SVG and 2x PNG in
    `folder`, then the overlap check. docs/ is left alone."""
    sweeps = load_sweeps()
    figures = {}
    if only != "diagrams":
        figures.update({**charts(data), "anomalies.svg": anomaly_chart(sweeps),
                        **sweep.document(sweeps)[1], **real.charts(real.load())})
    if only != "charts":
        figures.update(diagrams(data))
    os.makedirs(folder, exist_ok=True)
    for name, svg in figures.items():
        svgplot.save(os.path.join(folder, name), svg)
    print(f"wrote {len(figures)} figures to {folder}")
    browser = find_browser()
    if not browser:
        print("neither Microsoft Edge nor Google Chrome was found: no PNG, no check")
        return 1
    report = check(browser, figures)
    print(report)
    written = png_copies(browser, folder, folder)
    return 0 if written and report.startswith("OK") else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--collect", action="store_true",
                        help="refresh docs/data/project.json from the last bench run, the "
                             "mutation report and git before drawing")
    parser.add_argument("--mutation-log", default=os.path.join(ROOT, "build", "mutation.log"),
                        help="report of the last complete run of tools/mutation.py")
    parser.add_argument("--png", metavar="FOLDER",
                        help="also write a PNG copy of every SVG in docs/img/ to this folder "
                             "(needs Microsoft Edge or Google Chrome)")
    parser.add_argument("--preview", metavar="FOLDER",
                        help="instead of docs/img/, write every figure (the sweep charts too) "
                             "as SVG and PNG to this folder and check it for overlapping or "
                             "clipped text")
    parser.add_argument("--only", choices=("charts", "diagrams"),
                        help="with --preview: only the charts, or only the diagrams")
    args = parser.parse_args(argv)
    data = collect(args.mutation_log) if args.collect else load()
    if args.preview:
        return preview(os.path.abspath(args.preview), data, args.only)
    os.makedirs(IMG, exist_ok=True)
    figures = build(data)
    for name, svg in figures.items():
        svgplot.save(os.path.join(IMG, name), svg)
    print(f"wrote {len(figures)} figures to docs/img/")
    if not args.png:
        return 0
    browser = find_browser()
    if not browser:
        print("--png: neither Microsoft Edge nor Google Chrome was found; no PNG written")
        return 1
    return 0 if png_copies(browser, IMG, os.path.abspath(args.png)) else 1


if __name__ == "__main__":
    sys.exit(main())
