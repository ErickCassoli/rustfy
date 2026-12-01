import unittest

from rustfy import rustfy
from test_subset import NativeCase


def character_count(text: str) -> int:
    total = 0
    for char in text:
        if char in "a\u00e9\U0001f642":
            total += 1
        elif char == "\0":
            total += 10
    return total


def equal_at(left: str, right: str, index: int) -> bool:
    return left[index] == right[index]


def check_index_before_empty_membership(text: str, index: int) -> bool:
    return text[index] not in ""


def length(text: str) -> int:
    return len(text)


def text_less(left: str, right: str) -> bool:
    return left < right


def echo_text(text: str) -> str:
    return text


class NativeText(NativeCase):
    def test_iterates_unicode_code_points_including_nul(self):
        compiled = self.native(character_count, ("",), ("banana",), ("\U0001f642\0a\u00e9e\u0301",))
        self.assertEqual(compiled("\U0001f642\0a\u00e9e\u0301"), 13)
        self.assertEqual(compiled.rustfy_info().matches, 3)
        self.assertEqual(compiled.rustfy_info().fallbacks, 0)

    def test_indexing_negative_indices_and_out_of_range_match_python(self):
        smiling = "\U0001f642"
        compiled = self.native(equal_at, (smiling + "x", smiling + "y", -2), ("\u00e9", "e\u0301", 0), ("a", "a", 0))
        self.assertTrue(compiled(smiling + "x", smiling + "y", -2))
        with self.assertRaises(IndexError):
            compiled("", "x", 0)
        with self.assertRaises(IndexError):
            compiled(smiling, "", -1)
        self.assertEqual(compiled.rustfy_info().fallbacks, 2)
        self.assertEqual(compiled.rustfy_info().backend, "rust")

    def test_empty_literal_still_checks_the_character_index(self):
        compiled = self.native(check_index_before_empty_membership, ("a", 0))
        with self.assertRaises(IndexError):
            compiled("a", 1)
        self.assertEqual(compiled.rustfy_info().fallbacks, 1)

    def test_exact_string_guard_keeps_python_surrogates_and_subclasses(self):
        class CustomLength(str):
            def __len__(self):
                return 12

        compiled = self.native(length, ("",), ("\U0001f642\u00e9\0",), ("e\u0301",))
        self.assertEqual(compiled("a\ud800\udfff"), 3)
        self.assertEqual(compiled(CustomLength("a")), 12)
        self.assertEqual(compiled("xyz"), 3)
        self.assertEqual(compiled.rustfy_info().fallbacks, 2)

    def test_string_order_is_unicode_code_point_order(self):
        compiled = self.native(text_less, ("a", "aa"), ("\ue000", "\U00010000"), ("z", "a"))
        self.assertTrue(compiled("\ue000", "\U00010000"))
        self.assertEqual(compiled.rustfy_info().fallbacks, 0)

    def test_string_return_stays_in_python(self):
        compiled = rustfy(echo_text)
        self.assertEqual(compiled("cora\u00e7\u00e3o"), "cora\u00e7\u00e3o")
        self.assertEqual(compiled.rustfy_info().backend, "python")


if __name__ == "__main__":
    unittest.main()
