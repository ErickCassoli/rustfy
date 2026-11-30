from itertools import accumulate
from random import Random

from rustfy import rustfy


@rustfy(verify=True)
def moving_average(closes: list[float], width: int) -> list[float]:
    """Direct trailing-window mean, starting at the first full window."""
    output: list[float] = []
    for end in range(width - 1, len(closes)):
        total = 0.0
        for index in range(end - width + 1, end + 1):
            total += closes[index]
        output.append(total / width)
    return output


BENCHMARK = moving_average


def benchmark_cases():
    for size in (2_000, 1_000_000):
        rng = Random(1801)
        moves = (rng.uniform(-0.3, 0.3) for _ in range(size - 1))
        closes = list(accumulate(moves, initial=2_000.0))
        yield size, (closes, 100)
