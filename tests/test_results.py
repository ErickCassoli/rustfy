import math
import unittest

from rustfy import rustfy
from test_subset import NativeCase, same


def stats(values: list[float]) -> "tuple[int, float, bool]":
    total = 0.0
    for value in values:
        total += value
    return len(values), total, total > 0.0


def reciprocal_and_size(values: list[float]) -> tuple[float, int]:
    return 1.0 / values[0], len(values)


def negate_and_wrap(value: float) -> tuple[float]:
    return (-value,)


def variable_tuple(n: int) -> tuple[int, ...]:
    return (n,) * n


class TupleReturn(NativeCase):
    def test_fixed_tuple_preserves_mixed_scalar_types_and_verifies(self):
        compiled = self.native(stats, ([],), ([2.0, -1.0],), ([-10.0],))
        self.assertEqual(compiled([2.0, -1.0]), (2, 1.0, True))
        self.assertTrue(same(compiled([math.nan]), (1, math.nan, False)))
        self.assertEqual(compiled.rustfy_info().matches, 3)
        self.assertEqual(compiled.rustfy_info().fallbacks, 0)

    def test_return_keeps_signed_zero_in_singleton_tuple(self):
        compiled = self.native(negate_and_wrap, (0.0,), (-0.0,), (3.0,))
        self.assertEqual(math.copysign(1.0, compiled(0.0)[0]), -1.0)
        self.assertEqual(compiled.rustfy_info().matches, 3)

    def test_tuple_expression_errors_fall_back_per_call(self):
        compiled = self.native(reciprocal_and_size, ([2.0],))
        with self.assertRaises(IndexError):
            compiled([])
        with self.assertRaises(ZeroDivisionError):
            compiled([0.0])
        self.assertEqual(compiled([4.0, 2.0]), (0.25, 2))
        self.assertEqual(compiled.rustfy_info().fallbacks, 2)
        self.assertEqual(compiled.rustfy_info().backend, "rust")

    def test_variable_length_tuple_runs_in_python(self):
        compiled = rustfy(variable_tuple)
        self.assertEqual(compiled(3), (3, 3, 3))
        self.assertEqual(compiled.rustfy_info().backend, "python")


if __name__ == "__main__":
    unittest.main()
