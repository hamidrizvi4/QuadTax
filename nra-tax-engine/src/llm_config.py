"""The engine's one way to a language model: any provider that speaks OpenAI's API.

``OPENAI_BASE_URL``, ``OPENAI_API_KEY`` and ``OPENAI_PRIMARY_MODEL`` choose it. Without a
base URL it is OpenAI itself. See ``.env.example``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Dict, List
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

# For all questions about one paper, with the repeats and pauses the provider asks for.
ANSWER_SECONDS = 60


class ModelUnavailableError(RuntimeError):
    """The provider is busy or down. The paper is fine, so asking again later can help."""


class ModelClient:
    """The one call of the OpenAI client that we use, with a limit on the total time.

    The library itself limits only the silence between two bytes. An answer that trickles
    in, or a long pause the provider asks for, would keep a filer waiting for minutes.
    """

    def __init__(self) -> None:
        self.beta = self.chat = self.completions = self
        self._seconds_left: float = ANSWER_SECONDS

    def parse(self, **request: Any) -> Any:
        # Imported here because it is slow, and most of the engine never needs it.
        from openai import APIError

        start = time.monotonic()
        try:
            return asyncio.run(self._parse(request))
        except (APIError, TimeoutError) as exc:
            status = getattr(exc, "status_code", "")
            why = "the key is wrong or its credit is used up" if status in (401, 402, 403) else ""
            logger.error("The model did not answer: %s %s %s", type(exc).__name__, status, why)
            raise ModelUnavailableError("The model did not answer.") from exc
        finally:
            self._seconds_left -= time.monotonic() - start

    async def _parse(self, request: Dict[str, Any]) -> Any:
        from openai import AsyncOpenAI

        async with asyncio.timeout(self._seconds_left), AsyncOpenAI() as client:
            return await client.beta.chat.completions.parse(**request)


def get_openai_client() -> Any:
    """One client per paper. Tests replace this function."""
    return ModelClient()


def send_images() -> bool:
    """Whether page images go to a vision model instead of locally read text."""
    return os.getenv("QUADTAX_SEND_IMAGES", "false").lower() == "true"


# Hosts that OpenRouter lists as American, with their computers in the United States, and
# as keeping nothing. Others can be named in QUADTAX_MODEL_HOSTS after the same check.
_HOST_NAMES = {"coreweave": "CoreWeave", "modelrun": "ModelRun"}


def _uses_openrouter() -> bool:
    return "openrouter.ai" in os.getenv("OPENAI_BASE_URL", "")


def _hosts() -> List[str]:
    listed = os.getenv("QUADTAX_MODEL_HOSTS", "coreweave,modelrun").split(",")
    return [host.strip() for host in listed if host.strip()]


def recipients() -> List[str]:
    """Every company that a paper's text can reach. The filer agrees to exactly these."""
    if _uses_openrouter():
        return ["OpenRouter", *(_HOST_NAMES.get(host, host) for host in _hosts())]
    return [urlsplit(os.getenv("OPENAI_BASE_URL", "")).hostname or "OpenAI"]


def provider_options() -> Dict[str, Any]:
    """Extra request fields for OpenRouter; none for other providers.

    They keep tax documents out of provider logs and training, and with the hosts that
    the filer agreed to.

    OpenRouter forwards a request to one of several hosts. ``only`` names those allowed
    and ``zdr`` limits them to hosts that retain nothing; the request fails rather than
    fall back to others. With OpenAI directly, zero retention is a setting of the account.
    """
    if _uses_openrouter():
        body: Dict[str, Any] = {
            "provider": {"only": _hosts(), "zdr": True, "data_collection": "deny"},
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
