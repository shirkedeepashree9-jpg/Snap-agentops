import asyncio
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from statistics import fmean

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from nova_agentops.tools.contracts import TrustedAccess
from nova_agentops.tools.documents import DocIntelRESTAdapter, DocumentSearchInput, DocumentSearchTool, SyntheticDocumentAdapter
from nova_agentops.tools.operational import OperationalDataInput, OperationalDataTool

ROOT = Path(__file__).resolve().parents[1]
MACHINE = "AUR-NVM-101-01"
ACCESS = TrustedAccess(
    equipment_types=frozenset({"NVM-101"}),
    document_roles=frozenset({"Maintenance Planner", "Quality Reviewer"}),
    machine_grants=frozenset({("AUR", MACHINE)}),
    docintel_token=SecretStr("local-test-credential"),
)


def document_request(**updates):
    return DocumentSearchInput(**({"query": "vibration", "machine_type_id": "NVM-101"} | updates))


def operational_request(query_type, **updates):
    defaults = {"query_type": query_type, "plant_id": "AUR", "machine_id": MACHINE}
    if query_type != "machine_details":
        defaults.update(start="2025-03-19T00:00:00Z", end="2025-03-25T00:00:00Z")
    if query_type in {"sensor_summary", "anomaly_detection"}:
        defaults["metric"] = "vibration"
    return OperationalDataInput(**(defaults | updates))


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("tool-data") / "industrial.sqlite3"
    subprocess.run([sys.executable, str(ROOT / "scripts/seed_industrial.py"), "--output", str(path)], check=True)
    return path


def test_synthetic_search_is_deterministic_and_filters_by_role():
    tool = DocumentSearchTool(SyntheticDocumentAdapter())
    req = document_request(query="fictional", role_filter="Maintenance Planner", limit=1)
    first = asyncio.run(tool.call(req, access=ACCESS))
    second = asyncio.run(tool.call(req, access=ACCESS))
    empty = asyncio.run(tool.call(document_request(query="unmatchedword"), access=ACCESS))
    denied = asyncio.run(tool.call(document_request(role_filter="Training Engineer"), access=ACCESS))
    assert first.status == "success"
    assert first.adapter == "synthetic_documents"
    assert first.records == second.records
    assert first.call_id != second.call_id
    assert first.duration_ms >= 0
    assert first.records[0].document_id == "NOVA-LOCAL-101-NOTE"
    assert first.records[0].content_trust == "untrusted"
    assert empty.status == "empty" and empty.records == []
    assert denied.status == "error" and denied.error == "access_denied"


def catalog_item(**updates):
    return {
        "artifact_id": "NOV-MNT-NVM-101-v2.0", "document_id": "NOV-MNT-NVM-101",
        "machine_id": "NVM-101", "version": "2.0", "status": "current",
        "classification": "Synthetic training data", "authorized_roles": ["Maintenance Planner"],
    } | updates


def rest_search(handler, access=ACCESS, **updates):
    adapter = DocIntelRESTAdapter("http://docintel.local/api/v1/", transport=httpx.MockTransport(handler))
    return asyncio.run(DocumentSearchTool(adapter, **updates).call(
        document_request(role_filter="Maintenance Planner"), access=access,
    ))


def hit(**updates):
    source = catalog_item(**updates)
    source["document_status"] = source.pop("status")
    source.update(chunk_id="chunk-101", page_number=2, text="Fictional page excerpt.")
    return {"source": source, "rank": 1, "score": 0.9}


def test_rest_search_scopes_revision_and_normalizes_excerpts():
    paths = []

    def handler(request):
        assert request.headers["Authorization"] == "Bearer local-test-credential"
        paths.append(request.url.path)
        if request.method == "GET":
            assert request.url.params["limit"] == "100"
            return httpx.Response(200, json={"total": 4, "documents": [
                catalog_item(),
                catalog_item(machine_id="NVM-102"),
                catalog_item(authorized_roles=["Quality Reviewer"]),
                catalog_item(status="superseded"),
            ]})
        assert json.loads(request.content) == {
            "query": "vibration", "document_id": "NOV-MNT-NVM-101",
            "version": "2.0", "top_k": 5, "strategy": "bm25",
        }
        return httpx.Response(200, json={"hits": [hit()]})

    result = rest_search(handler)
    assert paths == ["/api/v1/documents", "/api/v1/search"]
    assert result.adapter == "docintel_rest" and result.status == "success"
    record, = result.records
    assert (record.document_id, record.source_id, record.version, record.page) == (
        "NOV-MNT-NVM-101", "chunk-101", "2.0", 2,
    )
    assert record.excerpt == "Fictional page excerpt."


@pytest.mark.parametrize(("response", "error"), [
    (httpx.Response(200, json={"unexpected": True}), "malformed_response"),
    (httpx.Response(200, content=b"[" * 512001), "malformed_response"),
    (httpx.Response(200, json={"total": 101, "documents": []}), "input_limit"),
    (httpx.Response(503), "upstream_error"),
    (httpx.Response(302, headers={"location": "http://other.local"}), "upstream_error"),
    (httpx.Response(401), "access_denied"),
])
def test_rest_controlled_response_failures(response, error):
    result = rest_search(lambda _: response)
    assert result.status == "error" and result.error == error and not result.records


