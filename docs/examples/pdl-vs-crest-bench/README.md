# PDL and CREST: many-pattern benchmark

Produces the two tables of [pdl-vs-crest.md](../../pdl-vs-crest.md#8-performance-with-many-patterns-measured).

## Requirements

- An LLVM 23 install with MLIR: `$LLVM_INSTALL/lib/cmake/mlir` and `$LLVM_INSTALL/bin/mlir-pdll`.
- A CREST build against the same LLVM, with `$CREST_BUILD_DIR/tools/crest-opt/crest-opt`.
- CMake, a C++17 compiler and Python 3.

## Run

```sh
LLVM_INSTALL=<llvm install> CREST_BUILD_DIR=<crest build> ./reproduce.sh
```

`reproduce.sh` builds the PDL host program in `$WORK` (a temporary directory unless `WORK` is set), runs all cases, and prints the
two tables as Markdown. It took 4.4 minutes on the reference machine. It stops with an error if either system rewrites a number of ops other than
the expected one.

## What is run

| Scenario | Patterns | Root ops |
|---|---|---|
| 0 | 1 pattern that never matches | none occurs |
| 1 | N | N different ops, one pattern each |
| 2 | N | one op, told apart by an attribute value `k = 0 ... N-1` |

Each case runs with M = 200, 2000 and 20000 ops in the input, 5 times each, and uses the median.

- **PDL:** `gen.py` writes the patterns as PDLL; `mlir-pdll -x=mlir` compiles them to PDL IR; `pdlbench` (built from
  `pdlbench.cpp`) loads the PDL IR and the input, freezes the pattern set and calls `applyPatternsGreedily`. It reports the freeze
  time and the apply time.
- **CREST:** `gen.py` writes the same patterns as a CREST library; `crest-opt` runs a pass that applies them. The time is the whole
  process, including the start of Scheme and the load of the library.
- **Per op** is the slope of the time between M = 2000 and M = 20000, so one-time costs drop out.
- **One-time cost** is the PDL freeze time and the CREST whole-process time at M = 200.

`python3 run.py SCENARIO N` runs one case (with the same environment variables as `reproduce.sh` sets: `WORK`, `LLVM_INSTALL`,
`CREST_BUILD_DIR`, `PDLBENCH`).

## Reference run

The numbers in the note come from LLVM 23.1.5 (release build), Linux 5.15, AMD EPYC, 64 cores. Times on another machine differ; the
growth with N is what to compare.
