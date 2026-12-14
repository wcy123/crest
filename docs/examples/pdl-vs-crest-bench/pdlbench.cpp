// pdlbench <pdl-ir-file> <input.mlir>: apply the PDL patterns of the file with
// the greedy driver, print timings in milliseconds of CPU time of the process.
#include "mlir/Dialect/Func/IR/FuncOps.h"
#include "mlir/Dialect/PDL/IR/PDL.h"
#include "mlir/Dialect/PDLInterp/IR/PDLInterp.h"
#include "mlir/IR/BuiltinOps.h"
#include "mlir/IR/MLIRContext.h"
#include "mlir/IR/PatternMatch.h"
#include "mlir/Parser/Parser.h"
#include "mlir/Transforms/GreedyPatternRewriteDriver.h"
#include <cstdio>
#include <ctime>
using namespace mlir;
static double nowMs() {
  timespec ts;
  clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &ts);
  return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}
int main(int argc, char** argv) {
  if (argc < 3) {
    return 2;
  }
  DialectRegistry registry;
  registry.insert<pdl::PDLDialect, pdl_interp::PDLInterpDialect,
                  func::FuncDialect>();
  MLIRContext ctx(registry);
  ctx.allowUnregisteredDialects();
  ctx.loadAllAvailableDialects();
  double t0 = nowMs();
  OwningOpRef<ModuleOp> pdlModule = parseSourceFile<ModuleOp>(argv[1], &ctx);
  OwningOpRef<ModuleOp> input = parseSourceFile<ModuleOp>(argv[2], &ctx);
  if (!pdlModule || !input) {
    return 3;
  }
  double t1 = nowMs();
  RewritePatternSet patterns(&ctx);
  patterns.add(PDLPatternModule(std::move(pdlModule)));
  FrozenRewritePatternSet frozen(std::move(patterns));
  double t2 = nowMs();
  (void)applyPatternsGreedily(*input, frozen);
  double t3 = nowMs();
  unsigned done = 0;
  input->walk([&](Operation* op) {
    if (op->getName().getStringRef() == "demo.done") {
      ++done;
    }
  });
  std::printf("parse_ms=%.1f freeze_ms=%.1f apply_ms=%.1f rewritten=%u\n",
              t1 - t0, t2 - t1, t3 - t2, done);
  return 0;
}
