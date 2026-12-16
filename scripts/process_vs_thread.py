"""Stretch (M4): evidence for when moving a heavy step to another PROCESS pays off.

    python scripts/process_vs_thread.py

Python runs Python code in one thread at a time (the GIL). Background jobs that mostly WAIT (disk,
a script, the network, an LLM in M5) are fine in threads: waiting releases the GIL. A step that
COMPUTES in pure Python for long (here: expanding a big repeating schedule) holds the GIL and
slows every request in the same process a little. In another process it has its own GIL.

The script runs the same heavy steps three ways and meanwhile measures how long a small
"request-sized" piece of work takes in the main thread:
    none      - nothing else running (baseline)
    threads   - 2 heavy steps in 2 threads of this process
    processes - 2 heavy steps in 2 worker processes
Only the standard library is used. Nothing leaves the machine.
"""

import json
import statistics
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor


def heavy_step(n: int = 2_500_000) -> int:
    """Pure-Python work that holds the GIL (like expanding thousands of occurrences)."""
    total = 0
    for i in range(n):
        total = (total + i * i) % 1_000_003
    return total


def request_sized_work() -> None:
    """About what serving one small API answer costs in Python (build and encode a page)."""
    json.dumps([{"id": i, "title": f"task {i}", "done": i % 2 == 0} for i in range(300)])


def measure(until_done) -> list[float]:
    """A small request every 10 ms. Its time counts from when it SHOULD have started, so time spent
    waiting for the GIL (what a user feels) is included."""
    timings, due = [], time.perf_counter()
    while not until_done():
        due += 0.010
        while time.perf_counter() < due:
            time.sleep(0.001)
        request_sized_work()
        timings.append((time.perf_counter() - due) * 1000)
    return timings


def run(mode: str) -> dict:
    if mode == "none":
        stop = time.perf_counter() + 2.0
        timings, heavy_seconds = measure(lambda: time.perf_counter() > stop), None
    else:
        pool_class = ThreadPoolExecutor if mode == "threads" else ProcessPoolExecutor
        with pool_class(max_workers=2) as pool:
            if mode == "processes":
                list(pool.map(heavy_step, [10, 10]))        # start the processes before timing
            started = time.perf_counter()
            futures = [pool.submit(heavy_step) for _ in range(4)]
            timings = measure(lambda: all(f.done() for f in futures))
            heavy_seconds = time.perf_counter() - started
    timings.sort()
    return {"mode": mode, "requests": len(timings), "median_ms": statistics.median(timings),
            "p95_ms": timings[int(len(timings) * 0.95) - 1], "max_ms": timings[-1],
            "heavy_steps_s": heavy_seconds}


def main() -> None:
    print("A small request every 10 ms; its time is counted from when it should have started.")
    print(f"{'mode':10} {'requests':>8} {'median ms':>10} {'p95 ms':>8} {'max ms':>8} {'4 heavy steps':>14}")
    for mode in ("none", "threads", "processes"):
        r = run(mode)
        heavy = f"{r['heavy_steps_s']:.2f} s" if r["heavy_steps_s"] else "-"
        print(f"{r['mode']:10} {r['requests']:>8} {r['median_ms']:>10.3f} {r['p95_ms']:>8.3f} "
              f"{r['max_ms']:>8.3f} {heavy:>14}")
    print("\nRead it as: with threads, every small request waits for the GIL and the heavy steps take as\n"
          "long as running them one after another; with processes, requests stay near the baseline and\n"
          "two steps really run at the same time. Processes cost a start-up and copying data, so they\n"
          "pay off only for long pure-Python steps - not for jobs that mostly wait (docs/m4-design.md).")


if __name__ == "__main__":
    main()
