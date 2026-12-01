"""Compare equivalent moving-average algorithms across Python and Rustfy."""

import argparse
from array import array
import ctypes as C
import ctypes.wintypes as W
import json
import math
from pathlib import Path
import random
from statistics import median
import subprocess
import sys
import time

from rustfy import rustfy

WINDOW = 100
SIZES = (100, 10_000, 100_000)
SEED = 20261130


def direct(values: list[float], width: int) -> list[float]:
    result: list[float] = []
    for end in range(width - 1, len(values)):
        total = 0.0
        for j in range(end - width + 1, end + 1):
            total += values[j]
        result.append(total / width)
    return result


def rolling(values: list[float], width: int) -> list[float]:
    result: list[float] = []
    if len(values) < width:
        return result
    total = 0.0
    for i in range(width):
        total += values[i]
    result.append(total / width)
    for i in range(width, len(values)):
        total -= values[i - width]
        total += values[i]
        result.append(total / width)
    return result


def rolling_array(values: list[float], width: int) -> array:
    result: list[float] = []
    if len(values) < width:
        return array("d", result)
    total = 0.0
    for i in range(width):
        total += values[i]
    result.append(total / width)
    for i in range(width, len(values)):
        total -= values[i - width]
        total += values[i]
        result.append(total / width)
    return array("d", result)


def copy_values(values: list[float]) -> list[float]:
    output: list[float] = []
    for i in range(len(values)):
        output.append(values[i])
    return output


def direct_builtin(values, width):
    return [sum(values[start:start + width]) / width
            for start in range(len(values) - width + 1)]


def values_for(size):
    rng = random.Random(SEED)
    return [100.0 + rng.uniform(-10.0, 10.0) for _ in range(size)]


def call_ms(fn, args, batch=1):
    start = time.perf_counter_ns()
    for _ in range(batch):
        fn(*args)
    return (time.perf_counter_ns() - start) / (1_000_000 * batch)


def compare(expected, actual):
    assert len(actual) == len(expected)
    assert all(math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-12)
               for x, y in zip(expected, actual))


def timings(functions, values, repeats):
    call_args = (values, WINDOW)
    for fn in functions.values():
        fn(*call_args)
    batches = {name: max(1, min(1000, int(15 / max(.001, call_ms(fn, call_args)))))
               for name, fn in functions.items()}
    samples = {name: [] for name in functions}
    for i in range(repeats):
        order = list(functions)
        order = order[i % len(order):] + order[:i % len(order)]
        for name in order:
            samples[name].append(call_ms(functions[name], call_args, batches[name]))
    return {"samples_ms": samples, "medians_ms": {key: median(s) for key, s in samples.items()},
            "calls_per_sample": batches}


def peak_working_set():
    if sys.platform != "win32":
        return None

    class Counters(C.Structure):
        _fields_ = [("cb", W.DWORD), ("page_faults", W.DWORD)] + [
            (field, C.c_size_t) for field in ("peak_working_set", "working_set",
            "peak_paged_pool", "paged_pool", "peak_nonpaged_pool", "nonpaged_pool",
            "pagefile", "peak_pagefile")
        ]

    current = C.windll.kernel32.GetCurrentProcess
    current.restype = W.HANDLE
    counters = Counters()
    counters.cb = C.sizeof(counters)
    get_memory = C.windll.psapi.GetProcessMemoryInfo
    get_memory.argtypes = (W.HANDLE, C.POINTER(Counters), W.DWORD)
    if not get_memory(current(), C.byref(counters), counters.cb):
        raise C.WinError()
    return counters.peak_working_set


def memory_sample(backend):
    function = rolling_array if backend.endswith("_array") else rolling
    native = backend.startswith("rust")
    fn = rustfy(function) if native else function
    fn([100.0] * WINDOW, WINDOW)
    if native:
        assert fn.rustfy_info().backend == "rust" and fn.rustfy_info().cache_hit, fn.rustfy_info()
    data = values_for(SIZES[-1])
    before = peak_working_set()
    result = fn(data, WINDOW)
    assert len(result) == SIZES[-1] - WINDOW + 1
    return {"peak_before_bytes": before, "peak_after_bytes": peak_working_set()}


def benchmark(repeats, cache_state, array_output):
    kernels = {"direct": rustfy(verify=True)(direct), "rolling": rustfy(verify=True)(rolling)}
    if array_output:
        kernels["rolling_array"] = rustfy(verify=True)(rolling_array)
    cold = {}
    sample = values_for(SIZES[0])
    for name, kernel in kernels.items():
        first = call_ms(kernel, (sample, WINDOW))
        kernel(sample, WINDOW)
        kernel(sample, WINDOW)
        info = kernel.rustfy_info()
        assert (info.backend, info.fallbacks, info.checks, info.matches) == ("rust", 0, 3, 3), info
        assert info.cache_hit == (cache_state == "cached"), info
        cold[name] = {"first_call_ms": first, "build_ms": info.build_seconds * 1000,
                      "cache_hit": info.cache_hit}
    copy = rustfy(copy_values)
    copy(values_for(SIZES[0]))
    assert copy.rustfy_info().backend == "rust", copy.rustfy_info()
    funcs = {"python_direct": direct, "rust_direct": kernels["direct"],
             "python_rolling": rolling, "rust_rolling": kernels["rolling"],
             "python_builtin_direct": direct_builtin}
    if array_output:
        funcs.update(python_rolling_array=rolling_array, rust_rolling_array=kernels["rolling_array"])
    results = []
    for size in SIZES:
        data = values_for(size)
        expected = direct_builtin(data, WINDOW)
        for fn in funcs.values():
            compare(expected, fn(data, WINDOW))
        result = timings(funcs, data, repeats)
        result["size"] = size
        result["window"] = WINDOW
        result["rust_roundtrip_ms"] = median(call_ms(copy, (data,), 10) for _ in range(repeats))
        result["estimated_calls_to_recover_first_call"] = {}
        for kernel, startup in cold.items():
            py = result["medians_ms"]["python_" + kernel]
            rs = result["medians_ms"]["rust_" + kernel]
            result["estimated_calls_to_recover_first_call"][kernel] = (
                max(1, math.ceil(1 + (startup["first_call_ms"] - py) / (py - rs))) if py > rs else None)
        results.append(result)
    memory = {}
    if sys.platform == "win32":
        backends = ("python", "rust", "python_array", "rust_array") if array_output else ("python", "rust")
        for backend in backends:
            result = subprocess.run([sys.executable, __file__, "--memory", backend],
                                    capture_output=True, check=True, text=True, encoding="utf-8")
            memory[backend] = json.loads(result.stdout)
    assert all(fn.rustfy_info().fallbacks == 0 for fn in [*kernels.values(), copy])
    return {"seed": SEED, "repeats": repeats, "cold_or_cached": cold,
            "cases": results, "memory_largest_rolling": memory}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repeats", type=int, default=9)
    p.add_argument("--cache", choices=("cold", "cached"), default="cold")
    p.add_argument("--output", type=Path)
    p.add_argument("--array-output", action="store_true")
    p.add_argument("--memory", choices=("python", "rust", "python_array", "rust_array"))
    args = p.parse_args()
    data = memory_sample(args.memory) if args.memory else benchmark(args.repeats, args.cache, args.array_output)
    text = json.dumps(data, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
