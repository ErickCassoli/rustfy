import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

WHEEL = "rustfy_build_demo-0.0.1-cp314-cp314-manylinux_2_28_x86_64.whl"
IMAGE = "quay.io/pypa/manylinux_2_28_x86_64"


def load_manylinux():
    path = Path(__file__).resolve().parents[1] / "tools" / "prove_manylinux_wheel.py"
    spec = importlib.util.spec_from_file_location("prove_manylinux_wheel", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class CibuildwheelSettingsTests(unittest.TestCase):
    def setUp(self):
        self.proof = load_manylinux()
        self.base = {"KEEP": "1", "CIBW_TEST_COMMAND": "pytest", "CIBW_REPAIR_WHEEL_COMMAND_LINUX": "true",
                     "CIBW_BUILD": "cp39-*", "CIBW_ENVIRONMENT_LINUX": "X=1"}
        self.env = self.proof.cibuildwheel_environment(self.base, ["cp310", "cp314"], "x86_64", IMAGE)

    def test_only_the_requested_pythons_are_built_for_the_host_architecture(self):
        self.assertEqual(self.env["CIBW_BUILD"], "cp310-manylinux_x86_64 cp314-manylinux_x86_64")
        self.assertEqual(self.env["CIBW_ARCHS_LINUX"], "x86_64")
        self.assertEqual(self.env["CIBW_MANYLINUX_X86_64_IMAGE"], IMAGE)
        self.assertEqual(self.env["KEEP"], "1")

    def test_rust_exists_only_while_the_wheel_is_built(self):
        self.assertIn("rustup", self.env["CIBW_BEFORE_ALL_LINUX"])
        self.assertIn("$HOME/.cargo/bin", self.env["CIBW_ENVIRONMENT_LINUX"])
        self.assertIn("PIP_FIND_LINKS=/project/_deps", self.env["CIBW_ENVIRONMENT_LINUX"])

    def test_inherited_settings_that_change_testing_or_repair_are_dropped(self):
        self.assertNotIn("CIBW_TEST_COMMAND", self.env)
        self.assertNotIn("CIBW_REPAIR_WHEEL_COMMAND_LINUX", self.env)
        self.assertEqual(self.base["CIBW_TEST_COMMAND"], "pytest")

    def test_the_aarch64_image_variable_follows_the_architecture(self):
        env = self.proof.cibuildwheel_environment({}, ["cp314"], "aarch64", "quay.io/pypa/manylinux_2_28_aarch64")
        self.assertEqual(env["CIBW_MANYLINUX_AARCH64_IMAGE"], "quay.io/pypa/manylinux_2_28_aarch64")
        self.assertNotIn("CIBW_MANYLINUX_X86_64_IMAGE", env)


class CleanContainerTests(unittest.TestCase):
    def setUp(self):
        self.proof = load_manylinux()

    def test_script_proves_rust_is_absent_and_runs_the_verifier_isolated(self):
        lines = self.proof.container_script("cp314", WHEEL).splitlines()
        self.assertIn("PY=/opt/python/cp314-cp314/bin/python", lines)
        self.assertTrue(any(line.startswith("unset ") and "CARGO_HOME" in line and "RUSTFY_CARGO" in line for line in lines))
        exported = next(line for line in lines if line.startswith("export "))
        for expected in ("HOME=/tmp/clean-home", "RUSTFY_CACHE_DIR=/tmp/cache-must-stay-absent",
                         "PATH=/tmp/consumer/bin:/usr/bin:/bin"):
            self.assertIn(expected, exported)
        self.assertTrue(any("command -v cargo" in line and "exit 1" in line for line in lines))
        verifier = lines[-1]
        for expected in (" -I /tools/verify_build_wheel.py", f"--wheel /wheels/{WHEEL}", "--dependencies /deps",
                         "--expect rust", "--output /out/install-cp314.json"):
            self.assertIn(expected, verifier)

    def test_docker_command_has_no_network_and_mounts_the_inputs_read_only(self):
        mounts = [("/h/wheels", "/wheels", "ro"), ("/h/out", "/out", "rw")]
        command = self.proof.docker_command("img", mounts, "echo hi", "1000:1001")
        self.assertEqual(command[:7], ["docker", "run", "--rm", "--network", "none", "--user", "1000:1001"])
        self.assertEqual(command[7:], ["-v", "/h/wheels:/wheels:ro", "-v", "/h/out:/out:rw", "img", "sh", "-c", "echo hi"])


class WheelNameTests(unittest.TestCase):
    def setUp(self):
        self.proof = load_manylinux()

    def test_python_tag_comes_from_the_wheel_name(self):
        self.assertEqual(self.proof.wheel_python_tag(WHEEL), "cp314")
        self.assertEqual(self.proof.wheel_python_tag("demo-0.0.1-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"), "cp310")

    def test_only_manylinux_names_for_the_host_architecture_pass(self):
        ok = [WHEEL, "demo-0.0.1-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"]
        for name in ok:
            with self.subTest(name=name):
                self.assertIsNone(self.proof.manylinux_problem(name, "x86_64"))
        bad = ["demo-0.0.1-cp314-cp314-linux_x86_64.whl", "demo-0.0.1-cp314-cp314-musllinux_1_2_x86_64.whl",
               "demo-0.0.1-cp314-cp314-manylinux_2_28_aarch64.whl", "demo-0.0.1-py3-none-any.whl"]
        for name in bad:
            with self.subTest(name=name):
                self.assertIn("manylinux", self.proof.manylinux_problem(name, "x86_64"))

    def test_host_architecture_uses_the_manylinux_image_names(self):
        for machine, expected in (("x86_64", "x86_64"), ("AMD64", "x86_64"), ("aarch64", "aarch64"), ("arm64", "aarch64")):
            with self.subTest(machine=machine), patch("platform.machine", return_value=machine):
                self.assertEqual(self.proof.host_architecture(), expected)
        with patch("platform.machine", return_value="riscv64"), self.assertRaises(SystemExit):
            self.proof.host_architecture()


if __name__ == "__main__":
    unittest.main()
