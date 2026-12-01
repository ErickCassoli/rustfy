"""Build and import native modules from a per-user content-addressed cache."""

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
from stat import S_ISREG
import struct
import subprocess
import sys
import sysconfig
import tempfile
from time import monotonic, perf_counter, sleep
from typing import Callable


_MANIFEST = """\
[package]
name = "rustfy-generated"
version = "0.1.0"
edition = "2021"

[lib]
name = "RUSTFY_MODULE"
crate-type = ["cdylib"]

[dependencies]
pyo3 = { version = "=0.27.2", features = ["extension-module"] }

[build-dependencies]
pyo3-build-config = "=0.27.2"
"""
_BUILD_RS = """\
fn main() {
    pyo3_build_config::add_extension_module_link_args();
}
"""
_PRELUDE = Path(__file__).with_name("_prelude.rs")
_BUILD_TIMEOUT = 300
_BUNDLED_DIRECTORY = "_rustfy_native"


class BuildError(RuntimeError):
    pass


@dataclass(frozen=True)
class Native:
    function: Callable
    artifact: Path
    cache_hit: bool | None
    build_seconds: float


def _cache_root():
    directory = os.environ.get("RUSTFY_CACHE_DIR")
    return Path(directory or Path.home() / ".cache" / "rustfy").expanduser().resolve()


def _key(program, prelude, extension):
    identity = [
        "rustfy-0.1.0",
        program.ast_key,
        program.rust,
        prelude,
        _MANIFEST,
        _BUILD_RS,
        sys.implementation.cache_tag,
        sysconfig.get_config_var("SOABI"),
        extension,
        sys.platform,
        platform.machine(),
        struct.calcsize("P"),
    ]
    data = json.dumps(identity, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(data).hexdigest()


@contextmanager
def _lock(path):
    # The OS releases the lock when the owning process exits, including on a crash.
    with path.open("a+b") as file:
        if os.name == "nt":
            import msvcrt

            file.seek(0)
            deadline = monotonic() + _BUILD_TIMEOUT + 15
            while True:
                try:
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as error:
                    if monotonic() >= deadline:
                        raise BuildError("timed out waiting for the cache entry") from error
                    sleep(0.1)
            try:
                yield
            finally:
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX)
            yield


def _cargo():
    override = os.environ.get("RUSTFY_CARGO")
    if override:
        return override
    name = "cargo.exe" if os.name == "nt" else "cargo"
    return shutil.which(name) or str(Path.home() / ".cargo" / "bin" / name)


def _build(staging, target_dir, module, source):
    (staging / "src").mkdir()
    (staging / "src" / "lib.rs").write_text(source, encoding="utf-8")
    (staging / "Cargo.toml").write_text(_MANIFEST.replace("RUSTFY_MODULE", module), encoding="utf-8")
    (staging / "build.rs").write_text(_BUILD_RS, encoding="utf-8")

    command = [
        _cargo(), "build", "--release", "-j", "10", "--target-dir", str(target_dir),
        "--message-format=json-render-diagnostics",
    ]
    env = dict(os.environ, PYO3_PYTHON=sys.executable)
    try:
        result = subprocess.run(
            command, cwd=staging, env=env, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=_BUILD_TIMEOUT, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise BuildError(f"build failed: {error}") from error
    if result.returncode:
        detail = "\n".join(result.stderr.strip().splitlines()[-12:])
        raise BuildError(f"build failed (Cargo exit {result.returncode}): {detail}")

    for line in result.stdout.splitlines():
        message = json.loads(line)
        if message.get("reason") != "compiler-artifact" or message["target"]["name"] != module:
            continue
        for name in message["filenames"]:
            path = Path(name)
            if path.suffix in {".dll", ".so", ".dylib"}:
                return path
    raise BuildError("build failed: Cargo did not produce a native extension")


def _load(module, artifact):
    spec = importlib.util.spec_from_file_location(module, artifact)
    if spec is None or spec.loader is None:
        raise ImportError(f"no loader for {artifact.name}")
    extension = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(extension)
    return extension.run


def _complete_artifact(artifact):
    try:
        metadata = artifact.stat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return S_ISREG(metadata.st_mode) and metadata.st_size > 0


def _publish(staging, entry):
    # The key lock protects publication. Do not remove the old entry until
    # the replacement has built successfully and is ready to be published.
    previous = staging.parent / "incomplete"
    try:
        entry.rename(previous)
    except FileNotFoundError:
        staging.rename(entry)
        return

    try:
        staging.rename(entry)
    except OSError:
        previous.rename(entry)
        raise


def _artifact_spec(program):
    extension = sysconfig.get_config_var("EXT_SUFFIX")
    if not extension:
        raise BuildError("Python has no native extension suffix")
    prelude = _PRELUDE.read_text(encoding="utf-8")
    key = _key(program, prelude, extension)
    module = f"rf_{key[:32]}"
    return prelude, key, module, f"{module}{extension}"


def _open_native(module, artifact, cache_hit, build_seconds=0.0):
    try:
        function = _load(module, artifact)
    except (OSError, ImportError, AttributeError) as error:
        raise BuildError(f"load failed: {error}") from error
    return Native(function, artifact, cache_hit, build_seconds)


def load_prebuilt(program, source_file):
    _, _, module, filename = _artifact_spec(program)
    directory = Path(source_file).resolve().parent / _BUNDLED_DIRECTORY
    artifact = directory / filename
    if not _complete_artifact(artifact):
        raise BuildError("prebuilt extension missing or incompatible")
    return _open_native(module, artifact, cache_hit=None)


def prepare(program):
    prelude, key, module, filename = _artifact_spec(program)
    root = _cache_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    entry = root / key
    artifact = entry / filename
    build_seconds = 0.0

    cache_hit = _complete_artifact(artifact)
    if not cache_hit:
        with _lock(root / f".{key}.lock"):
            cache_hit = _complete_artifact(artifact)
            if not cache_hit:
                with tempfile.TemporaryDirectory(prefix=".build-", dir=root) as temp:
                    staging = Path(temp) / "crate"
                    staging.mkdir()
                    source = prelude + program.rust.replace("RUSTFY_MODULE", module)
                    start = perf_counter()
                    library = _build(staging, root / ".cargo-target", module, source)
                    build_seconds = perf_counter() - start
                    shutil.copyfile(library, staging / artifact.name)
                    _publish(staging, entry)

    return _open_native(module, artifact, cache_hit, build_seconds)
