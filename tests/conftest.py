import os
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from assistant.database import migrate
from assistant.embedding import Embedder
from dev.identity import Provider, serve

SERVER = os.environ.get("DATABASE_URL", "postgresql://app:local@127.0.0.1:5434/app")
ROOT = Path(__file__).parent.parent


@pytest.fixture(scope="session")
def embedder() -> Embedder:
    return Embedder(ROOT / "model")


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


@pytest.fixture(scope="session")
def provider() -> Provider:
    return Provider()


@pytest.fixture
def keys_url(provider: Provider) -> Iterator[str]:
    server = serve(provider, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/keys"
    server.shutdown()
    server.server_close()
