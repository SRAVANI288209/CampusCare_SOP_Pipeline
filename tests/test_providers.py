import os
import unittest
from unittest import mock

from providers import GuardedProvider, LLMRequest, MockProvider, GeminiProvider, create_provider
from schemas.errors import PrivacyViolation, ProviderConfigError, ProviderTransientError


class ExternalMock(MockProvider):
    external = True


class ProviderTests(unittest.TestCase):
    def req(self, prompt="x"):
        return LLMRequest("s", prompt, "safety_review", {})

    def test_mock_is_deterministic(self):
        a = MockProvider().complete(self.req()).text
        b = MockProvider().complete(self.req()).text
        self.assertEqual(a, b)

    def test_mock_injected_failure(self):
        with self.assertRaises(ProviderTransientError):
            MockProvider(fail_first_n=1).complete(self.req())

    def test_guard_blocks_sensitive_data_for_external(self):
        g = GuardedProvider(ExternalMock())
        with self.assertRaises(PrivacyViolation):
            g.complete(self.req("contact jane.doe@example.com"))

    def test_guard_allows_clean_prompt_and_strips_context(self):
        seen = {}

        class Spy(ExternalMock):
            def complete(self, request):
                seen["ctx"] = request.context
                return super().complete(LLMRequest(request.system, request.prompt, "safety_review", {}))

        GuardedProvider(Spy()).complete(LLMRequest("s", "clean", "safety_review", {"scenario": {"a": 1}}))
        self.assertEqual(seen["ctx"], {})

    def test_guard_does_not_block_internal_provider(self):
        GuardedProvider(MockProvider()).complete(self.req("jane.doe@example.com"))

    def test_gemini_requires_key_offline(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch("providers.gemini_provider.load_env"):
                with self.assertRaises(ProviderConfigError):
                    GeminiProvider().complete(self.req())

    def test_load_env_reads_dotenv_and_masks_return_value(self):
        import tempfile
        from pathlib import Path
        from config import load_env

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text('GEMINI_API_KEY="test-from-dotenv"\n# comment\n', encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True):
                loaded = load_env(env_file)
                self.assertEqual(loaded, {"GEMINI_API_KEY": "***"})
                self.assertEqual(os.environ["GEMINI_API_KEY"], "test-from-dotenv")
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "already-set"}, clear=True):
                load_env(env_file)
                self.assertEqual(os.environ["GEMINI_API_KEY"], "already-set")

    def test_gemini_parses_response_and_sends_header_key(self):
        import io
        import json as _json

        captured = {}

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return _json.dumps(
                    {
                        "candidates": [{"content": {"parts": [{"text": '{"findings": []}' }]}}],
                        "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 5},
                    }
                ).encode("utf-8")

        def _fake_urlopen(req, timeout=60):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.header_items())
            return _FakeResp()

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test-gemini-key-xyz"}, clear=True):
            with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
                resp = GeminiProvider(model="gemini-2.5-flash").complete(self.req("hello"))
        self.assertEqual(resp.text, '{"findings": []}')
        self.assertEqual(resp.prompt_tokens, 12)
        self.assertEqual(resp.completion_tokens, 5)
        self.assertNotIn("test-gemini-key-xyz", captured["url"])
        self.assertEqual(captured["headers"].get("X-goog-api-key"), "test-gemini-key-xyz")

    def test_factory(self):
        from config import load_config
        self.assertEqual(create_provider("mock", load_config()).name, "mock")
        self.assertEqual(create_provider("gemini", load_config()).name, "gemini")
        with self.assertRaises(ValueError):
            create_provider("nope", load_config())


if __name__ == "__main__":
    unittest.main()
