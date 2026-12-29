"""Makes the database match the customer's documents."""

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass

import psycopg

from assistant.documents import CUTTING, Document, chunks
from assistant.embedding import MAX_TOKENS, MODEL_SHA256, Embedder


@dataclass
class Report:
    added: int = 0
    changed: int = 0
    permissions: int = 0
    unchanged: int = 0
    removed: int = 0


class TooManyRemoved(RuntimeError):
    pass


def ingest(
    connection: psycopg.Connection,
    embedder: Embedder,
    source: str,
    documents: Iterable[Document],
    allow_removal: bool = False,
) -> Report:
    """Loads one source in one transaction, so a search never sees half of it."""
    report = Report()
    with connection.transaction():
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"ingest {source}"])
        known = {
            id: (hash, title, url, tuple(groups))
            for id, hash, title, url, groups in connection.execute(
                "SELECT id, content_hash, title, url, groups FROM documents WHERE source = %s", [source]
            )
        }
        seen = set()
        for document in documents:
            id = f"{source}/{document.path}"
            seen.add(id)
            old = known.get(id)
            if old and old[0] == _fingerprint(document):
                if old[2:] == (document.url, document.groups):
                    report.unchanged += 1
                    continue
                # Only who may read it has changed, or its address.
                report.permissions += 1
                _save(connection, id, source, document)
                continue
            if old:
                report.changed += 1
            else:
                report.added += 1
            _save(connection, id, source, document)
            _save_chunks(connection, embedder, id, document)

        gone = known.keys() - seen
        # An unmounted folder looks like a customer who deleted everything.
        if len(gone) > len(known) / 2 and not allow_removal:
            raise TooManyRemoved(
                f"{len(gone)} of {len(known)} documents in {source} are gone. "
                "Nothing was changed. If this is right, run it again with --allow-removal."
            )
        connection.execute("DELETE FROM documents WHERE id = ANY(%s)", [list(gone)])
        report.removed = len(gone)
    return report


def _fingerprint(document: Document) -> str:
    # With another model, or cut in another way, every document must be loaded again.
    return hashlib.sha256(f"{document.content_hash} {MODEL_SHA256} {MAX_TOKENS} {CUTTING}".encode()).hexdigest()


def _save(connection: psycopg.Connection, id: str, source: str, document: Document) -> None:
    connection.execute(
        """
        INSERT INTO documents (id, source, title, url, groups, content_hash) VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE SET title = excluded.title, url = excluded.url, groups = excluded.groups,
            content_hash = excluded.content_hash, updated_at = now()
        """,
        [id, source, document.title, document.url, list(document.groups), _fingerprint(document)],
    )


def _save_chunks(connection: psycopg.Connection, embedder: Embedder, id: str, document: Document) -> None:
    pieces = chunks(document, embedder.count_tokens, MAX_TOKENS)
    vectors = embedder.embed([f"{piece.heading}\n{piece.body}" for piece in pieces])
    connection.execute("DELETE FROM chunks WHERE document_id = %s", [id])
    with connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO chunks (document_id, position, heading, body, embedding) VALUES (%s, %s, %s, %s, %s::vector)",
            [
                (id, position, piece.heading, piece.body, str(vector))
                for position, (piece, vector) in enumerate(zip(pieces, vectors, strict=True))
            ],
        )
