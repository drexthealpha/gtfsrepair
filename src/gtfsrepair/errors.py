"""Every failure this system can report, each with one plain sentence for the user."""


class GtfsRepairError(Exception):
    """Base class. `code` is stable, `user_message` is shown on the page, `status` is HTTP."""

    code = "internal_error"
    next_step = "Send the same request again; if it fails again, open an issue with the job id."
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

    def next_step_text(self) -> str:
        """Return what the user can do next."""
        return self.next_step

    def as_dict(self) -> dict[str, dict[str, object]]:
        """Return the one error shape used by the API and the job page."""
        metadata = {"type": self.code, "next_step": self.next_step_text(), **self.metadata}
        return {"error": {"code": self.status, "message": self.user_message, "metadata": metadata}}


class FeedNotFoundError(GtfsRepairError):
    code = "feed_not_found"
    next_step = "Check that the URL downloads a zip in a browser, then send it again."
    status = 422
    sentence = "The feed URL did not return a file. Check the address and try again."


class FeedNotZipError(GtfsRepairError):
    code = "feed_not_zip"
    next_step = "Send the GTFS zip itself, not a page that links to it."
    status = 422
    sentence = "The file is not a readable zip archive, so there is no feed to repair."


class FeedUnsafeError(GtfsRepairError):
    code = "feed_unsafe"
    next_step = "Zip the GTFS .txt files at the top level, with plain names, and send it again."
    status = 422
    sentence = "The zip was refused because it expands past the size limit or holds unsafe paths."


class FeedTooLargeError(GtfsRepairError):
    code = "feed_too_large"
    next_step = "Send a feed under the limit in docs/LIMITS.md, or run the CLI on your own machine."
    status = 413
    sentence = "The feed is larger than the limit in docs/LIMITS.md."


class FeedMissingFileError(GtfsRepairError):
    code = "feed_missing_file"
    next_step = "Put the GTFS .txt files at the top level of the zip and send it again."
    status = 422
    sentence = "The zip holds no GTFS text files, so there is no feed to repair."


class FeedHashMismatchError(GtfsRepairError):
    code = "feed_hash_mismatch"
    next_step = "Send the sha256 of the file the URL serves now, or leave sha256 out."
    status = 422
    sentence = "The downloaded feed does not match its pinned sha256, so it was refused."


class UpstreamUnavailableError(GtfsRepairError):
    code = "upstream_unavailable"
    next_step = "Wait a few minutes, then send the same request with the same Idempotency-Key."
    status = 502
    sentence = "An outside service did not answer after 2 retries. Try again in a few minutes."


class UpstreamRateLimitedError(GtfsRepairError):
    code = "upstream_rate_limited"
    next_step = "Wait for the seconds in retry-after, then send again."
    status = 429
    sentence = "An outside service is rate limiting us and asked for a longer wait than we allow."


class UpstreamRejectedError(GtfsRepairError):
    code = "upstream_rejected"
    next_step = "Check the feed URL, then send again; this request was not retried."
    status = 502
    sentence = "An outside service refused the request. It was not retried."


class UpstreamTimeoutError(UpstreamUnavailableError):
    code = "upstream_timeout"
    next_step = "Wait a few minutes, then send the same request with the same Idempotency-Key."
    status = 408
    sentence = "An outside service took too long to answer. Try again in a few minutes."


class SpendCapReachedError(GtfsRepairError):
    code = "spend_cap_reached"
    next_step = "Answer the choices in agency_decisions.json; the daily cap resets at 00:00 UTC."
    status = 402
    sentence = (
        "This month's Claude budget for this demo is used up; deterministic repairs still run "
        "and choices are listed for the agency."
    )


class ModelInputTooLargeError(GtfsRepairError):
    code = "model_input_too_large"
    next_step = "Answer the choice in agency_decisions.json."
    status = 413
    sentence = "One choice was too large to send to Claude, so it is listed for the agency."


class ModelReplyInvalidError(GtfsRepairError):
    code = "model_reply_invalid"
    next_step = "Answer the choice in agency_decisions.json."
    status = 502
    sentence = "Claude's reply did not match the schema, so the choice is listed for the agency."


class ModelNotConfiguredError(GtfsRepairError):
    code = "model_not_configured"
    next_step = "Answer the choices in agency_decisions.json, or set a Claude key on your host."
    status = 503
    sentence = "No Claude key is set on this host, so choices are listed for the agency."