@pytest.mark.parametrize("source_update", [
    {"machine_id": "NVM-102"}, {"authorized_roles": ["Quality Reviewer"]}, {"version": "9.0"},
])
def test_rest_rejects_out_of_scope_hit(source_update):
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"total": 1, "documents": [catalog_item()]})
        return httpx.Response(200, json={"hits": [hit(**source_update)]})

    result = rest_search(handler)
    assert result.status == "error" and result.error == "malformed_response" and not result.records


def test_rest_empty_catalog_and_missing_credentials():
    empty = rest_search(lambda _: httpx.Response(200, json={"total": 0, "documents": []}))
    assert empty.status == "empty"
    access = TrustedAccess(equipment_types=ACCESS.equipment_types, document_roles=ACCESS.document_roles)

    def never_send(_):
        pytest.fail("Credentials must be checked before sending an HTTP request")

    assert rest_search(never_send, access=access).error == "credentials_missing"


@pytest.mark.parametrize(("exception", "code"), [
    (httpx.ConnectError("unreachable"), "connection_error"),
    (httpx.ReadTimeout("too slow"), "timeout"),
])
def test_rest_normalizes_transport_errors(exception, code):
    def handler(_):
        raise exception

    assert rest_search(handler).error == code


def test_document_deadline_covers_entire_remote_call():
    async def handler(_):
        await asyncio.sleep(10)

    assert rest_search(handler, timeout_s=0.01).error == "timeout"


@pytest.mark.parametrize("query_type", [
    "sensor_summary", "anomaly_detection", "machine_details", "maintenance_history", "incident_history",
])
def test_operational_tool_queries_seeded_database(database, query_type):
    tool = OperationalDataTool(database)
    result = asyncio.run(tool.call(operational_request(query_type), access=ACCESS))
    assert result.status == "success" and result.adapter == "synthetic_sqlite"
    assert result.duration_ms >= 0
    assert all(record.kind == query_type and record.machine_id == MACHINE for record in result.records)
    first = result.records[0]
    if query_type == "machine_details":
        assert first.source_id == MACHINE and first.line_number == 7
    elif query_type == "maintenance_history":
        assert first.source_id == "MNT-0001" and first.observed_at.isoformat() == "2025-03-22T08:00:00+00:00"
    elif query_type == "incident_history":
        assert first.source_id == "INC-0001" and first.observed_at.isoformat() == "2025-03-22T16:00:00+00:00"
    elif query_type == "anomaly_detection":
        assert first.value == 7.2 and first.z_score >= 3 and first.baseline_sample_count == 18
    else:
        with sqlite3.connect(database) as conn:
            values = [row[0] for row in conn.execute(
                """SELECT value FROM sensor_readings
                   WHERE machine_id = ? AND metric = ? AND observed_at >= ? AND observed_at < ?""",
                (MACHINE, "vibration", "2025-03-19T00:00:00Z", "2025-03-25T00:00:00Z"),
            )]
        assert first.sample_count == len(values) == 18
        assert first.mean == pytest.approx(fmean(values))
        assert first.minimum == min(values) and first.maximum == max(values) == 7.2


def test_sqlite_record_limit_access_empty_missing_database_and_timeout(database, tmp_path):
    async def exercise():
        tool = OperationalDataTool(database)
        limited = await tool.call(operational_request(
            "incident_history", start="2025-01-15T00:00:00Z", end="2025-08-01T00:00:00Z", limit=2,
        ), access=ACCESS)
        assert len(limited.records) == 2
        denied = await tool.call(operational_request("machine_details", plant_id="BRI"), access=ACCESS)
        assert denied.status == "error" and denied.error == "access_denied"
        fabricated = TrustedAccess(machine_grants=frozenset({("BRI", MACHINE)}))
        wrong_plant = await tool.call(operational_request("machine_details", plant_id="BRI"), access=fabricated)
        assert wrong_plant.status == "empty"
        empty = await tool.call(operational_request("sensor_summary", start="2025-03-22T18:00:00Z",
                                                    end="2025-03-22T20:00:00Z"), access=ACCESS)
        assert empty.status == "empty"
        missing = tmp_path / "not-present.sqlite3"
        unavailable = await OperationalDataTool(missing).call(operational_request("machine_details"), access=ACCESS)
        assert unavailable.error == "database_unavailable" and not missing.exists()
        timed = await OperationalDataTool(database, timeout_s=1e-9).call(
            operational_request("sensor_summary"), access=ACCESS,
        )
        assert timed.error == "timeout"

    asyncio.run(exercise())


def test_sqlite_uri_is_read_only(database):
    with sqlite3.connect(OperationalDataTool(database).uri, uri=True) as conn:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM plants")


def test_input_rejects_permissions_sql_and_naive_windows():
    with pytest.raises(ValidationError):
        document_request(document_roles=["Maintenance Planner"])
    with pytest.raises(ValidationError):
        operational_request("machine_details", sql="SELECT * FROM plants")
    with pytest.raises(ValidationError):
        operational_request("delete")
    with pytest.raises(ValidationError):
        operational_request("sensor_summary", start="2025-03-19T00:00:00")
