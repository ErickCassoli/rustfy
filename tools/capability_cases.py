"""Typical Python functions, written the way people write them, to map what Rustfy accepts.

Each function is plain Python with annotations. capability_map.py decorates every one,
runs it, and records whether it compiled to Rust, whether the result equals Python's, and
how the time compares. Some functions are supported today, some are not on purpose:
the point is an honest map, so natural code appears next to code that already works.
"""

import math
import random
from array import array

SCALE = 3
FACTOR = 1.5


# ---- A. scalar numeric loops -------------------------------------------------

def sum_squares(n: int) -> int:
    total = 0
    for i in range(n):
        total += i * i
    return total


def harmonic(n: int) -> float:
    total = 0.0
    for i in range(1, n + 1):
        total += 1.0 / i
    return total


def collatz_longest(limit: int) -> int:
    best = 0
    for start in range(1, limit):
        n = start
        steps = 0
        while n != 1:
            if n % 2 == 0:
                n //= 2
            else:
                n = 3 * n + 1
            steps += 1
        if steps > best:
            best = steps
    return best


def count_primes(limit: int) -> int:
    count = 0
    for n in range(2, limit):
        is_prime = True
        d = 2
        while d * d <= n:
            if n % d == 0:
                is_prime = False
                break
            d += 1
        if is_prime:
            count += 1
    return count


def fib_mod(n: int, m: int) -> int:
    a = 0
    b = 1
    for _ in range(n):
        a, b = b, (a + b) % m
    return a


def gcd_sum(n: int) -> int:
    total = 0
    for i in range(1, n):
        a = i
        b = n
        while b != 0:
            a, b = b, a % b
        total += a
    return total


def newton_sqrt_sum(n: int) -> float:
    total = 0.0
    for k in range(1, n + 1):
        value = k * 1.0
        guess = value
        for _ in range(20):
            guess = 0.5 * (guess + value / guess)
        total += guess
    return total


def integrate_square(n: int) -> float:
    h = 1.0 / n
    total = 0.0
    for i in range(n):
        x = (i + 0.5) * h
        total += x * x * h
    return total


def mandelbrot_count(size: int, max_iter: int) -> int:
    inside = 0
    for py in range(size):
        for px in range(size):
            cr = -2.0 + 3.0 * px / size
            ci = -1.5 + 3.0 * py / size
            zr = 0.0
            zi = 0.0
            it = 0
            while zr * zr + zi * zi <= 4.0 and it < max_iter:
                zr, zi = zr * zr - zi * zi + cr, 2.0 * zr * zi + ci
                it += 1
            if it == max_iter:
                inside += 1
    return inside


def lcg_mean(n: int, seed: int) -> float:
    state = seed
    total = 0.0
    for _ in range(n):
        state = (state * 1103515245 + 12345) % 2147483648
        total += state / 2147483648.0
    return total / n


def small_scalar(a: float, b: float) -> float:
    return a - b if a > b else b - a


def with_defaults(n: int, step: int = 3, *, offset: int = 2) -> int:
    total = 0
    for i in range(0, n, step):
        total += i + offset
    return total


# ---- B. lists and arrays -----------------------------------------------------

def dot(a: list[float], b: list[float]) -> float:
    total = 0.0
    for i in range(len(a)):
        total += a[i] * b[i]
    return total


def prefix_sum(v: list[float]) -> list[float]:
    out: list[float] = []
    total = 0.0
    for i in range(len(v)):
        total += v[i]
        out.append(total)
    return out


def scale_list(v: list[float], k: float) -> list[float]:
    out: list[float] = []
    for i in range(len(v)):
        out.append(v[i] * k)
    return out


def moving_avg_direct(v: list[float], w: int) -> list[float]:
    out: list[float] = []
    for end in range(w - 1, len(v)):
        total = 0.0
        for j in range(end - w + 1, end + 1):
            total += v[j]
        out.append(total / w)
    return out


def moving_avg_rolling(v: list[float], w: int) -> list[float]:
    out: list[float] = []
    total = 0.0
    for i in range(w):
        total += v[i]
    out.append(total / w)
    for i in range(w, len(v)):
        total -= v[i - w]
        total += v[i]
        out.append(total / w)
    return out


