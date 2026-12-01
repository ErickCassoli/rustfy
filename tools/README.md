# Development tools

These scripts check Rustfy; they are not part of the package or the wheel.
Run them with a dedicated `RUSTFY_CACHE_DIR` so they do not touch your own
cache, and install or put the Rustfy under test on `PYTHONPATH`.

## `stress.py`

```sh
export RUSTFY_CACHE_DIR=/tmp/rustfy-stress-cache
python tools/stress.py semantics --output semantics.json
python tools/stress.py subset --output subset.json
python tools/stress.py cache /tmp/rustfy-cache-run --output cache.json
```

- `semantics` compares Python and decorated results or exceptions with a
  seeded generator (`20261130`): `i64` limits and overflow, floor division
  and modulo with mixed signs, signed zeros, infinities and NaN, powers,
  `min`/`max`/`sqrt`, loops, empty and negative indexes, keyword arguments and
  defaults, and changed `len`/`min`/`max`/`math.sqrt` bindings. It exits with
  1 on any divergence.
- `subset` compares the expanded subset against Python with synthetic inputs
  from seed `20261201`. It covers direct iteration, index updates, nested
  convolution, swaps, tuple and array returns, and Unicode text. Reports
  include per-call fallbacks and Python exceptions.
- `cache` runs three processes at once against a cold cache, reuse without
  Cargo, a changed function, a missing and an empty extension, three
  processes repairing the same damaged entry, and a check that no `.build-*`
  directory is left. Any failed expectation raises.
- `cache --previous-src DIR` builds the first entry with an older Rustfy
  (`DIR` holds its `rustfy` package, for example `git archive <tag> src`) and
  checks that the current version reuses and repairs it, and that the older
  one reads the repaired entry.

## `benchmark_rolling.py`

```sh
python tools/benchmark_rolling.py --repeats 9 --cache cold --output rolling.json
```

Times the same trailing mean as a direct window (`O(n x window)`), as a
running sum (`O(n)`), and a `list[float]` copy that isolates the PyO3
conversion. Sizes are 100, 10,000, and 100,000 seeded synthetic values with a
100-value window. It reports first call and build time, warm medians, break
even calls, and peak working set on Windows. Results depend on the machine;
run it on yours.

Pass `--array-output` to measure the rolling loop with `array('d')` output on
the development build. The tool records a Python and Rustfy pair for each
return type. Run again with `--cache cached` to measure the first call in a
new process with the compiled extensions already present.

## `capability_map.py`

```sh
python tools/capability_map.py --label development --output-dir out --repeats 9
```

The 46 probes record native execution, unsupported syntax, and call-specific
fallbacks. Each native case compares the exact output with the original
function and records the first call and paired warm timings. Use a fresh
cache directory to measure the first build. Point `PYTHONPATH` at another
checkout to run the same probes against it.

## Build-wheel proof

`examples/build-wheel` is a setuptools project with two selected native
kernels and one function that runs in Python. It depends on the local
`rustfy==0.1.1+buildproof.1` wheel from this branch. Build that dependency
with `python -m build --wheel` and make it available in the build environment.
Set `RUSTFY_DEMO_PURE=1` in a fresh copy of the example to build its
`py3-none-any` wheel.

Run `tools/verify_build_wheel.py --help` for the proof command. Use a fresh
venv, an empty compilation cache path, and a process without Rust on PATH or
in its home directory. The verifier installs local wheels only and checks
their tags, native files, runtime results, fallback and process audit. The
audit rejects every process except the platform probes pip makes itself,
which it records in the JSON: `cmd.exe /c "ver"` on Windows, and
`lsb_release -a` or `uname -rs` on Linux. Starting Cargo or anything else
fails the run.

### One command

```sh
python -m pip install build "setuptools>=77"
python tools/prove_build_wheel.py [--work-dir DIR]
```

`prove_build_wheel.py` builds the runtime wheel and both example wheels with
Cargo, then installs each in a new venv whose PATH holds only the venv and the
system directories and whose home directory is empty, and runs the verifier
there. It prints the wheel hashes, the backend of every function, the process
attempts (0 expected) and the verifier JSON, and exits with 1 on any failure.
It also reads the CPU architecture from the header of each extension in the
native wheel and fails if the wheel tag promises more than the binary holds,
for example `universal2` on an arm64-only file. The check is independent of
the Rustfy hook, which chooses the tag itself: Cargo builds only for the host,
so `RustfyBuildExt` reads the architecture of each compiled extension and
narrows a `universal2` tag to it.
Without `--work-dir` it uses a temporary directory and removes it after a
passing run. The CI job `wheel without Cargo` runs it on Windows, Linux and
macOS.

### manylinux

```sh
python -m pip install build "setuptools>=77" cibuildwheel==4.3.5
python tools/prove_manylinux_wheel.py [--python cp314 ...] [--work-dir DIR]
```

With Docker, `prove_manylinux_wheel.py` builds the example with cibuildwheel
inside a `manylinux_2_28` container where rustup installs Rust, lets
auditwheel turn each wheel into a manylinux wheel, then installs it in a new
manylinux container that has no network and no Rust, and runs the verifier
there with an empty home directory. It builds `cp310` and `cp314` unless you
pass `--python`. Cargo is not needed on the host. The CI job
`manylinux wheel without Cargo` runs it.
