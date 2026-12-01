"""Deterministic Rustfy differential and cache stress. Use a dedicated cache."""

import argparse
from array import array
import itertools
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import time
from unittest.mock import patch

from rustfy import rustfy

SEED = 20261130
LOW, HIGH = -(2**63), 2**63 - 1


def arithmetic(a: int, b: int) -> int:
    return abs(a) + b * 3


def floor_and_mod(a: int, b: int) -> list[int]:
    out: list[int] = []
    out.append(a // b)
    out.append(a % b)
    return out


def true_divide(a: int, b: int) -> float:
    return a / b


def floats(a: float, b: float) -> list[float]:
    out: list[float] = []
    out.append(a + b)
    out.append(a - b)
    out.append(a * b)
    out.append(a / b)
    return out


def powers(a: float, b: float) -> float:
    return pow(a, b)


def integer_power(a: int, b: int) -> int:
    return a ** b


def minimum(a: float, b: float, c: float) -> float:
    return min(a, b, c)


def maximum(a: float, b: float, c: float) -> float:
    return max(a, b, c)


def length(values: list[int]) -> int:
    return len(values)


def root(a: float) -> float:
    return math.sqrt(a)


def traverse(values: list[int], start: int, stop: int, step: int) -> list[int]:
    out: list[int] = []
    for i in range(start, stop, step):
        if values[i] < 0:
            continue
        if values[i] == 17:
            break
        out.append(values[i])
    return out


def index_of(values: list[float], index: int) -> float:
    return values[index]


def keyword(a: int, /, b: int = 3, *, multiplier: int = 2) -> int:
    return (a - b) * multiplier


def reject(a: int) -> set[int]:
    return {a}


def cache_target(a: int) -> int:
    return a + 1


def cache_target_next(a: int) -> int:
    return a + 2


def equivalent(expected, actual):
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, float):
        if expected == 0.0:
            return actual == 0.0 and math.copysign(1.0, expected) == math.copysign(1.0, actual)
        if math.isnan(expected):
            return math.isnan(actual)
        return math.isclose(expected, actual, rel_tol=1e-12, abs_tol=0.0)
    if isinstance(expected, array) and expected.typecode != actual.typecode:
        return False
    if isinstance(expected, (list, tuple, array)):
        return len(expected) == len(actual) and all(map(equivalent, expected, actual))
    return actual == expected


def outcome(fn, args, kwargs):
    try:
        return ("value", fn(*args, **kwargs))
    except Exception as exc:
        return ("error", (type(exc).__name__, str(exc)))


def same_outcome(expected, actual):
    return expected[0] == actual[0] and equivalent(expected[1], actual[1])


def trial(fn, normal, matrix):
    native = rustfy(verify=True)(fn)
    for _ in range(3):
        assert same_outcome(outcome(fn, normal, {}), outcome(native, normal, {}))
    initial = native.rustfy_info()
    assert (initial.backend, initial.matches) == ("rust", 3), initial
    total = errors = 0
    mismatches = []
    for args, kwargs in matrix:
        expected, actual = outcome(fn, args, kwargs), outcome(native, args, kwargs)
        total += 1
        errors += expected[0] == "error"
        if not same_outcome(expected, actual):
            mismatches.append({"args": repr(args), "kwargs": repr(kwargs),
                               "python": repr(expected), "actual": repr(actual)})
    final = native.rustfy_info()
    assert final.backend == "rust" and final.checks == final.matches == 3, final
    return {"checks_after_shadow": total, "python_errors": errors, "fallbacks": final.fallbacks,
            "last_reason": final.reason, "mismatches": mismatches}


def args_only(cases):
    return ((args, {}) for args in cases)


