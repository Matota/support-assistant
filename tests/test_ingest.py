from dataclasses import replace

import psycopg
import pytest

from assistant.documents import Document
from assistant.embedding import Embedder
from assistant.ingest import Report, TooManyRemoved, ingest

A = Document("a", "Refunds", "https://x/a", ("billing",), "Within 14 days.")
B = Document("b", "Passwords", "https://x/b", ("everyone",), "Use the link.")
C = Document("c", "Channels", "https://x/c", ("everyone",), "Press the plus.")


def ids(connection: psycopg.Connection) -> list[str]:
    return [id for (id,) in connection.execute("SELECT id FROM documents ORDER BY id")]


def test_second_run_changes_nothing(connection: psycopg.Connection, embedder: Embedder) -> None:
    assert ingest(connection, embedder, "notes", [A, B]) == Report(added=2)
    assert ingest(connection, embedder, "notes", [A, B]) == Report(unchanged=2)


def test_changed_text_replaces_the_old(connection: psycopg.Connection, embedder: Embedder) -> None:
    ingest(connection, embedder, "notes", [A, B])
    report = ingest(connection, embedder, "notes", [replace(A, text="Within 30 days."), B])
    assert report == Report(changed=1, unchanged=1)
    rows = connection.execute("SELECT body FROM chunks WHERE document_id = 'notes/a'").fetchall()
    assert rows == [("Within 30 days.",)]


def test_new_permissions_apply_without_a_change_to_the_text(connection: psycopg.Connection, embedder: Embedder) -> None:
    ingest(connection, embedder, "notes", [A, B])
    report = ingest(connection, embedder, "notes", [replace(A, groups=("security",)), B])
    assert report == Report(permissions=1, unchanged=1)
    assert connection.execute("SELECT groups FROM documents WHERE id = 'notes/a'").fetchone() == (["security"],)


def test_removed_document_goes_but_other_sources_stay(connection: psycopg.Connection, embedder: Embedder) -> None:
    ingest(connection, embedder, "notes", [A, B, C])
    ingest(connection, embedder, "tickets", [A])
    assert ingest(connection, embedder, "notes", [A, B]) == Report(unchanged=2, removed=1)
    assert ids(connection) == ["notes/a", "notes/b", "tickets/a"]


def test_empty_folder_does_not_delete_everything(connection: psycopg.Connection, embedder: Embedder) -> None:
    ingest(connection, embedder, "notes", [A, B, C])
    with pytest.raises(TooManyRemoved):
        ingest(connection, embedder, "notes", [])
    assert len(ids(connection)) == 3
    assert ingest(connection, embedder, "notes", [], allow_removal=True) == Report(removed=3)


def test_failure_halfway_keeps_the_old_documents(connection: psycopg.Connection, embedder: Embedder) -> None:
    ingest(connection, embedder, "notes", [A])

    def broken() -> object:
        yield replace(A, text="New text")
        raise OSError("disk gone")

    with pytest.raises(OSError, match="disk gone"):
        ingest(connection, embedder, "notes", broken())  # type: ignore[arg-type]
    assert connection.execute("SELECT body FROM chunks").fetchall() == [("Within 14 days.",)]
