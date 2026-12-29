import argparse
import logging
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
import uvicorn

from assistant import api, logs
from assistant.database import migrate
from assistant.documents import BadDocument, Document, help_center, internal_notes, solved_tickets
from assistant.embedding import Embedder, download_model
from assistant.ingest import TooManyRemoved, ingest
from assistant.settings import Settings, SignInSettings

SOURCES: dict[str, Callable[[Path], Iterator[Document]]] = {
    "help-center": help_center,
    "notes": internal_notes,
    "tickets": solved_tickets,
}
log = logging.getLogger("assistant")


def main() -> None:
    parser = argparse.ArgumentParser(prog="assistant")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run the search service")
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
        case "serve":
            uvicorn.run(api.create_app(Settings(), SignInSettings()), host="0.0.0.0", port=8000, log_config=None)  # noqa: S104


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
