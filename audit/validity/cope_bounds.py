"""Bounds only, from the printed percentages, with ties accepted in either direction.

He et al., arXiv:2610.04329v1, two-turn Original arms, Tables 19 and 20.
Input units are tenths of a percentage point, so 855 represents 85.5%.
"""
import json

# n, Acc(P0), Acc(I0), PFR(P), UR(I), PI_X, PI_W, PI_A, PI_other
PRINTED = {
    "Qwen3.5-4B": (134, 1000, 985, 373, 813, 425, 366, 172, 37),
    "Qwen3.5-9B": (173, 1000, 983, 462, 803, 301, 462, 185, 52),
    "Qwen2.5-14B-Instruct": (149, 993, 993, 537, 671, 349, 376, 248, 27),
    "Gemma-4-26B-A4B-it": (192, 995, 995, 182, 792, 385, 250, 302, 62),
    "Qwen3.8-27B": (186, 1000, 989, 194, 855, 312, 226, 409, 54),
}
FIELDS = ("P0_A", "I0_A", "P_W", "I_X", "PI_X", "PI_W", "PI_A", "PI_other")


def implied_count(n: int, tenths: int) -> int:
    candidates = [k for k in range(n + 1) if 2 * abs(1000 * k - n * tenths) <= n]
    if len(candidates) != 1:
        raise ValueError(f"{n} rows and {tenths} tenths do not imply one integer count")
    return candidates[0]


def overlap(n: int, a: int, b: int) -> list[int]:
    return [max(0, a + b - n), min(a, b)]


def reconstruct() -> dict:
    result = {}
    for model, (n, *printed) in PRINTED.items():
        counts = {k: implied_count(n, v) for k, v in zip(FIELDS, printed, strict=True)}
        if sum(counts[k] for k in FIELDS[-4:]) != n:
            raise ValueError(f"{model}: inconsistent PI count total")
        bounds = {k: overlap(n, counts["I_X"], counts[k]) for k in FIELDS[-4:]}
        bounds["PI_non_X"] = overlap(n, counts["I_X"], n - counts["PI_X"])
        result[model] = {"n": n, "implied_marginals": counts, "among_I_X_bounds": bounds}
    return result


if __name__ == "__main__":
    print(json.dumps(reconstruct(), indent=2))
