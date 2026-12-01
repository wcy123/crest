#!/bin/sh
# Builds the PDL host and runs every case of the benchmark. Prints the two tables of docs/pdl-vs-crest.md.
# usage: LLVM_INSTALL=<llvm install> CREST_BUILD_DIR=<crest build> [WORK=<scratch dir>] ./reproduce.sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
: "${LLVM_INSTALL:?set LLVM_INSTALL to an LLVM install with MLIR and bin/mlir-pdll}"
: "${CREST_BUILD_DIR:?set CREST_BUILD_DIR to a CREST build that has tools/crest-opt/crest-opt}"
WORK=${WORK:-$(mktemp -d)}
[ -x "$LLVM_INSTALL/bin/mlir-pdll" ] || { echo "no $LLVM_INSTALL/bin/mlir-pdll" >&2; exit 1; }
[ -x "$CREST_BUILD_DIR/tools/crest-opt/crest-opt" ] || { echo "no crest-opt in $CREST_BUILD_DIR" >&2; exit 1; }
mkdir -p "$WORK"
cmake -S "$here" -B "$WORK/pdlbench-build" -DMLIR_DIR="$LLVM_INSTALL/lib/cmake/mlir" > "$WORK/cmake.log" 2>&1
cmake --build "$WORK/pdlbench-build" > "$WORK/build.log" 2>&1
export WORK LLVM_INSTALL CREST_BUILD_DIR PDLBENCH="$WORK/pdlbench-build/pdlbench"
python3 "$here/run.py"
