"""The page where a person reads a draft, changes it, and approves or rejects it."""

import hmac
import logging
import secrets
import time
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from assistant import tickets
from assistant.settings import ReviewSettings
from assistant.signin import NotSignedIn, ProviderDown, SignIn

log = logging.getLogger("assistant")

HOURS_SIGNED_IN = 8
LISTS = {
    "waiting": "state = 'drafted'",
    "done": "state IN ('approved', 'sent', 'rejected')",
    "stuck": "gave_up",
}


class PleaseSignIn(Exception):
    pass


def reviewer(request: Request) -> str:
    session = request.session
    if not session.get("name") or session.get("until", 0) < time.time():
        raise PleaseSignIn
    return str(session["name"])


def checked_form(request: Request, _: Annotated[str, Depends(reviewer)], token: Annotated[str, Form()] = "") -> None:
    """Refuses a form that another website has sent in this person's name."""
    if not hmac.compare_digest(token.encode(), str(request.session.get("form_token", "")).encode()):
        raise HTTPException(403, "This page is too old. Open the ticket again.")


Reviewer = Annotated[str, Depends(reviewer)]
Text = Annotated[str, Form(max_length=20000)]


def create_router(pool: ConnectionPool, sign_in: SignIn, settings: ReviewSettings) -> APIRouter:
    router = APIRouter(default_response_class=Response, include_in_schema=False)
    templates = Jinja2Templates(Path(__file__).parent / "templates")
    back_to = f"{str(settings.public_url).rstrip('/')}/signed-in"

    def page(request: Request, name: str, status: int = 200, **values: Any) -> Response:
        values["form_token"] = request.session.get("form_token")
        return templates.TemplateResponse(request, name, values, status_code=status)

    @router.get("/sign-in")
    def start(request: Request) -> Response:
        fresh = {name: secrets.token_urlsafe(32) for name in ("state", "nonce", "verifier")}
        request.session.clear()
        request.session["signing_in"] = fresh
        return RedirectResponse(sign_in.browser_address(back_to, **fresh), 303)

    @router.get("/signed-in")
    def finish(request: Request, state: str = "", code: str = "") -> Response:
        expected = request.session.pop("signing_in", None)
        if not expected or not code or not hmac.compare_digest(state.encode(), expected["state"].encode()):
            return page(request, "message.html", 400, text="Signing in did not work. Please try again.")
        try:
            person = sign_in.person_from_code(code, back_to, expected["nonce"], expected["verifier"])
        except NotSignedIn:
            return page(request, "message.html", 400, text="Signing in did not work. Please try again.")
        except ProviderDown:
            log.error("identity provider does not answer")
            return page(request, "message.html", 503, text="Signing in is not possible right now.")
        if settings.approver_group not in person.groups:
            log.warning("sign-in refused", extra={"fields": {"person": person.id}})
            return page(request, "message.html", 403, text="You are not in the group that may approve replies.")
        request.session.clear()
        request.session.update(
            name=person.name, until=time.time() + HOURS_SIGNED_IN * 3600, form_token=secrets.token_urlsafe(32)
        )
        return RedirectResponse("/", 303)

    @router.post("/sign-out", dependencies=[Depends(checked_form)])
    def sign_out(request: Request) -> Response:
        request.session.clear()
        return page(request, "message.html", text="You are signed out.")

    @router.get("/")
    def overview(request: Request, who: Reviewer, show: str = "waiting") -> Response:
        condition = LISTS.get(show)
        if condition is None:
            raise HTTPException(404)
        with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                f"SELECT id, subject, state, draft IS NOT NULL AS answered, gave_up, last_error, reviewer, created_at "  # noqa: S608 - only the texts above
                f"FROM tickets WHERE {condition} ORDER BY created_at DESC LIMIT 200"
            ).fetchall()
        return page(request, "overview.html", rows=rows, show=show, lists=list(LISTS), who=who)

    @router.get("/tickets/{id}")
    def one(request: Request, id: int, who: Reviewer) -> Response:
        with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute("SELECT * FROM tickets WHERE id = %s", [id]).fetchone()
        if row is None:
            raise HTTPException(404)
        return page(request, "ticket.html", ticket=row, who=who)

    def decided(request: Request, id: int, done: bool, what: str, who: str) -> Response:
        if not done:
            text = "Somebody else has already decided about this ticket."
            return page(request, "message.html", 409, text=text)
        log.info("decision", extra={"fields": {"ticket": id, "decision": what, "reviewer": who}})
        return RedirectResponse("/", 303)

    @router.post("/tickets/{id}/approve", dependencies=[Depends(checked_form)])
    def approve(request: Request, id: int, who: Reviewer, text: Text = "") -> Response:
        text = text.replace("\r\n", "\n").strip()
        if not text:
            return page(request, "message.html", 422, text="The reply is empty.")
        with pool.connection() as connection:
            return decided(request, id, tickets.approve(connection, id, who, text), "approved", who)

    @router.post("/tickets/{id}/reject", dependencies=[Depends(checked_form)])
    def reject(request: Request, id: int, who: Reviewer, reason: Text = "") -> Response:
        with pool.connection() as connection:
            return decided(request, id, tickets.reject(connection, id, who, reason.strip()), "rejected", who)

    return router
