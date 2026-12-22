# Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `ModuleNotFoundError: jinja2` | `pip install -r requirements.txt` |
| `ModuleNotFoundError: config` / `agents` | Run commands from the repository root (`python -m cli.main ...`) |
| `run 'x' already exists` | Use `resume --run-id x` or choose a new `--run-id` |
| `ScenarioError: ... synthetic` | Add `"synthetic": true`; real data is not allowed |
| `ScenarioError: ... personal data` | Remove emails/phone/ID-like numbers from the scenario |
| `ProviderConfigError: GEMINI_API_KEY` | Export `GEMINI_API_KEY`, or use the default mock provider |
| `PrivacyViolation` | A prompt looked like it contained personal data; it was not sent. Remove it |
| Validation FAILED with SAFETY feedback | Generated text contained diagnosis/treatment/auto-contact language; fix content and `resume` |
| Run FAILED, tasks PENDING | They are blocked by a failed dependency; see "ESCALATED TO HUMAN REVIEW" |
| QA step slow | `--no-tests` (release report then shows tests SKIPPED, not PASS) |
| `serve` says it needs fastapi | `pip install fastapi uvicorn` (optional, untested here) |
