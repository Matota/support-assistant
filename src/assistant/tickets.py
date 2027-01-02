"""The way of a ticket: new, drafted, approved, sent. Only a person can approve."""

import html
import json
import logging
import threading
import time
from dataclasses import asdict, dataclass

import psycopg
from psycopg.rows import class_row
from psycopg_pool import ConnectionPool

from assistant import metrics
from assistant.drafting import Drafter, DraftingFailed
from assistant.embedding import Embedder
from assistant.helpdesk import Freshdesk, HelpdeskError, NotePublic, TicketGone
from assistant.search import search

log = logging.getLogger("assistant")

MOST_ATTEMPTS = 8  # with the waits below, about an hour and a half


@dataclass(frozen=True)
class Job:
    id: int
    state: str
    attempts: int
    final: str | None
    reviewer: str | None
    sources: list[dict[str, object]]


def receive(connection: psycopg.Connection, ticket_id: int) -> bool:
    """Puts a ticket in the queue. False when it was there already."""
    added = connection.execute("INSERT INTO tickets (id) VALUES (%s) ON CONFLICT DO NOTHING", [ticket_id])
    return added.rowcount == 1


def retry(connection: psycopg.Connection, ticket_id: int) -> bool:
    """After somebody has fixed the cause: start again with a ticket that was given up."""
    again = connection.execute(
        "UPDATE tickets SET gave_up = false, attempts = 0, next_try = now() WHERE id = %s AND gave_up", [ticket_id]
    )
    return again.rowcount == 1


def approve(connection: psycopg.Connection, ticket_id: int, reviewer: str, text: str) -> bool:
    """False when somebody else was quicker."""
    done = connection.execute(
        """
        UPDATE tickets SET state = 'approved', reviewer = %s, final = %s, reviewed_at = now(),
            attempts = 0, next_try = now()
        WHERE id = %s AND state = 'drafted'
        """,
        [reviewer, text, ticket_id],
    )
    return done.rowcount == 1


def reject(connection: psycopg.Connection, ticket_id: int, reviewer: str, reason: str) -> bool:
    done = connection.execute(
        """
        UPDATE tickets SET state = 'rejected', reviewer = %s, reject_reason = %s, reviewed_at = now()
        WHERE id = %s AND state = 'drafted'
        """,
        [reviewer, reason, ticket_id],
    )
    return done.rowcount == 1


