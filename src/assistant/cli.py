import argparse
import logging
import signal
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
import uvicorn
from psycopg_pool import ConnectionPool

from assistant import api, logs, metrics
from assistant.database import migrate
from assistant.documents import BadDocument, Document, help_center, internal_notes, solved_tickets
from assistant.drafting import Drafter, choose_model
from assistant.embedding import Embedder, download_model
from assistant.helpdesk import Freshdesk
from assistant.ingest import TooManyRemoved, ingest
from assistant.masking import Masker
from assistant.settings import ModelSettings, ReviewSettings, Settings, SignInSettings, WorkerSettings
from assistant.tickets import Worker, retry

SOURCES: dict[str, Callable[[Path], Iterator[Document]]] = {
    "help-center": help_center,
    "notes": internal_notes,
    "tickets": solved_tickets,
}
log = logging.getLogger("assistant")


def main() -> None:
    parser = argparse.ArgumentParser(prog="assistant")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run the search service and the review page")
    commands.add_parser("work", help="write drafts, and the notes that people approved")
    again = commands.add_parser("retry", help="start again with a ticket that was given up")
    again.add_argument("ticket", type=int)
    commands.add_parser("migrate", help="prepare the database")
    model = commands.add_parser("download-model", help="fetch the search model, once")
    model.add_argument("folder", type=Path)
    load = commands.add_parser("ingest", help="load documents, or update them")
    load.add_argument("source", choices=SOURCES)
    load.add_argument("folder", type=Path)
    load.add_argument("--allow-removal", action="store_true", help="accept that most documents are gone")
    arguments = parser.parse_args()

    logs.set_up()
    match arguments.command:
        case "download-model":
            download_model(arguments.folder)
        case "migrate":
            log.info("migrated", extra={"fields": {"applied": migrate(Settings().database_url)}})
        case "ingest":
            _ingest(arguments.source, arguments.folder, arguments.allow_removal)
        case "work":
            _work()
        case "retry":
            with psycopg.connect(Settings().database_url) as connection:
                if not retry(connection, arguments.ticket):
                    sys.exit(f"Ticket {arguments.ticket} was not given up.")
        case "serve":
            settings = Settings()
            metrics.serve(metrics.Queue(settings.database_url))
            app = api.create_app(settings, SignInSettings(), ReviewSettings())
            uvicorn.run(app, host="0.0.0.0", port=8000, log_config=None, timeout_graceful_shutdown=20)  # noqa: S104


def _work() -> None:
    settings, worker, model = Settings(), WorkerSettings(), ModelSettings()
    helpdesk = Freshdesk(str(worker.freshdesk_url), worker.freshdesk_api_key.get_secret_value())
    drafter = Drafter(choose_model(model), Masker(model.words_to_keep.split(",")))
    with ConnectionPool(settings.database_url, min_size=1, max_size=2, timeout=10) as pool:
        worker_loop = Worker(pool, Embedder(settings.model_dir), helpdesk, drafter)
        # An update or a restart: finish the ticket in hand, then stop.
        signal.signal(signal.SIGTERM, lambda *_: worker_loop.stop())
        metrics.serve()
        worker_loop.run()


def _ingest(source: str, folder: Path, allow_removal: bool) -> None:
    settings = Settings()
    try:
        with psycopg.connect(settings.database_url, autocommit=True) as connection:
            documents = SOURCES[source](folder)
            report = ingest(connection, Embedder(settings.model_dir), source, documents, allow_removal)
    except (BadDocument, TooManyRemoved, OSError) as error:
        log.error("nothing was loaded", extra={"fields": {"source": source, "error": str(error)}})
        sys.exit(1)
    log.info("documents loaded", extra={"fields": {"source": source, **vars(report)}})
