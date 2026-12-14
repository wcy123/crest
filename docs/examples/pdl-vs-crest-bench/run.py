# usage: run.py            run every case and print the tables of docs/pdl-vs-crest.md
#        run.py SCENARIO N  run one case (SCENARIO 1 or 2, see gen.py)
# environment: CREST_BUILD_DIR (a CREST build with CREST_EMBED_SCHEME_BOOT=ON, tools crest-opt and scheme-mlir),
#              LLVM_INSTALL (has bin/mlir-pdll), PDLBENCH (the built pdlbench), WORK (a scratch directory)
# All times are CPU time of the process (user plus system), not wall time, because the machine may be loaded by other work.
import subprocess, resource, statistics, os, sys, re, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.environ["WORK"]
BUILD = os.environ["CREST_BUILD_DIR"]
PDLL = os.environ["LLVM_INSTALL"] + "/bin/mlir-pdll"
CREST_OPT = BUILD + "/tools/crest-opt/crest-opt"
SCHEME_MLIR = BUILD + "/tools/scheme-mlir/scheme-mlir"
PDLBENCH = os.environ["PDLBENCH"]
RUNS = 5
SIZES = (2000, 20000)   # the inputs of the per-op time; the creation time needs no input op


def cpu_run(cmd, env=None):
    """Runs a command; returns the CPU time it used (user plus system, in ms) and its output."""
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    r = subprocess.run(cmd, capture_output=True, text=True, check=True, env=env)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return ((after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)) * 1000, r


with open(BUILD + "/CMakeCache.txt") as f:
    CACHE = f.read()
if "CREST_EMBED_SCHEME_BOOT:BOOL=ON" not in CACHE:
    raise SystemExit(f"{BUILD} is not a boot-mode build: configure it with -DCREST_EMBED_SCHEME_BOOT=ON")
SCHEME_DIR = re.search(r"^CREST_SCHEME_DIR:PATH=(.*)$", CACHE, re.M).group(1)   # the libraries that the boot image does not hold


def pdl(d, want):
    """Returns the median creation time and apply time of the PDL host, in ms (both measured inside the host)."""
    create, apply = [], []
    for _ in range(RUNS):
        _, r = cpu_run([PDLBENCH, d + "/p.mlir", d + "/in.mlir"])
        v = dict(re.findall(r"(\w+)=([\d.]+)", r.stdout))
        if int(float(v["rewritten"])) != want:
            raise SystemExit(f"PDL rewrote {v['rewritten']} ops, expected {want}, in {d}")
        create.append(float(v["create_ms"])); apply.append(float(v["apply_ms"]))
    return statistics.median(create), statistics.median(apply)


def precompile(lib, cache):
    """Compiles the pattern library once into `cache` (Chez compile-imported-libraries), for the per-op runs."""
    script = WORK + "/precompile.ss"
    with open(script, "w") as f:
        f.write("(compile-imported-libraries #t)\n(eval '(import (passes bench)))\n")
    subprocess.run([SCHEME_MLIR, script], check=True, capture_output=True,
                   env=dict(os.environ, CREST_PATH=lib, CREST_SCHEME_BINARY_DIR=cache))


def crest_create(lib, cache):
    """Median creation time of the CREST patterns, in ms, measured inside one Scheme process (see create.ss)."""
    times = []
    for _ in range(RUNS):
        env = dict(os.environ, CREST_PATH=lib + ":" + SCHEME_DIR, CREST_SCHEME_BINARY_DIR=cache)
        _, r = cpu_run([SCHEME_MLIR, HERE + "/create.ss"], env)
        times.append(float(re.search(r"create_ms=([\d.]+)", r.stdout).group(1)))
    return statistics.median(times)


def crest_apply(inp, lib, cache, want):
    """Median CPU time of the apply-patterns call inside the CREST pass, in ms (printed by the pass, see gen.py)."""
    times = []
    for _ in range(RUNS):
        env = dict(os.environ, CREST_PATH=lib, CREST_SCHEME_BINARY_DIR=cache)
        _, r = cpu_run([CREST_OPT, "-allow-unregistered-dialect", "--crest-pass=passes=passes/bench", inp], env)
        times.append(float(re.search(r"apply_ms=([\d.]+)", r.stderr).group(1)))
        if r.stdout.count("demo.done") != want:
            raise SystemExit(f"CREST rewrote {r.stdout.count('demo.done')} ops, expected {want}, in {inp}")
    return statistics.median(times)


