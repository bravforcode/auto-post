"""Pricing table for AI cost guard.

Source: OpenAI (https://openai.com/api/pricing/) and Anthropic
(https://www.anthropic.com/pricing) public pricing pages, as of 2026-08.

Updates: when a new model ships, add a row here. Unknown models raise
KeyError from `compute_cost_usd` so a typo in `model="..."` fails loud
rather than silently bypassing the cap.

Units: USD per 1 million tokens. embedding models have output=0 (you
only pay for input).
"""

# OpenAI
MODEL_PRICING_USD_PER_1M = {
    "gpt-4o-mini":                 {"input": 0.15,  "output": 0.60},
    "gpt-4o":                      {"input": 2.50,  "output": 10.00},
    "gpt-4-turbo":                 {"input": 10.00, "output": 30.00},
    "gpt-3.5-turbo":               {"input": 0.50,  "output": 1.50},
    "text-embedding-3-small":      {"input": 0.02,  "output": 0.0},
    "text-embedding-3-large":      {"input": 0.13,  "output": 0.0},
    # Anthropic
    "claude-3-5-sonnet-20241022":  {"input": 3.00,  "output": 15.00},
    "claude-3-5-haiku-20241022":   {"input": 0.80,  "output": 4.00},
    "claude-3-haiku-20240307":     {"input": 0.25,  "output": 1.25},
    "claude-3-opus-20240229":      {"input": 15.00, "output": 75.00},
}

DEFAULT_DAILY_CAP_USD = 5.0



class UnknownModelError(ValueError, KeyError):
    """Typed unknown-model error compatible with older KeyError callers."""


def compute_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Return the USD cost for one API call. Raises ValueError for
    unknown models so a typo in the model string fails loud with
    a typed exception callers can handle cleanly (catching
    KeyError leaks dict-lookup semantics)."""
    try:
        p = MODEL_PRICING_USD_PER_1M[model]
    except KeyError as exc:
        raise UnknownModelError(
            f"unknown model {model!r}; add it to MODEL_PRICING_USD_PER_1M "
            f"in backend/app/ai/cost_table.py or pick a known model"
        ) from exc
    return (prompt_tokens * p["input"] + completion_tokens * p["output"]) / 1_000_000
