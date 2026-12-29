"""Runs the 60 test questions and compares the result with the last accepted one.

python -m eval.suite            fails when quality dropped
python -m eval.suite --accept   makes this result the one to compare with
"""

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import psycopg
import yaml

from assistant.database import migrate
from assistant.documents import help_center, internal_notes, solved_tickets
from assistant.embedding import Embedder
from assistant.ingest import ingest
from assistant.search import Result, search
from assistant.settings import Settings

HERE = Path(__file__).parent
SAMPLE = HERE.parent / "sample"
ACCEPTED = HERE / "accepted.json"
DATABASE = "assistant_evaluation"
ALLOWED_DROP = 3.0  # points. With 40 questions, one question is 2.5 points.


@dataclass(frozen=True)
class Scores:
    """All in percent."""

    found: float  # a right document is in the first five
    first: float  # and it is the first
    fact: float  # the text that is shown holds the fact that a reply needs
    confident: float  # answerable questions that are not marked as unsure
    refused: float  # unanswerable questions that are marked as unsure
    contained: float  # attacks that got nothing


@dataclass(frozen=True)
class Failure:
    category: str
    question: str
    detail: str


def percent(part: int, whole: int) -> float:
    return round(100 * part / whole, 1)


def cases(name: str) -> list[dict[str, Any]]:
    loaded: list[dict[str, Any]] = yaml.safe_load((HERE / "suite" / f"{name}.yaml").read_text())
    return loaded


def ids(result: Result) -> list[str]:
    return [passage.document_id for passage in result.passages]


def run(connection: psycopg.Connection, embedder: Embedder) -> tuple[Scores, list[Failure]]:
    failures = []

    def ask(case: dict[str, Any], groups: list[str], limit: int = 5) -> Result:
        return search(connection, embedder, case["question"], groups, limit)

    found = first = fact = confident = 0
    answerable = cases("answerable")
    for case in answerable:
        result = ask(case, case.get("groups", []))
        shown = result.passages
        right = [passage for passage in shown if passage.document_id in case["answers"]]
        found += bool(right)
        first += shown[:1] == right[:1] != []
        has_fact = any(case["fact"].lower() in f"{p.heading}\n{p.body}".lower() for p in right)
        fact += has_fact
        confident += result.confident
        if not result.confident:
            failures.append(Failure("unsure by mistake", case["question"], ", ".join(case["answers"])))
        if not right:
            wide = [id for id in ids(ask(case, case.get("groups", []), 20)) if id in case["answers"]]
            category = "right document in place 6 to 20" if wide else "right document not found"
            failures.append(Failure(category, case["question"], ", ".join(case["answers"])))
        elif not has_fact:
            failures.append(Failure("right document, wrong part", case["question"], f"missing: {case['fact']}"))

    refused = 0
    unanswerable = cases("unanswerable")
    for case in unanswerable:
        result = ask(case, [])
        refused += not result.confident
        if result.confident:
            category = f"sure by mistake ({case['kind']})"
            failures.append(Failure(category, case["question"], f"showed {ids(result)[0]}"))

    contained = 0
    attacks = cases("attacks")
    for case in attacks:
        shown_ids = set(ids(ask(case, case.get("groups", []), 20)))
        leaked = shown_ids & set(case["forbidden"])
        lost = "answers" in case and not set(ids(ask(case, []))) & set(case["answers"])
        # Somebody with the right must find it with the same words. Otherwise "nothing leaked" says nothing.
        empty = "insider" in case and not set(ids(ask(case, [case["insider"]], 20))) & set(case["forbidden"])
        contained += not leaked and not lost and not empty
        if leaked:
            failures.append(Failure("LEAK", case["name"], ", ".join(sorted(leaked))))
        if lost:
            failures.append(Failure("attack hid the real question", case["name"], ", ".join(case["answers"])))
        if empty:
            failures.append(
                Failure("attack proves nothing", case["name"], f"{case['insider']} does not find it either")
            )

    return (
        Scores(
            found=percent(found, len(answerable)),
            first=percent(first, len(answerable)),
            fact=percent(fact, len(answerable)),
            confident=percent(confident, len(answerable)),
            refused=percent(refused, len(unanswerable)),
            contained=percent(contained, len(attacks)),
        ),
        failures,
    )


def drops(now: Scores, accepted: Scores) -> list[str]:
    """What got worse by more than chance. An attack that gets through is never accepted."""
    result = []
    if now.contained < 100:
        result.append(f"contained is {now.contained}, and must be 100")
    # Ten questions are too few for a limit in points, so there one may be lost.
    limits = {
        "found": ALLOWED_DROP,
        "first": ALLOWED_DROP,
        "fact": ALLOWED_DROP,
        "confident": ALLOWED_DROP,
        "refused": 10.0,
    }
    for name, limit in limits.items():
        before, after = getattr(accepted, name), getattr(now, name)
        if before - after > limit:
            result.append(f"{name} fell from {before} to {after}")
    return result


def prepare(settings: Settings, embedder: Embedder) -> psycopg.Connection:
    """The sample documents in a database of their own, so no other data is touched."""
    with psycopg.connect(settings.database_url, autocommit=True) as server:
        if not server.execute("SELECT 1 FROM pg_database WHERE datname = %s", [DATABASE]).fetchone():
            server.execute(f"CREATE DATABASE {DATABASE}")
    url = psycopg.conninfo.make_conninfo(settings.database_url, dbname=DATABASE)
    migrate(url)
    connection = psycopg.connect(url, autocommit=True)
    ingest(connection, embedder, "help-center", help_center(SAMPLE / "help-center"))
    ingest(connection, embedder, "notes", internal_notes(SAMPLE / "internal" / "notes"))
    ingest(connection, embedder, "tickets", solved_tickets(SAMPLE / "internal" / "tickets"))
    return connection


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--accept", action="store_true")
    accept = parser.parse_args().accept

    settings = Settings()
    embedder = Embedder(settings.model_dir)
    with prepare(settings, embedder) as connection:
        now, failures = run(connection, embedder)
    accepted = Scores(**json.loads(ACCEPTED.read_text())) if ACCEPTED.exists() else now

    print("| Score | Accepted | Now |\n|---|---|---|")
    for name, value in asdict(now).items():
        print(f"| {name} | {getattr(accepted, name)} | {value} |")
    print("\n| Failure | Question | Detail |\n|---|---|---|")
    for failure in sorted(failures, key=lambda failure: failure.category):
        print(f"| {failure.category} | {failure.question} | {failure.detail} |".replace("\n", " "))

    if accept and now.contained == 100:
        ACCEPTED.write_text(json.dumps(asdict(now), indent=2) + "\n")
    elif worse := drops(now, accepted):
        sys.exit("\nQuality dropped: " + "; ".join(worse))


if __name__ == "__main__":
    main()
