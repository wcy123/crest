# PDL and CREST: many-pattern benchmark

Produces the two tables of [pdl-vs-crest.md](../../pdl-vs-crest.md#8-performance-with-many-patterns-measured).

## Requirements

- An LLVM 23 install with MLIR: `$LLVM_INSTALL/lib/cmake/mlir` and `$LLVM_INSTALL/bin/mlir-pdll`.
- A CREST build against the same LLVM in boot mode (`-DCREST_EMBED_SCHEME_BOOT=ON`), with `tools/crest-opt/crest-opt` and
  `tools/scheme-mlir/scheme-mlir` in `$CREST_BUILD_DIR`. The scripts refuse any other build.
- CMake, a C++17 compiler and Python 3.

## Run

```sh
LLVM_INSTALL=<llvm install> CREST_BUILD_DIR=<crest build> ./reproduce.sh
```

`reproduce.sh` builds the PDL host program in `$WORK` (a temporary directory unless `WORK` is set), runs all cases, and prints the
two tables as Markdown. It took 2.7 minutes on the reference machine. It stops with an error if either system rewrites a number of ops other than
the expected one.

## What is run

The scenarios, with the files generated for N = 3 and their results, are explained in sections 8.2 to 8.4 of
[the note](../../pdl-vs-crest.md#8-performance-with-many-patterns-measured).

| Scenario | Patterns | Root ops |
|---|---|---|
| 0 | none (the cost of the process) | none |
| 1 | N | N different ops, one pattern each |
| 2 | N | one op, told apart by an attribute value `k = 0 ... N-1` |

Each case runs with M = 0, 2000 and 20000 ops in the input, 5 times each, and uses the median. All times are CPU time of the process
(user plus system), not wall time, so that other work on the machine does not matter.

The note calls the two programs the PDL host and the CREST host. The PDL host is `pdlbench`. The CREST host is `crest-opt` of the
boot-mode build; it starts its Scheme interpreter only when a pass runs (without a pass it takes about 6 ms of CPU time), which is why
scenario 0 costs 103 ms.

- **PDL:** `gen.py` writes the patterns as PDLL; `mlir-pdll -x=mlir` compiles them to PDL IR; `pdlbench` (built from
  `pdlbench.cpp`) loads the PDL IR and the input, converts the pattern set and calls `applyPatternsGreedily`. It reports the time of
  the apply, and `run.py` takes the CPU time of the whole process.
- **CREST:** `gen.py` writes the same patterns as a CREST library; `crest-opt` runs a pass that applies them. The time is the whole
  process. The library is compiled once into a cache directory (`compile-imported-libraries` in a `scheme-mlir` script) and
  `crest-opt` reads it through `CREST_SCHEME_BINARY_DIR`; without that, `crest-opt` expands and compiles the library from source at
  every run.
- **Per op** is the slope of the time between M = 2000 and M = 20000 (CREST with the precompiled library), so loading it adds no
  noise.
- **Creation time** of the N patterns is the whole-process time on the input with no op (M = 0), minus the same for scenario 0. Each
  program pays its own process start, and CREST the start of the Scheme interpreter, in scenario 0, so the difference is the time to
  create the N patterns, which are never applied. CREST is given from source and precompiled.

`python3 run.py SCENARIO N` runs one case (with the same environment variables as `reproduce.sh` sets: `WORK`, `LLVM_INSTALL`,
`CREST_BUILD_DIR`, `PDLBENCH`).

## Reference run

The numbers in the note come from LLVM 23.1.5 (release build), a boot-mode CREST build (RelWithDebInfo), Linux 5.15, AMD EPYC, 64 cores. Times on another machine differ; the
growth with N is what to compare.
