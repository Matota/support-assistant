"""Stand-ins for the identity provider, Freshdesk and the AI model.

They let everything run on one machine without any account. The provider signs
in anybody as anyone, so never run this where others can reach it.
"""

import json
import os
import re
import secrets
import time
from base64 import urlsafe_b64encode
from collections.abc import Callable
from hashlib import sha256
from typing import Annotated, Any
from urllib.parse import urlencode

import httpx2
import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Form, HTTPException, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.security import HTTPBasic
from jwt.algorithms import RSAAlgorithm

ISSUER = "https://identity.example.com"
AUDIENCE = "support-assistant"
CLIENT_ID = "review-page"
CLIENT_SECRET = "local-client-secret"
FRESHDESK_KEY = "local-freshdesk-key"

Json = dict[str, Any]


class Provider:
    def __init__(self) -> None:
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.groups = ["support"]  # of whoever signs in to the review page
        self.codes: dict[str, Json] = {}

    def keys(self) -> Json:
        public = RSAAlgorithm.to_jwk(self._key.public_key(), as_dict=True)
        return {"keys": [{**public, "kid": "dev", "use": "sig", "alg": "RS256"}]}

    def token(self, groups: list[str], **changes: Any) -> str:
        claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": "asha", "exp": int(time.time()) + 3600, "groups": groups}
        return jwt.encode(claims | changes, self._key, algorithm="RS256", headers={"kid": "dev"})


class Desk:
    """What Freshdesk would hold."""

    def __init__(self) -> None:
        self.tickets: dict[int, Json] = {}
        self.notes: dict[int, list[Json]] = {}
        self.failures: list[Response] = []  # given instead of the next answers
        self.notes_are_public = False

    def add(self, subject: str, text: str, customer: str = "Meera Krishnan") -> int:
        id = len(self.tickets) + 1
        self.tickets[id] = {"id": id, "subject": subject, "description_text": text, "status": 2}
        self.tickets[id]["requester"] = {"name": customer}
        self.notes[id] = []
        return id


def first_sentence(material: Json) -> Json:
    """A very simple "model": it repeats one sentence of the first public document."""
    for document in material["documents"]:
        sentences = re.findall(r"[A-Z][^.!?\n]{25,200}[.!?]", document["text"]) if document["public"] else []
        if sentences:
            part = {"text": sentences[0], "document": document["number"], "passage": sentences[0]}
            return {"answered": True, "paragraphs": [part], "missing": ""}
    return {"answered": False, "paragraphs": [], "missing": "No public document was found."}


class Model:
    def __init__(self) -> None:
        self.write: Callable[[Json], Json | Response] = first_sentence
        self.requests: list[Json] = []


