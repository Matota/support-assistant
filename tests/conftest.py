import os
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
import uvicorn

from assistant.database import migrate
from assistant.embedding import Embedder
from assistant.masking import Masker
from dev.standins import Desk, Model, Provider, create_app

SERVER = os.environ.get("DATABASE_URL", "postgresql://app:local@127.0.0.1:5434/app")
ROOT = Path(__file__).parent.parent


@pytest.fixture(scope="session")
def embedder() -> Embedder:
    return Embedder(ROOT / "model")


@pytest.fixture(scope="session")
def masker() -> Masker:
    return Masker(["Zulip"])


@pytest.fixture
def database_url() -> Iterator[str]:
    """An empty database for each test, next to the one you use by hand."""
    name = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(SERVER, autocommit=True) as server:
        server.execute(f"CREATE DATABASE {name}")
        url = SERVER.rsplit("/", 1)[0] + f"/{name}"
        migrate(url)
        yield url
        server.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture
def connection(database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(database_url, autocommit=True) as connection:
        yield connection


@pytest.fixture
def provider() -> Provider:
    return Provider()


@pytest.fixture
def desk() -> Desk:
    return Desk()


@pytest.fixture
def model() -> Model:
    return Model()


@pytest.fixture
def standins(provider: Provider, desk: Desk, model: Model) -> Iterator[str]:
    """The address of a server that plays the identity provider, Freshdesk and the AI model."""
    server = uvicorn.Server(uvicorn.Config(create_app(provider, desk, model), port=0, log_config=None))
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join()