def semantics():
    rng = random.Random(SEED)
    ints = [LOW - 1, LOW, LOW + 1, -(2**53 + 1), -5, -1, 0, 1, 5, 2**53 + 1, HIGH - 1, HIGH, HIGH + 1]
    pairs = list(itertools.product(ints, repeat=2))
    pairs.extend((rng.randint(LOW, HIGH), rng.randint(LOW, HIGH)) for _ in range(512))
    finite = [0.0, -0.0, 1.0, -1.0, 0.5, -0.5, 2.0, -2.0, 3.0, -3.0, 1e-308, -1e-308, 1e308]
    floating = [*finite, math.inf, -math.inf, math.nan]
    float_pairs = list(itertools.product(floating, repeat=2))
    float_pairs.extend((rng.uniform(-100, 100), rng.uniform(-4, 4)) for _ in range(512))
    vectors = [[], [4], [-3, 5, 17, 9], [rng.randrange(-10, 15) for _ in range(14)]]
    ranges = itertools.product(vectors, [-5, -1, 0, 1, 4], [-4, 0, 3, 9], [-3, -1, 0, 1, 3])
    indices = itertools.product([[], [-0.0], [1.0, -0.0, math.nan]], [LOW, -4, -3, -1, 0, 1, 2, HIGH])
    root_values = [(item,) for item in floating + [rng.uniform(-80, 80) for _ in range(300)]]
    kwargs = [((5,), {}), ((5, 2), {"multiplier": -7}),
              ((7,), {"b": 6, "multiplier": 0}), ((), {"a": 5}),
              ((5, 2, 1), {}), ((5,), {"unknown": 3}), ((5, 2), {"b": 1})]
    results = {
        "i64_arithmetic": trial(arithmetic, (5, 8), args_only(pairs)),
        "floor_mod": trial(floor_and_mod, (5, 2), args_only(pairs)),
        "int_true_division": trial(true_divide, (5, 2), args_only(pairs)),
        "float_arithmetic": trial(floats, (2.5, 0.5), args_only(float_pairs)),
        "float_power": trial(powers, (3.0, 2.0), args_only(float_pairs)),
        "int_power": trial(integer_power, (3, 2), args_only(itertools.product(ints, [-3, -1, 0, 1, 2, 3, 19, 63]))),
        "min": trial(minimum, (1.0, 2.0, 3.0), args_only(itertools.product(floating, repeat=3))),
        "max": trial(maximum, (1.0, 2.0, 3.0), args_only(itertools.product(floating, repeat=3))),
        "sqrt": trial(root, (4.0,), args_only(root_values)),
        "loops": trial(traverse, ([1, 2, 3], 0, 3, 1), args_only(ranges)),
        "indices": trial(index_of, ([1.0], 0), args_only(indices)),
        "kwargs": trial(keyword, (5, 2), kwargs),
    }
    default = rustfy(verify=True)(keyword)
    for _ in range(3):
        default(9)
    with patch.object(keyword, "__defaults__", (7,)), patch.object(keyword, "__kwdefaults__", {"multiplier": 4}):
        assert default(9) == keyword(9) == 8
    assert default.rustfy_info().fallbacks == 0
    for fn, attr, override, example, expected in [
        (length, "len", lambda data: 23, ([1, 2],), 23),
        (minimum, "min", lambda *xs: -99.0, (1.0, 2.0, 3.0), -99.0),
        (maximum, "max", lambda *xs: 99.0, (1.0, 2.0, 3.0), 99.0),
    ]:
        compiled = rustfy(verify=True)(fn)
        for _ in range(3):
            compiled(*example)
        with patch.dict(fn.__globals__, {attr: override}):
            assert compiled(*example) == expected
            assert "bindings changed" in compiled.rustfy_info().reason
        assert compiled(*example) == fn(*example)
        assert compiled.rustfy_info().fallbacks == 1
    compiled_root = rustfy(verify=True)(root)
    for _ in range(3):
        compiled_root(9.0)
    with patch.object(math, "sqrt", lambda value: 42.0):
        assert compiled_root(9.0) == 42.0
        assert "bindings changed" in compiled_root.rustfy_info().reason
    assert compiled_root(9.0) == 3.0 and compiled_root.rustfy_info().fallbacks == 1
    permanently_python = rustfy(reject)
    assert [permanently_python(x) for x in (3, 8)] == [{3}, {8}]
    assert permanently_python.rustfy_info().reason.startswith("unsupported")
    nan_first = rustfy(verify=True)(root)
    assert math.isnan(nan_first(math.nan))
    assert nan_first.rustfy_info().backend == "python"  # v0.1.0 deliberately rejects NaN in shadow checks.
    return {"seed": SEED, "cases": results,
            "diagnostics": {"bindings": ["len", "min", "max", "math.sqrt"],
                            "changed_defaults": True, "unsupported_permanent": True,
                            "nan_shadow_permanent": True}}