class ValidatorOutOfMemoryError(GtfsRepairError):
    code = "validator_out_of_memory"
    next_step = "Wait: the job moves to a worker with more memory and keeps its finished steps."
    status = 507
    sentence = "The official validator ran out of memory; the job moves to a larger worker."


class ValidatorTimeoutError(GtfsRepairError):
    code = "validator_timeout"
    next_step = "Run the CLI on your own machine with a larger GTFSREPAIR_HEAP."
    status = 408
    sentence = "The official validator passed its time limit and was stopped."


class ValidatorFailedError(GtfsRepairError):
    code = "validator_failed"
    next_step = "Open the job page for the validator log, fix the zip, and send it again."
    status = 500
    sentence = "The official validator stopped without a report, so there is no verdict."


class InvariantBrokenError(GtfsRepairError):
    code = "invariant_broken"
    next_step = "Read the rolled back change on the job page; the other repairs are kept."
    status = 500
    sentence = "A repair would have broken a no-loss rule, so it was rolled back."


class JobKilledError(GtfsRepairError):
    code = "job_killed"
    next_step = "Press Resume, or POST /api/jobs/{id}/resume."
    status = 409
    sentence = "Worker stopped. Finished steps are kept; press Resume to continue."


class JobNotFoundError(GtfsRepairError):
    code = "job_not_found"
    next_step = "Use the job_id that POST /api/jobs returned."
    status = 404
    sentence = "No job has that id."


class TooManyJobsError(GtfsRepairError):
    code = "too_many_jobs"
    next_step = "Wait until X-RateLimit-Reset, then send again. GET /api/limits shows what is left."
    status = 429
    sentence = (
        "You have used the 20 requests a minute or 50 a day this demo allows. "
        "X-RateLimit-Reset says when you can send again."
    )


class FeedForbiddenError(GtfsRepairError):
    code = "feed_forbidden"
    next_step = "Give a public https address for the feed, or upload the zip to /api/uploads."
    status = 403
    sentence = "The feed address points to a private network, so it was refused."


class UnauthorizedError(GtfsRepairError):
    code = "unauthorized"
    next_step = "POST /internal/jobs/{id}/hello first and sign the challenge it returns."
    status = 401
    sentence = "This route needs a signed answer to the job's challenge."


class BadRequestError(GtfsRepairError):
    code = "bad_request"
    next_step = 'Send JSON {"feed_url": "https://.../feed.zip"} with an Idempotency-Key header.'
    status = 400
    sentence = "The request was not understood. Give a feed URL or upload one zip file."

    def __init__(
        self,
        detail: str = "",
        *,
        cause: str = "",
        metadata: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail, metadata=metadata, headers=headers)
        self.cause = cause

    @property
    def user_message(self) -> str:
        """Name the exact cause when this system found one; never the raw detail."""
        return self.cause or self.sentence


class KeyRequiredError(BadRequestError):
    code = "idempotency_key_required"
    next_step = "Add a header Idempotency-Key: <any unique string> and send again."
    sentence = "Send an Idempotency-Key header, so that a retried request makes no second job."

    @property
    def user_message(self) -> str:
        """Return the plain sentence shown to the user."""
        return self.sentence


class KeyReusedError(BadRequestError):
    code = "idempotency_key_reused"
    next_step = "Use a new Idempotency-Key for a different request body."
    sentence = "This Idempotency-Key was already used with another request body."

    @property
    def user_message(self) -> str:
        """Return the plain sentence shown to the user."""
        return self.sentence


class JobRunningError(GtfsRepairError):
    code = "job_running"
    next_step = "Wait for the job to end, or POST /api/jobs/{id}/kill, then replay."
    status = 409
    sentence = "A running job cannot be replayed. Wait for it to end, or kill it first."


class JavaMissingError(ValidatorFailedError):
    code = "java_missing"
    next_step = "Install Java 17 or newer on this host, or use the live site."
    status = 503
    sentence = "Java is not installed on this host, so the official validator cannot run."


class RouteNotFoundError(GtfsRepairError):
    code = "route_not_found"
    next_step = "Routes are listed in docs/PRODUCTION.md; jobs start with POST /api/jobs."
    status = 404
    sentence = "There is no route at this path."


class MethodNotAllowedError(GtfsRepairError):
    code = "method_not_allowed"
    next_step = "Send the method the route takes; docs/PRODUCTION.md lists each route with it."
    status = 405
    sentence = "This route does not take this method."
