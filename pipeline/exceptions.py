"""Pipeline error types.

The orchestrator retries ordinary exceptions (transient faults such as a
missing file or network error) but never retries NonRetryableError subclasses,
because re-running cannot fix bad schema or bad data. Later phases use these
types as the first signal for diagnosis.
"""


class PipelineError(Exception):
    """Base class for all pipeline errors."""


class SourceUnavailableError(PipelineError):
    """A data source (file, database, API) could not be read. Retryable."""


class NonRetryableError(PipelineError):
    """An error that retrying will not fix."""


class NeedsReviewError(NonRetryableError):
    """The batch cannot be processed until a human approves a proposed repair."""


class SchemaValidationError(NonRetryableError):
    """Incoming data does not match the expected schema."""

    def __init__(self, message: str, missing_columns=None, extra_columns=None):
        super().__init__(message)
        self.missing_columns = sorted(missing_columns or [])
        self.extra_columns = sorted(extra_columns or [])
