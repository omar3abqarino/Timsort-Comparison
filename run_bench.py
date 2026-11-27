#!/usr/bin/env python3
"""
Cross-language timsort benchmark runner.
 
Each implementation is a program that:
  - takes ONE argument: path to a text file with one integer per line
  - reads it, then times ONLY the sort (inside the program)
  - prints exactly one line to stdout:  <time_ns> <comparisons>
 
This script generates identical inputs, runs every implementation several
times per input type, and reports mean / median / min / stdev plus the
comparison count, and how each language compares to the fastest.
 
Usage:
  python3 run_bench.py --build -n 100000 -r 11
"""
import argparse
import csv
import random
import statistics
import subprocess
import sys
from pathlib import Path
 
# ---------------------------------------------------------------- config
# Edit these to match your project layout. The data file path is appended
# as the last argument automatically.
IMPLS = {
    "python": ["python3", "py/timsort.py"],
    "cpp": ["./cpp_bench"],
    "rust": ["./target/release/timsort_bench"],
    # Example: a second Rust entry for the reference crate, if your main.rs
    # looks at an extra argument before the data path:
    # "rust_ref": ["./target/release/timsort_bench", "ref"],
}
 
BUILD_STEPS = [
    ["g++", "-O2", "-o", "cpp_bench", "cpp/timsort.cpp"],
    ["cargo", "build", "--release"],
]
 
 
# ----------------------------------------------------------- generators
def gen_random(n, rng):
    return [rng.randrange(n * 10) for _ in range(n)]
 
 
def gen_sorted(n, rng):
    return list(range(n))
 
 
def gen_reversed(n, rng):
    return list(range(n, 0, -1))
 
 
def gen_few_unique(n, rng):
    return [rng.randrange(10) for _ in range(n)]
 
 
def gen_sawtooth(n, rng):
    # several already-sorted chunks concatenated: the galloping/run case
    out, chunk = [], max(n // 20, 1)
    while len(out) < n:
        start = rng.randrange(n)
        out.extend(range(start, start + chunk))
    return out[:n]
 
 
def gen_nearly_sorted(n, rng):
    a = list(range(n))
    for _ in range(max(n // 100, 1)):
        i, j = rng.randrange(n), rng.randrange(n)
        a[i], a[j] = a[j], a[i]
    return a
 
 
KINDS = {
    "random": gen_random,
    "sorted": gen_sorted,
    "reversed": gen_reversed,
    "few_unique": gen_few_unique,
    "sawtooth": gen_sawtooth,
    "nearly_sorted": gen_nearly_sorted,
}
 
 
# --------------------------------------------------------------- helpers
def write_inputs(n, seed, outdir):
    outdir.mkdir(exist_ok=True)
    paths = {}
    for kind, gen in KINDS.items():
        rng = random.Random(seed)  # same seed per kind => reproducible
        data = gen(n, rng)
        p = outdir / f"{kind}.txt"
        p.write_text("\n".join(map(str, data)) + "\n")
        paths[kind] = p
    return paths
 
 
def run_once(cmd, path):
    res = subprocess.run(cmd + [str(path)], capture_output=True, text=True)
    if res.returncode != 0:
        sys.exit(f"FAILED: {' '.join(cmd)} {path}\n{res.stderr}")
    parts = res.stdout.split()
    if len(parts) < 2:
        sys.exit(f"Bad output from {' '.join(cmd)}: {res.stdout!r}\n"
                 "Expected: <time_ns> <comparisons>")
    return int(parts[0]), int(parts[1])
 
 
def fmt_ms(ns):
    return f"{ns / 1e6:.3f}"
 
 
# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=100_000, help="array size")
    ap.add_argument("-r", "--reps", type=int, default=11, help="timed runs")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--build", action="store_true", help="compile first")
    ap.add_argument("--only", nargs="*", help="subset of input kinds")
    args = ap.parse_args()
 
    if args.build:
        for step in BUILD_STEPS:
            print("build:", " ".join(step), flush=True)
            subprocess.run(step, check=True)
 
    kinds = args.only or list(KINDS)
    paths = write_inputs(args.n, args.seed, Path("bench_data"))
 
    rows = []  # for csv / markdown
    for kind in kinds:
        print(f"\n=== {kind} (n={args.n}, reps={args.reps}) ===", flush=True)
        times = {name: [] for name in IMPLS}
        comps = {name: set() for name in IMPLS}
 
        # one untimed warmup per implementation (disk cache, CPU clocks)
        for name, cmd in IMPLS.items():
            run_once(cmd, paths[kind])
 
        # interleave implementations so machine noise hits all of them
        order = list(IMPLS)
        rng = random.Random(args.seed)
        for _ in range(args.reps):
            rng.shuffle(order)
            for name in order:
                t, c = run_once(IMPLS[name], paths[kind])
                times[name].append(t)
                comps[name].add(c)
 
        medians = {n: statistics.median(t) for n, t in times.items()}
        fastest = min(medians.values())
 
        header = (f"{'impl':<10} {'mean ms':>10} {'median ms':>10} "
                  f"{'min ms':>10} {'stdev ms':>10} {'comparisons':>13} "
                  f"{'vs fastest':>11}")
        print(header)
        print("-" * len(header))
        for name, t in times.items():
            mean = statistics.mean(t)
            med = medians[name]
            mn = min(t)
            sd = statistics.stdev(t) if len(t) > 1 else 0.0
            c = comps[name]
            c_str = str(next(iter(c))) if len(c) == 1 else "VARIES"
            ratio = med / fastest
            print(f"{name:<10} {fmt_ms(mean):>10} {fmt_ms(med):>10} "
                  f"{fmt_ms(mn):>10} {fmt_ms(sd):>10} {c_str:>13} "
                  f"{ratio:>10.2f}x")
            rows.append([kind, name, fmt_ms(mean), fmt_ms(med), fmt_ms(mn),
                         fmt_ms(sd), c_str, f"{ratio:.2f}"])
 
    cols = ["input", "impl", "mean_ms", "median_ms", "min_ms", "stdev_ms",
            "comparisons", "vs_fastest"]
    with open("results.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)
 
    with open("results.md", "w") as f:
        f.write(f"### Timsort benchmark (n={args.n}, reps={args.reps})\n\n")
        f.write("| " + " | ".join(cols) + " |\n")
        f.write("|" + "---|" * len(cols) + "\n")
        for r in rows:
            f.write("| " + " | ".join(r) + " |\n")
 
    print("\nWrote results.csv and results.md")
 
 
if __name__ == "__main__":
    main()
 