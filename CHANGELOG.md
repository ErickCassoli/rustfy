# Changelog

## 0.1.2 - 2026-12-01

### Added

- Compile direct iteration over numeric lists, `for value in items`, and
  augmented assignment to elements of local lists, `items[i] += value`.
- Compile flat parallel assignments such as `a, b = b, a + b`, and swaps of
  local lists.
- Return fixed tuples of one to twelve `int`, `float`, and `bool` values.
  `verify=True` compares them element by element.
- Accept read-only `str` inputs for length, indexing, iteration, comparisons,
  and character membership in string literals, using Unicode code points.
  Unpaired surrogates and `str` subclasses use Python for that call.
- Return `array('d', values)` from `list[float]` kernels without creating a
  Python float for each element. `verify=True` checks the type, the format,
  and each element.

### Compatibility

- The public API does not change. Of the 52 example functions in
  `tools/capability_cases.py`, 20 compile under 0.1.1 and all 20 keep the same
  cache key, so an extension that 0.1.1 built is reused without Cargo. 14 more
  functions now compile.
- Code outside the supported subset still falls back to Python for the call and
  keeps the original result or exception.

### Development tools

- `tools/` holds the differential stress test, the capability map, and the
  benchmark scripts. They are not part of the wheel.

## 0.1.1 - 2026-12-01

### Fixed

- `verify=True` rejects a native result whose zero has the opposite sign from
  the Python result (`-0.0` versus `0.0`). Before, `math.isclose` accepted the
  pair and the wrong sign was returned.
- A cache entry whose extension is missing or empty is rebuilt under the cache
  lock. Before, the decorated function stayed on Python until the entry was
  deleted by hand.

### Documentation

- The README installs from PyPI with `pip install rustfy`, and says that the
  first call of a decorated function needs Cargo and a native linker.

### Compatibility

- The supported subset, the generated Rust, and the cache key are unchanged.
  Entries built by 0.1.0 are reused without a rebuild.

## 0.1.0 - 2026-11-30

- First release.
