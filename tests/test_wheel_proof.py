import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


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


def elf(machine):
    return b"\x7fELF" + bytes([2, 1, 1]) + bytes(9) + (3).to_bytes(2, "little") + machine.to_bytes(2, "little")


def pe(machine):
    return b"MZ" + bytes(0x3A) + (0x80).to_bytes(4, "little") + bytes(0x40) + b"PE\0\0" + machine.to_bytes(2, "little")


def macho(cpu):
    return b"\xcf\xfa\xed\xfe" + cpu.to_bytes(4, "little") + bytes(24)


def fat_macho(*cpus):
    entries = b"".join(cpu.to_bytes(4, "big") + bytes(16) for cpu in cpus)
    return b"\xca\xfe\xba\xbe" + len(cpus).to_bytes(4, "big") + entries


X86_64, ARM64 = 0x01000007, 0x0100000C


class NativeArchitectureTests(unittest.TestCase):
    """A wheel tag must not promise more CPU architectures than its binary holds."""

    def setUp(self):
        self.driver = load_driver()

    def test_headers_of_the_three_platforms_are_recognized(self):
        cases = [
            (elf(0x3E), {"x86_64"}), (elf(0xB7), {"arm64"}),
            (pe(0x8664), {"x86_64"}), (pe(0xAA64), {"arm64"}),
            (macho(X86_64), {"x86_64"}), (macho(ARM64), {"arm64"}),
            (fat_macho(X86_64, ARM64), {"x86_64", "arm64"}),
        ]
        for data, expected in cases:
            with self.subTest(header=data[:4]):
                self.assertEqual(self.driver.extension_architectures(data), frozenset(expected))

    def test_unknown_or_truncated_files_name_no_architecture(self):
        for data in (b"", b"not a native file", b"\x7fELF", b"MZ" + bytes(10)):
            self.assertEqual(self.driver.extension_architectures(data), frozenset())

    def test_platform_tags_claim_their_architectures(self):
        claims = {
            "demo-0.0.1-cp314-cp314-macosx_11_0_universal2.whl": {"x86_64", "arm64"},
            "demo-0.0.1-cp314-cp314-macosx_11_0_arm64.whl": {"arm64"},
            "demo-0.0.1-cp314-cp314-win_amd64.whl": {"x86_64"},
            "demo-0.0.1-cp314-cp314-linux_x86_64.whl": {"x86_64"},
            "demo-0.0.1-cp314-cp314-manylinux_2_28_aarch64.whl": {"arm64"},
            "demo-0.0.1-py3-none-any.whl": set(),
        }
        for name, expected in claims.items():
            with self.subTest(wheel=name):
                self.assertEqual(self.driver.claimed_architectures(name), frozenset(expected))

    def test_tag_that_claims_more_than_the_binary_is_reported(self):
        thin = {"pkg/rf.so": frozenset({"arm64"})}
        problem = self.driver.tag_overclaim("demo-0.0.1-cp314-cp314-macosx_11_0_universal2.whl", thin)
        self.assertIn("pkg/rf.so", problem)
        self.assertIn("x86_64", problem)
        self.assertIsNone(self.driver.tag_overclaim("demo-0.0.1-cp314-cp314-macosx_11_0_arm64.whl", thin))
        fat = {"pkg/rf.so": frozenset({"arm64", "x86_64"})}
        self.assertIsNone(self.driver.tag_overclaim("demo-0.0.1-cp314-cp314-macosx_11_0_universal2.whl", fat))
        self.assertIsNone(self.driver.tag_overclaim("demo-0.0.1-py3-none-any.whl", {}))

    def test_unrecognized_binary_cannot_back_a_tag(self):
        problem = self.driver.tag_overclaim("demo-0.0.1-cp314-cp314-win_amd64.whl", {"pkg/rf.pyd": frozenset()})
        self.assertIn("pkg/rf.pyd", problem)

    def test_universal2_python_is_tagged_for_the_architecture_cargo_builds(self):
        with patch("sys.platform", "darwin"), patch("platform.machine", return_value="arm64"), \
                patch("sysconfig.get_platform", return_value="macosx-11.0-universal2"):
            self.assertEqual(self.driver.host_platform_override(), {"_PYTHON_HOST_PLATFORM": "macosx-11.0-arm64"})
        with patch("sys.platform", "darwin"), patch("platform.machine", return_value="x86_64"), \
                patch("sysconfig.get_platform", return_value="macosx-10.13-universal2"):
            self.assertEqual(self.driver.host_platform_override(), {"_PYTHON_HOST_PLATFORM": "macosx-10.13-x86_64"})

    def test_other_platforms_keep_their_own_tag(self):
        with patch("sys.platform", "darwin"), patch("platform.machine", return_value="arm64"), \
                patch("sysconfig.get_platform", return_value="macosx-11.0-arm64"):
            self.assertEqual(self.driver.host_platform_override(), {})
        with patch("sys.platform", "linux"), patch("sysconfig.get_platform", return_value="linux-x86_64"):
            self.assertEqual(self.driver.host_platform_override(), {})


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
