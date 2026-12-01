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
