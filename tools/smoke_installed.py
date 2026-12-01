"""Install a built Rustfy file in a new virtual environment and run the native subset from it.

    python tools/smoke_installed.py --dist dist --kind wheel
    python tools/smoke_installed.py --dist dist --kind sdist

The script picks the one rustfy file of that kind in the directory, installs it in a fresh venv
with a fresh Rustfy cache, and runs kernels written the way people write Python. Each kernel
must run in Rust with `verify=True`: three native calls that equal the Python result, with no
fallback. A second process must then reuse the extensions that the first one compiled. Like any
first call, it needs Cargo and a native linker.
"""

import argparse
from array import array
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PATTERNS = {"wheel": "rustfy-*-py3-none-any.whl", "sdist": "rustfy-*.tar.gz"}

KERNEL_NAMES = ("total_energy", "cumulative", "histogram", "fibonacci_mod", "mean_and_peak", "count_vowels", "scale")

KERNELS = '''\
from array import array

from rustfy import rustfy


@rustfy(verify=True)
def total_energy(samples: list[float]) -> float:
    total = 0.0
    for i in range(len(samples)):
        total += samples[i] * samples[i]
    return total


@rustfy(verify=True)
def cumulative(values: list[float]) -> list[float]:
    out: list[float] = []
    total = 0.0
    for value in values:
        total += value
        out.append(total)
    return out


@rustfy(verify=True)
def histogram(values: list[int], bins: int) -> list[int]:
    counts: list[int] = []
    for i in range(bins):
        counts.append(0)
    for value in values:
        counts[value % bins] += 1
    return counts


@rustfy(verify=True)
def fibonacci_mod(n: int, m: int) -> int:
    a, b = 0, 1
    for i in range(n):
        a, b = b, (a + b) % m
    return a


@rustfy(verify=True)
def mean_and_peak(values: list[float]) -> tuple[float, float]:
    total = 0.0
    peak = values[0]
    for value in values:
        total += value
        if value > peak:
            peak = value
    return total / len(values), peak


@rustfy(verify=True)
def count_vowels(text: str) -> int:
    total = 0
    for char in text:
        if char in "aeiouáéíóú":
            total += 1
    return total


@rustfy(verify=True)
def scale(samples: list[float], factor: float) -> array:
    output: list[float] = []
    for sample in samples:
        output.append(sample * factor)
    return array("d", output)
'''

EXPECTED = {
    "total_energy": (([1.0, 2.0, 3.0],), 14.0),
    "cumulative": (([1.0, 2.0, 3.5],), [1.0, 3.0, 6.5]),
    "histogram": (([0, 1, 2, 3, 4, 5, 6, 7], 4), [2, 2, 2, 2]),
    "fibonacci_mod": ((10, 1000), 55),
    "mean_and_peak": (([2.0, 4.0, 9.0],), (5.0, 9.0)),
    "count_vowels": (("café au lait",), 6),
    "scale": (([1.0, 2.0, 3.0], 2.0), array("d", [2.0, 4.0, 6.0])),
}

CHECKS = '''

if __name__ == "__main__":
    import importlib.metadata as metadata
    import json
    from pathlib import Path
    import sys

    import rustfy as package

    expected_version, cache_state = sys.argv[1:3]
    assert metadata.version("rustfy") == expected_version, metadata.version("rustfy")
    assert Path(package.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()), package.__file__
    report = {}
    for name, (arguments, value) in EXPECTED.items():
        function = globals()[name]
        for _ in range(3):
            assert function(*arguments) == value, (name, function(*arguments), value)
        info = function.rustfy_info()
        assert (info.backend, info.fallbacks, info.matches) == ("rust", 0, 3), (name, info)
        assert info.cache_hit is (cache_state == "hit"), (name, cache_state, info)
        report[name] = {"backend": info.backend, "matches": info.matches, "cache_hit": info.cache_hit,
                        "build_seconds": round(info.build_seconds, 3)}
    print(f"rustfy {expected_version} from {package.__file__}")
    print(json.dumps(report, indent=1))
'''

PROGRAM = KERNELS + "\n\nEXPECTED = " + repr(EXPECTED) + CHECKS


def find_distribution(directory, kind):
    matches = sorted(Path(directory).glob(PATTERNS[kind]))
    if not matches:
        raise SystemExit(f"no rustfy {kind} in {directory}")
    if len(matches) > 1:
        raise SystemExit(f"more than one rustfy {kind} in {directory}: {[match.name for match in matches]}")
    return matches[0]


def distribution_version(path):
    name = Path(path).name
    if name.endswith(".whl"):
        return name.split("-")[1]
    return name[len("rustfy-"):-len(".tar.gz")]


def venv_python(venv):
    return Path(venv) / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")


def run(command, env=None, cwd=None):
    words = [str(part) for part in command]
    print("+ " + " ".join(words), flush=True)
    subprocess.run(words, env=env, cwd=cwd, check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dist", type=Path, required=True, help="directory with the built files")
    parser.add_argument("--kind", choices=sorted(PATTERNS), required=True)
    args = parser.parse_args(argv)

    distribution = find_distribution(args.dist, args.kind)
    version = distribution_version(distribution)
    print(f"{args.kind}: {distribution.name}  sha256 {sha256(distribution.read_bytes()).hexdigest()}", flush=True)
    with tempfile.TemporaryDirectory(prefix="rustfy-smoke-") as directory:
        root = Path(directory)
        run([sys.executable, "-m", "venv", root / "venv"])
        python = venv_python(root / "venv")
        run([python, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", distribution.resolve()])
        program = root / "program.py"
        program.write_text(PROGRAM, encoding="utf-8")
        env = dict(os.environ, RUSTFY_CACHE_DIR=str(root / "cache"), PYTHONUTF8="1")
        for cache_state in ("miss", "hit"):
            print(f"\n== new process, cache {cache_state} expected ==", flush=True)
            run([python, "-I", program, version, cache_state], env=env, cwd=root)
    print(f"\n{args.kind} {distribution.name}: every kernel ran in Rust and the second process reused the cache")


if __name__ == "__main__":
    main()
