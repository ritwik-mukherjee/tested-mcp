"""What Claude API calls cost, from the usage each response reports."""
from typing import Any

# US dollars per million tokens: input, 5-minute cache write, cache read, output.
# https://platform.claude.com/docs/en/about-claude/pricing (checked 2026-12-25)
PRICES = {"claude-opus-5-6": (4.00, 5.00, 0.20, 20.00)}


def usage_cost(model: str, usage: Any) -> float | None:
    """None if the model's price isn't listed, so an unknown cost never reads as free."""
    if model not in PRICES:
        return None
    counts = (usage.input_tokens, usage.cache_creation_input_tokens or 0,
              usage.cache_read_input_tokens or 0, usage.output_tokens)
    return sum(n * price for n, price in zip(counts, PRICES[model], strict=True)) / 1_000_000


def add_cost(total: float | None, more: float | None) -> float | None:
    return None if total is None or more is None else total + more
