# PDL and CREST: many-pattern benchmark

Produces the tables of [pdl-vs-crest.md](../../pdl-vs-crest.md#8-performance-with-many-patterns-measured).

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
two tables as Markdown. It took 4.6 minutes on the reference machine. It stops with an error if either system rewrites a number of ops other than
the expected one.

## What is run

The scenarios, with the files generated for N = 3 and their results, are explained in sections 8.1 to 8.3 of
[the note](../../pdl-vs-crest.md#8-performance-with-many-patterns-measured).

| Scenario | Patterns | Root ops |
|---|---|---|
| 0 | N, created and not applied (the patterns of scenario 1) | none |
| 1 | N | N different ops, one pattern each |
| 2 | N | one op, told apart by an attribute value `k = 0 ... N-1` |

All times are CPU time of the process (user plus system), not wall time, so that other work on the machine does not matter. Each
measurement is the median of 5 runs.

**Creation time** of the N patterns (scenario 0):

- **PDL:** `pdlbench` (built from `pdlbench.cpp`) prints `create_ms`, measured inside the program: the parse of the PDL IR text of
  the patterns plus the registration and the conversion to bytecode. The parse of the input is not in it.
- **CREST from source** (`create.ss`): runs in `scheme-mlir` and prints `create_ms`, measured inside the program: the load of the
  library `(passes create)` (macro expansion and compilation) plus the creation of the pattern set, with an empty cache directory.
  `expand.ss` times the macro expansion of the 400-pattern library alone.
- **CREST from the boot file** (`embedded.py`): the pattern library is compiled into the boot image of the executable. For each N the
  script rebuilds the boot image of `$CREST_BUILD_DIR` with the library embedded (`CREST_BOOT_SOURCE_DIRS` and `CREST_BOOT_ROOTS`)
  and measures the creation of the pattern set inside the program (`embedded.ss`), which is the creation time. For information it
  also measures how much the embedded patterns add to the CPU time of the process start (an empty script), against the build
  without the library; that is the loading of the boot file, not creation. The measured executable reads no `.sls` file: the script moves the source away and
  `CREST_PATH` is empty. It restores the build at the end, and it refuses a build that already has
  `CREST_BOOT_ROOTS`. `SKIP_EMBEDDED=1 ./reproduce.sh` skips this step and leaves the build alone.

**Per-op time** (scenarios 1 and 2) is the slope of the time between M = 2000 and M = 20000 ops:

- **PDL:** `pdlbench` prints `apply_ms`, measured around `applyPatternsGreedily`. `gen.py` writes the patterns as PDLL and
  `mlir-pdll -x=mlir` compiles them to PDL IR.
- **CREST:** the pass of `(passes bench)`, run by `crest-opt`, times its own `apply-patterns` call with the CPU clock of the process and
  prints `apply_ms` on the error port. `apply-patterns` creates the pattern set and calls `applyPatternsGreedily`, the same call as the
  PDL host; the creation does not depend on M, so it drops out of the slope. The parsing, verifying and printing of the module are
  not in the time. The library is compiled once beforehand only to keep the runs short.

`crest-opt` starts the Scheme interpreter only when a pass runs; without a pass it takes about 6 ms of CPU time.

`python3 run.py SCENARIO N` runs one case (with the same environment variables as `reproduce.sh` sets: `WORK`, `LLVM_INSTALL`,
`CREST_BUILD_DIR`, `PDLBENCH`).

## Reference run

The numbers in the note come from LLVM 23.1.5 (release build), a boot-mode CREST build (RelWithDebInfo), Linux 5.15, AMD EPYC, 64 cores. Times on another machine differ; the
growth with N is what to compare.
