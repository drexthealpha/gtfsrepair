"""Every message that crosses a boundary. `just schemas` exports these to schemas/*.json."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Strict(BaseModel):
    """Unknown fields are refused."""

    model_config = ConfigDict(extra="forbid")


class Method(StrEnum):
    """How a new value was found."""

    COMPUTED = "computed"
    CLAUDE_CHOICE = "claude_choice"
    AGENCY_DECISION = "agency_decision"


class Candidate(Strict):
    """One valid value Claude may pick. `value` None in a row case means the row is removed."""

    value: str
    label: str
    evidence: str = ""


class Change(Strict):
    """One edited cell or removed duplicate row, with the rule it satisfies."""

    change_id: str
    file: str
    csv_row_number: int
    key: dict[str, str]
    field: str
    old_value: str
    new_value: str
    notice_code: str
    notice_url: str
    gtfs_reference_url: str
    rule_quote: str
    method: Method
    candidates: list[Candidate] = Field(default_factory=list)
    evidence: str = ""
    model: str = ""
    explanation: str = ""
    validator_version: str = "9.0.0"


class AgencyDecision(Strict):
    """A problem with no safe automatic answer. Nothing was edited."""

    notice_code: str
    file: str
    csv_row_number: int
    key: dict[str, str]
    field: str
    value: str
    reason: str
    options: list[str]
    count: int = 1


class InvariantResult(BaseModel):
    """Pass or fail, plus the counts that were compared."""

    model_config = ConfigDict(extra="allow")
    passed: bool = Field(alias="pass")


class ValidatorRef(Strict):
    version: str
    jar_sha256: Sha256


class Certificate(Strict):
    """What a third party re-checks with tools/verify_certificate.py."""

    schema_: Literal["gtfsrepair.certificate/1"] = Field(
        default="gtfsrepair.certificate/1", alias="schema"
    )
    job_id: str
    created_at: str
    input_zip_sha256: Sha256
    output_zip_sha256: Sha256
    change_list_sha256: Sha256
    validator: ValidatorRef
    errors_before: dict[str, int]
    errors_after: dict[str, int]
    invariants: dict[str, dict[str, Any]]
    verdict: Literal["repaired", "improved", "unchanged", "already_valid"]
    changes: int
    agency_decisions: int


class JobRequest(Strict):
    """What a user sends."""

    feed_url: str = Field(default="", max_length=2048)
    sha256: str = Field(default="", pattern=r"^([0-9a-f]{64})?$")
    fault: Literal["", "429", "529", "timeout", "kill_mid_job"] = ""


class JobStatus(StrEnum):
    """The life of a job."""

    QUEUED = "queued"
    RUNNING = "running"
    KILLED = "killed"
    FAILED = "failed"
    DONE = "done"


class JobEvent(Strict):
    """One line on the job page."""

    job_id: str
    seq: int
    at: str
    node: str
    text: str


class Checkpoint(Strict):
    """One finished node. Posting the same one twice is a no-op."""

    job_id: str
    round: int
    node: str
    inputs_sha256: str
    output_sha256: str
    ms: int
    model: str = ""
    tokens: int = 0
    dollars: float = 0.0
    request_id: str = ""
    execution: str = ""


class JobResult(Strict):
    """The end of a job."""

    job_id: str
    status: JobStatus
    verdict: str = ""
    errors_before: dict[str, int] = Field(default_factory=dict)
    errors_after: dict[str, int] = Field(default_factory=dict)
    trips: list[int] = Field(default_factory=list)
    changes: int = 0
    agency_decisions: int = 0
    error: dict[str, Any] | None = None


class ChooseCandidate(Strict):
    """Claude's reply to one choice."""

    choice: int = Field(ge=0, description="Index of the chosen candidate")
    reason: str = Field(max_length=400)
    rule_quote: str = Field(
        max_length=600, description="One GTFS reference sentence, word for word, the choice follows"
    )
    confidence: float = Field(ge=0, le=1, description="0 to 1; under 0.5 the agency decides")


class ExplainChange(Strict):
    """Claude's explanation of one change group."""

    change_id: str
    text: str
