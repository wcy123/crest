# usage: run.py SCENARIO N     (SCENARIO 0, 1 or 2, see gen.py)
# needs: CREST_BUILD_DIR (a CREST build), LLVM_INSTALL (for mlir-pdll), PDLBENCH (the built pdlbench), WORK (a scratch directory)
import subprocess, time, statistics, os, sys, re
HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ["WORK"]
env = dict(os.environ)
PDLL = os.environ["LLVM_INSTALL"] + "/bin/mlir-pdll"
CO = os.environ["CREST_BUILD_DIR"] + "/tools/crest-opt/crest-opt"
PDLBENCH = os.environ["PDLBENCH"]
def pdl(d):
    outs = []
    for _ in range(3):
        r = subprocess.run([PDLBENCH, d + "/p.mlir", d + "/in.mlir"], capture_output=True, text=True, timeout=300)
        m = dict(re.findall(r"(\w+)=([\d.]+)", r.stdout)); outs.append((float(m["freeze_ms"]), float(m["apply_ms"]), int(float(m["rewritten"]))))
    return statistics.median(o[0] for o in outs), statistics.median(o[1] for o in outs), outs[0][2]
def crest(d):
    ts = []
    for _ in range(3):
        t = time.perf_counter()
        r = subprocess.run([CO, "-allow-unregistered-dialect", "--crest-pass=passes=passes/bench", d + "/in.mlir"],
                           capture_output=True, text=True, timeout=600, env=dict(env, CREST_PATH=d + "/crest"))
        ts.append(time.perf_counter() - t)
        n = r.stdout.count("demo.done")
    return statistics.median(ts) * 1000, n
res = {}
scn, N = int(sys.argv[1]), int(sys.argv[2])
for M in (200, 2000, 8000):
    d = f"{WORK}/s{scn}_n{N}_m{M}"
    subprocess.run(["python3", HERE + "/gen.py", str(scn), str(N), str(M), d], check=True)
    subprocess.run([PDLL, d + "/p.pdll", "-x=mlir", "-o", d + "/p.mlir"], check=True, capture_output=True)
    f, a, n1 = pdl(d); c, n2 = crest(d)
    res[M] = (f, a, c)
    print(f"S{scn} N={N:4d} M={M:5d}  PDL freeze={f:8.1f}ms apply={a:8.1f}ms (rewrote {n1})   CREST total={c:9.1f}ms (rewrote {n2})", flush=True)
(f1, a1, c1), (f2, a2, c2) = res[2000], res[8000]
print(f"S{scn} N={N:4d}  per op:  PDL {1000*(a2-a1)/6000:7.2f} us   CREST {1000*(c2-c1)/6000:7.2f} us   (slope between M=2000 and M=8000)")
