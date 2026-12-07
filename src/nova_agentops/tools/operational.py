import asyncio
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import fmean, pstdev
from time import monotonic
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, ValidationError, field_validator, model_validator

from .contracts import Call, EvidenceRecord, ToolFailure, ToolInput, ToolResult, TrustedAccess

Metric = Literal["temperature", "vibration", "pressure", "operating_hours", "quality_score"]
QueryType = Literal["sensor_summary", "maintenance_history", "incident_history", "anomaly_detection", "machine_details"]
ADAPTER = "synthetic_sqlite"
ANOMALY_MAX_SAMPLES = 1000


class OperationalDataInput(ToolInput):
    query_type: QueryType
    plant_id: str = Field(pattern=r"^[A-Z]{3}$")
    machine_id: str = Field(pattern=r"^[A-Z]{3}-NVM-[0-9]{3}-[0-9]{2}$")
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    metric: Metric | None = None
    limit: int = Field(default=10, ge=1, le=50, strict=True)

    @field_validator("start", "end")
    @classmethod
    def normalize_timestamp(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        try:
            return value.astimezone(timezone.utc)
        except OverflowError as exc:
            raise ValueError("Timestamp must be representable in UTC") from exc

    @model_validator(mode="after")
    def check_query(self):
        if self.query_type == "machine_details":
            if self.start is not None or self.end is not None or self.metric is not None:
                raise ValueError("Machine details takes no window or metric")
            return self
        if self.start is None or self.end is None or not timedelta(0) < self.end - self.start <= timedelta(days=200):
            raise ValueError("Provide a nonempty time window of at most 200 days")
        if self.start.microsecond or self.end.microsecond:
            raise ValueError("Use timestamps with whole-second precision")
        if (self.query_type in {"sensor_summary", "anomaly_detection"}) != (self.metric is not None):
            raise ValueError("Provide a metric for sensor summary and anomaly detection only")
        return self


class MachineRecord(EvidenceRecord):
    kind: Literal["machine_details"] = "machine_details"
    source_id: str
    plant_id: str
    machine_id: str
    type_id: str
    line_number: int
    plant_name: str
    equipment_name: str
    observed_at: None = None  # The catalog has no observation timestamp.


class MaintenanceRecord(EvidenceRecord):
    kind: Literal["maintenance_history"] = "maintenance_history"
    source_id: str
    machine_id: str
    observed_at: AwareDatetime
    activity: str
    outcome: str | None
    inspection_note: str | None
    source_artifact_id: str | None


class IncidentRecord(EvidenceRecord):
    kind: Literal["incident_history"] = "incident_history"
    source_id: str
    machine_id: str
    observed_at: AwareDatetime
    fault_code: str | None
    observation: str
    disposition: str | None
    source_artifact_id: str | None


class SensorSummary(EvidenceRecord):
    kind: Literal["sensor_summary"] = "sensor_summary"
    source_id: str
    machine_id: str
    metric: Metric
    unit: str
    sample_count: int
    minimum: float
    maximum: float
    mean: float
    first_sample_at: AwareDatetime
    last_sample_at: AwareDatetime


class AnomalyRecord(EvidenceRecord):
    kind: Literal["anomaly_detection"] = "anomaly_detection"
    source_id: str
    machine_id: str
    metric: Metric
    unit: str
    observed_at: AwareDatetime
    value: float
    baseline_mean: float
    population_stddev: float
    baseline_sample_count: int
    z_score: float


OperationalRecord = Annotated[
    MachineRecord | MaintenanceRecord | IncidentRecord | SensorSummary | AnomalyRecord,
    Field(discriminator="kind"),
]

SCOPE = """
WITH scoped_machine AS (
    SELECT * FROM machine_instances WHERE plant_id = :plant_id AND machine_id = :machine_id
)
"""
SQL = {
    "machine_details": SCOPE + """
        SELECT m.machine_id AS source_id, m.machine_id, m.plant_id, m.type_id, m.line_number,
               p.name AS plant_name, e.name AS equipment_name
        FROM scoped_machine m JOIN plants p USING (plant_id) JOIN equipment_types e USING (type_id)
    """,
    "maintenance_history": SCOPE + """
        SELECT log_id AS source_id, machine_id, logged_at AS observed_at,
               activity, outcome, inspection_note, source_artifact_id
        FROM scoped_machine JOIN maintenance_logs USING (machine_id)
        WHERE logged_at >= :start AND logged_at < :end
        ORDER BY logged_at DESC, log_id LIMIT :limit
    """,
    "incident_history": SCOPE + """
        SELECT incident_id AS source_id, machine_id, reported_at AS observed_at,
               fault_code, observation, disposition, source_artifact_id
        FROM scoped_machine JOIN incident_records USING (machine_id)
        WHERE reported_at >= :start AND reported_at < :end
        ORDER BY reported_at DESC, incident_id LIMIT :limit
    """,
    "sensor_summary": SCOPE + """
        SELECT machine_id, metric, unit, COUNT(*) AS sample_count,
               MIN(value) AS minimum, MAX(value) AS maximum, AVG(value) AS mean,
               MIN(observed_at) AS first_sample_at, MAX(observed_at) AS last_sample_at
        FROM scoped_machine JOIN sensor_readings USING (machine_id) JOIN measurement_types USING (metric)
        WHERE observed_at >= :start AND observed_at < :end AND metric = :metric
        GROUP BY machine_id, metric, unit
    """,
    "anomaly_detection": SCOPE + """
        SELECT machine_id, metric, unit, observed_at, value
        FROM scoped_machine JOIN sensor_readings USING (machine_id) JOIN measurement_types USING (metric)
        WHERE observed_at >= :start AND observed_at < :end AND metric = :metric
        ORDER BY observed_at LIMIT :scan_limit
    """,
}
ROW_MODELS = {
    "machine_details": MachineRecord,
    "maintenance_history": MaintenanceRecord,
    "incident_history": IncidentRecord,
}


def utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def anomalies(rows: list[sqlite3.Row], limit: int) -> list[AnomalyRecord]:
    if len(rows) > ANOMALY_MAX_SAMPLES:
        raise ToolFailure("input_limit")
    if len(rows) < 8:
        return []
    values = [row["value"] for row in rows]
    mean = fmean(values)
    spread = pstdev(values)
    if spread == 0:
        return []
    candidates = []
    for row in rows:
        z_score = (row["value"] - mean) / spread
        if abs(z_score) >= 3:
            candidates.append((z_score, row))
    candidates.sort(key=lambda item: (-abs(item[0]), item[1]["observed_at"]))
    return [
        AnomalyRecord(
            **dict(row), source_id=f"{row['machine_id']}:{row['observed_at']}:{row['metric']}",
            baseline_mean=mean, population_stddev=spread, baseline_sample_count=len(rows), z_score=z_score,
        )
        for z_score, row in candidates[:limit]
    ]


class OperationalDataTool:
    def __init__(self, path: str | Path = "data/industrial.sqlite3", *, timeout_s: float = 1):
        if not 0 < timeout_s <= 10:
            raise ValueError("Database timeout must be greater than zero and at most 10 seconds")
        self.uri = Path(path).resolve().as_uri() + "?mode=ro"
        self.timeout_s = timeout_s

    async def call(self, request: OperationalDataInput, *, access: TrustedAccess) -> ToolResult[OperationalRecord]:
        call = Call()
        deadline = call.started + self.timeout_s
        try:
            if (request.plant_id, request.machine_id) not in access.machine_grants:
                raise ToolFailure("access_denied")
            async with asyncio.timeout(max(0, deadline - monotonic())):
                records = await asyncio.to_thread(self._query, request, deadline)
        except TimeoutError:
            return ToolResult[OperationalRecord](status="error", adapter=ADAPTER, error="timeout", **call.metadata())
        except ValidationError:
            return ToolResult[OperationalRecord](
                status="error", adapter=ADAPTER, error="database_unavailable", **call.metadata(),
            )
        except ToolFailure as exc:
            return ToolResult[OperationalRecord](status="error", adapter=ADAPTER, error=exc.code, **call.metadata())
        return ToolResult[OperationalRecord](
            status="success" if records else "empty", adapter=ADAPTER, records=records, **call.metadata(),
        )

    def _query(self, request: OperationalDataInput, deadline: float) -> list[OperationalRecord]:
        def expired() -> bool:
            return monotonic() >= deadline

        if expired():
            raise ToolFailure("timeout")
        parameters = {
            "plant_id": request.plant_id, "machine_id": request.machine_id,
            "metric": request.metric, "limit": request.limit, "scan_limit": ANOMALY_MAX_SAMPLES + 1,
            "start": utc(request.start) if request.start else None,
            "end": utc(request.end) if request.end else None,
        }
        try:
            with closing(sqlite3.connect(self.uri, uri=True, timeout=0)) as conn:
                conn.set_progress_handler(expired, 100)
                conn.execute("PRAGMA query_only = ON")
                conn.execute("PRAGMA trusted_schema = OFF")
                conn.row_factory = sqlite3.Row
                rows = conn.execute(SQL[request.query_type], parameters).fetchall()
        except sqlite3.Error:
            raise ToolFailure("timeout" if expired() else "database_unavailable") from None
        if expired():
            raise ToolFailure("timeout")
        if request.query_type == "anomaly_detection":
            return anomalies(rows, request.limit)
        if request.query_type == "sensor_summary":
            source = f"{request.machine_id}:{parameters['start']}/{parameters['end']}:{request.metric}"
            return [SensorSummary(**dict(row), source_id=source) for row in rows]
        return [ROW_MODELS[request.query_type](**dict(row)) for row in rows]
