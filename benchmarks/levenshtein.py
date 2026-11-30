from rustfy import rustify


@rustify(verify=True)
def levenshtein(left: list[int], right: list[int]) -> int:
    """Levenshtein distance on Unicode code points, with one scratch row."""
    row: list[int] = []
    for j in range(len(right) + 1):
        row.append(j)

    for i in range(1, len(left) + 1):
        symbol = left[i - 1]
        diagonal = row[0]
        row[0] = i
        for j in range(1, len(right) + 1):
            above = row[j]
            substitution = 0 if symbol == right[j - 1] else 1
            row[j] = min(above + 1, row[j - 1] + 1, diagonal + substitution)
            diagonal = above

    return row[len(right)]


BENCHMARK = levenshtein


def benchmark_cases():
    variants = (
        "The café closes at six. Please leave the keys at the desk. ",
        "The cafe closes at 6 pm. Leave your keys with the front desk. ",
    )
    for size in (120, 1_600):
        encoded = tuple(list(map(ord, (text * (size // len(text) + 1))[:size])) for text in variants)
        yield size, encoded
