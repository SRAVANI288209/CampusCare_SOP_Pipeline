"""Exception hierarchy. `retryable` tells the Agent Manager whether a retry can help."""


class PipelineError(Exception):
    retryable = True


class MalformedOutputError(PipelineError):
    """LLM returned something that is not valid / schema-conforming JSON."""


class ProviderTransientError(PipelineError):
    """Timeouts, rate limits, 5xx: worth retrying."""


class ProviderConfigError(PipelineError):
    retryable = False


class PrivacyViolation(PipelineError):
    retryable = False


class ValidationFailure(PipelineError):
    retryable = False


class ReleaseBlocked(PipelineError):
    retryable = False


class ScenarioError(PipelineError):
    retryable = False


class GraphError(PipelineError):
    retryable = False


class InvalidTransition(PipelineError):
    retryable = False


class CitationPolicyError(PipelineError):
    """Raised when an operation violates the strict source-citation policy."""

    retryable = False
