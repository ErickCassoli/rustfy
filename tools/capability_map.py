"""Run every case in capability_cases.py and record what Rustfy does with it.

For each function: does it compile to Rust, does the decorated call return exactly what
plain Python returns, and how long does a warm call take in each backend (median of
alternating samples, conversion included). The first call also reports the build time.
Run it twice, with PYTHONPATH on two versions of Rustfy, to see what changed.

  python tools/capability_map.py --label baseline --output-dir out
"""

import argparse
import json
import math
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))

import capability_cases as cases_module
from rustfy import rustfy


def same(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        return a == b and math.copysign(1.0, a) == math.copysign(1.0, b) or (a != a and b != b)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


def sample_ms(function, args, batch):
    start = perf_counter_ns()
    for _ in range(batch):
        function(*args)
    return (perf_counter_ns() - start) / 1e6 / batch


def calibrate(function, args):
    start = perf_counter_ns()
    function(*args)
    one = max(perf_counter_ns() - start, 500)
    return max(1, min(5000, int(5_000_000 / one)))


def warm_medians(python, native, args, repeats):
    batch = min(calibrate(python, args), calibrate(native, args))
    times = ([], [])
    for repeat in range(repeats):
        order = (0, 1) if repeat % 2 == 0 else (1, 0)
        for index in order:
            times[index].append(sample_ms((python, native)[index], args, batch))
    return median(times[0]), median(times[1]), batch, times


def run_case(case, repeats):
    decorated = rustfy(case.function)
    row = {"name": case.name, "category": case.category, "note": case.note}
    args_small = case.make(case.small)
    expected = case.function(*args_small)

    start = perf_counter_ns()
    try:
        first = decorated(*args_small)
        row["first_call_ms"] = (perf_counter_ns() - start) / 1e6
        row["raised"] = None
    except Exception as error:  # a function that raises in Python raises here too
        row["first_call_ms"] = (perf_counter_ns() - start) / 1e6
        row["raised"] = f"{type(error).__name__}: {error}"
        first = None
    info = decorated.rustfy_info()
    row.update(backend=info.backend, reason=info.reason, build_seconds=round(info.build_seconds, 3),
               cache_hit=info.cache_hit)

    if info.backend != "rust":
        row["status"] = "python" if (info.reason or "").startswith("unsupported:") else "build failure"
        return row

    row["equal_small"] = same(expected, first)
    # warm the native path again and see whether any call falls back
    decorated(*args_small)
    after = decorated.rustfy_info()
    row["fallbacks_small"] = after.fallbacks
    if after.fallbacks:
        row["status"] = "falls back per call"
        row["reason"] = after.reason
        return row

    row["status"] = "native"
    for label, size in (("small", case.small), ("large", case.large)):
        if label == "large" and case.large == case.small:
            row["large"] = row["small"]
            row["equal_large"] = row["equal_small"]
            continue
        args = case.make(size)
        python_value = case.function(*args)
        native_value = decorated(*args)
        if label == "large":
            row["equal_large"] = same(python_value, native_value)
        py_ms, rs_ms, batch, samples = warm_medians(case.function, decorated, args, repeats)
        row[label] = {"size": size, "python_ms": py_ms, "rust_ms": rs_ms,
                      "speedup": py_ms / rs_ms if rs_ms else None, "batch": batch,
                      "samples_ms": {"python": samples[0], "rust": samples[1]}}
    final = decorated.rustfy_info()
    row["fallbacks_total"] = final.fallbacks
    return row


def table(rows):
    lines = ["| Case | Group | Result | Equal | Small n: Python ms | Rust ms | × | Large n: Python ms | Rust ms | × | First call s | Note |",
             "| --- | --- | --- | :-: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for r in rows:
        first = f"{r['first_call_ms'] / 1000:.2f}"
        note = r.get("note", "")
        if r["status"] in ("python", "build failure"):
            reason = (r.get("reason") or "").replace("|", "/")
            backend = "Python only" if r["status"] == "python" else "build failure"
            lines.append(f"| `{r['name']}` | {r['category']} | {backend} | — | — | — | — | — | — | — | — | {reason} |")
        elif r["status"] == "falls back per call":
            reason = (r.get("reason") or "").replace("|", "/")
            lines.append(f"| `{r['name']}` | {r['category']} | falls back each call | — | — | — | — | — | — | — | {first} | {reason} |")
        else:
            s, l = r["small"], r["large"]
            equal = "✓" if r["equal_small"] and r["equal_large"] else "✗"
            lines.append(
                f"| `{r['name']}` | {r['category']} | native | {equal} | {s['python_ms']:.4f} | {s['rust_ms']:.4f} | {s['speedup']:.2f} |"
                f" {l['python_ms']:.3f} | {l['rust_ms']:.3f} | {l['speedup']:.2f} | {first} | {note} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=9)
    parser.add_argument("--only", nargs="*")
    options = parser.parse_args()

    cases = cases_module.build_cases() + [cases_module.array_input_case()]
    if options.only:
        cases = [c for c in cases if c.name in options.only]
    rows = []
    for index, case in enumerate(cases):
        row = run_case(case, options.repeats)
        if case.note == "array('d') arguments":
            row["name"] = "dot (array('d') arguments)"
        rows.append(row)
        print(f"[{index + 1}/{len(cases)}] {row['name']}: {row['status']}", flush=True)

    options.output_dir.mkdir(parents=True, exist_ok=True)
    meta = {"label": options.label, "python": sys.version.split()[0], "platform": platform.platform(),
            "rustfy": sys.modules["rustfy"].__file__, "repeats": options.repeats}
    (options.output_dir / f"capability-{options.label}.json").write_text(
        json.dumps({"meta": meta, "rows": rows}, indent=2), encoding="utf-8")
    (options.output_dir / f"capability-{options.label}.md").write_text(table(rows), encoding="utf-8")
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print(json.dumps({"meta": meta, "counts": counts}))
    native = (r for r in rows if r["status"] == "native")
    return int("build failure" in counts or any(
        not (r["equal_small"] and r["equal_large"]) or r["fallbacks_total"] for r in native
    ))


if __name__ == "__main__":
    raise SystemExit(main())
