# Rustfy

Rustfy turns typed numeric Python functions into Rust extensions on the first call.
Add a decorator, keep calling the function from Python, and reuse the compiled
module across processes.

## Install

```sh
python -m pip install rustfy
```

Use CPython 3.10–3.14 with the GIL. The package does not install a toolchain:
the first call of a decorated function builds its extension, so Cargo and a
native linker must already be installed. On Windows x64, use the Rust MSVC
toolchain and Visual Studio C++ Build Tools. To work on Rustfy itself, install
from a clone with `python -m pip install .`.

Save decorated functions in a .py file so Rustfy can read their source.

```python
from rustfy import rustfy


@rustfy(verify=True)
def total_energy(samples: list[float]) -> float:
    total = 0.0
    for i in range(len(samples)):
        total += samples[i] * samples[i]
    return total


print(total_energy([1.0, 2.0, 3.0]))  # 14.0
print(total_energy.rustfy_info())
```

`rustify` is an alias for `rustfy`. Both support `@rustfy` and
`@rustfy(verify=True)`. The first call blocks while Cargo builds the extension
in release mode. Later calls reuse the extension, including in a new process.

## Native subset

- Synchronous, pure functions with parameter and return annotations. Positional
  arguments, keyword arguments, and Python defaults are supported.
- Exact `int` values in the signed 64-bit range, `float`, `bool`, and one-dimensional
  `list[float]` or `list[int]` with exact element types. Inputs are read-only.
  A function can allocate an annotated empty list, append to it, assign its
  elements, and return it.
- Scalar assignments, augmented arithmetic assignments, indexing (including
  negative indices), `for ... in range(...)`, `while`, `break`, `continue`,
  `if`/`elif`/`else`, conditional expressions, and boolean operations.
- `+`, `-`, `*`, `/`, `**`, integer `//` and `%`, ordinary comparisons,
  and standard `len`, `math.sqrt`, `abs`, `min`, `max`, and two-argument
  `pow`. The supported `min`/`max` form takes two or more scalars of a single
  type. Locals keep the type of their first assignment.

Rustfy falls back to the original Python function on unsupported syntax,
non-native inputs, overflow, out-of-bounds indexing, or an operation outside
the native numeric contract. It preserves the original result or exception.
Unsupported syntax and build or load failures disable native execution for the
decorated function. A call-specific numeric or input failure uses Python for
that call. Read `rustfy_info()` for the backend, latest reason, fallback count,
cache hit, build time, and comparison count.

With `verify=True`, the first three successful native calls also run the
original Python function. Integers and booleans compare exactly, floats use
`math.isclose` with `rel_tol=1e-9` and `abs_tol=1e-12`, and lists compare
element by element. Zeros and infinities must have the same sign. NaNs fail
the check. A mismatch returns the Python result and disables Rust for that
decorated function. Functions should be pure and their inputs should stay
stable throughout the call.

### New in 0.1.2

- Numeric lists support direct `for value in items` loops. A locally allocated
  list can use `items[i] += value`. A loop over a local list visits appended
  elements and falls back if the list name is rebound inside the loop.
- Flat assignment such as `a, b = b, a + b` evaluates the right-hand values
  first. The compiler also handles indexed targets and permutations of distinct
  local lists, such as `previous, current = current, previous`.
- Fixed returns such as `tuple[int, float]` support one to twelve `int`, `float`,
  and `bool` values. Use a literal tuple in the `return` statement.
- Exact `str` inputs support length, indexing, iteration, comparisons, and
  character membership in string literals. Operations use Unicode code points.
  Inputs with unpaired surrogates and string subclasses use Python for the call.

A function can request compact double output with the standard library's
`array` constructor. Its Python implementation returns the same array if the
native call falls back. With `verify=True`, tuple and array elements are
compared individually.

```python
from array import array
from rustfy import rustfy


@rustfy(verify=True)
def scale(samples: list[float], factor: float) -> array:
    output: list[float] = []
    for sample in samples:
        output.append(sample * factor)
    return array("d", output)
```

