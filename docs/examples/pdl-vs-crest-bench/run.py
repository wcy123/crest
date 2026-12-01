# usage: run.py            run every case and print the two tables of docs/pdl-vs-crest.md
#        run.py SCENARIO N  run one case (SCENARIO 0, 1 or 2, see gen.py)
# environment: CREST_BUILD_DIR (a CREST build with crest-opt), LLVM_INSTALL (has bin/mlir-pdll),
#              PDLBENCH (the built pdlbench), WORK (a scratch directory)
import subprocess, time, statistics, os, sys, re

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ["WORK"]
PDLL = os.environ["LLVM_INSTALL"] + "/bin/mlir-pdll"
CREST_OPT = os.environ["CREST_BUILD_DIR"] + "/tools/crest-opt/crest-opt"
PDLBENCH = os.environ["PDLBENCH"]
RUNS = 5
SIZES = (200, 2000, 20000)


def run_pdl(d, m):
    freeze, apply = [], []
    for _ in range(RUNS):
        r = subprocess.run([PDLBENCH, d + "/p.mlir", d + "/in.mlir"], capture_output=True, text=True, check=True)
        v = dict(re.findall(r"(\w+)=([\d.]+)", r.stdout))
        if int(float(v["rewritten"])) != m:
            raise SystemExit(f"PDL rewrote {v['rewritten']} ops, expected {m}, in {d}")
        freeze.append(float(v["freeze_ms"])); apply.append(float(v["apply_ms"]))
    return statistics.median(freeze), statistics.median(apply)


def run_crest(d, m):
    times = []
    for _ in range(RUNS):
        env = dict(os.environ, CREST_PATH=d + "/crest")
        t = time.perf_counter()
        r = subprocess.run([CREST_OPT, "-allow-unregistered-dialect", "--crest-pass=passes=passes/bench", d + "/in.mlir"],
                           capture_output=True, text=True, check=True, env=env)
        times.append((time.perf_counter() - t) * 1000)
        if r.stdout.count("demo.done") != m:
            raise SystemExit(f"CREST rewrote {r.stdout.count('demo.done')} ops, expected {m}, in {d}")
    return statistics.median(times)


def case(scenario, n):
    """Returns (pdl freeze ms, crest total ms) at M=200 and (pdl, crest) microseconds per op."""
    res = {}
    for m in SIZES:
        d = f"{WORK}/s{scenario}_n{n}_m{m}"
        subprocess.run(["python3", HERE + "/gen.py", str(scenario), str(n), str(m), d], check=True)
        subprocess.run([PDLL, d + "/p.pdll", "-x=mlir", "-o", d + "/p.mlir"], check=True, capture_output=True)
        want = m if scenario else 0   # scenario 0 never matches
        freeze, apply = run_pdl(d, want)
        res[m] = (freeze, apply, run_crest(d, want))
        print(f"  scenario {scenario} N={n:3d} M={m:5d}: PDL freeze {freeze:6.1f} ms, apply {apply:6.1f} ms;"
              f" CREST total {res[m][2]:8.1f} ms", flush=True)
    per_op = lambda i: 1000 * (res[20000][i] - res[2000][i]) / (20000 - 2000)
    return res[200][0], res[200][2], per_op(1), per_op(2)


def main():
    if len(sys.argv) == 3:
        f, c, p, q = case(int(sys.argv[1]), int(sys.argv[2]))
        print(f"PDL freeze {f:.1f} ms, CREST total {c:.1f} ms (M=200); per op: PDL {p:.2f} us, CREST {q:.2f} us")
        return
    base = case(0, 10)
    s1 = {n: case(1, n) for n in (10, 100, 400)}
    s2 = {n: case(2, n) for n in (10, 100, 400)}
    print("\nTime to match and rewrite one op, in microseconds (slope between M = 2000 and M = 20000)\n")
    print("| | N | PDL | CREST |\n|---|---|---|---|")
    for name, s in (("Scenario 1 (different root ops)", s1), ("Scenario 2 (one root op)", s2)):
        for i, n in enumerate(s):
            print(f"| {name if i == 0 else ''} | {n} | {s[n][2]:.1f} | {s[n][3]:.1f} |")
    print("\nOne-time cost before the first op, in milliseconds (scenario 1, M = 200)\n")
    print("| N | PDL: freeze | CREST: whole process |\n|---|---|---|")
    print(f"| 1 pattern that never matches | {base[0]:.1f} | {base[1]:.0f} |")
    for n in s1:
        print(f"| {n} | {s1[n][0]:.1f} | {s1[n][1]:.0f} |")


main()
