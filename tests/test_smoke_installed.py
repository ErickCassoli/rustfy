import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

from rustfy._compiler import compile_function


SMOKE_PATH = Path(__file__).resolve().parents[1] / "tools" / "smoke_installed.py"
needs_tools = unittest.skipUnless(SMOKE_PATH.exists(), "tools/ is not part of the sdist")


def load_smoke():
    path = SMOKE_PATH
    spec = importlib.util.spec_from_file_location("smoke_installed", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def touch(directory, *names):
    for name in names:
        (Path(directory) / name).write_bytes(b"")


@needs_tools
class FindDistributionTests(unittest.TestCase):
    def setUp(self):
        self.smoke = load_smoke()

    def test_version_comes_from_the_file_name(self):
        for name, version in (("rustfy-0.1.2-py3-none-any.whl", "0.1.2"), ("rustfy-0.1.2.tar.gz", "0.1.2"),
                              ("rustfy-0.2.0rc1-py3-none-any.whl", "0.2.0rc1"), ("rustfy-0.1.1+local.1.tar.gz", "0.1.1+local.1")):
            with self.subTest(name=name):
                self.assertEqual(self.smoke.distribution_version(Path(name)), version)

    def test_the_requested_kind_is_selected_and_other_projects_are_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            touch(directory, "rustfy-0.1.2-py3-none-any.whl", "rustfy-0.1.2.tar.gz",
                  "other-1.0-py3-none-any.whl", "other-1.0.tar.gz", "SHA256SUMS.txt")
            self.assertEqual(self.smoke.find_distribution(Path(directory), "wheel").name, "rustfy-0.1.2-py3-none-any.whl")
            self.assertEqual(self.smoke.find_distribution(Path(directory), "sdist").name, "rustfy-0.1.2.tar.gz")

    def test_missing_or_ambiguous_files_are_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            touch(directory, "other-1.0-py3-none-any.whl")
            with self.assertRaisesRegex(SystemExit, "no rustfy"):
                self.smoke.find_distribution(Path(directory), "wheel")
            touch(directory, "rustfy-0.1.2-py3-none-any.whl", "rustfy-0.1.3-py3-none-any.whl")
            with self.assertRaisesRegex(SystemExit, "more than one"):
                self.smoke.find_distribution(Path(directory), "wheel")


@needs_tools
class SmokeProgramTests(unittest.TestCase):
    """The installed package must run the new subset in Rust, so the kernels must be in that subset."""

    def setUp(self):
        self.smoke = load_smoke()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        path = Path(self.directory.name) / "kernels.py"
        path.write_text(self.smoke.KERNELS, encoding="utf-8")
        spec = importlib.util.spec_from_file_location("smoke_kernels", path)
        self.kernels = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.kernels
        spec.loader.exec_module(self.kernels)

    def test_every_kernel_compiles_to_rust(self):
        names = self.smoke.KERNEL_NAMES
        self.assertGreaterEqual(len(names), 6)
        for name in names:
            with self.subTest(kernel=name):
                compile_function(getattr(self.kernels, name).__wrapped__)

    def test_the_kernels_cover_each_feature_added_in_this_release(self):
        source = self.smoke.KERNELS
        for feature in ("for value in values", "+= 1", "a, b = b,", "tuple[float, float]", "text: str", "-> array"):
            with self.subTest(feature=feature):
                self.assertIn(feature, source)

    def test_python_results_of_the_kernels_are_what_the_checks_expect(self):
        expected = self.smoke.EXPECTED
        for name, (args, value) in expected.items():
            with self.subTest(kernel=name):
                self.assertEqual(getattr(self.kernels, name).__wrapped__(*args), value)


if __name__ == "__main__":
    unittest.main()
