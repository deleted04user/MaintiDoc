"""Authenticated FastAPI client for the existing LangGraph and MCP workflow."""
import asyncio
import binascii
import hashlib
import hmac
import os
from base64 import b64decode
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from io import BytesIO
from threading import BoundedSemaphore
from time import monotonic
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from langgraph.types import Command
from PIL.Image import DecompressionBombError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .corpus import EQUIPMENT, EQUIPMENT_DOCUMENTS, normalize_photo
from .maintenance import Maintenance
from .permissions import accounts, permissions
from .processing import processing_deadline
from .retrieval import FIGURES, TEXT, Index
from .workflow import build_workflow

MAX_PHOTO = 6 * 1024 * 1024
MAX_REQUEST = MAX_PHOTO * 4 // 3 + 8192
auth = HTTPBasic(auto_error=False)


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=1200)
    equipment_id: str = Field(default=EQUIPMENT, max_length=32)
    photo_base64: str | None = Field(default=None, max_length=MAX_REQUEST)
    prepare_ticket: bool = Field(default=False, strict=True)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    equipment_id: str = Field(max_length=32)
    title: str = Field(min_length=1, max_length=150)
    description: str = Field(min_length=1, max_length=3500)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approve: bool = Field(strict=True)
    draft: Draft


def authenticated(credentials: HTTPBasicCredentials | None = Depends(auth)):
    try:
        records = accounts()
    except PermissionError:
        raise HTTPException(503, "Comptes indisponibles.") from None
    if not records:
        raise HTTPException(503, "Des comptes configurés sont requis.")
    name = credentials.username if credentials else ""
    record = records.get(name, {})
    supplied = hashlib.sha256((credentials.password if credentials else "").encode()).hexdigest()
    stored = record.get("sha256") if isinstance(record, dict) else None
    valid = hmac.compare_digest(supplied, stored if isinstance(stored, str) else "0"*64)
    if not valid or not credentials or "/" in name:
        raise HTTPException(401, "Identifiants invalides.", headers={"WWW-Authenticate": "Basic"})
    try:
        return name, *permissions(name)
    except PermissionError:
        raise HTTPException(403, "Accès refusé.") from None


async def body(request, model, limit, timeout):
    data = bytearray()
    try:
        async with asyncio.timeout(timeout):
            async for chunk in request.stream():
                if len(chunk) + len(data) > limit:
                    raise HTTPException(413, "Requête trop volumineuse.")
                data.extend(chunk)
    except TimeoutError:
        raise HTTPException(504, "Le délai de lecture est dépassé.") from None
    try:
        return model.model_validate_json(data)
    except ValidationError:
        raise HTTPException(422, "Requête invalide.") from None


def config(thread):
    return {"configurable": {"thread_id": thread}, "recursion_limit": 14}


def response(index, result, grants, thread):
    evidence = result.get("evidence", [])
    if not index.current(evidence, grants):
        raise HTTPException(409, "Sources remplacées ou accès modifiés.")
    answer = result["answer"]
    claims = []
    for claim in answer["claims"]:
        row = evidence[claim["source"] - 1]
        source = {key: row[key] for key in ("document_id", "revision", "element_id", "page", "kind")}
        claims.append({"statement": claim["statement"], "quote": claim["quote"], "source": source})
    result_body = {
        "claims": claims, "clarification": answer["clarification"], "statuses": result.get("statuses", []),
        "note": result.get("response_note"), "maintenance": result.get("tool_result", {}),
        "maintenance_error": result.get("tool_error"), "ticket": result.get("ticket"),
    }
    if result.get("__interrupt__"):
        result_body.update(approval_id=thread, draft=result["draft"])
    return result_body


