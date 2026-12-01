from rustfy import rustfy


@rustfy(mode="build", verify=True)
def total_energy(samples: list[float]) -> float:
    total = 0.0
    for sample in samples:
        total += sample * sample
    return total


@rustfy(mode="build", verify=True)
def count_vowels(text: str) -> int:
    total = 0
    for char in text:
        if char in "aeiouáéíóú":
            total += 1
    return total


@rustfy(mode="build", verify=True)
def count_words(text: str) -> int:
    return len(text.split())
