# Project specification

Project 2 of six demonstrates a local, human-supervised investigation workflow for fictional Nova Manufacturing. The initial scenario is a vibration anomaly on fictional line 7.

| Capability | Initial acceptance criterion |
| --- | --- |
| Agent coordination | A supervisor selects one research or diagnostic stage per graph invocation. |
| External tool interfaces | Document search and telemetry read have independent typed contracts. |
| Persistence | Research evidence, approval, terminal state and stage-level traces survive process restart. |
| Human review | The diagnostic agent can read telemetry only after a recorded positive decision. Rejection closes the run. |
| Guardrails | Only the fixed synthetic scenario is accepted. Tools expose a fixed read-only capability set. |
| Retries and recovery | An eligible transport failure permits one retry. An abandoned active stage becomes failed when read after its deadline. |
| Evaluation | Tests assert approval ordering, terminal behavior, failure handling and budget enforcement on synthetic cases. |
| Observability | The dashboard displays stage events, failure codes and per-run usage. |
| Local operation | The standalone fixture path requires zero paid API expenditure. |

## Budget semantics

- **Token proxy** counts UTF-8 bytes for each attempted tool input, serialized evidence considered for retention and the diagnostic finding. Actual model tokens will require a tokenizer and/or runtime accounting when Ollama is integrated.
- **Tool calls** count every attempted adapter invocation, including retries.
- **Simulated cost** uses one abstract unit per attempt. It has no currency conversion.
- **Execution time** limits active graph execution across both stages, including retry waits. Human approval wait is excluded. The wall-clock deadline is persisted and the dashboard reports rounded monotonic graph time for settled stages. This is a cooperative timeout, so cancellation and request finalization can add overhead.

Evaluation in this phase measures behavioral assertions. Diagnostic accuracy, retrieval quality and performance benchmarks are future work.
