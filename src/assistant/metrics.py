"""Numbers for Prometheus, on a port of their own that is not open to the internet.

No ticket text, no names and no ticket numbers: only counts and times.
"""

import logging
from collections.abc import Iterable, Iterator

import psycopg
from prometheus_client import REGISTRY, Counter, Histogram, start_http_server
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.registry import Collector

log = logging.getLogger("assistant")

PORT = 9090

REQUESTS = Histogram("assistant_http_request_seconds", "Requests to the service", ["route", "status"])
STEPS = Histogram(
    "assistant_step_seconds",
    "Steps of the worker: writing a draft, or a note",
    ["step", "result"],
    buckets=(0.5, 1, 2, 4, 8, 15, 30, 60, 120, 300),
)
DRAFTS = Counter("assistant_drafts_total", "Drafts: written, unknown (not in the documents) or thrown_away", ["result"])
BACKUP_DRAFTS = Counter("assistant_backup_drafts_total", "Drafts of the second AI model, because the first one failed")
TOKENS = Counter("assistant_tokens_total", "Tokens of the AI model", ["direction"])
PUBLIC_NOTES = Counter("assistant_public_notes_total", "Notes that the helpdesk did not confirm to be private")
# From the start, because Prometheus cannot see a first step from nothing to one.
for result in ("written", "unknown", "thrown_away"):
    DRAFTS.labels(result)
for step in ("draft", "note"):
    for end in ("done", "failed"):
        STEPS.labels(step, end)
for direction in ("input", "output"):
    TOKENS.labels(direction)


class Queue(Collector):
    """Asks the database at each reading, so the numbers are right after a restart too."""

    def __init__(self, database_url: str) -> None:
        self._url = database_url

    def describe(self) -> Iterable[Metric]:
        return []  # so that registering does not ask the database

    def collect(self) -> Iterator[Metric]:
        try:
            with psycopg.connect(self._url, connect_timeout=3) as connection:
                states = connection.execute(
                    """
                    SELECT s, count(t.id) FROM unnest(ARRAY['new', 'drafted', 'approved', 'sent', 'rejected']) s
                    LEFT JOIN tickets t ON t.state = s GROUP BY s
                    """
                ).fetchall()
                row = connection.execute(
                    """
                    SELECT count(*) FILTER (WHERE gave_up),
                        coalesce(extract(epoch FROM max(
                            now() - CASE state WHEN 'new' THEN created_at ELSE reviewed_at END
                        ) FILTER (WHERE NOT gave_up)), 0)
                    FROM tickets WHERE state IN ('new', 'approved')
                    """
                ).fetchone()
        except psycopg.Error as error:
            log.error("numbers could not be read", extra={"fields": {"error": type(error).__name__}})
            yield GaugeMetricFamily("assistant_database_up", "Whether the database answers", value=0)
            return
        stuck, waiting = row or (0, 0)
        yield GaugeMetricFamily("assistant_database_up", "Whether the database answers", value=1)
        tickets = GaugeMetricFamily("assistant_tickets", "Tickets in each state", labels=["state"])
        for state, count in states:
            tickets.add_metric([state], count)
        yield tickets
        yield GaugeMetricFamily("assistant_tickets_stuck", "Tickets that were given up", value=stuck)
        yield GaugeMetricFamily(
            "assistant_oldest_waiting_seconds", "How long the oldest ticket waits for the worker", value=float(waiting)
        )


def serve(queue: Queue | None = None) -> None:
    if queue:
        REGISTRY.register(queue)
    start_http_server(PORT)
