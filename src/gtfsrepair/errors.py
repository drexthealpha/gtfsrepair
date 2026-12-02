"""Every failure this system can report, each with one plain sentence for the user."""


class GtfsRepairError(Exception):
    """Base class. `code` is stable, `user_message` is shown on the page, `status` is HTTP."""

    code = "internal_error"
    status = 500
    sentence = "Something failed inside gtfsrepair. The job was stopped and nothing was changed."

    def __init__(
        self,
        detail: str = "",
        *,
        metadata: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail or self.sentence)
        self.detail = detail
        self.metadata = metadata or {}
        self.headers = headers or {}

    @property
    def user_message(self) -> str:
        """Return the plain sentence shown to the user."""
        return self.sentence

    def as_dict(self) -> dict[str, dict[str, object]]:
        """Return the one error shape used by the API and the job page."""
        body: dict[str, object] = {
            "code": self.code,
            "message": self.user_message,
            "status": self.status,
        }
        if self.metadata:
            body["metadata"] = self.metadata
        return {"error": body}


class FeedNotFoundError(GtfsRepairError):
    code = "feed_not_found"
    status = 422
    sentence = "The feed URL did not return a file. Check the address and try again."


class FeedNotZipError(GtfsRepairError):
    code = "feed_not_zip"
    status = 422
    sentence = "The file is not a readable zip archive, so there is no feed to repair."


class FeedUnsafeError(GtfsRepairError):
    code = "feed_unsafe"
    status = 422
    sentence = "The zip was refused because it expands past the size limit or holds unsafe paths."


class FeedTooLargeError(GtfsRepairError):
    code = "feed_too_large"
    status = 413
    sentence = "The feed is larger than the limit in docs/LIMITS.md."


class FeedMissingFileError(GtfsRepairError):
    code = "feed_missing_file"
    status = 422
    sentence = "The zip holds no GTFS text files, so there is no feed to repair."


class FeedHashMismatchError(GtfsRepairError):
    code = "feed_hash_mismatch"
    status = 422
    sentence = "The downloaded feed does not match its pinned sha256, so it was refused."


class UpstreamUnavailableError(GtfsRepairError):
    code = "upstream_unavailable"
    status = 502
    sentence = "An outside service did not answer after 2 retries. Try again in a few minutes."


class UpstreamRateLimitedError(GtfsRepairError):
    code = "upstream_rate_limited"
    status = 429
    sentence = "An outside service is rate limiting us and asked for a longer wait than we allow."


class UpstreamRejectedError(GtfsRepairError):
    code = "upstream_rejected"
    status = 502
    sentence = "An outside service refused the request. It was not retried."


class UpstreamTimeoutError(UpstreamUnavailableError):
    code = "upstream_timeout"
    status = 408
    sentence = "An outside service took too long to answer. Try again in a few minutes."


class SpendCapReachedError(GtfsRepairError):
    code = "spend_cap_reached"
    status = 402
    sentence = (
        "This month's Claude budget for this demo is used up; deterministic repairs still run "
        "and choices are listed for the agency."
    )


class ModelInputTooLargeError(GtfsRepairError):
    code = "model_input_too_large"
    status = 413
    sentence = "One choice was too large to send to Claude, so it is listed for the agency."


class ModelReplyInvalidError(GtfsRepairError):
    code = "model_reply_invalid"
    status = 502
    sentence = "Claude's reply did not match the schema, so the choice is listed for the agency."


class ModelNotConfiguredError(GtfsRepairError):
    code = "model_not_configured"
    status = 503
    sentence = "No Claude key is set on this host, so choices are listed for the agency."


class ValidatorOutOfMemoryError(GtfsRepairError):
    code = "validator_out_of_memory"
    status = 507
    sentence = "The official validator ran out of memory; the job moves to a larger worker."


class ValidatorTimeoutError(GtfsRepairError):
    code = "validator_timeout"
    status = 408
    sentence = "The official validator passed its time limit and was stopped."


class ValidatorFailedError(GtfsRepairError):
    code = "validator_failed"
    status = 500
    sentence = "The official validator stopped without a report, so there is no verdict."


class InvariantBrokenError(GtfsRepairError):
    code = "invariant_broken"
    status = 500
    sentence = "A repair would have broken a no-loss rule, so it was rolled back."


class JobKilledError(GtfsRepairError):
    code = "job_killed"
    status = 409
    sentence = "Worker stopped. Finished steps are kept; press Resume to continue."


class JobNotFoundError(GtfsRepairError):
    code = "job_not_found"
    status = 404
    sentence = "No job has that id."


class TooManyJobsError(GtfsRepairError):
    code = "too_many_jobs"
    status = 429
    sentence = (
        "You have used the 20 requests a minute or 50 a day this demo allows. "
        "X-RateLimit-Reset says when you can send again."
    )


class FeedForbiddenError(GtfsRepairError):
    code = "feed_forbidden"
    status = 403
    sentence = "The feed address points to a private network, so it was refused."


class UnauthorizedError(GtfsRepairError):
    code = "unauthorized"
    status = 401
    sentence = "This route needs a signed answer to the job's challenge."


class BadRequestError(GtfsRepairError):
    code = "bad_request"
    status = 400
    sentence = "The request was not understood. Give a feed URL or upload one zip file."


class KeyRequiredError(BadRequestError):
    code = "idempotency_key_required"
    sentence = "Send an Idempotency-Key header, so that a retried request makes no second job."


class KeyReusedError(BadRequestError):
    code = "idempotency_key_reused"
    sentence = "This Idempotency-Key was already used with another request body."


class JobRunningError(GtfsRepairError):
    code = "job_running"
    status = 409
    sentence = "A running job cannot be replayed. Wait for it to end, or kill it first."


class JavaMissingError(ValidatorFailedError):
    code = "java_missing"
    status = 503
    sentence = "Java is not installed on this host, so the official validator cannot run."
