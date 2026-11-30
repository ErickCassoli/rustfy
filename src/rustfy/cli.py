"""Run the Python and native versions of a benchmark on identical inputs."""

import argparse
from pathlib import Path
import runpy
from statistics import median
import sys
from time import perf_counter_ns

from . import _CHECKS, _Runner


def _elapsed(function, args):
    start = perf_counter_ns()
    function(*args)
    return perf_counter_ns() - start


def _measure(python, native, args, repeats):
    calls = (python, native)
    times = ([], [])
    for repeat in range(repeats):
        for index in ((0, 1) if repeat % 2 == 0 else (1, 0)):
            times[index].append(_elapsed(calls[index], args))
    return tuple(median(group) / 1_000_000 for group in times)


def _benchmark(path, repeats):
    sys.path.insert(0, str(path.parent))
    try:
        namespace = runpy.run_path(str(path), run_name="__rustfy_bench__")
        runner = getattr(namespace.get("BENCHMARK"), "_rustfy_runner", None)
        cases = namespace.get("benchmark_cases")
        if not isinstance(runner, _Runner) or not callable(cases):
            raise ValueError("define a decorated BENCHMARK and a benchmark_cases() function")
        _report(path, runner, cases(), repeats)
    finally:
        sys.path.pop(0)


def _report(path, runner, cases, repeats):
    runner.prepare()
    info = runner.info()
    if info.backend != "rust":
        raise RuntimeError(info.reason or "native backend unavailable")

    print(f"rustfy bench | {path.name} | {repeats} timed calls per backend")
    build = "cache hit" if info.cache_hit else "fresh extension"
    print(f"Build: {info.build_seconds:.3f} s ({build})")
    print()
    print(f"{'Size':>12} | {'Python ms':>10} | {'Rust ms':>10} | {'Speedup':>8} | {'Check ms':>10} | Verification")
    print("-" * 88)
    checkmark = "✓"
    try:
        checkmark.encode(sys.stdout.encoding or "utf-8")
    except UnicodeEncodeError:
        checkmark = "OK"
    faster_sizes = []
    seen = set()

    def native(*args):
        return runner.call_native(args, {})

    for size, args in cases:
        if type(size) is not int or size < 1 or size in seen or not isinstance(args, tuple):
            raise ValueError("each case must be a unique positive integer size and an argument tuple")
        seen.add(size)

        start = perf_counter_ns()
        for check in range(1, _CHECKS + 1):
            if not runner.compare(runner.function(*args), native(*args)):
                print(f"{size:>12,} | verification failed after {check - 1}/{_CHECKS} matches")
                raise RuntimeError(runner.info().reason)
        verification_ms = (perf_counter_ns() - start) / 1_000_000

        python_ms, rust_ms = _measure(runner.function, native, args, repeats)
        speedup = python_ms / rust_ms
        if speedup > 1:
            faster_sizes.append(size)
        print(
            f"{size:>12,} | {python_ms:>10.3f} | {rust_ms:>10.3f} | {speedup:>7.2f}x"
            f" | {verification_ms:>10.3f} | {checkmark} 100% match ({_CHECKS}/{_CHECKS})"
        )

    if not seen:
        raise ValueError("benchmark_cases() did not yield any cases")
    crossover = f"{min(faster_sizes):,} (smallest tested size with a faster native call)" if faster_sizes else "not observed"
    print(f"\nCrossover: {crossover}")


def _positive(value):
    integer = int(value)
    if integer < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return integer


def main(argv=None):
    parser = argparse.ArgumentParser(prog="rustfy")
    subcommands = parser.add_subparsers(dest="command", required=True)
    bench = subcommands.add_parser("bench", help="compare a script's Python and Rust implementations")
    bench.add_argument("script", type=Path)
    bench.add_argument("--repeats", type=_positive, default=5)
    options = parser.parse_args(argv)

    try:
        _benchmark(options.script.resolve(strict=True), options.repeats)
    except Exception as error:
        print(f"rustfy bench: {error}", file=sys.stderr)
        return 1
    return 0
