"""Cost and latency tracking decorator for LLM calls.

Wraps BaseChatModel.invoke with LangSmith @traceable metadata:
  model_used, input_tokens, output_tokens, estimated_cost_usd, latency_ms.
"""
from __future__ import annotations

import time
from functools import wraps
from typing import Any

# Static pricing table (USD per 1K tokens, as of 2026-11)
_PRICING: dict[str, dict[str, float]] = {
    "gemini-2.0-flash": {"input": 0.0, "output": 0.0},  # free tier
    "gemini-1.5-flash": {"input": 0.0, "output": 0.0},  # free tier
    "claude-sonnet-4-5": {"input": 0.003, "output": 0.015},
    "gpt-4o-mini": {"input": 0.00015, "output": 0.0006},
    "llama3.2": {"input": 0.0, "output": 0.0},  # local
}


def _estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pricing = _PRICING.get(model, {"input": 0.0, "output": 0.0})
    return (input_tokens * pricing["input"] + output_tokens * pricing["output"]) / 1000.0


def track_cost(model_name: str) -> Any:
    """Decorator factory — wraps a callable that returns a ChatModel response."""
    def decorator(fn: Any) -> Any:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            start = time.perf_counter()
            result = fn(*args, **kwargs)
            latency_ms = int((time.perf_counter() - start) * 1000)

            usage = getattr(result, "usage_metadata", None) or {}
            input_tokens = usage.get("input_tokens", 0)
            output_tokens = usage.get("output_tokens", 0)
            cost = _estimate_cost(model_name, input_tokens, output_tokens)

            # Attach metadata to the result for LangSmith tracing
            if not hasattr(result, "_tracking"):
                try:
                    object.__setattr__(result, "_tracking", {})
                except (AttributeError, TypeError):
                    pass
            try:
                result._tracking = {  # type: ignore[attr-defined]
                    "model_used": model_name,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "estimated_cost_usd": cost,
                    "latency_ms": latency_ms,
                }
            except (AttributeError, TypeError):
                pass

            return result
        return wrapper
    return decorator
