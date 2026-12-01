"""Compile typed numeric Python functions on demand with Rust and PyO3."""

from array import array
from dataclasses import dataclass
from functools import wraps
import inspect
import math
from pathlib import Path
import sys
import sysconfig
from threading import RLock

from . import _build
from ._compiler import Unsupported, compile_function

__all__ = ["RustfyInfo", "rustfy", "rustify"]

_REL_TOL = 1e-9
_ABS_TOL = 1e-12
_CHECKS = 3


@dataclass(frozen=True)
class RustfyInfo:
    """A snapshot of the active backend and its most recent diagnostic."""

    backend: str
    reason: str | None
    checks: int
    matches: int
    fallbacks: int
    artifact: Path | None
    cache_hit: bool | None
    build_seconds: float


def _equivalent(python, rust):
    kind = type(python)
    if kind is not type(rust):
        return False
    if kind is float:
        if python == rust == 0.0:
            return math.copysign(1.0, python) == math.copysign(1.0, rust)
        return math.isclose(python, rust, rel_tol=_REL_TOL, abs_tol=_ABS_TOL)
    if kind in (int, bool):
        return python == rust
    if kind is array and python.typecode != rust.typecode:
        return False
    if kind in (list, tuple, array):
        return len(python) == len(rust) and all(_equivalent(a, b) for a, b in zip(python, rust))
    return False


class _Runner:
    def __init__(self, function, verify, mode):
        self.function = function
        self.verify = verify
        self.mode = mode
        self.lock = RLock()
        self.program = None
        self.native = None
        self.attempted = False
        self.disabled = False
        self.reason = None
        self.checks = 0
        self.matches = 0
        self.fallbacks = 0

    def prepare(self):
        if self.attempted:
            return
        self.attempted = True
        try:
            if sys.implementation.name != "cpython" or sysconfig.get_config_var("Py_GIL_DISABLED"):
                raise Unsupported("the native backend requires CPython with the GIL")
            if getattr(self.function, "__signature__", None) is not None:
                raise Unsupported("custom Python signatures")
            self.program = compile_function(self.function)
            self.code = self.function.__code__
            signature = inspect.signature(self.function, follow_wrapped=False)
            self.positional_count = len(signature.parameters)
            self.has_keyword_only = any(
                parameter.kind is parameter.KEYWORD_ONLY for parameter in signature.parameters.values()
            )
        except (Unsupported, OSError, SyntaxError, TypeError, RecursionError) as error:
            self.reason = f"unsupported: {error}"
            return

        try:
            if self.mode == "build":
                self.native = _build.load_prebuilt(self.program, self.code.co_filename)
            else:
                self.native = _build.prepare(self.program)
        except _build.BuildError as error:
            self.reason = str(error)
        except Exception as error:
            self.reason = f"native setup failed: {error}"

    def call_native(self, args, kwargs):
        if self.native is None or self.disabled:
            raise RuntimeError(self.reason or "native backend is unavailable")
        if (
            self.function.__code__ is not self.code
            or getattr(self.function, "__signature__", None) is not None
            or not self.program.bindings_match(self.function)
        ):
            raise ValueError("Python function, signature, or builtin bindings changed")

        if not kwargs and not self.has_keyword_only and len(args) == self.positional_count:
            values = args
        else:
            # Python defaults can change after decoration.
            signature = inspect.signature(self.function, follow_wrapped=False)
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            values = tuple(bound.arguments.values())
        result = self.native.function(*values)
        return array("d", result) if self.program.array_output else result

    def compare(self, python, rust):
        self.checks += 1
        if _equivalent(python, rust):
            self.matches += 1
            return True
        self.disabled = True
        self.reason = "verification mismatch between Python and Rust"
        return False

    def __call__(self, *args, **kwargs):
        with self.lock:
            self.prepare()
            if self.native is not None and not self.disabled:
                try:
                    rust = self.call_native(args, kwargs)
                except Exception as error:
                    self.reason = f"native call fell back: {type(error).__name__}: {error}"
                else:
                    if not self.verify or self.checks >= _CHECKS:
                        return rust
                    try:
                        python = self.function(*args, **kwargs)
                    except Exception:
                        self.disabled = True
                        self.reason = "verification mismatch: the Python function raised an exception"
                        self.checks += 1
                        self.fallbacks += 1
                        raise
                    if self.compare(python, rust):
                        return rust
                    self.fallbacks += 1
                    return python
            self.fallbacks += 1
        return self.function(*args, **kwargs)

    def info(self):
        with self.lock:
            native = self.native
            return RustfyInfo(
                backend="pending" if not self.attempted else "rust" if native and not self.disabled else "python",
                reason=self.reason,
                checks=self.checks,
                matches=self.matches,
                fallbacks=self.fallbacks,
                artifact=native.artifact if native else None,
                cache_hit=native.cache_hit if native else None,
                build_seconds=native.build_seconds if native else 0.0,
            )


def rustfy(function=None, *, verify=False, mode="jit"):
    """Decorate a typed function, compiling in JIT mode or loading a built wheel."""
    if mode not in ("jit", "build"):
        raise ValueError("mode must be 'jit' or 'build'")

    def decorate(original):
        runner = _Runner(original, verify, mode)

        @wraps(original)
        def wrapped(*args, **kwargs):
            return runner(*args, **kwargs)

        wrapped.rustfy_info = runner.info
        wrapped._rustfy_runner = runner
        return wrapped

    if function is None:
        return decorate
    return decorate(function)


rustify = rustfy
