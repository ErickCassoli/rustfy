"""Prepare Rustfy extensions inside the setuptools wheel build."""

from pathlib import Path
import shutil
import sys
import sysconfig
from warnings import warn

from setuptools import Extension
from setuptools.command.build_ext import build_ext

from . import _Runner, _build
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


class RustfyBuildExt(build_ext):
    """Build Rustfy kernels and let setuptools package their native files."""

    def build_extension(self, extension):
        if not isinstance(extension, _RustfyExtension):
            return super().build_extension(extension)
        destination = Path(self.get_ext_fullpath(extension.name))
        native = _build.prepare(extension.program)
        if native.artifact.name != destination.name:
            raise RuntimeError(f"Rustfy and setuptools disagree on the extension name: {destination.name}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(native.artifact, destination)
        print(f"Rustfy {extension.name}: Cargo {native.build_seconds:.3f}s, cache hit: {native.cache_hit}")
