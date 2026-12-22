"""OpenRouter REST API provider (DeepSeek and other OpenAI-compatible models) using stdlib urllib.

Reads the API key from the environment variable OPENROUTER_API_KEY
and sends it via the Authorization: Bearer header so secrets never appear in URLs or logs.
"""
from __future__ import annotations

import json
import os
import re
import socket
import urllib.error
import urllib.request

from config import load_env
from schemas.errors import ProviderConfigError, ProviderTransientError
from .base import LLMProvider, LLMRequest, LLMResponse, approx_tokens

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


def extract_json_text(raw: str) -> str:
    """Strip DeepSeek <think> blocks and markdown code fences if present."""
    text = _THINK_RE.sub("", str(raw or "")).strip()
    m = _FENCE_RE.match(text)
    if m:
        text = m.group(1).strip()
    return text


class OpenRouterProvider(LLMProvider):
    name = "openrouter"
    external = True

    def __init__(
        self,
        model: str = "deepseek/deepseek-chat",
        base_url: str = "https://openrouter.ai/api/v1",
        api_key_env: str = "OPENROUTER_API_KEY",
        timeout_seconds: int = 90,
        price_per_1k_prompt: float = 0.0,
        price_per_1k_completion: float = 0.0,
        site_url: str = "",
        app_name: str = "Crisis SOP Pipeline",
    ):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key_env = api_key_env
        self.timeout = timeout_seconds
        self.price_per_1k_prompt = price_per_1k_prompt
        self.price_per_1k_completion = price_per_1k_completion
        self.site_url = site_url
        self.app_name = app_name

    def _resolve_key(self) -> str:
        load_env()
        key = os.environ.get(self.api_key_env, "").strip()
        if not key:
            raise ProviderConfigError(f"environment variable {self.api_key_env} is not set")
        return key

    def complete(self, request: LLMRequest) -> LLMResponse:
        key = self._resolve_key()
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
            "X-Title": self.app_name,
        }
        if self.site_url:
            headers["HTTP-Referer"] = self.site_url

        url = f"{self.base_url}/chat/completions"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers=headers,
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                raise ProviderConfigError(f"HTTP {e.code} from OpenRouter API") from e
            raise ProviderTransientError(f"HTTP {e.code} from OpenRouter API") from e
        except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
            raise ProviderTransientError(f"network error: {e}") from e

        try:
            content = data["choices"][0]["message"]["content"]
            text = extract_json_text(content)
        except (KeyError, IndexError, TypeError) as e:
            raise ProviderTransientError("unexpected OpenRouter API response shape") from e

        usage = data.get("usage", {})
        return LLMResponse(
            text=text,
            model=data.get("model") or self.model,
            prompt_tokens=usage.get("prompt_tokens", approx_tokens(request.prompt)),
            completion_tokens=usage.get("completion_tokens", approx_tokens(text)),
        )
