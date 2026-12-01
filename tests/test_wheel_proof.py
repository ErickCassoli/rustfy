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


def load_verifier():
    path = Path(__file__).resolve().parents[1] / "tools" / "verify_build_wheel.py"
    spec = importlib.util.spec_from_file_location("verify_build_wheel", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ProcessAuditTests(unittest.TestCase):
    """The audit tolerates pip's own platform probes and nothing that could start Rust."""

    def setUp(self):
        self.verifier = load_verifier()
        self.attempts, self.probes = [], []
        self.audit = self.verifier.make_audit(self.attempts, self.probes, windows=False)

    def popen(self, *command):
        self.audit("subprocess.Popen", (command[0], list(command), None, None))

    def test_pip_linux_platform_probes_are_allowed_and_recorded(self):
        self.popen("lsb_release", "-a")
        self.popen("uname", "-rs")
        self.assertEqual(self.probes, ["lsb_release -a", "uname -rs"])
        self.assertEqual(self.attempts, [])

    def test_rust_tools_and_changed_probes_are_rejected_and_recorded(self):
        rejected = [("cargo", "--version"), ("rustc", "-V"), ("lsb_release", "-a", "--extra"),
                    ("sh", "-c", "cargo build"), ("uname",)]
        for command in rejected:
            with self.subTest(command=command), self.assertRaisesRegex(RuntimeError, "unexpected process"):
                self.popen(*command)
        self.assertEqual([name for _, name in self.attempts], [command[0] for command in rejected])
        self.assertEqual(self.probes, [])

    def test_other_process_events_are_rejected(self):
        for event, arguments in (("os.system", ("cargo build",)), ("os.posix_spawn", ("cargo", ["cargo"], {})),
                                 ("os.exec", ("cargo", ["cargo"], {}))):
            with self.subTest(event=event), self.assertRaises(RuntimeError):
                self.audit(event, arguments)

    def test_events_that_start_no_process_are_ignored(self):
        self.audit("open", ("file.txt", "r", 0))
        self.assertEqual((self.attempts, self.probes), ([], []))

    @unittest.skipUnless(os.name == "nt", "the cmd.exe version probe exists only on Windows")
    def test_windows_version_probe_is_allowed_only_as_cmd_ver(self):
        audit = self.verifier.make_audit(self.attempts, self.probes, windows=True)
        cmd = str(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe")
        audit("subprocess.Popen", (cmd, f'{cmd} /c "ver"', None, None))
        self.assertEqual(self.probes, [f'{cmd} /c "ver"'])
        with self.assertRaises(RuntimeError):
            audit("subprocess.Popen", ("cargo.exe", "cargo.exe --version", None, None))


if __name__ == "__main__":
    unittest.main()
