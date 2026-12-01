"""Prepare Rustfy extensions inside the setuptools wheel build."""

from pathlib import Path
import shutil
import sys
import sysconfig
from warnings import warn

from setuptools import Extension
from setuptools.command.build_ext import build_ext

from . import _Runner, _build, _wheel_tags
from ._compiler import Unsupported, compile_function


class _RustfyExtension(Extension):
    def __init__(self, name, program):
        super().__init__(name, sources=[])
        self.program = program


def extensions_for(*functions):
    """Return setuptools extensions for explicitly selected build-mode functions."""
    if sys.implementation.name != "cpython" or sysconfig.get_config_var("Py_GIL_DISABLED"):
        raise RuntimeError("building Rustfy extensions requires CPython with the GIL")
    extensions = {}
    for function in functions:
        runner = getattr(function, "_rustfy_runner", None)
        if not isinstance(runner, _Runner) or runner.mode != "build":
            raise TypeError("select functions decorated with rustfy(mode='build')")
        original = runner.function
        package = original.__globals__.get("__package__")
        if not package:
            raise ValueError("build-mode functions must be defined in a package")
        try:
            program = compile_function(original)
            if not program.bindings_match(original):
                raise Unsupported("Python builtin bindings are shadowed")
        except (Unsupported, OSError, SyntaxError, TypeError, RecursionError) as error:
            warn(f"{original.__module__}.{original.__qualname__} uses Python: {error}", stacklevel=2)
            continue

        _, _, module, _ = _build._artifact_spec(program)
        name = f"{package}.{_build._BUNDLED_DIRECTORY}.{module}"
        if name not in extensions:
            extensions[name] = _RustfyExtension(name, program)
    return list(extensions.values())


def _tag_wheel_by_binaries(distribution, held):
    """Make the wheel command tag the wheel for the architectures the Rustfy binaries hold."""
    wheel = distribution.get_command_obj("bdist_wheel", create=False)
    if wheel is None:
        return
    already_wrapped = hasattr(wheel, "_rustfy_held")
    wheel._rustfy_held = held
    if already_wrapped:
        return
    get_tag = wheel.get_tag

    def tagged():
        implementation, abi, platform = get_tag()
        derived = not getattr(wheel, "plat_name_supplied", False)
        return implementation, abi, _wheel_tags.platform_tag(platform, wheel._rustfy_held, narrow=derived)

    wheel.get_tag = tagged


class RustfyBuildExt(build_ext):
    """Build Rustfy kernels and let setuptools package their native files.

    The wheel tag follows the binaries: Cargo builds for this machine only, so a universal2
    Python on macOS gets a wheel tagged for that one architecture, and a tag that promises an
    architecture the binaries lack fails the wheel build.
    """

    def initialize_options(self):
        super().initialize_options()
        self.rustfy_architectures = {}

    def build_extension(self, extension):
        if not isinstance(extension, _RustfyExtension):
            return super().build_extension(extension)
        destination = Path(self.get_ext_fullpath(extension.name))
        native = _build.prepare(extension.program)
        if native.artifact.name != destination.name:
            raise RuntimeError(f"Rustfy and setuptools disagree on the extension name: {destination.name}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(native.artifact, destination)
        held = _wheel_tags.file_architectures(destination)
        self.rustfy_architectures[extension.name] = held
        print(f"Rustfy {extension.name}: Cargo {native.build_seconds:.3f}s, cache hit: {native.cache_hit}, "
              f"architectures: {', '.join(sorted(held)) or 'unknown'}")

    def run(self):
        super().run()
        if self.rustfy_architectures:
            _tag_wheel_by_binaries(self.distribution, frozenset.intersection(*self.rustfy_architectures.values()))
