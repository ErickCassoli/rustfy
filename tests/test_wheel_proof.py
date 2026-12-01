import importlib.util
import os
import sys
import unittest
from pathlib import Path


def load_driver():
    path = Path(__file__).resolve().parents[1] / "tools" / "prove_build_wheel.py"
    spec = importlib.util.spec_from_file_location("prove_build_wheel", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ConsumerEnvironmentTests(unittest.TestCase):
    """The proof is only meaningful if the installing process cannot reach Rust."""

    def setUp(self):
        self.driver = load_driver()
        self.venv = Path("consumer-venv")
        self.base = {
            "PATH": os.pathsep.join([str(Path("rust") / "bin"), str(Path("other") / "bin")]),
            "CARGO_HOME": "cargo-home",
            "RUSTUP_HOME": "rustup-home",
            "RUSTFY_CARGO": "cargo-path",
            "RUSTFY_CACHE_DIR": "builder-cache",
            "PYTHONPATH": "extra-modules",
            "UNRELATED": "kept",
        }
        self.env = self.driver.consumer_environment(
            self.base, self.venv, home=Path("clean-home"), cache=Path("empty-cache")
        )

    def test_rust_variables_are_removed_and_others_kept(self):
        for name in ("CARGO_HOME", "RUSTUP_HOME", "RUSTFY_CARGO", "PYTHONPATH"):
            self.assertNotIn(name, self.env)
        self.assertEqual(self.env["UNRELATED"], "kept")

    def test_path_has_only_the_venv_and_system_directories(self):
        entries = self.env["PATH"].split(os.pathsep)
        self.assertEqual(entries[0], str(self.driver.venv_python(self.venv).parent))
        self.assertEqual(entries[1:], self.driver.system_path_entries())
        for entry in self.base["PATH"].split(os.pathsep):
            self.assertNotIn(entry, entries)

    def test_home_and_cache_point_to_the_given_empty_paths(self):
        home_variable = "USERPROFILE" if os.name == "nt" else "HOME"
        self.assertEqual(self.env[home_variable], str(Path("clean-home")))
        self.assertEqual(self.env["RUSTFY_CACHE_DIR"], str(Path("empty-cache")))
        self.assertNotIn("builder-cache", self.env.values())

    def test_input_environment_is_not_modified(self):
        self.assertEqual(self.base["CARGO_HOME"], "cargo-home")
        self.assertEqual(self.base["RUSTFY_CACHE_DIR"], "builder-cache")

    def test_venv_python_location_follows_the_platform_layout(self):
        expected = Path("v") / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
        self.assertEqual(self.driver.venv_python(Path("v")), expected)


if __name__ == "__main__":
    unittest.main()
