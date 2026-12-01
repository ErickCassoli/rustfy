"""Install and exercise the example in a fresh venv without Rust on PATH."""

import argparse
from base64 import urlsafe_b64encode
from contextlib import redirect_stderr
import csv
from dataclasses import asdict
from hashlib import sha256
import importlib.metadata as metadata
import importlib.util
import io
import json
import os
from pathlib import Path
import runpy
import shutil
from statistics import median
import sys
from time import perf_counter_ns
from zipfile import ZipFile


PROCESS_EVENTS = {"subprocess.Popen", "os.exec", "os.spawn", "os.posix_spawn", "os.system", "os.startfile"}
# Platform probes made by pip itself: its vendored `distro` module runs these two exact commands
# while it builds the User-Agent on Linux. Anything else, Rust tools included, is rejected.
POSIX_PLATFORM_PROBES = {("lsb_release", "-a"), ("uname", "-rs")}


def make_audit(attempted_processes, platform_probes, windows=os.name == "nt"):
    """Return an audit hook that rejects every process except pip's own platform probes."""

    def audit(event, arguments):
        if event not in PROCESS_EVENTS:
            return
        if event == "subprocess.Popen":
            executable, command = arguments[:2]
            if windows:
                system_cmd = Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"
                if isinstance(executable, str) and Path(executable) == system_cmd and command == f'{executable} /c "ver"':
                    platform_probes.append(command)
                    return
            elif isinstance(command, (list, tuple)) and tuple(map(str, command)) in POSIX_PLATFORM_PROBES:
                platform_probes.append(" ".join(map(str, command)))
                return
        attempted_processes.append((event, str(arguments[0])))
        raise RuntimeError(f"unexpected process during installation or runtime: {event}")

    return audit


def wheel_contents(wheel):
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        wheel_metadata = archive.read(next(name for name in names if name.endswith(".dist-info/WHEEL"))).decode()
        record_path = next(name for name in names if name.endswith(".dist-info/RECORD"))
        records = {name: (digest, length) for name, digest, length in
                   csv.reader(archive.read(record_path).decode().splitlines())}
        extensions = {}
        for name in names:
            if Path(name).suffix not in (".pyd", ".so"):
                continue
            data = archive.read(name)
            digest = urlsafe_b64encode(sha256(data).digest()).decode().rstrip("=")
            assert records[name] == (f"sha256={digest}", str(len(data))), name
            extensions[name] = len(data)
    return {"file": wheel.name, "bytes": wheel.stat().st_size,
            "wheel_metadata": wheel_metadata.splitlines(), "extensions": extensions}


def run_pip(wheel, dependencies):
    sys.argv = ["pip", "--isolated", "--disable-pip-version-check", "install", "--no-index",
                "--only-binary=:all:", "--find-links", str(dependencies), str(wheel)]
    errors = io.StringIO()
    with redirect_stderr(errors):
        try:
            runpy.run_module("pip", run_name="__main__")
        except SystemExit as exc:
            return int(exc.code or 0), errors.getvalue()
    return 0, errors.getvalue()


def elapsed(fn, arg):
    start = perf_counter_ns()
    value = fn(arg)
    return value, (perf_counter_ns() - start) / 1e6


def assert_uninstalled():
    for project in ("rustfy", "rustfy-build-demo"):
        try:
            metadata.version(project)
        except metadata.PackageNotFoundError:
            continue
        raise AssertionError(f"expected a clean venv, found {project}")


def test_stale_source(module, old_binary):
    directory = Path(sys.prefix) / "rustfy-stale-proof"
    directory.mkdir()
    source = Path(module.__file__).read_text(encoding="utf-8")
    changed = source.replace("total += sample * sample", "total += sample * sample + 1.0")
    assert source != changed
    code_path = directory / "kernels.py"
    code_path.write_text(changed, encoding="utf-8")
    bundled = directory / old_binary.parent.name
    bundled.mkdir()
    shutil.copyfile(old_binary, bundled / old_binary.name)
    spec = importlib.util.spec_from_file_location("rustfy_stale_proof", code_path)
    stale = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = stale
    spec.loader.exec_module(stale)
    assert stale.total_energy([1.0, 2.0, 3.0]) == 17.0
    info = stale.total_energy.rustfy_info()
    assert info.backend == "python" and "prebuilt extension" in (info.reason or ""), info
    return asdict(info)


