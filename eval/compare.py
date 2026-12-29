"""Compares the three search methods. Run it with: python -m eval.compare [file]"""

import sys
from pathlib import Path

import psycopg
import yaml

from assistant.embedding import Embedder
from assistant.search import Method, search
from assistant.settings import Settings
from eval.suite import prepare

QUESTIONS = Path(__file__).parent / "questions" / "1-first.yaml"


def places(
    connection: psycopg.Connection, embedder: Embedder, method: Method, file: Path = QUESTIONS
) -> list[int | None]:
    """For each question, the place of the first right document in the top 5."""
    result = []
    for item in yaml.safe_load(file.read_text()):
        found = search(connection, embedder, item["question"], item.get("groups", []), 5, method).passages
        right = [place for place, passage in enumerate(found, start=1) if passage.document_id in item["answers"]]
        result.append(right[0] if right else None)
    return result


def share_in_top_5(found: list[int | None]) -> float:
    return sum(place is not None for place in found) / len(found)


def main() -> None:
    file = Path(sys.argv[1]) if len(sys.argv) > 1 else QUESTIONS
    settings = Settings()
    embedder = Embedder(settings.model_dir)
    with prepare(settings, embedder) as connection:
        known = {id for (id,) in connection.execute("SELECT id FROM documents")}
        questions = yaml.safe_load(file.read_text())
        if wrong := {answer for item in questions for answer in item["answers"]} - known:
            sys.exit(f"{file} names documents that are not loaded: {sorted(wrong)}")
        results = {method: places(connection, embedder, method, file) for method in Method}

    print("| Method | Right document first | In the top 5 | Mean reciprocal rank |")
    print("|---|---|---|---|")
    for method, found in results.items():
        first = sum(place == 1 for place in found) / len(found)
        rank = sum(1 / place for place in found if place) / len(found)
        print(f"| {method.value.capitalize()} | {first:.0%} | {share_in_top_5(found):.0%} | {rank:.2f} |")
    print("\n| Question | " + " | ".join(method.value.capitalize() for method in results) + " |")
    print("|---|" + "---|" * len(results))
    for number, item in enumerate(questions):
        cells = [str(found[number] or "not found") for found in results.values()]
        print(f"| {item['question']} | {' | '.join(cells)} |")


if __name__ == "__main__":
    main()
