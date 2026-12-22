"""Privacy guard: wraps any provider; blocks sensitive data from reaching external providers."""
from schemas.errors import PrivacyViolation
from validators.privacy import find_sensitive
from .base import LLMProvider, LLMRequest, LLMResponse


class GuardedProvider(LLMProvider):
    def __init__(self, inner: LLMProvider):
        self.inner = inner

    name = property(lambda self: self.inner.name)
    model = property(lambda self: self.inner.model)
    external = property(lambda self: self.inner.external)

    def complete(self, request: LLMRequest) -> LLMResponse:
        if self.inner.external:
            kinds = find_sensitive(request.system + "\n" + request.prompt)
            if kinds:
                raise PrivacyViolation(
                    f"Blocked: prompt appears to contain sensitive data ({', '.join(kinds)}); "
                    "not sent to external provider.")
            request = LLMRequest(request.system, request.prompt, request.tag, {})
        return self.inner.complete(request)

    def estimate_cost(self, resp):
        return self.inner.estimate_cost(resp)
