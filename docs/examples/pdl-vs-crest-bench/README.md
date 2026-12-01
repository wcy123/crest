# PDL and CREST: many-pattern benchmark

Used by [pdl-vs-crest.md](../../pdl-vs-crest.md#8-scalability-measured). `gen.py` writes N patterns as PDLL and as a CREST library, plus an input
with M ops. `run.py` runs both and prints the times. `pdlbench.cpp` is the PDL host: it loads the PDL IR, freezes the pattern set and
calls `applyPatternsGreedily`.

```sh
cmake -S . -B build -DMLIR_DIR=<llvm install>/lib/cmake/mlir && cmake --build build
WORK=/tmp/bench PDLBENCH=$PWD/build/pdlbench LLVM_INSTALL=<llvm install> CREST_BUILD_DIR=<crest build> \
  python3 run.py <scenario> <N>
```

Scenario 0 is one pattern that never matches, 1 is N patterns on N different root ops, and 2 is N patterns on one root op told
apart by an attribute value (`gen.py` has the details).
