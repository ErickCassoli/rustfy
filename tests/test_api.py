from dataclasses import replace
import importlib.machinery
import inspect
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import rustfy as package


def window_mean(prices: list[float], width: int) -> list[float]:
    output: list[float] = []
    for end in range(width - 1, len(prices)):
        total = 0.0
        for index in range(end - width + 1, end + 1):
            total += prices[index]
        output.append(total / width)
    return output


def limits(x: int, y: int) -> int:
    return abs(x) + y


def division(x: int, y: int) -> int:
    return 10 * (x // y) + (x % y)


def pick(values: list[float], i: int) -> float:
    return values[i]


def numeric(x: float, count: int, keep: bool = True) -> float:
    value = 0.0
    while count > 0 and keep:
        value = max(value, math.sqrt(abs(x))) + pow(x, 2.0)
        count -= 1
    return min(value, 25.0) if keep else -x


def down(start: int, stop: int, step: int) -> int:
    total = 0
    for index in range(start, stop, step):
        total += index
    return total


def add_one(value: int) -> int:
    return value + 1


def negate_float(value: float) -> float:
    return -value


def difference(first: int, second: int) -> int:
    return first - second


def unsupported(value: int) -> set[int]:
    return {value}


def mixed(a: int, b: float) -> bool:
    return a < b


class RustfyTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(callable(getattr(package, "rustfy", None)), "missing rustfy decorator")

    def test_alias_and_rolling_window_execute_pyo3(self):
        self.assertIs(package.rustify, package.rustfy)
        compiled = package.rustify(verify=True)(window_mean)
        for _ in range(3):
            self.assertEqual(compiled([2.0, 6.0, 4.0, 10.0], width=2), [4.0, 5.0, 7.0])
        info = compiled.rustfy_info()
        self.assertEqual(info.backend, "rust", info.reason)
        self.assertEqual(info.matches, 3)
        self.assertTrue(any(info.artifact.name.endswith(s) for s in importlib.machinery.EXTENSION_SUFFIXES))

    def test_integer_overflow_uses_python_even_after_native_call(self):
        compiled = package.rustfy(limits)
        self.assertEqual(compiled(-5, 7), 12)
        self.assertEqual(compiled.rustfy_info().backend, "rust", compiled.rustfy_info().reason)
        self.assertEqual(compiled(-(2**63), 1), 2**63 + 1)
        self.assertEqual(compiled(2**63 - 1, 1), 2**63)
        self.assertEqual(compiled.rustfy_info().fallbacks, 2)
        self.assertEqual(compiled(2**100, 2), 2**100 + 2)
        self.assertEqual(compiled.rustfy_info().backend, "rust")

    def test_python_floor_division_for_signed_integers(self):
        compiled = package.rustfy(verify=True)(division)
        self.assertEqual(compiled(-3, 2), -19)
        self.assertEqual(compiled(3, -2), -21)
        with self.assertRaises(ZeroDivisionError):
            compiled(4, 0)
        self.assertEqual(compiled.rustfy_info().backend, "rust", compiled.rustfy_info().reason)

    def test_negative_index_and_out_of_bounds(self):
        compiled = package.rustfy(pick)
        self.assertEqual(compiled([2.0, 9.0], -1), 9.0)
        self.assertEqual(compiled.rustfy_info().backend, "rust", compiled.rustfy_info().reason)
        with self.assertRaises(IndexError):
            compiled([2.0], -(2**63))
        self.assertEqual(compiled.rustfy_info().fallbacks, 1)
        self.assertEqual(compiled([123, 2.0], 0), 123)
        self.assertEqual(compiled.rustfy_info().fallbacks, 2)

    def test_math_and_keyword_defaults(self):
        compiled = package.rustfy(verify=True)(numeric)
        self.assertEqual(compiled(-4.0, count=2), 25.0)
        self.assertEqual(compiled(-4.0, 4, keep=False), 4.0)
        self.assertEqual(compiled(2.0, 0), 0.0)
        self.assertEqual(compiled.rustfy_info().backend, "rust", compiled.rustfy_info().reason)
        self.assertEqual(compiled.rustfy_info().matches, 3)

    def test_nonunit_ranges_and_zero_step(self):
        compiled = package.rustfy(down)
        self.assertEqual(compiled(5, -2, -2), 8)
        self.assertEqual(compiled.rustfy_info().backend, "rust", compiled.rustfy_info().reason)
        self.assertEqual(compiled(2**63 - 3, 2**63 - 1, 3), 2**63 - 3)
        with self.assertRaises(ValueError):
            compiled(1, 5, 0)

    def test_mixed_large_integer_comparison_matches_python(self):
        compiled = package.rustfy(mixed)
        self.assertTrue(compiled(6, 8.0))
        self.assertEqual(compiled.rustfy_info().backend, "rust", compiled.rustfy_info().reason)
        self.assertTrue(compiled(2**53 + 3, float(2**53 + 4)))

    def test_custom_signature_cannot_reorder_native_arguments(self):
        compiled = package.rustfy(difference)
        self.assertEqual(compiled(first=8, second=3), 5)
        self.assertEqual(compiled.rustfy_info().backend, "rust", compiled.rustfy_info().reason)
        original = inspect.signature(difference)
        reordered = original.replace(parameters=reversed(tuple(original.parameters.values())))
        with patch.object(difference, "__signature__", reordered, create=True):
            self.assertEqual(compiled(first=8, second=3), 5)
        self.assertEqual(compiled.rustfy_info().fallbacks, 1)

    def test_unsupported_ast_uses_python(self):
        compiled = package.rustfy(unsupported)
        self.assertEqual(compiled(7), {7})
        self.assertEqual(compiled.rustfy_info().backend, "python")
        self.assertTrue(compiled.rustfy_info().reason.startswith("unsupported"))

    def test_shadow_mismatch_stays_in_python(self):
        from rustfy import _build

        original = _build.prepare

        def wrong_native(*args, **kwargs):
            return replace(original(*args, **kwargs), function=lambda value: 100)

        with patch.object(_build, "prepare", side_effect=wrong_native):
            compiled = package.rustfy(verify=True)(add_one)
            self.assertEqual(compiled(1), 2)
            self.assertEqual(compiled(8), 9)
        info = compiled.rustfy_info()
        self.assertEqual(info.backend, "python", info.reason)
        self.assertIn("mismatch", info.reason)
        self.assertEqual((info.checks, info.matches), (1, 0))

    def test_shadow_rejects_opposite_signed_zeros(self):
        from rustfy import _build

        original = _build.prepare

        def wrong_sign(*args, **kwargs):
            return replace(original(*args, **kwargs), function=lambda value: 0.0)

        with patch.object(_build, "prepare", side_effect=wrong_sign):
            compiled = package.rustfy(verify=True)(negate_float)
            self.assertEqual(math.copysign(1.0, compiled(0.0)), -1.0)
            self.assertEqual(compiled(4.0), -4.0)
        info = compiled.rustfy_info()
        self.assertEqual((info.backend, info.checks, info.matches, info.fallbacks),
                         ("python", 1, 0, 2))
        self.assertIn("mismatch", info.reason)

    def test_build_failure_uses_python(self):
        with tempfile.TemporaryDirectory() as cache_dir:
            with patch.dict(os.environ, {
                "RUSTFY_CACHE_DIR": cache_dir,
                "RUSTFY_CARGO": str(Path(cache_dir) / "missing-cargo"),
            }):
                compiled = package.rustfy(add_one)
                self.assertEqual(compiled(8), 9)
                self.assertEqual(compiled.rustfy_info().backend, "python")
                self.assertIn("build failed", compiled.rustfy_info().reason)
                self.assertFalse(any(Path(cache_dir).glob("*/rf_*.*")))

    def test_cache_reused_in_a_new_process_without_cargo(self):
        script = (
            "import json,runpy,rustfy; "
            f"namespace=runpy.run_path({str(Path(__file__).resolve())!r}); "
            "fn=rustfy.rustfy(namespace['add_one']); result=fn(18); "
            "info=fn.rustfy_info(); "
            "assert info.backend=='rust', info.reason; "
            "print(json.dumps([result,info.cache_hit,str(info.artifact)]))"
        )
        with tempfile.TemporaryDirectory() as cache_dir:
            env = dict(os.environ, RUSTFY_CACHE_DIR=cache_dir)
            command = [sys.executable, "-c", script]
            fresh = json.loads(subprocess.check_output(command, env=env, text=True))
            env["RUSTFY_CARGO"] = str(Path(cache_dir) / "missing-cargo")
            reused = json.loads(subprocess.check_output(command, env=env, text=True))
            self.assertEqual(fresh[:2], [19, False])
            self.assertEqual(reused[:2], [19, True])
            self.assertEqual(reused[2], fresh[2])
            artifact = Path(fresh[2])
            rebuild_env = dict(os.environ, RUSTFY_CACHE_DIR=cache_dir)
            for damage in ("missing", "empty"):
                with self.subTest(damage=damage):
                    if damage == "missing":
                        artifact.unlink(missing_ok=True)
                    else:
                        artifact.write_bytes(b"")
                    repair = subprocess.run(command, env=rebuild_env, capture_output=True,
                                            text=True, check=False)
                    self.assertEqual(repair.returncode, 0, repair.stderr)
                    self.assertEqual(json.loads(repair.stdout), fresh)
                    self.assertEqual(json.loads(subprocess.check_output(command, env=env, text=True)),
                                     reused)

    def test_benchmark_cli_reports_verified_result(self):
        script = (
            "from rustfy import rustfy\n"
            "@rustfy(verify=True)\n"
            "def square(x: int) -> int:\n"
            "    return x * x\n"
            "BENCHMARK = square\n"
            "def benchmark_cases():\n"
            "    yield 2, (2,)\n"
            "    yield 10, (10,)\n"
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "case.py"
            path.write_text(script, encoding="utf-8")
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            run = subprocess.run(
                [sys.executable, "-m", "rustfy", "bench", str(path), "--repeats", "2"],
                env=env, capture_output=True, encoding="utf-8", check=False,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertEqual(run.stdout.count("✓ 100% match (3/3)"), 2)
            self.assertIn("Speedup", run.stdout)
            self.assertIn("Build", run.stdout)
            self.assertIn("Crossover", run.stdout)


if __name__ == "__main__":
    unittest.main()
