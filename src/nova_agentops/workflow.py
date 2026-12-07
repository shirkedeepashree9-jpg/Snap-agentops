import asyncio
import math
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar, TypedDict

import httpx
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_fixed

from .adapters import QUERY, DocumentTool, TelemetryTool
from .models import Investigation, Settings
from .store import record

T = TypeVar("T")


class GuardrailError(Exception):
    pass


class AgentState(TypedDict):
    run: Investigation


def transient(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in {429, 502, 503, 504}
    return isinstance(exc, (httpx.TimeoutException, httpx.NetworkError))


class Workflow:
    def __init__(self, settings: Settings, documents: DocumentTool, telemetry: TelemetryTool):
        self.settings = settings
        self.documents = documents
        self.telemetry = telemetry
        graph = StateGraph(AgentState)
        graph.add_node("supervisor", self.supervisor)
        graph.add_node("research", self.research)
        graph.add_node("diagnostic", self.diagnostic)
        graph.add_edge(START, "supervisor")
        graph.add_conditional_edges(
            "supervisor",
            self.route,
            {"research": "research", "diagnostic": "diagnostic"},
        )
        graph.add_edge("research", END)
        graph.add_edge("diagnostic", END)
        self.graph = graph.compile()

    async def supervisor(self, state: AgentState) -> AgentState:
        run = state["run"]
        record(run, "supervisor.guardrails_checked")
        if run.scenario != "nova-demo-01":
            raise GuardrailError("scenario_denied")
        if run.status == "researching" and run.approved is None:
            return state
        if run.status == "diagnosing" and run.approved is True:
            return state
        raise GuardrailError("transition_denied")

    @staticmethod
    def route(state: AgentState) -> str:
        return "research" if state["run"].status == "researching" else "diagnostic"

    def charge_text(self, run: Investigation, value: str) -> None:
        units = len(value.encode("utf-8"))
        if run.usage.token_units + units > self.settings.token_limit:
            raise GuardrailError("token_budget")
        run.usage.token_units += units

    async def invoke_tool(
        self, run: Investigation, name: str, argument: str, call: Callable[[], Awaitable[T]]
    ) -> T:
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(2),
            wait=wait_fixed(0.05),
            retry=retry_if_exception(transient),
            reraise=True,
        ):
            with attempt:
                if run.usage.tool_calls >= self.settings.tool_limit:
                    raise GuardrailError("tool_budget")
                if run.usage.simulated_cost_units >= self.settings.cost_limit:
                    raise GuardrailError("cost_budget")
                self.charge_text(run, argument)
                run.usage.tool_calls += 1
                run.usage.simulated_cost_units += 1
                record(run, f"{name}.attempt")
                return await call()
        raise RuntimeError("Tool invocation did not produce an outcome")

    async def research(self, state: AgentState) -> AgentState:
        run = state["run"]
        documents = await self.invoke_tool(run, "research.documents", QUERY, lambda: self.documents.search(QUERY))
        for document in documents:
            self.charge_text(run, document.model_dump_json())
        run.documents = documents
        record(run, "research.awaiting_approval")
        return state

    async def diagnostic(self, state: AgentState) -> AgentState:
        run = state["run"]
        telemetry = await self.invoke_tool(
            run, "diagnostic.telemetry", run.scenario, lambda: self.telemetry.read(run.scenario)
        )
        self.charge_text(run, telemetry.model_dump_json())
        finding = (
            "Synthetic vibration exceeds the fictional 6.0 mm/s review threshold. Cause undetermined."
            if telemetry.vibration_mm_s > 6.0
            else "Synthetic vibration is within the fictional review threshold. Cause undetermined."
        )
        self.charge_text(run, finding)
        run.telemetry = telemetry
        run.finding = finding
        record(run, "diagnostic.finding_recorded")
        return state

    async def execute(self, run: Investigation) -> None:
        started = time.monotonic()
        remaining = (run.deadline or time.time()) - time.time()
        stage = run.status
        try:
            if remaining <= 0:
                raise TimeoutError
            with tracing_context(enabled=False):
                async with asyncio.timeout(remaining):
                    await self.graph.ainvoke({"run": run})
        except TimeoutError:
            run.failure = "execution_deadline"
        except GuardrailError as exc:
            run.failure = str(exc)
        except Exception as exc:
            record(run, f"supervisor.error.{type(exc).__name__}")
            run.failure = "stage_failed"
        finally:
            run.usage.elapsed_ms += math.ceil((time.monotonic() - started) * 1000)
        if time.time() >= (run.deadline or 0):
            run.failure = "execution_deadline"
        run.deadline = None
        if run.failure:
            run.status = "failed"
            record(run, "supervisor.failed")
        else:
            run.status = "awaiting_approval" if stage == "researching" else "completed"
