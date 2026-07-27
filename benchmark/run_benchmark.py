"""CPM analytics benchmark.

Generates layered close templates at increasing task counts, then times
the full analyze path (template parse, topological sort, planned CPM,
actual CPM, slack, bottlenecks, CSV writes) via the CLI, 5 runs per
size. Results land in benchmark/results/throughput.json.

Usage:
    python benchmark/run_benchmark.py --sizes 100 1000 10000 --runs 5
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def make_template(n_tasks: int, path: Path, seed: int = 7) -> int:
    """Layered DAG: tasks in ~sqrt(n) layers, each depending on 1-3 tasks
    from the previous layer, which is the shape real close checklists have."""
    rng = random.Random(seed)
    n_layers = max(2, int(n_tasks ** 0.5))
    layers: list[list[str]] = [[] for _ in range(n_layers)]
    lines = [f"name: bench-{n_tasks}", "tasks:"]
    edge_count = 0
    for i in range(n_tasks):
        layer = min(i * n_layers // n_tasks, n_layers - 1)
        tid = f"T{i:05d}"
        deps: list[str] = []
        if layer > 0 and layers[layer - 1]:
            deps = rng.sample(layers[layer - 1],
                              min(len(layers[layer - 1]), rng.randint(1, 3)))
        edge_count += len(deps)
        layers[layer].append(tid)
        dep_str = f", depends_on: [{', '.join(deps)}]" if deps else ""
        sla = round(rng.uniform(0.5, 12), 1)
        lines.append(
            f"  - {{id: {tid}, name: task {i}, owner: o{i % 40}, "
            f"area: A{i % 8}, sla_hours: {sla}{dep_str}}}"
        )
    path.write_text("\n".join(lines) + "\n")
    return edge_count


def bench(n_tasks: int, runs: int, workdir: Path) -> dict:
    tpl = workdir / f"t{n_tasks}.yml"
    edges = make_template(n_tasks, tpl)
    timings = []
    for i in range(runs):
        db = workdir / f"c{n_tasks}_{i}.db"
        subprocess.run(
            [sys.executable, "-m", "closeorch.cli", "start", "--db", str(db),
             "--close", "bench", "--template", str(tpl)],
            capture_output=True, text=True, check=True,
        )
        out_dir = workdir / f"out{n_tasks}_{i}"
        t0 = time.perf_counter()
        run = subprocess.run(
            [sys.executable, "-m", "closeorch.cli", "analyze", "--db", str(db),
             "--close", "bench", "--output-dir", str(out_dir)],
            capture_output=True, text=True,
        )
        timings.append(time.perf_counter() - t0)
        if run.returncode != 0:
            raise RuntimeError(run.stderr[-400:])

    return {
        "tasks": n_tasks,
        "edges": edges,
        "runs": runs,
        "p50_seconds": round(percentile(timings, 50), 3),
        "p95_seconds": round(percentile(timings, 95), 3),
        "p99_seconds": round(percentile(timings, 99), 3),
        "mean_tasks_per_second": round(n_tasks / statistics.mean(timings)),
        "all_timings_seconds": [round(t, 3) for t in timings],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", nargs="+", type=int, default=[100, 1000, 10000])
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--out", default=str(REPO_ROOT / "benchmark" / "results" / "throughput.json"))
    args = ap.parse_args()

    env = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpu_count": __import__("os").cpu_count(),
        "note": "analyze wall clock includes process start, template parse, "
                "planned and actual CPM, slack, bottlenecks, csv writes",
    }
    results = []
    with tempfile.TemporaryDirectory() as td:
        for size in args.sizes:
            print(f"benchmarking {size} tasks...", flush=True)
            results.append(bench(size, args.runs, Path(td)))
            print(json.dumps(results[-1], indent=2), flush=True)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"environment": env, "results": results}, indent=2) + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
