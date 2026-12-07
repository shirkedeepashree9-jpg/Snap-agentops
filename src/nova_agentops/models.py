from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NOVA_", env_file=".env", extra="ignore")

    db_path: str = "data/agentops.sqlite3"
    document_backend: Literal["synthetic", "docintel"] = "synthetic"
    docintel_url: str = "http://127.0.0.1:8001"
    docintel_path: str = "/search"
    token_limit: int = Field(default=4096, ge=1)
    tool_limit: int = Field(default=4, ge=1)
    time_limit_ms: int = Field(default=5000, ge=1)
    cost_limit: int = Field(default=4, ge=0)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Start(StrictModel):
    scenario: Literal["nova-demo-01"] = "nova-demo-01"


class Approval(StrictModel):
    approved: bool = Field(strict=True)


class Document(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=1500)


class SearchResponse(StrictModel):
    documents: list[Document] = Field(max_length=5)


class Telemetry(StrictModel):
    source: Literal["synthetic"]
    sensor: Literal["fictional-line-7"]
    vibration_mm_s: float = Field(ge=0, le=100)


class Usage(StrictModel):
    token_units: int = 0
    tool_calls: int = 0
    elapsed_ms: int = 0
    simulated_cost_units: int = 0


class Event(StrictModel):
    at: float
    name: str


Status = Literal["researching", "awaiting_approval", "diagnosing", "completed", "rejected", "failed"]


class Investigation(StrictModel):
    id: str
    scenario: Literal["nova-demo-01"]
    status: Status = "researching"
    deadline: float | None = None
    approved: bool | None = None
    documents: list[Document] = Field(default_factory=list)
    telemetry: Telemetry | None = None
    finding: str | None = None
    failure: str | None = None
    usage: Usage = Field(default_factory=Usage)
    events: list[Event] = Field(default_factory=list)
