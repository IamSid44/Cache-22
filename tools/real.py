#!/usr/bin/env python3
"""real - the measurements on real programs (docs/REAL_PROGRAMS.md).

    python tools/real.py fetch                  # download the Embench 1.0 sources
    python tools/real.py build --gcc PREFIX     # compile them and check them on the golden model
    python tools/real.py rtl --sim verilator    # every program on every measured machine
    python tools/real.py data                   # their data accesses through many cache shapes
    python tools/real.py branches               # which branches the predictor gets wrong
    python tools/real.py spec                   # download and replay the SPEC CPU traces
    python tools/real.py doc --collect          # docs/data/real.json, the page and its charts
    python tools/real.py doc                    # the page and its charts from docs/data/real.json

Two sources of real programs:

  Embench-IoT 1.0   19 small C programs, compiled for the processor and run on
                    the RTL with every check of the regression. They give cycles.
  SPEC CPU traces   the public ChampSim traces of 49 SPEC CPU2006 and CPU2017
                    benchmarks. They are far too large for the RTL and are
                    replayed through a cache simulator. They give miss rates.

Neither is part of this repository: both are downloaded into the work folder
(build/real, or --work). Beyond what regress.py needs: git, a RISC-V GCC for
bare metal (`build`), a C compiler for this computer (`data`, `spec`) and, in
practice, Verilator (`rtl`): in Icarus the long programs take hours each.
"""

import argparse
import array
import bisect
import collections
import concurrent.futures
import glob
import json
import lzma
import multiprocessing
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import regress                                     # noqa: E402
import rvasm                                       # noqa: E402
import rvsim                                       # noqa: E402
import svgplot                                     # noqa: E402
from figstyle import F, L                          # noqa: E402
from svgplot import DOUBLE, FILL, SINGLE, STROKE   # noqa: E402
from sweep import geomean, percent, ratio, table   # noqa: E402

DATA = os.path.join(ROOT, "docs", "data", "real.json")
PROJECT = os.path.join(ROOT, "docs", "data", "project.json")
PAGE = os.path.join(ROOT, "docs", "REAL_PROGRAMS.md")
IMG = os.path.join(ROOT, "docs", "img")
PORT = os.path.join(ROOT, "sw", "embench")

EMBENCH = "https://github.com/embench/embench-iot"
EMBENCH_TAG = "embench-1.0"
# Embench scales each program by a repeat count meant for a processor at tens
# of MHz. Here every count is 1, except for the programs that would then run
# fewer than about 100,000 instructions.
SCALE = {"aha-mont64": 8, "crc32": 3, "minver": 5, "nettle-aes": 2, "nettle-sha256": 13,
         "nsichneu": 50, "sglib-combined": 2, "slre": 5, "statemate": 90, "ud": 16}
SPEC = "https://dpc3.compas.cs.stonybrook.edu/champsim-traces/speccpu/"
SPEC_INSTRUCTIONS = 10_000_000      # from the start of each trace
SPEC_WARMUP = 0.1                   # of the accesses, filling the caches uncounted

MACHINES = regress.BENCH_CONFIGS + regress.POLICY_CONFIGS + ["dm-vb"] + regress.HIER_CONFIGS
KEPT = ("cycles", "instret", "ifwait", "hold", "loaduse", "branches", "branch_mis", "jumps",
        "jump_mis", "ic_access", "ic_miss", "dc_access", "dc_miss", "l2_access", "l2_miss")


