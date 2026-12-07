import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from nova_agentops.adapters import DocIntelREST, SyntheticDocuments, SyntheticTelemetry
from nova_agentops.api import create_app
from nova_agentops.models import Investigation, Settings
from nova_agentops.store import Store

RUNS = "/api/investigations"
local_client = partial(TestClient, base_url="http://localhost")


@pytest.fixture
def settings(tmp_path):
    return Settings(db_path=str(tmp_path / "test.sqlite3"), _env_file=None, document_backend="synthetic")


def begin(client):
    response = client.post(RUNS, json={})
    assert response.status_code == 201
    return response.json()


def decide(client, run, approved):
    return client.post(f"{RUNS}/{run['id']}/approval", json={"approved": approved})


def test_approval_survives_restart(settings):
    with local_client(create_app(settings)) as client:
        run = begin(client)
        assert run["status"] == "awaiting_approval"
        assert len(run["documents"]) == 2
        assert run["telemetry"] is None
        assert run["usage"]["tool_calls"] == 1

    with local_client(create_app(settings)) as client:
        assert client.get(f"{RUNS}/{run['id']}").json() == run
        response = decide(client, run, True)
        assert response.status_code == 200
        result = response.json()
        assert result["status"] == "completed"
        assert result["telemetry"]["source"] == "synthetic"
        assert result["usage"]["tool_calls"] == 2
        timeline = [event["name"] for event in result["events"]]
        assert timeline.index("human.approved") < timeline.index("diagnostic.telemetry.attempt")
        assert decide(client, run, True).status_code == 409


def test_rejection_skips_telemetry(settings):
    class SpyTelemetry(SyntheticTelemetry):
        calls = 0

        async def read(self, scenario):
            self.calls += 1
            return await super().read(scenario)

    spy = SpyTelemetry()
    with local_client(create_app(settings, telemetry=spy)) as client:
        rejected = decide(client, begin(client), False).json()
        assert rejected["status"] == "rejected"
        assert rejected["telemetry"] is None
        assert rejected["usage"]["tool_calls"] == 1
    assert spy.calls == 0


@pytest.mark.parametrize(
    ("limit", "failure", "calls", "after_approval"),
    [
        ({"token_limit": 1}, "token_budget", 0, False),
        ({"cost_limit": 0}, "cost_budget", 0, False),
        ({"tool_limit": 1}, "tool_budget", 1, True),
    ],
)
def test_budget_enforcement(settings, limit, failure, calls, after_approval):
    with local_client(create_app(settings.model_copy(update=limit))) as client:
        run = begin(client)
        if after_approval:
            run = decide(client, run, True).json()
        assert run["status"] == "failed"
        assert run["failure"] == failure
        assert run["usage"]["tool_calls"] == calls


@pytest.mark.parametrize("recover", [True, False])
def test_transient_failures_are_bounded(settings, recover):
    class FlakyDocuments(SyntheticDocuments):
        calls = 0

        async def search(self, query):
            self.calls += 1
            if self.calls == 1 or not recover:
                raise httpx.ConnectError("synthetic transport failure")
            return await super().search(query)

    documents = FlakyDocuments()
    with local_client(create_app(settings, documents=documents)) as client:
        run = begin(client)
        assert run["status"] == ("awaiting_approval" if recover else "failed")
        assert run["usage"]["tool_calls"] == 2
    assert documents.calls == 2


def test_execution_deadline(settings):
    class SlowDocuments(SyntheticDocuments):
        async def search(self, query):
            await asyncio.sleep(10)
            return await super().search(query)

    with local_client(create_app(settings.model_copy(update={"time_limit_ms": 200}), documents=SlowDocuments())) as client:
        run = begin(client)
        assert run["status"] == "failed"
        assert run["failure"] == "execution_deadline"
        assert run["usage"]["tool_calls"] == 1


def test_expired_running_stage_cannot_overwrite_recovery(settings):
    store = Store(settings.db_path)
    run = Investigation(id=str(uuid4()), scenario="nova-demo-01", deadline=time.time() - 1)
    store.insert(run)
    recovered = store.get(run.id)
    assert recovered is not None
    assert recovered.status == "failed"
    assert recovered.failure == "execution_deadline"
    run.status = "awaiting_approval"
    assert not store.update(run, "researching")


def test_input_guardrails(settings):
    with local_client(create_app(settings)) as client:
        assert client.post(RUNS, json={"scenario": "real-production"}).status_code == 422
        assert client.post(RUNS, json={"shell": "sensor-command"}).status_code == 422
        assert client.post(RUNS, content="{}").status_code == 415
        assert client.get("/api/health", headers={"Host": "unexpected.example"}).status_code == 400
        assert decide(client, begin(client), "true").status_code == 422


@pytest.mark.parametrize("malformed", [False, True])
def test_docintel_contract(settings, monkeypatch, malformed):
    original = httpx.AsyncClient

    def handle(request):
        assert request.method == "POST"
        assert str(request.url) == "http://127.0.0.1:8001/search"
        assert b"Fictional Nova Manufacturing" in request.content
        payload = {"documents": [{"id": "fictional-example", "text": "Synthetic document."}]}
        return httpx.Response(200, json={} if malformed else payload)

    def mock_client(**options):
        return original(transport=httpx.MockTransport(handle), **options)

    monkeypatch.setattr(httpx, "AsyncClient", mock_client)
    adapter = DocIntelREST("http://127.0.0.1:8001", "/search")
    with local_client(create_app(settings, documents=adapter)) as client:
        run = begin(client)
        assert run["status"] == ("failed" if malformed else "awaiting_approval")
        assert run["usage"]["tool_calls"] == 1


def test_concurrent_approvals_only_run_diagnosis_once(settings):
    barrier = Barrier(2)
    with local_client(create_app(settings)) as client:
        run = begin(client)

        def approve_at_barrier():
            barrier.wait(timeout=5)
            return decide(client, run, True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = [pool.submit(approve_at_barrier) for _ in range(2)]
            assert sorted(response.result().status_code for response in responses) == [200, 409]

        final = client.get(f"{RUNS}/{run['id']}").json()
        assert final["status"] == "completed"
        assert final["usage"]["tool_calls"] == 2
        assert [event["name"] for event in final["events"]].count("diagnostic.telemetry.attempt") == 1
