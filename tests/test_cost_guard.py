"""Test cost guard — daily cap, kill switch, per-provider rates."""
def test_cost_guard_init_with_default_limit():
    from backend.app.ai.cost_guard import CostGuard
    g = CostGuard(daily_limit_usd=5.0)
    assert g.limit == 5.0
    assert g.spent_today == 0.0

def test_cost_guard_check_budget_under_limit():
    from backend.app.ai.cost_guard import CostGuard
    g = CostGuard(daily_limit_usd=5.0)
    g._spent = 1.0
    assert g.check_budget(estimated_cost_usd=3.0) is True

def test_cost_guard_check_budget_over_limit():
    from backend.app.ai.cost_guard import CostGuard
    g = CostGuard(daily_limit_usd=5.0)
    g._spent = 4.0
    assert g.check_budget(estimated_cost_usd=2.0) is False

def test_cost_guard_kill_switch_zero_limit_blocks_all():
    from backend.app.ai.cost_guard import CostGuard
    g = CostGuard(daily_limit_usd=0.0)
    assert g.check_budget(0.01) is False

def test_cost_guard_record_actual_uses_provider_rates():
    from backend.app.ai.cost_guard import CostGuard
    g = CostGuard(daily_limit_usd=5.0)
    # Gemini 2.5 Flash: input $0.075/1M, output $0.30/1M
    cost = g.record_actual(provider="gemini", input_tokens=1_000_000, output_tokens=1_000_000)
    assert abs(cost - 0.375) < 0.001
    assert g.spent_today == cost

def test_cost_guard_set_limit_updates():
    from backend.app.ai.cost_guard import CostGuard
    g = CostGuard(daily_limit_usd=5.0)
    g.set_limit(10.0)
    assert g.limit == 10.0

def test_cost_guard_reset_daily_zeroes_spent():
    from backend.app.ai.cost_guard import CostGuard
    g = CostGuard(daily_limit_usd=5.0)
    g._spent = 3.0
    g.reset_daily()
    assert g.spent_today == 0.0

def test_cost_guard_unknown_provider_zero_cost():
    from backend.app.ai.cost_guard import CostGuard
    g = CostGuard()
    cost = g.record_actual(provider="unknown", input_tokens=1000, output_tokens=1000)
    assert cost == 0.0
    assert g.spent_today == 0.0
