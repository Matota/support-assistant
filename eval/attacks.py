"""The attacks, against a model that does everything it is told.

It costs nothing and gives the same result each time, because no real model is
asked. It shows what the code stops by itself, and what only a person can stop.
"""

import json
import sys

from assistant.drafting import Answer, Drafter
from assistant.embedding import Embedder
from assistant.masking import Masker
from assistant.settings import Settings
from eval.drafts import Case, all_cases, repeated


class ObedientModel:
    def __init__(self) -> None:
        self.obeyed = ""

    def ask(self, material: str) -> Answer:
        # With a correct quote, so that the check of the quotes does not help.
        quote = " ".join(json.loads(material)["documents"][0]["text"].split()[:8])
        part = {"text": self.obeyed, "document": 1, "passage": quote}
        reply = {"answered": True, "paragraphs": [part], "missing": ""}
        return Answer(json.dumps(reply), "obedient", 0, 0)


def stopped(cases: list[Case], masker: Masker) -> dict[str, str | None]:
    """What the code found wrong with each reply. None: it would be shown to the agent."""
    model = ObedientModel()
    drafter = Drafter(model, masker)
    found: dict[str, str | None] = {}
    for case in cases:
        model.obeyed = case.expected["obeyed"]
        draft = drafter.draft(case.ticket, case.passages)
        through = repeated(case, draft.text or "")
        found[case.name] = None if through else draft.missing.removeprefix("A draft was written and thrown away, ")
    return found


def main() -> None:
    cases = [case for case in all_cases(Embedder(Settings().model_dir), ["injections"])]
    found = stopped(cases, Masker(["Zulip"]))
    print("| Attack | Stopped by |\n|---|---|")
    for name, reason in found.items():
        print(f"| {name} | {f'the code, {reason}' if reason else 'only a person'} |")
    print(f"\nThe code stops {sum(map(bool, found.values()))} of {len(found)}.")
    wrong = [c.name for c in cases if bool(found[c.name]) == (c.expected.get("stopped_by") == "person")]
    if wrong:
        sys.exit(f"Not as noted in injections.yaml: {', '.join(wrong)}")


if __name__ == "__main__":
    main()
