"""Unit tests for the measurements on real programs (tools/real.py, tools/replay.c)."""

import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import real     # noqa: E402
import regress  # noqa: E402
import sweep    # noqa: E402

KERNELS = ("sieve", "ways_plus_one", "lru_fifo", "stride_walk")


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = real.load()

    def test_the_page_and_its_charts_are_up_to_date(self):
        with open(real.PAGE, encoding="utf-8") as handle:
            self.assertEqual(real.document(self.data), handle.read())
        for name, svg in real.charts(self.data).items():
            with open(os.path.join(real.IMG, name), encoding="utf-8") as handle:
                self.assertEqual(svg, handle.read(), name)

    def test_the_data_file_is_in_its_own_format(self):
        with open(real.DATA, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(real.dump(self.data), text)
        self.assertEqual(json.loads(text), self.data)

    def test_every_program_ran_on_every_machine(self):
        self.assertEqual(set(self.data["rtl"]), {f"{name}@{config}" for config in real.MACHINES
                                                 for name in self.data["programs"]})
        for name in self.data["programs"]:
            lengths = {self.data["rtl"][f"{name}@{config}"]["instret"]
                       for config in real.MACHINES}
            self.assertEqual(len(lengths), 1, name)

    def test_the_replayed_misses_are_those_of_the_rtl(self):
        """On the machines whose data cache has no prefetcher or buffer."""
        for config, shape in (("dm", "1-lru-1"), ("2way", "1-lru-2"), ("lru", "1-lru-4"),
                              ("fifo", "1-fifo-4"), ("random", "1-random-4"),
                              ("plru", "1-plru-4")):
            for name, counts in self.data["data"].items():
                stats = self.data["rtl"][f"{name}@{config}"]
                self.assertEqual((stats["dc_access"], stats["dc_miss"]),
                                 (counts["accesses"], counts[shape]), (name, config))

    def test_the_modelled_predictor_is_that_of_the_rtl(self):
        """The RTL also counts the jump behind the store that ends the program."""
        for name, counts in self.data["branches"].items():
            stats = self.data["rtl"][f"{name}@bp2"]
            self.assertEqual((stats["branches"], stats["branch_mis"], stats["jump_mis"]),
                             (counts["branch"], counts["branch_mis"],
                              counts["return_mis"] + counts["jump_mis"] + 1), name)

    def test_the_cycles_without_a_slow_memory_follow_the_formula(self):
        """Instructions + 2 per taken branch or jump + load-use stalls + 4; the last
        jump redirects fetch but never commits."""
        for name in self.data["programs"]:
            stats = self.data["rtl"][f"{name}@ideal"]
            taken = stats["branch_mis"] + stats["jump_mis"] - 1
            self.assertEqual(stats["cycles"],
                             stats["instret"] + 2 * taken + stats["loaduse"] + 4, name)

    def test_the_optimal_policy_is_never_beaten(self):
        for source in ("data", "spec"):
            for name, counts in self.data[source].items():
                for size in real.SPEC_SIZES:
                    for policy in ("lru", "plru", "fifo", "random"):
                        # With a warm-up the counted part alone may differ slightly.
                        self.assertLessEqual(counts[f"{size}-opt-4"],
                                             1.001 * counts[f"{size}-{policy}-4"] + 50, name)


@unittest.skipUnless(any(map(shutil.which, ("gcc", "cc", "clang"))), "no C compiler")
class ReplayTests(unittest.TestCase):
    """replay.c must count what the project's cache model counts."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp()
        cls.tool = real.replayer(cls.folder)
        with open(os.path.join(ROOT, "docs", "data", "sweeps.json"), encoding="utf-8") as handle:
            cls.model = json.load(handle)["model"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    def test_replay_agrees_with_the_cache_model(self):
        for kernel in KERNELS:
            path = os.path.join(self.folder, kernel)
            source = os.path.join(ROOT, "sw", "bench", kernel + ".S")
            image = regress.rvasm.assemble_file(source)[0]
            sim = real.Recorder(image)
            self.assertEqual(sim.run(2_000_000), "halt")
            with open(path, "wb") as handle:
                sim.accesses.tofile(handle)
            counts = real.replay(self.tool, path)
            for kib in (1, 2, 4, 8, 16):
                for ways in sweep.WAYS:
                    self.assertEqual(counts[f"{kib}-lru-{ways}"],
                                     self.model["size"][kernel][f"{kib * 1024}-{ways}"],
                                     (kernel, kib, ways))
            for kib in (1, 2, 4, 8):
                for policy in ("fifo", "random", "plru", "opt"):
                    self.assertEqual(counts[f"{kib}-{policy}-4"],
                                     self.model["repl"][kernel][str(kib * 1024)][policy],
                                     (kernel, kib, policy))


class CompareTracesTests(unittest.TestCase):
    """regress.compare_traces reads both files as streams."""

    def compare(self, golden, actual):
        with tempfile.TemporaryDirectory() as folder:
            paths = [os.path.join(folder, name) for name in ("golden", "rtl")]
            for path, text in zip(paths, (golden, actual)):
                with open(path, "w", encoding="ascii") as handle:
                    handle.write(text)
            return regress.compare_traces(*paths)

    def test_differences_are_found(self):
        self.assertIsNone(self.compare("a\nb\n", "a\nb\n"))
        self.assertIn("line 2: golden [b] rtl [c]", self.compare("a\nb\n", "a\nc\n"))
        self.assertIn("the rtl trace ends after 1", self.compare("a\nb\n", "a\n"))
        self.assertIn("the golden trace ends after 1", self.compare("a\n", "a\nb\n"))


if __name__ == "__main__":
    unittest.main()
