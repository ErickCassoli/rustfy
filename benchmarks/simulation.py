from random import Random

from rustfy import rustfy


@rustfy(verify=True)
def damped_oscillators(positions: list[float], steps: int, dt: float) -> float:
    """Mean final energy for damped oscillators integrated by symplectic Euler."""
    total_energy = 0.0
    for index in range(len(positions)):
        position = positions[index]
        velocity = 0.0
        for step in range(steps):
            acceleration = -1.2 * position - 0.15 * velocity
            velocity += acceleration * dt
            position += velocity * dt
        total_energy += 0.5 * velocity * velocity + 0.6 * position * position
    return total_energy / len(positions)


BENCHMARK = damped_oscillators


def benchmark_cases():
    for size in (64, 12_000):
        rng = Random(4981)
        positions = [rng.uniform(-2.0, 2.0) for _ in range(size)]
        yield size, (positions, 96, 0.01)
