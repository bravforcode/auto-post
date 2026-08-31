"""A/B test variant assignment. Deterministic per (experiment, user_id).

Why deterministic: same user always sees the same variant, so the
comparison is between users, not within users (which is statistically
cleaner for small samples).

For production scale, replace with GrowthBook (open source, warehouse-native).
This module is the thin client; the v1 implementation is hash-based and
has no external dependency.
"""
from __future__ import annotations
import hashlib


def assign_variant(experiment: str, *, user_id: str, variants: list[str], weights: list[float] | None = None) -> str:
    """Return the variant for this (experiment, user_id).

    Args:
        experiment: experiment name (stable across runs)
        user_id: stable user identifier (hashed visitor id, user id, etc)
        variants: list of variant names
        weights: optional list of weights, must match len(variants). If None, equal weights.
    """
    if not variants:
        raise ValueError("variants must be non-empty")
    if weights is not None and len(weights) != len(variants):
        raise ValueError("weights must match variants length")
    if weights is None:
        weights = [1.0 / len(variants)] * len(variants)
    # Deterministic hash
    raw = f"{experiment}|{user_id}".encode("utf-8")
    h = int.from_bytes(hashlib.sha256(raw).digest()[:4], "big")
    bucket = h / (2**32)  # 0..1
    cumulative = 0.0
    for variant, weight in zip(variants, weights):
        cumulative += weight
        if bucket < cumulative:
            return variant
    return variants[-1]  # floating point edge case
