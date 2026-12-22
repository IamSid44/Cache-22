# Cache-22

A 64-bit RISC-V (RV64I) processor written in SystemVerilog and built up in
steps: from a small core that ran eight instructions to an out-of-order
core that executes two instructions per cycle behind two levels of cache.

The name is a play on *Catch-22*. Several of the cache results here work
against the obvious fix: adding ways to a cache can add misses (Phase 10),
and an inclusive second level can evict the very line the program uses
most (Phase 9).

Every component is measured on real programs: the 19 C programs of Embench
1.0, run on the processor itself, and memory traces of 49 SPEC CPU
benchmarks. On the former, the finished machine is **10.2x** faster than its
own pipeline without caches. Small hand-written kernels, each isolating one
effect, explain the results. [Real programs](#real-programs) below has the
summary.

A three-part series introduces the project from the beginning, for readers
new to processor design:
[Part 1](https://iamsid44.github.io/blog/cache-22-part-1/) (verification, the
pipeline, exceptions),
[Part 2](https://iamsid44.github.io/blog/cache-22-part-2/) (caches, prediction,
prefetching, out-of-order execution) and
[Part 3](https://iamsid44.github.io/blog/cache-22-part-3/) (cache design
choices, measured). To try it or extend it, start at
[Explore and build on it](#explore-and-build-on-it).

![The whole machine](docs/img/system.svg)

*The whole machine. Either core connects to the same memory subsystem. Dashed outlines mark blocks that are optional or parameterised: the branch predictor, the prefetchers, the D-cache's write and victim buffers, and the line arbiter and L2, which exist only together; without the L2 each first-level cache has its own port to main memory. Every simulation run writes the commit trace, compared with the golden model, and an event log per cache, replayed by the cache model. Sizes are the defaults: 1 KiB first-level caches, an 8 KiB 4-way L2 and 64 KiB of RAM, at 10 or 50 cycles per 32 B line in the measured machines. BTB: branch target buffer; L2: second-level cache.*

The processor runs in simulation (Icarus Verilog, or optionally Verilator).
It was not synthesised, so every result is a count of clock cycles and
nothing here says anything about clock frequency or area.

This README goes through the processor in the order it was built. Each
phase starts from the problem with the machine as it stood, gives the idea
that fixes it, the cases that need care, how the result was checked, what
was measured, and what it leaves open. The documents in
[`docs/`](docs/) have the full detail for each phase.

## Terms used below

- **Cycle:** one tick of the processor's clock. **IPC** (instructions per
  cycle) is how many instructions finish per cycle on average.
- **Kernel:** one of 21 small benchmark programs in
  [`sw/bench/`](sw/bench/), each written so that one component changes its
  cycle count visibly. They explain why a component helps or does not.
- **Real programs:** the 19 C programs of the Embench 1.0 suite, run on the
  processor, and traces of 49 SPEC CPU benchmarks, replayed through a cache
  simulator. They show what each component is worth, and the results quoted
  below are theirs unless a kernel is named.
- **Golden model:** a simple simulator of the instruction set, used as the
  reference for what every program must compute.
- **Commit trace:** one line per finished instruction (its address, the
  register it wrote, the memory it wrote). The processor and the golden
  model must produce the same trace.

## The build, phase by phase

"Real programs" are the 19 of Embench 1.0; miss rates marked SPEC are means
over 49 SPEC CPU traces. The kernels show each effect in isolation.

| Phase | Adds | On real programs | On the kernels |
| ---: | --- | --- | --- |
| 0 | Golden model, assembler, regression | Every later phase is checked against it | |
| 1 | Five-stage pipeline for all of RV64I | 0.60 to 0.98 IPC on an instant memory | 0.5 to 0.9 IPC |
| 2 | Exceptions | No change in speed | The same |
| 3 | A 10-cycle memory, then caches | 9.9x slower, then **6.8x** faster | 10x slower, then 6.0x faster |
| 4 | Branch prediction | **1.14x**; mispredictions fall by two thirds | 1.19x; loop mispredictions fall from 4,607 to 160 |
| 5 | Prefetching | **1.05x**, up to 1.46x, mostly for instructions | 1.19x, up to 1.7x |
| 6 | Out-of-order execution | **0.99x**: does not pay on its own | 1.03x, up to 1.4x |
| 7 | Two instructions per cycle | **1.25x**, up to 1.49x | 1.24x, up to 1.8x |
| 8 | Cache policies as parameters | LRU misses least: random misses 12% more (SPEC, 1 KiB) | No policy is best on every kernel |
| 9 | A second cache level | **0.53** of the cycles with a 50-cycle memory | 0.57 |
| 10 | Sweeps of every cache parameter | Size and ways both help on average (SPEC, 1 to 64 KiB) | 903 runs; a cache model matches the hardware in each |

### Phase 0: a reference to check against

- **Problem.** The starting point, a
  [course project](https://github.com/IamSid44/RISC-V-Processor) with two small cores,
  was tested by printing registers and reading them.
  That does not scale, and it finds only the mistakes one already expects.
- **Idea.** A golden model in Python executes one instruction at a time and
  writes a commit trace. Every processor in this repository must produce
  the same trace, line for line, and leave memory with the same contents.
- **Needs care.** Random test programs are generated so that instructions
  depend on each other closely, since that is what a pipeline gets wrong. A
  mutation check plants bugs in the processor one at a time to confirm
  that the tests notice each of them.
- **Details.** [VERIFICATION.md](docs/VERIFICATION.md).

![How every run is checked](docs/img/verification.svg)

*How every run is checked. The golden model defines correct results; the RTL's commit trace and final memory must match it exactly. What the trace cannot see (which line a cache evicts, whether two cache levels agree) is checked by a second reference, the cache model, and by assertions inside the RTL. Bugs planted in the cache, the cache hierarchy, the branch predictor or the prefetcher also run against that block's own testbench and behavioural model. Mutation testing plants each bug in turn; every one must make some check fail, and all of them are caught.*

### Phase 1: a five-stage pipeline

- **Problem.** A single-cycle core does all the work of an instruction in
  one clock period, so the period must fit the slowest instruction.
- **Idea.** Split the work into five stages (fetch, decode, execute,
  memory, write back) with five instructions in progress at once.
- **Needs care.** An instruction may need a result that has not been
  written yet. Results are forwarded from later stages where they exist,
  and an instruction right behind a load waits one cycle. A taken branch is
  known only in the third stage, so the two instructions fetched after it
  are discarded.
- **Checked by.** A directed program with one check per forwarding, stall
  and discard path, and 1,000 random programs against the golden model.
- **Result.** Cycles = instructions + 2 per taken branch or jump + 1 per
  load-use wait + 4 to fill the five-stage pipeline. That is exact for all 19
  real programs and for every kernel. The real programs run at 0.75 IPC on
  average and lose 22% of their cycles to taken branches and jumps.
- **Leaves open.** No error handling, an unrealistically fast memory, and
  two cycles lost on every taken branch.
- **Details.** [ARCHITECTURE.md, sections 2 and 3](docs/ARCHITECTURE.md#2-the-in-order-pipeline).

![The in-order core](docs/img/core_inorder.svg)

*The in-order five-stage pipeline; bars are the pipeline registers. Each instruction carries the next pc that fetch predicted for it, and the branch unit in EX compares it with the real one: if they differ it redirects fetch and squashes the two younger instructions. Traps and mret are taken in MEM, which redirects fetch to mtvec or mepc and squashes three; a flush has priority over a redirect. The hazard unit stalls PC and IF/ID and inserts a bubble into ID/EX when an instruction needs the result of a load or CSR read directly ahead of it. The forwarding muxes prefer the EX/MEM ALU result to the MEM/WB value, and the register file passes a write through to its read ports. The predictor is trained from EX. A D-cache miss holds every stage; an I-cache miss sends bubbles into ID. Omitted for clarity: the ALU's other operand choices (pc or 0 for the first, 4 for the second) and the commit report from MEM/WB. IF, ID, EX, MEM, WB: fetch, decode, execute, memory, write-back; CSR: control and status register; mtvec, mepc: trap vector and exception pc.*

### Phase 2: exceptions

- **Problem.** An invalid instruction or a bad memory address has to stop
  the program at a well-defined point and start a handler.
- **Idea.** The fault travels down the pipeline with its instruction and is
  acted on at one fixed stage. Everything older has finished there and
  nothing younger has changed a register or memory. Such an exception is
  called precise.
- **Needs care.** The fixed stage has to be the memory stage, not the last
  one. The instruction behind the faulting one may be a store, and stores
  write memory one stage before the end.
- **Checked by.** A program with 18 checks of what must not happen around a
  fault, and random programs with injected faults (47,035 traps).
- **Result.** A trap costs three cycles. No kernel traps, so no cycle count
  changed.
- **Details.** [ARCHITECTURE.md, section 4](docs/ARCHITECTURE.md#4-precise-exceptions).

### Phase 3: a slow memory, and caches

- **Problem.** Real memory does not answer in the same cycle. With a
  10-cycle memory every kernel is about ten times slower, because every
  instruction has to be fetched from it.
- **Idea.** A cache is a small fast memory that keeps recently used data in
  lines of 32 bytes. Programs reuse what they used recently and use what
  lies next to it, so most accesses can be answered from the cache.
- **Needs care.** What the pipeline does during a miss; a fetch that is no
  longer wanted after a branch; and stores, which mark a line as changed so
  that it is written to memory before it is replaced.
- **Checked by.** Every program under eight memory arrangements, including
  a one-line cache and random memory delays, with identical traces. The
  cache alone is also tested against a plain byte array.
- **Result.** 6.8x faster on the real programs (6.0x on the kernels). Most of
  it is the instruction cache: every instruction is fetched, and only one in
  six accesses data. The gain is smallest, 3.6x, for the program whose 21 KiB
  of code fit worst.
- **A second way.** Letting each set hold two lines lowers the mean miss rate
  of the SPEC traces from 26.2% to 21.1% at 1 KiB, and of the real programs
  from 7.8% to 6.5%. That is worth only 1.02x in cycles, because these
  programs rarely wait for data. The `conflict` kernel shows the mechanism:
  its two arrays map to the same lines, and a second way makes it 3.6x faster.
- **Leaves open.** Regular miss patterns, the subject of Phase 5.
- **Details.** [ARCHITECTURE.md, section 6](docs/ARCHITECTURE.md#6-memory-system),
  [RESULTS.md, Phase 3](docs/RESULTS.md#phase-3-memory-latency-and-caches).

![The data cache, direct-mapped and with two ways](docs/img/caches.svg)

*Data-cache miss rate of a 1 KiB data cache, direct-mapped and 2-way set-associative (32 B lines, LRU), for the 9 kernels with at least 1,000 data accesses; RTL counters, in-order core. Rates below 5% are labelled. conflict alternates between two arrays that map to the same sets; stride_walk touches 512 lines in turn, far more than 1 KiB holds.*

### Phase 4: branch prediction

- **Problem.** Fetch must choose the next address before it knows what the
  current instruction is. Always choosing the next instruction costs two
  cycles on every taken branch and jump.
- **Idea.** A table indexed by the instruction's address remembers where
  each branch went and, in a 2-bit counter, whether it is usually taken.
- **Needs care.** The table can be wrong about anything, including
  claiming that an ordinary instruction is a branch. The execute stage
  therefore compares the real next address with the predicted one for
  every instruction.
- **Checked by.** Arrangements that feed the pipeline invented predictions,
  which must not change any trace. The predictor's own decisions cannot be
  seen in a trace, so they have a separate testbench.
- **Result.** 1.14x on the real programs. Mispredictions fall from 155 per
  1,000 instructions to 54. Half of the branches still mispredicted are in
  the routines that multiply and divide in software, whose branches follow
  the bits of a number. The kernels show the counter at its best: in
  `loop_nest`, wrong guesses fall from 4,607 to 160, the loop exits.
- **Leaves open.** Branches with a pattern, which need a history-based
  predictor; returns to more than one caller, which need a return-address
  stack; and code with more branches than the table's 64 entries.
- **Details.** [ARCHITECTURE.md, section 8](docs/ARCHITECTURE.md#8-branch-prediction),
  [RESULTS.md, Phase 4](docs/RESULTS.md#phase-4-branch-prediction).

![Branch mispredictions on real programs](docs/img/real_branch.svg)

*Branch and jump mispredictions per 1,000 retired instructions (MPKI) of the in-order core on the 19 programs of Embench 1.0. None: fetch always predicts not taken, so every taken branch and every jump is mispredicted; 1-bit: a 64-entry BTB that repeats the last outcome; 2-bit: the same BTB with 2-bit saturating counters. A misprediction costs two cycles. mean: arithmetic mean (labelled).*

### Phase 5: prefetching

- **Problem.** A program that walks through an array misses once per line,
  in a pattern that is entirely predictable.
- **Idea.** Fetch lines before they are asked for: the next line after
  each one used, or, per load instruction, the address a learned step
  (stride) ahead.
- **Needs care.** A prefetch must never change a result. A line can be
  asked for while it is still on its way. Only one line can be on its way
  per cache, so a useless prefetch delays a real miss.
- **Checked by.** Arrangements with a prefetcher that asks for random
  lines, and a testbench for what the prefetchers choose.
- **Result.** 1.05x on the real programs, mostly from fetching instructions
  ahead; the best is 1.46x (`nettle-sha256`, long straight-line code).
  Instruction misses fall to a third but the waiting only to three quarters,
  because most prefetches are still on their way when they are needed. The
  `array_sum` kernel isolates this: its next-line prefetches are 99.8%
  accurate and never on time. A useless prefetch costs time: next-line makes
  `nettle-aes` 18% slower, and the stride prefetcher does not.
- **Leaves open.** The pipeline still stops completely during a miss, even
  when later instructions do not depend on it.
- **Details.** [ARCHITECTURE.md, section 9](docs/ARCHITECTURE.md#9-prefetching),
  [RESULTS.md, Phase 5](docs/RESULTS.md#phase-5-prefetching).

![Prefetching on real programs](docs/img/real_prefetch.svg)

*Cycles with prefetching on the 19 programs of Embench 1.0, normalized to the same in-order machine without prefetchers (2-bit predictor, 1 KiB caches, 2-way data cache, memory 10 cycles per line); below 1.0 is faster. Next-line: both caches fetch the next line; stride: the instruction cache keeps next-line and the data cache learns a constant stride per load. gmean: geometric mean (labelled).*

### Phase 6: out-of-order execution

- **Problem.** In the pipeline, one instruction that waits holds up
  everything behind it.
- **Idea.** Instructions enter and leave in program order, and in between
  each one executes as soon as its inputs are ready (Tomasulo's algorithm
  with a reorder buffer). The reorder buffer is a queue that holds each
  result until all older instructions have finished.
- **Needs care.** Loads and stores: a load may only read once the address
  of every older store is known. Exceptions and wrong branch guesses are
  acted on only when the instruction reaches the front of the reorder
  buffer.
- **Checked by.** The same traces as the pipeline, so every existing test
  applied unchanged, plus a two-entry reorder buffer arrangement and 10,000
  more random programs.
- **Result.** 0.99x on the real programs: slower on 15 of 19. This core still
  handles one instruction per cycle at its entry and exit, so all it can do is
  hide waits for data, and those are 7% of the cycles. Against that, it
  repairs a misprediction about one cycle later than the pipeline does. Where
  there are waits to hide it wins: 1.26x on `nettle-aes`, and 26% fewer
  cycles on the `miss_indep` kernel. The kernels average 1.03x.
- **Leaves open.** It cannot exceed one instruction per cycle.
- **Details.** [ARCHITECTURE.md, section 10](docs/ARCHITECTURE.md#10-the-out-of-order-core),
  [RESULTS.md, Phase 6](docs/RESULTS.md#phase-6-out-of-order-execution).

![The out-of-order core](docs/img/core_ooo.svg)

*The out-of-order core: Tomasulo's algorithm with a reorder buffer. Instructions are renamed and dispatched in order, issue from the reservation stations when their operands are ready, broadcast results with their tag on the common data bus, and retire in order from the ROB head, where mispredictions and traps are also recovered. Shaded slots are occupied and the RAT tags are examples; both are illustrative. Default sizes: ROB 16, RS 8, LSQ 8 (the benchmark machines use 32, 16 and 16). The dashed ALU, and a second CDB, exist only at width 2. A load reads the D-cache once every older store address is known and none overlaps it; a store writes it at retirement. RAT: register alias table; Qj/Qk: tags of pending operands, Vj/Vk: their values; LSQ: load/store queue; CDB: common data bus; ROB: reorder buffer; ARF: architectural register file.*

### Phase 7: two instructions per cycle

- **Problem.** A core that takes in and finishes one instruction per cycle
  cannot average more than one.
- **Idea.** Every stage handles up to two instructions per cycle. It is the
  same core with one parameter changed.
- **Needs care.** What the second instruction of a pair may do in the same
  cycle as the first: it may read the register the first writes, both may
  write the same register, and only simple instructions may finish second.
- **Checked by.** A generated program of 35 interacting pairs, each placed
  three ways; four properties checked in every cycle; and the one-wide
  core taking exactly its previous cycle counts.
- **Result.** 1.25x over the one-wide core on the real programs, all of which
  gain, and 1.23x over the pipeline. The kernels show what decides it:
  independent work reaches 1.79 IPC (`ilp_chains`), and a chain of dependent
  operations stays at 1.12, which is the limit of that program.
- **Details.** [ARCHITECTURE.md, section 11](docs/ARCHITECTURE.md#11-two-instructions-per-cycle),
  [RESULTS.md, Phase 7](docs/RESULTS.md#phase-7-two-instructions-per-cycle).

![The out-of-order cores against the pipeline on real programs](docs/img/real_cores.svg)

*Speedup of the one-wide and the two-wide out-of-order core over the in-order pipeline on the same memory system, for the 19 programs of Embench 1.0, sorted by the two-wide result; the dashed line at 1.0 is the in-order core. 1 KiB caches (2-way data cache), 2-bit branch predictor, next-line and stride prefetchers, memory 10 cycles per line, 32-entry reorder buffer. gmean: geometric mean (labelled).*

### Where the machine stands after Phase 7

![Speedup of each step on kernels and on real programs](docs/img/real_steps.svg)

*Cumulative speedup of each design step over the same in-order pipeline with no caches and a 10-cycle memory, on the 15 hand-written kernels and on the 19 programs of Embench 1.0: geometric means of cycle counts in RTL simulation, every run checked against the golden model. L1 I/D: 1 KiB direct-mapped instruction and data caches; 2-way: a 2-way data cache; BP: 64-entry BTB with 2-bit counters; PF: next-line instruction and stride data prefetchers; OoO: out-of-order core with a 32-entry reorder buffer; 2-wide: two instructions per cycle.*

On the real programs the finished machine is 10.2x faster than the same
pipeline with a 10-cycle memory and no caches. The memory system is worth more
than everything done to the core, which is why the remaining phases study the
cache. [Real programs](#real-programs) below shows where the cycles still go.

### Phase 8: the design choices inside a cache

- **Problem.** The cache of Phase 3 made its choices without comparing
  them.
- **Idea.** Make each one a parameter: which line to replace (least
  recently used, first in, random, or an approximation of the first), what
  a store does on a hit and on a miss, a queue for writes on their way to
  memory, and a small buffer for lines just replaced.
- **Needs care.** A cache that replaces the wrong line still returns the
  right data, so the commit trace cannot check a policy. Each cache
  therefore writes a log of its decisions, and a second model replays the
  log and must agree with every one.
- **Result, replacement.** On the SPEC traces least-recently-used (LRU) misses
  least: at 1 KiB, first-in-first-out misses 8% more and random 12% more, and
  LRU beats random on 48 of 49 benchmarks. The 3-bit approximation stays
  within 0.5% of it. What was used recently tends to be used again, and LRU
  keeps exactly that. The exception is a loop over one line more than a set
  holds: on the `ways_plus_one` kernel LRU misses on every access.
- **Result, stores.** Sending every store to memory costs the real programs
  1.25 times the cycles of write-back. A write buffer lowers that to 1.10, and
  merging stores to the same line to 1.00.
- **Details.** [ARCHITECTURE.md, section 6](docs/ARCHITECTURE.md#the-cache),
  [RESULTS.md, Phase 8](docs/RESULTS.md#phase-8-cache-policies).

![Replacement policies on real programs](docs/img/real_repl.svg)

*Data-cache misses under each replacement policy relative to LRU (dashed line at 1.0) in 4-way caches: the ratio of the mean miss rates of (a) 49 SPEC CPU benchmarks and (b) the 19 Embench programs. 32 B lines, trace-driven simulation. PLRU: tree pseudo-LRU; OPT: Belady's optimal policy, a lower bound for any policy. The vertical axis starts at 0.6.*

### Phase 9: a second cache level

- **Problem.** A first-level cache has to be small to answer in one cycle.
  With memory 50 cycles away, each of its misses is expensive.
- **Idea.** A larger, slower cache between the first level and memory,
  shared by the instruction and data caches. It can be inclusive (it holds
  every line the first level holds) or not.
- **Needs care.** Two caches share one, so an arbiter takes turns. An
  inclusive cache has to take a line away from the first level before
  replacing it.
- **Checked by.** A testbench for the three caches together, and two
  properties checked in every cycle: inclusion, and that neither
  first-level cache is kept waiting.
- **Result.** 0.53 of the cycles on the real programs (0.57 on the kernels).
  It works mainly as a second home for code: 69% of the misses it answers are
  for instructions. A load costs 1, 7 or 59 cycles depending on which level
  holds its data.
- **Inclusion** costs the real programs 2.5% on average and 15% at worst. The
  second level never sees the hits in the first, so it takes a line in
  constant use for an old one and removes it from both. The kernels, some of
  which do little else, lose 15% on average.
- **Details.** [ARCHITECTURE.md, section 6](docs/ARCHITECTURE.md#the-second-level),
  [RESULTS.md, Phase 9](docs/RESULTS.md#phase-9-a-second-cache-level).

![A second cache level on real programs](docs/img/real_l2.svg)

*Cycles with an 8 KiB second-level cache, not inclusive and inclusive, normalized to the same in-order machine without one, on the 19 programs of Embench 1.0; below 1.0 is faster. 1 KiB first-level caches, memory 50 cycles per line. gmean: geometric mean (labelled).*

### Phase 10: sweeping the cache's parameters

- **Problem.** Phases 8 and 9 compared a few machines at one chosen size.
  Some findings might be properties of that size.
- **Idea.** Move each parameter across its range. The cache model gives
  miss counts in milliseconds, including for the best possible replacement
  policy, which needs to know the future. The processor gives cycle counts
  on a grid of 43 machines.
- **Checked by.** In each of the 903 processor runs, the model must arrive
  at exactly the hardware's counts of misses, replacements and writes.
- **Result on the SPEC traces.** Larger caches and more ways both miss less on
  average. A third of a 1 KiB direct-mapped cache's misses come from lines
  competing for one place; two ways remove 58% of those and four 84%.
- **Result on the kernels.** They show how each rule can fail. More ways can
  mean more misses, which two to five of the SPEC benchmarks also do,
  depending on the size. A cache as large as the data can miss on every
  access. Random replacement beats LRU on average, an effect of two kernels
  that real programs do not repeat. The cost of inclusion disappears once
  the second level is 16 KiB.
- **Details.** [SWEEPS.md](docs/SWEEPS.md),
  [RESULTS.md, Phase 10](docs/RESULTS.md#phase-10-the-caches-parameters-swept).

![Miss rate against cache size on real programs](docs/img/real_size.svg)

*Data-cache miss rate against capacity and associativity on real programs: (a) the mean of 49 SPEC CPU2006 and CPU2017 benchmarks, the first 10 million instructions of one trace each; (b) the mean of the 19 Embench programs. LRU replacement, 32 B lines, trace-driven simulation. The vertical scales differ. DM: direct-mapped; FA: fully associative.*

![Three results that go against the rule of thumb](docs/img/anomalies.svg)

*Three results against the rule of thumb, as data-cache misses counted by the trace-driven cache model (which matched the RTL's counters in every run where the two were compared); bars from 0, values labelled. (a) ways_plus_one cycles over five lines (4,005 accesses) in a 1 KiB cache: more ways, more misses, until a set holds all five. (b) stride_walk reads one value every 64 bytes, 512 lines in all (7,680 accesses): a 16 KiB cache as large as the data still misses on every access unless fully associative. (c) ways_plus_one in 8 sets of 4 ways under each replacement policy: LRU is the worst choice. DM: direct-mapped; FA: fully associative (LRU); PLRU: tree pseudo-LRU; OPT: Belady's optimal policy.*

## Real programs

- **Problem.** Each kernel is written to show one effect, so an average over
  kernels says as much about the choice of kernels as about the processor.
- **Idea.** Take the headline numbers from programs written by others, and use
  the kernels to explain them. The 19 programs of Embench 1.0 are compiled for
  this processor and run on the same 28 machines, which gives cycles. The
  public ChampSim traces of 49 SPEC CPU2006 and CPU2017 benchmarks are
  replayed through caches of 1 to 64 KiB, which gives miss rates. All of them
  were used, whatever they showed.
- **Checked by.** The programs' own result checks and every check of the
  regression, in all 532 runs. The trace simulator must reproduce the cache
  model's counts on the kernels and the RTL's on the real programs.

![Where the cycles go on real programs](docs/img/real_cycles.svg)

*Where the cycles go on the 19 programs of Embench 1.0, sorted by the time spent waiting for instructions: in-order core, 1 KiB caches (2-way data cache), 2-bit branch predictor, next-line and stride prefetchers, memory 10 cycles per line. Finishing: an instruction completes; load-use: waiting one cycle for a loaded value. Rows can pass 100% slightly, since two causes can share a cycle. mean: arithmetic mean.*

This figure explains most of the results above:

- **The largest wait is for instructions,** 21% of the cycles. Real code runs to
  several KiB and the instruction cache holds one. That is why the
  instruction side of the caches, of the prefetchers and of the second level
  matters most.
- **Waits for data are only 7%.** That is why a second way, the replacement
  policy and one-wide out-of-order execution move the cycle count so little
  here, even where they clearly change the miss rate.
- **Mispredictions are another 7%.** The processor has no multiply or divide
  instruction, so these programs run software routines full of branches that
  are hard to predict.

| Step | Kernels | Real programs | Best | Worst |
| --- | ---: | ---: | ---: | ---: |
| Instruction and data caches | 5.99x | **6.77x** | 9.70x | 3.57x |
| Second way in the data cache | 1.09x | **1.02x** | 1.10x | 0.99x |
| Branch predictor | 1.19x | **1.14x** | 1.35x | 1.00x |
| Prefetchers | 1.19x | **1.05x** | 1.46x | 0.96x |
| Out-of-order, one wide | 1.03x | **0.99x** | 1.26x | 0.92x |
| Out-of-order, two wide | 1.24x | **1.25x** | 1.49x | 1.03x |
| All together | 11.80x | **10.16x** | 17.99x | 4.18x |

The full tables, program by program, are in
[REAL_PROGRAMS.md](docs/REAL_PROGRAMS.md).

## Gains and limits

The averages above say what a component is worth on real programs. The kernels
show the most it can give and where it gives nothing. Each component on the
kernel written to show what it is for:

![Where each component helped most](docs/img/gains.svg)

*Where each component helped most: speedup of the same machine with the component over without it, each on the kernel (in parentheses) written to show what it is for; the dashed line marks no change. 2-way vs a direct-mapped data cache; victim buffer: 4 entries beside a direct-mapped data cache; BP: 2-bit branch predictor vs none; PF: prefetcher vs none (stride vs next-line: the stride data prefetcher in place of next-line; I-prefetch: next-line prefetching of both caches); OoO: out-of-order vs in-order core; 2-wide vs one-wide out-of-order; LRU vs FIFO and random vs LRU replacement; WT + buffer: a 4-entry write buffer under write-through; no-alloc. + merging: write-back without write-allocate and with a merging buffer, vs write-back with allocation; L2: an 8 KiB second level vs none, memory 50 cycles per line; L2 + victim buffer: a data victim buffer added above that L2.*

The same components on kernels that do not reward them:

![Where a component did not help](docs/img/no_help.svg)

*Where a component did not help: cycles of the same machine with the component, normalized to without it, each on a kernel (in parentheses) written to show its limit; the dashed line at 1.0 marks no change and longer bars are slower. 2-wide vs one-wide out-of-order; 2-way vs a direct-mapped data cache; OoO: out-of-order vs in-order core; L2: an 8 KiB second level vs none, memory 50 cycles per line; 32-entry ROB: the out-of-order core with a 32-entry instead of a 16-entry ROB; next-line PF: next-line prefetching of both caches vs none; inclusive L2 vs no L2; LRU vs random and FIFO vs LRU replacement; WT, no buffer: write-through without a write buffer vs write-back; PF above L2: next-line and stride prefetchers added to the machine with an L2.*

## Quick start

Requirements: Python 3.10+ and [Icarus Verilog](https://bleyer.org/icarus/)
on the PATH.

```text
python tools/regress.py                     # the whole regression, about 25 minutes
python tools/regress.py rtl --core ss       # one core (inorder, ooo, ss)
python tools/regress.py rtl -c dm -k sort   # one configuration, one program
python tools/regress.py bench               # cycle counts for the kernels
python tools/regress.py sweep               # sweeps of the cache's parameters
python tools/real.py --help                 # real programs: what to download and run
python tools/mutation.py                    # plant bugs and check the tests catch them (see below)
python tools/rvsim.py sw/tests/fib.S        # run one program on the golden model
```

The mutation check takes about four and a half hours and edits the files in
`rtl/` in place while it runs. Commit your work before starting it, and run
`python tools/mutation.py --check` if it was interrupted.

## Explore and build on it

The project is open to anyone who wants to look inside, run experiments or
extend it.

- **Start small.** `python tools/regress.py rtl --core ss -c dm -k sort` builds
  the two-wide core, runs one program on it and compares every instruction
  with the golden model.
- **Change a parameter.** Each machine is one entry in `CONFIGS` in
  [`tools/regress.py`](tools/regress.py): cache sizes and ways, replacement and
  write policy, predictor, prefetchers, second level. Add an entry, then run
  it with `-c`.
- **Write a program.** Put an assembly file in [`sw/bench/`](sw/bench/) or
  [`sw/tests/`](sw/tests/); the regression picks it up.
- **Add a component.** Both cores have the same ports, and every block is a
  separate module ([`rtl/README.md`](rtl/README.md)). A new design does not
  need a new definition of correct: its commit trace has to match the golden
  model's.
- **Pick up an idea.**
  [HISTORY.md, section 6](docs/HISTORY.md#6-future-work) has worked-out plans for
  earlier misprediction recovery, store-to-load forwarding, overlapping
  misses and several coherent cores.

Questions, corrections and ideas are welcome: open an
[issue](https://github.com/IamSid44/Cache-22/issues) or write to me on
[LinkedIn](https://www.linkedin.com/in/siddarth-gottumukkula/).

## Layout

| Folder | Contents |
| --- | --- |
| [`rtl/`](rtl/) | The processor: both cores and everything they share |
| [`tb/`](tb/) | Testbenches and the memory model |
| [`tools/`](tools/) | Assembler, golden model, generators, regression, charts, and their unit tests |
| [`sw/`](sw/) | Directed test programs, benchmark kernels, and the start-up code for C programs |
| [`docs/`](docs/) | Architecture, verification, results, sweeps, real programs, development history |

## Documentation

- [Architecture](docs/ARCHITECTURE.md): how each block works, with
  diagrams from the whole machine down to one cache access.
- [Verification](docs/VERIFICATION.md): the golden model, the tests, and
  how every run is checked.
- [Results](docs/RESULTS.md): the measurements for each phase.
- [Sweeps](docs/SWEEPS.md): each cache parameter across its range.
- [Real programs](docs/REAL_PROGRAMS.md): the same machines on Embench, and
  SPEC CPU traces through the cache simulator.
- [Development history](docs/HISTORY.md): what each phase built and
  measured, and plans for what could follow.

## Limits

- Simulation only: no synthesis, timing or area.
- The kernels are small and hand-written, and the real programs are small
  enough for 64 KiB of memory. The SPEC traces give miss rates only. None of
  the numbers are comparable with published figures.
- The golden model and assembler were written for this project and have
  not been run against Spike or `riscv-tests`.
- Interrupts, virtual memory and the multiply/divide extension are out of
  scope.

## How this was built

Everything after the original course project was built with Claude Code as
an AI coding assistant. I set the direction and the rules: the instruction
set, the tools, one feature per phase, simulation only, which DDCA lectures
to follow, and where each component stops. I reviewed every step. The
assistant wrote much of the RTL, tools, tests and docs within
those rules. What made that trustworthy is the checking described in
[Phase 0](#phase-0-a-reference-to-check-against): a golden model that must
agree on every instruction, 1,000 random programs, and 198 planted bugs that
all had to be caught.

## References

The design follows Onur Mutlu's *Digital Design and Computer Architecture*
lectures (ETH Zurich, Spring 2025). Further references: Patterson and
Hennessy, *Computer Organization and Design, RISC-V Edition*; Harris and
Harris, *Digital Design and Computer Architecture, RISC-V Edition*.

## Licence

[MIT](LICENSE).
