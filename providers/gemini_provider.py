"""Google Gemini REST API provider using only the stdlib (urllib).

Reads the API key from the environment variable GEMINI_API_KEY (with GOOGLE_API_KEY fallback)
and sends it via the x-goog-api-key header so secrets never appear in URLs or logs.
"""
from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request

from config import load_env
from schemas.errors import ProviderConfigError, ProviderTransientError
from .base import LLMProvider, LLMRequest, LLMResponse, approx_tokens


class GeminiProvider(LLMProvider):
    name = "gemini"
    external = True

    def __init__(
        self,
        model: str = "gemini-2.5-flash",
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        api_key_env: str = "GEMINI_API_KEY",
        timeout_seconds: int = 60,
        price_per_1k_prompt: float = 0.0,
        price_per_1k_completion: float = 0.0,
    ):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key_env = api_key_env
        self.timeout = timeout_seconds
        self.price_per_1k_prompt = price_per_1k_prompt
        self.price_per_1k_completion = price_per_1k_completion

    def _resolve_key(self) -> str:
        load_env()
        key = os.environ.get(self.api_key_env, "").strip()
        if not key and self.api_key_env == "GEMINI_API_KEY":
            key = os.environ.get("GOOGLE_API_KEY", "").strip()
        if not key:
            raise ProviderConfigError(f"environment variable {self.api_key_env} is not set")
        return key

    def complete(self, request: LLMRequest) -> LLMResponse:
        key = self._resolve_key()
        body = json.dumps(
            {
                "systemInstruction": {"parts": [{"text": request.system}]},
                "contents": [{"role": "user", "parts": [{"text": request.prompt}]}],
                "generationConfig": {
                    "temperature": 0,
                    "responseMimeType": "application/json",
                },
            }
        ).encode("utf-8")

        url = f"{self.base_url}/models/{self.model}:generateContent"
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": key,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                raise ProviderConfigError(f"HTTP {e.code} from Gemini API") from e
            raise ProviderTransientError(f"HTTP {e.code} from Gemini API") from e
        except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
            raise ProviderTransientError(f"network error: {e}") from e

        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(str(p.get("text", "")) for p in parts)
        except (KeyError, IndexError, TypeError) as e:
            raise ProviderTransientError("unexpected Gemini API response shape") from e

        usage = data.get("usageMetadata", {})
        return LLMResponse(
            text=text,
            model=self.model,
            prompt_tokens=usage.get("promptTokenCount", approx_tokens(request.prompt)),
            completion_tokens=usage.get("candidatesTokenCount", approx_tokens(text)),
        )
