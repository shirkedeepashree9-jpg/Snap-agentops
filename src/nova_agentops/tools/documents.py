import asyncio
import re
from typing import Annotated, Literal, Protocol

import httpx
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from .contracts import Call, DocumentRole, EvidenceRecord, ToolFailure, ToolInput, ToolResult, TrustedAccess

EquipmentType = Annotated[str, Field(pattern=r"^NVM-[0-9]{3}$")]
Identifier = Annotated[str, Field(min_length=1, max_length=128)]
CLASSIFICATION = "Synthetic training data"


class DocumentSearchInput(ToolInput):
    query: str = Field(min_length=1, max_length=800)
    machine_type_id: EquipmentType
    role_filter: DocumentRole | None = None
    limit: int = Field(default=5, ge=1, le=10, strict=True)


class DocumentExcerpt(EvidenceRecord):
    document_id: Identifier
    artifact_id: Identifier
    source_id: Identifier
    machine_type_id: EquipmentType
    version: str = Field(min_length=1, max_length=15)
    page: int = Field(ge=1)
    excerpt: str = Field(min_length=1, max_length=4000)
    content_trust: Literal["untrusted"] = "untrusted"


class CatalogEntry(BaseModel):
    # DocIntel includes additional metadata. Validate the fields this adapter uses.
    model_config = ConfigDict(strict=True)
    artifact_id: Identifier
    document_id: Identifier
    machine_id: Identifier
    version: str = Field(min_length=1, max_length=15)
    status: Literal["current", "superseded", "issued"]
    classification: Identifier
    authorized_roles: list[DocumentRole] = Field(min_length=1, max_length=7)


class CatalogResponse(BaseModel):
    model_config = ConfigDict(strict=True)
    documents: list[CatalogEntry] = Field(max_length=100)
    total: int = Field(ge=0)


class Chunk(CatalogEntry):
    status: Literal["current", "superseded", "issued"] = Field(validation_alias="document_status")
    chunk_id: Identifier
    page_number: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=4000)


class SearchHit(BaseModel):
    model_config = ConfigDict(strict=True)
    source: Chunk
    score: float = Field(allow_inf_nan=False)
    rank: int = Field(ge=1)


class SearchResponse(BaseModel):
    model_config = ConfigDict(strict=True)
    hits: list[SearchHit] = Field(max_length=10)


class DocumentAdapter(Protocol):
    name: Literal["docintel_rest", "synthetic_documents"]

    async def search(
        self, request: DocumentSearchInput, roles: frozenset[DocumentRole], access: TrustedAccess
    ) -> list[DocumentExcerpt]: ...


class DocumentSearchTool:
    def __init__(self, adapter: DocumentAdapter, *, timeout_s: float = 5):
        if not 0 < timeout_s <= 30:
            raise ValueError("Document timeout must be greater than zero and at most 30 seconds")
        self.adapter = adapter
        self.timeout_s = timeout_s

    async def call(self, request: DocumentSearchInput, *, access: TrustedAccess) -> ToolResult[DocumentExcerpt]:
        call = Call()
        try:
            roles = access.document_roles
            if request.role_filter is not None:
                roles = roles.intersection((request.role_filter,))
            if request.machine_type_id not in access.equipment_types or not roles:
                raise ToolFailure("access_denied")
            async with asyncio.timeout(self.timeout_s):
                records = await self.adapter.search(request, roles, access)
        except (TimeoutError, httpx.TimeoutException):
            return ToolResult[DocumentExcerpt](status="error", adapter=self.adapter.name, error="timeout", **call.metadata())
        except httpx.RequestError:
            return ToolResult[DocumentExcerpt](status="error", adapter=self.adapter.name, error="connection_error", **call.metadata())
        except ValidationError:
            return ToolResult[DocumentExcerpt](status="error", adapter=self.adapter.name, error="malformed_response", **call.metadata())
        except ToolFailure as exc:
            return ToolResult[DocumentExcerpt](status="error", adapter=self.adapter.name, error=exc.code, **call.metadata())
        return ToolResult[DocumentExcerpt](
            status="success" if records else "empty", adapter=self.adapter.name,
            records=records[:request.limit], **call.metadata(),
        )


def visible(
    document: CatalogEntry, request: DocumentSearchInput, roles: frozenset[DocumentRole]
) -> bool:
    return (
        document.machine_id == request.machine_type_id
        and document.status in {"current", "issued"}
        and document.classification == CLASSIFICATION
        and not roles.isdisjoint(document.authorized_roles)
    )


def excerpt(chunk: Chunk, request: DocumentSearchInput) -> DocumentExcerpt:
    return DocumentExcerpt(
        document_id=chunk.document_id, artifact_id=chunk.artifact_id, source_id=chunk.chunk_id,
        machine_type_id=request.machine_type_id, version=chunk.version, page=chunk.page_number,
        excerpt=chunk.text,
    )