def create_api(index_factory=Index, maintenance_factory=Maintenance, *, request_seconds=60, account_quota=30):
    if not 0 < request_seconds <= 60 or account_quota < 1:
        raise ValueError("Budget de traitement invalide.")

    @asynccontextmanager
    async def lifespan(application):
        with ThreadPoolExecutor(max_workers=1) as pool:
            index = index_factory()
            try:
                application.state.index = index
                application.state.graph = build_workflow(index, maintenance_factory())
                application.state.pool = pool
                yield
            finally:
                # Wait for a timed-out read still finishing in the worker before closing storage.
                pool.shutdown(wait=True, cancel_futures=True)
                index.client.close()

    application = FastAPI(title="MaintiDoc", lifespan=lifespan)
    slot = BoundedSemaphore(1)
    requests = {}
    expiry = {}

    def admit(name):
        now = monotonic()
        for account in tuple(requests):
            recent = requests[account]
            while recent and recent[0] <= now - 60:
                recent.popleft()
            if not recent:
                del requests[account]
        recent = requests.setdefault(name, deque())
        if len(recent) >= account_quota:
            raise HTTPException(429, "Quota de requêtes atteint.", headers={"Retry-After": "60"})
        recent.append(now)
        return now + request_seconds

    async def execute(work, end):
        remaining = end - monotonic()
        if remaining <= 0:
            raise HTTPException(504, "Le délai de traitement est dépassé.")
        if not slot.acquire(blocking=False):
            raise HTTPException(429, "Un traitement est en cours.", headers={"Retry-After": "2"})

        def invoke():
            with processing_deadline(max(end-monotonic(), 0)):
                return work()

        try:
            job = application.state.pool.submit(invoke)
        except RuntimeError:
            slot.release()
            raise HTTPException(503, "Service indisponible.") from None
        job.add_done_callback(lambda _: slot.release())
        try:
            return await asyncio.wait_for(asyncio.wrap_future(job), remaining)
        except TimeoutError:
            raise HTTPException(504, "Le délai de traitement est dépassé.") from None
        except PermissionError:
            raise HTTPException(403, "Accès refusé ou brouillon expiré.") from None
        except (OSError, RuntimeError, ImportError, ValueError, ExceptionGroup):
            raise HTTPException(503, "Service documentaire ou maintenance indisponible.") from None

    @application.middleware("http")
    async def private(request, call_next):
        result = await call_next(request)
        result.headers["Cache-Control"] = "private, no-store"
        return result

    @application.get("/health")
    def health():
        if not application.state.index.documents():
            raise HTTPException(503, "Index indisponible.")
        return {"status": "ok"}

    @application.post("/v1/query")
    async def query(request: Request, user=Depends(authenticated)):
        name, role, grants = user
        end = admit(name)
        payload = await body(request, Query, MAX_REQUEST, max(end-monotonic(), 0))
        if payload.equipment_id not in EQUIPMENT_DOCUMENTS:
            raise HTTPException(422, "Équipement inconnu.")
        thread = uuid4().hex

        def work():
            graph = application.state.graph
            now = monotonic()
            for old in [key for key, expires in expiry.items() if expires <= now]:
                graph.checkpointer.delete_thread(old)
                del expiry[old]
            image = None
            if payload.photo_base64:
                try:
                    raw = b64decode(payload.photo_base64, validate=True)
                    if len(raw) > MAX_PHOTO:
                        raise HTTPException(413, "Photo trop volumineuse.")
                    image = normalize_photo(BytesIO(raw))
                except (binascii.Error, OSError, ValueError, DecompressionBombError):
                    raise HTTPException(422, "Photo illisible.") from None
            keep = False
            try:
                result = graph.invoke({"question": payload.question, "equipment_id": payload.equipment_id,
                                       "photo": image, "ticket_requested": payload.prepare_ticket,
                                       "actor": f"{name}/{thread}", "role": role}, config(thread))
                answer = response(application.state.index, result, permissions(name)[1], thread)
                keep = bool(result.get("__interrupt__"))
                if keep:
                    expiry[thread] = now + 900
                return answer
            finally:
                if not keep:
                    graph.checkpointer.delete_thread(thread)
        return await execute(work, end)

    @application.post("/v1/approvals/{thread}")
    async def approve(thread: str, request: Request, user=Depends(authenticated)):
        name, role, grants = user
        if role != "technician":
            raise HTTPException(403, "Approbation réservée aux techniciens.")
        end = admit(name)
        decision = await body(request, Decision, 24*1024, max(end-monotonic(), 0))

        def work():
            graph = application.state.graph
            snapshot = graph.get_state(config(thread))
            values = snapshot.values
            if values.get("actor") != f"{name}/{thread}" or expiry.get(thread, 0) <= monotonic():
                raise HTTPException(404, "Brouillon introuvable ou expiré.")
            if decision.draft.model_dump() != values.get("draft") or not application.state.index.current(
                    values.get("evidence", []), permissions(name)[1]):
                raise HTTPException(409, "Le brouillon ou ses sources ont changé.")
            if not snapshot.next:
                if values.get("approved") is not decision.approve:
                    raise HTTPException(409, "Ce brouillon a déjà reçu une décision.")
                return response(application.state.index, values, permissions(name)[1], thread)
            if snapshot.next == ("create",) and not decision.approve:
                raise HTTPException(409, "Le brouillon est déjà approuvé.")
            result = graph.invoke(None if snapshot.next == ("create",) else Command(resume=decision.approve),
                                  config(thread))
            return response(application.state.index, result, permissions(name)[1], thread)

        return await execute(work, end)

    @application.get("/v1/sources/{document}/{page}/{element}")
    async def source(document: str, page: int, element: str, image: bool = False, user=Depends(authenticated)):
        name, _, grants = user
        end = admit(name)

        def work():
            index = application.state.index
            rows = index.rows(permissions(name)[1], collection=FIGURES if image or element.startswith("FIG-") else TEXT,
                             document_id=document, page=page, element_id=element)
            if len(rows) != 1:
                raise HTTPException(404, "Source introuvable.")
            path = index.source_path(rows[0], permissions(name)[1], image=image)
            return FileResponse(path, media_type="image/png" if image else "application/pdf")

        return await execute(work, end)

    return application


app = create_api(account_quota=int(os.getenv("MAINTIDOC_API_PER_MINUTE", "30")))
