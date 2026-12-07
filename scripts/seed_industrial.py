"""Build the fictional industrial SQLite dataset without touching app state."""

import argparse
import hashlib
import json
import os
import random
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED = 241106
START = datetime(2025, 1, 15, tzinfo=timezone.utc)
END = datetime(2025, 8, 1, tzinfo=timezone.utc)
HOURS_PER_FRAME = 8
FRAME_COUNT = 556
PLANTS = (
    ("AUR", "Aurora Reach Simulation Plant"),
    ("BRI", "Briar Hollow Simulation Plant"),
    ("CIR", "Cirrus Vale Simulation Plant"),
)
# metric, unit, meaning, synthetic baseline, noise amplitude
METRICS = (
    ("temperature", "degC", "Simulated enclosure temperature", 42.0, 3.0),
    ("vibration", "mm/s", "Simulated vibration magnitude", 2.2, 0.4),
    ("pressure", "kPa", "Simulated pressure-channel value", 110.0, 4.0),
    ("operating_hours", "h", "Cumulative simulated usage meter", 0.0, 0.0),
    ("quality_score", "points", "Simulated inspection score on a 0–100 scale", 96.0, 2.0),
)
EXPECTED_COUNTS = {
    "plants": 3,
    "equipment_types": 6,
    "machine_instances": 18,
    "sensor_readings": 50_024,
    "maintenance_logs": 300,
    "incident_records": 150,
    "historical_work_orders": 100,
}
# Controlled reports are observations. Evaluation conclusions live in evaluation/.
CONTROLLED_REPORTS = (
    ("INC-0001", "AUR-NVM-101-01", 200, None, "Line 7 recorded rising vibration after a scheduled inspection."),
    ("INC-0002", "BRI-NVM-102-01", 220, "NVM-102-E01", "The operator reported a temperature display dropout."),
    ("INC-0003", "CIR-NVM-104-01", 250, "NVM-104-E02", "The reviewer requested the previous inspection outcome."),
    ("INC-0004", "AUR-NVM-105-01", 270, "NVM-105-E02", "The simulated score channel flagged a stale value."),
    ("INC-0005", "AUR-NVM-105-01", 273, "NVM-105-E02", "The simulated score channel flagged a stale value again."),
    ("INC-0006", "AUR-NVM-105-01", 276, "NVM-105-E02", "The simulated score channel flagged a third stale value."),
    ("INC-0007", "BRI-NVM-101-01", 290, None, "Two documents were cited for the simulated maintenance interval."),
    ("INC-0008", "CIR-NVM-106-01", 310, None, "A momentary vibration warning was reported by the observer."),
    ("INC-0009", "BRI-NVM-103-01", 330, None, "An issue was noted during the simulated shift."),
)


