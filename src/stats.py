from __future__ import annotations

from statistics import NormalDist


def wilson_interval(successes: int, total: int, confidence_level: float = 0.95) -> tuple[float, float]:
    if total <= 0:
        return (0.0, 0.0)
    if not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be between 0 and 1.")
    z = NormalDist().inv_cdf(1.0 - (1.0 - confidence_level) / 2.0)
    p_hat = successes / total
    denominator = 1.0 + z * z / total
    center = (p_hat + z * z / (2.0 * total)) / denominator
    margin = z * ((p_hat * (1.0 - p_hat) / total + z * z / (4.0 * total * total)) ** 0.5) / denominator
    return (max(0.0, center - margin), min(1.0, center + margin))


def wilson_lower_bound(successes: int, total: int, z: float = 1.96) -> float:
    """Wilson score lower bound taking z directly (e.g. 1.96 for 95%)."""
    if total <= 0:
        return 0.0
    p_hat = successes / total
    denom = 1.0 + z * z / total
    center = (p_hat + z * z / (2.0 * total)) / denom
    margin = z * ((p_hat * (1.0 - p_hat) / total + z * z / (4.0 * total * total)) ** 0.5) / denom
    return max(0.0, center - margin)


def probability_from_counts(counts: dict[str, int], passing: set[str]) -> tuple[float, int, int]:
    total = sum(int(value) for value in counts.values())
    successes = sum(int(counts.get(bitstring, 0)) for bitstring in passing)
    return (successes / total if total else 0.0, successes, total)