def subset_semantics():
    from benchmark_rolling import rolling_array
    import capability_cases as cases

    seed = 20261201
    rng = random.Random(seed)
    values_i = [[], [0], [-1, 0, HIGH], [LOW, HIGH + 1], [1, 2, 0]]
    values_i.extend([rng.randint(-10000, 10000) for _ in range(rng.randrange(33))] for _ in range(512))
    values_f = [[], [0.0], [-0.0, 0.0], [math.nan], [math.inf, -math.inf], [1e308, -1e308], [1, 2.0]]
    values_f.extend([rng.uniform(-200.0, 200.0) for _ in range(rng.randrange(33))] for _ in range(512))
    moduli = list(itertools.product([0, 1, 2, 15, 92, 200], [0, 1, -4, 7, HIGH, HIGH + 1]))
    moduli.extend((rng.randint(-10, 200), rng.randint(-10000, 10000)) for _ in range(512))
    words = ["", "a", "a\0", "\u00e9", "e\u0301", "\U0001f642", "\ud800", "\udfff"]
    words.extend("".join(rng.choices("aeiouxy\0\u00e9\u0301\U0001f642", k=rng.randrange(21))) for _ in range(512))
    pairs = list(itertools.product(words[:8], repeat=2))
    pairs.extend(zip(words[8:], reversed(words[8:])))
    results = {
        "list_iteration_and_augmented_index": trial(
            cases.histogram, ([0, 1, 2], 3), args_only((values, rng.choice([-3, 0, 1, 3, 16])) for values in values_i)),
        "list_iteration_float": trial(
            cases.count_above, ([0.0, 1.0, 3.0], 1.0),
            args_only((values, rng.choice([-math.inf, -1.0, -0.0, 1.0, math.inf, math.nan])) for values in values_f)),
        "nested_convolution": trial(
            cases.convolve, ([2.0, 4.0], [1.0, -3.0]), args_only(zip(values_f, reversed(values_f)))),
        "scalar_tuple_assignment": trial(cases.fib_mod, (15, 97), args_only(moduli)),
        "list_element_swaps": trial(
            cases.insertion_sort, ([1.0, 3.0, -1.0],), args_only((values,) for values in values_f)),
        "tuple_return": trial(cases.mean_std, ([1.0, 2.0, 3.0],), args_only((values,) for values in values_f)),
        "text_iteration_and_membership": trial(
            cases.count_vowels_in, ("banana",), args_only((word,) for word in words)),
        "text_indexing": trial(cases.hamming, ("a\0", "\u00e9\0"), args_only(pairs)),
        "text_and_local_list_swaps": trial(cases.levenshtein_str, ("loja", "lojas"), args_only(pairs)),
        "array_return": trial(
            rolling_array, ([1.0, 2.0, 3.0], 2),
            args_only((values, rng.choice([-2, 0, 1, 2, 5, 40])) for values in values_f)),
    }
    return {"seed": seed, "data": "synthetic", "cases": results}


def cache_worker(kind, gate=None):
    if gate:
        gate = Path(gate)
        gate.with_name(f"ready-{os.getpid()}").touch()
        deadline = time.monotonic() + 25
        while not gate.exists():
            if time.monotonic() > deadline:
                raise RuntimeError("cache race barrier timed out")
            time.sleep(.02)
    fn = rustfy(cache_target if kind == "old" else cache_target_next)
    result = fn(18)
    info = fn.rustfy_info()
    return {"result": result, "backend": info.backend, "cache_hit": info.cache_hit,
            "build_seconds": info.build_seconds, "artifact": str(info.artifact) if info.artifact else None,
            "reason": info.reason, "rustfy_from": sys.modules["rustfy"].__file__}


def run_race(command, env, directory, kind, count=3):
    """Start count workers behind a barrier so they reach the cache together."""
    directory.mkdir()
    gate = directory / "go"
    processes = [subprocess.Popen([*command, kind, str(gate)], env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8")
                 for _ in range(count)]
    try:
        deadline = time.monotonic() + 20
        while len(list(directory.glob("ready-*"))) < count:
            if time.monotonic() > deadline:
                raise RuntimeError("Workers did not reach the barrier")
            time.sleep(.02)
        gate.touch()
        results = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=300)
            assert process.returncode == 0, stderr
            results.append(json.loads(stdout))
        return results
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.wait()


