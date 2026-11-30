# Changelog

## 0.1.1 - unreleased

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
