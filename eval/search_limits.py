"""What more documents for the AI model bring, and what they cost. Needs no AI model."""

from statistics import mean

import yaml

from assistant.embedding import Embedder
from assistant.search import search
from assistant.settings import Settings
from eval.suite import HERE, percent, prepare

# The questions with which the search was tuned, and the ones that were kept apart.
SETS = {
    "tuning": sorted((HERE / "questions").glob("[1-4]*.yaml")),
    "test": [HERE / "suite" / "answerable.yaml"],
}


def main() -> None:
    embedder = Embedder(Settings().model_dir)
    print("| Documents | Right one is there, tuning questions | Right one is there, test questions | Characters |")
    print("|---|---|---|---|")
    with prepare(Settings(), embedder) as connection:
        for limit in (1, 3, 5, 6, 8, 10):
            shares, sizes = [], []
            for files in SETS.values():
                cases = [case for file in files for case in yaml.safe_load(file.read_text())]
                found = 0
                for case in cases:
                    passages = search(connection, embedder, case["question"], case.get("groups", []), limit).passages
                    found += any(passage.document_id in case["answers"] for passage in passages)
                    sizes.append(sum(len(passage.body) for passage in passages))
                shares.append(f"{found} of {len(cases)} ({percent(found, len(cases)):.0f}%)")
            print(f"| {limit} | {' | '.join(shares)} | {mean(sizes):,.0f} |")


if __name__ == "__main__":
    main()