def histogram(v: list[int], bins: int) -> list[int]:
    counts: list[int] = []
    for _ in range(bins):
        counts.append(0)
    for x in v:
        counts[x % bins] += 1
    return counts


def count_above(v: list[float], threshold: float) -> int:
    count = 0
    for x in v:
        if x > threshold:
            count += 1
    return count


def max_value(v: list[float]) -> float:
    best = v[0]
    for x in v:
        if x > best:
            best = x
    return best


def insertion_sort(v: list[float]) -> list[float]:
    out: list[float] = []
    for x in v:
        out.append(x)
    for i in range(1, len(out)):
        j = i
        while j > 0 and out[j - 1] > out[j]:
            out[j - 1], out[j] = out[j], out[j - 1]
            j -= 1
    return out


def mean_std(v: list[float]) -> tuple[float, float]:
    n = len(v)
    total = 0.0
    for i in range(n):
        total += v[i]
    mean = total / n
    var = 0.0
    for i in range(n):
        d = v[i] - mean
        var += d * d
    return mean, (var / n) ** 0.5


def normalize(v: list[float]) -> list[float]:
    lo = v[0]
    hi = v[0]
    for i in range(len(v)):
        lo = min(lo, v[i])
        hi = max(hi, v[i])
    out: list[float] = []
    span = hi - lo
    for i in range(len(v)):
        out.append((v[i] - lo) / span)
    return out


def matmul_flat(a: list[float], b: list[float], n: int) -> list[float]:
    out: list[float] = []
    for i in range(n):
        for j in range(n):
            total = 0.0
            for k in range(n):
                total += a[i * n + k] * b[k * n + j]
            out.append(total)
    return out


def pairwise_abs_sum(x: list[float]) -> float:
    total = 0.0
    for i in range(len(x)):
        for j in range(i + 1, len(x)):
            total += abs(x[i] - x[j])
    return total


def convolve(a: list[float], b: list[float]) -> list[float]:
    out: list[float] = []
    for _ in range(len(a) + len(b) - 1):
        out.append(0.0)
    for i in range(len(a)):
        for j in range(len(b)):
            out[i + j] += a[i] * b[j]
    return out


def sieve(n: int) -> list[int]:
    flags: list[int] = []
    for _ in range(n + 1):
        flags.append(1)
    primes: list[int] = []
    for i in range(2, n + 1):
        if flags[i] == 1:
            primes.append(i)
            for j in range(i * i, n + 1, i):
                flags[j] = 0
    return primes


def levenshtein_codepoints(a: list[int], b: list[int]) -> int:
    prev: list[int] = []
    cur: list[int] = []
    for j in range(len(b) + 1):
        prev.append(j)
        cur.append(0)
    for i in range(len(a)):
        cur[0] = i + 1
        for j in range(len(b)):
            cost = 0
            if a[i] != b[j]:
                cost = 1
            cur[j + 1] = min(prev[j + 1] + 1, cur[j] + 1, prev[j] + cost)
        for j in range(len(b) + 1):
            prev[j] = cur[j]
    return prev[len(b)]


def sum_builtin(v: list[float]) -> float:
    return sum(v)


def squares_comprehension(v: list[float]) -> list[float]:
    return [x * x for x in v]


def row_sums(m: list[list[float]]) -> list[float]:
    out: list[float] = []
    for i in range(len(m)):
        total = 0.0
        for j in range(len(m[i])):
            total += m[i][j]
        out.append(total)
    return out


# ---- C. strings --------------------------------------------------------------

def count_vowels(s: str) -> int:
    count = 0
    for ch in s:
        if ch == "a" or ch == "e" or ch == "i" or ch == "o" or ch == "u":
            count += 1
    return count


def count_vowels_in(s: str) -> int:
    count = 0
    for ch in s:
        if ch in "aeiou":
            count += 1
    return count


def hamming(a: str, b: str) -> int:
    count = 0
    for i in range(len(a)):
        if a[i] != b[i]:
            count += 1
    return count


