"""Test A/B test variant assignment (hash-based, deterministic per user)."""
def test_assign_variant_deterministic_for_user_id():
    from backend.app.landing.ab_test import assign_variant
    v1 = assign_variant("experiment_a", user_id="user_123", variants=["control", "treatment"])
    v2 = assign_variant("experiment_a", user_id="user_123", variants=["control", "treatment"])
    assert v1 == v2


def test_assign_variant_returns_one_of_variants():
    from backend.app.landing.ab_test import assign_variant
    variants = ["control", "treatment_a", "treatment_b"]
    for i in range(200):
        v = assign_variant("exp", user_id=f"user_{i}", variants=variants)
        assert v in variants


def test_assign_variant_distributes_roughly_evenly():
    from backend.app.landing.ab_test import assign_variant
    variants = ["a", "b"]
    counts = {"a": 0, "b": 0}
    for i in range(2000):
        v = assign_variant("exp", user_id=f"user_{i}", variants=variants)
        counts[v] += 1
    # Each variant should get ~50% (allow 45-55% tolerance for 2k sample)
    assert 900 < counts["a"] < 1100
    assert 900 < counts["b"] < 1100


def test_assign_variant_with_weights():
    from backend.app.landing.ab_test import assign_variant
    # 80% control, 20% treatment
    counts = {"control": 0, "treatment": 0}
    for i in range(2000):
        v = assign_variant(
            "exp", user_id=f"u{i}", variants=["control", "treatment"],
            weights=[0.8, 0.2],
        )
        counts[v] += 1
    # 80/20 split ±5%
    assert 1500 < counts["control"] < 1700
    assert 300 < counts["treatment"] < 500


def test_assign_variant_empty_raises():
    from backend.app.landing.ab_test import assign_variant
    import pytest
    with pytest.raises(ValueError):
        assign_variant("x", user_id="u", variants=[])


def test_assign_variant_weights_mismatch_raises():
    from backend.app.landing.ab_test import assign_variant
    import pytest
    with pytest.raises(ValueError):
        assign_variant("x", user_id="u", variants=["a", "b"], weights=[0.5])


def test_different_experiments_different_variants():
    """Same user can be in 'control' for exp A and 'treatment' for exp B."""
    from backend.app.landing.ab_test import assign_variant
    v_a = assign_variant("exp_a", user_id="user_1", variants=["control", "treatment"])
    v_b = assign_variant("exp_b", user_id="user_1", variants=["control", "treatment"])
    # v_a and v_b may differ; we just verify both are valid
    assert v_a in ("control", "treatment")
    assert v_b in ("control", "treatment")