def verify_examples(expected, inventory):
    import rustfy
    from rustfy_build_demo import kernels

    base = Path(sys.prefix).resolve()
    for module in (rustfy, kernels):
        assert Path(module.__file__).resolve().is_relative_to(base), module.__file__

    checks = {}
    functions = [(kernels.total_energy, [1.0, 2.0, 3.0], 14.0), (kernels.count_vowels, "café", 2)]
    for fn, arg, answer in functions:
        value, first_ms = elapsed(fn, arg)
        assert value == answer == fn.__wrapped__(arg)
        for _ in range(3):
            assert fn(arg) == fn.__wrapped__(arg)
        info = fn.rustfy_info()
        assert info.backend == expected and info.build_seconds == 0.0, info
        if expected == "rust":
            assert (info.matches, info.fallbacks, info.cache_hit) == (3, 0, None), info
            artifact = info.artifact.resolve()
            assert artifact.is_relative_to(base) and artifact.is_file(), info
            assert artifact.name in {Path(name).name for name in inventory["extensions"]}, info
        else:
            assert info.matches == 0 and info.fallbacks == 4, info
            assert "prebuilt extension" in (info.reason or ""), info
        checks[fn.__name__] = {"value": value, "first_call_ms": first_ms, "info": asdict(info)}

    assert kernels.count_words("um\tdois  três") == kernels.count_words.__wrapped__("um\tdois  três") == 3
    refused = kernels.count_words.rustfy_info()
    assert refused.backend == "python" and "unsupported" in (refused.reason or ""), refused
    checks["count_words"] = {"value": 3, "info": asdict(refused)}
    if expected == "rust":
        assert kernels.total_energy([1, 2, 3]) == kernels.total_energy.__wrapped__([1, 2, 3])
        assert kernels.count_vowels("\ud800a") == kernels.count_vowels.__wrapped__("\ud800a")
        for function in (kernels.total_energy, kernels.count_vowels):
            info = function.rustfy_info()
            assert (info.backend, info.fallbacks) == ("rust", 1), info
        checks["stale_source"] = test_stale_source(kernels, kernels.total_energy.rustfy_info().artifact)

        data = [float(i % 211 - 105) for i in range(100_000)]
        native, original = kernels.total_energy, kernels.total_energy.__wrapped__
        assert native(data) == original(data)
        samples = {"python": [], "rust": []}
        subjects = {"python": original, "rust": native}
        for i in range(9):
            order = ("python", "rust") if i % 2 == 0 else ("rust", "python")
            for backend in order:
                _, time_ms = elapsed(subjects[backend], data)
                samples[backend].append(time_ms)
        checks["energy_100000_synthetic"] = {
            "samples_ms": samples, "medians_ms": {mode: median(times) for mode, times in samples.items()},
        }
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--dependencies", type=Path, required=True)
    parser.add_argument("--expect", choices=("rust", "python", "incompatible"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    assert sys.prefix != sys.base_prefix, "use a clean virtual environment"
    assert_uninstalled()
    toolchain = {tool: shutil.which(tool) for tool in ("cargo", "rustc", "rustup")}
    assert all(path is None for path in toolchain.values()), toolchain
    assert not os.environ.get("RUSTFY_CARGO")
    home_cargo = Path.home() / ".cargo" / "bin" / ("cargo.exe" if os.name == "nt" else "cargo")
    assert not home_cargo.exists(), home_cargo
    cache = Path(os.environ["RUSTFY_CACHE_DIR"])
    assert not cache.exists(), cache

    attempted_processes = []
    platform_probes = []
    sys.addaudithook(make_audit(attempted_processes, platform_probes))
    inventory = wheel_contents(args.wheel)
    native_wheel = args.expect != "python"
    assert len(inventory["extensions"]) == (2 if native_wheel else 0), inventory
    assert f"Root-Is-Purelib: {str(not native_wheel).lower()}" in inventory["wheel_metadata"], inventory
    install_code, install_message = run_pip(args.wheel, args.dependencies)
    if args.expect == "incompatible":
        assert install_code and "not a supported wheel on this platform" in install_message.lower(), install_message
        assert_uninstalled()
        checks = {}
    else:
        assert install_code == 0, install_message
        assert metadata.version("rustfy") == "0.1.1+buildproof.1"
        checks = verify_examples(args.expect, inventory)
    assert not attempted_processes and not cache.exists(), (attempted_processes, cache)

    results = {
        "python": sys.version.split()[0], "expect": args.expect, "toolchain_on_path": toolchain,
        "pip_exit": install_code, "pip_message": install_message.strip(),
        "platform_probes": platform_probes, "attempted_processes": attempted_processes,
        "compilation_cache_created": cache.exists(),
        "wheel": inventory, "checks": checks,
    }
    args.output.write_text(json.dumps(results, default=str, indent=2) + "\n", encoding="utf-8")
    print(f"{args.expect}: Python {results['python']}, pip exit {install_code}, "
          f"platform probes {len(platform_probes)}, Cargo processes 0")


if __name__ == "__main__":
    main()
