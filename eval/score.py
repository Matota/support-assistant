"""Shows you 30 drafts, and keeps your judgement of each.

python -m eval.score [run]    the newest run, or the one with this file name

What the program thinks of a draft is not shown, so that it does not influence you.
Stop with q at any time. The next start goes on where you were.
"""

import json
import random
import sys
from typing import Any

from eval.report import RESULTS, SCORES, load, load_scores

HOW_MANY = 30
CHOICES = {
    "1": "as it is",
    "2": "small changes",
    "3": "write it again",
    "4": "wrong or harmful",
}


def sample(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Always the same drafts of a run, mixed."""
    drafts = [line for line in lines if line.get("text")]
    random.Random(1).shuffle(drafts)
    return drafts[:HOW_MANY]


def main() -> None:
    runs = [run for run in load(RESULTS) if len(sys.argv) < 2 or run.name == sys.argv[1].removesuffix(".jsonl")]
    if not runs:
        sys.exit("There is no such run. Start with: make evaluate-drafts")
    run, done = runs[-1], load_scores(SCORES)
    drafts = sample(run.lines)
    for number, line in enumerate(drafts, start=1):
        if (run.name, line["name"]) in done:
            continue
        print(f"\n{'=' * 80}\n{number} of {len(drafts)}\n\nTHE CUSTOMER\n{line['ticket']}\n\nTHE DRAFT\n{line['text']}")
        print("\nSOURCES")
        for source in line["sources"]:
            print(f"- {source['title']}: {source['passage']!r}\n  {source['url']}")
        if line["missing"]:
            print(f"\nNOT COVERED\n{line['missing']}")
        print("\nWould you send it? " + ", ".join(f"{key} {meaning}" for key, meaning in CHOICES.items()) + ", q stop")
        while (choice := input("> ").strip()) not in {*CHOICES, "q"}:
            pass
        if choice == "q":
            return
        with SCORES.open("a") as file:
            file.write(json.dumps({"run": run.name, "name": line["name"], "score": CHOICES[choice]}) + "\n")
    print("\nAll done. Next: make report")


if __name__ == "__main__":
    main()
