"""Build the example wheels and prove that they install and run without Cargo.

One command, in a fresh temporary directory:

1. build the Rustfy runtime wheel from this checkout;
2. in a builder venv, where Cargo is on PATH, build two copies of
   examples/build-wheel: a native wheel and, with RUSTFY_DEMO_PURE=1, a
   py3-none-any wheel;
3. install each wheel in a new venv whose PATH and home directory hold no Rust
   toolchain and run tools/verify_build_wheel.py there. The verifier fails on
   any process started during installation or use, and on any compilation
   cache.

The Python that runs this script needs the `build` package and setuptools 77
or newer. Only step 2 needs Cargo.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "build-wheel"
VERIFIER = Path(__file__).resolve().with_name("verify_build_wheel.py")
RUST_VARIABLES = {"CARGO_HOME", "RUSTUP_HOME", "RUSTFY_CARGO", "RUSTFY_CACHE_DIR", "PYTHONPATH"}
IGNORED = shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info")
ELF_MACHINES = {0x3E: "x86_64", 0xB7: "arm64"}
PE_MACHINES = {0x8664: "x86_64", 0xAA64: "arm64"}
MACHO_CPUS = {0x01000007: "x86_64", 0x0100000C: "arm64"}


def venv_python(venv):
    scripts, name = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
    return Path(venv) / scripts / name


def system_path_entries():
    if os.name == "nt":
        root = os.environ.get("SystemRoot", r"C:\Windows")
        return [str(Path(root) / "System32"), root]
    return ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]


def consumer_environment(base, venv, home, cache):
    """Environment of a machine without Rust: minimal PATH, empty home, absent cache."""
    replaced = RUST_VARIABLES | {"PATH", "HOME", "USERPROFILE"}
    env = {name: value for name, value in base.items() if name.upper() not in replaced}
    env["PATH"] = os.pathsep.join([str(venv_python(venv).parent), *system_path_entries()])
    env["HOME"] = env["USERPROFILE"] = str(home)
    env["RUSTFY_CACHE_DIR"] = str(cache)
    return env


def host_platform_override():
    """Cargo builds for this machine only: tag a universal2 Python's wheel for that architecture."""
    tag = sysconfig.get_platform()
    if sys.platform == "darwin" and tag.endswith("-universal2"):
        return {"_PYTHON_HOST_PLATFORM": f"{tag.rsplit('-', 1)[0]}-{platform.machine()}"}
    return {}


def builder_environment(base, cache):
    env = {name: value for name, value in base.items() if name != "RUSTFY_DEMO_PURE"}
    env["RUSTFY_CACHE_DIR"] = str(cache)
    env.setdefault("CARGO_BUILD_JOBS", "10")
    env.update(host_platform_override())
    return env


def extension_architectures(data):
    """CPU architectures named in the header of an ELF, PE or Mach-O file (empty when unknown)."""
    names = []
    if data[:4] == b"\x7fELF" and len(data) >= 20:
        names = [ELF_MACHINES.get(int.from_bytes(data[18:20], "big" if data[5] == 2 else "little"))]
    elif data[:2] == b"MZ" and len(data) >= 0x40:
        offset = int.from_bytes(data[0x3C:0x40], "little")
        if data[offset:offset + 4] == b"PE\0\0":
            names = [PE_MACHINES.get(int.from_bytes(data[offset + 4:offset + 6], "little"))]
    elif data[:4] == b"\xcf\xfa\xed\xfe" and len(data) >= 8:
        names = [MACHO_CPUS.get(int.from_bytes(data[4:8], "little"))]
    elif data[:4] == b"\xca\xfe\xba\xbe" and len(data) >= 8:
        count = min(int.from_bytes(data[4:8], "big"), 8)
        names = [MACHO_CPUS.get(int.from_bytes(data[8 + 20 * i:12 + 20 * i], "big")) for i in range(count)]
    return frozenset(name for name in names if name)


def claimed_architectures(wheel_name):
    """Architectures that a wheel's platform tag promises (empty for pure Python or unknown tags)."""
    platform_tag = Path(wheel_name).stem.split("-")[-1]
    if platform_tag.endswith("universal2"):
        return frozenset({"x86_64", "arm64"})
    for suffix, name in (("x86_64", "x86_64"), ("amd64", "x86_64"), ("arm64", "arm64"), ("aarch64", "arm64")):
        if platform_tag.endswith(suffix):
            return frozenset({name})
    return frozenset()


def extension_report(wheel):
    with ZipFile(wheel) as archive:
        return {name: extension_architectures(archive.read(name))
                for name in archive.namelist() if Path(name).suffix in (".pyd", ".so")}


def tag_overclaim(wheel_name, found):
    """Describe every extension that holds fewer architectures than the wheel tag promises."""
    claimed = claimed_architectures(wheel_name)
    problems = []
    for name, architectures in sorted(found.items()):
        missing = claimed - architectures
        if missing:
            held = ", ".join(sorted(architectures)) or "no recognizable architecture"
            problems.append(f"{name} holds {held} but the tag also promises {', '.join(sorted(missing))}")
    return "; ".join(problems) or None


