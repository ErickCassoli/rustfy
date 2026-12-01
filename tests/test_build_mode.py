import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rustfy import _build, rustfy


def total_energy(samples: list[float]) -> float:
    total = 0.0
    for sample in samples:
        total += sample * sample
    return total


def count_words(text: str) -> int:
    return len(text.split())


class BuildModeTests(unittest.TestCase):
    def test_missing_binary_falls_back_without_calling_the_builder(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "unused"
            with patch.dict("os.environ", {"RUSTFY_CACHE_DIR": str(cache)}), patch.object(_build, "prepare") as prepare:
                compiled = rustfy(mode="build", verify=True)(total_energy)
                self.assertEqual(compiled([1.0, 2.0, 3.0]), 14.0)
                self.assertEqual(compiled([4.0]), 16.0)
                info = compiled.rustfy_info()
                self.assertEqual((info.backend, info.fallbacks, info.build_seconds), ("python", 2, 0.0))
                self.assertIn("prebuilt", info.reason or "")
                self.assertFalse(cache.exists())
                prepare.assert_not_called()

    def test_unsupported_syntax_preserves_python_result(self):
        compiled = rustfy(mode="build")(count_words)
        self.assertEqual(compiled("a\tb  c"), 3)
        self.assertEqual(compiled.rustfy_info().backend, "python")
        self.assertIn("unsupported", compiled.rustfy_info().reason or "")

    def test_invalid_mode_is_rejected_at_decoration(self):
        with self.assertRaisesRegex(ValueError, "mode"):
            rustfy(total_energy, mode="background")


if __name__ == "__main__":
    unittest.main()
