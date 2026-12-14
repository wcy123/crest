# usage: gen.py SCENARIO N M OUTDIR
# SCENARIO 1: N patterns on N different root ops;
# 2: N patterns on one root op, told apart by an attribute value. M ops in the input, spread over the N patterns.
import sys, os
scn, N, M, out = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
os.makedirs(out + "/crest/passes", exist_ok=True)
pdll, sls, roots = [], [], []
for i in range(N):
    if scn == 1:     # N patterns, N different root ops
        pdll.append(f"Pattern P{i} => replace op<demo.op{i}> -> (t: Type) with op<demo.done> -> (t);")
        sls.append(f"""  (define-rewrite-pattern (P{i} op rewriter)
    :if-match %out = demo.op{i} ()
    :then-let ([!t (mlir::Value::getType %out)])
    :rewrite %out :with r = demo.done () -> !t)""")
        roots.append(f'("demo.op{i}" P{i} 1)')
    else:            # N patterns, one root op, told apart by an attribute value
        pdll.append(f'Pattern P{i} => replace op<demo.root> {{k = attr<"{i} : i64">}} -> (t: Type) with op<demo.done> -> (t);')
        sls.append(f"""  (define-rewrite-pattern (P{i} op rewriter)
    :if-match %out = demo.root ()
      :where (num= {i} (mlir::IntegerAttr::getValue (:attr "k")))
    :then-let ([!t (mlir::Value::getType %out)])
    :rewrite %out :with r = demo.done () -> !t)""")
        roots.append(f'("demo.root" P{i} 1)')
open(out + "/p.pdll", "w").write("\n".join(pdll) + "\n")
open(out + "/crest/passes/bench.sls", "w").write(f"""#!r6rs
(library (passes bench)
  (export pass-entry-point)
  (import (except (rnrs) =) (rename (only (rnrs) =) (= num=)) (crest)
          (only (mlir IR Value) mlir::Value::getType)
          (only (mlir IR Operation) mlir::Operation::getContext)
          (only (mlir IR BuiltinAttributes) mlir::IntegerAttr::getValue)
          (only (mlir IR MLIRContext) with-current-MLIRContext)
          (only (chezscheme) current-time time-second time-nanosecond))
{chr(10).join(sls)}
  (define (cpu-ms)
    (let ([t (current-time 'time-process)])
      (+ (* 1000.0 (time-second t)) (/ (time-nanosecond t) 1e6))))
  ;; the CPU time of apply-patterns (it creates the pattern set and calls applyPatternsGreedily), printed on the error port
  (define-pass-entry-point (module-op)
    (let ([ctx (mlir::Operation::getContext module-op)])
      (with-current-MLIRContext ctx
        (let ([start (cpu-ms)])
          (apply-patterns module-op ctx :patterns ({" ".join(roots)}))
          (let ([port (current-error-port)])
            (display "apply_ms=" port)
            (display (- (cpu-ms) start) port)
            (newline port)
            (flush-output-port port)))))))
""")
# a library that only creates the pattern set, for the creation time (no pass, nothing is applied)
open(out + "/crest/passes/create.sls", "w").write(f"""#!r6rs
(library (passes create)
  (export create-patterns)
  (import (except (rnrs) =) (rename (only (rnrs) =) (= num=)) (crest)
          (only (mlir IR Value) mlir::Value::getType)
          (only (mlir IR BuiltinAttributes) mlir::IntegerAttr::getValue)
          (only (mlir IR PatternMatch) with-RewritePatternSet))
{chr(10).join(sls)}
  (define (create-patterns ctx)
    (with-RewritePatternSet set (ctx :rewrite-patterns ({" ".join(roots)})) #t)))
""")
# the same patterns as a library for the boot image: it creates its own context, and returns the CPU time of the creation
os.makedirs(out + "/embedded/passes", exist_ok=True)
open(out + "/embedded/passes/create.sls", "w").write(f"""#!r6rs
(library (passes create)
  (export create-patterns-ms)
  (import (except (rnrs) =) (rename (only (rnrs) =) (= num=)) (crest)
          (only (mlir IR Value) mlir::Value::getType)
          (only (mlir IR BuiltinAttributes) mlir::IntegerAttr::getValue)
          (only (mlir IR PatternMatch) with-RewritePatternSet)
          (only (mlir IR DialectRegistry) with-DialectRegistry with-MLIRContext)
          (only (mlir IR MLIRContext) with-current-MLIRContext)
          (only (crest support with) with*)
          (only (chezscheme) current-time time-second time-nanosecond))
{chr(10).join(sls)}
  (define (cpu-ms)
    (let ([t (current-time 'time-process)])
      (+ (* 1000.0 (time-second t)) (/ (time-nanosecond t) 1e6))))
  (define (create-patterns-ms)
    (with* ((with-DialectRegistry registry ())
            (with-MLIRContext ctx (registry)))
      (with-current-MLIRContext ctx
        (let ([start (cpu-ms)])
          (with-RewritePatternSet set (ctx :rewrite-patterns ({" ".join(roots)})) #t)
          (- (cpu-ms) start))))))
""")
ops = []
for i in range(M):
    k = i % N
    ops.append(f'  %v{i} = "demo.op{k}"() : () -> i32' if scn == 1 else f'  %v{i} = "demo.root"() {{k = {k} : i64}} : () -> i32')
open(out + "/in.mlir", "w").write("func.func @f() {\n" + "\n".join(ops) + "\n  return\n}\n")