def utc(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def frame(index: int) -> datetime:
    return START + timedelta(hours=index * HOURS_PER_FRAME)


def readings(machine_ids: list[str], rng: random.Random) -> Iterator[tuple[str, str, str, float]]:
    for machine_index, machine_id in enumerate(machine_ids):
        for slot in range(FRAME_COUNT):
            timestamp = utc(frame(slot))
            for metric, _, _, baseline, amplitude in METRICS:
                if metric == "operating_hours":
                    value = 100.0 + machine_index * 10 + slot * 5.0
                else:
                    value = round(baseline + rng.uniform(-amplitude, amplitude), 2)

                if machine_id == "BRI-NVM-103-01" and 329 <= slot <= 331:
                    continue
                if machine_id == "BRI-NVM-102-01" and slot == 220 and metric == "temperature":
                    continue
                if machine_id == "AUR-NVM-101-01" and slot == 200 and metric == "vibration":
                    value = 7.2
                if machine_id == "CIR-NVM-106-01" and slot == 310 and metric == "vibration":
                    value = 2.2
                yield machine_id, timestamp, metric, value


def insert_catalog(conn: sqlite3.Connection, catalog: dict) -> list[str]:
    conn.executemany("INSERT INTO plants VALUES (?, ?)", PLANTS)
    conn.executemany(
        "INSERT INTO maintenance_revisions VALUES (?, ?, ?)",
        ((row["version"], row["effective_date"], row["status"]) for row in catalog["maintenance_revisions"]),
    )
    conn.executemany("INSERT INTO measurement_types VALUES (?, ?, ?)", (row[:3] for row in METRICS))
    for model in catalog["equipment_types"]:
        type_id = model["machine_id"]
        conn.execute(
            "INSERT INTO equipment_types VALUES (?, ?, ?, ?)",
            (type_id, model["name"], model["bay"], model["purpose"]),
        )
        conn.executemany(
            "INSERT INTO equipment_specifications VALUES (?, ?, ?)",
            ((type_id, name, value) for name, value in model["specifications"].items()),
        )
        conn.executemany(
            "INSERT INTO maintenance_intervals VALUES (?, ?, ?)",
            ((type_id, version, hours) for version, hours in model["maintenance_intervals"].items()),
        )
        conn.executemany(
            "INSERT INTO fault_codes VALUES (?, ?, ?)",
            ((fault["code"], type_id, fault["message"]) for fault in model["errors"]),
        )

    machine_ids = []
    for plant_id, _ in PLANTS:
        for index, model in enumerate(catalog["equipment_types"]):
            type_id = model["machine_id"]
            machine_id = f"{plant_id}-{type_id}-01"
            machine_ids.append(machine_id)
            conn.execute("INSERT INTO machine_instances VALUES (?, ?, ?, ?)", (machine_id, plant_id, type_id, index + 7))
    return machine_ids


def insert_history(
    conn: sqlite3.Connection, catalog: dict, machine_ids: list[str], rng: random.Random
) -> None:
    reports = [
        (incident_id, machine, utc(frame(slot)), code, observation, None, None)
        for incident_id, machine, slot, code, observation in CONTROLLED_REPORTS
    ]
    reserved = [(machine, frame(slot)) for _, machine, slot, _, _ in CONTROLLED_REPORTS]
    for model in catalog["equipment_types"]:
        if "incident" not in model:
            continue
        report = model["incident"]
        type_id = model["machine_id"]
        machine_id = f"AUR-{type_id}-01"
        date = datetime.fromisoformat(report["event_date"]).replace(tzinfo=timezone.utc)
        reserved.append((machine_id, date))
        reports.append((
            f"INC-{len(reports) + 1:04d}", machine_id, utc(date), report["error_code"],
            report["observation"], report["disposition"], f"NOV-INC-{type_id}-v1.0",
        ))
    canonical_count = len(reports)

    available = {
        machine: [
            frame(slot)
            for slot in range(FRAME_COUNT)
            if all(other != machine or abs(frame(slot) - date) > timedelta(days=3) for other, date in reserved)
        ]
        for machine in machine_ids
    }
    faults = {model["machine_id"]: model["errors"] for model in catalog["equipment_types"]}
    type_by_machine = dict(conn.execute("SELECT machine_id, type_id FROM machine_instances"))
    for number in range(canonical_count + 1, EXPECTED_COUNTS["incident_records"] + 1):
        machine = machine_ids[(number - canonical_count - 1) % len(machine_ids)]
        fault = rng.choice(faults[type_by_machine[machine]])
        reports.append((
            f"INC-{number:04d}", machine, utc(rng.choice(available[machine])), fault["code"],
            f"Simulator message: {fault['message']}.",
            "The exercise record was retained for review.", None,
        ))
    conn.executemany("INSERT INTO incident_records VALUES (?, ?, ?, ?, ?, ?, ?)", reports)

    conflict = catalog["maintenance_conflict"]
    interval = next(
        model["maintenance_intervals"]["2.0"]
        for model in catalog["equipment_types"] if model["machine_id"] == conflict["machine_id"]
    )
    logs = [
        ("MNT-0001", "AUR-NVM-101-01", utc(frame(199)), "Scheduled simulator inspection", "Recorded",
         "The inspection preceded the vibration report.", None),
        ("MNT-0002", "CIR-NVM-104-01", utc(frame(249)), "Simulator inspection", None, None, None),
        ("MNT-0003", "BRI-NVM-101-01", utc(frame(289)), "Document review", "Interval cited",
         f"The maintenance schedule records {interval} simulated hours.", "NOV-MNT-NVM-101-v2.0"),
        ("MNT-0004", "BRI-NVM-101-01", utc(frame(289)), "Document review", "Interval cited",
         f"The quality policy records {conflict['maintenance_interval']} simulated hours.", "NOV-QPL-NVM-101-v1.0"),
    ]
    for number in range(len(logs) + 1, EXPECTED_COUNTS["maintenance_logs"] + 1):
        machine = machine_ids[(number - 5) % len(machine_ids)]
        activity = rng.choice(("Simulator inspection", "Training ledger review", "Reference coupon review"))
        logs.append((
            f"MNT-{number:04d}", machine, utc(rng.choice(available[machine])),
            activity, "Recorded", "A simulation ledger entry was retained.", None,
        ))
    conn.executemany("INSERT INTO maintenance_logs VALUES (?, ?, ?, ?, ?, ?, ?)", logs)

    work_order_reports = [reports[3], *reports[canonical_count:][:EXPECTED_COUNTS["historical_work_orders"] - 1]]
    for number, (incident_id, machine, reported_at, *_) in enumerate(work_order_reports, start=1):
        opened = datetime.fromisoformat(reported_at) + timedelta(hours=1)
        conn.execute(
            "INSERT INTO historical_work_orders VALUES (?, ?, ?, ?, ?, ?)",
            (f"WO-{number:04d}", machine, incident_id, utc(opened), utc(opened + timedelta(hours=4)),
             "Closed administrative review of the fictional event record."),
        )


def validate(conn: sqlite3.Connection) -> dict[str, int]:
    counts = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in EXPECTED_COUNTS}
    if counts != EXPECTED_COUNTS:
        raise ValueError(f"Unexpected record counts: {counts}")
    integrity = conn.execute("PRAGMA integrity_check").fetchall()
    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
    if integrity != [("ok",)] or violations:
        raise ValueError(f"SQLite validation failed: {integrity=}, {violations=}")
    fault_mismatch = conn.execute("""
        SELECT COUNT(*) FROM incident_records AS i
        JOIN fault_codes AS f USING (fault_code)
        JOIN machine_instances AS m USING (machine_id)
        WHERE f.type_id != m.type_id
    """).fetchone()[0]
    if fault_mismatch:
        raise ValueError(f"Incident fault codes assigned to wrong equipment type: {fault_mismatch}")
    return counts


