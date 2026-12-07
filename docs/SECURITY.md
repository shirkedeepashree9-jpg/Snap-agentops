# Security

Run the scaffold as a single-user workspace on loopback. The approval is a local decision with an audit timestamp. The API relies on the local deployment boundary and has no user authentication or reviewer identity. Keep it off shared and public networks. The API checks allowed hosts and requires JSON for state-changing requests.

Agents have no machinery, shell, arbitrary HTTP, file or SQL tool. The tool registry is fixed in source. The document adapter issues a fixed search request to an operator-configured endpoint with redirects disabled, a timeout and bounded response validation. Set that endpoint to a trusted DocIntel service containing only synthetic documents. An operator with configuration access can change where requests go.

Retrieved text is untrusted. It is rendered as text and has no authority over the graph. The backend persists evidence and investigator decisions in a local SQLite database. Restrict filesystem access to the database and its sidecar files. Per-run budgets limit the graph and do not provide service-wide rate limiting.

Remote tracing is disabled for graph execution. The timeline and usage counters are recorded locally at stage boundaries. A hard process failure can discard telemetry for the active stage.
