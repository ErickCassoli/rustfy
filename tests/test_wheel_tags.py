import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rustfy import _build, _wheel_tags

try:
    from setuptools import Distribution
    from setuptools.command.bdist_wheel import bdist_wheel  # noqa: F401  (setuptools 70.1 or newer)
    from setuptools.command.build_ext import build_ext

    from rustfy import setuptools as hook
except ImportError:
    hook = None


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
BOTH = frozenset({"x86_64", "arm64"})


class ArchitectureHeaderTests(unittest.TestCase):
    def test_headers_of_the_three_platforms_are_recognized(self):
        cases = [
            (elf(0x3E), {"x86_64"}), (elf(0xB7), {"arm64"}),
            (pe(0x8664), {"x86_64"}), (pe(0xAA64), {"arm64"}),
            (macho(X86_64), {"x86_64"}), (macho(ARM64), {"arm64"}),
            (fat_macho(X86_64, ARM64), BOTH),
        ]
        for data, expected in cases:
            with self.subTest(header=data[:4]):
                self.assertEqual(_wheel_tags.architectures(data), frozenset(expected))

    def test_unknown_or_truncated_files_name_no_architecture(self):
        for data in (b"", b"not a native file", b"\x7fELF", b"MZ" + bytes(10), b"\xcf\xfa\xed\xfe"):
            self.assertEqual(_wheel_tags.architectures(data), frozenset())

    def test_architecture_is_read_from_a_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "native.so"
            path.write_bytes(macho(ARM64) + bytes(100_000))
            self.assertEqual(_wheel_tags.file_architectures(path), frozenset({"arm64"}))


class PlatformTagTests(unittest.TestCase):
    """A wheel tag may be narrowed to what the binary holds, never widened."""

    def test_thin_binary_narrows_a_universal2_tag_to_its_architecture(self):
        self.assertEqual(_wheel_tags.platform_tag("macosx_11_0_universal2", frozenset({"arm64"})), "macosx_11_0_arm64")
        self.assertEqual(_wheel_tags.platform_tag("macosx_10_13_universal2", frozenset({"x86_64"})), "macosx_10_13_x86_64")

    def test_fat_binary_keeps_the_universal2_tag(self):
        self.assertEqual(_wheel_tags.platform_tag("macosx_11_0_universal2", BOTH), "macosx_11_0_universal2")

    def test_tags_that_the_binary_backs_or_that_name_no_architecture_are_unchanged(self):
        cases = [
            ("macosx_11_0_arm64", {"arm64"}), ("win_amd64", {"x86_64"}), ("win_arm64", {"arm64"}),
            ("linux_x86_64", {"x86_64"}), ("manylinux_2_28_aarch64", {"arm64"}),
            ("manylinux_2_17_x86_64.manylinux2014_x86_64", {"x86_64"}),
            ("win_amd64", BOTH), ("any", {"x86_64"}), ("linux_ppc64le", {"x86_64"}),
        ]
        for tag, held in cases:
            with self.subTest(tag=tag):
                self.assertEqual(_wheel_tags.platform_tag(tag, frozenset(held)), tag)

    def test_explicit_tag_is_never_narrowed_silently(self):
        with self.assertRaisesRegex(ValueError, "promises"):
            _wheel_tags.platform_tag("macosx_11_0_universal2", frozenset({"arm64"}), narrow=False)
        self.assertEqual(_wheel_tags.platform_tag("macosx_11_0_arm64", frozenset({"arm64"}), narrow=False), "macosx_11_0_arm64")

    def test_tag_that_promises_an_architecture_the_binary_lacks_is_rejected(self):
        cases = [
            ("win_amd64", {"arm64"}), ("macosx_11_0_x86_64", {"arm64"}), ("linux_aarch64", {"x86_64"}),
            ("macosx_11_0_universal2", set()), ("linux_x86_64", set()),
        ]
        for tag, held in cases:
            with self.subTest(tag=tag, held=held), self.assertRaisesRegex(ValueError, "promises"):
                _wheel_tags.platform_tag(tag, frozenset(held))


