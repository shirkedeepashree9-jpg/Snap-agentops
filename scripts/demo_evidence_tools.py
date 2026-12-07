"""Demonstrate standalone evidence tool calls with fictional data."""

import argparse
import asyncio
import os
from pathlib import Path

from pydantic import SecretStr

from nova_agentops.tools import (
    DocIntelRESTAdapter,
    DocumentSearchInput,
    DocumentSearchTool,
    OperationalDataInput,
    OperationalDataTool,
    SyntheticDocumentAdapter,
    TrustedAccess,
)
from nova_agentops.tools.operational import QueryType


async def demo(database: Path, docintel_base: str | None) -> None:
    machine = "AUR-NVM-101-01"
    role = "Maintenance Planner"
    token = os.environ.get("NOVA_DOCINTEL_TOKEN") if docintel_base else None
    access = TrustedAccess(
        equipment_types=frozenset({"NVM-101"}),
        document_roles=frozenset({role}),
        machine_grants=frozenset({("AUR", machine)}),
        docintel_token=SecretStr(token) if token else None,
    )
    adapter = DocIntelRESTAdapter(docintel_base) if docintel_base else SyntheticDocumentAdapter()
    documents = await DocumentSearchTool(adapter).call(
        DocumentSearchInput(
            query="Lumen scheduled vibration inspection", machine_type_id="NVM-101", role_filter=role,
        ),
        access=access,
    )
    print("document_search", documents.model_dump_json())

    operational = OperationalDataTool(database)
    queries: tuple[QueryType, ...] = (
        "machine_details", "sensor_summary", "maintenance_history", "incident_history", "anomaly_detection",
    )
    for query_type in queries:
        request = {
            "query_type": query_type, "plant_id": "AUR", "machine_id": machine, "limit": 1,
        }
        if query_type != "machine_details":
            request.update(start="2025-03-19T00:00:00Z", end="2025-03-25T00:00:00Z")
        if query_type in {"sensor_summary", "anomaly_detection"}:
            request["metric"] = "vibration"
        result = await operational.call(OperationalDataInput.model_validate(request), access=access)
        print(query_type, result.model_dump_json())

    denied = await operational.call(
        OperationalDataInput(query_type="machine_details", plant_id="BRI", machine_id="BRI-NVM-101-01"),
        access=access,
    )
    print("cross_plant_denial", denied.model_dump_json())
    empty = await operational.call(
        OperationalDataInput(query_type="sensor_summary", plant_id="AUR", machine_id=machine,
                             metric="vibration", start="2025-03-22T18:00:00Z", end="2025-03-22T20:00:00Z"),
        access=access,
    )
    print("empty_sensor_window", empty.model_dump_json())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/industrial.sqlite3"))
    parser.add_argument("--docintel-api-base", help="Optional trusted Nova DocIntel API base including /api/v1")
    args = parser.parse_args()
    asyncio.run(demo(args.db, args.docintel_api_base))
