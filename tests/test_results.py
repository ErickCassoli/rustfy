from array import array
import math
import unittest
from unittest.mock import patch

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


def scale_as_array(values: list[float], coefficient: float) -> array:
    output: list[float] = []
    for value in values:
        output.append(value * coefficient)
    return array("d", output)


def copy_as_array(values: list[float]) -> "array":
    return array("d", values)


def as_float32(values: list[float]) -> array:
    return array("f", values)


class DoubleArrayReturn(NativeCase):
    def test_explicit_array_result_verifies_and_preserves_double_values(self):
        compiled = rustfy(verify=True)(scale_as_array)
        for values in ([], [3.0, -5.0], [0.0, -0.0]):
            actual = compiled(values, 2.0)
            self.assertIs(type(actual), array)
            self.assertEqual(actual.typecode, "d")
            self.assertTrue(same(actual.tolist(), scale_as_array(values, 2.0).tolist()))
        nonfinite = compiled([math.nan, math.inf, -math.inf], 2.0)
        self.assertTrue(same(nonfinite.tolist(), [math.nan, math.inf, -math.inf]))
        info = compiled.rustfy_info()
        self.assertEqual((info.backend, info.matches, info.fallbacks), ("rust", 3, 0), info)

    def test_exact_list_guard_keeps_array_result_on_fallback(self):
        compiled = rustfy(verify=True)(copy_as_array)
        for _ in range(3):
            self.assertEqual(compiled([1.0, 2.0]), array("d", [1.0, 2.0]))
        self.assertEqual(compiled([1, -2]), array("d", [1.0, -2.0]))
        self.assertEqual(compiled([2.0]), array("d", [2.0]))
        info = compiled.rustfy_info()
        self.assertEqual((info.backend, info.matches, info.fallbacks), ("rust", 3, 1), info)

    def test_constructor_rebinding_falls_back_to_the_original_function(self):
        compiled = rustfy(copy_as_array)
        self.assertEqual(compiled([1.0]), array("d", [1.0]))
        with patch.dict(copy_as_array.__globals__, {"array": lambda code, values: (code, values)}):
            self.assertEqual(compiled([1.0]), ("d", [1.0]))
        self.assertEqual(compiled([1.0]), array("d", [1.0]))
        info = compiled.rustfy_info()
        self.assertEqual((info.backend, info.fallbacks), ("rust", 1), info)

    def test_other_typecodes_run_in_python(self):
        compiled = rustfy(as_float32)
        self.assertEqual(compiled([1.25]), array("f", [1.25]))
        self.assertEqual(compiled.rustfy_info().backend, "python")


if __name__ == "__main__":
    unittest.main()