def build(path: Path) -> dict[str, int]:
    """Publish a validated database atomically and fail if the destination exists."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(path)
    catalog_file = (ROOT / "fixtures/docintel_equipment.json").read_bytes()
    catalog = json.loads(catalog_file)
    rng = random.Random(SEED)

    # Stage on the same filesystem so the final hard link cannot publish a partial file.
    with tempfile.TemporaryDirectory(prefix=".nova-seed-", dir=path.parent) as temp_dir:
        staged = Path(temp_dir) / "industrial.sqlite3"
        with closing(sqlite3.connect(staged)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript((ROOT / "sql/industrial_schema.sql").read_text(encoding="utf-8"))
            with conn:
                metadata = {
                    "company": catalog["company"],
                    "classification": "Fictional synthetic data",
                    "disclaimer": catalog["disclaimer"],
                    "seed": str(SEED),
                    "simulated_start_utc": utc(START),
                    "simulated_end_exclusive_utc": utc(END),
                    "sensor_cadence_hours": str(HOURS_PER_FRAME),
                    "docintel_corpus_version": catalog["corpus_version"],
                    "docintel_registry_sha256": catalog["source_sha256"],
                    "catalog_snapshot_sha256": hashlib.sha256(catalog_file).hexdigest(),
                }
                conn.executemany("INSERT INTO dataset_metadata VALUES (?, ?)", metadata.items())
                machine_ids = insert_catalog(conn, catalog)
                conn.executemany("INSERT INTO sensor_readings VALUES (?, ?, ?, ?)", readings(machine_ids, rng))
                insert_history(conn, catalog, machine_ids, rng)
            counts = validate(conn)
        os.link(staged, path)
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "data/industrial.sqlite3")
    args = parser.parse_args()
    try:
        counts = build(args.output)
    except FileExistsError:
        parser.exit(1, f"Destination already exists: {args.output}. Choose a new --output path.\n")
    print(f"Generated {args.output}")
    for table, count in counts.items():
        print(f"{table}: {count:,}")
    print("SQLite integrity_check: ok\nForeign-key violations: 0\nIncident fault/type mismatches: 0")


if __name__ == "__main__":
    main()