class DocIntelRESTAdapter:
    name: Literal["docintel_rest"] = "docintel_rest"

    def __init__(
        self, api_base: str = "http://127.0.0.1:8001/api/v1",
        *, transport: httpx.AsyncBaseTransport | None = None,
    ):
        url = TypeAdapter(AnyHttpUrl).validate_python(api_base)
        if url.username or url.password or url.query is not None or url.fragment is not None:
            raise ValueError("DocIntel API base must omit credentials, query, and fragment")
        self.base = str(url).rstrip("/") + "/"
        self.transport = transport

    async def search(
        self, request: DocumentSearchInput, roles: frozenset[DocumentRole], access: TrustedAccess
    ) -> list[DocumentExcerpt]:
        if access.docintel_token is None or not access.docintel_token.get_secret_value():
            raise ToolFailure("credentials_missing")

        async with httpx.AsyncClient(
            base_url=self.base, transport=self.transport, timeout=3.0, trust_env=False,
            follow_redirects=False, headers={
                "Authorization": f"Bearer {access.docintel_token.get_secret_value()}",
                "Accept": "application/json",
                "Accept-Encoding": "identity",
            },
        ) as client:
            payload = await self._body(client, "GET", "documents", params={"limit": 100})
            catalog = CatalogResponse.model_validate_json(payload)
            if catalog.total > 100:
                raise ToolFailure("input_limit")
            if catalog.total != len(catalog.documents):
                raise ToolFailure("malformed_response")
            candidates = [doc for doc in catalog.documents if visible(doc, request, roles)]
            if len(candidates) > 10:
                raise ToolFailure("input_limit")

            hits = []
            for doc in candidates:
                payload = await self._body(client, "POST", "search", json={
                    "query": request.query, "document_id": doc.document_id, "version": doc.version,
                    "top_k": request.limit, "strategy": "bm25",
                })
                response = SearchResponse.model_validate_json(payload)
                for hit in response.hits:
                    source = hit.source
                    if (
                        not visible(source, request, roles)
                        or (source.artifact_id, source.document_id, source.version)
                        != (doc.artifact_id, doc.document_id, doc.version)
                    ):
                        raise ToolFailure("malformed_response")
                    hits.append(hit)

        hits.sort(key=lambda hit: (hit.rank, hit.source.artifact_id, hit.source.page_number, hit.source.chunk_id))
        return [excerpt(hit.source, request) for hit in hits[:request.limit]]

    @staticmethod
    async def _body(client: httpx.AsyncClient, method: str, path: str, **kwargs) -> bytearray:
        async with client.stream(method, path, **kwargs) as response:
            if response.status_code in {401, 403}:
                raise ToolFailure("access_denied")
            if not response.is_success:
                raise ToolFailure("upstream_error")
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise ToolFailure("malformed_response")
            body = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=8192):
                body.extend(chunk)
                if len(body) > 512_000:
                    raise ToolFailure("malformed_response")
            return body


class SyntheticDocumentAdapter:
    name: Literal["synthetic_documents"] = "synthetic_documents"

    _fixtures = (
        ("NVM-101", "NOVA-LOCAL-101-NOTE", "1.0", "Maintenance Planner",
         "Fictional Nova Manufacturing note. Aurora Reach line 7 reported rising vibration after a scheduled inspection."),
        ("NVM-101", "NOVA-LOCAL-101-QUALITY", "1.0", "Quality Reviewer",
         "Fictional Nova Manufacturing quality note. The simulated Lumen Axial Sorter uses a reference coupon for review."),
        ("NVM-103", "NOVA-LOCAL-103-INCIDENT", "1.0", "Incident Reviewer",
         "Fictional Morrow Index Carousel report. The rehearsal paused before the next simulated handoff."),
    )

    async def search(
        self, request: DocumentSearchInput, roles: frozenset[DocumentRole], access: TrustedAccess
    ) -> list[DocumentExcerpt]:
        terms = set(re.findall(r"\w+", request.query.casefold()))
        matches = []
        for machine, doc, version, role, text in self._fixtures:
            overlap = len(terms.intersection(re.findall(r"\w+", f"{machine} {text}".casefold())))
            if machine == request.machine_type_id and role in roles and overlap:
                artifact = f"{doc}-v{version}"
                matches.append((overlap, DocumentExcerpt(
                    document_id=doc, version=version, artifact_id=artifact, source_id=f"{artifact}:1",
                    machine_type_id=request.machine_type_id, page=1, excerpt=text,
                )))
        matches.sort(key=lambda item: (-item[0], item[1].source_id))
        return [record for _, record in matches[:request.limit]]
