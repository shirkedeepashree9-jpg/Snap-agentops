from typing import Protocol

import httpx
from pydantic import AnyHttpUrl, TypeAdapter

from .models import Document, SearchResponse, Settings, Telemetry

QUERY = "Fictional Nova Manufacturing line 7 vibration incident"


class DocumentTool(Protocol):
    async def search(self, query: str) -> list[Document]: ...


class TelemetryTool(Protocol):
    async def read(self, scenario: str) -> Telemetry: ...


class SyntheticDocuments:
    async def search(self, query: str) -> list[Document]:
        return [
            Document(
                id="nova-fictional-note-01",
                text="Synthetic maintenance note. Fictional line 7 recorded rising vibration after a scheduled inspection.",
            ),
            Document(
                id="nova-fictional-runbook-01",
                text="Synthetic review guide. Flag unusual vibration for a qualified reviewer to assess offline.",
            ),
        ]


class SyntheticTelemetry:
    async def read(self, scenario: str) -> Telemetry:
        return Telemetry(source="synthetic", sensor="fictional-line-7", vibration_mm_s=7.2)


class DocIntelREST:
    def __init__(self, base_url: str, path: str):
        base = TypeAdapter(AnyHttpUrl).validate_python(base_url)
        if base.username or base.password or base.query or base.fragment:
            raise ValueError("DocIntel URL must omit credentials, query and fragment")
        if not path.startswith("/") or path.startswith("//") or any(c in path for c in "?#\\"):
            raise ValueError("DocIntel path must be a relative endpoint beginning with /")
        self.url = str(base).rstrip("/") + path

    async def search(self, query: str) -> list[Document]:
        async with httpx.AsyncClient(timeout=2, follow_redirects=False, trust_env=False) as client:
            async with client.stream("POST", self.url, json={"query": query}) as response:
                response.raise_for_status()
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=4096):
                    body.extend(chunk)
                    if len(body) > 32768:
                        raise ValueError("DocIntel response exceeds 32 KiB")
        return SearchResponse.model_validate_json(body).documents


def document_tool(settings: Settings) -> DocumentTool:
    if settings.document_backend == "docintel":
        return DocIntelREST(settings.docintel_url, settings.docintel_path)
    return SyntheticDocuments()
