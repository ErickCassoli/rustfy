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


# ---- a, b = b, a + b ---------------------------------------------------------

def fib_mod(n: int, m: int) -> int:
    a = 0
    b = 1
    for _ in range(n):
        a, b = b, (a + b) % m
    return a


def gcd(a: int, b: int) -> int:
    while b != 0:
        a, b = b, a % b
    return a


def rotate(a: int, b: int, c: int) -> int:
    a, b, c = b, c, a
    return a * 10000 + b * 100 + c


def right_side_first(a: int, b: int) -> int:
    a, b = b, a
    a, b = a + b, a - b
    return a * 1000 + b


def mixed_kinds(a: int, x: float) -> float:
    a, x = a + 1, x * 2.0
    return a + x


def reverse_copy(v: list[float]) -> list[float]:
    out: list[float] = []
    for k in range(len(v)):
        out.append(v[k])
    i = 0
    j = len(out) - 1
    while i < j:
        out[i], out[j] = out[j], out[i]
        i += 1
        j -= 1
    return out


def insertion_sort(v: list[float]) -> list[float]:
    out: list[float] = []
    for k in range(len(v)):
        out.append(v[k])
    for i in range(1, len(out)):
        j = i
        while j > 0 and out[j - 1] > out[j]:
            out[j - 1], out[j] = out[j], out[j - 1]
            j -= 1
    return out


def store_in_order(v: list[int], i: int) -> list[int]:
    out: list[int] = []
    for k in range(len(v)):
        out.append(v[k])
    out[i], out[i] = out[i] + 1, out[i] + 2
    return out


def index_after_assignment(i: int) -> list[int]:
    out: list[int] = []
    out.append(4)
    out.append(8)
    i, out[i] = 1, out[i]
    return out


def alternate_rows(n: int) -> list[int]:
    prev: list[int] = []
    cur: list[int] = []
    prev.append(1)
    cur.append(2)
    for _ in range(n):
        cur[0] += prev[0]
        prev, cur = cur, prev
    return prev


def swap_with_parameter(a: list[int], n: int) -> list[int]:
    local: list[int] = []
    local.append(5)
    a, local = local, a
    local.append(n)
    return a


def kind_change(a: int, x: float) -> float:
    a, x = x, a
    return a + x


class TupleAssignment(NativeCase):
    def test_fibonacci_and_gcd(self):
        fib = self.native(fib_mod, (10, 1000), (90, 10**9 + 7), (0, 7), (1, 7))
        euclid = self.native(gcd, (12, 18), (17, 5), (0, 9), (9, 0), (2**62, 2**31), (-12, 18), (12, -18))
        self.assertEqual(fib.rustfy_info().fallbacks + euclid.rustfy_info().fallbacks, 0)

    def test_every_right_side_is_evaluated_before_any_store(self):
        self.native(rotate, (1, 2, 3), (5, 5, 5), (-1, 0, 1))
        self.native(right_side_first, (3, 4), (-3, 8))
        self.native(mixed_kinds, (1, 2.5), (-4, -0.0))

    def test_list_element_swaps_and_store_order(self):
        reverse = self.native(reverse_copy, ([1.0, 2.0, 3.0, 4.0],), ([],), ([5.0],), ([math.nan, -0.0, 0.0],))
        sort = self.native(insertion_sort, ([3.0, 1.0, 2.0, -5.5, 0.0],), ([],), ([2.0, 2.0, 1.0],), ([math.inf, -math.inf],))
        same_index = self.native(store_in_order, ([1, 2, 3], 1), ([1, 2, 3], -1), ([4], 0))
        self.assertEqual(same_index([1, 2, 3], 0), [3, 2, 3])
        changed_index = self.native(index_after_assignment, (0,))
        self.assertEqual(changed_index(0), [4, 4])
        for compiled in (reverse, sort, same_index, changed_index):
            self.assertEqual(compiled.rustfy_info().fallbacks, 0)

    def test_index_errors_in_a_swap_match_python(self):
        compiled = self.native(store_in_order, ([1, 2, 3], 1))
        with self.assertRaises(IndexError):
            compiled([1, 2, 3], 7)
        self.assertEqual(compiled.rustfy_info().fallbacks, 1)

    def test_swapping_two_local_lists(self):
        compiled = self.native(alternate_rows, (0,), (1,), (2,), (7,), (40,))
        self.assertEqual(compiled.rustfy_info().fallbacks, 0)

    def test_overflow_in_a_swap_falls_back(self):
        compiled = self.native(fib_mod, (10, 1000))
        modulus = 2**63 - 1  # Two residues can add up to more than i64::MAX.
        self.assertEqual(compiled(200, modulus), fib_mod(200, modulus))
        self.assertEqual(compiled.rustfy_info().fallbacks, 1)

    def test_refused_forms_keep_python_semantics(self):
        data = [1, 2]
        compiled = package.rustfy(swap_with_parameter)
        self.assertEqual(compiled(data, 9), [5])
        self.assertEqual(data, [1, 2, 9])  # the caller's list changed, as in Python
        self.assertEqual(compiled.rustfy_info().backend, "python")
        retyped = package.rustfy(kind_change)
        self.assertTrue(same(kind_change(1, 2.5), retyped(1, 2.5)))
        self.assertEqual(retyped.rustfy_info().backend, "python")


