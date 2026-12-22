# Tools

Everything needed to assemble programs, run them on a reference model,
run the processor in simulation and compare the two. Plain Python 3.10+,
standard library only, except `replay.c`, which `real.py` compiles.

| File | Purpose |
| --- | --- |
| `regress.py` | One-command regression: unit tests, golden-model runs, block testbenches, every core against the golden model, benchmarks, sweeps |
| `rvasm.py` | RV64I + Zicsr assembler |
| `rvsim.py` | Golden model: a simulator that executes one instruction at a time and writes the commit trace, one line per instruction, which every core must reproduce |
| `rvgen.py` | Random program generator. It uses few registers and keeps loads, stores and branches close together, so that instructions interact; it can also insert faults |
| `cachesim.py` | Model of the cache's policies; replays a cache's event log and checks every decision |
| `mutation.py` | Plants bugs in the RTL one at a time and checks that the tests catch each |
| `sweep.py` | Design-space sweeps: fast cache simulators, the optimal replacement policy, miss classification |
| `real.py`, `replay.c` | Measurements on real programs: downloads and builds Embench, runs it on the RTL, replays SPEC CPU traces through a fast cache simulator |
| `figstyle.py`, `svgplot.py`, `figures.py`, `diagrams.py` | Charts and block diagrams, written as SVG in one paper style, with their captions |
| `tests/` | Unit tests of the tools |

```text
python tools/regress.py                    # unit, sw, blocks and rtl stages
python tools/regress.py unit               # only the unit tests
python tools/regress.py bench --update-results
python tools/regress.py sweep              # writes docs/SWEEPS.md and its charts
python tools/figures.py                    # redraws docs/img/ from docs/data/
python tools/sweep.py                      # SWEEPS.md and its charts from docs/data/sweeps.json
python tools/regress.py bench --sim verilator   # any RTL stage, compiled instead of interpreted
python tools/mutation.py --check           # confirm no planted bug is left in the RTL

python tools/rvasm.py sw/tests/sort.S -o build/sort.hex --lst build/sort.lst
python tools/rvsim.py sw/tests/sort.S --trace build/sort.trace --regs
python tools/rvgen.py --seed 7 -o build/seed_7.S
python tools/cachesim.py build/sort.dc.log --sets 4 --ways 2 --repl 1
```

Real programs, in order (`python tools/real.py --help` says what each needs):

```text
python tools/real.py fetch                 # Embench 1.0 sources, into build/real
python tools/real.py build --gcc PREFIX    # with a bare-metal RISC-V GCC
python tools/real.py rtl --sim verilator   # 28 machines x 19 programs
python tools/real.py data                  # their data accesses, many cache shapes
python tools/real.py branches              # which branches the predictor gets wrong
python tools/real.py spec                  # downloads the start of 49 SPEC CPU traces
python tools/real.py doc --collect         # docs/REAL_PROGRAMS.md and its charts
```

Generated files go to `build/`, which is not tracked.
