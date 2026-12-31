"""Token-usage normalisation and estimated-cost accounting.

Shared by the kernel (``--prices`` / ``--max-cost``), the terminal UIs and
session reports.  Prices follow the same convention as the benchmark scripts:
CNY per 1,000,000 tokens, given as ``input,cache_read,output``.

Different wire protocols report usage differently:

* Anthropic: ``input_tokens`` (uncached), ``cache_read_input_tokens``,
  ``cache_creation_input_tokens``, ``output_tokens``.
* OpenAI-compatible: ``prompt_tokens`` (includes cached), ``completion_tokens``
  and ``prompt_tokens_details.cached_tokens``.
* Ollama native: ``prompt_eval_count`` / ``eval_count``.

``normalize_usage`` maps all of them onto one shape so the cost estimate is
comparable across providers.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

USAGE_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")


def empty_usage() -> Dict[str, int]:
    return {k: 0 for k in USAGE_KEYS}


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def normalize_usage(usage: Optional[Dict[str, Any]]) -> Dict[str, int]:
    """Return a normalised usage dict for one model response."""
    u = usage if isinstance(usage, dict) else {}
    prompt = _int(u.get("prompt_tokens") or u.get("input_tokens") or u.get("prompt_eval_count"))
    completion = _int(u.get("completion_tokens") or u.get("output_tokens") or u.get("eval_count"))
    if any(k in u for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")):
        # Anthropic-style: input_tokens excludes cache reads/writes.
        input_tokens = _int(u.get("input_tokens"))
        cache_read = _int(u.get("cache_read_input_tokens"))
        cache_write = _int(u.get("cache_creation_input_tokens"))
    else:
        details = u.get("prompt_tokens_details")
        cached = _int(details.get("cached_tokens")) if isinstance(details, dict) else 0
        cache_read = cached
        cache_write = 0
        input_tokens = max(0, prompt - cached)
    return {
        "input_tokens": input_tokens,
        "cache_read_input_tokens": cache_read,
        "cache_creation_input_tokens": cache_write,
        "output_tokens": completion,
    }


def add_usage(totals: Dict[str, int], usage: Optional[Dict[str, Any]]) -> Dict[str, int]:
    """Add one normalised response usage into ``totals`` in place."""
    for k, v in normalize_usage(usage).items():
        totals[k] = int(totals.get(k, 0)) + v
    return totals


def parse_prices(spec: str) -> Optional[Dict[str, float]]:
    """Parse ``input,cache_read,output`` CNY per 1M tokens; empty/None -> None."""
    if not spec:
        return None
    parts = [p.strip() for p in str(spec).split(",") if p.strip() != ""]
    if len(parts) != 3:
        raise ValueError("prices must be 'input,cache_read,output' (CNY per 1M tokens)")
    try:
        inp, cache, out = (float(p) for p in parts)
    except ValueError:
        raise ValueError("prices must be numbers, e.g. 1,0.1,4")
    if inp < 0 or cache < 0 or out < 0:
        raise ValueError("prices must be non-negative")
    return {"input": inp, "cache_read": cache, "output": out}


def estimate_cost(totals: Optional[Dict[str, int]], prices: Optional[Dict[str, float]]) -> Optional[float]:
    """Estimated cost in CNY for a normalised usage dict, or None without prices."""
    if not prices or not isinstance(totals, dict):
        return None
    try:
        p_in = float(prices["input"])
        p_cache = float(prices.get("cache_read", prices["input"]))
        p_out = float(prices["output"])
    except (KeyError, TypeError, ValueError):
        return None
    billed_input = _int(totals.get("input_tokens")) + _int(totals.get("cache_creation_input_tokens"))
    cost = (
        billed_input * p_in
        + _int(totals.get("cache_read_input_tokens")) * p_cache
        + _int(totals.get("output_tokens")) * p_out
    ) / 1_000_000.0
    return round(cost, 6)


def format_usage(totals: Optional[Dict[str, int]]) -> str:
    """Compact human-readable token line, e.g. 'input=12,345 cache_read=0 output=678'."""
    t = totals if isinstance(totals, dict) else {}
    return "input=%s cache_read=%s output=%s" % (
        "{:,}".format(_int(t.get("input_tokens")) + _int(t.get("cache_creation_input_tokens"))),
        "{:,}".format(_int(t.get("cache_read_input_tokens"))),
        "{:,}".format(_int(t.get("output_tokens"))),
    )