## Build cache

Entries live in `~/.cache/rustfy/<sha256>/`. The key includes the normalized AST
and signature, generator and native source, platform, architecture, and Python
extension compatibility. Generated Rust is under `src/lib.rs` in each entry.
On Windows the extension is a `.pyd`. On Linux and macOS it is a `.so`.
If a cache entry is missing its extension or the extension is empty, Rustfy
rebuilds that entry under the cache lock.

Set `RUSTFY_CACHE_DIR` to use another cache, or `RUSTFY_CARGO` to select a Cargo
executable. The first build normally fetches dependencies from the Cargo
registry. With the dependencies cached, set `CARGO_NET_OFFLINE=true` for an
offline build. See the [PyO3 build guide](https://pyo3.rs/v0.27.2/building-and-distribution.html#manual-builds)
for platform requirements.

## Benchmarks

```sh
rustfy bench benchmarks/moving_average.py
rustfy bench benchmarks/levenshtein.py
rustfy bench benchmarks/simulation.py
```

Windows 11 Pro build 26200, AMD Ryzen 7 5700X, CPython 3.14.3 x64, Cargo and
rustc 1.100.1. The table reports the median of five warm calls per backend on
identical inputs. Rust timings include PyO3 argument and result conversion.
The CLI reports build and the combined cost of three Python–Rust comparisons
separately. Cargo's local dependency registry was populated before this offline run.
The first build started with a fresh Cargo target directory, which the next
two builds reused.

| Workload | Size | Python (ms) | Rust (ms) | Speedup | Matches |
| --- | ---: | ---: | ---: | ---: | ---: |
| 100-period trailing mean | 2,000 closes | 7.969 | 0.212 | 37.54× | 3/3 |
| 100-period trailing mean | 1,000,000 closes | 3,882.301 | 118.993 | **32.63×** | 3/3 |
| Levenshtein | 120 code points per string | 2.102 | 0.025 | 82.74× | 3/3 |
| Levenshtein | 1,600 code points per string | 491.775 | 3.612 | **136.14×** | 3/3 |
| Damped oscillator simulation | 64 trajectories | 0.595 | 0.030 | 19.58× | 3/3 |
| Damped oscillator simulation | 12,000 trajectories | 119.854 | 5.433 | **22.06×** | 3/3 |

Initial extension builds took 13.652 s, 1.029 s, and 0.997 s in the order
shown. The smallest measured size with a faster native call was 2,000
closes, 120 code points, and 64 trajectories, respectively.

- The trailing mean directly sums each 100-price window using seeded synthetic
  candle closes. The first result aligns with the 100th close. Each output uses
  only the current and preceding closes. Both backends run the same direct
  window algorithm.
- The Levenshtein example computes edit distance with one scratch row on
  pre-encoded Unicode code points. Encoding happens before either timer.
- The simulation advances each seeded initial position through 96 symplectic
  Euler steps at `dt=0.01` and returns the mean final energy.

For a custom benchmark, set `BENCHMARK` in your script to a decorated function.
Define `benchmark_cases()` to yield pairs of `(size, positional_args)`. The CLI
runs the script and measures each size with the same arguments for both
implementations. Use `--repeats` to set the number of timed calls.

## Tests

```sh
python -m unittest discover -s tests -v
```

The GitHub Actions matrix builds and imports native extensions with CPython
3.10 to 3.14 on Windows, Ubuntu, and macOS. The suite checks cache reuse in a
new process, Python fallbacks, and the benchmark CLI. Other jobs build the
wheel and the sdist once, install both in new environments, and run the
differential stress test and a cache check against Rustfy 0.1.1 on the same
three systems. Those scripts are in `tools/`, with usage in `tools/README.md`.
They are not part of the wheel.

[MIT License](https://github.com/ErickCassoli/rustfy/blob/main/LICENSE)
