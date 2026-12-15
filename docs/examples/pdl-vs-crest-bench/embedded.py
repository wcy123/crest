# usage: embedded.py     (environment: CREST_BUILD_DIR, WORK)
# Measures CREST as it is deployed: the pattern library is compiled into the boot image of the executable, so the user has no .sls file.
# For each N it rebuilds the boot image of CREST_BUILD_DIR with the library of N patterns embedded, measures that executable, and
# restores the build directory at the end. It needs a boot-mode build that has no extra boot library (CREST_BOOT_ROOTS is empty).
# The measured executable has no .sls file to read (the source is moved away) and CREST_PATH is empty: macro expansion and compilation
# happened when the boot image was built, so they are not in the times. All times are CPU time of the process (user plus system).
import os, re, resource, shutil, statistics, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.environ["CREST_BUILD_DIR"]
WORK = os.environ["WORK"]
RUNS = 11
SIZES = (10, 100, 400)
SCHEME_MLIR = BUILD + "/tools/scheme-mlir/scheme-mlir"

with open(BUILD + "/CMakeCache.txt") as f:
    CACHE = f.read()
if "CREST_EMBED_SCHEME_BOOT:BOOL=ON" not in CACHE:
    raise SystemExit(f"{BUILD} is not a boot-mode build: configure it with -DCREST_EMBED_SCHEME_BOOT=ON")
if re.search(r"^CREST_BOOT_ROOTS:STRING=.+$", CACHE, re.M):
    raise SystemExit(f"{BUILD} already has CREST_BOOT_ROOTS: use a build without extra boot libraries")


def cpu_run(cmd, env):
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return ((after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)) * 1000, r


def rebuild(source_dir, root):
    """Reconfigures BUILD with one extra boot library (or none) and builds the tools from clean boot objects."""
    shutil.rmtree(BUILD + "/scheme-objs", ignore_errors=True)   # objects of an earlier boot would be a mixed compilation instance
    subprocess.run(["cmake", ".", f"-DCREST_BOOT_SOURCE_DIRS={source_dir}", f"-DCREST_BOOT_ROOTS={root}"], cwd=BUILD, check=True,
                   capture_output=True)
    subprocess.run(["ninja", "scheme-mlir", "crest-opt"], cwd=BUILD, check=True, capture_output=True)


def measure(binary):
    """Median CPU time of the process on an empty script, and of the creation inside the library (if it is embedded)."""
    env = {k: v for k, v in os.environ.items() if k not in ("CREST_PATH", "CREST_SCHEME_BINARY_DIR")}
    start = statistics.median(cpu_run([binary, HERE + "/empty.ss"], env)[0] for _ in range(RUNS))
    created = []
    for _ in range(RUNS):
        _, r = cpu_run([binary, HERE + "/embedded.ss"], env)
        m = re.search(r"create_ms=([\d.]+)", r.stdout)
        if m:
            created.append(float(m.group(1)))
    return start, (statistics.median(created) if created else None), os.path.getsize(binary)


results = {}
try:
    os.makedirs(WORK, exist_ok=True)
    base_binary = WORK + "/scheme-mlir-base"
    shutil.copy(SCHEME_MLIR, base_binary)
    base = measure(base_binary)
    for n in SIZES:
        d = f"{WORK}/embedded_n{n}"
        subprocess.run(["python3", HERE + "/gen.py", "1", str(n), "0", d], check=True)
        rebuild(d + "/embedded", d + "/embedded/passes/create.sls")
        binary = f"{WORK}/scheme-mlir-n{n}"
        shutil.copy(SCHEME_MLIR, binary)
        shutil.move(d + "/embedded", d + "/embedded.moved")   # the executable must not need the .sls source at run time
        results[n] = measure(binary)
        print(f"  N={n}: process start {results[n][0]:.1f} ms (without patterns {base[0]:.1f}), creation {results[n][1]} ms",
              flush=True)
finally:
    rebuild("", "")   # restore the build directory

print("\nCREST from the boot file: the patterns embedded in the boot image of the executable, CPU time in milliseconds\n")
print("| N | creation time: creating the pattern set | added to the start of the process (not creation) | executable grows by |")
print("|---|---|---|---|")
for n, (start, created, size) in results.items():
    print(f"| {n} | {created:.1f} | {start - base[0]:.0f} | {(size - base[2]) // 1024} KB |")