def crest_expansion(lib):
    """Returns the median CPU time of the macro expansion of the library alone, and of expansion plus compilation (see expand.ss), in ms."""
    env = dict(os.environ, CREST_PATH=lib + ":" + SCHEME_DIR)
    runs = []
    for _ in range(3):
        _, r = cpu_run([SCHEME_MLIR, HERE + "/expand.ss", lib + "/passes/create.sls"], env)
        m = re.search(r"expand_ms=([\d.]+) eval_ms=([\d.]+)", r.stdout)
        runs.append((float(m.group(1)), float(m.group(2))))
    return statistics.median(x for x, _ in runs), statistics.median(y for _, y in runs)


def case(scenario, n):
    """Returns the creation time of PDL and of CREST from source, in ms, and the per-op time of
    PDL and of CREST (library compiled once beforehand, so that loading it adds no noise), in microseconds."""
    dirs = {}
    for m in SIZES:
        d = f"{WORK}/s{scenario}_n{n}_m{m}"
        subprocess.run(["python3", HERE + "/gen.py", str(scenario), str(n), str(m), d], check=True)
        subprocess.run([PDLL, d + "/p.pdll", "-x=mlir", "-o", d + "/p.mlir"], check=True, capture_output=True)
        dirs[m] = d
    lib = dirs[SIZES[0]] + "/crest"   # the library does not depend on M
    cache = tempfile.mkdtemp(dir=WORK)
    precompile(lib, cache)
    from_source = crest_create(lib, tempfile.mkdtemp(dir=WORK))
    pdl_create = None
    apply, cpu = {}, {}
    for m in SIZES:
        pdl_create, apply[m] = pdl(dirs[m], m)
        cpu[m] = crest_apply(dirs[m] + "/in.mlir", lib, cache, m)
        print(f"  scenario {scenario} N={n:3d} M={m:5d}: apply, PDL {apply[m]:7.1f} ms; CREST {cpu[m]:7.1f} ms", flush=True)
    lo, hi = SIZES
    expansion = crest_expansion(lib) if scenario == 1 and n == 400 else None
    return {"pdl_create": pdl_create, "source": from_source, "expansion": expansion,
            "pdl_op": 1000 * (apply[hi] - apply[lo]) / (hi - lo), "crest_op": 1000 * (cpu[hi] - cpu[lo]) / (hi - lo)}


def main():
    if len(sys.argv) == 3:
        c = case(int(sys.argv[1]), int(sys.argv[2]))
        print(f"creation: PDL {c['pdl_create']:.1f} ms, CREST from source {c['source']:.0f} ms;"
              f" per op: PDL {c['pdl_op']:.2f} us, CREST {c['crest_op']:.2f} us")
        return
    s1 = {n: case(1, n) for n in (10, 100, 400)}
    s2 = {n: case(2, n) for n in (10, 100, 400)}
    print(f"\nTime to match and rewrite one op, in microseconds (slope between M = {SIZES[0]} and M = {SIZES[1]})\n")
    print("| | N | PDL | CREST |\n|---|---|---|---|")
    for name, s in (("Scenario 1 (different root ops)", s1), ("Scenario 2 (one root op)", s2)):
        for i, n in enumerate(s):
            print(f"| {name if i == 0 else ''} | {n} | {s[n]['pdl_op']:.1f} | {s[n]['crest_op']:.1f} |")
    print("\nScenario 0, creation time of the N patterns, in milliseconds\n")
    print("| N | PDL | CREST: from source |\n|---|---|---|")
    for n, c in s1.items():
        print(f"| {n} | {c['pdl_create']:.1f} | {c['source']:.0f} |")
    expand_ms, eval_ms = s1[400]["expansion"]
    print(f"\nFrom source, N = 400: macro expansion alone {expand_ms:.0f} ms; expansion, compilation and definition {eval_ms:.0f} ms")


main()
