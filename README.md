# Nova AgentOps

Nova AgentOps is Project 2 in a six-project AI engineering portfolio. It investigates a fictional vibration incident at Nova Manufacturing. The initial scaffold uses a deterministic LangGraph workflow and can run locally without paid services, commercial data or a model download.

A supervisor routes the research agent to document retrieval. The run pauses in SQLite until a reviewer approves or rejects the diagnosis. On approval, the diagnostic agent reads synthetic telemetry and reports whether it crosses a fictional threshold. The dashboard shows evidence, approval controls, timeline events and measured usage counters.

## Run locally

Use Python 3.11, uv, and Node.js 22.12 or newer within the 22.x series. The first dependency install requires registry access.

```sh
cp .env.example .env
uv sync --locked
uv run --locked uvicorn --app-dir src nova_agentops.api:app --host 127.0.0.1 --port 8000
```

In a second terminal:

```sh
cd frontend
npm ci
npm run dev
```

Open [the dashboard](http://127.0.0.1:5173), start an investigation, review the documents and choose an approval decision. SQLite defaults to `data/agentops.sqlite3`. The API exposes [OpenAPI documentation](http://127.0.0.1:8000/docs).

## Run with Docker

```sh
docker compose up --build
```

Open [the container dashboard](http://127.0.0.1:8080). Compose uses the synthetic adapter with a named SQLite volume and publishes the dashboard on loopback. The API stays on the Compose network.

## Connect Nova DocIntel

Project 1, Nova DocIntel, is a local document RAG system. For the native launch, use `NOVA_DOCUMENT_BACKEND=docintel` and set `NOVA_DOCINTEL_URL` and `NOVA_DOCINTEL_PATH` for a trusted local instance serving synthetic data. This scaffold sends an HTTP POST with `{"query":"..."}` and expects `{"documents":[{"id":"...","text":"..."}]}`. If the actual DocIntel API differs, map the request and response at the integration boundary. The live contract remains unverified. Leave the backend set to `synthetic` for independent evaluation.

## Checks

```sh
uv run --locked pytest
cd frontend
npm ci
npm run build
```

The pytest suite evaluates workflow behavior with synthetic fixtures and mocked HTTP. Token units are a UTF-8 byte proxy over defined tool inputs and retained output. Simulated cost is one unit per attempted tool call. See [the project specification](docs/PROJECT_SPEC.md) for what the counters cover and [the roadmap](docs/ROADMAP.md) for the planned Ollama integration and model evaluation.

## Generate the industrial dataset

With Python 3.11 available, run `.venv/bin/python scripts/seed_industrial.py` from the repository root. This creates a separate fictional SQLite dataset with Nova DocIntel equipment types, plant-qualified machine instances, and controlled investigation evidence. See the [data dictionary](docs/DATA_DICTIONARY.md) for reproduction commands, provenance, fields, and the evaluation boundary.

## Call the standalone evidence tools

The [evidence tool guide](docs/EVIDENCE_TOOLS.md) covers synthetic and DocIntel document search, read-only SQLite queries, trusted caller grants, and the demonstration command.
