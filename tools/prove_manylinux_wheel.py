"""Build manylinux wheels of the example with cibuildwheel and prove they install without Cargo.

For each CPython requested:

1. cibuildwheel builds the example in a manylinux container where rustup installs Rust, and
   runs auditwheel, which turns the linux_x86_64 wheel into a manylinux wheel;
2. the wheel is installed in a second, fresh manylinux container that has no network and no
   Rust, and tools/verify_build_wheel.py runs there with a clean HOME and PATH.

This needs Docker. The Python that runs this script needs the `build` package, setuptools 77
or newer and `cibuildwheel`. Cargo is not needed on the host.
"""

import argparse
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

RUSTUP = "curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal"
BUILD_ENVIRONMENT = 'PATH="$HOME/.cargo/bin:$PATH" PIP_FIND_LINKS=/project/_deps RUSTFY_CACHE_DIR=/tmp/rustfy-cache'
ARCHITECTURES = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}
IMAGE = "quay.io/pypa/manylinux_2_28_{arch}"
DEFAULT_PYTHONS = ("cp310", "cp314")


def proof_module():
    module = sys.modules.get("prove_build_wheel")
    if module is None:
        path = Path(__file__).resolve().with_name("prove_build_wheel.py")
        spec = importlib.util.spec_from_file_location("prove_build_wheel", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return module


def host_architecture():
    machine = platform.machine().lower()
    if machine not in ARCHITECTURES:
        raise SystemExit(f"there is no manylinux image for {machine}")
    return ARCHITECTURES[machine]


def cibuildwheel_environment(base, pythons, arch, image):
    """Settings for cibuildwheel; everything it would inherit from CIBW_* is dropped."""
    env = {name: value for name, value in base.items() if not name.startswith("CIBW_")}
    env.update({
        "CIBW_BUILD": " ".join(f"{python}-manylinux_{arch}" for python in pythons),
        "CIBW_ARCHS_LINUX": arch,
        f"CIBW_MANYLINUX_{arch.upper()}_IMAGE": image,
        "CIBW_BEFORE_ALL_LINUX": RUSTUP,
        "CIBW_ENVIRONMENT_LINUX": BUILD_ENVIRONMENT,
        "CIBW_BUILD_VERBOSITY": "1",
    })
    return env


def container_script(python_tag, wheel_name):
    """Shell script for a fresh manylinux container: no Rust, clean HOME and PATH, isolated verifier."""
    return "\n".join([
        "set -eu",
        f"PY=/opt/python/{python_tag}-{python_tag}/bin/python",
        "echo \"container: $(uname -m), $(ldd --version | head -n 1)\"",
        "if command -v cargo >/dev/null 2>&1 || command -v rustc >/dev/null 2>&1; then "
        "echo 'Rust found in the test container' >&2; exit 1; fi",
        "\"$PY\" -m venv /tmp/consumer",
        "mkdir -p /tmp/clean-home",
        "unset RUSTFY_CARGO CARGO_HOME RUSTUP_HOME PYTHONPATH",
        "export HOME=/tmp/clean-home RUSTFY_CACHE_DIR=/tmp/cache-must-stay-absent PATH=/tmp/consumer/bin:/usr/bin:/bin",
        f"/tmp/consumer/bin/python -I /tools/verify_build_wheel.py --wheel /wheels/{wheel_name} "
        f"--dependencies /deps --expect rust --output /out/install-{python_tag}.json",
    ])


def docker_command(image, mounts, script, user):
    command = ["docker", "run", "--rm", "--network", "none", "--user", user]
    for host, container, mode in mounts:
        command += ["-v", f"{host}:{container}:{mode}"]
    return command + [image, "sh", "-c", script]


def wheel_python_tag(wheel_name):
    return Path(wheel_name).stem.split("-")[-3]


def manylinux_problem(wheel_name, arch):
    platform_tag = Path(wheel_name).stem.split("-")[-1]
    parts = platform_tag.split(".")
    if all(part.startswith("manylinux") and part.endswith(f"_{arch}") for part in parts):
        return None
    return f"{wheel_name} is not a manylinux wheel for {arch}: its platform tag is {platform_tag}"


def summarize(wheels, results):
    print("\n== manylinux wheels ==")
    for wheel in wheels:
        print(f"{wheel.name}  {wheel.stat().st_size} bytes  sha256 {sha256(wheel.read_bytes()).hexdigest()}")
    print("\n== installed in a fresh manylinux container, without Rust or network ==")
    for tag, data in sorted(results.items()):
        backends = {name: check["info"]["backend"] for name, check in data["checks"].items() if "info" in check}
        medians = data["checks"]["energy_100000_synthetic"]["medians_ms"]
        print(f"{tag}  Python {data['python']}, pip exit {data['pip_exit']}, "
              f"process attempts {len(data['attempted_processes'])}, platform probes {len(data['platform_probes'])}, "
              f"compilation cache created {data['compilation_cache_created']}, backends {backends}; "
              f"100,000 floats: Python {medians['python']:.3f} ms, Rust {medians['rust']:.3f} ms")
    print("\n== verifier JSON ==")
    print(json.dumps(results, indent=2, default=str))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--python", action="append", dest="pythons", metavar="cpXYZ",
                        help="CPython to build, for example cp314; repeat for several (default: cp310 and cp314)")
    parser.add_argument("--work-dir", type=Path,
                        help="keep every file here (must not exist or be empty); "
                             "default is a temporary directory removed after success")
    args = parser.parse_args(argv)
    pythons = args.pythons or list(DEFAULT_PYTHONS)
    if shutil.which("docker") is None:
        raise SystemExit("Docker is needed: cibuildwheel builds inside a manylinux container")
    proof = proof_module()
    arch = host_architecture()
    image = IMAGE.format(arch=arch)

    if args.work_dir:
        run_dir = args.work_dir.resolve()
        if run_dir.exists() and any(run_dir.iterdir()):
            raise SystemExit(f"{run_dir} must not exist or be empty")
        run_dir.mkdir(parents=True, exist_ok=True)
    else:
        run_dir = Path(tempfile.mkdtemp(prefix="rustfy-manylinux-proof-")).resolve()

    python = Path(sys.executable)
    base = dict(os.environ)
    print(f"work directory: {run_dir}\nPython {sys.version.split()[0]} on {sys.platform}, "
          f"building {', '.join(pythons)} in {image}", flush=True)

    runtime_dir = run_dir / "runtime"
    runtime = proof.build_wheel(python, proof.copy_runtime_source(run_dir / "runtime-source"), runtime_dir, base)
    example = proof.copy_example(run_dir / "example")
    (example / "_deps").mkdir()
    shutil.copyfile(runtime, example / "_deps" / runtime.name)

    wheelhouse = run_dir / "wheelhouse"
    proof.run([python, "-m", "cibuildwheel", "--platform", "linux", "--output-dir", wheelhouse],
              env=cibuildwheel_environment(base, pythons, arch, image), cwd=example)

    wheels = sorted(wheelhouse.glob("*.whl"))
    if sorted(wheel_python_tag(wheel.name) for wheel in wheels) != sorted(pythons):
        raise SystemExit(f"expected one wheel for each of {pythons}, found {[wheel.name for wheel in wheels]}")
    for wheel in wheels:
        problem = manylinux_problem(wheel.name, arch) or proof.tag_overclaim(wheel.name, proof.extension_report(wheel))
        if problem:
            raise SystemExit(problem)

    out = run_dir / "out"
    out.mkdir()
    user = f"{os.getuid()}:{os.getgid()}"
    mounts = [(wheelhouse, "/wheels", "ro"), (runtime_dir, "/deps", "ro"),
              (Path(__file__).resolve().parent, "/tools", "ro"), (out, "/out", "rw")]
    results = {}
    for wheel in wheels:
        tag = wheel_python_tag(wheel.name)
        # Evidence of the glibc and library policy auditwheel applied; it does not decide the result.
        subprocess.run(docker_command(image, mounts, f"auditwheel show /wheels/{wheel.name}", user),
                       env=base, check=False)
        proof.run(docker_command(image, mounts, container_script(tag, wheel.name), user), env=base)
        results[tag] = json.loads((out / f"install-{tag}.json").read_text(encoding="utf-8"))
    summarize(wheels, results)
    if not args.work_dir:
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
