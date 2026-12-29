import json
import logging
import time
from collections.abc import Iterator
from pathlib import Path

import jwt
import psycopg
import pytest
from fastapi.testclient import TestClient

from assistant.api import create_app
from assistant.documents import Document
from assistant.embedding import Embedder
from assistant.ingest import ingest
from assistant.settings import Settings, SignInSettings
from dev.identity import AUDIENCE, ISSUER, Provider

MODEL = Path(__file__).parent.parent / "model"


def client(database_url: str, keys_url: str) -> TestClient:
    sign_in = SignInSettings(oidc_issuer=ISSUER, oidc_audience=AUDIENCE, oidc_keys_url=keys_url)
    app = create_app(Settings(database_url=database_url, model_dir=MODEL), sign_in)
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def api(database_url: str, keys_url: str, connection: psycopg.Connection, embedder: Embedder) -> Iterator[TestClient]:
    note = Document("refunds", "Refunds", "https://x/refunds", ("billing",), "Within 14 days.")
    ingest(connection, embedder, "notes", [note])
    with client(database_url, keys_url) as started:
        yield started


def ask(api: TestClient, token: str | None, question: str = "refund") -> tuple[int, list[str]]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = api.post("/search", json={"question": question}, headers=headers)
    return response.status_code, [p["document_id"] for p in response.json().get("passages", [])]


def test_groups_come_from_the_token(api: TestClient, provider: Provider) -> None:
    assert ask(api, provider.token(["billing"])) == (200, ["notes/refunds"])
    assert ask(api, provider.token(["security"])) == (200, [])
    assert ask(api, provider.token([])) == (200, [])


@pytest.mark.parametrize(
    "changes",
    [{"aud": "another-app"}, {"iss": "https://evil.example.com"}, {"exp": int(time.time()) - 60}, {"exp": None}],
)
def test_wrong_token_is_refused(api: TestClient, provider: Provider, changes: dict[str, object]) -> None:
    assert ask(api, provider.token(["billing"], **changes))[0] == 401


def test_token_from_somebody_else_is_refused(api: TestClient) -> None:
    assert ask(api, None)[0] == 401
    assert ask(api, "nonsense")[0] == 401
    assert ask(api, Provider().token(["billing"]))[0] == 401  # another key with the same name
    claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": "x", "exp": int(time.time()) + 60, "groups": ["billing"]}
    assert ask(api, jwt.encode(claims, None, algorithm="none", headers={"kid": "dev"}))[0] == 401


def test_provider_down_is_not_the_same_as_a_wrong_token(database_url: str, provider: Provider) -> None:
    with client(database_url, "http://127.0.0.1:1/keys") as api:
        assert ask(api, provider.token(["billing"]))[0] == 503


def test_database_down(keys_url: str, provider: Provider) -> None:
    with client("postgresql://app:local@127.0.0.1:1/app", keys_url) as api:
        assert ask(api, provider.token(["billing"]))[0] == 503
        assert api.get("/readyz").status_code == 503
        assert api.get("/healthz").status_code == 200


@pytest.mark.parametrize("body", [{}, {"question": "  "}, {"question": "x" * 2001}, {"question": "x", "limit": 21}])
def test_bad_question_is_refused(api: TestClient, provider: Provider, body: dict[str, object]) -> None:
    headers = {"Authorization": f"Bearer {provider.token([])}"}
    assert api.post("/search", json=body, headers=headers).status_code == 422


def test_log_has_no_question(api: TestClient, provider: Provider, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        ask(api, provider.token(["billing"]), "Priya Nair wants a refund")
    [record] = [record for record in caplog.records if record.getMessage() == "request"]
    assert record.fields["status"] == 200  # type: ignore[attr-defined]
    assert "Priya" not in json.dumps([str(vars(record)) for record in caplog.records])
