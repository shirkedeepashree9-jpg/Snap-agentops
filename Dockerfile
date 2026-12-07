FROM ghcr.io/astral-sh/uv:0.13.12 AS uv
FROM python:3.11-slim
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY src ./src
ENV PYTHONPATH=/app/src NOVA_DB_PATH=/app/data/agentops.sqlite3
RUN groupadd --system nova && useradd --system --gid nova nova && mkdir data && chown nova:nova data
USER nova
CMD ["/app/.venv/bin/uvicorn", "nova_agentops.api:app", "--host", "0.0.0.0"]