def direct_control_flow(values: list[int]) -> int:
    item = -99
    total = 0
    for item in values:
        if item < 0:
            continue
        if item == 7:
            break
        total += item
    return total * 100 + item


def sum_positive(values: list[float]) -> float:
    total = 0.0
    for value in values:
        if value > 0.0:
            total += value
    return total


def iterate_growing_list(limit: int) -> int:
    items: list[int] = []
    items.append(1)
    total = 0
    for item in items:
        if item < limit:
            items.append(item + 1)
            continue
        total += item
    return total


def iterate_after_rebinding() -> int:
    a: list[int] = []
    b: list[int] = []
    a.append(1)
    a.append(2)
    b.append(10)
    total = 0
    for value in a:
        total += value
        a, b = b, a
    return total


class DirectListIteration(NativeCase):
    def test_integer_loop_keeps_the_last_item_across_break_and_continue(self):
        compiled = self.native(direct_control_flow, ([],), ([1, -2],), ([1, -2, 3, 7, 99],))
        self.assertEqual(compiled([1, -2, 3, 7, 99]), 407)
        self.assertEqual(compiled([1, -2]), 98)
        self.assertEqual(compiled([]), -99)
        self.assertEqual(compiled.rustfy_info().fallbacks, 0)

    def test_float_loop_keeps_special_float_behavior_and_rejects_list_subclasses(self):
        compiled = self.native(sum_positive, ([1.0, -2.0, 3.0],), ([],), ([-0.0, 0.0],))
        self.assertEqual(compiled([-math.inf, math.nan, math.inf]), math.inf)
        self.assertEqual(compiled.rustfy_info().fallbacks, 0)

        class ReplacedIterator(list):
            def __iter__(self):
                return iter([19.0])

        self.assertEqual(compiled(ReplacedIterator([1.0, 2.0])), 19.0)
        self.assertEqual(compiled.rustfy_info().fallbacks, 1)

    def test_appended_items_are_visited_even_after_continue(self):
        compiled = self.native(iterate_growing_list, (0,), (1,), (9,))
        self.assertEqual(compiled(9), 9)
        self.assertEqual(compiled.rustfy_info().fallbacks, 0)

    def test_rebinding_the_iterated_list_preserves_the_original_iterator(self):
        compiled = package.rustfy(iterate_after_rebinding)
        self.assertEqual(compiled(), 3)
        self.assertEqual(compiled.rustfy_info().backend, "python")


if __name__ == "__main__":
    unittest.main()