class Worker:
    def __init__(self, pool: ConnectionPool, embedder: Embedder, helpdesk: Freshdesk, drafter: Drafter) -> None:
        self._pool, self._embedder, self._helpdesk, self._drafter = pool, embedder, helpdesk, drafter
        self._stopping = threading.Event()

    def stop(self) -> None:
        self._stopping.set()

    def run(self) -> None:
        while not self._stopping.is_set():
            try:
                busy = self.work_once()
            except psycopg.OperationalError as error:
                log.error("database does not answer", extra={"fields": {"error": type(error).__name__}})
                busy = False
            if not busy:
                self._stopping.wait(2)

    def work_once(self) -> bool:
        """Does the next step of one ticket. False when there is nothing to do."""
        job = self._take()
        if job is None:
            return False
        started = time.monotonic()
        fields: dict[str, object] = {"ticket": job.id, "step": "draft" if job.state == "new" else "note"}
        try:
            fields |= self._draft(job) if job.state == "new" else self._add_note(job)
        except Exception as error:  # one bad ticket must not stop the others
            self._failed(job, error, fields)
            result = "failed"
        else:
            result = "done"
            log.info(
                "step done", extra={"fields": fields | {"duration_ms": round((time.monotonic() - started) * 1000)}}
            )
        metrics.STEPS.labels(str(fields["step"]), result).observe(time.monotonic() - started)
        return True

    def _take(self) -> Job | None:
        # Ten minutes is longer than any step can take, with all its timeouts.
        with self._pool.connection() as connection, connection.cursor(row_factory=class_row(Job)) as cursor:
            return cursor.execute(
                """
                UPDATE tickets SET attempts = attempts + 1, next_try = now() + interval '10 minutes'
                WHERE id = (
                    SELECT id FROM tickets
                    WHERE state IN ('new', 'approved') AND NOT gave_up AND next_try <= now()
                    ORDER BY next_try FOR UPDATE SKIP LOCKED LIMIT 1
                )
                RETURNING id, state, attempts, final, reviewer, sources
                """
            ).fetchone()

    def _draft(self, job: Job) -> dict[str, object]:
        ticket = self._helpdesk.ticket(job.id)
        with self._pool.connection() as connection:
            # Without groups, so only documents that every agent may read. The note
            # will be seen by everybody who can open the ticket.
            found = search(connection, self._embedder, f"{ticket.subject}\n{ticket.text}"[:2000], groups=[])
        draft = self._drafter.draft(ticket, found.passages)
        metrics.DRAFTS.labels("written" if draft.text else "thrown_away" if draft.thrown_away else "unknown").inc()
        if draft.backup:
            metrics.BACKUP_DRAFTS.inc()
        metrics.TOKENS.labels("input").inc(draft.input_tokens)
        metrics.TOKENS.labels("output").inc(draft.output_tokens)
        with self._pool.connection() as connection:
            connection.execute(
                """
                UPDATE tickets SET state = 'drafted', last_error = NULL, subject = %s, question = %s, draft = %s,
                    missing = %s, sources = %s, model = %s, input_tokens = %s, output_tokens = %s
                WHERE id = %s AND state = 'new'
                """,
                [
                    ticket.subject,
                    ticket.text,
                    draft.text,
                    draft.missing,
                    json.dumps([asdict(source) for source in draft.sources]),
                    draft.model,
                    draft.input_tokens,
                    draft.output_tokens,
                    job.id,
                ],
            )
        return {
            "answered": draft.text is not None,
            "model": draft.model,
            "input_tokens": draft.input_tokens,
            "output_tokens": draft.output_tokens,
            "model_ms": round(draft.seconds * 1000),
            "backup": draft.backup,
        }

    def _add_note(self, job: Job) -> dict[str, object]:
        # If an earlier try wrote the note and then died, do not write it twice.
        mark = f"support-assistant, ticket {job.id}"
        note_id = self._helpdesk.find_private_note(job.id, mark)
        repeated = note_id is not None
        if note_id is None:
            note_id = self._helpdesk.add_private_note(job.id, note_html(job, mark))
        with self._pool.connection() as connection:
            connection.execute(
                """
                UPDATE tickets SET state = 'sent', note_id = %s, last_error = NULL WHERE id = %s AND state = 'approved'
                """,
                [note_id, job.id],
            )
        return {"note": note_id, "was_there_already": repeated}

    def _failed(self, job: Job, error: Exception, fields: dict[str, object]) -> None:
        # Only our own errors are known to hold no ticket text.
        known = isinstance(error, HelpdeskError | DraftingFailed)
        reason = str(error) if known else type(error).__name__
        give_up = isinstance(error, TicketGone | NotePublic) or job.attempts >= MOST_ATTEMPTS
        wait = min(30 * 2 ** (job.attempts - 1), 1800)
        if isinstance(error, HelpdeskError) and error.retry_after:
            wait = max(wait, error.retry_after)
        with self._pool.connection() as connection:
            connection.execute(
                """
                UPDATE tickets SET last_error = %s, gave_up = %s, next_try = now() + make_interval(secs => %s)
                WHERE id = %s
                """,
                [reason, give_up, wait, job.id],
            )
        if isinstance(error, NotePublic):
            metrics.PUBLIC_NOTES.inc()
        fields |= {"error": reason, "attempt": job.attempts}
        if give_up:
            log.error("gave up on a ticket", extra={"fields": fields})
        else:
            log.warning("step failed, will try again", extra={"fields": fields | {"wait_s": wait}})


def note_html(job: Job, mark: str) -> str:
    """The note for agents. Everything is escaped, because the draft can hold text from a ticket."""
    paragraphs = "".join(
        f"<p>{html.escape(part).replace(chr(10), '<br>')}</p>"
        for part in (job.final or "").split("\n\n")
        if part.strip()
    )
    links = {str(source["url"]): str(source["title"]) for source in job.sources}
    sources = "".join(f'<li><a href="{html.escape(url)}">{html.escape(title)}</a></li>' for url, title in links.items())
    return (
        f"<p><strong>Suggested reply, approved by {html.escape(job.reviewer or '')}</strong></p>{paragraphs}"
        + (f"<p>Sources:</p><ul>{sources}</ul>" if sources else "")
        + f"<p><small>{mark}</small></p>"
    )