def cache_matrix(root, previous_src=None):
    """Exercise the cache across processes, damage, and (optionally) an older Rustfy.

    With previous_src (a directory that holds the older package), the cold build and
    the final read use that version, so the current version must reuse and repair
    entries it did not create, and the older one must read the repaired entry.
    """
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    cache = root / "cache"
    env = dict(os.environ, RUSTFY_CACHE_DIR=str(cache))
    older = dict(env, PYTHONPATH=str(previous_src.resolve())) if previous_src else env
    no_cargo = {"RUSTFY_CARGO": str(root / "no-cargo")}
    command = [sys.executable, __file__, "worker"]

    def single(kind, variables=env):
        run = subprocess.run([*command, kind], env=variables, capture_output=True,
                             text=True, encoding="utf-8", timeout=300, check=True)
        return json.loads(run.stdout)

    def assert_rust(item, result, hit):
        assert item["backend"] == "rust" and item["result"] == result, item
        assert item["cache_hit"] is hit, item

    race = run_race(command, older, root / "race-cold", "old")
    assert sorted(item["cache_hit"] for item in race) == [False, True, True], race
    assert all(item["backend"] == "rust" and item["result"] == 19 for item in race), race
    assert len({item["artifact"] for item in race}) == 1, race
    reused = single("old", dict(env, **no_cargo))
    assert_rust(reused, 19, True)
    updated = single("new")
    assert_rust(updated, 20, False)
    assert race[0]["artifact"] != updated["artifact"]
    updated_reused = single("new", dict(env, **no_cargo))
    assert_rust(updated_reused, 20, True)
    assert updated_reused["artifact"] == updated["artifact"]

    artifact = Path(race[0]["artifact"])
    assert artifact.is_relative_to(root) and artifact.is_file() and artifact.stat().st_size > 0
    artifact.unlink()
    missing = single("old")
    assert_rust(missing, 19, False)
    assert missing["artifact"] == race[0]["artifact"] and artifact.stat().st_size > 0, missing
    artifact.write_bytes(b"")
    empty = single("old")
    assert_rust(empty, 19, False)
    assert empty["artifact"] == race[0]["artifact"] and artifact.stat().st_size > 0, empty

    artifact.write_bytes(b"")
    repair_race = run_race(command, env, root / "race-repair", "old")
    assert sorted(item["cache_hit"] for item in repair_race) == [False, True, True], repair_race
    assert all(item["backend"] == "rust" and item["result"] == 19 for item in repair_race), repair_race
    assert {item["artifact"] for item in repair_race} == {race[0]["artifact"]}, repair_race

    previous_read = None
    if previous_src:
        previous_read = single("old", dict(older, **no_cargo))
        assert_rust(previous_read, 19, True)
        assert previous_read["rustfy_from"] != reused["rustfy_from"], previous_read
    leftovers = sorted(path.name for path in cache.iterdir() if path.name.startswith(".build-"))
    assert not leftovers, leftovers
    entry = artifact.parent
    assert (entry / "src" / "lib.rs").is_file() and (entry / "Cargo.toml").is_file()
    return {"race_cold": race, "reuse_without_cargo": reused, "changed_kernel_new_key": updated,
            "changed_kernel_reuse": updated_reused, "missing_artifact_recovery": missing,
            "empty_artifact_recovery": empty, "concurrent_repair": repair_race,
            "previous_version_reads_repaired_entry": previous_read,
            "previous_src": str(previous_src) if previous_src else None,
            "leftover_build_directories": leftovers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("semantics", "subset", "cache", "worker"))
    parser.add_argument("target", nargs="?")
    parser.add_argument("gate", nargs="?")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--previous-src", type=Path,
                        help="cache mode: directory with an older rustfy package (for example 0.1.0)")
    a = parser.parse_args()
    if a.mode == "semantics":
        result = semantics()
    elif a.mode == "subset":
        result = subset_semantics()
    elif a.mode == "cache":
        result = cache_matrix(Path(a.target), a.previous_src)
    else:
        result = cache_worker(a.target, a.gate)
    payload = json.dumps(result, indent=2) + "\n"
    if a.output:
        a.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    if a.mode in ("semantics", "subset") and any(row["mismatches"] for row in result["cases"].values()):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
