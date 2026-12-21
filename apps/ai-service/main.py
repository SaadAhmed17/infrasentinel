import hmac
import logging
import os
from contextlib import asynccontextmanager
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from assistant import pipeline
from assistant.db import DatabaseUnavailable, close_all, refuse_owner_role
from data_pipeline import load_recent_metrics_for_org
from inference import score_server
from rag import index_single_incident, query_incidents, reindex_organization

load_dotenv(dotenv_path=os.path.join(
    os.path.dirname(os.path.abspath(__file__)), ".env"))

# On a cloud database the service runs only as the restricted role (D33): an owner URL in
# DATABASE_URL or RAG_DATABASE_URL stops it here, before it serves a request.
refuse_owner_role(os.environ)

# Which assistant answers /rag/query: v1 (default, rag.query_incidents) or v2 (assistant/pipeline.py).
# Any other value stops the service here instead of silently answering with the wrong one.
ASSISTANT_PIPELINE = pipeline.pipeline_setting(os.getenv("ASSISTANT_PIPELINE"))
if ASSISTANT_PIPELINE == "v2":
    pipeline.default_timezone()  # an unknown ASSISTANT_TIMEZONE also stops it at start-up

def _show_assistant_log() -> None:
    """The assistant's one-line-per-question log (rag.log_question) at INFO, on the console."""
    log = logging.getLogger("infrasentinel.assistant")
    log.setLevel(logging.INFO)
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        log.addHandler(handler)


_show_assistant_log()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    close_all()  # the assistant's pooled database connections


app = FastAPI(title="InfraSentinel AI Service", lifespan=lifespan)


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(_request: Request, err: DatabaseUnavailable):
    """The assistant's database is unreachable or busy: a clear 503 instead of a 500 with a trace."""
    return JSONResponse(status_code=503, content={"detail": f"The assistant's database is unavailable: {err}"})

# Paths that stay reachable without the shared secret (liveness checks).
PUBLIC_PATHS = {"/health"}


@app.middleware("http")
async def require_shared_secret(request: Request, call_next):
    """Only the InfraSentinel API may call this service: every request except
    /health must carry AI_SERVICE_SHARED_SECRET in the x-internal-secret header
    (same names as on the main branch)."""
    if request.url.path in PUBLIC_PATHS:
        return await call_next(request)

    expected = os.getenv("AI_SERVICE_SHARED_SECRET")
    if not expected:
        # Fail closed: an unconfigured service must not be open to everyone.
        return JSONResponse(status_code=503, content={
            "detail": "AI_SERVICE_SHARED_SECRET is not configured on the AI service"})

    provided = request.headers.get("x-internal-secret", "")
    if not hmac.compare_digest(provided.encode(), expected.encode()):
        return JSONResponse(status_code=401, content={"detail": "Unauthorized"})

    return await call_next(request)


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "ai-service"}


@app.get("/anomaly-score/{server_id}")
def anomaly_score(server_id: str, organizationId: str | None = None):
    """The LSTM score of one server. The API sends the organization from the server record it
    loaded; metrics are read only within it (D33). Without one the request is refused: there is
    no unscoped read."""
    if not organizationId:
        return JSONResponse(status_code=400, content={
            "detail": "organizationId is required: metrics are read only for one organization"})
    return score_server(server_id, loader=lambda sid, limit: load_recent_metrics_for_org(organizationId, sid, limit))


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class RagQueryRequest(BaseModel):
    organizationId: str
    question: str
    # R5: the conversation's recent turns and the previous answer's scope, sent by the API for a
    # follow-up. Context only: the v2 assistant searches the database again; v1 ignores them.
    history: list[HistoryMessage] = Field(default_factory=list, max_length=12)
    previousScope: dict | None = None
    # R6: the asker's browser timezone (an IANA name, checked by the API). The v2 assistant reads
    # periods such as "today" in it; missing or unknown, it uses ASSISTANT_TIMEZONE. v1 ignores it.
    timezone: str | None = Field(default=None, max_length=64)


class RagReindexRequest(BaseModel):
    organizationId: str


class RagIndexIncidentRequest(BaseModel):
    incidentId: str
    organizationId: str


@app.post("/rag/reindex")
def rag_reindex(req: RagReindexRequest):
    return reindex_organization(req.organizationId)


@app.post("/rag/query")
def rag_query(req: RagQueryRequest):
    if ASSISTANT_PIPELINE == "v2":
        return pipeline.answer_live(req.organizationId, req.question,
                                    history=[m.model_dump() for m in req.history], previous=req.previousScope,
                                    tz_name=req.timezone)
    return query_incidents(req.organizationId, req.question)


@app.post("/rag/index-incident")
def rag_index_incident(req: RagIndexIncidentRequest):
    return index_single_incident(req.incidentId, req.organizationId)
