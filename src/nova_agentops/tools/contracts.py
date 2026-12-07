from dataclasses import dataclass, field
from time import monotonic
from typing import Generic, Literal, TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

DocumentRole = Literal[
    "Incident Reviewer",
    "Maintenance Planner",
    "Quality Reviewer",
    "Shift Coach",
    "Simulation Operator",
    "Simulation Technician",
    "Training Engineer",
]

ErrorCode = Literal[
    "access_denied", "credentials_missing", "timeout", "connection_error",
    "upstream_error", "malformed_response", "database_unavailable", "input_limit",
]


@dataclass(frozen=True)
class TrustedAccess:
    """Construct server-side after authentication and authorization."""

    equipment_types: frozenset[str] = frozenset()
    document_roles: frozenset[DocumentRole] = frozenset()
    machine_grants: frozenset[tuple[str, str]] = frozenset()  # (plant_id, machine_id)
    docintel_token: SecretStr | None = field(default=None, repr=False)


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class EvidenceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


Record = TypeVar("Record", bound=EvidenceRecord)


class ToolResult(BaseModel, Generic[Record]):
    model_config = ConfigDict(extra="forbid")
    status: Literal["success", "empty", "error"]
    adapter: Literal["docintel_rest", "synthetic_documents", "synthetic_sqlite"]
    call_id: UUID
    duration_ms: float = Field(ge=0, allow_inf_nan=False)
    records: list[Record] = Field(default_factory=list, max_length=50)
    error: ErrorCode | None = None

    @model_validator(mode="after")
    def check_status(self):
        if self.status == "success" and self.records and self.error is None:
            return self
        if not self.records and (self.status, self.error is None) in {("empty", True), ("error", False)}:
            return self
        raise ValueError("Result status must agree with records and error")


@dataclass(frozen=True)
class Call:
    call_id: UUID = field(default_factory=uuid4)
    started: float = field(default_factory=monotonic)

    def metadata(self) -> dict:
        return {"call_id": self.call_id, "duration_ms": round((monotonic() - self.started) * 1000, 3)}


class ToolFailure(Exception):
    def __init__(self, code: ErrorCode):
        super().__init__(code)
        self.code = code
