"""Measure two local handlers with synthetic data. No server, queue or ledger.

Run with Python and redirect stdout to a private JSON file. The output is a
timing report, not a pricing baseline. Input counts are per numeric series.
"""

import argparse
import json
import random
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

SIZES = (20, 200, 2000)
SEED = 42
REPEATS = 9


def workload(name, size, rng):
    values = [rng.gauss(0, 1) for _ in range(size)]
    if name == "stats.tests.run":
        return {"data": values, "data2": [rng.gauss(0, 1) for _ in range(size)]}
    return {
        "spec": {"plots": [{"type": "line", "x": list(range(size)), "y": values}]},
        "dpi": 300,
    }


def measure(name, handler, size, rng):
    payload = json.dumps(workload(name, size, rng), allow_nan=False).encode()
    start = time.perf_counter_ns()
    call = SimpleNamespace(params=json.loads(payload), limits=None, id="ttest_ind")
    decoded = time.perf_counter_ns()
    cpu = time.process_time_ns()
    result = handler(call)
    cpu = time.process_time_ns() - cpu
    finished = time.perf_counter_ns()
    response = json.dumps(result, allow_nan=False, separators=(",", ":")).encode()
    encoded = time.perf_counter_ns()
    if not result or (name == "figrecipe.figures.render" and not result.get("bytes")):
        raise ValueError(f"Empty output for {name}")
    return {
        "operation": name,
        "size": size,
        "handler_ms": (finished - decoded) / 1e6,
        "cpu_ms": cpu / 1e6,
        "json_ms": (decoded - start + encoded - finished) / 1e6,
        "request_bytes": len(payload),
        "response_bytes": len(response),
    }


def benchmark(handlers):
    rng = random.Random(SEED)
    first = [measure(name, fn, SIZES[1], rng) for name, fn in handlers.items()]
    samples = []
    for _ in range(REPEATS):
        block = [(key, n) for key in handlers for n in SIZES]
        rng.shuffle(block)
        samples.extend(measure(key, handlers[key], n, rng) for key, n in block)
    summary = []
    for name in handlers:
        for size in SIZES:
            group = [r for r in samples if (r["operation"], r["size"]) == (name, size)]
            median = {
                field: statistics.median(row[field] for row in group)
                for field in (
                    "handler_ms",
                    "cpu_ms",
                    "json_ms",
                    "request_bytes",
                    "response_bytes",
                )
            }
            summary.append(
                {"operation": name, "size": size, "n": len(group), "median": median}
            )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed": SEED,
        "first_calls": first,
        "summary": summary,
        "samples": samples,
    }


if __name__ == "__main__":
    from figrecipe._rest._handlers import render_figure
    from scitex_stats._rest._handlers import run_test

    handlers = {"stats.tests.run": run_test, "figrecipe.figures.render": render_figure}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--summary",
        type=Path,
        help="Write the staff dashboard summary without individual samples.",
    )
    args = parser.parse_args()
    report = benchmark(handlers)
    if args.summary:
        summary = {k: v for k, v in report.items() if k != "samples"}
        args.summary.write_text(
            json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
    print(json.dumps(report, indent=2, allow_nan=False))
