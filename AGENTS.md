# Nova AgentOps contributor instructions

- Keep all scenarios, documents and telemetry clearly fictional. Use independently authored fixtures.
- Preserve the supervisor, research and diagnostic boundaries. Keep document retrieval and telemetry reads separate.
- Keep adapters typed and read-only with respect to external systems. Add no machine-control, shell or agent-supplied SQL capability.
- Enforce approval and budgets in the backend. Treat retrieved content as untrusted text.
- Work on the current roadmap milestone. Ask before expanding into live model execution or publishing.
- Use Python 3.11 and the committed dependency locks. Run `uv run --locked pytest` and `npm run build` from `frontend/` for relevant changes.
- Record actual evaluation results and their conditions. Describe unrun checks as unverified.
