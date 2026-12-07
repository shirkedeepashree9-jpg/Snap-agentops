# Nova Manufacturing synthetic industrial data dictionary

All companies, plants, equipment, readings, logs, incidents, and work orders in this dataset are fictional. Use the data only for demonstration and evaluation. The simulated measurements, thresholds, and intervals provide no guidance for operating or servicing real equipment.

## Build and provenance

Run from the project root using Python 3.11 and SQLite 3.37 or later (required for STRICT tables). The generator uses only the Python standard library.

```sh
.venv/bin/python scripts/seed_industrial.py
.venv/bin/python scripts/seed_industrial.py --output /tmp/nova-industrial-rebuild.sqlite3
.venv/bin/python -m pytest
```

The first command writes `data/industrial.sqlite3`, a separate database from the application's `data/agentops.sqlite3`. The generator validates the staged database and publishes it atomically. It refuses to overwrite an existing destination. The SQL schema is in `sql/industrial_schema.sql`. The generator uses seed `241106` and UTC timestamps in the half-open simulated interval from January 15 through August 1, 2025, with August 1 excluded.

The committed `fixtures/docintel_equipment.json` snapshot contains selected facts from Nova DocIntel corpus 1.0.0. The source registry SHA-256 matches DocIntel's corpus manifest and is recorded in SQLite alongside the snapshot SHA-256. The generator does not require the sibling project to run. The names, reference bays, purposes, simulated specifications, fault codes, messages, maintenance revisions and intervals, and two published incident observations and dispositions retain the DocIntel values. DocIntel identifies equipment types. AgentOps assigns the two imported incident records to fictional Aurora Reach instances and uses midnight UTC as the timestamp convention for source dates without times. The three plants and their machine-instance assignments are AgentOps fixtures.

## Tables

| Table | Columns and relationships |
| --- | --- |
| `dataset_metadata` | `key` (primary key) and `value` record provenance, time bounds, cadence, and the fictional-data disclaimer. SQLite's `user_version` identifies the dataset schema version. |
| `plants` | `plant_id` (primary key) and unique `name`. IDs are `AUR`, `BRI`, and `CIR`. |
| `equipment_types` | `type_id` (primary key, `NVM-101` through `NVM-106`), unique `name`, DocIntel `reference_bay`, and simulated `purpose`. The reference bay describes the DocIntel model, independent of plant placement. |
| `equipment_specifications` | `type_id` (equipment FK) and `name` form the primary key. `value` carries a fictional source specification as text. |
| `maintenance_revisions` | `version` (primary key), ISO `effective_date`, and `status` of `current` or `superseded`. |
| `maintenance_intervals` | `type_id` and `version` (equipment and revision FKs) form the primary key. `simulated_hours` is the canonical interval for that revision. |
| `fault_codes` | `fault_code` (primary key), `type_id` (equipment FK), and source `message`. |
| `machine_instances` | `machine_id` (primary key), `plant_id` and `type_id` (FKs), and plant-local `line_number`. `AUR-NVM-101-01` identifies Aurora Reach's instance of model `NVM-101`. |
| `measurement_types` | `metric` (primary key), `unit`, and `description`. |
| `sensor_readings` | `machine_id` and `metric` (FKs) plus UTC `observed_at` form the primary key. `value` is a nonnegative real number. Each row is one channel observed at one machine and time. |
| `maintenance_logs` | `log_id` (primary key), `machine_id` (FK), UTC `logged_at`, `activity`, nullable `outcome` and `inspection_note`, and optional DocIntel `source_artifact_id`. |
| `incident_records` | `incident_id` (primary key), `machine_id` (FK), UTC `reported_at`, nullable `fault_code` (FK), `observation`, nullable `disposition`, and optional DocIntel `source_artifact_id`. Validation checks that the incident fault belongs to the machine's equipment type. |
| `historical_work_orders` | `work_order_id` (primary key), `machine_id` (FK), optional `incident_id`, UTC `opened_at` and `closed_at`, and `summary`. A composite FK ensures a linked incident belongs to the same machine. |

Indexes cover machine/time histories, sensor metric/time lookups, equipment-to-instance lookups, and incident-to-work-order lookup. Timestamps are ISO 8601 UTC text. A SQL `NULL` represents an unrecorded optional field. An absent sensor sample has no row.

## Measurements and evidence

| Metric | Unit | Meaning |
| --- | --- | --- |
| `temperature` | °C | Simulated enclosure temperature |
| `vibration` | mm/s | Simulated vibration magnitude |
| `pressure` | kPa | Simulated pressure-channel value |
| `operating_hours` | h | Cumulative simulated usage meter |
| `quality_score` | points | Simulated inspection score on a 0–100 scale |

Each machine has 556 scheduled frames at eight-hour intervals starting January 15 at midnight UTC. Five channels per frame would yield 50,040 readings. The controlled gaps omit one temperature sample on one machine and three complete frames on another, for 50,024 stored readings.

The canonical registry is `evaluation/industrial_scenarios.json`. Its seven cases pair expected facts with machine-scoped row keys, bounded absence checks, and DocIntel artifact IDs where applicable. A registry reference with no explicit `machine_id` inherits the case's machine on machine-scoped tables. Reference windows include the start and exclude the end. The registry is test-only, is excluded from Docker builds, and is never read by the generator or the agent application. The database contains observations and source references. This phase leaves the existing runtime telemetry adapter on its standalone fixture.
