"""Unit tests for the design-space sweeps (tools/sweep.py) and the chart
layer (tools/svgplot.py)."""

import itertools
import json
import os
import random
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import cachesim  # noqa: E402
import svgplot   # noqa: E402
import sweep     # noqa: E402


def random_trace(rng, length, lines, locality=0.6):
    """Line numbers with some reuse of recent lines, as programs have."""
    trace, recent = [], []
    for _ in range(length):
        if recent and rng.random() < locality:
            line = rng.choice(recent)
        else:
            line = rng.randrange(lines)
        trace.append(line)
        recent = (recent + [line])[-6:]
    return trace


def model_misses(trace, sets, ways, repl):
    return sweep.model_counters(((line * sweep.LINE, 0) for line in trace),
                                sets=sets, ways=ways, repl=repl)["miss"]


def fewest_misses(trace, ways):
    """The least number of misses any replacement can achieve in one set, by
    trying every choice of victim."""
    def search(index, held):
        if index == len(trace):
            return 0
        line = trace[index]
        if line in held:
            return search(index + 1, held)
        if len(held) < ways:
            return 1 + search(index + 1, held | {line})
        return 1 + min(search(index + 1, (held - {victim}) | {line}) for victim in held)
    return search(0, frozenset())


class SimulatorTests(unittest.TestCase):
    SHAPES = [(1, 1), (8, 1), (4, 2), (2, 4), (1, 8), (16, 2), (1, 32)]

    def test_fast_lru_equals_the_reference_model(self):
        rng = random.Random(1)
        for sets, ways in self.SHAPES:
            for _ in range(5):
                trace = random_trace(rng, 600, 4 * sets * ways + 3)
                self.assertEqual(sweep.lru_misses(trace, sets, ways),
                                 model_misses(trace, sets, ways, cachesim.LRU), (sets, ways))

    def test_optimal_is_never_worse_than_a_real_policy(self):
        rng = random.Random(2)
        for sets, ways in self.SHAPES:
            policies = [cachesim.LRU, cachesim.FIFO, cachesim.RANDOM]
            if ways & (ways - 1) == 0:
                policies.append(cachesim.PLRU)
            for _ in range(4):
                trace = random_trace(rng, 500, 3 * sets * ways + 2)
                best = sweep.opt_misses(trace, sets, ways)
                self.assertGreaterEqual(best, len(set(trace)))
                for repl in policies:
                    self.assertLessEqual(best, model_misses(trace, sets, ways, repl),
                                         (sets, ways, repl))

    def test_optimal_equals_exhaustive_search(self):
        rng = random.Random(3)
        for ways in (1, 2, 3):
            for _ in range(40):
                trace = [rng.randrange(ways + 3) for _ in range(11)]
                self.assertEqual(sweep.opt_misses(trace, 1, ways), fewest_misses(trace, ways),
                                 (ways, trace))

    def test_optimal_on_the_lecture_example(self):
        # Cycling over one line more than there are ways: LRU misses every time;
        # the optimal policy misses once per `ways` accesses.
        trace = list(itertools.islice(itertools.cycle(range(5)), 400))
        self.assertEqual(sweep.lru_misses(trace, 1, 4), 400)
        self.assertEqual(sweep.opt_misses(trace, 1, 4), 4 + 396 // 4)

    def test_a_larger_fully_associative_cache_never_misses_more(self):
        rng = random.Random(4)
        for _ in range(10):
            trace = random_trace(rng, 800, 70)
            for misses in (sweep.lru_misses, sweep.opt_misses):
                counts = [misses(trace, 1, ways) for ways in (1, 2, 4, 8, 16, 32, 64, 128)]
                self.assertEqual(counts, sorted(counts, reverse=True))
                self.assertEqual(counts[-1], len(set(trace)))

    def test_the_three_classes_add_up(self):
        rng = random.Random(5)
        for sets, ways in self.SHAPES:
            for _ in range(4):
                trace = random_trace(rng, 500, 3 * sets * ways + 2)
                compulsory, capacity, conflict = sweep.classify(trace, sets, ways)
                self.assertEqual(compulsory, len(set(trace)))
                self.assertGreaterEqual(capacity, 0)
                self.assertGreaterEqual(conflict, 0)
                self.assertEqual(compulsory + capacity + conflict,
                                 sweep.lru_misses(trace, sets, ways))

    def test_a_fully_associative_cache_that_holds_everything_only_misses_once_each(self):
        trace = random_trace(random.Random(6), 300, 20)
        self.assertEqual(sweep.classify(trace, 1, 32), (len(set(trace)), 0, 0))

    def test_shape(self):
        self.assertEqual(sweep.shape(1024, 4), (8, 4))
        self.assertEqual(sweep.shape(1024, 1), (32, 1))
        self.assertEqual(sweep.shape(1024, "full"), (1, 32))
        self.assertEqual(sweep.shape(1024, 4, 128), (2, 4))


class RecorderTests(unittest.TestCase):
    PROGRAM = """
        li   t0, 0x800
        li   t1, 7
        sd   t1, 0(t0)
        ld   t2, 0(t0)
        sb   t1, 9(t0)
        lbu  t3, 9(t0)
        li   t6, 0x10000000
        sb   t1, 0(t6)          # the console: not memory
        li   t6, 0x10000008
        sd   x0, 0(t6)          # halt: not memory
    """

    def test_data_accesses_in_program_order(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "p.S")
            with open(path, "w", encoding="ascii") as handle:
                handle.write(self.PROGRAM)
            sim = sweep.record(path)
        self.assertEqual(sim.data, [(0x800, 1), (0x800, 0), (0x809, 1), (0x809, 0)])
        self.assertEqual(len(sim.fetch), sim.retired)
        self.assertEqual(sim.fetch[:3], [0, 4, 8])

    def test_replaying_a_fetch_log_counts_its_misses(self):
        # The second line is abandoned (no access completes on it), and it still
        # evicted the first.
        log = ["F r 40 - -", "R 40", "I 40", "H r 44 2", "F r 1040 40 c", "R 1040", "I 1040",
               "F r 40 1040 c", "R 40", "I 40", "H r 40 2"]
        count = sweep.replay_fetches(log, sets=2, ways=1)
        self.assertEqual((count["miss"], count["evict"], count["mem_read"]), (3, 2, 3))

    def test_a_line_taken_back_is_missed_again(self):
        log = ["F r 40 - -", "R 40", "I 40", "H r 44 2", "X 40 c",
               "F r 40 - -", "R 40", "I 40", "H r 44 2", "H r 48 2"]
        count = sweep.replay_fetches(log, sets=2, ways=2)
        self.assertEqual((count["miss"], count["evict"], count["inval"]), (2, 0, 1))
        # A replay that did not know the line was taken back would see the
        # second fetch hit, and count one miss where the RTL had two.
        count = sweep.replay_fetches([text for text in log if not text.startswith("X")],
                                     sets=2, ways=2)
        self.assertEqual(count["miss"], 1)


class ChartTests(unittest.TestCase):
    def test_ticks(self):
        self.assertEqual(svgplot.ticks(0.37), [0, 0.1, 0.2, 0.3, 0.4])
        self.assertEqual(svgplot.ticks(1.0), [0, 0.25, 0.5, 0.75, 1.0])
        self.assertEqual(svgplot.ticks(950), [0, 250, 500, 750, 1000])
        self.assertEqual(svgplot.ticks(0), [0, 0.25, 0.5, 0.75, 1.0])
        self.assertEqual(svgplot.ticks(1.096, lo=0.704), [0.7, 0.8, 0.9, 1.0, 1.1])

    def test_tick_labels_have_as_many_decimals_as_they_need(self):
        self.assertEqual([svgplot.fmt([0, 0.25, 0.5])(v) for v in (0, 0.25)], ["0.00", "0.25"])
        self.assertEqual(svgplot.fmt([0, 5000, 10000])(5000), "5,000")
        self.assertEqual(svgplot.fmt([0, 0.25, 0.5], 100)(0.5), "50")

    def figure(self):
        cells = [
            lambda svg, box: svgplot.lines(
                svg, box, ["a", "b", "c"], [("one", [1.0, 2.5, 2.0], svgplot.ONE_LINE)],
                [0, 1, 2, 3], str, "count", "x & <y>", ref=1.0),
            lambda svg, box: svgplot.bars(
                svg, box, ["x", "y", "gmean"], [("one", [1, 0, 1], svgplot.FILL["dm"]),
                                                ("two & <three>", [3, 4, 3.5], svgplot.FILL["ss"])],
                [0, 2, 4], str, "count", sep_before=2, ref=1.0,
                value_labels=lambda g, s, v: [str(v)] if g == 2 else None),
            lambda svg, box: svgplot.hstack(
                svg, box, ["p", "q"], [("one", [0.2, 0], svgplot.FILL["compulsory"]),
                                       ("two", [0.1, 0.4], svgplot.FILL["conflict"])],
                [0, 0.5, 1.0], svgplot.fmt([0, 0.5, 1.0], 100), "share"),
            lambda svg, box: svgplot.hbars(
                svg, box, [("first", 1.0, svgplot.ONE), ("second", 2.5, svgplot.ONE)],
                [0, 1, 2, 3], str, "times", value_fmt=str, ref=1.0)]
        return svgplot.figure("A <figure>", svgplot.DOUBLE, cells, 120, cols=2,
                              subs=["(a)", "(b)", "(c)", "(d)"],
                              legend_entries=[("one", "line", svgplot.ONE_LINE),
                                              ("two & <three>", "bar", svgplot.FILL["ss"])])

    def test_a_figure_is_well_formed_and_repeatable(self):
        svg = self.figure()
        self.assertEqual(svg, self.figure())
        root = ElementTree.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        self.assertEqual(root.get("width"), str(svgplot.DOUBLE))
        self.assertEqual(root.get("aria-label"), "A <figure>")

    def test_a_figure_is_in_print_colours_only(self):
        svg = self.figure()
        self.assertNotIn("prefers-color-scheme", svg)
        self.assertNotIn("<style", svg)
        self.assertIn('fill="#ffffff"', svg)

    def test_a_machine_looks_the_same_in_every_figure(self):
        for config, style in svgplot.S["cfg"].items():
            self.assertEqual(svgplot.FILL[config], style)
        # Lines and bars of one associativity or machine share their colour.
        for key in (1, 2, 4, 8, "full", "h-l2", "h-incl"):
            self.assertEqual(svgplot.FILL[key]["fill"], svgplot.STROKE[key]["colour"], key)


class DocumentTests(unittest.TestCase):
    """docs/SWEEPS.md, its charts and docs/data/sweeps.json belong together,
    and to the kernels as they are now."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "docs", "data", "sweeps.json"), encoding="utf-8") as handle:
            cls.data = json.load(handle)

    def read(self, *parts):
        with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
            return handle.read()

    def test_the_document_and_charts_are_up_to_date(self):
        markdown, charts = sweep.document(self.data)
        self.assertEqual(markdown, self.read("docs", "SWEEPS.md"))
        for name, svg in charts.items():
            self.assertEqual(svg, self.read("docs", "img", name), name)
            self.assertIn(f"img/{name}", markdown)
            ElementTree.fromstring(svg)

    def test_every_chart_has_its_caption_under_it(self):
        markdown, charts = sweep.document(self.data)
        captions = sweep.captions(self.data)
        self.assertEqual(set(captions), set(charts))
        for name, caption in captions.items():
            self.assertNotIn("{", caption, name)
            self.assertRegex(markdown, rf"!\[[^\]]*\]\(img/{re.escape(name)}\)\n\n"
                                       rf"\*{re.escape(caption)}\*\n", name)

    def test_the_data_file_is_in_its_own_format(self):
        self.assertEqual(sweep.dump(self.data), self.read("docs", "data", "sweeps.json"))

    def test_the_numbers_belong_to_the_kernels_as_they_are(self):
        folder = os.path.join(ROOT, "sw", "bench")
        now = {name[:-2]: sweep.source_hash(os.path.join(folder, name))
               for name in sorted(os.listdir(folder)) if name.endswith(".S")}
        self.assertEqual(now, self.data["inputs"])

    def test_the_model_reproduces_a_sample_of_the_numbers(self):
        for kernel in ("bsearch", "ws_walk"):
            sim = sweep.record(os.path.join(ROOT, "sw", "bench", kernel + ".S"))
            model = sweep.model_results({kernel: sim})
            for section, values in model.items():
                self.assertEqual(values[kernel], self.data["model"][section][kernel],
                                 (kernel, section))
            self.assertEqual(sweep.stream_facts({kernel: sim})[kernel],
                             self.data["streams"][kernel])

    def test_every_run_of_the_grid_is_there(self):
        kernels = set(self.data["inputs"])
        for config, runs in self.data["rtl"].items():
            self.assertEqual(set(runs), kernels, config)
        summary = self.data["agreement"]["summary"]
        self.assertEqual(summary["runs"], len(self.data["rtl"]) * len(kernels))


if __name__ == "__main__":
    unittest.main()
