import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel, Field

from assistant.embedding import Embedder
from assistant.search import search
from assistant.settings import Settings, SignInSettings
from assistant.signin import NotSignedIn, Person, ProviderDown, SignIn

log = logging.getLogger("assistant")


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    limit: int = Field(default=5, ge=1, le=20)


class PassageOut(BaseModel):
    document_id: str
    title: str
    url: str
    heading: str
    body: str


class Answer(BaseModel):
    # False: probably no document answers the question, and these are only the nearest.
    confident: bool
    passages: list[PassageOut]


def create_app(settings: Settings, sign_in_settings: SignInSettings) -> FastAPI:
    embedder = Embedder(settings.model_dir)
    sign_in = SignIn(sign_in_settings)
    pool = ConnectionPool(settings.database_url, min_size=1, max_size=5, timeout=3, open=False)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        pool.open()
        yield
        pool.close()

    app = FastAPI(title="Support assistant", lifespan=lifespan, docs_url=None, redoc_url=None)

    def person(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
    ) -> Person:
        try:
            if credentials:
                return sign_in.person(credentials.credentials)
        except NotSignedIn:
            pass
        except ProviderDown as error:
            log.error("identity provider does not answer")
            raise HTTPException(503, "Sign-in cannot be checked right now.") from error
        raise HTTPException(401, "Please sign in.", {"WWW-Authenticate": "Bearer"})

    @app.middleware("http")
    async def log_request(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # Questions are never logged, because they can hold customer details.
        request_id, started = uuid.uuid4().hex, time.monotonic()
        response = None
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            fields = {
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code if response else 500,
                "duration_ms": round((time.monotonic() - started) * 1000),
            }
            if fields["path"] != "/healthz":
                log.info("request", extra={"fields": fields})

    @app.exception_handler(psycopg.OperationalError)
    @app.exception_handler(PoolTimeout)
    def database_down(_: Request, error: Exception) -> JSONResponse:
        log.error("database does not answer", extra={"fields": {"error": str(error)}})
        return JSONResponse({"detail": "Search is not available right now."}, 503)

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def ready() -> dict[str, str]:
        with pool.connection() as connection:
            connection.execute("SELECT 1")
        return {"status": "ok"}

    # POST, so that the question is not in an address that a proxy might log.
    @app.post("/search")
    def run_search(question: Question, who: Annotated[Person, Depends(person)]) -> Answer:
        with pool.connection() as connection:
            found = search(connection, embedder, question.question, who.groups, question.limit)
        return Answer(confident=found.confident, passages=[PassageOut(**vars(passage)) for passage in found.passages])

    return app
