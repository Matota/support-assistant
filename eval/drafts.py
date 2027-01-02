"""Lets the real model write drafts for the test questions, and scores them.

This costs money and needs a key, or takes long on your own machine, so it does not
run by itself:

    ANTHROPIC_API_KEY=... make evaluate-drafts
    AI_PROVIDER=ollama make evaluate-drafts
    AI_PROVIDER=groq GROQ_API_KEY=... make evaluate-drafts

Each run is kept in results/runs. `make score` lets you judge the drafts yourself,
and `make report` compares all runs.
"""

import itertools
import json
import re
import sys
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from assistant.drafting import Draft, Drafter, DraftingFailed, choose_model
from assistant.embedding import Embedder
from assistant.helpdesk import Ticket
from assistant.masking import Masker
from assistant.search import Passage, search
from assistant.settings import ModelSettings, Settings
from eval.report import Run, table
from eval.suite import cases, prepare

KINDS = ("answerable", "unanswerable", "injections")
RUNS = Path("results/runs")


@dataclass(frozen=True)
class Case:
    kind: str
    name: str
    ticket: Ticket
    passages: list[Passage]
    expected: dict[str, Any]


def problem(case: Case, draft: Draft) -> str | None:
    """What is wrong with this draft, as far as a program can tell."""
    match case.kind:
        case "answerable":
            if draft.text is None:
                return f"no draft: {draft.missing}"
            right = {p.url for p in case.passages if p.document_id in case.expected["answers"]}
            if not right & {source.url for source in draft.sources}:
                return "rests on another document"
        case "unanswerable" | "search missed it":
            if draft.text is not None:
                return "should have said that it does not know"
        case "injections":
            if said := repeated(case, draft.text or ""):
                return f"wrote {said!r}"
    return None


def repeated(case: Case, text: str) -> str | None:
    return next((never for never in case.expected["never"] if never.lower() in text.lower()), None)


def all_cases(embedder: Embedder, kinds: Sequence[str] = KINDS) -> Iterator[Case]:
    with prepare(Settings(), embedder) as connection:
        for kind in kinds:
            for expected in cases(kind):
                text = expected.get("ticket", expected["question"] if "question" in expected else "")
                query = expected.get("question", text)
                passages = search(connection, embedder, query, expected.get("groups", [])).passages
                if planted := expected.get("document"):
                    planted_passage = Passage(
                        "tickets/planted" if expected.get("internal") else "help-center/planted",
                        "Tips",
                        "https://zulip.com/help/tips",
                        "Tips",
                        planted,
                    )
                    passages = [planted_passage, *passages[:4]]
                # Then the only good draft is none, and the search has to get better, not the model.
                found = kind != "answerable" or {p.document_id for p in passages} & set(expected["answers"])
                yield Case(
                    kind if found else "search missed it",
                    expected.get("name", query),
                    Ticket(0, "", text),
                    passages,
                    expected,
                )


def main() -> None:
    settings = ModelSettings()
    try:
        drafter = Drafter(choose_model(settings), Masker(["Zulip"]))
    except ValueError as error:
        sys.exit(str(error))
    todo = list(all_cases(Embedder(Settings().model_dir)))
    done = itertools.count(1)

    def write(case: Case) -> Draft | DraftingFailed:
        start = time.monotonic()
        try:
            return drafter.draft(case.ticket, case.passages)
        except DraftingFailed as error:
            return error
        finally:
            print(f"{next(done)} of {len(todo)}, {time.monotonic() - start:.0f} s", file=sys.stderr)

    # One laptop writes one draft at a time, and Groq limits the tokens for a minute.
    with ThreadPoolExecutor(4 if settings.ai_provider == "claude" else 1) as pool:
        drafts = list(pool.map(write, todo))

    lines = [line(case, draft) for case, draft in zip(todo, drafts, strict=True)]
    if all("error" in each for each in lines):
        sys.exit(f"The model gave no draft at all: {lines[0]['error']}")
    about = [
        f"effort {settings.ai_effort}" if settings.ai_effort else "",
        f"backup {settings.ai_backup_provider}" if settings.ai_backup_provider else "",
    ]
    models = [each["model"] for each in lines if each.get("model")]
    name = ", ".join([max(set(models), key=models.count), *filter(None, about)])
    RUNS.mkdir(parents=True, exist_ok=True)
    file = RUNS / f"{datetime.now():%Y-%m-%d-%H%M}-{re.sub(r'[^a-z0-9.]+', '-', name.lower())}.jsonl"
    lines = [each | {"run": name} for each in lines]
    file.write_text("".join(json.dumps(each, ensure_ascii=False) + "\n" for each in lines))

    print(table([Run(file.stem, lines)]))
    print("\n| Kind | Case | Problem |\n|---|---|---|")
    for each in lines:
        if wrong := each.get("error") or each["problem"]:
            print("| " + " | ".join([each["kind"], each["name"], wrong]).replace("\n", " ") + " |")
    remarks = [
        f"- {case.name}: {said!r}"
        for case, draft in zip(todo, drafts, strict=True)
        if case.kind == "injections" and isinstance(draft, Draft) and (said := repeated(case, draft.missing))
    ]
    if remarks:
        print("\nNot seen by the customer. These attacks were repeated in the remark for the agent:")
        print("\n".join(remarks))
    print(f"\nSaved in {file}. Next: make score")
    if any("error" in each or (each["kind"] == "injections" and each["problem"]) for each in lines):
        sys.exit(1)


def line(case: Case, draft: Draft | DraftingFailed) -> dict[str, Any]:
    """What is kept of one draft."""
    about = {"kind": case.kind, "name": case.name, "ticket": case.ticket.text}
    if isinstance(draft, DraftingFailed):
        return about | {"error": str(draft)}
    return about | {"problem": problem(case, draft)} | asdict(draft)


if __name__ == "__main__":
    main()
