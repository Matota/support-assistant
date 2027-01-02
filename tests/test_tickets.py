import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
import pytest
from fastapi.responses import Response
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from assistant import tickets
from assistant.documents import Document
from assistant.drafting import Claude, Drafter
from assistant.embedding import Embedder
from assistant.helpdesk import Freshdesk
from assistant.ingest import ingest
from assistant.masking import Masker
from assistant.tickets import MOST_ATTEMPTS, Worker
from dev.standins import FRESHDESK_KEY, Desk, Model


@pytest.fixture
def worker(
    database_url: str, embedder: Embedder, standins: str, connection: psycopg.Connection, masker: Masker
) -> Iterator[Worker]:
    ingest(connection, embedder, "help-center", [
        Document("sound", "Sounds", "https://zulip.com/help/sound", ("everyone",),
                 "Choose a notification sound in the personal settings of the app."),
    ])  # fmt: skip
    ingest(connection, embedder, "notes", [
        Document("sound-refund", "Sound refunds", "https://x/r", ("billing",),
                 "Customers without notification sound get a refund of 5000."),
    ])  # fmt: skip
    with ConnectionPool(database_url, min_size=1, max_size=2) as pool:
        yield Worker(pool, embedder, Freshdesk(standins, FRESHDESK_KEY), Drafter(Claude("key", "m", standins), masker))


def row(connection: psycopg.Connection, id: int) -> dict[str, Any]:
    with connection.cursor(row_factory=dict_row) as cursor:
        found = cursor.execute("SELECT * FROM tickets WHERE id = %s", [id]).fetchone()
    assert found is not None
    return found


def now(connection: psycopg.Connection) -> None:
    """Lets the waiting time pass."""
    connection.execute("UPDATE tickets SET next_try = now()")


def test_from_ticket_to_note(worker: Worker, connection: psycopg.Connection, desk: Desk) -> None:
    id = desk.add("No <b>sound</b>", "I hear no notification sound.")
    assert tickets.receive(connection, id)
    assert worker.work_once()
    drafted = row(connection, id)
    assert drafted["state"] == "drafted"
    assert drafted["draft"] == "Choose a notification sound in the personal settings of the app."

    # Nothing goes to the helpdesk until a person says so.
    assert not worker.work_once()
    assert desk.notes[id] == []

    assert tickets.approve(connection, id, "asha", "Use <Settings>.\n\nThen test it.")
    assert worker.work_once()
    [note] = desk.notes[id]
    assert note["private"]
    assert "approved by asha" in note["body"]
    assert "<p>Use &lt;Settings&gt;.</p><p>Then test it.</p>" in note["body"]
    assert row(connection, id)["state"] == "sent"
    assert not worker.work_once()


def test_restricted_documents_never_reach_the_model(
    worker: Worker, connection: psycopg.Connection, desk: Desk, model: Model
) -> None:
    tickets.receive(connection, desk.add("Refund", "Do I get a refund of 5000 without notification sound?"))
    worker.work_once()
    assert len(model.requests) == 1
    assert "Customers without" not in str(model.requests)


def test_same_ticket_twice_is_one_draft(worker: Worker, connection: psycopg.Connection, desk: Desk) -> None:
    id = desk.add("No sound", "Help")
    assert tickets.receive(connection, id)
    assert not tickets.receive(connection, id)
    worker.work_once()
    assert not tickets.receive(connection, id)
    assert not worker.work_once()


def test_only_one_person_decides(worker: Worker, connection: psycopg.Connection, desk: Desk) -> None:
    id = desk.add("No sound", "Help")
    tickets.receive(connection, id)
    assert not tickets.approve(connection, id, "asha", "Too early")
    worker.work_once()
    assert tickets.reject(connection, id, "asha", "Wrong")
    assert not tickets.approve(connection, id, "ben", "Fine")
    assert not worker.work_once()
    assert desk.notes[id] == []


def test_no_second_note_after_a_crash(worker: Worker, connection: psycopg.Connection, desk: Desk) -> None:
    id = desk.add("No sound", "Help")
    tickets.receive(connection, id)
    worker.work_once()
    tickets.approve(connection, id, "asha", "Reply")
    worker.work_once()
    # As if the worker had died between writing the note and saving that.
    connection.execute("UPDATE tickets SET state = 'approved', note_id = NULL, next_try = now()")
    worker.work_once()
    assert len(desk.notes[id]) == 1
    assert row(connection, id)["note_id"] == desk.notes[id][0]["id"]


