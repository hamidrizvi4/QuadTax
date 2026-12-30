"""Shared OpenAI-compatible client construction for the engine's LLM call sites.

Defaults reproduce today's behavior exactly (plain OpenAI() against
api.openai.com with the gpt-4o-2024-08-06 / gpt-4o-mini model pair). Setting
OPENAI_BASE_URL, OPENAI_PRIMARY_MODEL, and/or OPENAI_SECONDARY_MODEL routes
calls through an alternate OpenAI-API-compatible provider (e.g. OpenRouter at
https://openrouter.ai/api/v1, which requires vendor-prefixed model ids like
"openai/gpt-4o").
"""

from __future__ import annotations

import os
from typing import Any, Dict


def get_openai_client() -> Any:
    # Imported lazily (rather than at module load) so tests can patch
    # openai.OpenAI and so constructing this module never requires an API
    # key until a client is actually built.
    from openai import OpenAI

    base_url = os.getenv("OPENAI_BASE_URL")
    # The SDK's default timeout is 10 minutes; a filer is waiting. It retries
    # connection errors, 429 and 5xx with backoff.
    options = {"timeout": 60.0, "max_retries": 3}
    return OpenAI(base_url=base_url, **options) if base_url else OpenAI(**options)


def send_images() -> bool:
    """Whether page images go to a vision model instead of locally read text."""
    return os.getenv("QUADTAX_SEND_IMAGES", "false").lower() == "true"


def provider_options() -> Dict[str, Any]:
    """Extra request fields for OpenRouter; none for other providers.

    They keep tax documents out of provider logs and training.

    OpenRouter forwards a request to one of several hosts. ``zdr`` limits it to
    hosts that retain nothing; the request fails rather than fall back to others.
    With OpenAI directly, zero retention is a setting of the account.
    """
    if "openrouter.ai" in os.getenv("OPENAI_BASE_URL", ""):
        body: Dict[str, Any] = {
            "provider": {"zdr": True, "data_collection": "deny"},
            # Copying needs little thought, and some models cannot switch it off.
            "reasoning": {"effort": "low"},
        }
        fallbacks = os.getenv("OPENAI_FALLBACK_MODELS", "")
        if fallbacks:
            # Tried in order when the first model is busy or down.
            body["models"] = [m.strip() for m in fallbacks.split(",") if m.strip()]
        return {"extra_body": body}
    return {}


PRIMARY_MODEL = os.getenv("OPENAI_PRIMARY_MODEL", "gpt-4o-2024-08-06")
SECONDARY_MODEL = os.getenv("OPENAI_SECONDARY_MODEL", "gpt-4o-mini")