# --------------------------------------------------------------------------
# Measuring
# --------------------------------------------------------------------------
def save(path, data):
    with open(path + ".part", "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle)
    os.replace(path + ".part", path)


def processes(count):
    """Worker processes, started afresh: a forked copy of a process that also
    runs threads can inherit a lock that nobody will ever release."""
    return concurrent.futures.ProcessPoolExecutor(
        count, mp_context=multiprocessing.get_context("spawn"))


def programs(work):
    return sorted(os.path.basename(path)[:-4] for path in glob.glob(f"{work}/elf/*.bin"))


def image_of(work, name):
    with open(f"{work}/elf/{name}.bin", "rb") as handle:
        return handle.read()


def fetch(args):
    folder = f"{args.work}/embench"
    if not os.path.isdir(folder):
        subprocess.run(["git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1", "--branch", EMBENCH_TAG,
                        EMBENCH, folder], check=True)
    print(f"Embench ({EMBENCH_TAG}) is in {folder}")
    return 0


def build(args):
    """Compile every Embench program, then run each on the golden model: each
    checks its own results, and its exit code says whether they are right."""
    if not (shutil.which(args.gcc + "gcc") or shutil.which(args.gcc + "gcc.exe")):
        print(f"{args.gcc}gcc not found; name the toolchain's prefix with --gcc")
        return 1
    source = f"{args.work}/embench"
    os.makedirs(f"{args.work}/elf", exist_ok=True)
    for name in sorted(os.listdir(f"{source}/src")):
        if not os.path.isdir(f"{source}/src/{name}"):
            continue
        # A copy, with this project's repeat count in place of Embench's.
        copy = f"{args.work}/src/{name}"
        os.makedirs(copy, exist_ok=True)
        for file in os.listdir(f"{source}/src/{name}"):
            with open(f"{source}/src/{name}/{file}", encoding="latin-1") as handle:
                text = re.sub(r"(#define LOCAL_SCALE_FACTOR) \d+",
                              rf"\g<1> {SCALE.get(name, 1)}", handle.read())
            with open(f"{copy}/{file}", "w", encoding="latin-1", newline="\n") as handle:
                handle.write(text)
        elf = f"{args.work}/elf/{name}"
        subprocess.run(
            [args.gcc + "gcc", "-march=rv64i_zicsr", "-mabi=lp64", "-mcmodel=medany", "-O2",
             "-ffunction-sections", "-fdata-sections", "-w", "-std=gnu11", "-DHAVE_CONFIG_H",
             "-DHAVE_BOARDSUPPORT_H", "-DWARMUP_HEAT=0", "-DCPU_MHZ=1", f"-I{PORT}",
             f"-I{source}/support", f"-I{copy}", "-nostartfiles", "-T", f"{PORT}/link.ld",
             "-Wl,--gc-sections,--no-warn-rwx-segments", f"{PORT}/crt.S", f"{PORT}/board.c",
             f"{source}/support/main.c", f"{source}/support/beebsc.c",
             *sorted(glob.glob(f"{copy}/*.c")), "-lm", "-lc", "-lgcc", "-o", elf + ".elf"],
            check=True)
        subprocess.run([args.gcc + "objcopy", "-O", "binary", elf + ".elf", elf + ".bin"],
                       check=True)
    failed = 0
    with processes(args.jobs) as pool:
        for name, ok, detail, _, _ in pool.map(golden, [(args.work, name, False)
                                                        for name in programs(args.work)]):
            failed += not ok
            print(f"  {'PASS' if ok else 'FAIL'}  {name:<16} {detail}", flush=True)
    return 1 if failed else 0


def golden(job):
    """One program on the golden model, with its trace if `traced`."""
    work, name, traced = job
    stem = f"{work}/golden/{name}"
    os.makedirs(os.path.dirname(stem), exist_ok=True)
    image = image_of(work, name)
    if traced:
        rvasm.write_hex(image, stem + ".hex")
        with open(stem + ".trace", "w", encoding="ascii") as trace:
            sim = rvsim.Simulator(image, trace=trace)
            outcome = sim.run(30_000_000)
    else:
        sim = rvsim.Simulator(image)
        outcome = sim.run(30_000_000)
    sim.mem_hash = rvsim.memory_hash(sim.mem)
    sim.trace, sim.mem = None, bytearray()          # small enough to hand to other processes
    ok = outcome == "halt" and sim.exit_code == 0 and sim.trap_count == 0
    return (name, ok, f"{outcome}, exit code {sim.exit_code}, {sim.retired} instr, "
                      f"{sim.trap_count} traps", sim, stem)


def simulate(job):
    """One program on one machine, checked as the regression checks it."""
    work, built, core, config, reference = job
    regress.BUILD = work
    name, ok, detail, sim, stem = reference
    ok, detail, stats = regress.check_on_rtl(built, core, config, name, (ok, detail, sim, stem))
    trace = f"{work}/rtl/{core}/{config}/{name}.trace"
    if ok and os.path.exists(trace):
        os.remove(trace)                            # up to hundreds of MB each
    return config, name, ok, detail, {key: stats[key] for key in KEPT if key in stats}


def rtl(args):
    regress.BUILD, regress.SIMULATOR = args.work, args.sim
    if regress.missing_simulator():
        print(regress.missing_simulator())
        return 1
    names = [name for name in programs(args.work) if not args.k or name in args.k.split(",")]
    machines = args.c.split(",") if args.c else MACHINES
    core_of = {config: regress.bench_core(config) for config in machines}
    path = f"{args.work}/rtl.json"
    results = {}
    if os.path.exists(path) and (args.k or args.c):         # a partial run updates the rest
        with open(path, encoding="utf-8") as handle:
            results = json.load(handle)
    failed, started = 0, time.time()
    with processes(args.jobs) as pool, \
            concurrent.futures.ThreadPoolExecutor(8) as builders:
        building = {config: builders.submit(regress.build_core, core_of[config], config)
                    for config in machines}
        references = list(pool.map(golden, [(args.work, name, True) for name in names]))
        references.sort(key=lambda reference: -reference[3].retired)        # longest first
        jobs = [(args.work, building[config].result(), core_of[config], config, reference)
                for reference in references for config in machines]
        for config, name, ok, detail, stats in pool.map(simulate, jobs):
            failed += not ok
            if ok:
                results[f"{name}@{config}"] = stats
            print(f"  {'PASS' if ok else 'FAIL'}  {config + ': ' + name:<30} {detail}",
                  flush=True)
    save(path, results)
    print(f"\n{len(jobs) - failed}/{len(jobs)} passed in {time.time() - started:.0f} s")
    return 1 if failed else 0


def replayer(work):
    """tools/replay.c, compiled for this computer."""
    out = os.path.abspath(f"{work}/replay" + (".exe" if os.name == "nt" else ""))
    source = os.path.join(ROOT, "tools", "replay.c")
    if not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(source):
        compiler = next(filter(shutil.which, ("gcc", "cc", "clang")), None)
        if not compiler:
            raise RuntimeError("no C compiler (gcc, cc or clang) on PATH")
        os.makedirs(work, exist_ok=True)
        subprocess.run([compiler, "-O2", "-o", out, source], check=True)
    return out


def replay(tool, path, warmup=0.0):
    out = subprocess.run([tool, "run", path, str(warmup)], check=True, capture_output=True)
    return json.loads(out.stdout)


class Recorder(rvsim.Simulator):
    """The golden model, noting every data access as replay.c wants it."""

    def __init__(self, image):
        super().__init__(image)
        self.accesses = array.array("Q")

    def load(self, addr, size):
        self.accesses.append(addr << 1)
        return super().load(addr, size)

    def store(self, addr, size, value):
        in_ram = super().store(addr, size, value)
        if in_ram:              # the halt address is a device, not memory
            self.accesses.append(addr << 1 | 1)
        return in_ram


def record(job):
    work, name, tool = job
    sim = Recorder(image_of(work, name))
    if sim.run(30_000_000) != "halt" or sim.exit_code:
        raise RuntimeError(f"{name} fails on the golden model")
    path = f"{work}/{name}.accesses"
    with open(path, "wb") as handle:
        sim.accesses.tofile(handle)
    counts = replay(tool, path)
    os.remove(path)
    return name, counts


def data(args):
    tool = replayer(args.work)
    with processes(args.jobs) as pool:
        results = dict(pool.map(record, [(args.work, name, tool)
                                         for name in programs(args.work)]))
    save(f"{args.work}/data.json", results)
    print(f"{len(results)} programs replayed")
    return 0


# libgcc's routines for the instructions this processor does not have
MUL_DIV = {"__muldi3", "__multi3", "__divdi3", "__udivdi3", "__moddi3", "__umoddi3"}


def functions(path):
    """[(address, name)] of the functions in a 64-bit ELF file, in order."""
    with open(path, "rb") as handle:
        elf = handle.read()
    start, = struct.unpack_from("<Q", elf, 40)
    count, = struct.unpack_from("<H", elf, 60)
    sections = [struct.unpack_from("<IIQQQQIIQQ", elf, start + 64 * i) for i in range(count)]
    found = set()
    for section in sections:
        if section[1] != 2:                             # the symbol table
            continue
        names = sections[section[6]][4]
        for entry in range(section[4], section[4] + section[5], 24):
            name, info, _, _, address, _ = struct.unpack_from("<IBBHQQ", elf, entry)
            if info & 15 == 2:                          # a function
                end = elf.index(0, names + name)
                found.add((address, elf[names + name:end].decode()))
    return sorted(found)


class Predictor:
    """The `bp2` predictor (64 entries, 2-bit counters), fed with the golden
    model's trace. Says which kinds of instruction it gets wrong."""

    def __init__(self, where):
        self.addresses = [address for address, _ in where]
        self.names = [name for _, name in where]
        self.table, self.last = [None] * 64, None
        self.counts = collections.Counter()

    def write(self, line):
        pc, instr = int(line[2:18], 16), int(line[19:27], 16)
        if self.last:
            self.resolve(*self.last, pc)
        self.last = (pc, instr) if instr & 127 in (0x63, 0x67, 0x6F) else None

    def resolve(self, pc, instr, target):
        opcode, link = instr & 127, instr >> 15 & 31
        kind = ("branch" if opcode == 0x63 else
                "return" if opcode == 0x67 and instr >> 7 & 31 == 0 and link in (1, 5) else "jump")
        index = pc >> 2 & 63
        entry = self.table[index]
        known = entry is not None and entry[0] == pc
        self.counts[kind] += 1
        if target != (entry[1] if known and entry[2] >= 2 else pc + 4):
            self.counts[kind + "_mis"] += 1
            self.counts[kind + "_unknown"] += not known
            if kind == "branch":
                self.counts["branch_mul_div"] += (
                    self.names[bisect.bisect_right(self.addresses, pc) - 1] in MUL_DIV)
        if opcode != 0x63 or target != pc + 4:
            if known:
                entry[1:] = [target, min(3, entry[2] + 1)]
            else:
                self.table[index] = [pc, target, 3]
        elif known:
            entry[2] = max(0, entry[2] - 1)


KINDS = [kind + part for kind in ("branch", "return", "jump")
         for part in ("", "_mis", "_unknown")] + ["branch_mul_div"]


def classify(job):
    work, name = job
    predictor = Predictor(functions(f"{work}/elf/{name}.elf"))
    if rvsim.Simulator(image_of(work, name), trace=predictor).run(30_000_000) != "halt":
        raise RuntimeError(f"{name} fails on the golden model")
    return name, {kind: predictor.counts[kind] for kind in KINDS}


def branches(args):
    with processes(args.jobs) as pool:
        results = dict(pool.map(classify, [(args.work, name) for name in programs(args.work)]))
    save(f"{args.work}/branches.json", results)
    print(f"{len(results)} programs classified")
    return 0


def spec_trace(job):
    """Download the start of one trace (they are compressed and up to
    gigabytes long), keep its data accesses, replay them."""
    work, file, tool = job
    name = file.split(".champsimtrace")[0]
    done, path = f"{work}/spec/{name}.json", f"{work}/spec/{name}.accesses"
    if os.path.exists(done):
        with open(done, encoding="utf-8") as handle:
            return name, json.load(handle)
    for attempt in range(3):
        try:
            packer = subprocess.Popen([tool, "pack", str(SPEC_INSTRUCTIONS), path],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            request = urllib.request.Request(SPEC + file, headers={"User-Agent": "python-urllib"})
            with urllib.request.urlopen(request, timeout=60) as response:
                unpack, left = lzma.LZMADecompressor(), 64 * SPEC_INSTRUCTIONS
                while left > 0:
                    chunk = response.read(1 << 19)
                    if not chunk:
                        break
                    records = unpack.decompress(chunk)[:left]
                    packer.stdin.write(records)
                    left -= len(records)
            read = int(packer.communicate()[0])
            if read != SPEC_INSTRUCTIONS:
                raise RuntimeError(f"{file}: only {read} instructions")
            break
        except (OSError, lzma.LZMAError):
            packer.kill()
            packer.wait()
            if attempt == 2:
                raise
    counts = replay(tool, path, SPEC_WARMUP)
    os.remove(path)
    save(done, counts)
    return name, counts


def spec(args):
    tool = replayer(args.work)
    os.makedirs(f"{args.work}/spec", exist_ok=True)
    with urllib.request.urlopen(SPEC, timeout=60) as response:
        listing = response.read().decode("utf-8", "replace")
    first = {}                      # the first trace listed for each benchmark
    for file in re.findall(r'href="(?:\./)?([^"/]+\.champsimtrace\.xz)"', listing):
        first.setdefault(file.split("-")[0], file)
    results = {}
    with concurrent.futures.ThreadPoolExecutor(min(4, args.jobs)) as pool:
        for name, counts in pool.map(spec_trace, [(args.work, file, tool)
                                                  for file in first.values()]):
            results[name] = counts
            print(f"  {name:<28} {counts['accesses']:>9} data accesses", flush=True)
    save(f"{args.work}/spec.json", results)
    print(f"{len(results)} benchmarks replayed")
    return 0


def collect(work):
    """Gather the four result files into docs/data/real.json."""
    parts = {}
    for part in ("rtl", "data", "branches", "spec"):
        with open(f"{work}/{part}.json", encoding="utf-8") as handle:
            parts[part] = json.load(handle)
    names = sorted(parts["data"])
    missing = [f"{name}@{config}" for name in names for config in MACHINES
               if f"{name}@{config}" not in parts["rtl"]]
    if missing:
        raise SystemExit(f"{len(missing)} runs are missing from rtl.json, first {missing[0]}")
    result = {
        "programs": {name: {"scale": SCALE.get(name, 1), "code": len(image_of(work, name))}
                     for name in names},
        "rtl": {f"{name}@{config}": parts["rtl"][f"{name}@{config}"]
                for name in names for config in MACHINES},
        "data": {name: parts["data"][name] for name in names},
        "branches": {name: parts["branches"][name] for name in names},
        "spec": {name: parts["spec"][name] for name in sorted(parts["spec"])}}
    with open(DATA, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(dump(result))


def dump(data):
    """One line per program or run, so that a change shows as a small diff."""
    blocks = []
    for part, entries in data.items():
        rows = [f"  {json.dumps(key)}: {json.dumps(value, separators=(',', ':'))}"
                for key, value in entries.items()]
        blocks.append(f" {json.dumps(part)}: {{\n" + ",\n".join(rows) + "\n }")
    return "{\n" + ",\n".join(blocks) + "\n}\n"


def load():
    with open(DATA, encoding="utf-8") as handle:
        return json.load(handle)


# --------------------------------------------------------------------------
# The numbers the page and the charts use
# --------------------------------------------------------------------------
STEPS = (("nocache", "dm", "Instruction and data caches"),
         ("dm", "2way", "A second way in the data cache"),
         ("2way", "bp2", "Branch predictor"),
         ("bp2", "pf-stride", "Prefetchers"),
         ("pf-stride", "ooo-32", "Out-of-order, one wide"),
         ("ooo-32", "ss", "Out-of-order, two wide"),
         ("nocache", "ss", "All together"))
POLICIES = (("lru", "LRU"), ("plru", "PLRU"), ("fifo", "FIFO"), ("random", "Random"),
            ("opt", "OPT"))
WAYS = ((1, "DM"), (2, "2-way"), (4, "4-way"), (8, "8-way"), ("full", "FA"))
SPEC_SIZES = (1, 2, 4, 8, 16, 32, 64)       # KiB
SMALL_SIZES = (1, 2, 4, 8)                  # Embench's data fits in larger caches


class Numbers:
    """Everything derived from real.json and, for the kernels, project.json."""

    def __init__(self, data):
        self.data = data
        with open(PROJECT, encoding="utf-8") as handle:
            bench = json.load(handle)["bench"]
        self.kernel_runs, self.kernels = bench["runs"], bench["kernels"]
        self.names = list(data["programs"])

    def run(self, name, config):
        return self.data["rtl"][f"{name}@{config}"]

    def gain(self, name, before, after):
        return self.run(name, before)["cycles"] / self.run(name, after)["cycles"]

    def kernel_gain(self, name, before, after):
        return (self.kernel_runs[f"{name}@{before}"]["cycles"]
                / self.kernel_runs[f"{name}@{after}"]["cycles"])

    def real(self, before, after):
        return geomean(self.gain(name, before, after) for name in self.names)

    def kernel(self, before, after, group="first"):
        """Over the kernels that have both runs."""
        return geomean(self.kernel_gain(k, before, after) for k in self.kernels[group]
                       if f"{k}@{before}" in self.kernel_runs and f"{k}@{after}" in self.kernel_runs)

    def rate(self, source, shape):
        """Mean over the programs of misses per access."""
        runs = self.data[source].values()
        return sum(r[shape] / r["accesses"] for r in runs) / len(runs)

    def share(self, name, what, config="pf-stride"):
        """Where the in-order core's cycles go."""
        stats = self.run(name, config)
        count = {"fetch": stats["ifwait"], "data": stats["hold"],
                 "wrong": 2 * (stats["branch_mis"] + stats["jump_mis"]),
                 "loaduse": stats["loaduse"], "work": stats["instret"]}[what]
        return count / stats["cycles"]

    def mean_share(self, what, config="pf-stride"):
        return sum(self.share(name, what, config) for name in self.names) / len(self.names)

    def per_thousand(self, name, config="pf-stride"):
        stats = self.run(name, config)
        return 1000 * (stats["branch_mis"] + stats["jump_mis"]) / stats["instret"]

    def mean_per_thousand(self, config):
        return sum(self.per_thousand(name, config) for name in self.names) / len(self.names)

    def miss_rate(self, side, config):
        """Mean over the programs; side: "ic" or "dc"."""
        return sum(self.run(name, config)[f"{side}_miss"] / self.run(name, config)[f"{side}_access"]
                   for name in self.names) / len(self.names)

    def change(self, what, before, after):
        """Geometric mean of the ratio of one counter on two machines."""
        return geomean(self.run(name, after)[what] / self.run(name, before)[what]
                       for name in self.names)

    def branch_part(self, part, *whole):
        """Mean over the programs of one of the counts of `branches` over others."""
        counts = self.data["branches"].values()
        return sum(c[part] / sum(c[w] for w in whole) for c in counts) / len(counts)

    def wins(self, source, better, worse):
        """On how many programs one shape misses less often than another."""
        return sum(r[better] < r[worse] for r in self.data[source].values())


def short(name):
    """A SPEC trace's benchmark: 429.mcf-184B is 429.mcf."""
    return name.split("-")[0]


# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------
KERNEL, REAL = F("#c6dbef"), F("#08306b")
POLICY_LINES = {"opt": L("#969696", "x", False, "3 2", 1.0), "plru": L("#2171b5", "s", True),
                "fifo": L("#6baed6", "^", True), "random": L("#9ecae1", "D", True)}

CYCLES = (("work", "Finishing"), ("fetch", "Waiting for instructions"),
          ("data", "Waiting for data"), ("wrong", "Mispredictions"), ("loaduse", "Load-use"))
CYCLE_FILL = {"work": F("#d9d9d9"), "fetch": F("#08306b"), "data": F("#4292c6"),
              "wrong": F("#9ecae1"), "loaduse": F("#636363")}

CAPTIONS = {
    "real_steps.svg":
        "Cumulative speedup of each design step over the same in-order pipeline with no caches "
        "and a 10-cycle memory, on the {kernels} hand-written kernels and on the {programs} "
        "programs of Embench 1.0: geometric means of cycle counts in RTL simulation, every run "
        "checked against the golden model. L1 I/D: 1 KiB direct-mapped instruction and data "
        "caches; 2-way: a 2-way data cache; BP: 64-entry BTB with 2-bit counters; PF: next-line "
        "instruction and stride data prefetchers; OoO: out-of-order core with a 32-entry "
        "reorder buffer; 2-wide: two instructions per cycle.",
    "real_cores.svg":
        "Speedup of the one-wide and the two-wide out-of-order core over the in-order pipeline "
        "on the same memory system, for the {programs} programs of Embench 1.0, sorted by the "
        "two-wide result; the dashed line at 1.0 is the in-order core. 1 KiB caches (2-way data "
        "cache), 2-bit branch predictor, next-line and stride prefetchers, memory 10 cycles per "
        "line, 32-entry reorder buffer. gmean: geometric mean (labelled).",
    "real_branch.svg":
        "Branch and jump mispredictions per 1,000 retired instructions (MPKI) of the in-order "
        "core on the {programs} programs of Embench 1.0. None: fetch always predicts not taken, "
        "so every taken branch and every jump is mispredicted; 1-bit: a 64-entry BTB that "
        "repeats the last outcome; 2-bit: the same BTB with 2-bit saturating counters. A "
        "misprediction costs two cycles. mean: arithmetic mean (labelled).",
    "real_prefetch.svg":
        "Cycles with prefetching on the {programs} programs of Embench 1.0, normalized to the "
        "same in-order machine without prefetchers (2-bit predictor, 1 KiB caches, 2-way data "
        "cache, memory 10 cycles per line); below 1.0 is faster. Next-line: both caches fetch "
        "the next line; stride: the instruction cache keeps next-line and the data cache learns "
        "a constant stride per load. gmean: geometric mean (labelled).",
    "real_cycles.svg":
        "Where the cycles go on the {programs} programs of Embench 1.0, sorted by the time spent "
        "waiting for instructions: in-order core, 1 KiB caches (2-way data cache), 2-bit branch "
        "predictor, next-line and stride prefetchers, memory 10 cycles per line. Finishing: an "
        "instruction completes; load-use: waiting one cycle for a loaded value. Rows can pass "
        "100% slightly, since two causes can share a cycle. mean: arithmetic mean.",
    "real_l2.svg":
        "Cycles with an 8 KiB second-level cache, not inclusive and inclusive, normalized to the "
        "same in-order machine without one, on the {programs} programs of Embench 1.0; below "
        "1.0 is faster. 1 KiB first-level caches, memory 50 cycles per line. gmean: geometric "
        "mean (labelled).",
    "real_size.svg":
        "Data-cache miss rate against capacity and associativity on real programs: (a) the mean "
        "of {spec} SPEC CPU2006 and CPU2017 benchmarks, the first 10 million instructions of "
        "one trace each; (b) the mean of the {programs} Embench programs. LRU replacement, 32 B "
        "lines, trace-driven simulation. The vertical scales differ. DM: direct-mapped; FA: "
        "fully associative.",
    "real_repl.svg":
        "Data-cache misses under each replacement policy relative to LRU (dashed line at 1.0) "
        "in 4-way caches: the ratio of the mean miss rates of (a) {spec} SPEC CPU benchmarks "
        "and (b) the {programs} Embench programs. 32 B lines, trace-driven simulation. PLRU: "
        "tree pseudo-LRU; OPT: Belady's optimal policy, a lower bound for any policy. The "
        "vertical axis starts at 0.6.",
}


def captions(data=None):
    data = data or load()
    with open(PROJECT, encoding="utf-8") as handle:
        kernels = len(json.load(handle)["bench"]["kernels"]["first"])
    fields = dict(kernels=kernels, programs=len(data["programs"]), spec=len(data["spec"]))
    return {name: text.format(**fields) for name, text in CAPTIONS.items()}


def charts(data):
    """{file name: SVG text}."""
    numbers = Numbers(data)
    out = {}

    groups = (("dm", "+L1 I/D"), ("pf-stride", "+2-way,\nBP, PF"), ("ooo-32", "+OoO"),
              ("ss", "+2-wide"))
    series = [("Kernels", [numbers.kernel("nocache", c) for c, _ in groups], KERNEL),
              ("Real programs", [numbers.real("nocache", c) for c, _ in groups], REAL)]
    yt = svgplot.ticks(max(series[0][1] + series[1][1]) * 1.05, count=4)
    out["real_steps.svg"] = svgplot.figure("Speedup on kernels and on real programs", SINGLE, [
        lambda svg, box: svgplot.bars(
            svg, box, [label for _, label in groups], series, yt, svgplot.fmt(yt), "Speedup (×)",
            frac=0.72, value_labels=lambda g, s, v: [f"{v:.1f}"])],
        160, legend_entries=[(name, "bar", fill) for name, _, fill in series])

    order = sorted(numbers.names, key=lambda name: -numbers.gain(name, "pf-stride", "ss"))
    cores = [(label, [numbers.gain(name, "pf-stride", c) for name in order]
              + [numbers.real("pf-stride", c)], FILL[c])
             for c, label in (("ooo-32", "OoO, one wide"), ("ss", "OoO, two wide"))]
    top = svgplot.ticks(max(max(values) for _, values, _ in cores), count=4)
    out["real_cores.svg"] = svgplot.figure("Speedup over the in-order core", DOUBLE, [
        lambda svg, box: svgplot.bars(
            svg, box, order + ["gmean"], cores, top, svgplot.fmt(top), "Speedup (×)", ref=1,
            sep_before=len(order), rotate=-35, frac=0.72, weights=[1] * len(order) + [2],
            value_labels=lambda g, s, v: [f"{v:.2f}"] if g == len(order) else None)],
        186, legend_entries=[(name, "bar", fill) for name, _, fill in cores])

    def by_program(label, names, series, average, ytitle, ref=None):
        """Grouped bars, one group per program and one for the average."""
        ticks = svgplot.ticks(max(max(values) for _, values, _ in series), count=4)
        return svgplot.figure(label, DOUBLE, [
            lambda svg, box: svgplot.bars(
                svg, box, names + [average], series, ticks, svgplot.fmt(ticks), ytitle, ref=ref,
                sep_before=len(names), rotate=-35, frac=0.76, weights=[1] * len(names) + [2.4],
                value_labels=lambda g, s, v: [f"{v:.2f}" if ref else f"{v:.0f}"]
                if g == len(names) else None)],
            186, legend_entries=[(name, "bar", fill) for name, _, fill in series])

    order = sorted(numbers.names, key=lambda name: -numbers.per_thousand(name, "2way"))
    out["real_branch.svg"] = by_program(
        "Branch mispredictions on real programs", order,
        [(label, [numbers.per_thousand(name, c) for name in order]
          + [numbers.mean_per_thousand(c)], FILL[c])
         for c, label in (("2way", "None"), ("bp1", "1-bit"), ("bp2", "2-bit"))], "mean", "MPKI")

    order = sorted(numbers.names, key=lambda name: -numbers.gain(name, "bp2", "pf-stride"))
    out["real_prefetch.svg"] = by_program(
        "Cycles with prefetching on real programs", order,
        [(label, [1 / numbers.gain(name, "bp2", c) for name in order]
          + [1 / numbers.real("bp2", c)], FILL[c])
         for c, label in (("pf-next", "Next-line"), ("pf-stride", "Stride"))],
        "gmean", "Normalized cycles", 1)

    order = sorted(numbers.names, key=lambda name: 1 / numbers.gain(name, "h-l1", "h-l2"))
    out["real_l2.svg"] = by_program(
        "Cycles with a second-level cache on real programs", order,
        [(label, [1 / numbers.gain(name, "h-l1", c) for name in order]
          + [1 / numbers.real("h-l1", c)], FILL[c])
         for c, label in (("h-l2", "+8 KiB L2"), ("h-incl", "+8 KiB L2, inclusive"))],
        "gmean", "Normalized cycles", 1)

    order = sorted(numbers.names, key=lambda name: -numbers.share(name, "fetch"))
    parts = [(label, [100 * numbers.share(name, what) for name in order]
              + [100 * numbers.mean_share(what)], CYCLE_FILL[what]) for what, label in CYCLES]
    percents = [0, 20, 40, 60, 80, 100]
    out["real_cycles.svg"] = svgplot.figure("Where the cycles go on real programs", DOUBLE, [
        lambda svg, box: svgplot.hstack(
            svg, box, order + ["mean"], parts, percents, lambda v: f"{v:g}%", "Share of cycles")],
        13 * (len(order) + 1) + 24, legend_entries=[(name, "bar", fill) for name, _, fill in parts])

    panels = (("spec", SPEC_SIZES), ("data", SMALL_SIZES))

    def sizes_cell(source, sizes, first):
        lines = [(label, [100 * numbers.rate(source, f"{size}-lru-{w}") for size in sizes],
                  STROKE[w]) for w, label in WAYS]
        ticks = svgplot.ticks(max(max(v) for _, v, _ in lines))
        return lambda svg, box: svgplot.lines(
            svg, box, [f"{size}K" for size in sizes], lines, ticks, svgplot.fmt(ticks, suffix="%"),
            "Miss rate" if first else None, "Data cache size")

    subs = [f"(a) SPEC CPU, {len(data['spec'])} benchmarks",
            f"(b) Embench, {len(data['programs'])} programs"]
    out["real_size.svg"] = svgplot.figure(
        "Miss rate against cache size on real programs", DOUBLE,
        [sizes_cell(source, sizes, not i) for i, (source, sizes) in enumerate(panels)], 158,
        cols=2, widths=[1.35, 1], subs=subs,
        legend_entries=[(label, "line", STROKE[w]) for w, label in WAYS])

    def policy_cell(source, sizes, first):
        lines = [(label, [numbers.rate(source, f"{size}-{p}-4")
                          / numbers.rate(source, f"{size}-lru-4") for size in sizes],
                  POLICY_LINES[p]) for p, label in POLICIES if p != "lru"]
        ticks = [0.6, 0.8, 1.0, 1.2]
        return lambda svg, box: svgplot.lines(
            svg, box, [f"{size}K" for size in sizes], lines, ticks, svgplot.fmt(ticks),
            "Misses relative to LRU" if first else None, "Data cache size, 4 ways", ref=1)

    out["real_repl.svg"] = svgplot.figure(
        "Replacement policies on real programs", DOUBLE,
        [policy_cell(source, sizes, not i) for i, (source, sizes) in enumerate(panels)], 158,
        cols=2, widths=[1.35, 1], subs=subs,
        legend_entries=[(label, "line", POLICY_LINES[p]) for p, label in POLICIES if p != "lru"])
    return out


# --------------------------------------------------------------------------
# The page
# --------------------------------------------------------------------------
def document(data):
    """docs/REAL_PROGRAMS.md. Every number in the text is computed here."""
    x = Numbers(data)
    says = captions(data)
    names, n_real, n_spec = x.names, len(x.names), len(data["spec"])
    out = []

    def figure(alt, name):
        out.extend([f"![{alt}](img/{name})", "", f"*{says[name]}*", ""])

    def times(value):
        return f"{value:.2f}x"

    def extremes(before, after):
        gains = {name: x.gain(name, before, after) for name in names}
        best, worst = max(gains, key=gains.get), min(gains, key=gains.get)
        return (f"{gains[best]:.2f} (`{best}`)", f"{gains[worst]:.2f} (`{worst}`)",
                sum(round(g, 3) < 1 for g in gains.values()))

    slower = extremes("pf-stride", "ooo-32")[2]
    penalties = sorted(
        (x.run(name, "ooo-32")["cycles"] - x.run(name, "pf-stride")["cycles"])
        / (x.run(name, "ooo-32")["branch_mis"] + x.run(name, "ooo-32")["jump_mis"])
        for name in names if x.gain(name, "pf-stride", "ooo-32") < 1)
    ooo_wins = sorted(names, key=lambda name: -x.gain(name, "pf-stride", "ooo-32"))[:2]
    fetch_bound = sum(x.share(name, "fetch") > x.share(name, "data") for name in names)

    ideal = [x.run(name, "ideal")["instret"] / x.run(name, "ideal")["cycles"] for name in names]
    refs = sum(x.run(name, "dm")["dc_access"] / x.run(name, "dm")["instret"]
               for name in names) / n_real
    wrong = {c: sum(x.run(name, c)["branch_mis"] / x.run(name, c)["branches"]
                    for name in names) / n_real for c in ("bp1", "bp2")}
    jumps = sum(x.run(name, "bp2")["jump_mis"] / x.run(name, "bp2")["jumps"]
                for name in names) / n_real
    arithmetic = sum(c["branch_mul_div"] > c["branch_mis"] / 2 for c in data["branches"].values())
    gone = sum((c["return_unknown"] + c["jump_unknown"]) / (c["return_mis"] + c["jump_mis"])
               for c in data["branches"].values()) / n_real
    conflicts = {size: 1 - x.rate("spec", f"{size}-lru-full") / x.rate("spec", f"{size}-lru-1")
                 for size in SPEC_SIZES}
    common = sorted(r["32-lru-8"] / r["accesses"] for r in data["spec"].values())

    def removed(ways, size=1):
        """The part of the direct-mapped cache's conflict misses that `ways` remove."""
        dm, full = x.rate("spec", f"{size}-lru-1"), x.rate("spec", f"{size}-lru-full")
        return (dm - x.rate("spec", f"{size}-lru-{ways}")) / (dm - full)

    out += [f"""# Real programs

<!-- Generated by `python tools/real.py doc`. Do not edit: change
tools/real.py, which writes this page and its charts from
docs/data/real.json. -->

The kernels in [`sw/bench/`](../sw/bench/) are each written to show one
effect. That makes them good at explaining a mechanism and poor at saying
what it is worth, because a program that does nothing but thrash one cache
set is not typical of anything. This page repeats the project's
measurements on programs written by other people for other purposes.

## The short version

- **Overall, the finished machine is {times(x.real("nocache", "ss"))} faster than the pipeline without
  caches** on {n_real} real programs, against {times(x.kernel("nocache", "ss"))} on the kernels. Most of it is
  still the caches.
- **Out-of-order execution on its own does not pay.** One instruction wide, it
  is slightly slower than the in-order pipeline ({times(x.real("pf-stride", "ooo-32"))}, slower on {slower} of
  {n_real} programs). Two wide, it is {times(x.real("pf-stride", "ss"))} the speed of the in-order pipeline.
- **Real programs wait for instructions more than for data.** Their code does
  not fit in a 1 KiB instruction cache; the kernels' code almost always does.
- **The replacement policies fall in the expected order.** LRU misses least,
  the tree approximation almost as little, FIFO and random more. Random
  beating LRU, as it does on the kernels, is an effect of the kernels.
- **More ways mean fewer misses on average,** with exceptions in individual
  programs, as on the kernels. A third of a 1 KiB direct-mapped cache's misses on
  SPEC are conflicts, and four ways remove most of them.
- **An inclusive second level costs {100 * (x.real("h-incl", "h-l2") - 1):.1f}%,** not the {100 * (x.kernel("h-incl", "h-l2", "all") - 1):.0f}% seen on the kernels.

## How the numbers are made

| | Embench 1.0 | SPEC CPU traces |
| --- | --- | --- |
| What | [{n_real} small C programs]({EMBENCH}) for embedded processors: compression, cryptography, image decoding, sorting, regular expressions, numerics | [Public traces]({SPEC}) of {n_spec} benchmarks of SPEC CPU2006 and CPU2017, recorded for the ChampSim simulator |
| How | Compiled with GCC for this processor and run on the RTL | Replayed through a cache simulator |
| Gives | Cycles, and misses | Miss rates only, for a cache of any size |
| Checked by | The programs' own result checks, and the regression's: commit trace, final memory and cache event logs | The simulator misses exactly as often as the project's cache model on the kernels, and as the RTL on the Embench programs |

- **Which programs.** All {n_real} programs of Embench 1.0, and the first trace
  listed for every SPEC benchmark on the server. The choice was made before
  any result was seen and nothing was left out afterwards.
- **How long.** Embench programs run from start to finish. Its repeat counts
  suit a processor at tens of MHz, so here each count is 1, raised for the
  programs that would otherwise be very short (last table on this page). Of
  each SPEC trace, the first {SPEC_INSTRUCTIONS // 10 ** 6} million instructions are used, and the first
  {SPEC_WARMUP:.0%} of the data accesses fill the cache without being counted.
- **The machines** are those of [RESULTS.md](RESULTS.md#configurations), unchanged,
  with 64 KiB of RAM: {len(MACHINES)} machines x {n_real} programs = {len(MACHINES) * n_real} runs, all passing every check.
- **The simulator** for these runs is Verilator, which compiles the RTL and is
  about 80 times faster than Icarus Verilog here. The two count exactly the
  same cycles on every kernel and machine of RESULTS.md.

To repeat them:

```text
python tools/real.py fetch
python tools/real.py build --gcc riscv-none-elf-
python tools/real.py rtl --sim verilator
python tools/real.py data
python tools/real.py branches
python tools/real.py spec
python tools/real.py doc --collect
```

## What each step buys
"""]
    figure("Speedup of each step on kernels and on real programs", "real_steps.svg")
    rows = []
    for before, after, label in STEPS:
        best, worst, count = extremes(before, after)
        rows.append([label, f"`{before}` to `{after}`", ratio(x.kernel(before, after)),
                     f"**{ratio(x.real(before, after))}**", best, worst, count])
    out += table(["Step", "Machines", f"{len(x.kernels['first'])} kernels", "Real programs",
                  "Largest", "Smallest", "Slower on"], rows,
                 ["---", "---", "---:", "---:", "---:", "---:", "---:"])
    out += [f"""
Cycles before divided by cycles after, geometric means; above 1.00 is
faster. "Slower on" counts the programs that lose at least 0.05%.

- **The second way, the predictor and the prefetchers are worth less here**
  ({times(x.real("dm", "pf-stride"))} together, against {times(x.kernel("dm", "pf-stride"))} on the kernels). Several kernels exist to show one of
  these at its best: `conflict` alone gains {x.kernel_gain("conflict", "dm", "2way"):.1f}x from a second way.
- **The next-line prefetcher can lose.** On `nettle-aes`, whose table lookups
  are scattered, it takes {1 / x.gain("nettle-aes", "bp2", "pf-next"):.2f} times the cycles; the stride prefetcher does not
  ({1 / x.gain("nettle-aes", "bp2", "pf-stride"):.2f}).
- **Two wide is worth the same on both sets,** about a quarter.

The sections below take the steps one at a time.

## Without a slow memory

On a memory that answers in the same cycle (`ideal`), every one of the {n_real}
programs takes exactly

cycles = instructions + 2 x (taken branches and jumps) + load-use stalls + 4,

the formula [RESULTS.md](RESULTS.md#phase-1-the-in-order-baseline) gives for the kernels.
The programs run at {min(ideal):.2f} to {max(ideal):.2f} instructions per cycle ({geomean(ideal):.2f} on average). Taken
branches and jumps cost {percent(x.mean_share("wrong", "ideal"))} of the cycles and load-use stalls {percent(x.mean_share("loaduse", "ideal"))}. With a
10-cycle memory and no caches, the same programs are {x.real("nocache", "ideal"):.1f} times slower.

## Caches

With 1 KiB direct-mapped caches, {percent(x.miss_rate("ic", "dm"))} of instruction fetches and {percent(x.miss_rate("dc", "dm"))} of
data accesses miss (means over the programs).

- **The instruction cache matters most.** Every instruction has to be fetched,
  and only about one in {1 / refs:.0f} also accesses data.
- **The gain is smallest where the code does not fit.** `nsichneu` runs through
  {data["programs"]["nsichneu"]["code"] // 1024} KiB of code and misses on {percent(x.run("nsichneu", "dm")["ic_miss"] / x.run("nsichneu", "dm")["ic_access"])} of its fetches: {times(x.gain("nsichneu", "nocache", "dm"))}.
- **A second way removes misses but little time.** The data miss rate falls from
  {percent(x.miss_rate("dc", "dm"))} to {percent(x.miss_rate("dc", "2way"))}, but with `dm` only {percent(x.mean_share("data", "dm"))} of the cycles are waits
  for data, so the gain is {times(x.real("dm", "2way"))}.

## Branch prediction
""" ]
    figure("Branch mispredictions on real programs", "real_branch.svg")
    out += [f"""- **The predictor removes two thirds of the mispredictions:** from {x.mean_per_thousand("2way"):.0f} per 1,000
  instructions to {x.mean_per_thousand("bp1"):.0f} with one bit and {x.mean_per_thousand("bp2"):.0f} with two. Their cost falls from
  {percent(x.mean_share("wrong", "2way"))} of the cycles to {percent(x.mean_share("wrong", "bp2"))}.
- **Half of what remains is arithmetic.** With two bits {percent(wrong["bp2"])} of the conditional
  branches are still mispredicted ({percent(wrong["bp1"])} with one bit). On average {x.branch_part("branch_mul_div", "branch_mis"):.0%} of
  these mispredictions are inside the routines that multiply and divide in
  software, and more than half on {arithmetic} of the {n_real} programs. Such a routine takes one branch per bit of a
  number, and those bits follow no pattern the counter could learn.
- **Jumps suffer from the size of the table.** {percent(jumps)} of jumps and returns are still
  mispredicted. In {gone:.0%} of these cases the instruction is not in the table: these
  programs have more branches than its 64 entries, and another one has taken
  the place. On `nsichneu` that happens every time. In the others the table
  holds an old target, almost always for a routine that returns to another caller than last time.

(The kinds of misprediction come from a model of the predictor, fed with
the golden model's trace. It mispredicts exactly as many branches as the RTL.)

## Prefetching
"""]
    figure("Cycles with prefetching on real programs", "real_prefetch.svg")
    out += [f"""- **Most of the gain is in fetching instructions,** where code is mostly
  sequential. `nettle-sha256`, long straight-line code, keeps {x.run("nettle-sha256", "pf-stride")["ic_miss"]} of its {x.run("nettle-sha256", "bp2")["ic_miss"]:,}
  instruction misses and runs {times(x.gain("nettle-sha256", "bp2", "pf-stride"))} as fast.
- **But the prefetches arrive late.** Instruction misses fall to {ratio(x.change("ic_miss", "bp2", "pf-stride"))} of their
  number and the time spent waiting for instructions only to {ratio(x.change("ifwait", "bp2", "pf-stride"))} (geometric means).
  A line holds eight instructions, about eight cycles of work, and takes 12
  cycles to arrive, so the next line is usually still on its way when it is
  needed.
- **Useless prefetches delay real misses,** since a cache has one transfer at a
  time. `qrduino`, whose code jumps about, waits {x.run("qrduino", "pf-stride")["ifwait"] / x.run("qrduino", "bp2")["ifwait"]:.1f} times as long for instructions
  and is {100 * (1 / x.gain("qrduino", "bp2", "pf-stride") - 1):.0f}% slower. On `nettle-aes`, whose table lookups are scattered, the
  next-line prefetcher adds {100 * (1 / x.gain("nettle-aes", "bp2", "pf-next") - 1):.0f}% to the cycles; the stride prefetcher, which finds
  nothing to learn there, adds nothing.
- **The stride prefetcher pays on arrays:** on `matmult-int` it cuts data misses from {x.run("matmult-int", "bp2")["dc_miss"]:,}
  to {x.run("matmult-int", "pf-stride")["dc_miss"]:,}, where next-line raises them to {x.run("matmult-int", "pf-next")["dc_miss"]:,}.

## Where the cycles go

Every cycle of the in-order pipeline is an instruction finishing, a wait for
one of the caches, one of the two cycles lost to a misprediction, or a wait
for a loaded value. On the machine with everything but out-of-order
execution (`pf-stride`):
"""]
    figure("Where the cycles go on real programs", "real_cycles.svg")
    order = sorted(names, key=lambda name: -x.share(name, "fetch"))
    parts = ("work", "fetch", "data", "wrong", "loaduse")
    out += table(["Program", "Code and constants, bytes", "Instructions finishing",
                  "Waiting for instructions", "Waiting for data", "Mispredictions", "Load-use"],
                 [[f"`{name}`", data["programs"][name]["code"]]
                  + [percent(x.share(name, part)) for part in parts] for name in order]
                 + [["**Mean**", ""] + [f"**{percent(x.mean_share(part))}**" for part in parts]])
    out += [f"""
Rows can add up to slightly more than 100%, since a wait for an instruction
and a misprediction can fall in the same cycle.

**The largest loss is waiting for instructions**, on {fetch_bound} of {n_real} programs. A real
program's code runs to several KiB, and the instruction cache holds one. The
kernels hide this: apart from `code_walk`, each one's loop fits in the
instruction cache. It is also why out-of-order execution finds little to do,
since it can work around late data but not around missing instructions.

## Why one-wide out-of-order loses
"""]
    figure("Speedup of the out-of-order cores over the in-order core", "real_cores.svg")
    by_loss = sorted(names, key=lambda name: x.gain(name, "pf-stride", "ooo-32"))
    out += table(["Program", "Mispredictions per 1,000 instructions", "Waiting for data",
                  "Cycles, in-order", "Cycles, out-of-order", "Speedup",
                  "Extra cycles per misprediction"],
                 [[f"`{name}`", f"{x.per_thousand(name):.1f}", percent(x.share(name, "data")),
                   x.run(name, "pf-stride")["cycles"], x.run(name, "ooo-32")["cycles"],
                   ratio(x.gain(name, "pf-stride", "ooo-32")),
                   ratio((x.run(name, "ooo-32")["cycles"] - x.run(name, "pf-stride")["cycles"])
                         / (x.run(name, "ooo-32")["branch_mis"] + x.run(name, "ooo-32")["jump_mis"]))
                   if x.gain(name, "pf-stride", "ooo-32") < 1 else "-"] for name in by_loss])
    out += [f"""
- **Both cores mispredict equally often,** because both learn from the same
  instructions in the same order. The out-of-order core pays more for each: it
  repairs a wrong path when the branch retires, not when it executes. On the
  programs that lose, the difference is a median of {ratio(penalties[len(penalties) // 2])} extra cycles per
  misprediction.
- **There is little to win back.** At one instruction per cycle in and out,
  out-of-order execution can only hide waits for data, and these programs
  spend {percent(x.mean_share("data"))} of their cycles on those.
- **Where there are such waits, it can win:** {times(x.gain(ooo_wins[0], "pf-stride", "ooo-32"))} on `{ooo_wins[0]}` and {times(x.gain(ooo_wins[1], "pf-stride", "ooo-32"))} on
  `{ooo_wins[1]}`.
- **It is still what makes two wide work.** The two-wide core is faster than the
  one-wide one on every program.

Repairing mispredictions as soon as the branch executes is the first item of
Phase 11 of the ideas to build on in [HISTORY.md](HISTORY.md#6-future-work).

## Cache size and ways
"""]
    figure("Miss rate against cache size on real programs", "real_size.svg")
    for source, sizes, title in (("spec", SPEC_SIZES, f"Mean miss rate of the {n_spec} SPEC benchmarks:"),
                                 ("data", SMALL_SIZES, f"Mean miss rate of the {n_real} Embench programs:")):
        out += [title, ""]
        out += table(["Data cache"] + [label for _, label in WAYS],
                     [[f"{size} KiB"] + [percent(x.rate(source, f"{size}-lru-{w}")) for w, _ in WAYS]
                      for size in sizes])
        out.append("")
    worse = {size: [short(name) for name, r in data["spec"].items()
                    if r[f"{size}-lru-4"] > 1.01 * r[f"{size}-lru-2"]] for size in SPEC_SIZES}
    out += [f"""On SPEC every step up in size or in ways helps on average, and most of what
ways can give is there with two or four. The Embench programs gain nothing
beyond four ways.

- **Why ways help.** A fully associative cache has no conflicts, so what a
  direct-mapped cache of the same size misses beyond it is the price of
  fixed places: {conflicts[1]:.0%} of its misses at 1 KiB. Two ways remove {removed(2):.0%} of that,
  four {removed(4):.0%} and eight {removed(8):.0%}.
- **Why they help less in a large cache.** With more sets, two busy lines rarely
  need the same one: conflicts are {conflicts[64]:.0%} of the direct-mapped misses at 64 KiB.
- **The mean hides two kinds of program.** In a 32 KiB, 8-way cache the median
  benchmark misses on {percent(common[n_spec // 2])} of its accesses, {sum(r < 0.01 for r in common)} of {n_spec} on less than 1%, and
  `429.mcf` on {percent(common[-1])}. The last kind needs a different remedy, since its data
  fits in no first-level cache.

Individual programs can still go the other way, as
`ways_plus_one` does among the kernels. SPEC benchmarks that miss at least
1% more often with four ways than with two, at the same size:
"""]
    out += table(["Data cache", "Benchmarks", "Which"],
                 [[f"{size} KiB", len(found), ", ".join(f"`{name}`" for name in found) or "-"]
                  for size, found in worse.items()], ["---:", "---:", "---"])
    out += ["\n## Replacement policy\n"]
    figure("Replacement policies on real programs", "real_repl.svg")
    for source, sizes, title, count in (
            ("spec", SPEC_SIZES, "SPEC: mean miss rate with 4 ways, and the benchmarks (of "
             f"{n_spec}) on which LRU misses less often than the other policy:", n_spec),
            ("data", SMALL_SIZES, f"Embench, the same (of {n_real}):", n_real)):
        out += [title, ""]
        out += table(["Data cache"] + [label for _, label in POLICIES]
                     + ["LRU beats random", "LRU beats FIFO", "Random beats LRU"],
                     [[f"{size} KiB"] + [percent(x.rate(source, f"{size}-{p}-4")) for p, _ in POLICIES]
                      + [x.wins(source, f"{size}-lru-4", f"{size}-random-4"),
                         x.wins(source, f"{size}-lru-4", f"{size}-fifo-4"),
                         x.wins(source, f"{size}-random-4", f"{size}-lru-4")] for size in sizes])
        out.append("")
    lucky = [short(name) for name, r in data["spec"].items()
             if r["32-random-8"] * 1.01 < r["32-lru-8"]]
    out += [f"""- **LRU is the best policy that hardware can build, on average,** at every
  size on SPEC and up to 4 KiB on Embench. (At 8 KiB there, all but random are
  within half a percent.) The approximation with three bits per set (PLRU) is within
  {100 * max(x.rate("spec", f"{size}-plru-4") / x.rate("spec", f"{size}-lru-4") - 1 for size in SPEC_SIZES):.1f}% of it on SPEC.
- **Why LRU works here.** What a program used recently it tends to use again. LRU keeps
  exactly those lines; FIFO ignores that they are in use, and random
  sometimes throws one out.
- **There is still room above it.** The optimal policy misses {100 * (1 - x.rate("spec", "1-opt-4") / x.rate("spec", "1-lru-4")):.0f}% less than LRU at 1 KiB and
  {100 * (1 - x.rate("spec", "32-opt-4") / x.rate("spec", "32-lru-4")):.0f}% less at 32 KiB. No hardware can reach it, because it needs to know the future.
- **The gap closes as the cache grows:** random misses {100 * (x.rate("spec", "1-random-4") / x.rate("spec", "1-lru-4") - 1):.0f}% more than LRU at
  1 KiB and {100 * (x.rate("spec", "64-random-4") / x.rate("spec", "64-lru-4") - 1):.0f}% more at 64 KiB.
- **LRU's worst case exists outside the kernels.** At 32 KiB with 8 ways, a
  common first-level cache, random misses at least 1% less often than LRU on
  {len(lucky)} benchmarks: {", ".join(f"`{name}`" for name in lucky)}.
- **In cycles the policy hardly matters** on this machine: relative to LRU,
  FIFO takes {ratio(1 / x.real("lru", "fifo"))}, random {ratio(1 / x.real("lru", "random"))} and PLRU {ratio(1 / x.real("lru", "plru"))} of the cycles (Embench, 1 KiB, 4 ways),
  because only {percent(x.mean_share("data", "lru"))} of the cycles are waits for data to begin with.

## Write policy

Cycles relative to `lru` (write-back, allocate, no write buffer), geometric
means; below 1.00 is faster.
"""]
    group = [k for k in x.kernels["all"] if f"{k}@lru" in x.kernel_runs]
    writes = ("wb-buf", "wt", "wt-buf", "wt-merge", "wt-na", "wt-na-merge", "wb-na-merge")
    def relative(base, config):
        """Real programs: the mean, the fastest and the slowest."""
        cost = {name: 1 / x.gain(name, base, config) for name in names}
        low, high = min(cost, key=cost.get), max(cost, key=cost.get)
        return [f"**{ratio(geomean(cost.values()))}**", f"{ratio(cost[low])} (`{low}`)",
                f"{ratio(cost[high])} (`{high}`)"]

    out += table(["Machine", "What it is", f"{len(group)} kernels", "Real programs", "Best", "Worst"],
                 [[f"`{c}`", regress.CONFIGS[c]["label"], ratio(1 / x.kernel("lru", c, "all"))]
                  + relative("lru", c) for c in writes],
                 ["---", "---", "---:", "---:", "---:", "---:"])
    out += [f"""
The order is close to the one the kernels show: write-through without a
buffer is expensive, a merging write buffer makes it as fast as write-back,
and not allocating on a store miss only helps together with merging. The
gains over write-back are much smaller than on the kernels, some of which do
little but store. The losses are not: `statemate`, which updates the same few
variables over and over, takes {1 / x.gain("statemate", "lru", "wt"):.2f} times the cycles when every store waits for
memory and {1 / x.gain("statemate", "lru", "wt-merge"):.2f} times with a merging buffer.

## Second level

Cycles relative to `h-l1` (first level only, memory 50 cycles away),
geometric means; below 1.00 is faster.
"""]
    figure("Cycles with a second-level cache on real programs", "real_l2.svg")
    levels = ("h-l2", "h-incl", "h-vb", "h-pf")
    out += table(["Machine", "What it is", f"{len(x.kernels['all'])} kernels", "Real programs",
                  "Best", "Worst"],
                 [[f"`{c}`", regress.CONFIGS[c]["label"], ratio(1 / x.kernel("h-l1", c, "all"))]
                  + relative("h-l1", c) for c in levels],
                 ["---", "---", "---:", "---:", "---:", "---:"])
    code_part = sum(x.run(name, "h-l2")["ic_miss"] / (x.run(name, "h-l2")["ic_miss"]
                                                      + x.run(name, "h-l2")["dc_miss"])
                    for name in names) / n_real
    hurt = max(names, key=lambda name: x.gain(name, "h-incl", "h-l2"))
    crowded = min(names, key=lambda name: x.gain(name, "h-l2", "h-pf"))
    out += [f"""
- **The second level helps every real program,** because it also holds their
  code: on average {code_part:.0%} of the first-level misses it answers are for
  instructions. Waiting for instructions falls from {percent(x.mean_share("fetch", "h-l1"))} of the cycles to {percent(x.mean_share("fetch", "h-l2"))}.
- **The exception is a program that does not fit in it either.** `nsichneu`'s {data["programs"]["nsichneu"]["code"] // 1024} KiB
  of code miss in the 8 KiB second level {x.run("nsichneu", "h-l2")["l2_miss"] / x.run("nsichneu", "h-l2")["l2_access"]:.0%} of the time, and it gains {100 * (1 - 1 / x.gain("nsichneu", "h-l1", "h-l2")):.0f}%.
- **Inclusion** costs {100 * (x.real("h-incl", "h-l2") - 1):.1f}% on average and {100 * (x.gain(hurt, "h-incl", "h-l2") - 1):.0f}% at worst (`{hurt}`). On the
  kernels the lines it takes back are often the loop's code. Here they are
  mostly data in constant use: on `nbody` data misses rise from {x.run("nbody", "h-l2")["dc_miss"]:,} to {x.run("nbody", "h-incl")["dc_miss"]:,}
  and instruction misses do not change. Each such line has to be brought back
  through the second level, where it takes the place of code: misses there
  rise from {x.run("nbody", "h-l2")["l2_miss"]:,} to {x.run("nbody", "h-incl")["l2_miss"]:,}.
- **Prefetching above it helps** here ({ratio(1 / x.real("h-l1", "h-pf"))} against {ratio(1 / x.real("h-l1", "h-l2"))}), where on the kernels it hurts:
  two kernels that crowd one set outweigh the rest there. The worst real
  program is `{crowded}`, at {1 / x.gain(crowded, "h-l2", "h-pf"):.2f} times the cycles.

## What these numbers do not say

- **The processor has no multiply, divide or floating-point instructions.** The
  compiler replaces them with library routines, which are loops full of
  branches and touch little memory. That makes the Embench programs branchier
  and lighter on data than they are on most processors.
- **Embench is small by design.** Everything fits in 64 KiB, and most programs
  use a few KiB of data, so it says little about large caches. That is what the SPEC traces are for.
- **The SPEC traces give miss rates, not cycles,** and only of data accesses.
  They were recorded on x86-64, whose programs access memory differently from
  RISC-V ones, and they start wherever the trace's author chose.
- **Means over programs weigh each program equally.** The sweeps in
  [SWEEPS.md](SWEEPS.md) pool all accesses instead, so the two sets of rates
  should not be compared digit by digit.

## Every program

Cycles on the machines of the main sequence:
"""]
    main_line = regress.BENCH_CONFIGS
    out += table(["Program", "Repeat count", "Instructions"] + [f"`{c}`" for c in main_line],
                 [[f"`{name}`", data["programs"][name]["scale"], x.run(name, "ss")["instret"]]
                  + [x.run(name, c)["cycles"] for c in main_line] for name in names])
    out += ["\nCycles with each cache policy and second level:\n"]
    others = [c for c in MACHINES if c not in main_line]
    out += table(["Program"] + [f"`{c}`" for c in others],
                 [[f"`{name}`"] + [x.run(name, c)["cycles"] for c in others] for name in names])
    shapes = ("1-lru-1", "1-lru-2", "1-lru-4", "1-fifo-4", "1-random-4", "32-lru-1", "32-lru-2",
              "32-lru-8", "32-random-8", "32-opt-8")
    out += ["\nSPEC, data-cache miss rate of a small and of a common first-level cache:\n"]

    def shape_name(shape):
        size, policy, ways = shape.split("-")
        return f"{size} KiB, {'DM' if ways == '1' else ways + '-way ' + dict(POLICIES)[policy]}"

    out += table(["Trace", "Data accesses"] + [shape_name(shape) for shape in shapes],
                 [[f"`{name}`", r["accesses"]]
                  + [percent(r[shape] / r["accesses"]) for shape in shapes]
                  for name, r in data["spec"].items()])
    return "\n".join(out) + "\n"


def doc(args):
    if args.collect:
        collect(args.work)
    data = load()
    page = document(data)
    with open(PAGE, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(page)
    figures = charts(data)
    for name, svg in figures.items():
        svgplot.save(os.path.join(IMG, name), svg)
    print(f"wrote docs/REAL_PROGRAMS.md and {len(figures)} charts")
    return 0


STAGES = {"fetch": fetch, "build": build, "rtl": rtl, "data": data, "branches": branches,
          "spec": spec, "doc": doc}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--work", default=os.path.join(ROOT, "build", "real"),
                        help="folder for downloads and results (default build/real)")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) * 3 // 4),
                        help="processes side by side")
    parser.add_argument("--gcc", default="riscv-none-elf-", metavar="PREFIX",
                        help="build: the toolchain's prefix, with its folder if it is not on "
                             "PATH (default riscv-none-elf-)")
    parser.add_argument("--sim", choices=("icarus", "verilator"), default="icarus",
                        help="rtl: what simulates the cores")
    parser.add_argument("-c", metavar="CONFIG[,CONFIG...]", help="rtl: only these machines")
    parser.add_argument("-k", metavar="PROGRAM[,PROGRAM...]", help="rtl: only these programs")
    parser.add_argument("--collect", action="store_true",
                        help="doc: first refresh docs/data/real.json from the work folder")
    args = parser.parse_args(argv)
    args.work = os.path.abspath(args.work).replace("\\", "/")
    os.makedirs(args.work, exist_ok=True)
    return STAGES[args.stage](args)


if __name__ == "__main__":
    sys.exit(main())