def levenshtein_str(a: str, b: str) -> int:
    prev: list[int] = []
    cur: list[int] = []
    for j in range(len(b) + 1):
        prev.append(j)
        cur.append(0)
    for i in range(len(a)):
        cur[0] = i + 1
        for j in range(len(b)):
            cost = 0
            if a[i] != b[j]:
                cost = 1
            cur[j + 1] = min(prev[j + 1] + 1, cur[j] + 1, prev[j] + cost)
        prev, cur = cur, prev
    return prev[len(b)]


def is_palindrome(s: str) -> bool:
    i = 0
    j = len(s) - 1
    while i < j:
        if s[i] != s[j]:
            return False
        i += 1
        j -= 1
    return True


def word_count(s: str) -> int:
    return len(s.split())


def concat_text(n: int) -> str:
    return "x" * n


# ---- D. language features ----------------------------------------------------

def scaled_total(n: int) -> int:
    total = 0
    for i in range(n):
        total += i * SCALE
    return total


def in_unit_interval_count(v: list[float]) -> int:
    count = 0
    for i in range(len(v)):
        if 0.0 <= v[i] < 1.0:
            count += 1
    return count


def exp_sum(n: int) -> float:
    total = 0.0
    for i in range(n):
        total += math.exp(-i / 1000.0)
    return total


def truncate_sum(v: list[float]) -> int:
    total = 0
    for i in range(len(v)):
        total += int(v[i] * 2.5)
    return total


def helper_square(x: float) -> float:
    return x * x


def uses_helper(v: list[float]) -> float:
    total = 0.0
    for i in range(len(v)):
        total += helper_square(v[i])
    return total


def fib_recursive(n: int) -> int:
    if n < 2:
        return n
    return fib_recursive(n - 1) + fib_recursive(n - 2)


def dict_counts(v: list[int]) -> int:
    seen = {}
    for x in v:
        seen[x] = seen.get(x, 0) + 1
    return len(seen)


# ---- argument builders -------------------------------------------------------

def _floats(size, seed=7, low=-100.0, high=100.0):
    rng = random.Random(seed)
    return [rng.uniform(low, high) for _ in range(size)]


def _ints(size, seed=7, high=1_000_000):
    rng = random.Random(seed)
    return [rng.randrange(high) for _ in range(size)]


def _text(size, seed=7, alphabet="abcdefghijklmnopqrstuvwxyz"):
    rng = random.Random(seed)
    return "".join(rng.choice(alphabet) for _ in range(size))


