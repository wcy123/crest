// pdlbench <pdl-ir-file> <input.mlir>: apply the PDL patterns of the file with
// the greedy driver, print timings.
#include "mlir/Dialect/Func/IR/FuncOps.h"
#include "mlir/Dialect/PDL/IR/PDL.h"
#include "mlir/Dialect/PDLInterp/IR/PDLInterp.h"
#include "mlir/IR/BuiltinOps.h"
#include "mlir/IR/MLIRContext.h"
#include "mlir/IR/PatternMatch.h"
#include "mlir/Parser/Parser.h"
#include "mlir/Transforms/GreedyPatternRewriteDriver.h"
#include <chrono>
#include <cstdio>
using namespace mlir;
using Clock = std::chrono::steady_clock;
static double ms(Clock::time_point a, Clock::time_point b) {
  return std::chrono::duration<double, std::milli>(b - a).count();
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
  auto t0 = Clock::now();
  OwningOpRef<ModuleOp> pdlModule = parseSourceFile<ModuleOp>(argv[1], &ctx);
  OwningOpRef<ModuleOp> input = parseSourceFile<ModuleOp>(argv[2], &ctx);
  if (!pdlModule || !input) {
    return 3;
  }
  auto t1 = Clock::now();
  RewritePatternSet patterns(&ctx);
  patterns.add(PDLPatternModule(std::move(pdlModule)));
  FrozenRewritePatternSet frozen(std::move(patterns));
  auto t2 = Clock::now();
  (void)applyPatternsGreedily(*input, frozen);
  auto t3 = Clock::now();
  unsigned done = 0;
  input->walk([&](Operation* op) {
    if (op->getName().getStringRef() == "demo.done") {
      ++done;
    }
  });
  std::printf("parse_ms=%.1f freeze_ms=%.1f apply_ms=%.1f rewritten=%u\n",
              ms(t0, t1), ms(t1, t2), ms(t2, t3), done);
  return 0;
}
