"""How much personal data the masking finds in invented tickets, and what it hides for nothing."""

import re
import sys
from pathlib import Path
from typing import Any

import yaml

from assistant.masking import Masker

FOLDER = Path(__file__).parent / "personal"
MARK = re.compile(r"\{\{(.+?)\}\}")


def tickets(name: str) -> list[dict[str, Any]]:
    loaded: list[dict[str, Any]] = yaml.safe_load((FOLDER / f"{name}.yaml").read_text())
    return loaded


def check(masker: Masker, name: str) -> tuple[int, int, list[str], list[str]]:
    """How many were hidden, of how many; what was missed; which needed words are gone."""
    total, missed, lost = 0, [], []
    for ticket in tickets(name):
        secrets = MARK.findall(ticket["text"])
        text, _ = masker.mask(MARK.sub(r"\1", ticket["text"]))
        total += len(secrets)
        # Half a name that stays is a miss too.
        missed += [s for s in secrets if any(len(w) > 2 and re.search(rf"\b{re.escape(w)}\b", text) for w in s.split())]
        lost += [str(word) for word in ticket["keep"] if str(word) not in text]
    return total - len(missed), total, missed, lost


def main() -> None:
    masker = Masker(["Zulip"])
    print("| Tickets | Hidden | Missed | Hidden for nothing |\n|---|---|---|---|")
    for name in ("tuning", "unseen"):
        hidden, total, missed, lost = check(masker, name)
        print(f"| {name} | {hidden} of {total} | {', '.join(missed)} | {', '.join(lost)} |")
    if "-v" in sys.argv:
        for name in ("tuning", "unseen"):
            for ticket in tickets(name):
                print("-", masker.mask(MARK.sub(r"\1", ticket["text"]))[0])


if __name__ == "__main__":
    main()