def _palindrome(size):
    half = _text(size // 2, seed=11)
    return half + half[::-1]


class Case:
    def __init__(self, function, category, small, large, make, note=""):
        self.function = function
        self.name = function.__name__
        self.category = category
        self.small = small
        self.large = large
        self.make = make
        self.note = note


def build_cases():
    one = lambda size: (size,)
    return [
        Case(sum_squares, "A scalar loop", 100, 1_000_000, one),
        Case(harmonic, "A scalar loop", 100, 1_000_000, one),
        Case(collatz_longest, "A scalar loop", 50, 3_000, one),
        Case(count_primes, "A scalar loop", 100, 30_000, one),
        Case(fib_mod, "A scalar loop", 100, 1_000_000, lambda s: (s, 1_000_000_007), "a, b = b, a + b"),
        Case(gcd_sum, "A scalar loop", 100, 30_000, one, "a, b = b, a % b"),
        Case(newton_sqrt_sum, "A scalar loop", 10, 20_000, one),
        Case(integrate_square, "A scalar loop", 100, 1_000_000, one),
        Case(mandelbrot_count, "A scalar loop", 10, 80, lambda s: (s, 100), "tuple assignment in a while loop"),
        Case(lcg_mean, "A scalar loop", 100, 1_000_000, lambda s: (s, 12345)),
        Case(small_scalar, "A scalar loop", 1, 1, lambda s: (1.5, 2.5), "a tiny function: measures the per-call cost"),
        Case(with_defaults, "A scalar loop", 100, 1_000_000, one, "default and keyword-only arguments"),
        Case(dot, "B list", 100, 100_000, lambda s: (_floats(s, 1), _floats(s, 2))),
        Case(prefix_sum, "B list", 100, 100_000, lambda s: (_floats(s),)),
        Case(scale_list, "B list", 100, 100_000, lambda s: (_floats(s), 1.5), "elementwise: conversion dominates"),
        Case(moving_avg_direct, "B list", 200, 20_000, lambda s: (_floats(s), 100)),
        Case(moving_avg_rolling, "B list", 200, 100_000, lambda s: (_floats(s), 100)),
        Case(histogram, "B list", 100, 100_000, lambda s: (_ints(s), 64), "for x in v and counts[i] += 1"),
        Case(count_above, "B list", 100, 100_000, lambda s: (_floats(s), 0.0), "for x in v"),
        Case(max_value, "B list", 100, 100_000, lambda s: (_floats(s),), "for x in v"),
        Case(insertion_sort, "B list", 50, 1_500, lambda s: (_floats(s),), "swap with v[i], v[j] = v[j], v[i]"),
        Case(mean_std, "B list", 100, 100_000, lambda s: (_floats(s),), "returns a tuple"),
        Case(normalize, "B list", 100, 100_000, lambda s: (_floats(s),)),
        Case(matmul_flat, "B list", 8, 70, lambda s: (_floats(s * s, 3), _floats(s * s, 4), s)),
        Case(pairwise_abs_sum, "B list", 50, 1_200, lambda s: (_floats(s),)),
        Case(convolve, "B list", 50, 1_000, lambda s: (_floats(s, 5), _floats(max(2, s // 2), 6)), "out[i + j] += x"),
        Case(sieve, "B list", 100, 300_000, one),
        Case(levenshtein_codepoints, "B list", 100, 1_000,
             lambda s: ([ord(c) for c in _text(s, 1)], [ord(c) for c in _text(s, 2)]), "pre-encoded code points"),
        Case(sum_builtin, "B list", 100, 100_000, lambda s: (_floats(s),), "builtin sum()"),
        Case(squares_comprehension, "B list", 100, 100_000, lambda s: (_floats(s),), "list comprehension"),
        Case(row_sums, "B list", 10, 300,
             lambda s: ([_floats(s, i) for i in range(s)],), "list[list[float]]"),
        Case(count_vowels, "C string", 100, 100_000, lambda s: (_text(s),), "for ch in s"),
        Case(count_vowels_in, "C string", 100, 100_000, lambda s: (_text(s),), "ch in 'aeiou'"),
        Case(hamming, "C string", 100, 100_000, lambda s: (_text(s, 1), _text(s, 2))),
        Case(levenshtein_str, "C string", 100, 1_000, lambda s: (_text(s, 1, "abcdefgh"), _text(s, 2, "abcdefgh")),
             "plain str arguments"),
        Case(is_palindrome, "C string", 100, 100_000, lambda s: (_palindrome(s),)),
        Case(word_count, "C string", 100, 100_000, lambda s: (_text(s, 3, "abc "),), "str.split()"),
        Case(concat_text, "C string", 100, 100_000, one, "returns str"),
        Case(scaled_total, "D feature", 100, 1_000_000, one, "module-level constant"),
        Case(in_unit_interval_count, "D feature", 100, 100_000, lambda s: (_floats(s, 9, -1.0, 2.0),), "0.0 <= x < 1.0"),
        Case(exp_sum, "D feature", 100, 100_000, one, "math.exp"),
        Case(truncate_sum, "D feature", 100, 100_000, lambda s: (_floats(s),), "int(x)"),
        Case(uses_helper, "D feature", 100, 100_000, lambda s: (_floats(s),), "calls another function"),
        Case(fib_recursive, "D feature", 5, 5, one, "recursion"),
        Case(dict_counts, "D feature", 100, 100_000, lambda s: (_ints(s, 7, 5000),), "dict"),
    ]


def array_input_case():
    """The same dot product, with array('d') arguments instead of lists."""
    return Case(dot, "B list", 100, 100_000,
                lambda s: (array("d", _floats(s, 1)), array("d", _floats(s, 2))), "array('d') arguments")
