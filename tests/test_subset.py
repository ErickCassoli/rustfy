"""Tests for the wider native subset. Each feature was written test-first."""

import math
import sys
import unittest
from unittest.mock import patch

import rustfy as package


def same(a, b):
    """Exact equality: same types, same float bits for zeros, NaN equals NaN."""
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        return (a == b and math.copysign(1.0, a) == math.copysign(1.0, b)) or (a != a and b != b)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


class NativeCase(unittest.TestCase):
    def native(self, function, *calls, verify=True):
        """Decorate, run each call against plain Python, and require the Rust backend."""
        compiled = package.rustfy(verify=verify)(function)
        for args in calls:
            expected = function(*args)
            actual = compiled(*args)
            self.assertTrue(same(expected, actual), (function.__name__, args, expected, actual))
        info = compiled.rustfy_info()
        self.assertEqual(info.backend, "rust", f"{function.__name__}: {info.reason}")
        return compiled

    def refused(self, function, text):
        compiled = package.rustfy(function)
        compiled_call = compiled
        info = None
        try:
            compiled_call(*self.sample_args(function))
        except Exception:
            pass
        info = compiled.rustfy_info()
        self.assertEqual(info.backend, "python", function.__name__)
        self.assertIn(text, info.reason or "")

    @staticmethod
    def sample_args(function):
        return getattr(function, "sample", ())


# ---- v[i] op= x --------------------------------------------------------------

def histogram(values: list[int], bins: int) -> list[int]:
    counts: list[int] = []
    for _ in range(bins):
        counts.append(0)
    for i in range(len(values)):
        counts[values[i] % bins] += 1
    return counts


def float_updates(values: list[float], i: int, k: float) -> list[float]:
    out: list[float] = []
    for j in range(len(values)):
        out.append(values[j])
    out[i] += 1.5
    out[i] *= k
    out[i] -= 0.25
    out[i] /= 3.0
    return out


def int_updates(values: list[int], i: int, d: int) -> list[int]:
    out: list[int] = []
    for j in range(len(values)):
        out.append(values[j])
    out[i] += d
    out[i] *= 3
    out[i] -= 7
    out[i] //= d
    out[i] %= 5
    return out


def convolve(a: list[float], b: list[float]) -> list[float]:
    out: list[float] = []
    for _ in range(len(a) + len(b) - 1):
        out.append(0.0)
    for i in range(len(a)):
        for j in range(len(b)):
            out[i + j] += a[i] * b[j]
    return out


def update_parameter(values: list[int]) -> list[int]:
    values[0] += 1
    return values


class SubscriptAugmentedAssignment(NativeCase):
    def test_counting_matches_python(self):
        compiled = self.native(
            histogram, ([5, 7, 5, 1, 9], 4), ([], 3), ([0], 1), ([10**6, 3, 3], 7), ([-1, -2, -3], 4))
        self.assertEqual(compiled.rustfy_info().fallbacks, 0)

    def test_every_float_operator(self):
        compiled = self.native(
            float_updates, ([1.0, 2.0, 3.0], 1, 2.0), ([1.0, 2.0, 3.0], -1, 0.5), ([-0.0], 0, 1.0))
        for values, i, k in [([math.inf, 1.0], 0, 2.0), ([math.nan], 0, 1.0), ([1.0], 0, -0.0), ([1e308], 0, 10.0)]:
            self.assertTrue(same(float_updates(values, i, k), compiled(values, i, k)), (values, i, k))
        self.assertEqual(compiled.rustfy_info().fallbacks, 0)

    def test_every_integer_operator_and_floor_semantics(self):
        compiled = self.native(int_updates, ([5, 6, 7], 1, 2), ([-9, 4], 0, 3), ([-9, 4], -1, -4))
        self.assertTrue(same(int_updates([-100, 1], 0, 7), compiled([-100, 1], 0, 7)))
        self.assertEqual(compiled.rustfy_info().fallbacks, 0)

    def test_errors_fall_back_and_raise_like_python(self):
        compiled = self.native(int_updates, ([5, 6, 7], 1, 2))
        for args, error in [(([1, 2], 5, 2), IndexError), (([1, 2], 0, 0), ZeroDivisionError)]:
            with self.assertRaises(error):
                compiled(*args)
        self.assertEqual(compiled.rustfy_info().fallbacks, 2)
        self.assertEqual(compiled([8, 9], 0, 3), int_updates([8, 9], 0, 3))
        self.assertEqual(compiled.rustfy_info().backend, "rust")

    def test_overflow_falls_back_to_python_integers(self):
        compiled = self.native(int_updates, ([5, 6, 7], 1, 2))
        big = [2**63 - 1, 1]
        self.assertTrue(same(int_updates(big, 0, 2), compiled(big, 0, 2)))
        self.assertGreaterEqual(compiled.rustfy_info().fallbacks, 1)

    def test_convolution(self):
        a = [1.0, 2.0, 3.0, -4.5]
        b = [0.5, -1.0, 2.0]
        compiled = self.native(convolve, (a, b), (a, b), (a, b))
        self.assertTrue(same(convolve([0.1] * 40, [0.3] * 25), compiled([0.1] * 40, [0.3] * 25)))

    def test_parameters_stay_read_only(self):
        compiled = package.rustfy(update_parameter)
        data = [1, 2]
        self.assertEqual(compiled(data), [2, 2])
        self.assertEqual(data, [2, 2])  # Python mutated the caller's list: Rust must not run this
        self.assertEqual(compiled.rustfy_info().backend, "python")


if __name__ == "__main__":
    unittest.main()
