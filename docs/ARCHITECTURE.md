# Architecture

```mermaid
flowchart LR
    UI[React dashboard] --> API[FastAPI]
    API <--> DB[(SQLite)]
    API --> S[Supervisor]
    S --> R[Research agent]
    R --> D[DocumentTool]
    D --> Local[Synthetic documents]
    D --> REST[Nova DocIntel REST]
    R --> Gate[Persisted approval gate]
    Gate --> UI
    S -->|Recorded approval| G[Diagnostic agent]
    G --> T[TelemetryTool]
    T --> Fixture[Synthetic telemetry]
```

FastAPI invokes LangGraph for bounded stages. The supervisor validates the scenario and routes by persisted status and approval. Research fetches evidence using a fixed query. Diagnosis uses a deterministic threshold over a typed synthetic telemetry sample. Retrieved document text is rendered as evidence and has no path into routing or executable operations.

SQLite stores each investigation as a validated JSON snapshot with a status column. A conditional status update claims the approval so concurrent decisions cannot both run diagnosis. The snapshot is committed at stage boundaries. A process crash can lose in-flight events and counters. The stored stage deadline lets a later read settle an abandoned run as failed. Starting a new investigation provides a clean recovery path.

The document adapter validates and bounds response bytes and schema. Its endpoint comes from operator configuration. The telemetry interface currently has one implementation with a fictional fixture. Tenacity retries eligible HTTP transport errors and selected transient statuses. The graph shares the run's usage counters across stages through the persisted snapshot.

Ollama is the planned local inference boundary for a later phase. Future model output will need schema validation and a fixed tool-policy boundary before it can enter the graph.
