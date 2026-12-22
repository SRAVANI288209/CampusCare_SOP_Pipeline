# Developer manual

## Add an agent
1. Create `agents/my_agent.py` subclassing `BaseAgent`; set `agent_id`, `role`, `responsibilities`, `output_schema`.
2. Implement `execute(task, deps) -> (structured_output, evidence, validation_results)`. `deps` maps dependency
   task keys to their approved outputs. Use `self.ask_json(tag, prompt, schema, context)` for LLM calls.
3. Register it in `agents/__init__.py` and add `(key, Class, [deps])` to `orchestrator/workflow.py` plus a description.
4. Raise `PipelineError` subclasses to control retries (`retryable`).
5. If using the mock provider, add a handler for your `tag` in `providers/mock_provider.py`.
6. Add tests.

## Add a provider
Subclass `LLMProvider`, implement `complete(LLMRequest) -> LLMResponse`, set `external = True` if data leaves
the machine, and register it in `providers/__init__.py:create_provider`. Raise `ProviderTransientError` for
retryable failures and `ProviderConfigError` for bad configuration.

## Add a safety rule
Edit `validators/safety_patterns.py` (`TEXT_RULES` for phrases, `check_chapter_structure` for structure) and
add a test in `tests/test_validators.py`.

## Strict Citation Policy & Adding Sources
- Add entries to `research/source_registry.json` only from real primary/authoritative sources, always with `status: "unverified"` until an authorised human reviewer confirms the exact provision, direct deep document URL, and (for `legal` sources) jurisdiction, currency, and legal applicability.
- Never fabricate titles, dates, URLs, provisions, or citations. Use `null` or explicit placeholders (`TO_BE_CONFIRMED_BY_HUMAN_REVIEWER` / `TO_BE_CONFIRMED_BY_COUNSEL`) when unavailable.
- AI-discovered sources (`research/registry.py::build_discovered_source`) always default to `"unverified"`. Any AI-proposed provision is stored in `suggested_provision` and never satisfies confirmed `provision`.
- URL checks (`record_url_check` / `POST /api/pipeline/{id}/sources/{source_id}/url-check`) record accessibility metadata only and never alter `verification_status`.
- Homepage/landing URLs (`is_homepage_or_landing_url`) cannot be verified as deep document URLs.
- Only `actor_type="human"` through `verify_or_reject_source` / `StateManager.update_source_verification` / `POST /api/pipeline/{id}/sources/{source_id}/verify` can transition a source to `"verified"` or `"rejected"`. Every change is appended to `source_verification_history` in SQLite and preserved across retries and resumes.
- Citation and claim validation lives in `validators/citation.py::validate_citations_and_claims`, which emits validation warnings for unverified sources, missing provisions, homepage URLs, unsupported claims, missing citations, and non-legal guidance cited for legal claims.

## Replacing the stdlib schema layer with Pydantic
All validation passes through `schemas/validation.py::validate_against` and the dataclasses in
`schemas/models.py` (while REST contracts live in `schemas/api_models.py`). Replace those modules if needed; agents only use `validate_against`/`parse_llm_json`.

## Conventions
Pure-stdlib + Jinja2/FastAPI/Gradio; no timestamps in generated `SOP.md` when no human source verification events exist (determinism); every manager decision goes to `events` and every source decision goes to `source_verification_history`; keep agents free of provider-specific code.