def create_app(provider: Provider, desk: Desk, model: Model) -> FastAPI:
    app = FastAPI()

    # The identity provider

    @app.get("/keys")
    def keys() -> Json:
        return provider.keys()

    @app.get("/token")
    def token(group: str) -> Response:
        return PlainTextResponse(provider.token([group]))

    @app.get("/authorize")
    def authorize(redirect_uri: str, state: str, nonce: str, code_challenge: str, client_id: str) -> Response:
        code = secrets.token_urlsafe()
        provider.codes[code] = {"nonce": nonce, "challenge": code_challenge, "client": client_id, "to": redirect_uri}
        return RedirectResponse(f"{redirect_uri}?{urlencode({'code': code, 'state': state})}", 303)

    @app.post("/oauth/token")
    def exchange(
        code: Annotated[str, Form()],
        redirect_uri: Annotated[str, Form()],
        client_id: Annotated[str, Form()],
        client_secret: Annotated[str, Form()],
        code_verifier: Annotated[str, Form()],
    ) -> Json:
        asked = provider.codes.pop(code, None)
        challenge = urlsafe_b64encode(sha256(code_verifier.encode()).digest()).rstrip(b"=").decode()
        given = {"challenge": challenge, "client": client_id, "to": redirect_uri}
        if asked is None or client_secret != CLIENT_SECRET or any(asked[k] != v for k, v in given.items()):
            raise HTTPException(400, "invalid_grant")
        about = {"aud": client_id, "nonce": asked["nonce"], "email": "asha@example.com"}
        return {"id_token": provider.token(provider.groups, **about), "token_type": "Bearer"}

    # Freshdesk

    async def check(request: Request, ticket_id: int) -> Response | None:
        who = await HTTPBasic(auto_error=False)(request)
        if who is None or who.username != FRESHDESK_KEY:
            return JSONResponse({"code": "invalid_credentials"}, 401)
        if desk.failures:
            return desk.failures.pop(0)
        return None if ticket_id in desk.tickets else Response(status_code=404)

    @app.get("/api/v2/tickets/{id}")
    async def ticket(request: Request, id: int) -> Any:
        return await check(request, id) or desk.tickets[id]

    @app.get("/api/v2/tickets/{id}/conversations")
    async def conversations(request: Request, id: int, page: int = 1, per_page: int = 30) -> Any:
        return await check(request, id) or JSONResponse(desk.notes[id][(page - 1) * per_page : page * per_page])

    @app.post("/api/v2/tickets/{id}/notes")
    async def add_note(request: Request, id: int) -> Any:
        if refused := await check(request, id):
            return refused
        sent = await request.json()
        text = re.sub(r"<[^>]+>", " ", sent["body"])
        private = sent["private"] and not desk.notes_are_public
        note = {"id": 1000 + id * 100 + len(desk.notes[id]), "body": sent["body"], "body_text": text}
        desk.notes[id].append(note | {"private": private, "incoming": False})
        return JSONResponse(desk.notes[id][-1], 201)

    @app.post("/new-ticket")
    def new_ticket(content: Json) -> Json:
        """Not in Freshdesk: writes a ticket as a customer would, and tells the assistant."""
        id = desk.add(content["subject"], content["text"])
        headers = {"X-Webhook-Secret": os.environ["WEBHOOK_SECRET"]}
        httpx2.post(os.environ["WEBHOOK_URL"], json={"ticket_id": id}, headers=headers).raise_for_status()
        return {"ticket": id}

    # The AI model

    @app.post("/v1/messages")
    def messages(body: Json) -> Any:
        model.requests.append(body)
        reply = model.write(json.loads(body["messages"][0]["content"]))
        if isinstance(reply, Response):
            return reply
        return {
            "id": "msg_local",
            "type": "message",
            "role": "assistant",
            "model": "stand-in",
            "content": [{"type": "text", "text": json.dumps(reply)}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 100},
        }

    @app.post("/chat/completions")
    def completions(body: Json) -> Any:
        """The same model, as Groq would offer it."""
        model.requests.append(body)
        reply = model.write(json.loads(body["messages"][-1]["content"]))
        if isinstance(reply, Response):
            return reply
        return {
            "model": "stand-in",
            "choices": [{"message": {"role": "assistant", "content": json.dumps(reply)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 100},
        }

    @app.post("/api/chat")
    def chat(body: Json) -> Any:
        """The same model, as Ollama would offer it."""
        model.requests.append(body)
        reply = model.write(json.loads(body["messages"][-1]["content"]))
        if isinstance(reply, Response):
            return reply
        return {
            "model": "stand-in",
            "message": {"role": "assistant", "content": json.dumps(reply)},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 1000,
            "eval_count": 100,
        }

    return app


if __name__ == "__main__":
    desk, model = Desk(), Model()
    # To set off the alarms.
    desk.notes_are_public = os.environ.get("TROUBLE") == "public notes"
    if os.environ.get("TROUBLE") == "bad quotes":
        part = {"text": "Restart it.", "document": 1, "passage": "These words are in no document."}
        model.write = lambda _: {"answered": True, "paragraphs": [part], "missing": ""}
    app = create_app(Provider(), desk, model)
    if os.environ.get("TROUBLE") == "model down":
        # Only Claude's address, so that a backup from another provider still answers.
        @app.middleware("http")
        async def down(request: Request, call_next: Any) -> Any:
            return Response(status_code=500) if request.url.path == "/v1/messages" else await call_next(request)

    uvicorn.run(app, host="0.0.0.0", port=9000)
