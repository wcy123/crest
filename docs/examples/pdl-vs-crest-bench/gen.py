# usage: gen.py SCENARIO N M OUTDIR
# SCENARIO 0: one pattern whose op never occurs (the base cost); 1: N patterns on N different root ops;
# 2: N patterns on one root op, told apart by an attribute value. M ops in the input, spread over the N patterns.
import sys, os
scn, N, M, out = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
os.makedirs(out + "/crest/passes", exist_ok=True)
pdll, sls, roots = [], [], []
for i in range(N if scn else 1):
    if scn == 0:
        pdll.append("Pattern P0 => replace op<demo.never> -> (t: Type) with op<demo.done> -> (t);")
        sls.append("""  (define-rewrite-pattern (P0 op rewriter)
    :if-match %out = demo.never ()
    :then-let ([!t (mlir::Value::getType %out)])
    :rewrite %out :with r = demo.done () -> !t)""")
        roots.append('("demo.never" P0 1)')
    elif scn == 1:     # N patterns, N different root ops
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
          (only (mlir IR MLIRContext) with-current-MLIRContext))
{chr(10).join(sls)}
  (define-pass-entry-point (module-op)
    (let ([ctx (mlir::Operation::getContext module-op)])
      (with-current-MLIRContext ctx
        (apply-patterns module-op ctx :patterns ({" ".join(roots)}))))))
""")
ops = []
for i in range(M):
    k = i % N
    ops.append(f'  %v{i} = "demo.op{k}"() : () -> i32' if scn in (0, 1) else f'  %v{i} = "demo.root"() {{k = {k} : i64}} : () -> i32')
open(out + "/in.mlir", "w").write("func.func @f() {\n" + "\n".join(ops) + "\n  return\n}\n")
