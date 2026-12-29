import re
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit

import httpx2
import psycopg
import pytest
from fastapi.testclient import TestClient

from dev.standins import Provider
from tests.helpers import SECRET, client

SOURCES = '[{"title": "Refunds", "url": "https://x/r", "public": false, "passage": "within <b>14</b> days"}]'


@pytest.fixture
def web(database_url: str, standins: str, connection: psycopg.Connection) -> Iterator[TestClient]:
    connection.execute(
        "INSERT INTO tickets (id, state, subject, question, draft, missing, sources)"
        " VALUES (5, 'drafted', 'Hello <script>alert(1)</script>', 'Where is it?', 'Over </textarea> there', '', %s)",
        [SOURCES],
    )
    with client(database_url, standins) as started:
        yield started


def sign_in(web: TestClient) -> httpx2.Response:
    to_provider = web.get("/sign-in").headers["location"]
    back = httpx2.get(to_provider).headers["location"]
    return web.get(back)


def form_token(web: TestClient) -> str:
    found = re.search(r'name="token" value="([^"]+)"', web.get("/tickets/5").text)
    assert found
    return found[1]


def state(connection: psycopg.Connection) -> tuple[str, str | None, str | None]:
    row = connection.execute("SELECT state, reviewer, final FROM tickets WHERE id = 5").fetchone()
    assert row
    return row


def test_approve(web: TestClient, connection: psycopg.Connection) -> None:
    assert sign_in(web).headers["location"] == "/"
    assert "/tickets/5" in web.get("/").text
    data = {"token": form_token(web), "text": " My words\r\n\r\nand more "}
    assert web.post("/tickets/5/approve", data=data).status_code == 303
    assert state(connection) == ("approved", "asha@example.com", "My words\n\nand more")
    assert web.post("/tickets/5/approve", data=data).status_code == 409


def test_reject(web: TestClient, connection: psycopg.Connection) -> None:
    sign_in(web)
    data = {"token": form_token(web), "reason": "Wrong product"}
    assert web.post("/tickets/5/reject", data=data).status_code == 303
    assert state(connection) == ("rejected", "asha@example.com", None)
    assert "Wrong product" in web.get("/tickets/5").text


def test_nothing_without_signing_in(web: TestClient, connection: psycopg.Connection) -> None:
    for path in ("/", "/tickets/5"):
        assert web.get(path).headers["location"] == "/sign-in"
    assert web.post("/tickets/5/approve", data={"text": "x"}).status_code == 401
    assert state(connection)[0] == "drafted"


def test_other_group_may_not_enter(web: TestClient, provider: Provider) -> None:
    provider.groups = ["sales", "support-readers"]
    assert sign_in(web).status_code == 403
    assert web.get("/").headers["location"] == "/sign-in"


def test_form_from_another_website(web: TestClient, connection: psycopg.Connection) -> None:
    sign_in(web)
    for data in ({"text": "x"}, {"text": "x", "token": "guess"}):
        assert web.post("/tickets/5/approve", data=data).status_code == 403
    assert state(connection)[0] == "drafted"


def test_sign_in_that_somebody_else_started(web: TestClient) -> None:
    back = httpx2.get(web.get("/sign-in").headers["location"]).headers["location"]
    web.cookies.clear()
    assert web.get(back).status_code == 400
    web.get("/sign-in")
    code = parse_qs(urlsplit(back).query)["code"][0]
    assert web.get("/signed-in", params={"code": code, "state": "guess"}).status_code == 400


def test_token_for_another_sign_in(web: TestClient, provider: Provider) -> None:
    back = httpx2.get(web.get("/sign-in").headers["location"]).headers["location"]
    for asked in provider.codes.values():
        asked["nonce"] = "of somebody else"
    assert web.get(back).status_code == 400


def test_ticket_text_is_not_run(web: TestClient) -> None:
    sign_in(web)
    page = web.get("/tickets/5")
    assert "<script>" not in page.text + web.get("/").text
    assert page.text.count("</textarea>") == 1
    assert "within &lt;b&gt;14&lt;/b&gt; days" in page.text
    assert "staff only" in page.text
    assert "default-src 'none'" in page.headers["Content-Security-Policy"]


@pytest.mark.parametrize("show", ["waiting", "done", "stuck"])
def test_lists(web: TestClient, show: str) -> None:
    sign_in(web)
    assert ("/tickets/5" in web.get("/", params={"show": show}).text) == (show == "waiting")
    assert web.get("/", params={"show": "x"}).status_code == 404


def test_webhook(web: TestClient, connection: psycopg.Connection) -> None:
    def call(secret: str, body: object) -> int:
        return web.post("/webhooks/freshdesk", json=body, headers={"X-Webhook-Secret": secret}).status_code

    assert call("wrong", {"ticket_id": 8}) == 401
    assert call(SECRET, {"ticket_id": "8", "subject": "ignored"}) == 202
    assert call(SECRET, {"ticket_id": 8}) == 202
    assert call(SECRET, {"ticket_id": 0}) == 422
    assert connection.execute("SELECT id, subject FROM tickets WHERE id <> 5").fetchall() == [(8, None)]
