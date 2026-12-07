-- Fictional Nova Manufacturing simulation. Never use as real operating guidance.
PRAGMA application_id = 1313818177;
PRAGMA user_version = 1;

CREATE TABLE dataset_metadata (
    key TEXT PRIMARY KEY NOT NULL,
    value TEXT NOT NULL
) STRICT;

CREATE TABLE plants (
    plant_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL UNIQUE
) STRICT;

CREATE TABLE equipment_types (
    type_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL UNIQUE,
    reference_bay TEXT NOT NULL,
    purpose TEXT NOT NULL
) STRICT;

CREATE TABLE equipment_specifications (
    type_id TEXT NOT NULL REFERENCES equipment_types,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (type_id, name)
) STRICT;

CREATE TABLE maintenance_revisions (
    version TEXT PRIMARY KEY NOT NULL,
    effective_date TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('current', 'superseded'))
) STRICT;

CREATE TABLE maintenance_intervals (
    type_id TEXT NOT NULL REFERENCES equipment_types,
    version TEXT NOT NULL REFERENCES maintenance_revisions,
    simulated_hours INTEGER NOT NULL CHECK (simulated_hours > 0),
    PRIMARY KEY (type_id, version)
) STRICT;

CREATE TABLE fault_codes (
    fault_code TEXT PRIMARY KEY NOT NULL,
    type_id TEXT NOT NULL REFERENCES equipment_types,
    message TEXT NOT NULL
) STRICT;

CREATE TABLE machine_instances (
    machine_id TEXT PRIMARY KEY NOT NULL,
    plant_id TEXT NOT NULL REFERENCES plants,
    type_id TEXT NOT NULL REFERENCES equipment_types,
    line_number INTEGER NOT NULL CHECK (line_number > 0),
    UNIQUE (plant_id, type_id),
    UNIQUE (plant_id, line_number)
) STRICT;

CREATE TABLE measurement_types (
    metric TEXT PRIMARY KEY NOT NULL,
    unit TEXT NOT NULL,
    description TEXT NOT NULL
) STRICT;

CREATE TABLE sensor_readings (
    machine_id TEXT NOT NULL REFERENCES machine_instances,
    observed_at TEXT NOT NULL,
    metric TEXT NOT NULL REFERENCES measurement_types,
    value REAL NOT NULL CHECK (value >= 0),
    PRIMARY KEY (machine_id, observed_at, metric)
) STRICT;

CREATE TABLE maintenance_logs (
    log_id TEXT PRIMARY KEY NOT NULL,
    machine_id TEXT NOT NULL REFERENCES machine_instances,
    logged_at TEXT NOT NULL,
    activity TEXT NOT NULL,
    outcome TEXT,
    inspection_note TEXT,
    source_artifact_id TEXT
) STRICT;

CREATE TABLE incident_records (
    incident_id TEXT PRIMARY KEY NOT NULL,
    machine_id TEXT NOT NULL REFERENCES machine_instances,
    reported_at TEXT NOT NULL,
    fault_code TEXT REFERENCES fault_codes,
    observation TEXT NOT NULL,
    disposition TEXT,
    source_artifact_id TEXT,
    UNIQUE (incident_id, machine_id)
) STRICT;

CREATE TABLE historical_work_orders (
    work_order_id TEXT PRIMARY KEY NOT NULL,
    machine_id TEXT NOT NULL REFERENCES machine_instances,
    incident_id TEXT,
    opened_at TEXT NOT NULL,
    closed_at TEXT NOT NULL CHECK (closed_at >= opened_at),
    summary TEXT NOT NULL,
    FOREIGN KEY (incident_id, machine_id) REFERENCES incident_records (incident_id, machine_id)
) STRICT;

CREATE INDEX machine_instances_type_idx ON machine_instances (type_id);
CREATE INDEX sensor_readings_metric_time_idx ON sensor_readings (metric, observed_at);
CREATE INDEX maintenance_logs_machine_time_idx ON maintenance_logs (machine_id, logged_at);
CREATE INDEX incident_records_machine_time_idx ON incident_records (machine_id, reported_at);
CREATE INDEX historical_work_orders_machine_time_idx ON historical_work_orders (machine_id, opened_at);
CREATE INDEX historical_work_orders_incident_idx ON historical_work_orders (incident_id, machine_id);