def run(command, env, cwd=None):
    words = [str(part) for part in command]
    print("+ " + " ".join(words), flush=True)
    subprocess.run(words, env=env, cwd=cwd, check=True)


def copy_runtime_source(destination):
    destination.mkdir(parents=True)
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copyfile(ROOT / name, destination / name)
    shutil.copytree(ROOT / "src", destination / "src", ignore=IGNORED)
    return destination


def copy_example(destination):
    shutil.copytree(EXAMPLE, destination, ignore=IGNORED)
    return destination


def build_wheel(python, source, outdir, env):
    run([python, "-m", "build", "--wheel", "--no-isolation", "--outdir", outdir, source], env=env)
    wheels = sorted(Path(outdir).glob("*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"expected one wheel in {outdir}, found {[wheel.name for wheel in wheels]}")
    return wheels[0]


def verify_install(python, wheel, runtime_dir, expect, run_dir, base):
    consumer = run_dir / f"consumer-{expect}"
    home = run_dir / f"home-{expect}"
    home.mkdir()
    run([python, "-m", "venv", consumer], env=base)
    env = consumer_environment(base, consumer, home=home, cache=run_dir / f"cache-{expect}-must-stay-absent")
    output = run_dir / f"install-{expect}.json"
    run([venv_python(consumer), "-I", VERIFIER, "--wheel", wheel, "--dependencies", runtime_dir,
         "--expect", expect, "--output", output], env=env, cwd=run_dir)
    return json.loads(output.read_text(encoding="utf-8"))


def summarize(wheels, found, results):
    print("\n== wheels ==")
    for label, wheel in wheels.items():
        print(f"{label:8} {wheel.name}  {wheel.stat().st_size} bytes  sha256 {sha256(wheel.read_bytes()).hexdigest()}")
    print("\n== native extensions in the native wheel ==")
    claimed = ", ".join(sorted(claimed_architectures(wheels["native"].name))) or "none"
    for name, architectures in sorted(found.items()):
        print(f"{name}: {', '.join(sorted(architectures)) or 'unknown'} (the wheel tag promises {claimed})")
    print("\n== installed without Cargo ==")
    for expect, data in results.items():
        backends = {name: check["info"]["backend"] for name, check in data["checks"].items() if "info" in check}
        print(f"{expect:6} Python {data['python']}, pip exit {data['pip_exit']}, "
              f"process attempts {len(data['attempted_processes'])}, "
              f"compilation cache created {data['compilation_cache_created']}, backends {backends}")
    medians = results["rust"]["checks"]["energy_100000_synthetic"]["medians_ms"]
    print(f"100,000 synthetic floats, median of 9 warm calls: Python {medians['python']:.3f} ms, "
          f"Rust {medians['rust']:.3f} ms (this machine only)")
    print("\n== verifier JSON ==")
    print(json.dumps(results, indent=2, default=str))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--work-dir", type=Path,
                        help="keep every file here (must not exist or be empty); "
                             "default is a temporary directory removed after success")
    args = parser.parse_args(argv)
    if shutil.which("cargo") is None:
        raise SystemExit("Cargo is needed to build the wheels; only their installation runs without it")

    if args.work_dir:
        run_dir = args.work_dir.resolve()
        if run_dir.exists() and any(run_dir.iterdir()):
            raise SystemExit(f"{run_dir} must not exist or be empty")
        run_dir.mkdir(parents=True, exist_ok=True)
    else:
        run_dir = Path(tempfile.mkdtemp(prefix="rustfy-wheel-proof-")).resolve()

    python = Path(sys.executable)
    base = dict(os.environ)
    print(f"work directory: {run_dir}\nPython {sys.version.split()[0]} on {sys.platform}\n"
          f"Cargo (used only to build): {shutil.which('cargo')}", flush=True)

    builder_env = builder_environment(base, run_dir / "cargo-cache")
    runtime_dir = run_dir / "runtime"
    runtime = build_wheel(python, copy_runtime_source(run_dir / "runtime-source"), runtime_dir, builder_env)

    builder = run_dir / "builder"
    run([python, "-m", "venv", "--system-site-packages", builder], env=builder_env)
    run([venv_python(builder), "-m", "pip", "install", "--disable-pip-version-check",
         "--no-index", "--no-deps", runtime], env=builder_env)
    native = build_wheel(venv_python(builder), copy_example(run_dir / "native-example"),
                         run_dir / "native", builder_env)
    pure = build_wheel(venv_python(builder), copy_example(run_dir / "python-example"),
                       run_dir / "python", {**builder_env, "RUSTFY_DEMO_PURE": "1"})
    found = extension_report(native)
    problem = tag_overclaim(native.name, found)
    if problem:
        raise SystemExit(f"the wheel tag promises more than its binary holds: {problem}")

    results = {
        "rust": verify_install(python, native, runtime_dir, "rust", run_dir, base),
        "python": verify_install(python, pure, runtime_dir, "python", run_dir, base),
    }
    summarize({"runtime": runtime, "native": native, "python": pure}, found, results)
    if not args.work_dir:
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
