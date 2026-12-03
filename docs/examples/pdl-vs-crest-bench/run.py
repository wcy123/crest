# usage: run.py            run every case and print the two tables of docs/pdl-vs-crest.md
#        run.py SCENARIO N  run one case (SCENARIO 0, 1 or 2, see gen.py)
# environment: CREST_BUILD_DIR (a CREST build with CREST_EMBED_SCHEME_BOOT=ON, tools crest-opt and scheme-mlir),
#              LLVM_INSTALL (has bin/mlir-pdll), PDLBENCH (the built pdlbench), WORK (a scratch directory)
import subprocess, time, statistics, os, sys, re, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ["WORK"]
BUILD = os.environ["CREST_BUILD_DIR"]
PDLL = os.environ["LLVM_INSTALL"] + "/bin/mlir-pdll"
CREST_OPT = BUILD + "/tools/crest-opt/crest-opt"
SCHEME_MLIR = BUILD + "/tools/scheme-mlir/scheme-mlir"
PDLBENCH = os.environ["PDLBENCH"]
RUNS = 5
SIZES = (200, 2000, 20000)


def require_boot_mode():
    with open(BUILD + "/CMakeCache.txt") as f:
        if "CREST_EMBED_SCHEME_BOOT:BOOL=ON" not in f.read():
            raise SystemExit(f"{BUILD} is not a boot-mode build: configure it with -DCREST_EMBED_SCHEME_BOOT=ON")


def run_pdl(d, want):
    freeze, apply = [], []
    for _ in range(RUNS):
        r = subprocess.run([PDLBENCH, d + "/p.mlir", d + "/in.mlir"], capture_output=True, text=True, check=True)
        v = dict(re.findall(r"(\w+)=([\d.]+)", r.stdout))
        if int(float(v["rewritten"])) != want:
            raise SystemExit(f"PDL rewrote {v['rewritten']} ops, expected {want}, in {d}")
        freeze.append(float(v["freeze_ms"])); apply.append(float(v["apply_ms"]))
    return statistics.median(freeze), statistics.median(apply)


def precompile(lib, cache):
    """Compiles the library once into `cache`, the way a deployment would (Chez compile-imported-libraries)."""
    script = WORK + "/precompile.ss"
    with open(script, "w") as f:
        f.write("(compile-imported-libraries #t)\n(eval '(import (passes bench)))\n")
    subprocess.run([SCHEME_MLIR, script], check=True, capture_output=True,
                   env=dict(os.environ, CREST_PATH=lib, CREST_SCHEME_BINARY_DIR=cache))


def run_crest(inp, lib, cache, want):
    """Median wall time of the whole crest-opt process, in ms. `cache` is the directory of compiled libraries."""
    times = []
    for _ in range(RUNS):
        env = dict(os.environ, CREST_PATH=lib, CREST_SCHEME_BINARY_DIR=cache)
        t = time.perf_counter()
        r = subprocess.run([CREST_OPT, "-allow-unregistered-dialect", "--crest-pass=passes=passes/bench", inp],
                           capture_output=True, text=True, check=True, env=env)
        times.append((time.perf_counter() - t) * 1000)
        if r.stdout.count("demo.done") != want:
            raise SystemExit(f"CREST rewrote {r.stdout.count('demo.done')} ops, expected {want}, in {inp}")
    return statistics.median(times)


def case(scenario, n):
    """Returns a dict: PDL freeze (ms), CREST from source and precompiled whole-process time at M=200 (ms),
    and the per-op slope of PDL and of CREST (precompiled library), in microseconds."""
    dirs = {}
    for m in SIZES:
        d = f"{WORK}/s{scenario}_n{n}_m{m}"
        subprocess.run(["python3", HERE + "/gen.py", str(scenario), str(n), str(m), d], check=True)
        subprocess.run([PDLL, d + "/p.pdll", "-x=mlir", "-o", d + "/p.mlir"], check=True, capture_output=True)
        dirs[m] = d
    lib = dirs[SIZES[0]] + "/crest"   # the library does not depend on M
    cache = tempfile.mkdtemp(dir=WORK)
    precompile(lib, cache)
    empty = tempfile.mkdtemp(dir=WORK)
    res = {}
    for m in SIZES:
        want = m if scenario else 0   # scenario 0 never matches
        freeze, apply = run_pdl(dirs[m], want)
        cached = run_crest(dirs[m] + "/in.mlir", lib, cache, want)
        res[m] = (freeze, apply, cached)
        print(f"  scenario {scenario} N={n:3d} M={m:5d}: PDL freeze {freeze:6.1f} ms, apply {apply:6.1f} ms;"
              f" CREST precompiled {cached:8.1f} ms", flush=True)
    source = run_crest(dirs[SIZES[0]] + "/in.mlir", lib, empty, SIZES[0] if scenario else 0)
    lo, hi = SIZES[1], SIZES[2]
    per_op = lambda i: 1000 * (res[hi][i] - res[lo][i]) / (hi - lo)
    return {"freeze": res[SIZES[0]][0], "source": source, "cached": res[SIZES[0]][2],
            "pdl_op": per_op(1), "crest_op": per_op(2)}


def main():
    require_boot_mode()
    if len(sys.argv) == 3:
        c = case(int(sys.argv[1]), int(sys.argv[2]))
        print(f"M=200: PDL freeze {c['freeze']:.1f} ms, CREST from source {c['source']:.0f} ms, CREST precompiled {c['cached']:.0f} ms;"
              f" per op: PDL {c['pdl_op']:.2f} us, CREST {c['crest_op']:.2f} us")
        return
    base = case(0, 10)
    s1 = {n: case(1, n) for n in (10, 100, 400)}
    s2 = {n: case(2, n) for n in (10, 100, 400)}
    print(f"\nTime to match and rewrite one op, in microseconds (slope between M = {SIZES[1]} and M = {SIZES[2]})\n")
    print("| | N | PDL | CREST |\n|---|---|---|---|")
    for name, s in (("Scenario 1 (different root ops)", s1), ("Scenario 2 (one root op)", s2)):
        for i, n in enumerate(s):
            print(f"| {name if i == 0 else ''} | {n} | {s[n]['pdl_op']:.1f} | {s[n]['crest_op']:.1f} |")
    print(f"\nOne-time cost before the first op, in milliseconds (scenario 1, M = {SIZES[0]})\n")
    print("| N | PDL: freeze | CREST: from source | CREST: precompiled |\n|---|---|---|---|")
    print(f"| 1 pattern that never matches | {base['freeze']:.1f} | {base['source']:.0f} | {base['cached']:.0f} |")
    for n, c in s1.items():
        print(f"| {n} | {c['freeze']:.1f} | {c['source']:.0f} | {c['cached']:.0f} |")


main()