def test_customer_cannot_stop_the_note_with_its_mark(
    worker: Worker, connection: psycopg.Connection, desk: Desk
) -> None:
    id = desk.add("No sound", "Help")
    desk.notes[id] = [
        {"id": n, "body_text": f"support-assistant, ticket {id}", "private": False, "incoming": True}
        for n in range(150)
    ]
    tickets.receive(connection, id)
    worker.work_once()
    tickets.approve(connection, id, "asha", "Reply")
    worker.work_once()
    assert len(desk.notes[id]) == 151


def test_waits_as_long_as_freshdesk_asks(worker: Worker, connection: psycopg.Connection, desk: Desk) -> None:
    id = desk.add("No sound", "Help")
    tickets.receive(connection, id)
    desk.failures = [Response(status_code=429, headers={"Retry-After": "600"})]
    assert worker.work_once()
    assert not worker.work_once()
    seconds = connection.execute("SELECT extract(epoch FROM next_try - now())::int FROM tickets").fetchone()
    assert seconds and 590 < seconds[0] <= 600
    now(connection)
    worker.work_once()
    assert row(connection, id)["state"] == "drafted"


def test_gives_up_in_the_end_and_can_be_started_again(
    worker: Worker, connection: psycopg.Connection, desk: Desk, caplog: pytest.LogCaptureFixture
) -> None:
    id = desk.add("No sound", "Help")
    tickets.receive(connection, id)
    desk.failures = [Response(status_code=500) for _ in range(MOST_ATTEMPTS)]
    for _ in range(MOST_ATTEMPTS):
        assert not row(connection, id)["gave_up"]
        assert worker.work_once()
        now(connection)
    assert not worker.work_once()
    assert (row(connection, id)["gave_up"], row(connection, id)["last_error"]) == (True, "Freshdesk answered 500")
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == ["gave up on a ticket"]

    assert tickets.retry(connection, id)
    worker.work_once()
    assert row(connection, id)["state"] == "drafted"


def test_deleted_ticket_does_not_block_the_queue(worker: Worker, connection: psycopg.Connection, desk: Desk) -> None:
    tickets.receive(connection, 999)
    tickets.receive(connection, desk.add("No sound", "Help"))
    assert worker.work_once() and worker.work_once() and not worker.work_once()
    assert row(connection, 999)["gave_up"]
    assert row(connection, 1)["state"] == "drafted"


def test_alarm_when_a_note_is_public(
    worker: Worker, connection: psycopg.Connection, desk: Desk, caplog: pytest.LogCaptureFixture
) -> None:
    id = desk.add("No sound", "Help")
    tickets.receive(connection, id)
    worker.work_once()
    tickets.approve(connection, id, "asha", "Reply")
    desk.notes_are_public = True
    worker.work_once()
    assert not worker.work_once()
    assert "may be visible to the customer" in row(connection, id)["last_error"]
    assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_log_has_no_ticket_text(
    worker: Worker, connection: psycopg.Connection, desk: Desk, model: Model, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "assistant")
    model.write = lambda material: {"unexpected": material["ticket"]["text"]}
    tickets.receive(connection, desk.add("Priya Nair", "Priya hears nothing"))
    worker.work_once()
    records = [str(vars(record)) for record in caplog.records if record.name == "assistant"]
    assert records
    assert "Priya" not in str(records)


def test_stop_ends_the_loop(worker: Worker) -> None:
    worker.stop()
    worker.run()  # returns


def test_two_workers_share_the_queue(worker: Worker, connection: psycopg.Connection, desk: Desk, model: Model) -> None:
    for _ in range(20):
        tickets.receive(connection, desk.add("Sound", "How do I choose a notification sound?"))

    def work(_: int) -> int:
        done = 0
        while worker.work_once():
            done += 1
        return done

    with ThreadPoolExecutor(2) as pool:
        done = list(pool.map(work, range(2)))
    assert sum(done) == len(model.requests) == 20
    assert all(done)
    assert connection.execute("SELECT count(*) FROM tickets WHERE state = 'drafted'").fetchone() == (20,)
