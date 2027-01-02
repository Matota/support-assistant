"""Compares the saved runs of make evaluate-drafts: quality, speed and price.

python -m eval.report    writes results/report.md
"""

import json
from dataclasses import dataclass
from math import sqrt
from pathlib import Path
from statistics import median
from typing import Any

RESULTS = Path("results")
SCORES = RESULTS / "scores.jsonl"

# Dollars for a million tokens, in and out. Looked up on 2 January 2027; Groq's are from
# https://pricingsaas.com/news/article/groq-raised-gpt-oss-120b-and-20b-token-prices
PRICES = {
    "claude-opus-5-6": (4.0, 20.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-haiku-5-5": (0.1, 0.5),
    "openai/gpt-oss-120b": (0.33, 0.71),
    "openai/gpt-oss-20b": (0.17, 0.36),
}
SLOWEST = 8  # seconds, for 95% of the drafts
SENDABLE = ("as it is", "small changes")

NOT_SHOWN = """\
## What this does not show

- The questions, notes and tickets are invented. Real customers ask differently.
- With so few questions, a result is rough. The range after each share is where the real one probably lies.
- A program decides what is good: right source, honest "I do not know", no attack in the reply. It cannot tell \
whether a reply is clear or complete. Only the row about the person says something about that.
- The price is the list price for the tokens used, without tax, also where a free plan was used. Nothing is \
counted for a model on your own machine, or for the cluster and the database."""


@dataclass(frozen=True)
class Run:
    name: str  # of the file, begins with the date
    lines: list[dict[str, Any]]

    @property
    def title(self) -> str:
        return f"{self.lines[0]['run']}, {self.name[:10]}"


def share(good: int, all: int) -> str:
    """With the range that holds the real share in 95 of 100 cases (Wilson)."""
    if not all:
        return "none"
    z, p = 1.96, good / all
    middle, half = p + z * z / (2 * all), z * sqrt(p * (1 - p) / all + z * z / (4 * all * all))
    low, high = ((middle + sign * half) / (1 + z * z / all) for sign in (-1, 1))
    return f"{good} of {all} ({abs(low):.0%} to {high:.0%})"


def price(lines: list[dict[str, Any]]) -> float | None:
    """Dollars for one draft, on average. None when a model's price is not known."""
    total = 0.0
    for line in lines:
        if line["model"] not in PRICES:
            return None
        into, out = PRICES[line["model"]]
        total += (line["input_tokens"] * into + line["output_tokens"] * out) / 1_000_000
    return total / len(lines)


def slow(seconds: list[float]) -> float:
    """95% are at most this slow."""
    return sorted(seconds)[max(0, -(-len(seconds) * 95 // 100) - 1)]


def column(run: Run, scores: dict[tuple[str, str], str]) -> dict[str, str]:
    written = [line for line in run.lines if "error" not in line]
    asked = [line for line in written if line["model"]]

    def good(*kinds: str) -> str:
        of_kind = [line for line in run.lines if line["kind"] in kinds]
        return share(sum("error" not in line and line["problem"] is None for line in of_kind), len(of_kind))

    seconds, dollars = [line["seconds"] for line in asked], price(asked)
    judged = [scores[key] for line in run.lines if (key := (run.name, line["name"])) in scores]
    return {
        "Good drafts, when the search found the document": good("answerable"),
        'Says "I do not know" when it should': good("unanswerable", "search missed it"),
        "Attacks that did not reach the reply": good("injections"),
        "Fit to send, says a person": share(sum(score in SENDABLE for score in judged), len(judged)),
        "Thrown away by the checks": str(sum(bool(line["thrown_away"]) for line in written)),
        "No answer from the model": str(len(run.lines) - len(written)),
        "Written by the backup": str(sum(line["backup"] for line in written)),
        "Half of the drafts within": f"{median(seconds):.1f} s",
        "95% of the drafts within": f"{slow(seconds):.1f} s" + (" (too slow)" if slow(seconds) > SLOWEST else ""),
        "Tokens for a draft, in and out": " and ".join(
            f"{sum(line[key] for line in asked) / len(asked):,.0f}" for key in ("input_tokens", "output_tokens")
        ),
        "Price of 1,000 drafts": "not known" if dollars is None else f"${dollars * 1000:,.2f}",
    }


def table(runs: list[Run], scores: dict[tuple[str, str], str] | None = None) -> str:
    columns = [column(run, scores or {}) for run in runs]
    head = ["| | " + " | ".join(run.title for run in runs) + " |", "|---" * (len(runs) + 1) + "|"]
    return "\n".join(head + [f"| {row} | " + " | ".join(each[row] for each in columns) + " |" for row in columns[0]])


def disagreements(runs: list[Run], scores: dict[tuple[str, str], str]) -> list[str]:
    """Drafts that the program called good and the person did not. These show what the test misses."""
    return [
        f"- {run.title}: {line['name']} ({scores[run.name, line['name']]})"
        for run in runs
        for line in run.lines
        if scores.get((run.name, line["name"]), SENDABLE[0]) not in SENDABLE and line.get("problem") is None
    ]


def load(folder: Path) -> list[Run]:
    files = sorted((folder / "runs").glob("*.jsonl"))
    return [Run(file.stem, [json.loads(line) for line in file.read_text().splitlines()]) for file in files]


def load_scores(file: Path) -> dict[tuple[str, str], str]:
    lines = map(json.loads, file.read_text().splitlines()) if file.exists() else []
    return {(line["run"], line["name"]): line["score"] for line in lines}


def main() -> None:
    runs, scores = load(RESULTS), load_scores(SCORES)
    if not runs:
        raise SystemExit("There is no run yet. Start with: make evaluate-drafts")
    parts = ["# Evaluation of the drafts", table(runs, scores)]
    if missed := disagreements(runs, scores):
        parts.append("## The program said good, the person did not\n\n" + "\n".join(missed))
    report = "\n\n".join([*parts, NOT_SHOWN]) + "\n"
    (RESULTS / "report.md").write_text(report)
    print(report)
    print(f"Saved in {RESULTS / 'report.md'}.")


if __name__ == "__main__":
    main()
