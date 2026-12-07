# Architecture decisions

| Decision | Rationale | Tradeoff |
| --- | --- | --- |
| Deterministic LangGraph nodes for the first milestone | Verifies orchestration and policy independently of model availability. | The fixture finding uses a threshold and provides no model reasoning. |
| SQLite stage snapshots with conditional updates | Provides local persistence and single-winner approval with a small operational footprint. | A crash can discard in-flight counters and events. |
| Independent document search and telemetry interfaces | Preserves capability boundaries and makes workflow evaluation independent of DocIntel. | Integration may require mapping the real DocIntel contract. |
| Approval between graph invocations | Human wait consumes no agent execution budget and approval survives process restart. | The HTTP request waits for the bounded active stage. |
| UTF-8 proxy and abstract cost units | Keeps policy evaluation reproducible without a model or billing account. | Real token accounting will need a separate model-runtime integration. |
