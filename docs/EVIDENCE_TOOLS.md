# Standalone evidence tools

Both tools consume validated Pydantic inputs. They return a result envelope with `success`, `empty` or `error`, an adapter name, a unique call UUID, elapsed milliseconds, records, and a stable error code when applicable. Invalid tool arguments fail Pydantic validation before execution.

Build the dataset first if `data/industrial.sqlite3` is absent, then run the demonstration from the project root.

```sh
.venv/bin/python scripts/seed_industrial.py
PYTHONPATH=src .venv/bin/python scripts/demo_evidence_tools.py
.venv/bin/python -m pytest
```

All industrial data is fictional. These tools provide evidence for evaluation and demonstration. Their measurements and statistical flags carry no authority to operate or diagnose real equipment.

## Trusted application context

An application must construct `TrustedAccess` after authenticating the caller and resolving server-owned grants. Pass it as the separate keyword argument to `call`. The Pydantic tool inputs do not accept grants, credentials, or database paths. The local demo constructs one explicitly limited identity. Future application integrations should keep that context outside any model-visible tool arguments.

Document grants authorize equipment **types** and corpus roles. The requested role can only narrow the caller's authorized roles. Operational access requires an exact `(plant_id, machine_id)` grant. SQLite queries also scope the machine by both identifiers.

## DocumentSearchTool

Inputs include a query, an equipment type such as `NVM-101`, an optional corpus role filter, and a result limit of 1–10. Outputs include the document ID, versioned artifact ID, chunk/source ID, machine type, version, physical page, and excerpt. Excerpts always carry `content_trust: untrusted`.

`SyntheticDocumentAdapter` performs deterministic token matching on a small local fictional corpus. `DocIntelRESTAdapter` accepts a configurable versioned API base, such as `http://127.0.0.1:8001/api/v1`. Its credential must come from the trusted application context. The caller's DocIntel token scopes the catalog on the DocIntel side. The adapter then applies the machine, role, classification and status filters and searches eligible document revisions with BM25. It validates each hit against the selected revision. Results are ordered by within-document rank with stable source tie-breakers.

The REST adapter bounds the catalog at 100 visible entries, searches at most 10 eligible revisions, limits each response to 512,000 bytes, and applies a five-second whole-call timeout by default. It returns controlled errors for missing credentials, authorization failures, connection errors, timeouts, upstream errors, invalid payloads, and catalog limits. It uses no redirects and never returns raw upstream errors. With an already running trusted DocIntel service, supply a locally issued limited credential via `NOVA_DOCINTEL_TOKEN` and pass `--docintel-api-base` to the demo. The integration tests exercise the versioned HTTP contract using a simulated upstream.

## OperationalDataTool

The operator selects the database path when creating the tool. A SQLite URI opens it read-only and the connection also enables query-only mode. The tool uses fixed, parameterized SQL, a one-second default deadline, a SQLite progress handler to interrupt expired queries, and a caller-selected result cap up to 50. Time windows use explicit timezone offsets, whole-second precision and half-open UTC bounds. The maximum window is 200 days.

| Query | Records and provenance |
| --- | --- |
| `machine_details` | Plant and equipment metadata, keyed by machine instance. The static catalog has no stored observation timestamp. |
| `maintenance_history` | Logs with source IDs, UTC times, outcome, inspection note and optional DocIntel artifact ID. |
| `incident_history` | Incident IDs, UTC report times, fault codes, observations, dispositions and optional DocIntel artifact IDs. |
| `sensor_summary` | SQL count, minimum, maximum and mean for one metric, with first and last sample times. The source ID identifies the machine, requested window and metric. |
| `anomaly_detection` | Up to 1,000 observed samples form a window-local baseline for one metric. Python computes the population mean and standard deviation. Windows with fewer than eight samples or zero spread yield no flagged samples. The tool returns samples with absolute z-score of at least 3, including exact observation keys and timestamps. |

Missing samples are excluded from calculations. An empty anomaly result means the tool returned no flags under this rule. The tools do not load the evaluation registry. This feature adds standalone interfaces and leaves the existing scaffold's agent wiring as-is.
