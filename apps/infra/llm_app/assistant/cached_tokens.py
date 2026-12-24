"""How much of a request the provider read from its prompt cache.

A chat sends the same first part again with every message (``tool_search``), and
a provider that keeps it reads it faster and often cheaper. What it kept stands in
its own count of the request, under a name that differs by provider:

* OpenAI and what speaks its protocol (vLLM with
  ``--enable-prompt-tokens-details``, Groq, OpenRouter):
  ``prompt_tokens_details.cached_tokens``;
* Anthropic: ``cache_read_input_tokens``;
* DeepSeek: ``prompt_cache_hit_tokens``.

A provider that says nothing is not known, which is not the same as zero.
"""

from __future__ import annotations


def _count(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def cached_tokens(usage) -> int | None:
    """The cached tokens in a provider's *usage*; ``None`` where it says nothing."""
    if not isinstance(usage, dict):
        return None
    details = usage.get("prompt_tokens_details")
    details = details if isinstance(details, dict) else {}
    for said in (
        details.get("cached_tokens"),
        usage.get("cache_read_input_tokens"),
        usage.get("prompt_cache_hit_tokens"),
    ):
        if (count := _count(said)) is not None:
            return count
    return None


# EOF
