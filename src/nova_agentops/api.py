import asyncio
import time
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from .adapters import DocumentTool, SyntheticTelemetry, TelemetryTool, document_tool
from .models import Approval, Investigation, Settings, Start
from .store import Store, record
from .workflow import Workflow


def create_app(
    settings: Settings | None = None,
    documents: DocumentTool | None = None,
    telemetry: TelemetryTool | None = None,
) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = await asyncio.to_thread(Store, config.db_path)
        app.state.workflow = Workflow(
            config,
            documents if documents is not None else document_tool(config),
            telemetry if telemetry is not None else SyntheticTelemetry(),
        )
        yield

    app = FastAPI(title="Nova AgentOps", version="0.1.0", lifespan=lifespan)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    async def require_json(request: Request) -> None:
        media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            raise HTTPException(415, "Content-Type must be application/json")

    async def load(store: Store, run_id: UUID) -> Investigation:
        run = await asyncio.to_thread(store.get, str(run_id))
        if run is None:
            raise HTTPException(404, "Investigation not found")
        return run

    def begin_stage(run: Investigation) -> None:
        remaining_ms = config.time_limit_ms - run.usage.elapsed_ms
        run.deadline = time.time() + max(0, remaining_ms) / 1000

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(
        "/api/investigations",
        response_model=Investigation,
        status_code=201,
        dependencies=[Depends(require_json)],
    )
    async def start(body: Start, request: Request) -> Investigation:
        store: Store = request.app.state.store
        run = Investigation(id=str(uuid4()), scenario=body.scenario)
        begin_stage(run)
        record(run, "supervisor.started")
        await asyncio.to_thread(store.insert, run)
        await request.app.state.workflow.execute(run)
        if await asyncio.to_thread(store.update, run, "researching"):
            return run
        return await load(store, UUID(run.id))

    @app.get("/api/investigations/{run_id}", response_model=Investigation)
    async def get(run_id: UUID, request: Request) -> Investigation:
        return await load(request.app.state.store, run_id)

    @app.post(
        "/api/investigations/{run_id}/approval",
        response_model=Investigation,
        dependencies=[Depends(require_json)],
    )
    async def approve(run_id: UUID, body: Approval, request: Request) -> Investigation:
        store: Store = request.app.state.store
        run = await load(store, run_id)
        if run.status != "awaiting_approval":
            raise HTTPException(409, "Investigation is not awaiting approval")
        run.approved = body.approved
        run.status = "diagnosing" if body.approved else "rejected"
        record(run, "human.approved" if body.approved else "human.rejected")
        if body.approved:
            begin_stage(run)
        if not await asyncio.to_thread(store.update, run, "awaiting_approval"):
            raise HTTPException(409, "Approval already recorded")
        if body.approved:
            await request.app.state.workflow.execute(run)
            if not await asyncio.to_thread(store.update, run, "diagnosing"):
                return await load(store, run_id)
        return run

    return app


app = create_app()
