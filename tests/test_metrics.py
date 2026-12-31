import psycopg
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from assistant.metrics import Queue
from tests.helpers import client


def numbers(url: str) -> dict[str, float]:
    return {
        sample.name + "".join(sample.labels.values()): sample.value
        for metric in Queue(url).collect()
        for sample in metric.samples
    }


def test_queue(database_url: str, connection: psycopg.Connection) -> None:
    empty = numbers(database_url)
    assert (empty["assistant_ticketsnew"], empty["assistant_oldest_waiting_seconds"]) == (0, 0)
    connection.execute(
        """
        INSERT INTO tickets (id, state, created_at, gave_up, reviewer, final, reviewed_at) VALUES
            (1, 'new', now() - interval '20 minutes', false, NULL, NULL, NULL),
            (2, 'new', now() - interval '3 days', true, NULL, NULL, NULL),
            (3, 'drafted', now() - interval '3 days', false, NULL, NULL, NULL),
            (4, 'approved', now() - interval '3 days', false, 'asha', 'x', now() - interval '1 minute')
        """
    )
    found = numbers(database_url)
    assert (found["assistant_ticketsnew"], found["assistant_tickets_stuck"], found["assistant_database_up"]) == (
        2,
        1,
        1,
    )
    # Not the ticket that was given up, and not the time that a person takes.
    assert 1200 <= found["assistant_oldest_waiting_seconds"] < 1260


def test_database_down() -> None:
    assert numbers("postgresql://app@127.0.0.1:9/app") == {"assistant_database_up": 0}


def test_routes_and_not_addresses(database_url: str, standins: str) -> None:
    api: TestClient
    with client(database_url, standins) as api:
        api.get("/healthz")
        api.get("/made-up-by-a-visitor")
    routes = {s.labels["route"] for m in REGISTRY.collect() for s in m.samples if "route" in s.labels}
    assert "/healthz" in routes
    assert "other" in routes
    assert not any("visitor" in route for route in routes)
