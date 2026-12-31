import hmac
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from assistant import metrics, review, tickets
from assistant.embedding import Embedder
from assistant.search import search
from assistant.settings import ReviewSettings, Settings, SignInSettings
from assistant.signin import NotSignedIn, Person, ProviderDown, SignIn

log = logging.getLogger("assistant")


class TicketCreated(BaseModel):
    """All that we take from the webhook. The ticket itself is fetched from the helpdesk."""

    ticket_id: int = Field(gt=0, lt=2**63)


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


def create_app(settings: Settings, sign_in_settings: SignInSettings, review_settings: ReviewSettings) -> FastAPI:
    embedder = Embedder(settings.model_dir)
    sign_in = SignIn(sign_in_settings)
    pool = ConnectionPool(settings.database_url, min_size=1, max_size=5, timeout=3, open=False)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        pool.open()
        yield
        pool.close()

    app = FastAPI(title="Support assistant", lifespan=lifespan, docs_url=None, redoc_url=None)

    app.add_middleware(
        SessionMiddleware,
        secret_key=review_settings.session_key.get_secret_value(),
        session_cookie="session",
        max_age=review.HOURS_SIGNED_IN * 3600,
        https_only=review_settings.public_url.scheme == "https",
        same_site="lax",
    )
    app.include_router(review.create_router(pool, sign_in, review_settings))

    @app.exception_handler(review.PleaseSignIn)
    def please_sign_in(request: Request, _: Exception) -> Response:
        if request.method != "GET":
            # A form may not lead to another website, and its text would be lost.
            return PlainTextResponse("You were signed out. Go back, copy your text, and sign in again.", 401)
        return RedirectResponse("/sign-in", 303)

    @app.get("/style.css", include_in_schema=False)
    def style() -> Response:
        return FileResponse(Path(__file__).parent / "templates" / "style.css")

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
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; style-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
            )
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "same-origin"
            if request.url.path != "/style.css":
                response.headers["Cache-Control"] = "no-store"
            return response
        finally:
            fields = {
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code if response else 500,
                "duration_ms": round((time.monotonic() - started) * 1000),
            }
            # The pattern, such as /tickets/{ticket_id}, and nothing that a visitor made up.
            route = getattr(request.scope.get("route"), "path", "other")
            metrics.REQUESTS.labels(route, str(fields["status"])).observe(time.monotonic() - started)
            if fields["path"] not in ("/healthz", "/readyz"):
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

    @app.post("/webhooks/freshdesk", status_code=202)
    def ticket_created(ticket: TicketCreated, x_webhook_secret: Annotated[str, Header()] = "") -> dict[str, str]:
        # Freshdesk does not sign its webhooks, but it can send a fixed header.
        expected = review_settings.webhook_secret.get_secret_value()
        if not hmac.compare_digest(x_webhook_secret.encode(), expected.encode()):
            raise HTTPException(401, "Wrong secret.")
        with pool.connection() as connection:
            new = tickets.receive(connection, ticket.ticket_id)
        log.info("ticket received", extra={"fields": {"ticket": ticket.ticket_id, "new": new}})
        return {"status": "queued" if new else "known"}

    # POST, so that the question is not in an address that a proxy might log.
    @app.post("/search")
    def run_search(question: Question, who: Annotated[Person, Depends(person)]) -> Answer:
        with pool.connection() as connection:
            found = search(connection, embedder, question.question, who.groups, question.limit)
        return Answer(confident=found.confident, passages=[PassageOut(**vars(passage)) for passage in found.passages])

    return app
