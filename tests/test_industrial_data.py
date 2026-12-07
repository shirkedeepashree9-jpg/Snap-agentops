import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/seed_industrial.py"
CATALOG = json.loads((ROOT / "fixtures/docintel_equipment.json").read_text())
REGISTRY = json.loads((ROOT / "evaluation/industrial_scenarios.json").read_text())
SCENARIOS = {scenario["id"]: scenario for scenario in REGISTRY["scenarios"]}


def seed(path):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--output", str(path)], capture_output=True, text=True
    )


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    path = tmp_path_factory.mktemp("industrial") / "industrial.sqlite3"
    result = seed(path)
    assert result.returncode == 0, result.stderr
    return path


@pytest.fixture
def db(database):
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        yield connection


def test_counts_integrity_and_fixed_range(db):
    expected = {
        "plants": 3,
        "equipment_types": 6,
        "machine_instances": 18,
        "sensor_readings": 50024,
        "maintenance_logs": 300,
        "incident_records": 150,
        "historical_work_orders": 100,
    }
    for table, count in expected.items():
        assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == count
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    metadata = dict(db.execute("SELECT key, value FROM dataset_metadata"))
    assert int(metadata["seed"]) == REGISTRY["dataset_seed"]
    assert db.execute("PRAGMA user_version").fetchone()[0] == REGISTRY["dataset_schema_version"]
    assert metadata["simulated_start_utc"] == "2025-01-15T00:00:00Z"
    assert metadata["simulated_end_exclusive_utc"] == "2025-08-01T00:00:00Z"
    for table, time_column in (
        ("sensor_readings", "observed_at"),
        ("maintenance_logs", "logged_at"),
        ("incident_records", "reported_at"),
        ("historical_work_orders", "opened_at"),
        ("historical_work_orders", "closed_at"),
    ):
        first, last = db.execute(f"SELECT MIN({time_column}), MAX({time_column}) FROM {table}").fetchone()
        assert metadata["simulated_start_utc"] <= first <= last < metadata["simulated_end_exclusive_utc"]


def test_catalog_preserves_docintel_facts(db):
    assert dict(db.execute("SELECT type_id, COUNT(*) FROM machine_instances GROUP BY type_id")) == {
        f"NVM-{number}": 3 for number in range(101, 107)
    }
    for model in CATALOG["equipment_types"]:
        key = (model["machine_id"],)
        row = db.execute("SELECT * FROM equipment_types WHERE type_id = ?", key).fetchone()
        assert (row["name"], row["reference_bay"], row["purpose"]) == (
            model["name"], model["bay"], model["purpose"],
        )
        assert dict(db.execute("SELECT name, value FROM equipment_specifications WHERE type_id = ?", key)) == model["specifications"]
        assert dict(db.execute("SELECT version, simulated_hours FROM maintenance_intervals WHERE type_id = ?", key)) == model["maintenance_intervals"]
        assert dict(db.execute("SELECT fault_code, message FROM fault_codes WHERE type_id = ?", key)) == {
            fault["code"]: fault["message"] for fault in model["errors"]
        }

        if "incident" in model:
            report = model["incident"]
            artifact = f"NOV-INC-{model['machine_id']}-v1.0"
            event = db.execute("SELECT * FROM incident_records WHERE source_artifact_id = ?", (artifact,)).fetchone()
            assert event["machine_id"] == f"AUR-{model['machine_id']}-01"
            assert event["reported_at"][:10] == report["event_date"]
            assert event["fault_code"] == report["error_code"]
            assert event["observation"] == report["observation"]
            assert event["disposition"] == report["disposition"]


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_registry_evidence_resolves(db, scenario_id):
    scenario = SCENARIOS[scenario_id]
    assert scenario["expected_facts"]
    for evidence in scenario["evidence"]:
        table = evidence["table"]
        key = dict(evidence.get("key", {}))
        columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        assert columns
        if "machine_id" in columns:
            assert key.setdefault("machine_id", scenario["machine_id"]) == scenario["machine_id"]
        assert key.keys() <= columns
        conditions = [f"{column} = ?" for column in key]
        parameters = list(key.values())
        if "window" in evidence:
            window = evidence["window"]
            column = window["column"]
            assert column in columns
            conditions.extend([f"{column} >= ?", f"{column} < ?"])
            parameters.extend([window["start"], window["end_exclusive"]])
        rows = db.execute(f"SELECT * FROM {table} WHERE " + " AND ".join(conditions), parameters).fetchall()
        if evidence.get("absent"):
            assert rows == [], evidence
        else:
            assert len(rows) == 1, evidence
            for column, value in evidence.get("expected", {}).items():
                assert rows[0][column] == value, evidence


def test_sensor_cadence_and_usage(db):
    assert dict(db.execute("SELECT metric, COUNT(*) FROM sensor_readings GROUP BY metric")) == {
        "temperature": 10004, "vibration": 10005, "pressure": 10005,
        "operating_hours": 10005, "quality_score": 10005,
    }
    assert db.execute("""
        SELECT COUNT(*) FROM sensor_readings
        WHERE unixepoch(observed_at) IS NULL OR (unixepoch(observed_at) - unixepoch('2025-01-15')) % 28800 != 0
    """).fetchone()[0] == 0
    assert db.execute("""
        WITH usage AS (
            SELECT value, LAG(value) OVER (PARTITION BY machine_id ORDER BY observed_at) AS previous
            FROM sensor_readings WHERE metric = 'operating_hours'
        )
        SELECT COUNT(*) FROM usage WHERE value <= previous
    """).fetchone()[0] == 0


def test_foreign_keys_and_same_machine_work_orders(db):
    with closing(sqlite3.connect(":memory:")) as copy:
        db.backup(copy)
        copy.execute("PRAGMA foreign_keys = ON")
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            copy.execute("UPDATE historical_work_orders SET machine_id = 'CIR-NVM-105-01' WHERE work_order_id = 'WO-0001'")
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            copy.execute("INSERT INTO sensor_readings VALUES ('unknown', '2025-04-01T00:00:00Z', 'vibration', 2.0)")


def test_determinism_overwrite_protection_and_no_evaluation_labels(db, tmp_path):
    path = tmp_path / "second.sqlite3"
    assert seed(path).returncode == 0
    with closing(sqlite3.connect(path)) as second:
        dump = "\n".join(second.iterdump())
    assert dump == "\n".join(db.iterdump())
    for scenario in SCENARIOS.values():
        assert scenario["id"] not in dump
        assert scenario["label"] not in dump
        assert all(fact not in dump for fact in scenario["expected_facts"])
    before = path.read_bytes()
    refused = seed(path)
    assert refused.returncode != 0
    assert "Destination already exists" in refused.stderr
    assert path.read_bytes() == before