@unittest.skipIf(hook is None, "setuptools 70.1 or newer is not installed")
class WheelHookTests(unittest.TestCase):
    def setUp(self):
        self.distribution = Distribution()
        self.wheel = self.distribution.get_command_obj("bdist_wheel")
        self.command = hook.RustfyBuildExt(self.distribution)

    def run_build_ext(self, computed_tag, architectures):
        self.wheel.get_tag = lambda: computed_tag
        self.command.rustfy_architectures = {f"pkg.x{i}": frozenset(held) for i, held in enumerate(architectures)}
        with patch.object(build_ext, "run"):
            self.command.run()

    def test_building_an_extension_records_the_architecture_of_the_copied_binary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifact = root / "cache" / "rf_x.cpython-314-darwin.so"
            artifact.parent.mkdir()
            artifact.write_bytes(macho(ARM64))
            destination = root / "build" / "pkg" / "_rustfy_native" / artifact.name
            extension = hook._RustfyExtension("pkg._rustfy_native.rf_x", program=object())
            native = _build.Native(function=None, artifact=artifact, cache_hit=False, build_seconds=0.0)
            with patch.object(_build, "prepare", return_value=native), \
                    patch.object(self.command, "get_ext_fullpath", return_value=str(destination)):
                self.command.build_extension(extension)
            self.assertEqual(destination.read_bytes(), macho(ARM64))
            self.assertEqual(self.command.rustfy_architectures, {"pkg._rustfy_native.rf_x": frozenset({"arm64"})})

    def test_wheel_tag_follows_the_binary_once_the_extensions_are_built(self):
        self.run_build_ext(("cp314", "cp314", "macosx_11_0_universal2"), [{"arm64"}])
        self.assertEqual(self.wheel.get_tag(), ("cp314", "cp314", "macosx_11_0_arm64"))

    def test_the_wheel_promises_only_what_every_extension_holds(self):
        self.run_build_ext(("cp314", "cp314", "macosx_11_0_universal2"), [BOTH, {"x86_64"}])
        self.assertEqual(self.wheel.get_tag(), ("cp314", "cp314", "macosx_11_0_x86_64"))

    def test_a_fat_binary_keeps_universal2(self):
        self.run_build_ext(("cp314", "cp314", "macosx_11_0_universal2"), [BOTH])
        self.assertEqual(self.wheel.get_tag(), ("cp314", "cp314", "macosx_11_0_universal2"))

    def test_a_tag_the_binary_cannot_back_fails_the_wheel_build(self):
        self.run_build_ext(("cp314", "cp314", "win_amd64"), [{"arm64"}])
        with self.assertRaisesRegex(ValueError, "promises"):
            self.wheel.get_tag()

    def test_an_explicit_platform_that_promises_more_is_not_changed_silently(self):
        self.wheel.plat_name_supplied = True
        self.run_build_ext(("cp314", "cp314", "macosx_11_0_universal2"), [{"arm64"}])
        with self.assertRaisesRegex(ValueError, "promises"):
            self.wheel.get_tag()

    def test_without_rustfy_extensions_the_tag_is_untouched(self):
        self.run_build_ext(("cp314", "cp314", "macosx_11_0_universal2"), [])
        self.assertEqual(self.wheel.get_tag(), ("cp314", "cp314", "macosx_11_0_universal2"))

    def test_running_twice_does_not_wrap_the_tag_twice(self):
        self.run_build_ext(("cp314", "cp314", "macosx_11_0_universal2"), [{"arm64"}])
        with patch.object(build_ext, "run"):
            self.command.run()
        self.assertEqual(self.wheel.get_tag(), ("cp314", "cp314", "macosx_11_0_arm64"))

    def test_distribution_without_a_wheel_command_is_fine(self):
        distribution = Distribution()
        command = hook.RustfyBuildExt(distribution)
        command.rustfy_architectures = {"pkg.x": frozenset({"arm64"})}
        with patch.object(build_ext, "run"):
            command.run()
        self.assertNotIn("bdist_wheel", distribution.command_obj)


if __name__ == "__main__":
    unittest.main()
